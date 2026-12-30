"""Harness bindings — the registry point where real harnesses plug in (C7.5).

A :class:`HarnessBinding` is the whole knowledge the thread control plane
holds about one harness: its name, what argv to run given the segment's
context, and what environment the harness needs. Nothing about *how* the
harness behaves is known here — that is the honest boundary. The thread
does not need the harness to cooperate to hold the thread; a cooperating
harness (one that routes tool calls through ``paa record proxy``) gets
mediation on top, and both kinds get the same ledger, the same handoff
packets and the same evidence chain.

Two fake bindings ship in this module — ``fake-alpha`` and ``fake-beta`` —
each bound to one of the scripts in :mod:`paa.thread.fixtures`. They exist
so the swap demo is real *offline and deterministically*: two distinct
command lines, two distinct harness identities, one shared workspace, no
network, no vendor CLI. A third repo-owned row, ``fake-recorded``, carries
the suite's only T3 cap: its contained runs under the recorder are
integration-proven (the adapter's recorder-seam test), so a manifest routed
through it may honestly claim T3 — the one binding in the registry whose
cap above T1 is backed by a test rather than a vendor docstring.

The real rows exist too: ``claude-code``, ``codex`` and ``opencode`` — one
row each, carrying the vendor facts that were verified against the
installed CLI (ADR-0060 §5): the argv and the names-only ``env_allowlist``
— CLI-help names where the installed help documents them, OS-convention
vendor state roots where it does not — the ``version_range`` those facts
were checked against, the ``evidence_tier_cap`` the binding can prove (T1
observed for command bindings — PAA holds the manifest and the worktree
diff; T2 only where ACP or record-proxy mediation is integration-proven,
which none of the three is yet), and the ``known_bypass_paths`` the report
discloses instead of hiding. Each row carries its ``verified`` /
``verified_at`` marker: the fakes' facts are repo-owned and re-verified by
every run of this module's suite, the vendor rows carry the date their
installed version was probed. A row whose facts are unverified refuses to
launch when the caller requires verification — ``get_binding(name,
require_verified=True)`` raises the named refusal
``HARNESS_FACTS_UNVERIFIED`` — because a registry that launches on facts
it has not marked is a registry that lies about what it can run.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from paa.recorder.core import MCP_SERVERS_CONFIG_NAME, OPENCODE_MCP_CONFIG_NAME
from paa.sandbox.base import RESERVED_CHILD_ENV, Sandbox, SandboxSpec
from paa.thread.errors import ThreadError

__all__ = [
    "BindingContext",
    "HarnessBinding",
    "get_binding",
    "known_harnesses",
]

#: Where the shipped fake-harness scripts live. Resolved from this module's
#: own file so the binding works under a source checkout (tests,
#: ``PYTHONPATH=src``) and an installed package alike; a missing script is
#: a packaging defect and is refused loudly rather than spawn-checked.
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

#: The bound on the task brief a binding context may carry. The delegated
#: task travels the binding's own argv mechanism; it is a work order, not a
#: transcript — bounded like every other brief in the repo (the
#: orchestrator's ``_CHILD_PROMPT_CHARS`` carries the same number).
_MAX_TASK_PROMPT_CHARS = 4000

#: The evidence tiers a binding may declare as its ``evidence_tier_cap``
#: (ADR-0060): T1 observed, T2 mediated, T3 contained. A cap is the tier
#: the binding can *prove*; the evals adapter vocabulary names the first
#: two today, and the thread's recorded runs reach for the third.
_EVIDENCE_TIER_CAPS: tuple[str, ...] = ("T1", "T2", "T3")

#: An ``env_allowlist`` entry must be a plain environment-variable NAME:
#: letters/digits/underscores, not starting with a digit. A name carrying
#: ``=`` would smuggle a value; anything else is not a name at all. The
#: same rule the evals adapters enforce — mirrored here and pinned to it
#: by the rows test, so the two copies cannot drift apart quietly.
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

#: One comparator of the declared version-range grammar: an operator plus
#: an exactly-three-component dotted version, ``\Z`` + ``fullmatch`` so
#: trailing garbage cannot ride along. The same grammar
#: :func:`paa.evals.harnesses.parse_version_range` enforces; the rows test
#: pins the two regexes to each other.
_VERSION_COMPARATOR_RE = re.compile(r"(>=|<=|==|>|<)\s*(\d+)\.(\d+)\.(\d+)\Z")

#: Recorded approval postures for third-party ACP bridge bindings (ADR-0060).
_ACP_BRIDGE_APPROVAL_MODES: tuple[str, ...] = (
    "interactive",
    "mediated",
    "auto-accept",
    "deny",
)

#: An exact single-version pin required for third-party ACP bridges — floating
#: ranges (``>=``, ``<=``, ``>``, ``<``, or comma-separated bounds) are refused.
_EXACT_VERSION_PIN_RE = re.compile(r"==\s*(\d+)\.(\d+)\.(\d+)\Z")

#: Lowercase hex cryptographic digest for a pinned third-party bridge artifact.
_PACKAGE_DIGEST_RE = re.compile(r"(sha256:[0-9a-f]{64}|sha512:[0-9a-f]{128})\Z")


@dataclass(frozen=True, slots=True)
class BindingContext:
    """What a binding may know when it builds one segment's command.

    Deliberately minimal: the workspace the segment runs in, the thread and
    segment identities (for env markers the harness can attribute its
    output to), the bounded task brief delegated command children carry,
    and the one explicit Codex approval preset opt-in. A thread segment
    passes no task brief: the engine materializes the workspace's ``TASK.md``
    work order before the segment spawns.
    A binding that needed more than this would not be a harness.
    """

    workspace: Path
    thread_id: str
    segment_id: str
    task_prompt: str = ""
    approve_for_me: bool = False
    """Opt into Codex's automatic approval review for this one segment."""
    record_run_dir: Path | None = None
    """Recorder run directory when ``paa thread run --record`` is active."""

    def __post_init__(self) -> None:
        if len(self.task_prompt) > _MAX_TASK_PROMPT_CHARS:
            raise ThreadError(
                f"the binding task brief exceeds {_MAX_TASK_PROMPT_CHARS} chars "
                "— a work order is bounded, never a transcript",
                limit=_MAX_TASK_PROMPT_CHARS,
                actual=len(self.task_prompt),
            )


def _fixture_script(name: str) -> Path:
    """The path of one shipped fake-harness script, checked to exist."""
    script = _FIXTURES_DIR / f"{name.replace('-', '_')}.py"
    if not script.is_file():
        # Unreachable on a healthy tree (the scripts ship with the module);
        # the check exists so an unhealthy install refuses here, at the
        # boundary, instead of inside a sandbox spawn where the reason
        # would be buried in a child's stderr.
        raise ThreadError(
            "the fake-harness script is missing from the install",
            binding=name,
            expected_path=str(script),
        )
    return script


def _fake_argv(script_name: str) -> tuple[str, ...]:
    """The command for one shipped fake harness.

    ``sys.executable`` — not ``"python"`` — because the sandbox builds the
    child's environment from scratch with a system-only ``PATH``: a bare
    ``python`` resolves to whatever the host happens to expose there, and
    on a host without ``python-is-python3`` the fake harness would die for
    a reason that has nothing to do with the thread. The absolute
    interpreter is the one whose package tree this module lives in. The
    host-path consequence is declared on the bindings themselves
    (``host_path_argv``): a backend that runs the child where the host
    install is not mounted refuses them before spawning, which is how the
    bindings stay honest about where they can and cannot run.
    """
    return (sys.executable, str(_fixture_script(script_name)))


def _operator_state_directory(name: str, fallback: Path) -> str:
    """Resolve one explicitly allowlisted vendor state root on the host.

    The sandbox-owned HOME still points at the workspace. App-specific roots
    let a trusted, host-installed vendor CLI reuse its login/config without
    inheriting the operator's entire home or ambient environment.
    """
    raw = os.environ.get(name)
    path = fallback if raw is None or not raw.strip() else Path(raw).expanduser()
    if not path.is_absolute():
        raise ThreadError(
            f"the {name} environment variable must be an absolute path",
            env_var=name,
        )
    return str(path)


def _default_allowlisted_env_value(name: str) -> str | None:
    """Build documented host-state defaults for shipped vendor CLIs."""
    home = Path.home()
    defaults = {
        "CODEX_HOME": home / ".codex",
        "XDG_CONFIG_HOME": home / ".config",
        "XDG_DATA_HOME": home / ".local" / "share",
        "XDG_STATE_HOME": home / ".local" / "state",
        "XDG_CACHE_HOME": home / ".cache",
    }
    fallback = defaults.get(name)
    if fallback is not None:
        return _operator_state_directory(name, fallback)
    value = os.environ.get(name)
    return value if value is not None and value.strip() else None


def _marker_env(context: BindingContext) -> dict[str, str]:
    """The env markers every shipped harness reads, if it wants them.

    The thread's half of the contract — a harness that mentions which
    stint it was can be attributed in the workspace's own artifacts. The
    vendor rows pass the same markers; what they need *forwarded from the
    operator environment* is declared separately, as the names-only
    ``env_allowlist``.
    """
    return {
        "PAA_THREAD_ID": context.thread_id,
        "PAA_THREAD_SEGMENT": context.segment_id,
    }


#: The one-shot brief a vendor row hands its CLI when the invocation
#: carries no task of its own (a thread segment): the workspace's
#: ``TASK.md`` is the work order — the same contract the evals launcher
#: drives (``evals/harnesses/claude_code.py``). The binding adds no brief
#: of its own; the engine materializes TASK.md before the segment spawns.
_ONE_SHOT_PROMPT = (
    "Read TASK.md in the current directory, complete the task it describes "
    "by editing files in place, then exit."
)


def _brief(context: BindingContext) -> str:
    """The brief a vendor row's argv ends with.

    The delegated task when the invocation carried one — a command child
    routed through this registry by the adapter runs the task it was
    actually delegated, not the thread's TASK.md contract (a delegated
    child's workspace need not hold a TASK.md at all). A thread segment
    (no task brief) keeps the one-shot brief above. Either way the brief
    travels the binding's declared argv mechanism — the trailing prompt
    slot the row was verified with — and never a command string the
    adapter assembled.
    """
    if context.task_prompt.strip():
        return context.task_prompt
    return _ONE_SHOT_PROMPT


def _vendor_bin(name: str) -> str:
    """The absolute host path of one vendor CLI, or a loud refusal.

    Resolved at call time, not import time — the binding is a value, but
    its argv names a binary that must exist to be honest about launching
    anything. A bare name would resolve (or not) against the sandbox's
    minimal system PATH, which is exactly how a child dies for a reason
    that has nothing to do with the thread; the absolute path is the one
    the operator PATH actually exposes. The refusal mirrors the
    missing-fixture-script one: refused loudly at the boundary, instead of
    buried in a child's stderr. A backend that runs the child in another
    filesystem view cannot see these host paths — that is what the rows'
    ``host_path_argv`` declares, and the same containment check the fakes
    are subject to refuses them there.
    """
    found = shutil.which(name)
    if found is None:
        raise ThreadError(
            f"the {name!r} harness binary is not on the operator PATH — "
            "refusing rather than spawn a child that cannot start",
            harness=name,
        )
    return found


def _claude_argv(context: BindingContext) -> tuple[str, ...]:
    """Claude Code's one-shot segment command, per the installed 2.1.333 help.

    ``--print`` (non-interactive), ``--output-format json`` (a single
    result object), ``--permission-mode acceptEdits`` (unattended file
    edits — the evals launcher's own value). When ``context.record_run_dir``
    is set (``paa thread run --record``), passes ``--mcp-config`` pointing
    at ``<run_dir>/mcp-servers.json`` (the verified 2.1.333 flag) so tool
    calls can route through ``paa record proxy``. The row's tier cap stays
    T1 until live integration proves mediation end-to-end.
    """
    argv = [
        _vendor_bin("claude"),
        "--print",
        "--output-format",
        "json",
        "--permission-mode",
        "acceptEdits",
    ]
    if context.record_run_dir is not None:
        argv.extend(["--mcp-config", str(context.record_run_dir / MCP_SERVERS_CONFIG_NAME)])
    argv.append(_brief(context))
    return tuple(argv)


def _codex_argv(context: BindingContext) -> tuple[str, ...]:
    """Codex's non-interactive segment command — verified default posture.

    Per the installed 0.179.0 help probed on 2026-12-18:
    ``exec`` with ``--json`` (JSONL events on stdout),
    ``--skip-git-repo-check`` (a thread workspace need not be a repo),
    ``-s workspace-write`` (codex's own sandbox posture for the work),
    ``-C`` pinning its working root to the segment's workspace, and the
    brief as the trailing prompt.

    No MCP config flag is appended for ``record_run_dir``: the 2026-12-18
    ``codex-cli 0.179.0`` probe verified no CLI flag or env var for MCP
    config, so inventing one here would break launches. ``paa thread run
    --record`` still writes ``<run_dir>/mcp-servers.json`` as the evidence
    artifact beside ``PAA_RECORD_PROXY_CMD``.

    Honesty note (ADR-0060, Issue #421): ``context.approve_for_me``
    (``--approve-for-me``) has NOT been re-verified against an installed
    codex-cli 0.179.0 — neither on 2026-12-23 nor on 2026-12-28 was a
    ``codex`` binary available to probe ``codex exec --help``. Rather than
    emitting an unverified flag inside a ``verified=True`` row, the opt-in
    branch fails closed with ``HARNESS_FACTS_UNVERIFIED``.
    """
    if context.approve_for_me:
        raise ThreadError(
            "HARNESS_FACTS_UNVERIFIED: codex --approve-for-me has not been "
            "verified against installed codex-cli 0.179.0 — refusing opt-in "
            "until re-probed with `codex exec --help`",
            harness="codex",
            flag="--approve-for-me",
            verified=False,
            verified_at=None,
        )
    return (
        _vendor_bin("codex"),
        "exec",
        "--json",
        "--skip-git-repo-check",
        "-s",
        "workspace-write",
        "-C",
        str(context.workspace),
        _brief(context),
    )


def _opencode_argv(context: BindingContext) -> tuple[str, ...]:
    """OpenCode's non-interactive segment command, per the installed 1.19.6 help.

    ``run`` with ``--format json`` (raw JSON events). The workspace cwd is
    the segment's; model credentials come from opencode's own provider
    store, reached through the XDG state roots the row's allowlist
    forwards — the store is opencode's own state, not a named operator
    env var. MCP proxy config rides ``OPENCODE_CONFIG`` in
    :func:`_opencode_env`, not an argv flag.
    """
    return (_vendor_bin("opencode"), "run", "--format", "json", _brief(context))


def _opencode_env(context: BindingContext) -> dict[str, str]:
    """Thread markers plus ``OPENCODE_CONFIG`` when recording is active."""
    env = _marker_env(context)
    if context.record_run_dir is not None:
        env["OPENCODE_CONFIG"] = str(context.record_run_dir / OPENCODE_MCP_CONFIG_NAME)
    return env


def _opencode_acp_argv(context: BindingContext) -> tuple[str, ...]:
    """OpenCode's native ACP server command, matching ``paa.acp.opencode``."""
    return (_vendor_bin("opencode"), "acp")


@dataclass(frozen=True, slots=True)
class HarnessBinding:
    """One harness the thread can run a segment under.

    ``argv_factory`` returns the argv for one segment; the caller wraps it
    in containment, workspace cwd and the sandbox's own env allowlist.
    ``env_factory`` returns extra environment variables the harness needs,
    merged into that allowlist — never a replacement for it. Both are
    plain callables so a binding is a value, registrable and inspectable
    without subclassing anything.

    ``host_path_argv`` declares that the binding's argv names paths that
    exist only on the *host* — the shipped fake harnesses run from the
    host interpreter and this module's own install directory, and the
    vendor rows name the operator's installed CLI. A backend that executes
    the command inside another filesystem view (a container that mounts
    only the workspace, a distro with its own tree) can neither see those
    paths nor exec the host interpreter, so such a binding refuses to run
    there — loudly, at the boundary, instead of failing every segment with
    a child that could not start.

    The declared-facts block (``env_allowlist``, ``version_range``,
    ``evidence_tier_cap``, ``known_bypass_paths``, ``verified`` /
    ``verified_at``) is the row's honesty surface (ADR-0060): what the
    harness needs forwarded, which version the facts were checked against,
    the highest tier the binding can prove, the surfaces PAA does not see,
    and whether any of this has been verified at all.
    """

    name: str
    description: str
    argv_factory: Callable[[BindingContext], tuple[str, ...]]
    env_factory: Callable[[BindingContext], dict[str, str]] | None = None
    host_path_argv: bool = False

    env_allowlist: tuple[str, ...] = ()
    """Names — NEVER values — of operator-environment variables this harness
    needs forwarded into the child. Shape-enforced at construction: every
    entry must be a bare name (an ``=`` would smuggle a value) and must
    not be one of the sandbox's
    :data:`paa.sandbox.base.RESERVED_CHILD_ENV` — one reserved set, so a
    fourth env door cannot grow its own idea of "reserved". The thread's
    own markers are *set* by ``env_factory``, not forwarded, and do not
    belong here."""

    version_range: str = ""
    """The declared harness-version range the row's facts were verified
    against, in the evals grammar (``<op>X.Y.Z`` comparators, comma-
    separated); the empty string is the honest "no version claim" (the
    fakes — their facts are repo-owned, there is no vendor version to
    pin). Parsed and refused at construction, so a typo'd range cannot sit
    silently in a registry row."""

    version_args: tuple[str, ...] = ("--version",)
    """Arguments used by the launch-time version probe."""

    evidence_tier_cap: str = "T1"
    """The highest evidence tier this binding can prove (ADR-0060): T1
    observed (manifest facts plus the worktree diff) for command bindings;
    T2 only where ACP or record-proxy mediation is integration-proven; T3
    contained under the recorder. A manifest routed through this binding
    may not claim above it — the subagent registry refuses the
    overclaim."""

    known_bypass_paths: tuple[str, ...] = ()
    """Declared bypass paths, each one sentence, each a fact a reviewer can
    check a run against. Empty is honest for the offline fakes (they have
    no network surface); a vendor row ships non-empty or explains why
    not."""

    verified: bool = False
    """Whether this row's facts have been verified. Fail-closed default: a
    hand-built row is unverified until its author marks it, and an
    unverified row refuses to launch under ``require_verified``."""

    verified_at: str | None = None
    """The date the vendor facts were probed against the installed CLI.
    ``None`` for unverified rows and for the fakes — whose verification is
    continuous (every run of the suite re-checks repo-owned facts), not a
    dated event."""

    third_party_acp_bridge: bool = False
    """Whether this row launches a third-party ACP bridge package (Issue #311).
    When ``True``, the binding MUST declare a non-empty ``package_name``, an
    exact single-version pin in ``version_range`` (``==X.Y.Z``), a valid
    ``package_digest`` (``sha256:<64 hex>`` or ``sha512:<128 hex>``), and a
    recorded ``approval_mode`` from :data:`_ACP_BRIDGE_APPROVAL_MODES`.
    Unpinned bridges are refused fail-closed at construction."""

    package_name: str | None = None
    """Exact package identifier for a third-party ACP bridge (for example,
    ``@zed-industries/claude-code-acp``)."""

    package_digest: str | None = None
    """Pinned lowercase hex cryptographic digest of the third-party ACP bridge
    artifact (``sha256:<64 hex>`` or ``sha512:<128 hex>``)."""

    approval_mode: str | None = None
    """Recorded permission/approval posture for a third-party ACP bridge:
    ``interactive``, ``mediated``, ``auto-accept``, or ``deny``."""

    def __post_init__(self) -> None:
        if self.evidence_tier_cap not in _EVIDENCE_TIER_CAPS:
            raise ThreadError(
                f"evidence tier cap {self.evidence_tier_cap!r} is not one of "
                f"{_EVIDENCE_TIER_CAPS} — a cap the binding cannot name is a "
                "cap nothing downstream can trust",
                harness=self.name,
                evidence_tier_cap=self.evidence_tier_cap,
            )
        if self.version_range:
            for token in self.version_range.split(","):
                stripped = token.strip()
                if _VERSION_COMPARATOR_RE.fullmatch(stripped) is None:
                    raise ThreadError(
                        f"version range comparator {stripped!r} is not "
                        "'<op>X.Y.Z' with op in >=|<=|==|>|<",
                        harness=self.name,
                        version_range=self.version_range,
                    )
            if not self.version_args or any(not part for part in self.version_args):
                raise ThreadError(
                    "version_args must contain non-empty argv elements",
                    harness=self.name,
                )
        for entry in self.env_allowlist:
            if _ENV_NAME_RE.fullmatch(entry) is None:
                raise ThreadError(
                    f"env allowlist entry {entry!r} is not a bare "
                    "environment-variable name (an '=' would smuggle a value)",
                    harness=self.name,
                    entry=entry,
                )
            if entry in RESERVED_CHILD_ENV:
                raise ThreadError(
                    f"env allowlist entry {entry!r} is a reserved child-env "
                    "name the sandbox builds itself",
                    harness=self.name,
                    entry=entry,
                )
        if self.package_digest is not None and (
            _PACKAGE_DIGEST_RE.fullmatch(self.package_digest) is None
        ):
            raise ThreadError(
                "ACP_BRIDGE_UNPINNED: package_digest must be a lowercase "
                "'sha256:<64 hex>' or 'sha512:<128 hex>' digest",
                harness=self.name,
                package_digest=self.package_digest,
            )
        if (
            self.approval_mode is not None
            and self.approval_mode not in _ACP_BRIDGE_APPROVAL_MODES
        ):
            raise ThreadError(
                f"approval_mode {self.approval_mode!r} is not one of "
                f"{_ACP_BRIDGE_APPROVAL_MODES}",
                harness=self.name,
                approval_mode=self.approval_mode,
            )
        if self.third_party_acp_bridge:
            if (
                self.package_name is None
                or not self.package_name.strip()
                or self.package_name != self.package_name.strip()
            ):
                raise ThreadError(
                    "ACP_BRIDGE_UNPINNED: third-party ACP bridge bindings must "
                    "declare a non-empty package_name without leading or trailing "
                    "whitespace",
                    harness=self.name,
                )
            if _EXACT_VERSION_PIN_RE.fullmatch(self.version_range.strip()) is None:
                raise ThreadError(
                    "ACP_BRIDGE_UNPINNED: third-party ACP bridge bindings must "
                    "pin an exact version '==X.Y.Z' (floating ranges are refused)",
                    harness=self.name,
                    version_range=self.version_range,
                )
            if self.package_digest is None:
                raise ThreadError(
                    "ACP_BRIDGE_UNPINNED: third-party ACP bridge bindings must "
                    "pin a cryptographic package_digest",
                    harness=self.name,
                    package_name=self.package_name,
                )
            if self.approval_mode is None:
                raise ThreadError(
                    "ACP_BRIDGE_UNPINNED: third-party ACP bridge bindings must "
                    "record an explicit approval_mode",
                    harness=self.name,
                    package_name=self.package_name,
                )
        if self.verified_at is not None and not self.verified:
            raise ThreadError(
                "the row carries a verification date without a verification "
                "claim — mark verified=True or drop the date",
                harness=self.name,
                verified_at=self.verified_at,
            )

    def verify_package_digest(self, artifact_path: Path | str) -> str:
        """Verify an installed bridge artifact against ``package_digest`` (#311).

        Fails closed when ``package_digest`` is unset, when ``artifact_path``
        cannot be read as a regular file, or when the computed digest does not
        match the pinned digest in constant time.
        """
        if self.package_digest is None:
            raise ThreadError(
                "ACP_BRIDGE_UNPINNED: cannot verify artifact without a pinned package_digest",
                harness=self.name,
            )
        algo, expected_hex = self.package_digest.split(":", 1)
        target = Path(artifact_path)
        try:
            if not target.is_file():
                raise OSError("artifact path is not a regular file")
            hasher = hashlib.new(algo)
            with target.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    hasher.update(chunk)
        except OSError as exc:
            raise ThreadError(
                "ACP_BRIDGE_ARTIFACT_UNREADABLE: bridge artifact could not be read",
                harness=self.name,
                error_type=type(exc).__name__,
            ) from exc
        actual_hex = hasher.hexdigest()
        actual_digest = f"{algo}:{actual_hex}"
        if not hmac.compare_digest(actual_hex, expected_hex):
            raise ThreadError(
                "ACP_BRIDGE_DIGEST_MISMATCH: bridge artifact digest does not match pin",
                harness=self.name,
                expected=self.package_digest,
                actual=actual_digest,
            )
        return actual_digest

    def command_for(self, context: BindingContext) -> tuple[str, ...]:
        return self.argv_factory(context)

    def env_for(self, context: BindingContext) -> dict[str, str]:
        """Build thread markers plus values named by this binding's allowlist.

        Ambient inheritance is deliberately not supported: only the row's
        declared names cross the sandbox boundary. App-state roots use their
        vendor defaults when the operator has not supplied an override.
        """
        env = dict(self.env_factory(context)) if self.env_factory is not None else {}
        for name in self.env_allowlist:
            value = _default_allowlisted_env_value(name)
            if value is not None:
                env[name] = value
        return env

    async def verify_installed_version(
        self,
        sandbox: Sandbox,
        *,
        binary: str,
        env: dict[str, str] | None = None,
    ) -> str | None:
        """Probe the installed CLI in a disposable sandbox before launch.

        A mismatch refusal names the observed version *in its message* — the
        string the CLI prints unescaped as rich markup — so the token it
        quotes is the one the gate itself parsed: the first dotted ``X.Y.Z``
        triple anywhere in the probe output, read by the same parser
        (:func:`~paa.evals.harnesses.parse_reported_version`) the range
        check decides on. Digits and dots only, by construction of the
        match, so no bracket from the output can ride into the message; the
        raw output keeps riding in the error's details, exactly where it
        always has.
        """
        if not self.version_range:
            return None
        from paa.evals.harnesses import parse_reported_version, version_in_range

        with tempfile.TemporaryDirectory(prefix="paa-harness-version-") as scratch:
            try:
                result = await sandbox.run(
                    SandboxSpec(
                        command=(binary, *self.version_args),
                        workspace_path=Path(scratch),
                        env=dict(env or {}),
                        timeout_seconds=10.0,
                        memory_mb=512,
                    )
                )
            except Exception as exc:
                raise ThreadError(
                    "harness version probe could not run in the selected sandbox",
                    harness=self.name,
                    error_type=type(exc).__name__,
                ) from exc

        output = (result.stdout + "\n" + result.stderr).strip()
        if result.timed_out:
            raise ThreadError(
                "harness version probe timed out", harness=self.name, timeout_seconds=10
            )
        if result.exit_code != 0:
            raise ThreadError(
                "harness version probe exited unsuccessfully",
                harness=self.name,
                exit_code=result.exit_code,
            )
        try:
            observed = parse_reported_version(output)
        except ValueError as exc:
            raise ThreadError(
                "harness version probe returned no parseable version",
                harness=self.name,
                version_range=self.version_range,
            ) from exc
        # The gate receives the parsed token itself: the first X.Y.Z triple
        # of a bare triple is the triple, so this is the same decision the
        # raw output would have produced — and the refusal below quotes, by
        # construction, the exact version the range was checked against.
        if not version_in_range(observed, self.version_range):
            message = (
                f"installed {self.name!r} harness version {observed} is "
                f"outside the verified range {self.version_range}; update "
                "the CLI to a version in that range and retry"
            )
            raise ThreadError(
                message,
                harness=self.name,
                version_range=self.version_range,
                observed=observed,
                actual=output[:160],
                hint=f"required version range: {self.version_range}",
            )
        return output

    def ensure_facts_verified(self) -> None:
        """Refuse to launch a row whose vendor facts are not verified (ADR-0060 §5).

        The launch-time gate behind ``get_binding(..., require_verified=True)``:
        a binding that cannot name when its argv, env and version facts were
        checked against an installed CLI does not get to spawn a child on
        assumptions. The refusal is *named* so the journal — and the
        operator — can find every one of them.
        """
        if self.verified:
            return
        raise ThreadError(
            "HARNESS_FACTS_UNVERIFIED: the binding's vendor facts carry no "
            "verification marker — refusing to launch under require_verified",
            harness=self.name,
            verified=self.verified,
            verified_at=self.verified_at,
        )

    def ensure_backend_can_run(self, sandbox: Sandbox) -> None:
        """Refuse a host-path-bound binding on a backend that hides host paths.

        The check is the backend's own declared isolation, not a backend
        name list: any backend at namespace-or-stronger isolation runs the
        child in a filesystem view the host install is not part of. A
        binding whose argv does not name host paths is unaffected, and so
        is every backend below namespace isolation (the host process).
        """
        if not self.host_path_argv:
            return
        if not sandbox.isolation_level.is_real_containment:
            return
        raise ThreadError(
            f"the {self.name!r} harness runs from the host install, which the "
            f"{sandbox.name!r} sandbox ({sandbox.isolation_level.name} isolation) "
            "cannot see: its argv names host paths and the child would fail "
            "to start inside that filesystem view; select the process backend "
            "with PAA_SANDBOX__BACKEND=subprocess or use a container-visible "
            "harness binding",
            harness=self.name,
            sandbox=sandbox.name,
            isolation_level=sandbox.isolation_level.name,
            hint="PAA_SANDBOX__BACKEND=subprocess",
        )


#: ``fake-alpha``: the harness a thread starts on in the swap demo.
FAKE_ALPHA = HarnessBinding(
    name="fake-alpha",
    description=(
        "offline fake harness: opens the work — one notes line, one file "
        "edit in the workspace"
    ),
    argv_factory=lambda context: _fake_argv("fake-alpha"),
    env_factory=_marker_env,
    host_path_argv=True,
    verified=True,  # repo-owned facts: every run of this module's suite re-verifies them
)

#: ``fake-beta``: the harness the thread swaps to mid-task.
FAKE_BETA = HarnessBinding(
    name="fake-beta",
    description=(
        "offline fake harness: continues the work — appends to the same "
        "notes and the same file the alpha stint left"
    ),
    argv_factory=lambda context: _fake_argv("fake-beta"),
    env_factory=_marker_env,
    host_path_argv=True,
    verified=True,
)


#: ``claude-code``: Anthropic Claude Code at the CI pin (``@2.1.333`` — the
#: version ``.github/workflows/eval-integration.yml`` installs), verified
#: 2026-12-18 against the installed CLI: ``claude --version`` → ``2.1.333
#: (Claude Code)``; the help carries ``-p/--print``, ``--output-format``
#: (text|json|stream-json), ``--allowedTools``/``--disallowedTools``,
#: ``--permission-mode`` (``acceptEdits`` among the choices),
#: ``--mcp-config``, ``-r/--resume``. No ``acp`` subcommand exists, so
#: ``command`` is the honest kind and the cap is T1 (ADR-0060: the gate
#: for T2 is an integration test, not a help line). Auth: the ``--bare``
#: doc states auth is strictly ``ANTHROPIC_API_KEY`` or an apiKeyHelper —
#: that one name is the allowlist.
CLAUDE_CODE = HarnessBinding(
    name="claude-code",
    description=(
        "Anthropic Claude Code (CI pin 2.1.333): one-shot non-interactive "
        "segment — JSON result, edits auto-accepted; ACP not spoken, "
        "command binding, tier cap T1"
    ),
    argv_factory=_claude_argv,
    env_factory=_marker_env,
    host_path_argv=True,
    env_allowlist=("ANTHROPIC_API_KEY",),
    version_range="==2.1.333",
    evidence_tier_cap="T1",
    known_bypass_paths=(
        "native shell tool (Bash) executes host commands the recorder does not see",
        "network egress: the model API and any URL a tool fetches leave unmediated",
        "package managers reachable through the native shell (npm, pip)",
        (
            "if driven via ACP, client advertises fs.readTextFile only; writes and terminals are "
            "unmediated unless the agent asks permission "
            "(CLI posture: --permission-mode acceptEdits)"
        ),
    ),
    verified=True,
    verified_at="2026-12-18",
)

#: ``codex``: OpenAI Codex CLI, verified 2026-12-18 against the installed
#: CLI: ``codex --version`` → ``codex-cli 0.179.0``; the non-interactive
#: surface is ``codex exec`` (``--json`` JSONL events, ``-o/--output-last-
#: message``, ``-s/--sandbox read-only|workspace-write|danger-full-access``,
#: ``-C/--cd``, ``--skip-git-repo-check``, ``--ephemeral``) plus ``exec
#: resume``/``exec fork``. No ``acp`` subcommand (help grep) — ``command``
#: is the honest kind, cap T1. Auth/config names, from ``codex login
#: --help`` and the ``exec`` config docs: ``OPENAI_API_KEY`` (the
#: ``--with-api-key`` example reads it via ``printenv``) and
#: ``CODEX_HOME``.
#:
#: 2026-12-23 addendum (updated 2026-12-28, Issue #421), per ADR-0060 §5
#: (facts are verified per installed version, and this comment is the
#: verification record): ``_codex_argv`` guards and rejects
#: ``context.approve_for_me`` (``--approve-for-me``). That flag's presence
#: in the installed codex-cli 0.179.0 help has NOT been re-verified:
#: neither the 2026-12-23 environment nor the 2026-12-28 environment had a
#: ``codex`` binary on PATH (``command -v codex`` → not found, so no
#: ``codex exec --help`` could be read). Accordingly, ``approve_for_me=True``
#: now fails closed with ``HARNESS_FACTS_UNVERIFIED`` instead of emitting an
#: unverified flag under a ``verified=True`` row. The unconditional flags,
#: version pin, and env allowlist remain the 2026-12-18 probe's facts;
#: re-probe ``codex exec --help`` on an installed 0.179.0 before enabling
#: the opt-in branch.
CODEX = HarnessBinding(
    name="codex",
    description=(
        "OpenAI Codex CLI 0.179.0: one-shot codex exec segment — JSONL "
        "events, codex's own sandbox posture; no ACP subcommand, command "
        "binding, tier cap T1"
    ),
    argv_factory=_codex_argv,
    env_factory=_marker_env,
    host_path_argv=True,
    env_allowlist=("OPENAI_API_KEY", "CODEX_HOME"),
    version_range="==0.179.0",
    evidence_tier_cap="T1",
    known_bypass_paths=(
        "native shell executes inside codex's own sandbox policy, which PAA does not witness",
        "network egress: the model API and any URL a tool fetches leave unmediated",
        "package managers reachable through the model's shell (npm, pip)",
        (
            "if driven via ACP, client advertises fs.readTextFile only; writes and terminals are "
            "unmediated unless the agent asks permission (CLI posture: -s workspace-write default; "
            "--approve-for-me opt-in unverified on codex-cli 0.179.0, #421)"
        ),
    ),
    verified=True,
    verified_at="2026-12-18",
)

#: ``opencode``: OpenCode, verified 2026-12-18 against the installed CLI:
#: ``opencode --version`` → ``1.19.6``; the non-interactive surface is
#: ``opencode run`` (``--format default|json``, ``-s/--session``,
#: ``--auto``). The help DOES list ``opencode acp`` — "start ACP (Agent
#: Client Protocol) server" — so the CLI speaks ACP; but PAA-side
#: mediation against it is not integration-proven, and ADR-0060 §5 asks
#: for the field names checked against the live spec *and* the installed
#: CLI before any T2 claim — so the row stays a command binding capped at
#: T1, with the ``acp`` surface as the named upgrade path. Env: the
#: help's only env names are the attach-time basic-auth pair
#: (``OPENCODE_SERVER_USERNAME``/``OPENCODE_SERVER_PASSWORD``), names
#: this command binding does not need; the allowlist instead carries
#: the four XDG state-root names (``XDG_CONFIG_HOME``/``XDG_DATA_HOME``/
#: ``XDG_STATE_HOME``/``XDG_CACHE_HOME``) — not names the CLI's help
#: documents, but the OS-convention vendor state directories opencode
#: keeps its config, auth and cache under, deliberately allowlisted so
#: a host-installed CLI reuses its own login without inheriting the
#: operator's entire home or ambient environment. Model credentials
#: still ride opencode's own provider store (``opencode providers``).
OPENCODE = HarnessBinding(
    name="opencode",
    description=(
        "OpenCode 1.19.6: one-shot opencode run segment — JSON events; "
        "speaks ACP (opencode acp) but mediation is not integration-proven, "
        "command binding, tier cap T1"
    ),
    argv_factory=_opencode_argv,
    env_factory=_opencode_env,
    host_path_argv=True,
    env_allowlist=(
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
    ),
    version_range=">=1.19.6,<3.0.0",
    evidence_tier_cap="T1",
    known_bypass_paths=(
        "native shell tool executes host commands the recorder does not see",
        "network egress: the configured provider API and any URL a tool fetches leave unmediated",
        "package managers reachable through the native shell (npm, pip)",
        (
            "ACP client advertises fs.readTextFile only; opencode acp writes and terminals are "
            "unmediated unless the agent asks permission (approval posture: unverified — "
            "opencode acp 1.19.6's permission ask for a write was not exercised against the "
            "pinned build, #304)"
        ),
    ),
    verified=True,
    verified_at="2026-12-18",
)

#: ``opencode-acp``: OpenCode's native ACP server entrypoint (``opencode acp``),
#: sharing the verified 1.19.6 facts, XDG allowlist, bypass paths, and T1 cap
#: with ``OPENCODE`` until live ACP mediation is integration-proven (ADR-0060 §5).
OPENCODE_ACP = HarnessBinding(
    name="opencode-acp",
    description=(
        "OpenCode 1.19.6: native ACP server (opencode acp); "
        "mediation is not yet integration-proven, tier cap T1"
    ),
    argv_factory=_opencode_acp_argv,
    env_factory=_marker_env,
    host_path_argv=True,
    env_allowlist=OPENCODE.env_allowlist,
    version_range=OPENCODE.version_range,
    evidence_tier_cap=OPENCODE.evidence_tier_cap,
    known_bypass_paths=OPENCODE.known_bypass_paths,
    verified=OPENCODE.verified,
    verified_at=OPENCODE.verified_at,
)

#: ``fake-recorded``: the offline fake harness whose contained runs are
#: proven under the recorder — the repo-owned T3 row (INV-07, ADR-0060 §5).
#: Its argv is deliberately the ``fake-alpha`` fixture (offline,
#: deterministic, host-interpreter): the row's distinguishing fact is not
#: the script's behaviour but the evidence claim — runs of this argv
#: through the live SandboxSession under ``RecorderCore`` (flight record +
#: observe bundle) are integration-proven to attest T3, and the proof is
#: the test that runs them
#: (``tests/agents/test_command_adapter_recorder.py``), which re-verifies
#: the row's facts on every run of the suite the way the other fakes'
#: repo-owned facts are re-verified. A cap is the tier the binding can
#: *prove*; this row's proof exists, the T1-capped rows' does not.
FAKE_RECORDED = HarnessBinding(
    name="fake-recorded",
    description=(
        "offline fake harness: the recorder-contained run — the fake-alpha "
        "fixture under the live SandboxSession + flight record + observe "
        "bundle, integration-proven; command binding, tier cap T3"
    ),
    argv_factory=lambda context: _fake_argv("fake-alpha"),
    env_factory=_marker_env,
    host_path_argv=True,
    evidence_tier_cap="T3",
    verified=True,  # repo-owned facts: the recorder integration test re-proves them
)


def _codex_acp_argv(context: BindingContext) -> tuple[str, ...]:
    """Fail-closed resolver for the unpinned ``codex-acp`` adapter (#303)."""
    from paa.acp.codex import resolve_codex_acp_command

    return resolve_codex_acp_command()


#: ``codex-acp``: unverified fail-closed placeholder for the Codex ACP bridge
#: (#303). Per ADR-0060 §5, no third-party npm/Go version or SHA-256 digest is
#: fabricated here: ``verified=False`` refuses launch under ``require_verified``,
#: and :func:`paa.acp.codex.resolve_codex_acp_command` refuses launch until both
#: version and SHA-256 digest pins are verified against an actual release.
#: The verified ``codex`` command binding remains the fallback.
CODEX_ACP = HarnessBinding(
    name="codex-acp",
    description=(
        "Codex ACP adapter (unpinned/unverified — ADR-0060 §5 fail-closed placeholder; "
        "use 'codex' exec fallback until version and SHA-256 digest are verified)"
    ),
    argv_factory=_codex_acp_argv,
    env_factory=_marker_env,
    host_path_argv=True,
    env_allowlist=("OPENAI_API_KEY", "CODEX_HOME"),
    version_range="",
    evidence_tier_cap="T1",
    known_bypass_paths=(
        (
            "adapter package version and SHA-256 digest are unpinned and unverified; "
            "fails closed under require_verified and resolve_codex_acp_command (ADR-0060 §5)"
        ),
        (
            "ACP client advertises fs.readTextFile only; writes and terminals are unmediated "
            "unless the agent asks permission (approval posture: unverified — codex-acp is "
            "unpinned and unverified, #303, #304)"
        ),
        "network egress: the model API and any URL a tool fetches leave unmediated",
    ),
    verified=False,
    verified_at=None,
)

#: The registry itself. Grow-by-one-row: adding a real harness is a named
#: binding here plus whatever facts its row can verify — nothing else in
#: the control plane changes.
_REGISTRY: dict[str, HarnessBinding] = {
    FAKE_ALPHA.name: FAKE_ALPHA,
    FAKE_BETA.name: FAKE_BETA,
    FAKE_RECORDED.name: FAKE_RECORDED,
    CLAUDE_CODE.name: CLAUDE_CODE,
    CODEX.name: CODEX,
    CODEX_ACP.name: CODEX_ACP,
    OPENCODE.name: OPENCODE,
    OPENCODE_ACP.name: OPENCODE_ACP,
}


def known_harnesses() -> tuple[str, ...]:
    """Every binding name the registry holds, sorted for stable output."""
    return tuple(sorted(_REGISTRY))


def get_binding(name: str, *, require_verified: bool = False) -> HarnessBinding:
    """The binding registered under ``name``, or a refusal naming the options.

    An unknown harness is an operator typo, and the refusal lists what
    *is* registered so the correction is one edit away — a bare "not
    found" would send the operator digging for the registry by hand.

    ``require_verified=True`` adds the launch-time gate ADR-0060 §5 asks
    for: a row whose facts carry no verification marker is refused with
    the named refusal ``HARNESS_FACTS_UNVERIFIED`` *before* any launch
    path sees it, so a caller that gates on verification never has to
    remember to re-check the row it got back.
    """
    binding = _REGISTRY.get(name)
    if binding is None:
        raise ThreadError(f"unknown harness {name!r}", known=known_harnesses())
    if require_verified:
        binding.ensure_facts_verified()
    return binding

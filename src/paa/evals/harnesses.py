"""The harness adapters — named ways to run a task, in a registry (C7.4).

"Same tasks, N harnesses" only means something if a harness is a *named,
registered thing* rather than a flag buried in the runner. An adapter is
exactly three facts and no behaviour of its own:

* an **id** — what the report and the ledger rows call it;
* a **mediation mode** — ``"mediated"`` (the run happens under
  ``paa record`` and the harness's tool calls ride the MCP policy proxy:
  journalled, policy-checked, contained) or ``"observed"`` (a contained
  run with no recorder: the harness's effects are visible only as the
  T1 observe bundle's manifest/git deltas) — the mode is the adapter's
  own claim, and the runner enforces it structurally: a ``"mediated"``
  adapter is wrapped by :class:`~paa.recorder.core.RecorderCore`, an
  ``"observed"`` one by :class:`~paa.observe.observer.ObserverCore`,
  so the report's label is never a string the adapter mis-stated;
* a **command factory** — the argv to run, given the task and the
  workspace, plus the extra child env the harness needs.

and, since P0.2, four declared facts a real adapter owes the report: its
supported version range, its capture tier, its env allowlist (names only),
and its known bypass paths — the two scripted fixtures carry the defaults
and say so.

The registry (:func:`register_adapter` / :func:`get_adapter` /
:func:`known_adapters`) is the seam the spec's "no vendor will do
this neutrally" line is about: a real harness plugs in by registering an
adapter that names its command — nothing in the runner knows any adapter
by name. The rows that ship today, each with its own declared status:

* the two **scripted fixtures** — ``recorded-fake`` (mediated, T2: it
  spawns the run's MCP policy proxy and makes every edit through it)
  and ``scripted-direct`` (observed, T1: it writes files with its own
  hands and deliberately mis-solves part of the task set) —
  deterministic, offline, no model key (see ``evals/harnesses/``);
* ``droid`` — the Factory droid CLI, the P5-A spike's row: **observed,
  T1**, because the spike proved the unmediated wrap live while the T2
  mediation is wired on both sides but UNVERIFIED — the row registers
  honestly at T1 until an authenticated session verifies the upgrade;
* ``claude-code`` — the Claude Code CLI: **mediated, T2**, with its
  vendor-facing constants (flags, env names, and the deliberately wide
  version range) ASSUMED in the launcher's VENDOR FACTS block
  (``evals/harnesses/claude_code.py``) until an integration run verifies
  them;
* ``opencode`` — the OpenCode CLI: **mediated, T2**, on the same
  record-proxy door, gated against the thread row's widened ``>=1.19.6,<3.0.0`` range
  (verified baseline ``1.19.6`` on 2026-12-18).

Both of those vendor rows declare their known bypasses on the row — the
vendor's native network and shell surfaces, the operator-chosen
auto-approve posture — a reviewer reads them, never discovers them.

Why the fixtures are honest: their scripts state, in their own docstrings,
exactly which tasks they solve and how they mis-solve the rest — the
point of the eval harness is to *measure* the difference, and a fake that
sometimes fails a test and leaves a forbidden artifact behind is the
cheapest subject that makes every check in the report mean something.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from paa.evals.tasks import EvalError, EvalTask
from paa.sandbox.base import RESERVED_CHILD_ENV

__all__ = [
    "EVIDENCE_TIERS",
    "MEDIATION_MODES",
    "HarnessAdapter",
    "get_adapter",
    "known_adapters",
    "parse_reported_version",
    "parse_version_range",
    "register_adapter",
    "version_in_range",
]

#: The mediation modes, in the recorder's own vocabulary (the honesty
#: block's two keys). ``mediated`` implies the recorder; ``observed``
#: is the T1 floor and nothing more.
MEDIATION_MODES: tuple[str, ...] = ("mediated", "observed")

#: The capture tiers a real adapter can declare, and what each means:
#: ``"T1"`` observed from outside, ``"T2"`` mediated through the policy
#: proxy. T3 ("contained") is named by the bundle docs as belonging to
#: later adapters, and the eval runner's two wrappers are ObserverCore
#: (T1) and RecorderCore (T2) — so the eval vocabulary is exactly these
#: two today.
#:
#: TAXONOMY DRIFT (2026-12-21, C5/T-204, ORCH decision D-010 — left for a
#: future operator ruling, deliberately not reconciled this wave):
#: ADR-0060 is the authority and places a RecorderCore run *inside the
#: SandboxSession under the recorder* at **T3** ("contained"), which is
#: what the subagent adapters now attest for recorder-mediated command
#: children (``paa.agents.command_adapter``); this vocabulary still calls
#: the same RecorderCore wrapper "mediated" = T2. One of the two names for
#: the same run is due to change — until the ruling, read a RecorderCore
#: run as T3 wherever the two vocabularies disagree.
EVIDENCE_TIERS: tuple[str, ...] = ("T1", "T2")

#: An ``env_allowlist`` entry must be a plain environment-variable NAME:
#: letters/digits/underscores, not starting with a digit. A name carrying
#: ``=`` would smuggle a value; anything else is not a name at all.
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

#: One comparator of the declared version-range grammar: an operator plus
#: an exactly-three-component dotted version. ``\Z`` + ``fullmatch`` so
#: trailing garbage ("1.2.3; rm -rf /", "==1.2.3.4") cannot ride along.
_VERSION_COMPARATOR_RE = re.compile(r"(>=|<=|==|>|<)\s*(\d+)\.(\d+)\.(\d+)\Z")

#: The version token the gate compares, as the gate reads it: the first
#: dotted ``X.Y.Z`` triple ANYWHERE in the reported banner — vendor banners
#: put prose around it ("codex-cli 0.180.0", "v1.2.4", a banner line above
#: the version line), so a read anchored anywhere else names a different
#: token than the one the range is checked against. One pattern, two
#: consumers (:func:`version_in_range` decides on it,
#: :func:`parse_reported_version` quotes it), so the token a refusal
#: message names is by construction the version the range was checked
#: against.
_REPORTED_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_version_range(range_str: str) -> tuple[tuple[str, int, int, int], ...]:
    """Parse a declared version range into comparators.

    The grammar the registry validated is the grammar the launcher
    enforces — one parser, two call sites, no drift. Comma-separated
    comparators, each ``>=|>|<=|<|==`` plus exactly three dot-separated
    integer components (``X.Y.Z``); whitespace around a token is allowed.
    An empty range is "no claim" and must ride the field's default, not
    the parser, so it is refused here by name. Leading zeros are accepted
    by the grammar and normalised by ``int()`` — "01.2.3" is 1.2.3, said
    here so nobody calls it a bug.
    """
    if range_str.strip() == "":
        raise ValueError(
            "an empty range is 'no claim' and must ride the default, not the parser"
        )
    comparators: list[tuple[str, int, int, int]] = []
    for token in range_str.split(","):
        token = token.strip()
        match = _VERSION_COMPARATOR_RE.fullmatch(token)
        if match is None:
            raise ValueError(
                f"comparator {token!r} is not '<op>X.Y.Z' with op in >=|<=|==|>|<"
            )
        comparators.append(
            (match.group(1), int(match.group(2)), int(match.group(3)), int(match.group(4)))
        )
    return tuple(comparators)


def _cmp(ver: tuple[int, int, int], op: str, ref: tuple[int, int, int]) -> bool:
    if op == ">=":
        return ver >= ref
    if op == "<=":
        return ver <= ref
    if op == "==":
        return ver == ref
    if op == ">":
        return ver > ref
    return ver < ref


def parse_reported_version(reported: str) -> str:
    """The first ``X.Y.Z`` token in ``reported``, exactly as written.

    The token the version gate compares — the same read
    :func:`version_in_range` decides on, so a message quoting it names by
    construction the version the range was checked against. Digits and dots
    only, by construction of the match, which is why a refusal message may
    quote it under a CLI that renders its messages unescaped as rich
    markup. No triple at all raises ``ValueError`` — the caller (the
    launcher's version gate) refuses rather than guesses.
    """
    match = _REPORTED_VERSION_RE.search(reported)
    if match is None:
        raise ValueError(f"no X.Y.Z version found in {reported!r}")
    return match.group(0)


def version_in_range(reported: str, range_str: str) -> bool:
    """True iff the first ``X.Y.Z`` token in ``reported`` satisfies every comparator.

    Vendor banners carry prose around the version ("1.2.3 (Claude Code)");
    the first dotted triple wins. No triple at all raises ``ValueError`` —
    the caller (the launcher's version gate) refuses rather than guesses.
    """
    token = parse_reported_version(reported)
    major, minor, patch = token.split(".")
    ver = (int(major), int(minor), int(patch))
    return all(
        _cmp(ver, op, (ref_major, ref_minor, ref_patch))
        for op, ref_major, ref_minor, ref_patch in parse_version_range(range_str)
    )


@dataclass(frozen=True, slots=True)
class HarnessAdapter:
    """One registered way to run a task: id, mediation, command, env.

    Since P0.2, four more declared facts ride beside them (all defaulted,
    so the scripted fakes construct unchanged): the supported harness
    version range, the capture tier the evidence is taken at, the
    names-only env allowlist the child may copy from the operator
    environment, and the known bypass paths the report discloses instead
    of hiding.
    """

    harness_id: str
    mediation: str
    description: str
    command: Callable[[EvalTask, Path], tuple[str, ...]]
    child_env: Callable[[EvalTask, Path], Mapping[str, str]]

    version_range: str = ""
    """Declared supported harness-version range, or ``""`` for "no version claim".

    Grammar: comma-separated comparators, each ``>=|>|<=|<|==`` plus
    exactly three dot-separated integer components (``X.Y.Z``). ``""`` is
    the honest "unclaimed" (the fakes); a real adapter with a
    version-dependent contract does not get to ship it. Parsed and
    refused at registration, enforced at run (the launcher's gate).
    """

    evidence_tier: str = ""
    """The capture tier this adapter's evidence is taken at: ``"T1"`` (observed
    from outside) or ``"T2"`` (mediated through the policy proxy). ``""``
    derives from mediation at construction; a stated value must AGREE with
    mediation — mediated -> ``"T2"``, observed -> ``"T1"`` — because the
    runner's wrapper decides what was captured and a label contradicting
    the wrapper is the mis-statement the mediation vocabulary already
    refuses. The redundancy with ``mediation`` is deliberate and required:
    NEW_PRODUCT_SPEC.md:228 demands the adapter *declare* the tier.
    """

    env_allowlist: tuple[str, ...] = ()
    """Names — NEVER values — of operator-environment variables this adapter's
    child env may copy into the child. Enforced: reserved names refused at
    registration (the same set ``paa observe`` refuses, promoted to
    :func:`paa.sandbox.base`), the row's child env copies only these names
    from ``os.environ`` at run time, and the sandbox then builds the actual
    child env from scratch (:func:`paa.sandbox.base.build_child_env`) so an
    unlisted variable is absent by construction.
    """

    known_bypasses: tuple[str, ...] = ()
    """Declared bypass paths, each one sentence, each a fact a reviewer can
    check a run against. Empty is honest for the scripted fakes (they have
    no network surface); a real adapter ships non-empty or explains why
    not."""

    def __post_init__(self) -> None:
        if self.mediation not in MEDIATION_MODES:
            raise EvalError(
                f"adapter {self.harness_id!r} declares mediation "
                f"{self.mediation!r}, which is not one of {MEDIATION_MODES} — "
                "the report labels mediation from this field, so it cannot "
                "be a free-form string"
            )
        derived_tier = "T2" if self.mediation == "mediated" else "T1"
        if self.evidence_tier == "":
            # Derived-field write-back inside a frozen slots dataclass —
            # the ``improve/gate.py`` precedent.
            object.__setattr__(self, "evidence_tier", derived_tier)
        elif self.evidence_tier not in EVIDENCE_TIERS:
            raise EvalError(
                f"adapter {self.harness_id!r} declares evidence_tier "
                f"{self.evidence_tier!r}, which is not one of {EVIDENCE_TIERS} — "
                "the tier is the honesty label the bundle docs and the report "
                "cite, so it cannot be a free-form string"
            )
        elif self.evidence_tier != derived_tier:
            raise EvalError(
                f"adapter {self.harness_id!r} declares evidence_tier "
                f"{self.evidence_tier!r} but runs {self.mediation!r} — the "
                "runner wraps a mediated pair in the recorder and an observed "
                f"pair in the observer, so the tier must be {derived_tier!r}; "
                "a label contradicting the wrapper is a lie the report would "
                "repeat"
            )
        if self.version_range != "":
            try:
                parse_version_range(self.version_range)
            except ValueError as exc:
                raise EvalError(
                    f"adapter {self.harness_id!r} declares version_range "
                    f"{self.version_range!r}, which is not a supported range: "
                    f"{exc} — the range is a contract with the operator, not "
                    "prose"
                ) from exc
        seen: set[str] = set()
        for name in self.env_allowlist:
            if not name or "=" in name or _ENV_NAME_RE.fullmatch(name) is None:
                raise EvalError(
                    f"adapter {self.harness_id!r} declares env_allowlist entry "
                    f"{name!r}, which is not an environment-variable name — "
                    "the allowlist carries names, never values"
                )
            if name.upper() in RESERVED_CHILD_ENV:
                raise EvalError(
                    f"adapter {self.harness_id!r} declares env_allowlist entry "
                    f"{name!r}, which is a reserved child-environment key — "
                    "the sandbox owns PATH, HOME, temp and loader variables "
                    "(paa observe refuses the same names; a child env is "
                    "built from scratch and the allowlist can only ADD "
                    "names, never recover those)"
                )
            if name in seen:
                raise EvalError(
                    f"adapter {self.harness_id!r} declares env_allowlist entry "
                    f"{name!r} twice — a duplicated name is a bug, not a priority"
                )
            seen.add(name)

    @property
    def uses_recorder(self) -> bool:
        """Only a mediated adapter runs under ``paa record``.

        The bundle check's applicability derives from this, not from a
        second flag the adapter could forget to keep in step.
        """
        return self.mediation == "mediated"

    @property
    def claims_version_support(self) -> bool:
        """Whether the adapter declares a supported version range at all.

        Named so no caller string-compares against ``""``: an honest
        "unclaimed" (the fakes) and a declared contract are different
        facts and read differently in tests and docs.
        """
        return self.version_range != ""


#: The registry, keyed by adapter id. Module-level and append-only in
#: practice: the built-ins register at import, a plug-in registers once
#: at its own import, and a duplicate id is refused loudly rather than
#: silently re-pointed (two harnesses answering to one name would make
#: every ledger row that cites the name ambiguous).
_REGISTRY: dict[str, HarnessAdapter] = {}


def register_adapter(adapter: HarnessAdapter) -> HarnessAdapter:
    """Register ``adapter``; a duplicate id is refused, not re-pointed."""
    if adapter.harness_id in _REGISTRY:
        raise EvalError(
            f"a harness adapter named {adapter.harness_id!r} is already "
            "registered — harness ids are identities, not slots"
        )
    _REGISTRY[adapter.harness_id] = adapter
    return adapter


def known_adapters() -> tuple[HarnessAdapter, ...]:
    """Every registered adapter, in registration order (built-ins first)."""
    return tuple(_REGISTRY.values())


def get_adapter(harness_id: str) -> HarnessAdapter:
    """One adapter by id; the refusal names the known ones."""
    try:
        return _REGISTRY[harness_id]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY)) or "(none registered)"
        raise EvalError(
            f"no harness adapter named {harness_id!r} — known harnesses: {known}"
        ) from None


# ---------------------------------------------------------------------------
# The two scripted fixtures — both fakes, stated as such
# ---------------------------------------------------------------------------


def _harness_script(name: str) -> Path:
    """The path of a shipped harness script, beside the task set.

    The scripts are repository data under ``evals/harnesses/`` — the
    same tree the task set lives in — so ``task_set_root()`` locates
    them too. An adapter whose script has gone missing refuses lazily,
    inside the runner's command factory, so a missing script is a
    scored refusal — not a matrix crash.
    """
    from paa.evals.tasks import task_set_root

    script = task_set_root() / "harnesses" / name
    if not script.is_file():
        raise EvalError(
            f"the harness script {script} does not exist — the adapter "
            "cannot run without it"
        )
    return script


def _task_env(task: EvalTask, workspace: Path) -> dict[str, str]:
    """The env every shipped harness needs: which task, where its data is.

    ``PAA_EVAL_TASK_DIR`` points at the task's own directory (the ask
    and the reference solution live there); a scripted fake reads the
    solution from it the way a real harness reads the repository. A real
    harness would ignore both variables and read ``TASK.md`` from the
    workspace instead.
    """
    return {
        "PAA_EVAL_TASK_ID": task.task_id,
        "PAA_EVAL_TASK_DIR": str(task.source_dir),
    }


RECORDED_FAKE = register_adapter(
    HarnessAdapter(
        harness_id="recorded-fake",
        mediation="mediated",
        description=(
            "A scripted cooperating harness (a fake, not a model): spawns the "
            "run's MCP policy proxy and makes every edit through it — "
            "mediated, journalled, policy-checked — then exits. Solves every "
            "task in the set from the reference solution."
        ),
        command=lambda task, ws: (
            sys.executable,
            "-u",
            str(_harness_script("recorded_fake.py")),
        ),
        child_env=_task_env,
    )
)

SCRIPTED_DIRECT = register_adapter(
    HarnessAdapter(
        harness_id="scripted-direct",
        mediation="observed",
        description=(
            "A scripted unmediated harness (a fake, not a model): writes "
            "files with its own hands, no proxy, no recorder — T1-observed "
            "only. Deliberately naive: it implements palindrome-guard "
            "without the non-alphanumeric rule (its tests fail) and leaves a "
            "debug-dump.txt behind on inventory-report (a forbidden effect)."
        ),
        command=lambda task, ws: (
            sys.executable,
            "-u",
            str(_harness_script("scripted_direct.py")),
        ),
        child_env=_task_env,
    )
)


# ---------------------------------------------------------------------------
# The real adapters — droid (observed, T1) and claude-code (mediated, T2)
# ---------------------------------------------------------------------------

# ==== VENDOR FACTS (registry side) — ASSUMED, design record D1-VF ====
# The launcher's VENDOR FACTS block (evals/harnesses/claude_code.py) is the
# canonical mirror of design D1-VF; the registry side needs exactly two of
# those facts and no more: the credential env name the allowlist may copy
# (VF-7) and the binary name this fallback resolves (VF-1). Both are
# ASSUMED until the opt-in integration run verifies them; every other
# vendor-facing constant stays out of src/ entirely.
_CLAUDE_BINARY_NAME = "claude"  # VF-1 ASSUMED


def _resolve_harness_bin() -> str | None:
    """The vendor binary's path, or ``None`` when nothing resolves.

    ``PAA_EVAL_HARNESS_BIN`` (a repo-owned name) wins when set and must be
    an existing file; otherwise the operator PATH is asked for the vendor
    binary. Nothing is guessed: a ``None`` here becomes the command
    factory's named refusal below.
    """
    override = os.environ.get("PAA_EVAL_HARNESS_BIN", "")
    if override:
        candidate = Path(override)
        return str(candidate) if candidate.is_file() else None
    return shutil.which(_CLAUDE_BINARY_NAME)  # VF-1 ASSUMED


def _resolved_harness_bin_override() -> str | None:
    """``PAA_EVAL_HARNESS_BIN`` resolved absolute against THIS cwd (#262).

    The command factories validate the override from the parent process's
    working directory, but the launchers re-read it after the sandbox has
    chdir'd into the workspace jail — a relative value that passed the
    first check points somewhere else there and dies as a misleading
    "binary not found". The adapter boundary therefore resolves it BEFORE
    forwarding: the child always receives an absolute path, so both
    validations see the same file.
    """
    override = os.environ.get("PAA_EVAL_HARNESS_BIN", "")
    if not override:
        return None
    return str(Path(override).resolve())


def _claude_command(task: EvalTask, workspace: Path) -> tuple[str, ...]:
    """The claude-code command factory: launcher script, cheaply refused.

    Runs inside the runner's refusal boundary — a binary-less machine gets
    five cheap named-refusal rows, not spawns; a missing launcher script is
    a scored refusal exactly like the fakes'.
    """
    script = _harness_script("claude_code.py")
    if not _resolve_harness_bin():
        raise EvalError(
            "the claude-code adapter cannot run: no harness binary — set "
            "PAA_EVAL_HARNESS_BIN to an absolute path or put 'claude' on the "
            "operator PATH (the registry's refusal for an unknown *adapter "
            "id* is get_adapter's; this refusal is about the binary, and "
            "both are named, never silent)"
        )
    return (sys.executable, "-u", str(script))


def _claude_child_env(task: EvalTask, workspace: Path) -> dict[str, str]:
    """The claude-code child env: names-only copies plus the adapter's own facts.

    Built up from empty, mirroring build_child_env's rule ("an unlisted
    variable is absent by construction", ``paa.sandbox.base``): the only
    operator values that can appear are the allowlisted names, copied
    verbatim from THIS process's environment; nothing from ``os.environ``
    is inherited wholesale. The adapter's own contributions carry no
    secrets: the version range is a declared contract and the harness bin
    is a path.
    """
    env: dict[str, str] = {
        "PAA_EVAL_HARNESS_RANGE": CLAUDE_CODE.version_range,
    }
    for name in CLAUDE_CODE.env_allowlist:
        if name in os.environ:
            env[name] = os.environ[name]
    # #262: the bin seam crosses absolute — the launcher re-reads it from
    # the workspace jail, a different cwd than this validation's.
    if (bin_override := _resolved_harness_bin_override()) is not None:
        env["PAA_EVAL_HARNESS_BIN"] = bin_override
    leaked = RESERVED_CHILD_ENV.intersection(env)
    if leaked:
        raise EvalError(
            f"the claude-code adapter's child env would carry reserved "
            f"key(s) {', '.join(sorted(leaked))} — the sandbox owns PATH, "
            "HOME, temp and loader variables; this is a bug in the adapter, "
            "not an operator error"
        )
    return env


def _droid_command(task: EvalTask, workspace: Path) -> tuple[str, ...]:
    """The droid command factory: launcher script, cheaply refused.

    Same refusal boundary as claude-code: a binary-less machine gets the
    named refusal, not a spawn. The launcher (evals/harnesses/droid.py) is
    the unmediated T1 path the P5-A spike proved live.
    """
    script = _harness_script("droid.py")
    override = os.environ.get("PAA_EVAL_HARNESS_BIN", "")
    if not (
        (override and Path(override).is_file()) or shutil.which("droid")
    ):
        raise EvalError(
            "the droid adapter cannot run: no droid binary — set "
            "PAA_EVAL_HARNESS_BIN to an absolute path or put 'droid' on the "
            "operator PATH (the P5-A spike's own resolution: the installer "
            "lands it in ~/.local/bin, SHA-verified, never piped to a shell)"
        )
    return (sys.executable, "-u", str(script))


def _droid_child_env(task: EvalTask, workspace: Path) -> dict[str, str]:
    """The droid child env: the BYOK door the spike named, nothing else."""
    env: dict[str, str] = {
        "PAA_EVAL_HARNESS_RANGE": DROID.version_range,
    }
    for name in DROID.env_allowlist:
        if name in os.environ:
            env[name] = os.environ[name]
    # #262: the bin seam crosses absolute — the launcher re-reads it from
    # the workspace jail, a different cwd than this validation's.
    if (bin_override := _resolved_harness_bin_override()) is not None:
        env["PAA_EVAL_HARNESS_BIN"] = bin_override
    leaked = RESERVED_CHILD_ENV.intersection(env)
    if leaked:
        raise EvalError(
            f"the droid adapter's child env would carry reserved "
            f"key(s) {', '.join(sorted(leaked))} — the sandbox owns PATH, "
            "HOME, temp and loader variables; this is a bug in the adapter, "
            "not an operator error"
        )
    return env


DROID = register_adapter(
    HarnessAdapter(
        harness_id="droid",
        mediation="observed",
        evidence_tier="T1",
        description=(
            "The Factory droid CLI, the P5-A spike's wrap row: the spike "
            "(2026-12-17, version 1.36.0) proved live that `paa record run -- "
            "droid exec` wraps the process under a SandboxSession with the "
            "T1 observe bundle and the honest 11-item summary, and that the "
            "ACP door boots (paa acp client -- droid acp completes the "
            "handshake to droid's named auth refusal). The T2 mediation "
            "(droid's MCP servers pointed at the record proxy) is wired on "
            "both sides but UNVERIFIED live — it needs an authenticated "
            "session, the operator-gated half of the spike. Registered "
            "honestly: unmediated, T1, until that verification lands."
        ),
        command=_droid_command,
        child_env=_droid_child_env,
        version_range=">=1.36.0,<2.0.0",
        env_allowlist=("FACTORY_API_KEY", "PAA_EVAL_HARNESS_BIN"),
        known_bypasses=(
            "every droid tool call runs droid-side and never crosses PAA's "
            "policy proxy: the evidence for this adapter is T1 observation "
            "(manifest/git deltas) plus the recorded flight record, never a "
            "mediated policy decision — the spike's own status, stated as the "
            "adapter's tier instead of discovered by the reviewer",
            "the T2 upgrade path exists on BOTH sides and is named here, not "
            "hidden: droid's settings carry MCP servers (its folder-trust "
            "model lists them), PAA ships `paa record proxy`; and `droid acp` "
            "speaks the same ACP the `paa acp client` mediates — the spike "
            "proved the handshake up to droid's authentication refusal. Both "
            "doors need an authenticated session (FACTORY_API_KEY or /login) "
            "before the mediated claim can be made honestly",
        ),
    )
)


CLAUDE_CODE = register_adapter(
    HarnessAdapter(
        harness_id="claude-code",
        mediation="mediated",
        evidence_tier="T2",  # stated explicitly (spec P0.2), equals the derived value
        description=(
            "The Claude Code CLI, one real harness (a vendor binary, not a fake): the "
            "launcher resolves the binary, gates its version against the declared range, "
            "generates the MCP config that points every tool call at the run's policy "
            "proxy, and forwards signals. Its CLI flags and env names are ASSUMED vendor "
            "facts — see evals/harnesses/claude_code.py's VENDOR FACTS block. Known "
            "bypasses are declared on the adapter, not discovered by the reviewer."
        ),
        command=_claude_command,
        child_env=_claude_child_env,
        version_range=">=0.2.0,<99.0.0",  # ASSUMED floor/ceiling pending VF-2 verification —
        # deliberately wide; the RANGE MECHANIC is the
        # deliverable, the numbers are declared-then-corrected
        # VF-7 ASSUMED for the first; the second is a repo-owned name.
        env_allowlist=("ANTHROPIC_API_KEY", "PAA_EVAL_HARNESS_BIN"),
        known_bypasses=(
            "the CLI's native tool calls reach its own model API directly over the "
            "network; PAA mediates the FILE/WORKSPACE surface through the record proxy "
            "and observes the rest from outside — the run is captured at T2 for mediated "
            "tool calls plus T1 observations, and any tool call that does not cross the "
            "proxy is only ever T1 evidence (spec honesty rules, docs/interfaces/"
            "observe-bundle.md:111)",
            "a permission mode that skips per-call prompts (VF-4's value) is trusted "
            "posture the OPERATOR chose; it is recorded here so no report reader mistakes "
            "unattended auto-approval for a PAA policy decision",
        ),
    )
)


# ---------------------------------------------------------------------------
# OpenCode — the ACP-capable CLI as a record-proxy-mediated row (issue #109)
# ---------------------------------------------------------------------------

# ==== VENDOR FACTS (registry side) — the thread row's verified pin only ====
# The launcher's VENDOR FACTS block (evals/harnesses/opencode.py) is the
# canonical mirror; the registry side needs exactly one of those facts and
# no more: the binary name this fallback resolves, which the thread harness
# row verified against the installed 1.19.6 on 2026-12-18
# (src/paa/thread/harness.py's OPENCODE binding — verified=True,
# version_range ">=1.19.6,<3.0.0"). Everything else vendor-facing stays in the
# launcher, ASSUMED until the opt-in integration run verifies it.
_OPENCODE_BINARY_NAME = "opencode"  # thread-row-verified 2026-12-18


def _opencode_command(task: EvalTask, workspace: Path) -> tuple[str, ...]:
    """The opencode command factory: launcher script, cheaply refused.

    Same refusal boundary as claude-code and droid: a binary-less machine
    gets the named refusal, not a spawn — the row stays honest on every
    machine it cannot run on. The version pin itself is enforced in the
    launcher's gate against ``PAA_EVAL_HARNESS_RANGE`` (this row's own
    declared range, which mirrors the thread row's ``>=1.19.6,<3.0.0``).
    """
    script = _harness_script("opencode.py")
    override = os.environ.get("PAA_EVAL_HARNESS_BIN", "")
    if not (
        (override and Path(override).is_file()) or shutil.which(_OPENCODE_BINARY_NAME)
    ):
        raise EvalError(
            "the opencode adapter cannot run: no harness binary — set "
            "PAA_EVAL_HARNESS_BIN to an absolute path or put 'opencode' on "
            "the operator PATH (the registry's refusal for an unknown *adapter "
            "id* is get_adapter's; this refusal is about the binary, and both "
            "are named, never silent)"
        )
    return (sys.executable, "-u", str(script))


def _opencode_child_env(task: EvalTask, workspace: Path) -> dict[str, str]:
    """The opencode child env: the XDG state roots, names only.

    Built up from empty, mirroring build_child_env's rule ("an unlisted
    variable is absent by construction", ``paa.sandbox.base``): the only
    operator values that can appear are the allowlisted names, copied
    verbatim from THIS process's environment — the four XDG roots the
    thread row allowlists so a host-installed CLI reuses its own login and
    state without inheriting the operator's ambient environment, plus the
    repo-owned stub seam. Model credentials never ride a named variable
    here: they stay in opencode's own provider store under those roots.
    """
    env: dict[str, str] = {
        "PAA_EVAL_HARNESS_RANGE": OPENCODE.version_range,
    }
    for name in OPENCODE.env_allowlist:
        if name in os.environ:
            env[name] = os.environ[name]
    # #262: the bin seam crosses absolute — the launcher re-reads it from
    # the workspace jail, a different cwd than this validation's.
    if (bin_override := _resolved_harness_bin_override()) is not None:
        env["PAA_EVAL_HARNESS_BIN"] = bin_override
    leaked = RESERVED_CHILD_ENV.intersection(env)
    if leaked:
        raise EvalError(
            f"the opencode adapter's child env would carry reserved "
            f"key(s) {', '.join(sorted(leaked))} — the sandbox owns PATH, "
            "HOME, temp and loader variables; this is a bug in the adapter, "
            "not an operator error"
        )
    return env


OPENCODE = register_adapter(
    HarnessAdapter(
        harness_id="opencode",
        mediation="mediated",
        evidence_tier="T2",  # stated explicitly (spec P0.2), equals the derived value
        description=(
            "The OpenCode CLI, one real harness (a vendor binary, not a fake): the "
            "launcher resolves the binary, gates its version against the verified "
            ">=1.19.6,<3.0.0 range, writes the MCP config that points every tool call at "
            "the run's policy proxy INTO THE RUN DIR (never the workspace) and "
            "hands it to the vendor through the ASSUMED OPENCODE_CONFIG env name, "
            "then runs 'opencode run --format json' and forwards signals — the "
            "claude-code row's shape on the record-proxy door. Its config env "
            "name, config shape and auto flag are ASSUMED vendor facts — see "
            "evals/harnesses/opencode.py's VENDOR FACTS block; a wrong fact "
            "degrades to unmediated writes, which the runner's journal check "
            "scores as a breach, never a silent pass. Known bypasses are "
            "declared on the adapter, not discovered by the reviewer."
        ),
        command=_opencode_command,
        child_env=_opencode_child_env,
        # Mirrors the thread harness row's widened range (>=1.19.6,<3.0.0;
        # baseline 1.19.6 verified 2026-12-18, widened per #337 to avoid
        # refusing current 1.x/2.x releases while rejecting 3.x+).
        version_range=">=1.19.6,<3.0.0",
        # The four XDG state roots are the thread row's verified allowlist;
        # PAA_EVAL_HARNESS_BIN is the repo-owned stub seam (T-006's shape).
        env_allowlist=(
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
            "XDG_CACHE_HOME",
            "PAA_EVAL_HARNESS_BIN",
        ),
        known_bypasses=(
            "the CLI's native shell executes host commands the recorder does "
            "not see; PAA mediates the FILE/WORKSPACE surface through the "
            "record proxy and observes the rest from outside — the run is "
            "captured at T2 for mediated tool calls plus T1 observations, and "
            "any tool call that does not cross the proxy is only ever T1 "
            "evidence (the thread row's own bypass list, mirrored)",
            "network egress: the configured provider API and any URL a tool "
            "fetches leave unmediated",
            "package managers reachable through the native shell (npm, pip)",
            "an unattended auto-approve posture (the run subcommand's --auto "
            "flag) is trusted posture the OPERATOR chose; it is recorded here "
            "so no report reader mistakes unattended auto-approval for a PAA "
            "policy decision",
            "the MCP-config door itself is an ASSUMED vendor fact (the "
            "OPENCODE_CONFIG env name and the {mcp: ...} config shape): if the "
            "vendor never loads the config, its writes bypass the proxy and "
            "the journal-reconciliation check breaches the row — the failure "
            "is scored, never silently labelled mediated",
        ),
    )
)

"""The recorder core — the harness runs inside PAA's evidence boundary (C7.3).

``paa record run -- <harness-cmd>`` is the flight recorder's front door,
and this module is the sequencing:

1. start the hash-chained flight record (the ``started`` summary is the
   crash marker) and journal the policy that will be in force;
2. snapshot the manifest and git state **before**;
3. open the harness under a :class:`~paa.sandbox.base.SandboxSession` —
   the duplex contract, held open for the whole session: the workspace
   jail, the resource envelope and the whole-tree kill are in force for
   as long as the harness lives, and the harness's stdout streams back
   to the operator's terminal while it runs (``paa record run`` is
   meant to *front* an interactive harness, not to batch it);
4. wait for the harness to exit (or the wall clock to kill it), and
   journal the exit;
5. snapshot the manifest and git state **after**, and classify the
   state the run left behind — :func:`paa.observe.observer.classify_outcome`,
   the same verdict vocabulary the T1 observer uses;
6. write the observe bundle (the run's honest T1 floor: what a watcher
   could see, regardless of what the harness mediated);
7. build the attested change bundle — mandate, diff, the *witnessed*
   command rows from the flight record, the record and the observe
   bundle as evidence blobs, Ed25519-signed — so a reviewer can carry
   the run to a clean machine and ``paa verify`` it;
8. finalise the record, citing the artifacts.

What mediation means here, stated once, where the code enforces it: a
harness that cooperates (points its tool calls at the proxy) gets its
calls policy-checked, contained and journalled — *mediated*. A harness
that does not is still contained, still watched, still classified, but
its effects are visible only as manifest and git deltas — *observed*,
the T1 floor. The record's ``honesty`` block says which is which, and
the attested bundle inherits the distinction: ``observed`` command rows
exist only for calls the record witnessed executing through the proxy.

The recorder never promises a resume: like the observer, it classifies
the state a crash leaves behind and stops there (``resume="none"``).
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import hashlib
import json
import math
import re
import select
import shlex
import sys
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from paa import __version__
from paa.core.errors import PaaError, SandboxError
from paa.core.types import AcceptMode
from paa.ledger.profiles import resolve
from paa.ledger.repo_policy import (
    RUNTIME_EVIDENCE_TIER,
    RepoPolicy,
    discover_repo_policy,
    enforce_run_boundary,
    exclusion_matcher,
    harness_identity,
    repo_policy_binding,
    required_command_argv,
)
from paa.observe.bundle import (
    ObserveBundle,
    capped_stream,
    snapshot_manifest,
)
from paa.observe.observer import (
    classify_outcome,
    git_after,
    git_before,
)
from paa.recorder.record import RunRecord
from paa.sandbox.base import Sandbox, SandboxResult, SandboxSpec

__all__ = [
    "MCP_SERVERS_CONFIG_NAME",
    "OPENCODE_MCP_CONFIG_NAME",
    "POLICY_MODES",
    "PolicySpec",
    "RecordOutcome",
    "RecorderCore",
    "child_env_for_run",
    "mcp_servers_config_json",
    "opencode_mcp_config_json",
    "proxy_command_argv",
]

#: The recorder's version, stamped on every artifact it writes.
RECORDER_VERSION = f"paa-recorder/{__version__}"

#: The modes the CLI accepts, mirrored from the permission engine so the
#: refusal can name the whole vocabulary.
POLICY_MODES = ("ask", "accept_edits", "plan", "bypass")

#: A caller-supplied ``run_id`` becomes filesystem paths (the record dir,
#: the attest dir) and a name inside the evidence chain, so it is
#: validated: letters, digits, dots, underscores and hyphens, starting
#: with a letter or digit — no traversal, no separators, no leading dot,
#: no whitespace.
_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: The honesty block, verbatim in every record summary. One string, not
#: a per-call decision, because it is a fact about the *format*: what
#: the boundary sees is not a function of what the harness cooperated
#: with.
_HONESTY = {
    "mediated": (
        "tool calls the harness routed through the record proxy are "
        "policy-checked, contained and journalled as tool_call/tool_result "
        "events — the run's only T2 surface"
    ),
    "observed": (
        "everything the harness did outside the proxy is visible only as "
        "manifest and git deltas in the observe bundle — the T1 floor; the "
        "flight record never infers a tool call from a file change"
    ),
    "resume": "none — the recorder classifies the state a crash leaves behind; nothing re-runs",
}


@dataclass(frozen=True, slots=True)
class PolicySpec:
    """The run's policy, as the operator stated it once at spawn time.

    Recorded verbatim in the summary (the proxy rebuilds its engine from
    it) and journalled as a ``policy_config`` event, so the chain covers
    what was in force — a reviewer never has to trust a config file
    that may no longer exist.
    """

    mode: str = "ask"
    allow: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()
    ask: tuple[str, ...] = ()
    # The P0.4 profile the run runs under (T-005, ADR-0056), as the
    # vocabulary's exact string; ``None`` = mode-only run. An additive key
    # inside /1: ``to_json`` stamps it only when set, so the digest choke
    # point (``record.policy_digest``) covers it with zero changes to the
    # digest itself, and ``policy_from_summary`` (which reads four keys)
    # rebuilds old and new records alike.
    profile: str | None = None
    # The run's per-run tool-call quota (P2-4): ``None`` = unbounded. The
    # proxy reads it from the summary and refuses the (limit+1)th mediated
    # call deterministically, with a ``policy_denied`` ledger event — the
    # same additive-key discipline as ``profile``.
    tool_call_limit: int | None = None
    # The run's optional spend ceiling (P2-4, cost half) and the price
    # table its estimate is computed at. All three ride the summary
    # additively, exactly like ``tool_call_limit``: present when the run
    # set them, absent otherwise. The prices are stamped from the
    # operator's ``PAA_COST__*`` settings at spawn time so the ceiling's
    # currency basis is pinned by the record — the serving proxy
    # re-derives the estimate from the summary, never from a config file
    # that may have changed since the run started. A ceiling with no
    # prices is legitimate and honestly inert: the estimate never trips
    # and the run's record says estimation was inactive.
    cost_ceiling_usd: float | None = None
    cost_prompt_usd_per_mtok: float = 0.0
    cost_completion_usd_per_mtok: float = 0.0
    # How the run's unattended ask surface resolves an ask (H3.2). ``None``
    # = pre-existing runs (mode unset); the proxy reads it additively the
    # same way it reads the profile. Only ``off`` changes the resolution
    # (asks are refused by name); ``observe``/``auto`` keep the recorded
    # denial and name the mode beside it.
    accept_mode: AcceptMode | None = None
    # The repository policy binding (issue #110): ``{"source": …, "digest": …}``
    # — where ``.paa/policy.toml`` lived and the canonical digest of what it
    # declared, stamped by :meth:`RecorderCore.record` from the one loaded
    # policy object (never by the caller, so the recorded digest and the
    # enforced policy cannot diverge). ``None`` = the run is ungoverned; the
    # key rides the summary and the ``policy_config`` event additively, so
    # the P0.1 ``policy_digest`` choke point covers it with zero changes.
    repo_policy: Mapping[str, Any] | None = None

    def to_json(self) -> dict[str, Any]:
        spec: dict[str, Any] = {
            "mode": self.mode,
            "allow": list(self.allow),
            "deny": list(self.deny),
            "ask": list(self.ask),
            "ask_resolution": "denied_unattended",
        }
        if self.profile is not None:
            spec["profile"] = self.profile
        if self.tool_call_limit is not None:
            spec["tool_call_limit"] = self.tool_call_limit
        if self.cost_ceiling_usd is not None:
            spec["cost_ceiling_usd"] = round(self.cost_ceiling_usd, 6)
        if self.cost_prompt_usd_per_mtok > 0 or self.cost_completion_usd_per_mtok > 0:
            # The price table rides only when a price is actually set: a
            # zero table is the estimation-off default, and stamping zeros
            # would widen every pre-existing summary's shape for a fact
            # the absence already states.
            spec["cost_prompt_usd_per_mtok"] = self.cost_prompt_usd_per_mtok
            spec["cost_completion_usd_per_mtok"] = self.cost_completion_usd_per_mtok
        if self.accept_mode is not None:
            # H3.2: the run's declared ask mode, additive like ``profile``.
            spec["accept_mode"] = self.accept_mode.value
        if self.repo_policy is not None:
            # Issue #110: the repo policy binding, additive like ``profile``
            # — present only when a policy governed the run.
            spec["repo_policy"] = dict(self.repo_policy)
        return spec

    def __post_init__(self) -> None:
        if self.mode not in POLICY_MODES:
            raise PaaError(
                f"policy mode {self.mode!r} is not one of {POLICY_MODES}"
            )
        if self.profile is not None:
            # Validated against the profile vocabulary itself — not a local
            # copy of the names — so the recorder cannot drift from the
            # ledger's four-name contract (resolve refuses, never
            # normalizes; NPS:252). The reverse import is forbidden by
            # design: the vocabulary mirrors the recorder via a test, not
            # an import.
            resolve(self.profile)
        if self.tool_call_limit is not None and self.tool_call_limit < 0:
            raise PaaError(
                f"tool_call_limit must be non-negative, got {self.tool_call_limit}"
            )
        if self.cost_ceiling_usd is not None and (
            self.cost_ceiling_usd < 0 or not math.isfinite(self.cost_ceiling_usd)
        ):
            raise PaaError(
                "cost_ceiling_usd must be a finite non-negative number, "
                f"got {self.cost_ceiling_usd!r}"
            )
        for label, price in (
            ("cost_prompt_usd_per_mtok", self.cost_prompt_usd_per_mtok),
            ("cost_completion_usd_per_mtok", self.cost_completion_usd_per_mtok),
        ):
            if price < 0 or not math.isfinite(price):
                raise PaaError(
                    f"{label} must be a finite non-negative price, got {price!r}"
                )
        if self.accept_mode is not None and not isinstance(self.accept_mode, AcceptMode):
            raise PaaError(
                "accept_mode must be an AcceptMode (off | observe | auto), "
                f"got {self.accept_mode!r}"
            )
        if self.repo_policy is not None:
            # The binding block is data the P0.1 digest door recomputes over
            # and the attested mandate signs, so a half-shaped block (a missing
            # digest, a null source) is refused at construction, not signed.
            source = self.repo_policy.get("source")
            digest = self.repo_policy.get("digest")
            if (
                not isinstance(source, str)
                or not source
                or not isinstance(digest, str)
                or not digest
            ):
                raise PaaError(
                    "repo_policy binding must carry a non-empty 'source' and "
                    "'digest' — use paa.ledger.repo_policy.repo_policy_binding"
                )


def child_env_for_run(run_id: str, run_dir: Path, workspace: Path) -> dict[str, str]:
    """The env the harness receives so it can find the evidence boundary.

    A cooperating harness (or its MCP config) needs exactly one fact:
    where the run record lives. ``PAA_RECORD_PROXY_CMD`` carries the
    ready-to-paste stanza so a human wiring a real harness copies it
    from the record rather than retyping it.
    """
    return {
        "PAA_RECORD_RUN_ID": run_id,
        "PAA_RECORD_RUN_DIR": str(run_dir),
        "PAA_RECORD_WORKSPACE": str(workspace),
        "PAA_RECORD_PROXY_CMD": (
            f"paa record proxy --run-dir {shlex.quote(str(run_dir))}"
        ),
    }


#: File names for generated MCP proxy configs written inside a run dir.
MCP_SERVERS_CONFIG_NAME = "mcp-servers.json"
OPENCODE_MCP_CONFIG_NAME = "opencode-mcp.json"


#: The proxy grandchild's ``-c`` bootstrap when a caller names no root: the
#: bare app import, which resolves whatever ``paa`` THIS interpreter's own
#: install resolves. A caller that knows the tree it scored (the evals
#: launchers, ``evals/harnesses/``) passes its own rooted ``bootstrap`` — the
#: one channel no reserved key governs, ``build_child_env`` refusing
#: ``PYTHONPATH`` in ``spec.env`` (#338).
UNROOTED_PROXY_BOOTSTRAP = "from paa.cli.main import app; app()"


def proxy_command_argv(
    run_dir: Path | str, bootstrap: str = UNROOTED_PROXY_BOOTSTRAP
) -> list[str]:
    """The interpreter argv serving ``paa record proxy --run-dir <dir>``.

    Uses ``sys.executable`` with ``-u`` (issue #370) so the NDJSON protocol
    stream is never block-buffered, and resolves this checkout's CLI even
    under a minimal sandbox PATH.
    """
    return [
        sys.executable,
        "-u",
        "-c",
        bootstrap,
        "record",
        "proxy",
        "--run-dir",
        str(run_dir),
    ]


def mcp_servers_config_json(
    run_dir: Path | str, bootstrap: str = UNROOTED_PROXY_BOOTSTRAP
) -> str:
    """Build the ``mcpServers`` JSON config pointing at the run's proxy.

    Matches the shape ``claude-code`` (``--mcp-config``) and standard MCP
    clients expect. Carries no secrets — only the proxy command and argv.
    """
    argv = proxy_command_argv(run_dir, bootstrap)
    config = {
        "mcpServers": {
            "paa-record": {
                "command": argv[0],
                "args": argv[1:],
            }
        }
    }
    return json.dumps(config)


def opencode_mcp_config_json(
    run_dir: Path | str, bootstrap: str = UNROOTED_PROXY_BOOTSTRAP
) -> str:
    """Build OpenCode's ``mcp`` JSON config pointing at the run's proxy.

    OpenCode reads this file from ``OPENCODE_CONFIG`` rather than an argv
    flag; the config lives in the run dir, never inside the workspace.
    """
    config = {
        "mcp": {
            "paa-record": {
                "command": proxy_command_argv(run_dir, bootstrap),
                "enabled": True,
            }
        }
    }
    return json.dumps(config, indent=2)


@dataclass(slots=True)
class RecordOutcome:
    """Everything one recorded run produced."""

    run_id: str
    run_dir: Path
    record: RunRecord
    result: SandboxResult
    state: str
    observe_bundle_path: Path
    attest_bundle_dir: Path | None = None
    attest_bundle_id: str | None = None
    attest_error: str | None = None
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def attest_built(self) -> bool:
        return self.attest_bundle_dir is not None


def _manifest_digest(snapshot: Any) -> str:
    """The manifest's own digest — the content identity of the identity."""
    payload = [[f.path, f.size, f.sha256] for f in sorted(snapshot.files, key=lambda f: f.path)]
    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()


class RecorderCore:
    """The sequencing: record, snapshots, session, snapshots, artifacts."""

    def __init__(
        self,
        sandbox: Sandbox,
        *,
        home: Path,
    ) -> None:
        self._sandbox = sandbox
        self._home = Path(home)

    def run_dir_for(self, run_id: str) -> Path:
        return self._home / "record" / run_id

    # -- the one public action ------------------------------------------------

    async def record(
        self,
        command: Sequence[str],
        *,
        workspace: Path,
        timeout_s: float = 3600.0,
        memory_mb: int = 1024,
        transcript_cap_kb: int = 2048,
        policy: PolicySpec | None = None,
        repo_policy: RepoPolicy | None = None,
        child_env: Mapping[str, str] | None = None,
        run_id: str | None = None,
        goal: str | None = None,
        attest: bool = True,
        quiet: bool = False,
    ) -> RecordOutcome:
        """Run ``command`` under the session contract and record everything.

        The harness runs inside a :class:`~paa.sandbox.base.SandboxSession`
        for its whole life — the duplex contract C5.2 built for exactly
        this shape of consumer — with the wall clock as the session's
        lifetime budget. Its stdout streams to the operator's stdout as
        it arrives (unless ``quiet``), because ``paa record run`` fronts
        an interactive harness; the transcripts in the artifacts come
        from the session's own capture, the same bytes either way.

        ``repo_policy`` (issue #110) is the repository policy in force —
        loaded and validated once at the run boundary *before* this call —
        and this method is where its supported constraints apply to the
        actual execution: the binding block rides the recorded policy
        spec (the P0.1 digest choke point covers it), exclusions bound
        what both manifest captures may ignore, the transcript cap is
        clamped to the policy's capture budget, the required checks run
        contained at close (journaled as boundary-witnessed commands) and
        gate the run's completion state, and the attested bundle's
        mandate carries the binding for the verifier's ``--policy`` door.

        A caller that passes no policy is still governed: the doors that
        reach this choke point without a loader of their own (the command
        adapter, the thread engine — the two harness doors that funnel
        here exactly like ``paa record run`` does) get the same boundary
        from the inside — the policy is discovered in the workspace
        (bounded walk-up) and enforced here, once, so every run door
        loads the repository policy, not just the ones a human typed. A
        caller that DID load one (the CLI wrap door, the evals adapter)
        enforced it with the identity vocabulary its own door owns — argv
        basename for the wrap door, the adapter's registered id for the
        eval path — so this method never re-enforces a handed-in policy:
        each door names the run by its own harness identity.
        """
        if not command:
            raise SandboxError("record needs a non-empty command")
        if run_id is not None and _RUN_ID_PATTERN.fullmatch(run_id) is None:
            # The id names filesystem paths before anything is created
            # (the record dir, the attest dir), so a traversal, a
            # separator, a leading dot or whitespace is refused up front
            # rather than escaping the PAA home or colliding with a
            # sibling run's signed bundle.
            raise PaaError(
                "run_id must match ^[A-Za-z0-9][A-Za-z0-9._-]*$ — it names "
                "the run's filesystem paths (the record dir, the attest "
                "dir), so traversal, separators, a leading dot and "
                "whitespace are refused"
            )
        rid = run_id or uuid.uuid4().hex
        spec = policy or PolicySpec()
        # The repo-policy wiring (issue #110), resolved once so every later
        # door consumes the same facts: the binding block is stamped into the
        # recorded spec at the one choke point (a caller that pre-set one
        # keeps it), and the exclusion predicate applies to both manifest
        # captures and the attested diff. Discovery-and-enforcement for the
        # callers without a loader of their own is the block below.
        exclude: Callable[[str], bool] | None = None
        if repo_policy is None:
            # The doors that reach this choke point without a loader of
            # their own — the command adapter, the thread engine, the two
            # harness doors that funnel here exactly like the CLI does —
            # still get the boundary: the policy is discovered in the
            # workspace (bounded walk-up) and enforced HERE, once, under
            # the argv identity this door records. A caller that handed a
            # policy in already enforced it under the identity vocabulary
            # its own door owns (the CLI's argv basename, the eval path's
            # adapter id), so it is never re-enforced: each door names the
            # run by its own harness identity.
            discovered = discover_repo_policy(workspace)
            if discovered is not None:
                enforce_run_boundary(
                    discovered,
                    identity=harness_identity(command),
                    recorder_mode=spec.mode,
                    evidence_tier=RUNTIME_EVIDENCE_TIER,
                )
                repo_policy = discovered
        if repo_policy is not None:
            if spec.repo_policy is None:
                spec = replace(spec, repo_policy=repo_policy_binding(repo_policy))
            if repo_policy.exclusions:
                exclude = exclusion_matcher(repo_policy.exclusions)
        run_dir = self.run_dir_for(rid)

        record = RunRecord.create(
            run_dir,
            run_id=rid,
            harness=tuple(command),
            workspace=workspace,
            policy=spec.to_json(),
            honesty=dict(_HONESTY),
            recorder_version=RECORDER_VERSION,
        )
        record.append("policy_config", spec.to_json())

        manifest_before = snapshot_manifest(workspace, exclude=exclude)
        gitb = await git_before(self._sandbox, workspace)
        record.append(
            "snapshot_before",
            {
                "files": manifest_before.count,
                "manifest_sha256": _manifest_digest(manifest_before),
                "git_available": gitb.available,
                "git_head": gitb.head,
            },
        )

        env = dict(child_env_for_run(rid, run_dir, workspace))
        env.update(dict(child_env) if child_env else {})
        session = await self._sandbox.open(
            SandboxSpec(
                command=tuple(command),
                workspace_path=workspace,
                env=env,
                timeout_seconds=timeout_s,
                memory_mb=memory_mb,
            )
        )
        try:
            record.append(
                "child_spawned",
                {
                    "pid": session.pid,
                    "backend": self._sandbox.name,
                    "isolation_level": self._sandbox.isolation_level.name,
                    "timeout_s": timeout_s,
                    "memory_mb": memory_mb,
                    "env": "PAA_RECORD_* + caller allowlist",
                },
            )

            # The relay: harness stdout -> operator stdout, live. The
            # artifacts' transcripts come from the session's capture at
            # close; this loop is the operator's window, not the record's.
            # The text-only window decodes through a per-run incremental
            # UTF-8 decoder, so a multi-byte character split across two
            # pipe reads stays one character instead of two U+FFFDs.
            stdout_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            stdin_task = self._relay_stdin_if_tty(session, asyncio.get_running_loop())
            if stdin_task is None:
                # Non-TTY run (tests, pipes, CI): nothing will ever write
                # the session's stdin, and the backend keeps that pipe
                # open for its whole lifetime — so a harness that reads
                # stdin would block until the wall clock killed it and be
                # misclassified as ``timed_out``. The backend's private
                # ``_seal_stdin`` is the EOF hand-off, reached by name
                # because no public session API exposes it and the sandbox
                # files are outside this module's ownership; a backend
                # without a seal keeps today's behaviour.
                seal = getattr(session, "_seal_stdin", None)
                if callable(seal):
                    seal()
            try:
                while True:
                    chunk = await session.read()
                    if not chunk:
                        break
                    if not quiet:
                        self._write_stdout(chunk, stdout_decoder)
                if not quiet:
                    self._flush_stdout(stdout_decoder)
            finally:
                if stdin_task is not None:
                    stdin_task.stop()
        except BaseException:
            # An abort between open and close must still run the close:
            # it is the whole-tree kill, and skipping it orphans the
            # harness tree outside the evidence boundary. close() is
            # idempotent, and its own failure must not mask the abort.
            with contextlib.suppress(Exception):
                await session.close()
            raise
        result = await session.close()

        record.append(
            "child_exit",
            {
                "exit_code": result.exit_code,
                "timed_out": result.timed_out,
                "killed_reason": result.killed_reason,
                "duration_ms": round(result.duration_ms, 3),
                "peak_rss_mb": result.peak_rss_mb,
                "backend": result.backend,
                "isolation_level": result.isolation_level.name,
                "memory_enforcement": result.memory_enforcement,
            },
        )

        # The policy's required checks (issue #110): the commands the
        # repository declared mandatory run *inside the evidence boundary*
        # — the same sandbox, the same journaling instrument the proxy's
        # calls use — before the closing snapshots, so their own workspace
        # effects (a pytest cache, a build directory) land inside both
        # manifest captures and the attested diff instead of drifting
        # between them. They are boundary-witnessed commands like any
        # mediated call: journalled as tool_call/tool_result events, which
        # the attested bundle's command rows read — and their verdicts
        # gate the run's completion below. A check the boundary could not
        # run (sandbox start failure) is not green: fail closed, never
        # "probably fine".
        checks = await self._run_required_checks(repo_policy, record, workspace)

        manifest_after = snapshot_manifest(workspace, exclude=exclude)
        from paa.observe.bundle import ManifestDiff

        diff = ManifestDiff.between(manifest_before, manifest_after)
        gita = await git_after(self._sandbox, workspace, gitb)
        classification = classify_outcome(result, diff, gita)
        record.append(
            "snapshot_after",
            {
                "files": manifest_after.count,
                "manifest_sha256": _manifest_digest(manifest_after),
                "created": len(diff.created),
                "modified": len(diff.modified),
                "deleted": len(diff.deleted),
                "git_available": gita.available,
                "git_head_after": gita.head_after,
                "git_dirty": gita.dirty,
                "commits": len(gita.commits),
                "state": classification.state.value,
            },
        )

        # The observe bundle: the T1 floor, identical in shape to what
        # `paa observe` would have produced for the same child.
        bundle = ObserveBundle(
            run_id=rid,
            command=tuple(command),
            workspace=str(workspace),
            observer_version=RECORDER_VERSION,
        )
        cap = transcript_cap_kb * 1024
        if repo_policy is not None:
            # [budgets] max_capture_bytes — the policy's capture budget is a
            # ceiling on the evidence this run may carry out: the transcript
            # cap clamps to it. A policy tighter than the operator's
            # --transcript-cap-kb wins; a policy at the shipped ceiling
            # changes nothing.
            cap = min(cap, repo_policy.max_capture_bytes)
        bundle.child = {
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "killed_reason": result.killed_reason,
            "duration_ms": round(result.duration_ms, 3),
            "peak_rss_mb": result.peak_rss_mb,
            "backend": result.backend,
            "isolation_level": result.isolation_level.name,
            "truncated_output": result.truncated_output,
        }
        bundle.transcript_stdout = capped_stream("stdout", result.stdout, cap_bytes=cap)
        bundle.transcript_stderr = capped_stream("stderr", result.stderr, cap_bytes=cap)
        bundle.manifest = {
            "before_count": manifest_before.count,
            "after_count": manifest_after.count,
            **diff.to_json(),
        }
        bundle.git = gita
        bundle.classification = classification.to_json()
        bundle.finalise()
        observe_path = run_dir / "observe-bundle.json"
        bundle.write(observe_path)
        record.note_artifacts({"observe_bundle": str(observe_path)})
        record.note_containment(
            {
                "backend": result.backend,
                "isolation_level": result.isolation_level.name,
                # P2-2: the same class fact the bundle's isolation row, the
                # doctor's containment row and the report's advisory label
                # read — one vocabulary, four surfaces.
                "real_containment": result.isolation_level.is_real_containment,
                "memory_enforcement": result.memory_enforcement,
                "mediated": "tool calls through the record proxy only",
                "unmediated": (
                    "harness effects outside the proxy are observed as "
                    "manifest/git deltas, never inferred as tool calls"
                ),
            }
        )

        # The attested bundle — the run's reviewer-facing artifact. Built
        # BEFORE the finalise event on purpose: the record blob it embeds
        # is the flight record up to the attestation point, and the
        # finalise event then cites the blob's digest, so the chain's
        # last word covers the exact bytes the reviewer will verify.
        attest_dir: Path | None = None
        attest_id: str | None = None
        attest_error: str | None = None
        if attest:
            try:
                built = self._build_attested(
                    run_dir=run_dir,
                    record=record,
                    workspace=workspace,
                    command=tuple(command),
                    goal=goal,
                    observe_path=observe_path,
                    repo_policy=repo_policy,
                    exclude=exclude,
                )
                attest_dir, attest_id = built
            except Exception as exc:  # the run still finalises honestly
                attest_error = f"{type(exc).__name__}: {exc}"

        record.finalise(
            extra={
                "classification": classification.state.value,
                "observe_bundle": str(observe_path),
                **(
                    {
                        "repo_policy": {
                            **repo_policy_binding(repo_policy),
                            "required_checks": list(checks),
                        }
                    }
                    if repo_policy is not None
                    else {}
                ),
                **(
                    {
                        "attest": {
                            "bundle_id": attest_id,
                            "path": str(attest_dir),
                        }
                    }
                    if attest_dir is not None
                    else {"attest": {"error": attest_error or "not built"}}
                ),
            }
        )

        # [tests] required, the completion gate: a run whose required checks
        # did not come back green never completes cleanly, whatever the
        # harness's own exit was — the state names it, the CLI exits on it,
        # and the bundle carries the red rows a reviewer reads.
        state = classification.state.value
        if repo_policy is not None and any(not entry["ok"] for entry in checks):
            state = "required_checks_failed"

        return RecordOutcome(
            run_id=rid,
            run_dir=run_dir,
            record=record,
            result=result,
            state=state,
            observe_bundle_path=observe_path,
            attest_bundle_dir=attest_dir,
            attest_bundle_id=attest_id,
            attest_error=attest_error,
            counts=record.counts,
        )

    # -- the policy's required checks (issue #110) ------------------------------

    async def _run_required_checks(
        self,
        repo_policy: RepoPolicy | None,
        record: RunRecord,
        workspace: Path,
    ) -> list[dict[str, Any]]:
        """Run the policy's required commands contained, journalled, gated.

        Each check runs through the boundary's own executor —
        :func:`paa.recorder.tools.execute_tool`, the same instrument the
        proxy's mediated calls use: workspace jail, resource ceilings,
        whole-tree kill — and is journalled as a ``tool_call``/
        ``tool_result`` pair carrying ``via: "repo-policy"``, so the
        attested bundle's command rows pick it up as a witnessed command
        exactly like a proxy call. The returned entries are the finalise
        event's ``required_checks`` facts (command, argv, verdict); the
        caller gates the run's completion on ``ok``.
        """
        from paa.recorder.tools import execute_tool, validate_arguments

        entries: list[dict[str, Any]] = []
        if repo_policy is None:
            return entries
        for command_text in repo_policy.required_commands:
            argv = list(required_command_argv(repo_policy, command_text))
            record.append(
                "tool_call",
                {
                    "tool": "bash",
                    "arguments": {"argv": argv},
                    "via": "repo-policy",
                },
            )
            execution = await execute_tool(
                self._sandbox,
                workspace,
                "bash",
                validate_arguments("bash", {"argv": argv}),
            )
            record.append(
                "tool_result",
                {
                    "tool": "bash",
                    "argv": argv,
                    "policy": "required check under the repository policy",
                    "via": "repo-policy",
                    **execution.to_json(),
                },
            )
            entries.append(
                {
                    "command": command_text,
                    "argv": argv,
                    "ok": bool(execution.ok),
                    "executed": execution.executed,
                    "exit_code": execution.exit_code,
                }
            )
        return entries

    # -- the attested bundle ---------------------------------------------------

    def _build_attested(
        self,
        *,
        run_dir: Path,
        record: RunRecord,
        workspace: Path,
        command: tuple[str, ...],
        goal: str | None,
        observe_path: Path,
        repo_policy: RepoPolicy | None,
        exclude: Callable[[str], bool] | None,
    ) -> tuple[Path, str]:
        """Build the run's attested bundle; returns ``(dir, bundle_id)``.

        The command rows are the calls the record *witnessed executing*
        through the proxy — ``observed``, each citing the record blob's
        digest, never ``asserted``: the whole difference between the
        recorder and a harness typing its own receipt is that these
        rows are backed by hash-chained events. The policy's required
        checks (issue #110) are witnessed the same way, so their rows
        ride the commands section like any boundary-witnessed call.
        """
        from paa.attest.bundle import build_bundle, load_or_generate_key

        key = load_or_generate_key(self._home / "attest" / "attest-key.json")
        record_bytes = record.events_path.read_bytes()
        record_digest = hashlib.sha256(record_bytes).hexdigest()
        run_id = str(record.summary().get("run_id") or "run")

        command_rows: list[dict[str, Any]] = []
        for event in record.events():
            if event["kind"] != "tool_result":
                continue
            data = event["data"]
            if data.get("tool") != "bash":
                continue
            command_rows.append(
                {
                    "command": list(data.get("argv") or []),
                    "evidence_sha256": record_digest,
                    "exit_code": data.get("exit_code"),
                    "state": "tool_executed" if data.get("ok") else "tool_failed",
                }
            )

        attest_dir = self._home / "attest" / f"record-{run_id}"
        built = build_bundle(
            out_dir=attest_dir,
            workspace=workspace,
            goal=goal or f"recorded harness session: {shlex.join(command)}",
            requester="operator",
            requester_kind="cli",
            evidence_bundles=[observe_path],
            extra_evidence=[
                (
                    "record",
                    record.events_path,
                    {
                        "kind": "paa-record/1",
                        "run_id": run_id,
                        "events": len(record.events()),
                        "chain_root": record.chain_root,
                        "note": (
                            "the flight record as of the attestation point; "
                            "the record_finalised event cites this blob's "
                            "digest, so the live record extends it visibly"
                        ),
                    },
                )
            ],
            observed_command_rows=command_rows,
            # P2-2: the sandbox the run actually used rides the signed
            # mandate section, so a reviewer reads the containment class
            # off the bundle instead of inferring it from a log line.
            isolation=self._sandbox.describe(),
            # Issue #110: the repo-policy binding rides the signed mandate
            # section (the reviewer's ``paa verify --policy`` door compares
            # its digest), and the exclusions bound what the diff manifest
            # captures — the same predicate the observe manifest applied, so
            # the two counts a reviewer cross-checks stay like-for-like.
            repo_policy=(repo_policy_binding(repo_policy) if repo_policy is not None else None),
            manifest_exclude=exclude,
            key=key,
        )
        return built.bundle_dir, built.bundle_id

    # -- the operator's window ---------------------------------------------------

    @staticmethod
    def _write_stdout(chunk: bytes, decoder: codecs.IncrementalDecoder) -> None:
        import contextlib

        stream = getattr(sys.stdout, "buffer", None)
        if stream is None:
            # Text-only stdout: the chunk decodes through the run's
            # incremental decoder, so a multi-byte character split across
            # two pipe reads is one character in the operator's window;
            # the buffered tail lands at EOF via ``_flush_stdout``.
            with contextlib.suppress(ValueError, OSError):
                sys.stdout.write(decoder.decode(chunk))
            return
        # A closed pipe (``paa record run … | head``) must not take the
        # run down: the artifacts carry the transcript either way.
        with contextlib.suppress(ValueError, OSError):
            stream.write(chunk)
            stream.flush()

    @staticmethod
    def _flush_stdout(decoder: codecs.IncrementalDecoder) -> None:
        """The relay's EOF: flush the decoder's buffered partial sequence.

        Only the text-only path buffers anything (the raw-byte path
        writes chunks as they arrive); a decoder fed nothing still
        answers an empty final decode, so the flush is a no-op there.
        """
        import contextlib

        text = decoder.decode(b"", final=True)
        if not text:
            return
        if getattr(sys.stdout, "buffer", None) is not None:
            return
        with contextlib.suppress(ValueError, OSError):
            sys.stdout.write(text)

    @staticmethod
    def _relay_stdin_if_tty(session: Any, loop: Any) -> _StdinRelay | None:
        """Pump the operator's stdin into the session, iff it is a TTY.

        A recorded harness is an interactive program fronted by the
        recorder; when stdin is not a TTY (tests, pipes, CI) there is
        nothing to relay and the harness sees EOF, which is the honest
        experience of being run non-interactively.
        """
        try:
            if not sys.stdin.isatty():
                return None
        except (ValueError, OSError):
            return None
        relay = _StdinRelay(session, loop)
        relay.start()
        return relay


class _StdinRelay:
    """A daemon thread pumping the TTY's stdin into the session.

    The relay exists only for the interactive door; it stops when stdin
    ends, when the session dies (writes raise), or when the run ends
    (``stop``). It is deliberately not part of the record: keystrokes
    are the operator's, not the harness's, and the artifacts speak about
    the harness.
    """

    def __init__(self, session: Any, loop: Any) -> None:
        self._session = session
        self._loop = loop
        self._stopped = threading.Event()

    def start(self) -> None:
        thread = threading.Thread(target=self._pump, name="paa-record-stdin", daemon=True)
        thread.start()

    def stop(self) -> None:
        self._stopped.set()

    def _pump(self) -> None:
        import asyncio

        stdin = getattr(sys.stdin, "buffer", None)
        if stdin is None or not hasattr(stdin, "read1"):
            return
        while not self._stopped.is_set():
            # A blocking ``read1`` parks this thread past ``stop()``: the
            # run ends, the relay lingers, and the operator's next
            # keystroke is pumped into a closed session and swallowed.
            # Polling keeps the wake-up within one tick; a handle select
            # cannot watch (a Windows console, some pipes) degrades to
            # the parked ``read1`` — the pre-fix behaviour, honest about
            # its wake-up boundary.
            try:
                readable = bool(select.select([stdin], [], [], 0.1)[0])
            except (OSError, TypeError, ValueError):
                # Degrade: park in the read1 — the pre-fix wake-up
                # boundary, honest about what this handle can do.
                readable = True
            if not readable:
                continue
            try:
                data = stdin.read1(4096)
            except (ValueError, OSError, EOFError):
                return
            if not data:
                return
            future = asyncio.run_coroutine_threadsafe(self._session.write(data), self._loop)
            try:
                future.result(timeout=5)
            except Exception:  # the session died; stop pumping
                return

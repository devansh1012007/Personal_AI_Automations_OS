"""The §6.2 run-summary model: eleven items, each a named fact or a named absence.

NEW_PRODUCT_SPEC.md §6.2 names eleven facts a completed run summary must
show, in order. This module is the single object those facts live in —
one :class:`RunReport` per door — and :mod:`paa.report.render` projects
it to text. The layering rule (W3-DEEP-01 D1.1) holds here:
:mod:`paa.report` imports from ``paa.recorder`` / ``paa.attest`` /
``paa.observe`` / ``paa.thread`` / ``paa.evals.harnesses`` and **never**
from ``paa.cli.*`` — a renderer that imported a CLI module would point
the report layer upward.

Two invariants every builder honours:

* every item is a *named fact* or a *named absence* — never a blank,
  never a guessed value. A fact the source does not carry renders as
  ``present=False`` with the reason spelled out;
* the renderer never computes or upgrades a verdict state —
  ``RunReport.state`` carries whatever state the door already derived
  (the run state on the record door, the thread status on the thread
  door, the §6.3 state on the verify door) as data.

All I/O lives in the builders; :func:`paa.report.render.render_text` is
a pure function of a ``RunReport``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict

from paa.attest.bundle import read_manifest
from paa.attest.verify import VerificationResult, read_section
from paa.evals.harnesses import HarnessAdapter, get_adapter
from paa.evals.tasks import EvalError
from paa.observe.bundle import ObserveBundle, read_bundle
from paa.recorder.core import RecordOutcome
from paa.recorder.record import RecordError, read_summary
from paa.thread.record import Segment, ThreadRecord

__all__ = [
    "REPORT_ITEMS",
    "Item",
    "ItemKey",
    "ItemProvenance",
    "RunReport",
    "from_record_outcome",
    "from_thread_record",
    "from_verification",
]

#: §6.2's eleven items, verbatim, in the spec's order — the single source
#: of the renderer's order. The trailing full stop is part of the verbatim
#: label; :func:`paa.report.render.render_text` drops it when the colon
#: composes the line, so a line reads ``1. Outcome and run ID: …``.
REPORT_ITEMS: tuple[str, ...] = (
    "Outcome and run ID.",
    "Repository and final commit/diff identity.",
    "Mandate basis and requester assurance.",
    "Policy profile/version.",
    "Harness name/version and sandbox backend/level.",
    "Capture tier and mediation coverage.",
    "Changes detected.",
    "Commands/tests and exact exit statuses.",
    "Approvals and policy denials.",
    "Unknown/missing evidence.",
    "Bundle location, digest and signer/trust status.",
)

assert len(REPORT_ITEMS) == 11, "the §6.2 contract is eleven items, in this order"

ItemProvenance = Literal["signed", "live", "derived"]
"""Where a fact came from: a signed bundle section (``signed``), the
live run/thread/registry (``live``), or a count/derivation over those
(``derived``)."""

ItemKey = Literal["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"]


class Item(BaseModel):
    """One §6.2 item: a named fact or a named absence.

    ``present=True`` carries the fact in ``value``; ``present=False``
    carries the reason it is missing in ``absence_reason`` — never a
    blank, never a guessed value.
    """

    model_config = ConfigDict(extra="forbid")

    value: str = ""
    present: bool
    absence_reason: str = ""
    provenance: ItemProvenance = "live"


class RunReport(BaseModel):
    """The eleven §6.2 items for one door, plus the door's own verdict.

    ``state`` carries the state the door already derived — the run state
    on the record door, the thread status on the thread door, the §6.3
    state on the verify door — as data; the report layer never derives or
    upgrades one. ``bundle_id``/``exit_code`` are the door's identity and
    exit facts where it owns them (``exit_code`` is the *harness's* exit
    on the record door; the §6.3 exit contract is restated by the verify
    door itself, never recomputed here).
    """

    model_config = ConfigDict(extra="forbid")

    generated_at: str
    state: str = ""
    bundle_id: str | None = None
    exit_code: int | None = None
    items: dict[ItemKey, Item]


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _fact(value: object, provenance: ItemProvenance = "live") -> Item:
    return Item(
        value=str(value), present=True, absence_reason="", provenance=provenance
    )


def _absent(reason: str, provenance: ItemProvenance = "live") -> Item:
    return Item(value="", present=False, absence_reason=reason, provenance=provenance)


def _item_map(*items: Item) -> dict[ItemKey, Item]:
    """Key eleven items by their §6.2 numbers; the count is pinned."""
    assert len(items) == len(REPORT_ITEMS), (
        f"a run report carries exactly {len(REPORT_ITEMS)} items, got {len(items)}"
    )
    return {
        cast(ItemKey, str(index)): item for index, item in enumerate(items, start=1)
    }


def _load_observe_bundle(
    outcome: RecordOutcome, given: ObserveBundle | None
) -> tuple[ObserveBundle | None, str]:
    """The observe bundle: given, loaded from disk, or a named absence.

    A hostile or unreadable bundle file is a *named absence* (the
    ``record verify`` unreadable-record posture), never a traceback.
    """
    if given is not None:
        return given, "loaded"
    if not outcome.observe_bundle_path.exists():
        return None, "absent"
    try:
        return read_bundle(outcome.observe_bundle_path), "loaded"
    except (OSError, ValueError, UnicodeError) as exc:
        return None, f"unreadable ({type(exc).__name__})"


def _git_items(git: Any, workspace: str) -> tuple[Item, Item]:
    """Items 2 and 7 from a ``GitChanges`` — its own honesty fields are
    the rendering: ``available=False`` names the reason, never a guess."""
    available = bool(git.available)
    if not available:
        unavailable = _fact(f"git unavailable ({git.reason or 'no reason given'})")
        return unavailable, unavailable
    commits = tuple(git.commits or ())
    status = str(git.status or "")
    status_lines = len([line for line in status.splitlines() if line.strip()])
    dirty = git.dirty
    state_word = "unknown" if dirty is None else ("dirty" if dirty else "clean")
    identity = _fact(
        f"head {git.head_after or 'unknown'} · {len(commits)} commits since before the run"
    )
    if workspace:
        identity = _fact(
            f"workspace {workspace} · head {git.head_after or 'unknown'} · "
            f"{len(commits)} commits since before the run"
        )
    changes = _fact(f"{state_word} ({len(commits)} commits, {status_lines} status lines)")
    return identity, changes


def from_record_outcome(
    outcome: RecordOutcome,
    *,
    observe_bundle: ObserveBundle | None = None,
    verification: VerificationResult | None = None,
) -> RunReport:
    """Build the run-summary report for ``paa record run``'s human tail.

    ``observe_bundle`` may be pre-loaded by the caller; when it is not,
    the builder loads it from ``outcome.observe_bundle_path`` itself and
    names the absence when the file is missing or unreadable. ``verify``
    (when the caller already verified the run's attested bundle) overlays
    the §6.3 state on item 1 and the signed digest on item 11; the plain
    tail renders the run's own outcome and labels trust honestly as
    self-asserted — it upgrades nothing.
    """
    counts: dict[str, int] = dict(outcome.counts or {})
    bundle, bundle_state = _load_observe_bundle(outcome, observe_bundle)
    workspace = bundle.workspace if bundle is not None else ""

    # -- the record summary (policy, containment, harness) ------------------
    summary: dict[str, Any] | None
    try:
        summary = read_summary(outcome.run_dir)
    except (RecordError, OSError, ValueError, UnicodeError):
        summary = None

    git = bundle.git if bundle is not None else None

    # 1. Outcome and run ID.
    if verification is not None:
        item1 = _fact(
            f"{verification.state} · run {outcome.run_id} · bundle "
            f"{verification.bundle_id}",
            "signed",
        )
    else:
        item1 = _fact(f"{outcome.state} · run {outcome.run_id}")

    # 2. Repository and final commit/diff identity.
    if git is not None:
        item2, item7 = _git_items(git, workspace)
    else:
        if bundle_state.startswith("unreadable"):
            reason = f"observe bundle {bundle_state}"
        else:
            reason = "observe bundle absent (no observe bundle on disk)"
        item2 = _absent(reason)
        item7 = item2

    # 3. Mandate basis and requester assurance — a wrap run has a goal,
    #    not a mandate; the absence is the honest answer.
    item3 = _absent(
        "unmandated wrap run (a recorded run carries a command, not a mandate)"
    )

    # 4. Policy profile/version.
    if summary is not None:
        policy = summary.get("policy")
        digest = str(summary.get("policy_digest", ""))
        if isinstance(policy, dict) and digest:
            profile = policy.get("profile")
            mode = policy.get("mode", "?")
            if profile:
                item4 = _fact(
                    f"profile {profile} · mode {mode} · digest sha256:{digest[:12]}",
                    "derived",
                )
            else:
                item4 = _fact(
                    f"none (mode-only run: mode {mode}) · digest sha256:{digest[:12]}",
                    "derived",
                )
        else:
            item4 = _absent("the record summary carries no policy digest")
    else:
        item4 = _absent(f"record summary unreadable at {outcome.run_dir}")

    # 5. Harness name/version and sandbox backend/level. The wrap door
    #    takes any raw command and has no adapter linkage, so the identity
    #    is named as unrecorded — never guessed from the registry.
    containment = (summary or {}).get("containment")
    child = bundle.child if bundle is not None else {}
    backend = None
    level = None
    real_containment: bool | None = None
    if isinstance(containment, dict):
        backend = containment.get("backend")
        level = containment.get("isolation_level")
        if isinstance(containment.get("real_containment"), bool):
            real_containment = containment.get("real_containment")
    if not backend:
        backend = child.get("backend")
    if not level:
        level = child.get("isolation_level")
    if real_containment is None and isinstance(child.get("real_containment"), bool):
        real_containment = child.get("real_containment")
    if backend and level:
        # P2-2 (REV-1 M-9): the report renders the *class* the plan's
        # acceptance asks for — "advisory containment" for the process
        # backend — from the same ``real_containment`` fact the bundle and
        # the doctor read, never guessed from the backend name.
        if real_containment is False:
            sandbox = f"sandbox {backend} ({level}, advisory containment)"
        else:
            sandbox = f"sandbox {backend} ({level})"
    else:
        sandbox = "sandbox unknown (no containment facts recorded)"
    harness_argv = list((summary or {}).get("harness") or ())
    if not harness_argv and bundle is not None:
        harness_argv = list(bundle.command)
    if harness_argv:
        item5 = _fact(
            f"{harness_argv[0]} (unregistered command; version unclaimed) · {sandbox}"
        )
    else:
        item5 = _absent("no harness command recorded")

    # 6. Capture tier and mediation coverage — TWO named facts, never one
    #    badge, and never "T2" inferred from T1-only observations.
    tool_calls = counts.get("tool_call", 0)
    denials = counts.get("policy_denied", 0)
    mediated_calls = tool_calls or denials or counts.get("tool_result", 0)
    if bundle is not None:
        observed = f"observed {bundle.evidence_tier} (observe bundle present)"
    elif bundle_state.startswith("unreadable"):
        observed = f"observed unknown (observe bundle {bundle_state})"
    else:
        observed = "observed unknown (no observe bundle on disk)"
    mediated = (
        f"mediated {tool_calls} proxied calls ({denials} policy denials)"
        if mediated_calls
        else "mediated none (unmediated run)"
    )
    item6 = _fact(f"{observed} · {mediated}", "derived")

    # 8. Commands/tests and exact exit statuses — the wrap door ran one
    #    command: the harness, with its exact exit.
    result = outcome.result
    if result.exit_code is None:
        killed = f", killed: {result.killed_reason}" if result.killed_reason else ""
        item8 = _fact(
            f"exit unknown (killed before an exit status existed{killed})"
            f" · {result.duration_ms:.0f} ms"
        )
    else:
        timed_out = " · timed out" if result.timed_out else ""
        item8 = _fact(f"exit {result.exit_code} · {result.duration_ms:.0f} ms{timed_out}")

    # 9. Approvals and policy denials.
    if mediated_calls:
        item9 = _fact(
            f"{denials} policy denials · approvals none (the flight record "
            "holds decisions, not approval records)"
        )
    else:
        item9 = _absent(
            "unmediated run — the proxy saw no tool calls, so there are no "
            "policy decisions"
        )

    # 10. Unknown/missing evidence — the one-line roll-up over every
    #     absence the block named, including the attested bundle's own.
    missing: list[str] = []
    for index, candidate in (
        (2, item2),
        (3, item3),
        (4, item4),
        (5, item5),
        (6, item6),
        (7, item7),
        (8, item8),
        (9, item9),
    ):
        if not candidate.present:
            missing.append(f"item {index}: {candidate.absence_reason}")
    if outcome.attest_bundle_dir is None:
        attest_reason = (
            f"attest failed: {outcome.attest_error}"
            if outcome.attest_error is not None
            else "--no-attest"
        )
        missing.append(f"attested bundle: none ({attest_reason})")
    if verification is not None:
        for warning in verification.warnings:
            missing.append(f"verify warning: {warning}")
    item10 = (
        _fact("; ".join(missing)) if missing else _absent("none")
    )

    # 11. Bundle location, digest and signer/trust status.
    location_parts = [
        f"record {outcome.run_dir}",
        f"observe bundle {outcome.observe_bundle_path}",
    ]
    if outcome.attest_bundle_dir is not None:
        digest = outcome.attest_bundle_id or "unknown"
        provenance_11: ItemProvenance = "live"
        trust = "trust self-asserted (no --trust at verify time)"
        if verification is not None:
            if verification.bundle_id:
                digest = verification.bundle_id
            provenance_11 = "signed"
            trust = f"trust verified ({verification.state})"
        item11 = _fact(
            " · ".join(
                [
                    *location_parts,
                    f"attested bundle {outcome.attest_bundle_dir} digest {digest}",
                    trust,
                ]
            ),
            provenance_11,
        )
    else:
        reason = (
            f"attest failed: {outcome.attest_error}"
            if outcome.attest_error is not None
            else "--no-attest"
        )
        item11 = _fact(
            " · ".join(
                [
                    *location_parts,
                    f"attested bundle: none ({reason})",
                    "trust self-asserted (no --trust at verify time)",
                ]
            )
        )

    return RunReport(
        generated_at=_utc_now_iso(),
        state=verification.state if verification is not None else outcome.state,
        bundle_id=(
            (verification.bundle_id or None)
            if verification is not None
            else outcome.attest_bundle_id
        ),
        exit_code=result.exit_code,
        items=_item_map(
            item1, item2, item3, item4, item5, item6, item7, item8, item9, item10, item11,
        ),
    )


def _adapter_identity(harness_id: str) -> str:
    """One segment's harness identity: the registry's declared facts when
    the harness is registered, an honest ``unregistered`` otherwise."""
    try:
        adapter: HarnessAdapter = get_adapter(harness_id)
    except EvalError:
        return f"{harness_id} (unregistered)"
    version = adapter.version_range or "version unclaimed"
    return f"{harness_id} {version} ({adapter.evidence_tier})"


def _read_segment_summary(record_dir: Path) -> dict[str, Any] | None:
    try:
        return read_summary(record_dir)
    except (RecordError, OSError, ValueError, UnicodeError):
        return None


def _segment_capture_parts(record_dir: Path) -> tuple[str, str]:
    """One segment's capture-tier row (tier + mediation) from its record
    dir; the mediated half is a separate named fact from the same read."""
    summary = _read_segment_summary(record_dir)
    counts = (summary or {}).get("counts") or {}
    tool_calls = counts.get("tool_call", 0)
    denials = counts.get("policy_denied", 0)
    mediated_calls = tool_calls or denials or counts.get("tool_result", 0)
    mediated = (
        f"mediated {tool_calls} proxied calls ({denials} policy denials)"
        if mediated_calls
        else "mediated none (unmediated run)"
    )
    try:
        bundle = read_bundle(record_dir / "observe-bundle.json")
        return f"observed {bundle.evidence_tier} · {mediated}", mediated
    except (OSError, ValueError, UnicodeError):
        return (
            f"observed unknown (record unreadable) · {mediated}" if summary else
            "n/a (record unreadable)",
            mediated if summary else "n/a (record unreadable)",
        )


def _segment_changes(record_dir: Path) -> str:
    """One segment's changes fact from its record dir's observe bundle."""
    summary = _read_segment_summary(record_dir)
    if summary is None:
        return "n/a (record unreadable)"
    try:
        bundle = read_bundle(record_dir / "observe-bundle.json")
    except (OSError, ValueError, UnicodeError):
        return "changes unknown (observe bundle unreadable)"
    git = bundle.git
    if git is None:
        return "no git section in the observe bundle"
    if not git.available:
        return f"git unavailable ({git.reason or 'no reason given'})"
    dirty = git.dirty
    state_word = "unknown" if dirty is None else ("dirty" if dirty else "clean")
    return f"{state_word} ({len(tuple(git.commits or ()))} commits)"


def from_thread_record(record: ThreadRecord) -> RunReport:
    """Build the run-summary report for ``paa thread show``.

    Thread granularity is honest: thread-level facts (workspace, mandate
    basis/assurance, harness identities, per-segment capture tiers, exit
    counts, evidence pointers) render in the block; per-segment detail
    stays in the table the door already prints.
    """
    segments: list[Segment] = list(record.segments)
    mandate = record.mandate if isinstance(record.mandate, dict) else {}

    # 1. Outcome and run ID — thread status + thread id.
    item1 = _fact(f"{record.status.value} · thread {record.id}")

    # 2. Repository and final commit/diff identity — workspace only;
    #    commit identity is per-segment.
    item2 = _fact(
        f"workspace {record.workspace} · commit identity per-segment "
        "(each segment's record dir holds its own git facts)"
    )

    # 3. Mandate basis and requester assurance.
    asserted = mandate.get("requester_asserted")
    if mandate.get("basis") and isinstance(asserted, dict):
        item3 = _fact(
            f"basis {mandate.get('basis')} · "
            f"requester {asserted.get('kind', '?')}:{asserted.get('id', '?')} · "
            f"assurance {mandate.get('identity_assurance', 'unknown')}"
        )
    else:
        item3 = _absent("the thread's mandate payload is missing or malformed")

    # 4. Policy profile/version.
    label = mandate.get("policy_label")
    version = mandate.get("policy_version")
    if label or version:
        shown = str(version)[:12] if version else "unknown"
        item4 = _fact(f"label {label or 'unknown'} · version sha256:{shown}")
    else:
        item4 = _absent("the mandate carries no policy label or version")

    # 5. Harness name/version and sandbox backend/level — registry lookup
    #    per segment (declared facts), unregistered named as such.
    if segments:
        item5 = _fact("; ".join(_adapter_identity(seg.harness) for seg in segments))
    else:
        item5 = _absent("no segments yet")

    # 6. Capture tier and mediation coverage — per segment, from each
    #    segment's record dir when readable.
    if segments:
        tier_parts: list[str] = []
        for seg in segments:
            name = seg.segment_id[:8]
            if not seg.record_run_dir:
                tier_parts.append(f"{name}: no record dir (plainly contained)")
                continue
            tier_parts.append(f"{name}: {_segment_capture_parts(Path(seg.record_run_dir))[0]}")
        item6 = _fact(" · ".join(tier_parts), "derived")
    else:
        item6 = _absent("no segments yet")

    # 7. Changes detected — per segment via record dirs when readable.
    if any(seg.record_run_dir for seg in segments):
        change_parts: list[str] = []
        for seg in segments:
            name = seg.segment_id[:8]
            if not seg.record_run_dir:
                change_parts.append(f"{name}: no record dir (plainly contained)")
                continue
            change_parts.append(f"{name}: {_segment_changes(Path(seg.record_run_dir))}")
        item7 = _fact(" · ".join(change_parts), "live")
    else:
        item7 = _absent("no segment ran under --record, so no per-segment changes exist")

    # 8. Commands/tests and exact exit statuses — the exits the table
    #    already shows, summarized: open / clean / non-zero counts.
    if segments:
        open_n = sum(1 for seg in segments if seg.is_open)
        green = sum(1 for seg in segments if seg.exit_code == 0)
        red = sum(
            1 for seg in segments if seg.exit_code is not None and seg.exit_code != 0
        )
        item8 = _fact(f"{open_n} open · {green} clean exit · {red} non-zero exit")
    else:
        item8 = _absent("no segments yet")

    # 9. Approvals and policy denials — a thread-level absence by design.
    item9 = _absent(
        "approvals and denials live in each segment's record and the ledger, "
        "not the thread record"
    )

    # 10. Unknown/missing evidence — the roll-up.
    missing: list[str] = []
    open_segments = [seg for seg in segments if seg.is_open]
    if open_segments:
        missing.append(f"{len(open_segments)} open segment(s)")
    unreadable = [
        seg.segment_id[:8]
        for seg in segments
        if seg.record_run_dir and _read_segment_summary(Path(seg.record_run_dir)) is None
    ]
    if unreadable:
        missing.append(f"record dirs unreadable for segments: {', '.join(unreadable)}")
    for index, candidate in (
        (3, item3),
        (4, item4),
        (5, item5),
        (6, item6),
        (7, item7),
        (9, item9),
    ):
        if not candidate.present:
            missing.append(f"item {index}: {candidate.absence_reason}")
    item10 = (
        _fact("; ".join(missing)) if missing else _absent("none")
    )

    # 11. Bundle location, digest and signer/trust status — evidence
    #     pointers; no thread-level attested bundle exists.
    record_dirs = [seg.record_run_dir for seg in segments if seg.record_run_dir]
    if record_dirs:
        item11 = _fact(
            "records: "
            + "; ".join(record_dirs)
            + " · no attested bundle at thread level — verify each "
            "segment's bundle (paa verify <bundle-dir>)"
        )
    else:
        item11 = _absent("no record dirs (stints ran plainly contained)")

    return RunReport(
        generated_at=_utc_now_iso(),
        state=record.status.value,
        bundle_id=None,
        exit_code=None,
        items=_item_map(
            item1, item2, item3, item4, item5, item6, item7, item8, item9, item10, item11,
        ),
    )


def from_verification(
    result: VerificationResult,
    bundle_dir: Path,
    *,
    trust: str = "self-asserted",
) -> RunReport:
    """Build the run-summary report from a verified attested bundle.

    Every item the bundle signs carries ``provenance="signed"``; the
    facts come from the bundle's own sections (read via
    :func:`paa.attest.verify.read_section`) and the verifier's result —
    the report layer never re-derives a §6.3 state or the exit contract.

    ``trust`` is the door's trust fact (``self-asserted`` by default, or
    ``trusted (pinned by --trust)`` when the verify door pinned a key) —
    the builder cannot know it from the bundle alone, so the door states
    it.

    The bundle is expected to have been verified by the caller (the
    verify/pr doors verify first); a manifest that fails to read raises
    the underlying ``ValueError``/``OSError`` rather than inventing facts.
    """
    manifest = read_manifest(bundle_dir / "manifest.json")

    def _section(name: str) -> dict[str, Any]:
        sha = next(
            (
                str(s["sha256"])
                for s in manifest.get("sections", [])
                if s.get("name") == name
            ),
            "",
        )
        if not sha:
            return {}
        section = read_section(bundle_dir, sha)
        return section if isinstance(section, dict) else {}

    mandate_section = _section("mandate")
    diff_section = _section("diff")
    commands_section = _section("commands")
    tests_section = _section("tests")
    approvals_section = _section("approvals")
    evidence_section = _section("evidence")

    git_facts = diff_section.get("git") or {}

    # 1. Outcome and run ID — the §6.3 state, carried as data.
    item1 = _fact(f"{result.state} · bundle {result.bundle_id}", "signed")

    # 2. Repository and final commit/diff identity — the signed git block.
    if git_facts.get("available"):
        commits = git_facts.get("commits_since") or []
        since = git_facts.get("since")
        since_part = f" since {since}" if since else ""
        item2 = _fact(
            f"{diff_section.get('workspace', '?')} · head {git_facts.get('head') or 'unknown'} · "
            f"{len(commits)} commits{since_part}",
            "signed",
        )
    else:
        item2 = _fact(
            f"git unavailable ({git_facts.get('reason') or 'no reason given'})",
            "signed",
        )

    # 3. Mandate basis and requester assurance — the signed mandate.
    requester = mandate_section.get("requester_asserted") or {}
    item3 = _fact(
        f"goal {mandate_section.get('goal', '?')} · "
        f"basis {mandate_section.get('basis', '?')} · "
        f"requester {requester.get('kind', '?')}:{requester.get('id', '?')} · "
        f"assurance {mandate_section.get('identity_assurance', 'unknown')}",
        "signed",
    )

    # 4. Policy profile/version — the mandate's content-addressed version.
    policy_label = mandate_section.get("policy_label")
    policy_version = mandate_section.get("policy_version")
    item4 = _fact(
        f"label {policy_label or 'unknown'} · "
        f"version sha256:{str(policy_version)[:12] if policy_version else 'unknown'}",
        "signed",
    )

    # 5. Harness name/version and sandbox backend/level — the bundle
    #    carries no harness identity today; the absence is named, never
    #    invented.
    item5 = _absent(
        "the attested bundle carries no harness identity (read the run's "
        "flight record for the command and containment)",
        "signed",
    )

    # 6. Capture tier and mediation coverage — the evidence rows carry a
    #    tier each; the bundle does not carry proxy counts.
    evidence_rows = evidence_section.get("bundles") or []
    if evidence_rows:
        tiers = sorted({str(row.get("evidence_tier", "unknown")) for row in evidence_rows})
        item6 = _fact(
            f"evidence rows at tier {', '.join(tiers)} ({len(evidence_rows)} rows) · "
            "mediation coverage not carried by the bundle",
            "signed",
        )
    else:
        item6 = _absent(
            "the bundle embeds no evidence rows, so no capture tier is signed",
            "signed",
        )

    # 7. Changes detected — the signed git block's own verdict.
    if git_facts.get("available"):
        status = str(git_facts.get("status", "") or "")
        status_lines = len([line for line in status.splitlines() if line.strip()])
        state_word = "dirty" if status.strip() else "clean"
        item7 = _fact(
            f"{state_word} ({len(git_facts.get('commits_since') or [])} commits, "
            f"{status_lines} status lines)",
            "signed",
        )
    else:
        item7 = _fact(
            f"git unavailable ({git_facts.get('reason') or 'no reason given'})",
            "signed",
        )

    # 8. Commands/tests and exact exit statuses — per entry, exact.
    def _rows(section: dict[str, Any], kind: str) -> list[str]:
        parts: list[str] = []
        for row in section.get("entries") or []:
            argv = " ".join(str(a) for a in row.get("command", []))
            exit_code = row.get("exit_code")
            source = row.get("source", "?")
            state = row.get("state")
            exit_text = (
                "exit unknown (asserted; no outcome claimed)"
                if exit_code is None
                else f"exit {exit_code}"
            )
            suffix = f" ({state})" if state else ""
            parts.append(f"{kind} [{source}]: {argv} {exit_text}{suffix}")
        return parts

    row_parts = _rows(commands_section, "command") + _rows(tests_section, "test")
    if row_parts:
        item8 = _fact(" · ".join(row_parts), "signed")
    else:
        item8 = _absent("no commands or tests are recorded in the bundle", "signed")

    # 9. Approvals and policy denials — the decisions, not just the count.
    approval_rows = approvals_section.get("entries") or []
    if approval_rows:
        decisions = "; ".join(
            f"{(row.get('approver_asserted') or {}).get('id', '?')} "
            f"{row.get('decision', '?')} (asserted, not authenticated)"
            for row in approval_rows
        )
        item9 = _fact(f"{len(approval_rows)} approval(s): {decisions}", "signed")
    else:
        item9 = _fact(f"{result.approvals} approval(s) recorded", "signed")

    # 10. Unknown/missing evidence — the verifier's own warnings.
    if result.warnings:
        item10 = _fact("; ".join(result.warnings), "signed")
    else:
        item10 = _absent("none (the verifier raised no warnings)", "signed")

    # 11. Bundle location, digest and signer/trust status.
    item11 = _fact(
        f"bundle {bundle_dir} · id {result.bundle_id} · "
        f"chain root {result.chain_root} · "
        f"signed key {result.key_id or 'unknown'} ({result.algorithm or 'unknown'}) · "
        f"trust {trust}",
        "signed",
    )

    return RunReport(
        generated_at=_utc_now_iso(),
        state=result.state,
        bundle_id=result.bundle_id or None,
        exit_code=None,
        items=_item_map(
            item1, item2, item3, item4, item5, item6, item7, item8, item9, item10, item11,
        ),
    )

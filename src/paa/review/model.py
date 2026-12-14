"""The ``paa-review/1`` model: findings as inert evidence, plus the builder.

T-010 (W4-IMPL-01): the seventh member of the repo's versioned contracts,
following the pattern its siblings pin (the ``REPORT_SCHEMA``/``read_report``
discipline of :mod:`paa.report.schema`, the "constant + read-refusal +
golden" shape the design cites).

NEW_PRODUCT_SPEC.md P1.4: *"Allow a second harness or deterministic analyzer
to inspect the exact final diff and return structured findings. The review
result is evidence, not authorization to merge. A model cannot convert a
failing test or denied action into a pass."* This module holds the artifact's
shape; :mod:`paa.review.analyzer` is the deterministic analyzer (a pure
function over diff text — bundle content is never executed, the §4.2 rule the
verifier already holds); :mod:`paa.review.schema` is the wire contract and its
hostile-input gate.

Three invariants, one per class:

* :class:`Finding` — every finding is *inert evidence*: the ``excerpt`` is a
  single flattened line (no control characters survive), the ``path`` is a
  navigational label that can never be a traversal vector, and the finding
  names a *pattern*, never a judgment ("matches the pem-private-key shape",
  never "this is a secret").
* :class:`ReviewResult` — the artifact states what it reviewed (the bundle's
  diff identity), what it cost (``review_time_ms``), and what it did NOT
  review (:data:`not_applicable` — a named absence, never a silent skip).
* :func:`from_attested_bundle` — the builder reads the bundle's **signed
  diff section** through the verifier's own read seam and checks the blob's
  bytes against the manifest-declared ``sha256`` before trusting the parsed
  JSON (a JSON-preserving tamper — ``git.diff`` rewritten inside the blob —
  is a refusal, so the artifact's identity claim is verified, not trusted).
  It measures its own wall time at that seam. Every foreseen hostile shape
  is a :class:`ReviewRefused` — a structured refusal the CLI turns into
  exit 1 — never a traceback.

The evidence-not-authorization rule is structural: nothing in this package
writes into ``paa.cli.attest.EXIT_BY_STATE``, ``VerificationResult`` or any
state the verify door consumes — the review stage has no write path into a
verdict, so findings cannot become authorization.

A second-harness reviewer (the ``HarnessAdapter`` registry pattern) is a
deliberately absent seam: the deterministic analyzer is the required default
and no harness adapter consumes diffs yet. When one lands, it rides the same
:class:`ReviewResult` — the artifact's shape does not assume this analyzer.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

__all__ = [
    "EVIDENCE_NOTE",
    "MAX_FINDINGS",
    "PATTERNS",
    "SEVERITIES",
    "Finding",
    "ReviewRefused",
    "ReviewResult",
    "ReviewTarget",
    "from_attested_bundle",
    "review_payload",
]

#: The artifact's own honesty statement, carried as data on every payload:
#: a reviewer reading a ``paa-review/1`` artifact is told, in the artifact,
#: what the spec says in prose — findings are evidence, not authorization.
EVIDENCE_NOTE = (
    "review findings are evidence, not authorization to merge; they never "
    "alter a verify exit code or state"
)

#: The closed severity vocabulary. ``critical`` means "the pattern's shape is
#: the kind a reviewer must look at before trusting the change"; it is a
#: property of the *pattern*, fixed in the analyzer — the stage never grades
#: a change, so no severity is derived from anything but the pattern match.
SEVERITIES: tuple[str, ...] = ("info", "warning", "critical")

#: The closed pattern vocabulary — the analyzer's identity. A finding whose
#: pattern is outside this set was not produced by this stage and is refused
#: at the contract gate (:mod:`paa.review.schema`), not reinterpreted.
PATTERNS: tuple[str, ...] = (
    "pem-private-key",
    "aws-access-key-id",
    "provider-api-key",
    "github-token",
    "slack-token",
    "generic-credential-assignment",
    "binary-blob",
    "path-traversal-shape",
    "oversized-hunk",
    "mass-deletion",
)

#: The artifact's findings cap. The analyzer stops *materializing* findings
#: here — matches past the cap are still counted (``stats["findings_total"]``)
#: but their objects are never built, so a hostile flood of matches costs a
#: linear scan, not a gigabyte of Finding objects — and the builder turns the
#: counted overflow into ``findings_truncated`` (a named truncation, never a
#: silent one). The wire schema's ``maxItems`` refuses a hand-built payload
#: beyond the cap, so a million-finding artifact is a refusal, not a
#: denial-of-service.
MAX_FINDINGS = 512

Severity = Literal["info", "warning", "critical"]


class ReviewRefused(Exception):
    """The stage refused to review: a named refusal, never a traceback.

    Raised for every foreseen hostile or unusable input — a missing or
    foreign manifest, an unreadable diff section, a diff over the review
    budget. The message is the operator-facing sentence; the CLI door
    prints it and exits 1. The door's exit says *the stage could not run*,
    never anything about the reviewed change's quality.
    """


class Finding(BaseModel):
    """One structured finding: a named pattern, inert evidence only.

    ``excerpt`` is flattened at construction by the analyzer (one line, no
    control characters, bounded length) — the escape discipline of
    :mod:`paa.report.escape` applied before the value enters the model, so
    no rendering path can be surprised by a hostile byte. ``path`` is the
    diff-side file label with ``..`` segments defanged (the verbatim shape
    lives in the ``excerpt``, where it is inert); the contract gate refuses
    any ``path`` that still carries a traversal segment, so a finding can
    never become a filesystem instruction for a consumer.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    pattern: str
    severity: Severity
    path: str = ""
    excerpt: str = ""
    detail: str = ""


class ReviewTarget(BaseModel):
    """The diff identity the stage reviewed.

    ``diff_section_sha256`` is the manifest-declared digest of the bundle's
    diff section — and the builder has verified the section's bytes hash to
    it (a blob whose bytes disagree with the declaration is refused, so
    this identity claim is checked, not trusted; the signature over the
    digest chain remains the verify door's job, and this field is what
    lets its verdict be cross-referenced to this artifact).
    ``diff_sha256`` is the digest of the exact diff *text* the analyzer ran
    over, so two artifacts can be compared without the bundle.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["attested-bundle"] = "attested-bundle"
    bundle_id: str = ""
    diff_section_sha256: str = ""
    diff_sha256: str = ""
    head: str = ""
    workspace: str = ""


class ReviewResult(BaseModel):
    """The review stage's whole output, ready for its wire projection.

    ``findings`` never exceeds :data:`MAX_FINDINGS` (the analyzer truncates
    and says so via ``findings_truncated``); ``not_applicable`` carries the
    named absences ("no diff text: git was unavailable when the bundle was
    built"); ``review_time_ms`` is the stage's own wall time measured at the
    read seam — the metric T-012's cost accounting consumes. The model is
    the one object the CLI renders three ways from (text, JSON, and the
    exit contract), and it derives no verdict from anything.
    """

    model_config = ConfigDict(extra="forbid")

    generated_at: str
    target: ReviewTarget
    review_time_ms: float
    diff_stats: dict[str, int]
    findings: list[Finding]
    findings_truncated: bool = False
    not_applicable: list[str] = []


def review_payload(result: ReviewResult) -> dict[str, Any]:
    """The ``paa-review/1`` wire payload: the model plus its tag and version.

    Pure projection — the values are already inert by construction (the
    analyzer flattens excerpts, defangs paths), so the payload adds only
    the identity fields the contract gate requires.
    """
    from paa.review.schema import REVIEW_SCHEMA, REVIEW_VERSION

    return {
        "review": REVIEW_SCHEMA,
        "review_version": REVIEW_VERSION,
        "generated_at": result.generated_at,
        "evidence_note": EVIDENCE_NOTE,
        "target": result.target.model_dump(),
        "review_time_ms": result.review_time_ms,
        "diff_stats": dict(result.diff_stats),
        "findings": [finding.model_dump() for finding in result.findings],
        "findings_truncated": result.findings_truncated,
        "not_applicable": list(result.not_applicable),
    }


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def from_attested_bundle(bundle_dir: Path) -> ReviewResult:
    """Review the signed diff section of the attested bundle at ``bundle_dir``.

    The seam discipline: the manifest is read through
    :func:`paa.attest.bundle.read_manifest` (a foreign or unreadable
    manifest is a refusal, never a reinterpretation), the diff section is
    read through the verifier's own bounded, read-only blob seam with its
    digest checked against the manifest-declared ``sha256`` — parsed JSON
    is trusted only when the bytes verify — and the analyzer is a pure
    function over the resulting diff *text*. Nothing from the bundle is
    executed.

    Every foreseen hostile shape raises :class:`ReviewRefused` by name:
    a missing manifest, a foreign schema tag, a bundle that declares no
    diff section, a section blob that is absent or not UTF-8 JSON, a
    section whose bytes do not hash to the manifest-declared digest (the
    JSON-preserving tamper), a diff text that is not UTF-8 encodable (a
    lone-surrogate escape), a diff section without its git block, and a
    diff over the analyzer's review budget. ``review_time_ms`` brackets
    the whole read+analyze seam.
    """
    started = time.perf_counter()
    refusals: list[str] = []

    manifest = _read_bundle_manifest(bundle_dir, refusals)
    if manifest is None:
        raise ReviewRefused(refusals[0])
    bundle_id = str(manifest.get("bundle_id") or "")

    section_sha = _diff_section_digest(manifest, refusals)
    if section_sha is None:
        raise ReviewRefused(refusals[0])

    section = _read_diff_section(bundle_dir, section_sha, refusals)
    if section is None:
        raise ReviewRefused(refusals[0])

    git_block = section.get("git")
    if not isinstance(git_block, dict):
        raise ReviewRefused(
            f"{bundle_dir}: the diff section carries no git block "
            f"(git={type(git_block).__name__})"
        )

    workspace = str(section.get("workspace") or "")
    head = str(git_block.get("head") or "")
    available = git_block.get("available") is True
    raw_diff = git_block.get("diff")

    not_applicable: list[str] = []
    if not available:
        reason = str(git_block.get("reason") or "no reason given")
        not_applicable.append(
            "no diff text reviewed: git was unavailable when this bundle "
            f"was built ({reason})"
        )
    elif not isinstance(raw_diff, str):
        not_applicable.append(
            "no diff text reviewed: the diff section's git.diff is not text "
            f"({type(raw_diff).__name__})"
        )
        raw_diff = ""
    elif not raw_diff.strip():
        not_applicable.append(
            "no diff text reviewed: the signed diff is empty (a clean tree, "
            "or git saw nothing to report)"
        )

    diff_text = raw_diff if isinstance(raw_diff, str) else ""

    # The analyzer is the one place a diff-size budget is enforced; keep the
    # import local so the model→analyzer edge stays acyclic (the analyzer
    # imports this module's Finding type).
    from paa.review.analyzer import FINDINGS_TOTAL, analyze_diff

    findings, stats = analyze_diff(diff_text)
    # The engine materialized at most MAX_FINDINGS objects and counted every
    # match; the counted overflow is the named truncation fact. The count
    # itself stays on the wire (diff_stats) — honest evidence, not a silent
    # drop.
    findings_total = int(stats[FINDINGS_TOTAL])
    truncated = findings_total > len(findings)

    # analyze_diff guarantees diff_text is UTF-8 encodable (it refuses a
    # lone-surrogate text by name), so this encode cannot raise.
    review_time_ms = (time.perf_counter() - started) * 1000.0
    return ReviewResult(
        generated_at=_utc_now_iso(),
        target=ReviewTarget(
            bundle_id=bundle_id,
            diff_section_sha256=section_sha,
            diff_sha256=hashlib.sha256(diff_text.encode("utf-8")).hexdigest(),
            head=head,
            workspace=workspace,
        ),
        review_time_ms=review_time_ms,
        diff_stats=dict(stats),
        findings=findings,
        findings_truncated=truncated,
        not_applicable=not_applicable,
    )


def _read_bundle_manifest(
    bundle_dir: Path, refusals: list[str]
) -> dict[str, Any] | None:
    """The manifest, read through the attest module's own schema gate.

    A missing, unreadable, non-JSON or foreign-tag manifest is a named
    refusal — a directory that is not a ``paa-attest-bundle/1`` must not be
    silently reinterpreted into a review target.
    """
    from paa.attest.bundle import read_manifest

    manifest_path = Path(bundle_dir) / "manifest.json"
    try:
        return read_manifest(manifest_path)
    except (OSError, ValueError, json.JSONDecodeError, UnicodeError) as exc:
        refusals.append(f"{manifest_path} is not a readable bundle manifest: {exc}")
        return None


def _diff_section_digest(manifest: dict[str, Any], refusals: list[str]) -> str | None:
    """The manifest-declared digest of the diff section (the signed identity)."""
    sections = manifest.get("sections")
    if not isinstance(sections, list):
        refusals.append(
            "the bundle manifest declares no sections array; there is no "
            "diff section to review"
        )
        return None
    for entry in sections:
        if isinstance(entry, dict) and entry.get("name") == "diff":
            sha = entry.get("sha256")
            if isinstance(sha, str) and sha:
                return sha
            refusals.append(
                "the bundle manifest's diff section entry carries no usable "
                f"sha256 ({sha!r})"
            )
            return None
    refusals.append(
        "the bundle manifest declares no diff section; there is no exact "
        "final diff to review"
    )
    return None


def _read_diff_section(
    bundle_dir: Path, section_sha: str, refusals: list[str]
) -> dict[str, Any] | None:
    """The signed diff section's payload, integrity-checked.

    :func:`paa.attest.verify._load_section` is the verifier's own bounded,
    read-only blob seam — the one that returns the raw bytes *for hashing*
    alongside the parsed payload. ``read_section`` would hand back parsed
    JSON only (its docstring: consumers needing certainty must call
    ``verify_bundle`` first), so the builder checks the digest itself: the
    blob's bytes must hash to the manifest-declared ``sha256`` — the
    manifest's section digests are the signed chain — before the parsed
    JSON is trusted. A JSON-preserving tamper (``git.diff`` rewritten
    inside the blob at its content-addressed path) leaves bytes that
    disagree with the declaration and is refused by name, so the artifact's
    ``diff_section_sha256`` claim can never silently describe text the
    stage did not review.

    ``None`` with a named refusal when the blob is absent or not UTF-8 JSON
    (the seam cannot distinguish the two — the refusal says exactly that)
    or when its bytes do not verify.
    """
    from paa.attest.verify import _load_section

    data, section, _problem = _load_section(Path(bundle_dir), section_sha)
    if data is None or section is None:
        refusals.append(
            f"the bundle's diff section ({section_sha[:12]}…) is unreadable: "
            "the blob is absent, or it is not UTF-8 JSON"
        )
        return None
    actual = hashlib.sha256(data).hexdigest()
    if actual != section_sha:
        refusals.append(
            f"the bundle's diff section does not verify: its bytes hash to "
            f"sha256:{actual[:12]}…, not the manifest-declared "
            f"sha256:{section_sha[:12]}… — the section was tampered with "
            "after signing, and it is not reviewed"
        )
        return None
    return section

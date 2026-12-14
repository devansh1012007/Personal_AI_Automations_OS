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
* :func:`from_attested_bundle` — the builder reads the bundle's **signed diff
  section** through :func:`paa.attest.verify.read_section` and measures its
  own wall time at that seam. Every foreseen hostile shape is a
  :class:`ReviewRefused` — a structured refusal the CLI turns into exit 1 —
  never a traceback.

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

#: The artifact's findings cap. The analyzer stops naming findings here and
#: sets ``findings_truncated`` (a named truncation, never a silent one); the
#: wire schema's ``maxItems`` refuses a payload beyond it, so a hand-built
#: million-finding artifact is a refusal, not a denial-of-service.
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

    ``diff_section_sha256`` is the digest the bundle's manifest declares for
    its diff section (the signed identity a reviewer matches against a
    verified manifest — tamper-evidence is the verify door's job, and this
    field is what lets its verdict be cross-referenced to this artifact).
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
    read through :func:`paa.attest.verify.read_section` — the read-only
    consumer seam, bounded by the verifier's own ``MAX_BLOB_BYTES`` — and
    the analyzer is a pure function over the resulting diff *text*. Nothing
    from the bundle is executed.

    Every foreseen hostile shape raises :class:`ReviewRefused` by name:
    a missing manifest, a foreign schema tag, a bundle that declares no
    diff section, a section blob that is absent or not UTF-8 JSON, a diff
    section without its git block, and a diff over the analyzer's review
    budget. ``review_time_ms`` brackets the whole read+analyze seam.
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
    from paa.review.analyzer import analyze_diff

    findings, stats = analyze_diff(diff_text)
    if len(findings) > MAX_FINDINGS:
        findings = findings[:MAX_FINDINGS]
        truncated = True
    else:
        truncated = False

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
    """The signed diff section's payload, via the verifier's read seam.

    :func:`paa.attest.verify.read_section` returns ``None`` for an absent
    blob *or* a blob that is not UTF-8 JSON — it cannot distinguish them,
    so the refusal names exactly that ambiguity instead of guessing one.
    """
    from paa.attest.verify import read_section

    section = read_section(Path(bundle_dir), section_sha)
    if section is None:
        refusals.append(
            f"the bundle's diff section ({section_sha[:12]}…) is unreadable: "
            "the blob is absent, or it is not UTF-8 JSON"
        )
        return None
    return section

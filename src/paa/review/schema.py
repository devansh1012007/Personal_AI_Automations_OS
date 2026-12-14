"""The ``paa-review/1`` contract: schema constant, hostile-input gate, reader.

T-010 (W4-IMPL-01): mirrors the discipline its sibling contracts pin — the
``REPORT_SCHEMA = "paa-report/1"`` constant plus the tag-refusing reader
(:mod:`paa.report.schema`, the "constant + read-refusal + golden-literal"
pattern). ``/1`` is the only version; there is no negotiation. A future
``/2`` would add a new constant and make readers accept both — never
reinterpret in place.

Three pieces:

* :data:`REVIEW_JSON_SCHEMA` — the hand-written JSON-Schema document,
  restricted to the keyword subset :mod:`paa.validation.schema_validator`
  actually enforces (no ``$ref``, no ``model_json_schema()`` — a validator
  that silently skips a keyword is a schema that lies by leniency). The
  object shapes allow unknown properties at the wire level (additive keys
  are the ``/1`` extension point); the *core* shape is guarded by
  :func:`review_from_payload`, whose models are ``extra="forbid"``.
* :func:`validate_review` — the hostile-input gate: a non-object payload, a
  missing or foreign tag, a missing required field, an oversized findings
  array, a non-object finding block, an unknown or duplicate finding id, a
  severity or pattern outside the closed vocabulary, a finding path that
  carries a ``..`` traversal segment, and type violations are all refused
  by name, never reinterpreted.
* :func:`read_review` — the file reader with the ``read_summary`` sentence
  shape: a document that is not a ``paa-review/1`` review is refused, not
  loaded anyway, and a document with duplicate JSON keys is refused, not
  collapsed (plain ``json.loads`` silently keeps the last value for a
  duplicated key — a payload whose bytes disagree with its parse is
  exactly the shape a tamperer wants, so the reader holds the same
  ``object_pairs_hook`` posture as the CI binding script).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from paa.review.model import (
    MAX_FINDINGS,
    PATTERNS,
    SEVERITIES,
    ReviewResult,
)
from paa.validation.schema_validator import validate_instance

__all__ = [
    "REVIEW_JSON_SCHEMA",
    "REVIEW_SCHEMA",
    "REVIEW_VERSION",
    "read_review",
    "review_from_payload",
    "validate_review",
]

#: The contract tag. Additive changes only within ``/1``.
REVIEW_SCHEMA = "paa-review/1"

#: The payload's own version, distinct from the tag so a future additive
#: field-set bump inside ``/1`` stays expressible.
REVIEW_VERSION = 1

#: The traversal shape a finding ``path`` may never carry: a ``..`` segment
#: on either separator style. The analyzer defangs such segments before a
#: finding is built, so producer output always passes this gate; a payload
#: that carries the raw shape was not produced by this stage.
_TRAVERSAL_SEGMENT = re.compile(r"(?:^|[\\/])\.\.(?:$|[\\/])")

_FINDING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "pattern": {"enum": list(PATTERNS)},
        "severity": {"enum": list(SEVERITIES)},
        "path": {"type": "string"},
        "excerpt": {"type": "string"},
        "detail": {"type": "string"},
    },
    "required": ["id", "pattern", "severity", "path", "excerpt", "detail"],
    # Wire-level additive extension point: unknown finding keys ride /1 too.
    # The strict loader (review_from_payload) refuses them via the model.
    "additionalProperties": True,
}

_TARGET_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {"type": "string"},
        "bundle_id": {"type": "string"},
        "diff_section_sha256": {"type": "string"},
        "diff_sha256": {"type": "string"},
        "head": {"type": "string"},
        "workspace": {"type": "string"},
    },
    "required": [
        "kind",
        "bundle_id",
        "diff_section_sha256",
        "diff_sha256",
        "head",
        "workspace",
    ],
    "additionalProperties": True,
}

#: The hand-written schema document. ``maxItems`` on ``findings`` mirrors the
#: analyzer's truncation cap, so a hand-built oversized artifact is a
#: refusal, not a denial-of-service. No ``$ref``: every keyword here is one
#: the validator enforces (pinned by the tests).
REVIEW_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "paa-review/1",
    "description": (
        "The independent review stage's findings artifact (spec P1.4): "
        "structured findings over an attested bundle's exact final diff, "
        "additive within /1. Evidence, not authorization."
    ),
    "type": "object",
    "properties": {
        "review": {"enum": [REVIEW_SCHEMA]},
        "review_version": {"enum": [REVIEW_VERSION]},
        "generated_at": {"type": "string"},
        "evidence_note": {"type": "string"},
        "target": _TARGET_SCHEMA,
        "review_time_ms": {"type": "number"},
        "diff_stats": {
            "type": "object",
            "properties": {
                "added": {"type": "integer"},
                "deleted": {"type": "integer"},
                "files": {"type": "integer"},
            },
            "required": ["added", "deleted", "files"],
            "additionalProperties": True,
        },
        "findings": {
            "type": "array",
            "maxItems": MAX_FINDINGS,
            "items": _FINDING_SCHEMA,
        },
        "findings_truncated": {"type": "boolean"},
        "not_applicable": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "review",
        "review_version",
        "generated_at",
        "evidence_note",
        "target",
        "review_time_ms",
        "diff_stats",
        "findings",
        "findings_truncated",
        "not_applicable",
    ],
    # Wire-level additive extension point: consumers of /1 must tolerate
    # additive keys (the sibling contracts' evolution rule).
    "additionalProperties": True,
}

#: The fields :func:`review_from_payload` maps into the model.
_CORE_FIELDS = frozenset(
    {
        "review",
        "review_version",
        "generated_at",
        "evidence_note",
        "target",
        "review_time_ms",
        "diff_stats",
        "findings",
        "findings_truncated",
        "not_applicable",
    }
)

_FINDING_FIELDS = frozenset({"id", "pattern", "severity", "path", "excerpt", "detail"})
_TARGET_FIELDS = frozenset(
    {"kind", "bundle_id", "diff_section_sha256", "diff_sha256", "head", "workspace"}
)


def validate_review(obj: Any) -> tuple[bool, list[str]]:
    """The hostile-input gate: ``(ok, problems)`` for one candidate payload.

    Refuses, each by name and never by reinterpretation: a non-object
    payload; a missing or foreign ``review`` tag; a missing or wrong
    ``review_version``; any missing required field; type violations on the
    scalar fields; a ``findings`` array that is missing, not an array, or
    oversized; a finding block that is not an object, carries an unknown or
    duplicate ``id``, a severity/pattern outside the closed vocabulary, a
    non-string field, or a ``path`` with a ``..`` traversal segment; and a
    ``target``/``diff_stats`` block that is not an object of the right
    scalar types.
    """
    problems: list[str] = []
    if not isinstance(obj, dict):
        return False, [f"not a JSON object ({type(obj).__name__})"]

    tag = obj.get("review")
    if tag != REVIEW_SCHEMA:
        problems.append(f"not a {REVIEW_SCHEMA} review (review={tag!r})")
    version = obj.get("review_version")
    if version != REVIEW_VERSION:
        problems.append(f"review_version must be {REVIEW_VERSION} (got {version!r})")

    for field in (
        "generated_at",
        "evidence_note",
        "target",
        "review_time_ms",
        "diff_stats",
        "findings",
        "findings_truncated",
        "not_applicable",
    ):
        if field not in obj:
            problems.append(f"missing required field: {field}")

    generated_at = obj.get("generated_at")
    if generated_at is not None and not isinstance(generated_at, str):
        problems.append(f"generated_at must be a string (got {type(generated_at).__name__})")
    evidence_note = obj.get("evidence_note")
    if evidence_note is not None and not isinstance(evidence_note, str):
        problems.append(f"evidence_note must be a string (got {type(evidence_note).__name__})")
    review_time = obj.get("review_time_ms")
    if review_time is not None and (
        isinstance(review_time, bool) or not isinstance(review_time, (int, float))
    ):
        problems.append(
            f"review_time_ms must be a number (got {review_time!r})"
        )
    truncated = obj.get("findings_truncated")
    if truncated is not None and not isinstance(truncated, bool):
        problems.append(
            f"findings_truncated must be a boolean (got {truncated!r})"
        )

    target = obj.get("target")
    if target is not None:
        if not isinstance(target, dict):
            problems.append(f"target must be a JSON object (got {type(target).__name__})")
        else:
            for field in (
                "kind",
                "bundle_id",
                "diff_section_sha256",
                "diff_sha256",
                "head",
                "workspace",
            ):
                value = target.get(field)
                if value is not None and not isinstance(value, str):
                    problems.append(
                        f"target.{field} must be a string (got {type(value).__name__})"
                    )
            kind = target.get("kind")
            if kind is not None and kind != "attested-bundle":
                problems.append(
                    f"target.kind must be 'attested-bundle' (got {kind!r})"
                )

    stats = obj.get("diff_stats")
    if stats is not None:
        if not isinstance(stats, dict):
            problems.append(f"diff_stats must be a JSON object (got {type(stats).__name__})")
        else:
            for field in ("added", "deleted", "files"):
                value = stats.get(field)
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, int)
                ):
                    problems.append(
                        f"diff_stats.{field} must be an integer (got {value!r})"
                    )

    not_applicable = obj.get("not_applicable")
    if not_applicable is not None:
        if not isinstance(not_applicable, list):
            problems.append(
                f"not_applicable must be an array of sentences "
                f"(got {type(not_applicable).__name__})"
            )
        else:
            for entry in not_applicable:
                if not isinstance(entry, str):
                    problems.append(
                        f"not_applicable entries must be strings (got {entry!r})"
                    )

    findings = obj.get("findings")
    if findings is not None:
        if not isinstance(findings, list):
            problems.append(
                f"findings must be an array of finding blocks "
                f"(got {type(findings).__name__})"
            )
        else:
            if len(findings) > MAX_FINDINGS:
                problems.append(
                    f"findings is oversized: {len(findings)} blocks for the "
                    f"{MAX_FINDINGS}-finding budget"
                )
            seen: set[str] = set()
            for entry in findings:
                if not isinstance(entry, dict):
                    problems.append(f"finding block is not a JSON object ({entry!r})")
                    continue
                fid = entry.get("id")
                if not isinstance(fid, str):
                    problems.append(f"finding id must be a string (got {fid!r})")
                elif fid in seen:
                    problems.append(f"duplicate finding id: {fid}")
                else:
                    seen.add(fid)
                pattern = entry.get("pattern")
                if pattern not in PATTERNS:
                    problems.append(
                        f"finding {fid!r} pattern must be one of "
                        f"{list(PATTERNS)} (got {pattern!r})"
                    )
                severity = entry.get("severity")
                if severity not in SEVERITIES:
                    problems.append(
                        f"finding {fid!r} severity must be one of "
                        f"{list(SEVERITIES)} (got {severity!r})"
                    )
                path = entry.get("path")
                if path is not None and not isinstance(path, str):
                    problems.append(
                        f"finding {fid!r} path must be a string "
                        f"(got {type(path).__name__})"
                    )
                elif isinstance(path, str) and path and _TRAVERSAL_SEGMENT.search(path):
                    problems.append(
                        f"finding {fid!r} path must not contain path traversal "
                        f"(a '..' segment; got {path!r})"
                    )
                for field in ("excerpt", "detail"):
                    value = entry.get(field)
                    if value is not None and not isinstance(value, str):
                        problems.append(
                            f"finding {fid!r} {field} must be a string "
                            f"(got {type(value).__name__})"
                        )

    if not problems:
        # The schema agrees: one walk of the same payload through the
        # committed document, so the hand gate and the hand schema cannot
        # drift apart on the happy shape either. (Skipped once a named
        # problem exists — the gate's own refusal is the answer then.)
        problems.extend(
            f"{error.path}: {error.message}" for error in validate_instance(obj, REVIEW_JSON_SCHEMA)
        )

    return (not problems, problems)


def review_from_payload(payload: dict[str, Any]) -> ReviewResult:
    """The strict ``/1`` loader: payload → :class:`~paa.review.model.ReviewResult`.

    The core shape is guarded here, not in the wire schema: unknown
    top-level fields, unknown target fields and unknown finding fields are
    refused (the models are ``extra="forbid"``), so a payload the wire
    schema accepts additively still fails loudly on the round-trip until
    the model grows the field on purpose.
    """
    from paa.review.model import Finding, ReviewTarget

    extras = sorted(set(payload) - _CORE_FIELDS)
    if extras:
        raise ValueError(f"unknown review field(s): {', '.join(extras)}")

    target_raw = payload["target"]
    if not isinstance(target_raw, dict):
        raise ValueError(f"target must be a JSON object (got {type(target_raw).__name__})")
    target_extras = sorted(set(target_raw) - _TARGET_FIELDS)
    if target_extras:
        raise ValueError(
            f"unknown target field(s): {', '.join(target_extras)}"
        )
    target = ReviewTarget.model_validate(target_raw)

    entries = payload["findings"]
    if not isinstance(entries, list):
        raise ValueError(
            f"findings must be an array of finding blocks "
            f"(got {type(entries).__name__})"
        )
    findings: list[Finding] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"finding block is not a JSON object ({entry!r})")
        fid = entry.get("id")
        if not isinstance(fid, str):
            raise ValueError(f"finding id must be a string (got {fid!r})")
        if fid in seen:
            raise ValueError(f"duplicate finding id: {fid}")
        seen.add(fid)
        unknown = sorted(set(entry) - _FINDING_FIELDS)
        if unknown:
            raise ValueError(
                f"unknown finding field(s) in block {fid}: {', '.join(unknown)}"
            )
        findings.append(Finding.model_validate(entry))

    return ReviewResult(
        generated_at=payload["generated_at"],
        target=target,
        review_time_ms=payload["review_time_ms"],
        diff_stats=dict(payload["diff_stats"]),
        findings=findings,
        findings_truncated=payload["findings_truncated"],
        not_applicable=list(payload["not_applicable"]),
    )


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """An ``object_pairs_hook`` that refuses duplicates instead of collapsing.

    ``json.loads`` silently keeps the LAST value for a duplicated key; a
    review whose bytes disagree with its parse is exactly the shape a
    tamperer wants, so the reader refuses it by name (the same posture the
    CI binding script's loader holds — one tamper stance per artifact
    family, not two).
    """
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(
                f"duplicate JSON key: {key!r} (a review with duplicate keys "
                "is refused, not collapsed)"
            )
        seen[key] = value
    return seen


def read_review(path: Path) -> ReviewResult:
    """Read ``path`` as a ``paa-review/1`` review; refuse anything else.

    A file that is not a ``paa-review/1`` review must not be silently
    reinterpreted — the tag is the format's identity (the ``read_summary``
    invariant, the cited schema-pin pattern). A non-UTF-8 file is a named
    refusal (the hostile byte class the tests pin), never a
    ``UnicodeDecodeError`` traceback, and duplicate JSON keys are refused
    by name, never collapsed.
    """
    path = Path(path)
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys
        )
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path} is not a readable review: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("review") != REVIEW_SCHEMA:
        raise ValueError(
            f"{path} is not a {REVIEW_SCHEMA} review "
            f"(review={raw.get('review') if isinstance(raw, dict) else raw!r})"
        )
    ok, problems = validate_review(raw)
    if not ok:
        raise ValueError(
            f"{path} is not a valid {REVIEW_SCHEMA} review: " + "; ".join(problems)
        )
    return review_from_payload(raw)

"""The ``paa-report/1`` contract: schema constant, hostile-input gate, reader.

T-009 (W3-DEEP-01 §D1.4.2): the sixth member of the repo's versioned
contracts, following the pattern its siblings already pin — the
``RECORD_SCHEMA = "paa-record/1"`` constant plus ``read_summary``'s tag
refusal (``src/paa/recorder/record.py``, the "constant + read-refusal +
golden-literal" pattern the design cites exactly).

Three pieces:

* :data:`REPORT_JSON_SCHEMA` — the hand-written JSON-Schema document,
  restricted to the keyword subset :mod:`paa.validation.schema_validator`
  actually enforces. ``model_json_schema()`` output is deliberately NOT
  used: it emits ``$defs``/``$ref`` links the subset ignores, and a
  validator that silently skips a ``$ref`` is a schema that lies by
  leniency. Additive keys are the wire-level extension point (the
  runner.py:111 "additive changes only within ``/1``" discipline), so the
  object schemas allow unknown properties; the *core* shape is guarded by
  :func:`report_from_payload`, whose pydantic models are ``extra="forbid"``.
* :func:`validate_report` — the hostile-input gate: a non-object payload,
  a missing or foreign tag, a missing required field, an oversized
  ``items`` array and a wrong item-block shape are all refused by name,
  never reinterpreted.
* :func:`read_report` — the file reader with ``read_summary``'s sentence
  shape: a document that is not a ``paa-report/1`` report is refused, not
  loaded anyway.

``/1`` is the only version; there is no negotiation. A future ``/2``
would add a new constant and make readers accept both — never
reinterpret in place.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

from paa.report.model import Item, ItemKey, RunReport
from paa.validation.schema_validator import validate_instance

__all__ = [
    "REPORT_ITEM_KEYS",
    "REPORT_JSON_SCHEMA",
    "REPORT_SCHEMA",
    "REPORT_VERSION",
    "read_report",
    "report_from_payload",
    "validate_report",
]

#: The contract tag. Additive changes only within ``/1``.
REPORT_SCHEMA = "paa-report/1"

#: The payload's own version, distinct from the tag so a future additive
#: field-set bump inside ``/1`` stays expressible.
REPORT_VERSION = 1

#: The eleven §6.2 item keys, in spec order — the index of the item in
#: :data:`paa.report.model.REPORT_ITEMS`, as the payload's string key.
REPORT_ITEM_KEYS: tuple[str, ...] = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11")

_PROVENANCES = ("signed", "live", "derived")

#: One §6.2 item block: a named fact or a named absence, plus where the
#: fact came from. Mirrors :class:`paa.report.model.Item` (``extra="forbid"``)
#: with the key and verbatim §6.2 label added — the array is the wire
#: projection of the model's ``items`` mapping.
_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "key": {"enum": list(REPORT_ITEM_KEYS)},
        "label": {"type": "string"},
        "value": {"type": "string"},
        "present": {"type": "boolean"},
        "absence_reason": {"type": "string"},
        "provenance": {"enum": list(_PROVENANCES)},
    },
    "required": ["key", "label", "value", "present", "absence_reason", "provenance"],
    # Wire-level additive extension point: unknown item keys ride /1 too.
    # The strict loader (report_from_payload) refuses them via the model.
    "additionalProperties": True,
}

#: The hand-written schema document. Top-level ``required`` pins the tag,
#: the version and the verdict/state/exit fields of the landed report
#: model (:class:`paa.report.model.RunReport`); ``items`` is exactly the
#: eleven §6.2 blocks — oversized and undersized arrays are both refusals.
#: No ``$ref``, no ``model_json_schema()``: every keyword here is one the
#: validator enforces (pinned by the tests).
REPORT_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "paa-report/1",
    "description": (
        "The reviewer report (spec P1.3): one versioned JSON payload for "
        "CI and tooling, additive within /1."
    ),
    "type": "object",
    "properties": {
        "report": {"enum": [REPORT_SCHEMA]},
        "report_version": {"enum": [REPORT_VERSION]},
        "generated_at": {"type": "string"},
        # The door's own verdict, carried as data: the six §6.3 states on
        # the verify/pr doors, the run state on the record door, the
        # thread status on the thread door. A string, never re-derived.
        "state": {"type": "string"},
        "bundle_id": {"type": ["string", "null"]},
        "exit_code": {"type": ["integer", "null"]},
        "items": {
            "type": "array",
            "minItems": len(REPORT_ITEM_KEYS),
            "maxItems": len(REPORT_ITEM_KEYS),
            "items": _ITEM_SCHEMA,
        },
    },
    "required": [
        "report",
        "report_version",
        "generated_at",
        "state",
        "bundle_id",
        "exit_code",
        "items",
    ],
    # Wire-level additive extension point: consumers of /1 must tolerate
    # additive keys (the sibling contracts' evolution rule).
    "additionalProperties": True,
}

#: The fields :func:`report_from_payload` maps into the model.
_CORE_FIELDS = frozenset(
    {"report", "report_version", "generated_at", "state", "bundle_id", "exit_code", "items"}
)

#: The fields an item block may carry: the model's own four, plus the
#: array-position facts (``key``, verbatim ``label``) the model derives.
_ITEM_FIELDS = frozenset({"key", "label", "value", "present", "absence_reason", "provenance"})


def validate_report(obj: Any) -> tuple[bool, list[str]]:
    """The hostile-input gate: ``(ok, problems)`` for one candidate payload.

    Refuses, each by name and never by reinterpretation: a non-object
    payload; a missing or foreign ``report`` tag; a missing or wrong
    ``report_version``; any missing required field; an ``items`` array
    that is missing, not an array, oversized (more than the eleven §6.2
    blocks) or undersized; an item block that is not an object, carries an
    unknown or duplicate key, a non-boolean ``present``, a provenance
    outside the closed ``signed``/``live``/``derived`` vocabulary, or a
    non-string ``value``/``label``/``absence_reason``; and type violations
    on the verdict/state/exit fields.
    """
    problems: list[str] = []
    if not isinstance(obj, dict):
        return False, [f"not a JSON object ({type(obj).__name__})"]

    tag = obj.get("report")
    if tag != REPORT_SCHEMA:
        problems.append(f"not a {REPORT_SCHEMA} report (report={tag!r})")
    version = obj.get("report_version")
    if version != REPORT_VERSION:
        problems.append(f"report_version must be {REPORT_VERSION} (got {version!r})")

    for field in ("generated_at", "state", "bundle_id", "exit_code", "items"):
        if field not in obj:
            problems.append(f"missing required field: {field}")

    generated_at = obj.get("generated_at")
    if generated_at is not None and not isinstance(generated_at, str):
        problems.append(f"generated_at must be a string (got {type(generated_at).__name__})")
    state = obj.get("state")
    if state is not None and not isinstance(state, str):
        problems.append(f"state must be a string (got {type(state).__name__})")
    bundle_id = obj.get("bundle_id")
    if bundle_id is not None and not isinstance(bundle_id, str):
        problems.append(f"bundle_id must be a string or null (got {type(bundle_id).__name__})")
    exit_code = obj.get("exit_code")
    if exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)):
        problems.append(f"exit_code must be an integer or null (got {exit_code!r})")

    items = obj.get("items")
    if items is not None:
        if not isinstance(items, list):
            problems.append(
                f"items must be an array of the eleven blocks (got {type(items).__name__})"
            )
        else:
            if len(items) > len(REPORT_ITEM_KEYS):
                problems.append(
                    f"items is oversized: {len(items)} blocks for the "
                    f"{len(REPORT_ITEM_KEYS)} §6.2 items"
                )
            if len(items) < len(REPORT_ITEM_KEYS):
                problems.append(
                    f"items is undersized: {len(items)} blocks for the "
                    f"{len(REPORT_ITEM_KEYS)} §6.2 items"
                )
            seen: set[str] = set()
            for entry in items:
                if not isinstance(entry, dict):
                    problems.append(
                        f"item block is not a JSON object ({entry!r})"
                    )
                    continue
                key = entry.get("key")
                if not isinstance(key, str) or key not in REPORT_ITEM_KEYS:
                    problems.append(f"item key must be one of 1..11 (got {key!r})")
                elif key in seen:
                    problems.append(f"duplicate item key: {key}")
                else:
                    seen.add(key)
                if not isinstance(entry.get("label"), str):
                    problems.append(f"item {key!r} label must be a string")
                if not isinstance(entry.get("value"), str):
                    problems.append(f"item {key!r} value must be a string")
                if not isinstance(entry.get("absence_reason"), str):
                    problems.append(f"item {key!r} absence_reason must be a string")
                if not isinstance(entry.get("present"), bool):
                    problems.append(f"item {key!r} present must be a boolean")
                provenance = entry.get("provenance")
                if provenance not in _PROVENANCES:
                    problems.append(
                        f"item {key!r} provenance must be one of "
                        f"{list(_PROVENANCES)} (got {provenance!r})"
                    )

    if not problems:
        # The schema agrees: one walk of the same payload through the
        # committed document, so the hand gate and the hand schema cannot
        # drift apart on the happy shape either. (Skipped once a named
        # problem exists — the gate's own refusal is the answer then.)
        problems.extend(
            f"{error.path}: {error.message}"
            for error in validate_instance(obj, REPORT_JSON_SCHEMA)
        )

    return (not problems, problems)


def report_from_payload(payload: dict[str, Any]) -> RunReport:
    """The strict ``/1`` loader: payload → :class:`~paa.report.model.RunReport`.

    The core shape is guarded here, not in the wire schema: unknown
    top-level fields and unknown item fields are refused (the models are
    ``extra="forbid"``), so a payload the wire schema accepts additively
    still fails loudly on the round-trip until the model grows the field
    on purpose.
    """
    extras = sorted(set(payload) - _CORE_FIELDS)
    if extras:
        raise ValueError(f"unknown report field(s): {', '.join(extras)}")
    entries = payload["items"]
    if not isinstance(entries, list):
        raise ValueError(
            f"items must be an array of the eleven blocks (got {type(entries).__name__})"
        )
    items: dict[str, Item] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"item block is not a JSON object ({entry!r})")
        key = entry.get("key")
        if not isinstance(key, str) or key not in REPORT_ITEM_KEYS:
            raise ValueError(f"item key must be one of 1..11 (got {key!r})")
        if key in items:
            raise ValueError(f"duplicate item key: {key}")
        unknown = sorted(set(entry) - _ITEM_FIELDS)
        if unknown:
            raise ValueError(
                f"unknown item field(s) in block {key}: {', '.join(unknown)}"
            )
        # ``key``/``label`` are the array's position facts, not the model's;
        # the model item is built from its own four fields (present stays
        # required, so a block without it still refuses).
        items[key] = Item.model_validate(
            {
                "value": entry.get("value", ""),
                "present": entry.get("present"),
                "absence_reason": entry.get("absence_reason", ""),
                "provenance": entry.get("provenance", "live"),
            }
        )
    return RunReport(
        generated_at=payload["generated_at"],
        state=payload.get("state", ""),
        bundle_id=payload.get("bundle_id"),
        exit_code=payload.get("exit_code"),
        items=cast(dict[ItemKey, Item], items),
    )


def read_report(path: Path) -> RunReport:
    """Read ``path`` as a ``paa-report/1`` report; refuse anything else.

    A report that is not a ``paa-report/1`` report must not be silently
    reinterpreted — the tag is the format's identity (the
    ``read_summary`` invariant, the cited schema-pin pattern).
    """
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} is not a readable report: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("report") != REPORT_SCHEMA:
        raise ValueError(
            f"{path} is not a {REPORT_SCHEMA} report "
            f"(report={raw.get('report') if isinstance(raw, dict) else raw!r})"
        )
    ok, problems = validate_report(raw)
    if not ok:
        raise ValueError(
            f"{path} is not a valid {REPORT_SCHEMA} report: " + "; ".join(problems)
        )
    return report_from_payload(raw)

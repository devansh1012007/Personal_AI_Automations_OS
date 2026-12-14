#!/usr/bin/env python3
"""The ``paa-verify`` composite action's verdict, binding and summary script.

T-011 (spec P1.1) / ORCH decision A-009: the GitHub Action's head binding is
REPORT-SIDE this wave -- this script compares the ``paa-report/1`` payload the
``paa verify --json`` door emitted against the CI event's head commit, and the
verifier-side ``paa verify --expect-head <sha>`` option is the designated
follow-up. It is deliberately SELF-CONTAINED: stdlib imports only, never
``paa.*``. This action installs a *pinned* PAA release and must keep matching
that release's wire shape even after the live source tree moves on; the drift
guard runs the other way -- ``tests/ci/test_binding_check.py`` pins these
constants against ``paa.report.schema`` and fails when the two disagree.

Three subcommands, one refusal vocabulary:

* ``check``    -- bind the report to the expected head: exit ``0`` only when
  the payload is a well-formed ``paa-report/1`` report whose item 2 (the
  signed diff identity) carries exactly one full commit sha equal to the
  expected head. Every other outcome exits ``1`` printing
  ``binding refused: <named reason>``.
* ``verdict``  -- the fail-closed gate over the verify door's own exit code
  (``EXIT_BY_STATE``: VERIFIED 0, VERIFIED_WITH_WARNINGS 3, INVALID 1,
  POLICY_REJECTED 4, INCOMPLETE 5, UNKNOWN_OUTCOME 6). Strict mode (the
  default) allows exit ``0`` only; ``--allow-warnings`` also allows exit
  ``3``. Exit ``3`` is deliberately non-zero at the door, so strict mode is
  the fail-closed posture and non-strict is the operator's explicit choice.
* ``summary``  -- write the bounded, escaped check summary to
  ``$GITHUB_STEP_SUMMARY`` (or stdout when unset): the verdict, plus the §6.2
  items that matter for a reviewer (outcome/run id, changes detected, bundle
  digest and signer/trust status). Informational by contract: it never
  changes the verdict, and a hostile/missing report becomes a named note, not
  a traceback. A failure to WRITE the summary target is operational and
  exits ``1``.

Hostile input is refused by name, never reinterpreted: a missing or foreign
``report`` tag, a wrong version, duplicate JSON keys (python's ``json``
silently collapses them -- here a duplicate key is a refusal), oversized
payloads, wrong shapes, a diff identity that is absent or not ``signed``, and
a head that disagrees with the CI event all refuse with the reason printed. A
value that cannot be UTF-8 encoded at all -- a lone surrogate parsed out of a
``\\udXXX`` JSON escape (the file itself stays valid UTF-8) -- hits the same
discipline at the render choke point: a named refusal on the binding door and
a named note on the summary, never a raw traceback (R-W4D-001).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# The contract constants. These mirror the landed wire shape (the report
# schema, the item model, the exit contract); tests/ci pins every one of
# them against the live ``paa`` package so a drift fails the repo's tests.
# ---------------------------------------------------------------------------

#: The versioned report tag the ``paa verify --json`` door emits for a
#: verification that held (the failed door is the verdict door, not a report).
REPORT_TAG = "paa-report/1"

#: The payload's own version. There is no negotiation: ``/1`` only.
REPORT_VERSION = 1

#: The eleven §6.2 item keys, in spec order.
ITEM_KEYS: tuple[str, ...] = tuple(str(n) for n in range(1, 12))

#: Item 2 is the §6.2 "Repository and final commit/diff identity" fact -- the
#: value the binding check extracts the commit sha from. The label is pinned
#: verbatim so a reordered or reworded report is a refusal, not a parse.
ITEM_2_KEY = "2"
ITEM_2_LABEL = "Repository and final commit/diff identity."

#: The §6.2 items the summary surfaces (key -> verbatim §6.2 label).
SUMMARY_ITEMS: tuple[tuple[str, str], ...] = (
    ("1", "Outcome and run ID."),
    ("7", "Changes detected."),
    ("11", "Bundle location, digest and signer/trust status."),
)

#: The §6.3 exit contract the verify door itself uses (EXIT_BY_STATE in the
#: verify CLI). Restated here as data: the script never re-derives a state.
STATE_EXITS: dict[str, int] = {
    "VERIFIED": 0,
    "VERIFIED_WITH_WARNINGS": 3,
    "POLICY_REJECTED": 4,
    "INVALID": 1,
    "INCOMPLETE": 5,
    "UNKNOWN_OUTCOME": 6,
}
EXIT_STATES: dict[int, str] = {code: name for name, code in STATE_EXITS.items()}

#: The item provenances the report contract allows; item 2 must be ``signed``.
PROVENANCES = ("signed", "live", "derived")

#: The report is eleven small blocks; anything over 1 MiB is not a report.
MAX_REPORT_BYTES = 1024 * 1024

#: One summary value is bounded before it is escaped (a 64 MiB hostile blob
#: value must not become a 64 MiB step summary).
MAX_SUMMARY_CHARS = 200

#: A full git commit sha (sha1 or sha256 repository). Prefix bindings are a
#: refusal: the CI event names the full head, so a 7-char prefix would make
#: the binding guessable rather than proven.
_HEAD_RE = re.compile(r"(?:^|·)\s*head\s+([0-9a-fA-F]{40}|[0-9a-fA-F]{64})(?=\s|$|·)")
_FULL_SHA_RE = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")


class Refusal(Exception):
    """A named refusal: printed, never reinterpreted."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------
# Escape helpers. Bodies mirror the canonical untrusted-text discipline in
# ``src/paa/report/escape.py`` (flatten controls; markdown code spans whose
# fence is longer than any backtick run in the value). Copied, not imported,
# on purpose: this script runs against the PINNED release and must not move
# when the package refactors; tests/ci pins the copies against the original.
# ---------------------------------------------------------------------------


def _plain_text(value: object) -> str:
    """One untrusted scalar as one line of text, with no controls.

    The body is the canonical ``_plain_text`` from
    ``src/paa/report/escape.py`` (C0 controls, DEL and C1 flattened; a lone
    surrogate refused), so a summary value renders exactly as the pr body's
    renderer would render it: ANSI escapes die here, while U+2028/U+2029 and
    bidi marks stay literal but inert inside their code span — the same
    posture ``paa attest pr`` documents for its body.
    """
    text = "" if value is None else str(value)
    # One scalar must never become a new markdown line, a reference
    # definition or an HTML block: flatten every C0 control (including
    # NUL and newlines), DEL and the C1 range before it reaches a
    # template — the same flattening the pr body's renderer applies, so
    # the markdown-bound path is never the more permissive one.
    text = "".join(
        " " if ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F else char for char in text
    )
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        # THE encode/escape choke point for every report-sourced string: the
        # binding regex, the §6.2 identity fields and every summary value
        # all pass through here. A lone surrogate parses cleanly out of a
        # JSON ``\udXXX`` escape (the file itself is valid UTF-8), so the
        # loader and the shape checks pass and the value only dies at this
        # render boundary. Unlike the canonical original -- which raises a
        # bare ``ValueError`` and relies on the engine's own gate to wrap it
        # -- this self-contained script's one refusal vocabulary is
        # ``Refusal``: raising it here routes every value path through the
        # named-refusal discipline instead of a raw traceback (R-W4D-001;
        # the deliberate, commented divergence from the copied body).
        raise Refusal(
            "a report value is not UTF-8 encodable (a lone surrogate, likely "
            "from a \\udXXX JSON escape, cannot be rendered)"
        ) from exc
    return text


def _longest_backtick_run(text: str) -> int:
    longest = 0
    run = 0
    for char in text:
        if char == "`":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return longest


def _md_scalar(value: object) -> str:
    """One untrusted value as an inert, single-line code span."""
    text = _plain_text(value)
    fence = "`" * (_longest_backtick_run(text) + 1)
    return f"{fence} {text} {fence}"


def _bounded(value: object, limit: int = MAX_SUMMARY_CHARS) -> str:
    """The flattened value, truncated to the bound (named in the tail)."""
    text = _plain_text(value)
    if len(text) <= limit:
        return text
    return text[:limit] + " …[truncated]"


# ---------------------------------------------------------------------------
# The hostile-input report loader.
# ---------------------------------------------------------------------------


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    """An ``object_pairs_hook`` that refuses duplicates instead of collapsing.

    ``json.loads`` silently keeps the LAST value for a duplicated key; a
    payload whose bytes disagree with its parse is exactly the shape a
    tamperer wants, so the loader refuses it by name.
    """
    seen: dict[str, object] = {}
    for key, value in pairs:
        if key in seen:
            raise Refusal(
                f"duplicate JSON key: {key!r} (a payload with duplicate keys "
                "is refused, not collapsed)"
            )
        seen[key] = value
    return seen


def _load_report(report_path: str) -> dict:
    """Read the report file, refusing every hostile shape by name."""
    path = Path(report_path)
    if not path.exists():
        raise Refusal(f"report path does not exist: {path}")
    if not path.is_file():
        raise Refusal(f"report path is not a regular file: {path}")
    size = path.stat().st_size
    if size > MAX_REPORT_BYTES:
        raise Refusal(
            f"report is oversized: {size} bytes > the {MAX_REPORT_BYTES}-byte bound "
            "(the report is eleven small blocks; this is not one)"
        )
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise Refusal(f"report is unreadable ({type(exc).__name__})") from exc
    try:
        payload = json.loads(raw, object_pairs_hook=_no_duplicate_keys)
    except Refusal:
        raise
    except json.JSONDecodeError as exc:
        raise Refusal(f"report is not parseable JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise Refusal(f"not a JSON object ({type(payload).__name__})")

    tag = payload.get("report")
    if tag != REPORT_TAG:
        raise Refusal(f"not a {REPORT_TAG} report (report={tag!r})")
    if payload.get("report_version") != REPORT_VERSION:
        raise Refusal(
            f"report_version must be {REPORT_VERSION} "
            f"(got {payload.get('report_version')!r})"
        )
    for field in ("generated_at", "state", "bundle_id", "exit_code", "items"):
        if field not in payload:
            raise Refusal(f"missing required field: {field}")

    state = payload.get("state")
    if not isinstance(state, str):
        raise Refusal(f"state must be a string (got {type(state).__name__})")
    if state not in STATE_EXITS:
        raise Refusal(f"state {state!r} is not a §6.3 door state")
    bundle_id = payload.get("bundle_id")
    if bundle_id is not None and not isinstance(bundle_id, str):
        raise Refusal(
            f"bundle_id must be a string or null (got {type(bundle_id).__name__})"
        )
    exit_code = payload.get("exit_code")
    if exit_code is None or isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise Refusal(f"exit_code must be an integer (got {exit_code!r})")
    if exit_code != STATE_EXITS[state]:
        raise Refusal(
            f"exit_code disagrees with the state: state {state} maps to exit "
            f"{STATE_EXITS[state]}, the report says {exit_code}"
        )

    items = payload.get("items")
    if not isinstance(items, list):
        raise Refusal(f"items must be an array of blocks (got {type(items).__name__})")
    if len(items) != len(ITEM_KEYS):
        raise Refusal(
            f"items must be exactly the {len(ITEM_KEYS)} §6.2 blocks (got {len(items)})"
        )
    seen_keys: set[str] = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise Refusal(f"item block is not a JSON object ({entry!r})")
        key = entry.get("key")
        if not isinstance(key, str) or key not in ITEM_KEYS:
            raise Refusal(f"item key must be one of 1..11 (got {key!r})")
        if key in seen_keys:
            raise Refusal(f"duplicate item key: {key}")
        seen_keys.add(key)
        for field in ("label", "value", "absence_reason"):
            if not isinstance(entry.get(field), str):
                raise Refusal(f"item {key!r} {field} must be a string")
        if not isinstance(entry.get("present"), bool):
            raise Refusal(f"item {key!r} present must be a boolean")
        if entry.get("provenance") not in PROVENANCES:
            raise Refusal(
                f"item {key!r} provenance must be one of {list(PROVENANCES)} "
                f"(got {entry.get('provenance')!r})"
            )
    return payload


# ---------------------------------------------------------------------------
# The binding check (`check`).
# ---------------------------------------------------------------------------


def _item2_identity(payload: dict) -> str:
    """Item 2's value: the signed diff identity, refused when not a fact."""
    items = payload["items"]
    entry = next((e for e in items if e.get("key") == ITEM_2_KEY), None)
    if entry is None:
        raise Refusal("item 2 is absent: the report carries no diff identity")
    if not entry.get("present"):
        reason = entry.get("absence_reason") or "no reason given"
        raise Refusal(
            f"item 2 is a named absence ({_plain_text(reason)}): the report "
            "carries no diff identity to bind"
        )
    if entry.get("label") != ITEM_2_LABEL:
        raise Refusal(
            f"item 2's label has drifted: {_plain_text(entry.get('label'))!r} "
            f"(expected {ITEM_2_LABEL!r})"
        )
    if entry.get("provenance") != "signed":
        raise Refusal(
            f"item 2 provenance is {entry.get('provenance')!r}, not 'signed': the "
            "diff identity must come from the verified bundle, not live data"
        )
    value = entry.get("value")
    if not isinstance(value, str) or not value:
        raise Refusal("item 2's value is empty: the report carries no diff identity")
    return value


def cmd_check(report_path: str, expected_head: str | None) -> int:
    """Bind the report's diff identity to the expected head. 0 = bound."""
    if not expected_head or not expected_head.strip():
        raise Refusal(
            "no expected head provided: commit binding cannot be skipped "
            "(wire expected_head from github.event.pull_request.head.sha)"
        )
    expected = expected_head.strip().lower()
    if not _FULL_SHA_RE.fullmatch(expected):
        raise Refusal(
            "expected head is not a full 40/64-hex commit sha: "
            f"{_bounded(expected_head)!r}"
        )

    payload = _load_report(report_path)
    value = _item2_identity(payload)
    matches = _HEAD_RE.findall(_plain_text(value))
    if not matches:
        raise Refusal(
            "no full commit sha in item 2's diff identity "
            f"(value={_bounded(value)!r})"
        )
    if len(matches) > 1:
        raise Refusal(
            f"ambiguous diff identity: {len(matches)} 'head <sha>' occurrences "
            "in item 2"
        )
    head = matches[0].lower()
    if head != expected:
        raise Refusal(
            f"head mismatch: bundle head {head} != expected {expected} -- the "
            "bundle was produced on a different commit than the CI event"
        )
    print(f"binding ok: bundle head {head} == expected head {expected}")
    return 0


# ---------------------------------------------------------------------------
# The verdict gate (`verdict`).
# ---------------------------------------------------------------------------


def cmd_verdict(exit_code_file: str, allow_warnings: bool) -> int:
    """The fail-closed gate over the verify door's exit code. 0 = allowed."""
    path = Path(exit_code_file)
    if not path.is_file():
        raise Refusal(f"verify exit code file missing: {path}")
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as exc:
        raise Refusal(f"verify exit code file unreadable ({type(exc).__name__})") from exc
    try:
        code = int(raw)
    except ValueError:
        raise Refusal(f"verify exit code is not an integer: {raw!r}") from None

    state = EXIT_STATES.get(code)
    if state is None:
        raise Refusal(
            f"unknown verify exit code: {code} (the §6.3 door exits are "
            f"{sorted(EXIT_STATES)})"
        )
    if allow_warnings:
        policy = (
            "allow-warnings accepts exit 0 (VERIFIED) and exit 3 "
            "(VERIFIED_WITH_WARNINGS) only"
        )
    else:
        policy = "strict mode allows exit 0 (VERIFIED) only"
    allowed = code == 0 or (allow_warnings and code == STATE_EXITS["VERIFIED_WITH_WARNINGS"])
    if not allowed:
        raise Refusal(
            f"verify verdict: exit {code} ({state}) is not an allowed verdict -- "
            f"{policy}"
        )
    print(f"verify verdict: exit={code} state={state} allow-warnings={allow_warnings}")
    return 0


# ---------------------------------------------------------------------------
# The summary (`summary`).
# ---------------------------------------------------------------------------


def _summary_lines(
    payload: dict | None, refusal: str | None, code: int | None, note: str | None
) -> list[str]:
    """The bounded, escaped summary body. Informational, never a verdict."""
    lines = ["## PAA bundle verification", ""]
    if refusal is not None:
        lines.append(f"- report: {_md_scalar(refusal)}")
        lines.append(
            "- the verdict came from a named refusal upstream; the summary "
            "cannot describe a report that was never emitted"
        )
    elif payload is not None:
        state = payload.get("state")
        if code is None and isinstance(state, str):
            code = STATE_EXITS.get(state)
        state_cell = _md_scalar(state if isinstance(state, str) else "unknown")
        lines.append(f"- verdict: {state_cell} (door exit {_md_scalar(code)})")
        for key, label in SUMMARY_ITEMS:
            entry = next((e for e in payload["items"] if e.get("key") == key), None)
            name = label[:-1] if label.endswith(".") else label
            if entry is not None and entry.get("present"):
                lines.append(f"- {name}: {_md_scalar(_bounded(entry.get('value')))}")
            else:
                reason = entry.get("absence_reason") if entry else "not derived"
                lines.append(f"- {name}: missing ({_md_scalar(_bounded(reason))})")
        bundle_id = payload.get("bundle_id")
        if bundle_id:
            lines.append(f"- bundle: {_md_scalar(_bounded(bundle_id))}")
    else:
        lines.append("- report: no report was produced")
    if note:
        lines.append(f"- note: {_md_scalar(_bounded(note))}")
    lines.append("")
    lines.append(
        "_Rendered by the paa-verify action; every value is an inert, bounded "
        "code span. The verifier itself posts nothing._"
    )
    return lines


def cmd_summary(report_path: str, exit_code_file: str | None, note: str | None) -> int:
    """Write the check summary. Refusals become named notes; writing fails loud."""
    payload: dict | None = None
    refusal: str | None = None
    if not report_path:
        refusal = "no report path was provided"
    else:
        try:
            payload = _load_report(report_path)
        except Refusal as exc:
            refusal = exc.reason
    code: int | None = None
    code_note: str | None = None
    if exit_code_file:
        try:
            code = int(Path(exit_code_file).read_text(encoding="utf-8").strip())
        except (OSError, UnicodeError, ValueError) as exc:
            # The verdict gate already judged this file; the summary states
            # the gap by name instead of silently dropping the verdict row.
            code_note = f"verify exit code file unreadable ({type(exc).__name__})"

    target = os.environ.get("GITHUB_STEP_SUMMARY") or ""
    try:
        text = "\n".join(_summary_lines(payload, refusal, code, note)) + "\n"
    except Refusal as exc:
        # A shape-valid report whose value cannot even be rendered (a lone
        # surrogate out of a JSON escape) is hostile like any other refused
        # report: the summary stays informational -- it renders the named
        # refusal as its note, exit 0, the verdict untouched -- instead of a
        # traceback or a second red step. The --note line is dropped in the
        # fallback so a note that itself refused cannot re-refuse the render.
        refusal = exc.reason
        text = "\n".join(_summary_lines(None, refusal, code, None)) + "\n"
    if code_note:
        text += f"- {_md_scalar(code_note)}\n"
    if not target:
        sys.stdout.write(text)
        return 0
    try:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as exc:
        # An unwritable summary target is operational, not hostile: fail the
        # step loudly (the verdict and binding gates already own the result).
        print(
            f"summary refused: cannot write {target} ({type(exc).__name__})",
            file=sys.stderr,
        )
        return 1
    return 0


# ---------------------------------------------------------------------------
# The CLI.
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="bind the report to the expected head")
    p_check.add_argument("--report", required=True, help="path to the report JSON")
    p_check.add_argument(
        "--expected-head", required=True, help="the commit sha the bundle must be bound to"
    )

    p_verdict = sub.add_parser("verdict", help="the fail-closed door-exit gate")
    p_verdict.add_argument(
        "--exit-code-file", required=True, help="file holding paa verify's captured exit code"
    )
    p_verdict.add_argument(
        "--allow-warnings", action="store_true", help="accept VERIFIED_WITH_WARNINGS (exit 3)"
    )

    p_summary = sub.add_parser("summary", help="write the bounded check summary")
    p_summary.add_argument("--report", default="", help="path to the report JSON")
    p_summary.add_argument(
        "--exit-code-file", default=None, help="file holding the verify door's exit code"
    )
    p_summary.add_argument("--note", default=None, help="one bounded line appended")

    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            return cmd_check(args.report, args.expected_head)
        if args.command == "verdict":
            return cmd_verdict(args.exit_code_file, args.allow_warnings)
        return cmd_summary(args.report, args.exit_code_file, args.note)
    except Refusal as exc:
        print(f"{args.command} refused: {exc.reason}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

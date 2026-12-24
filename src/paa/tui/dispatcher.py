"""Pure command dispatcher — parse, categorise, return a structured result.

The runner owns the :class:`Runtime`; the dispatcher never touches one. This
keeps the dispatch loop trivially unit-testable: feed a string + snapshot, get a
:class:`CommandResult` back.
"""

from __future__ import annotations

import enum
import shlex
from dataclasses import dataclass, field

from paa.tui.snapshot import Snapshot, parse_correlation_id

__all__ = ["CommandKind", "CommandResult", "dispatch"]


def _unquote(value: str) -> str:
    """Strip one symmetric pair of surrounding quotes, if present.

    ``shlex.split(posix=False)`` keeps quotes inside the tokens, so
    ``--note="why"`` parses to the note value ``"why"`` — quote marks and
    all. The note is carried to the ledger verbatim, so the shell quoting
    must not become part of the recorded rationale.
    """
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


class CommandKind(str, enum.Enum):
    NEW = "new"
    DRIVE = "drive"
    CANCEL = "cancel"
    STATUS = "status"
    LEDGER = "ledger"
    GATE = "gate"
    DOCTOR = "doctor"
    REFRESH = "refresh"
    HELP = "help"
    IGNORE = "ignore"  # blank / whitespace-only line: swallow and continue
    QUIT = "quit"


@dataclass
class CommandResult:
    kind: CommandKind
    args: dict[str, str] = field(default_factory=dict)
    note: str | None = None


def dispatch(raw: str, snapshot: Snapshot) -> CommandResult:
    """Parse a single command line into a :class:`CommandResult`.

    Does not touch the runtime; the runner executes any side effects. Unknown
    commands raise ``ValueError`` with the operator-facing message so the runner
    can surface it without try/except everywhere.
    """
    cmd = raw.strip()
    if not cmd:
        # Blank line (after trimming) — swallow silently, don't quit, don't error.
        return CommandResult(kind=CommandKind.IGNORE)
    try:
        parts = shlex.split(cmd, posix=False)
    except ValueError as exc:  # pragma: no cover - defensive
        raise ValueError(f"could not parse command: {exc}") from exc
    if not parts:
        raise ValueError("empty command")

    head = parts[0].lower()
    # posix=True was considered and rejected: it raises ValueError (no
    # closing quotation) on natural goals like "new summarise today's
    # notes" — the apostrophe is content, not shell syntax. posix=False
    # keeps one *matching* enclosing quote pair per token instead, which
    # _unquote strips here: `new "fix the bug"` groups into one goal token
    # and is stored unmangled, `drive "<uuid>"` reaches the id parser bare.
    rest = [_unquote(tok) for tok in parts[1:]]

    # `quit` (#145) closes the discoverability hole: the dashboard footer
    # and help panel advertise `q`, and the natural long spelling answering
    # "unknown command" was a trap, not a feature. It rides the same QUIT
    # kind as every other spelling, so the runner's single quit path
    # (its QUIT break) handles them all identically.
    if head in {"q", ":q", ":quit", "quit", "exit", "quit!"}:
        return CommandResult(kind=CommandKind.QUIT)
    if head in {"help", "?", "h"}:
        return CommandResult(kind=CommandKind.HELP, note="type 'help' for the command list")
    if head == "doctor":
        return CommandResult(kind=CommandKind.DOCTOR)
    if head in {"refresh", "r"}:
        return CommandResult(kind=CommandKind.REFRESH)

    match head:
        case "new":
            if len(rest) < 1:
                raise ValueError("usage: new <goal>")
            return CommandResult(kind=CommandKind.NEW, args={"goal": " ".join(rest)})
        case "drive":
            if len(rest) < 1:
                raise ValueError("usage: drive <correlation-id>")
            cid = parse_correlation_id(rest[0])
            return CommandResult(
                kind=CommandKind.DRIVE, args={"correlation_id": str(cid)}
            )
        case "cancel":
            # Cancels the dashboard's one in-flight drive (issue #119); the
            # runner owns the task, so there is no id to parse here — a bare
            # `cancel` is the whole command.
            if rest:
                raise ValueError("usage: cancel")
            return CommandResult(kind=CommandKind.CANCEL)
        case "status":
            if len(rest) < 1:
                raise ValueError("usage: status <correlation-id>")
            cid = parse_correlation_id(rest[0])
            # The snapshot only contains open tasks. Historical task
            # projections are retrieved by the runner from the ledger.
            return CommandResult(
                kind=CommandKind.STATUS,
                args={"correlation_id": str(cid)},
            )
        case "ledger":
            if len(rest) < 1:
                raise ValueError("usage: ledger <correlation-id>")
            cid = parse_correlation_id(rest[0])
            # Completed correlations remain accessible in ledger history.
            return CommandResult(
                kind=CommandKind.LEDGER,
                args={"correlation_id": str(cid)},
            )
        case "gate":
            # gate <id> [--approve|--reject] [--note <text> | --note=<text>]
            if len(rest) < 1:
                raise ValueError(
                    "usage: gate <correlation-id> [--approve|--reject] [--note <text>]"
                )
            cid = parse_correlation_id(rest[0])
            approved: bool | None = None
            note_parts: list[str] = []
            in_note = False
            for tok in rest[1:]:
                if tok in {"--approve", "--reject"}:
                    if approved is not None:
                        raise ValueError(
                            "specify exactly one gate decision flag: "
                            "--approve or --reject (not repeated or combined)"
                        )
                    approved = tok == "--approve"
                    in_note = False
                elif tok == "--note":
                    # The space form: shlex.split yields the flag and its
                    # value as separate tokens.
                    in_note = True
                elif tok.startswith("--note="):
                    note_parts.append(_unquote(tok.split("=", 1)[1]))
                    in_note = True
                elif in_note:
                    # Free text after --note: shlex.split(posix=False)
                    # breaks quoted multi-word values into several tokens,
                    # and the note is prose — carry the words through the
                    # same way "new <goal>" carries its own free text.
                    note_parts.append(tok)
                else:
                    raise ValueError(f"unexpected flag {tok!r} after gate id")
            if in_note and not any(part.strip() for part in note_parts):
                raise ValueError(
                    '--note requires a value (e.g. --note "checked and safe")'
                )
            note = _unquote(" ".join(note_parts)) if note_parts else None
            # The note rides the runner's clear_human_gate() call — parsing
            # it here is the point: a dropped note would be an accepted
            # rationale that never reaches the ledger record.
            args: dict[str, str] = {
                "correlation_id": str(cid),
                "approved": "y" if approved is True else ("n" if approved is False else ""),
            }
            if note is not None:
                args["note"] = note
            return CommandResult(
                kind=CommandKind.GATE,
                args=args,
                note=f"approved={approved}" if approved is not None else None,
            )
        case _:
            raise ValueError(f"unknown command: {head}")

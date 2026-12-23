"""Conservative checks for explicitly requested file deliverables."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from paa.coder.workspace import Workspace, WorkspaceViolation, assert_inside_workspace

__all__ = ["ArtifactVerification", "verify_requested_artifacts"]

#: A file-bearing path: relative (jailed), POSIX-absolute, Windows-drive or
#: UNC. Every alternative ends in the extension pattern — the "this names a
#: file, not a directory or a bare word" test the whole extraction rests on.
#: The relative form is the only one the workspace jail can resolve; the
#: rooted forms are captured so the guards below can presence-check them
#: directly (this checker runs in the operator's process, outside the jail)
#: instead of the request never matching at all, which would silently drop
#: a deliverable the operator explicitly named ("Create /tmp/notes.md
#: please." would otherwise produce no report).
_TARGET_PATH = (
    # POSIX-absolute: ``/tmp/notes.md``.
    r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.[A-Za-z0-9][A-Za-z0-9_-]{0,15}"
    # Windows drive letter, separator optional (``C:\notes.md``, ``C:notes.md``).
    r"|[A-Za-z]:[\\/]?(?:[A-Za-z0-9_.-]+[\\/])*[A-Za-z0-9_.-]+"
    r"\.[A-Za-z0-9][A-Za-z0-9_-]{0,15}"
    # UNC: ``\\server\share\notes.md``.
    r"|\\\\[A-Za-z0-9_.-]+[\\/](?:[A-Za-z0-9_.-]+[\\/])*[A-Za-z0-9_.-]+"
    r"\.[A-Za-z0-9][A-Za-z0-9_-]{0,15}"
    # Relative, jailed: ``notes.md``, ``reports/summary.md``.
    r"|(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.[A-Za-z0-9][A-Za-z0-9_-]{0,15}"
)

_ARTIFACT_TARGET_RE = re.compile(
    r"\b(?:create|write|save|generate|produce|make|add|update|edit)\s+"
    r"(?:(?:a|an|the|new|file|named|called)\s+|[\x60'\"“])*"
    r"(?P<path>" + _TARGET_PATH + r")",
    re.IGNORECASE,
)

#: Negation context: a match preceded by one of these within its clause is an
#: instruction to *not* produce the file ("Make sure we never create
#: backup.dump"), not a request for it. Extracting it as a deliverable turns
#: the correctly-refusing run into a false "incomplete request" and exit 1.
#: The ``n't`` alternative covers every contracted negation (don't,
#: doesn't, can't, won't) in both apostrophe spellings — the typographic
#: one is written as a ``\u2019`` escape rather than a literal so it cannot
#: become an ambiguous-unicode finding; ``cannot`` is the uncontracted
#: spelling of ``can't`` that the contracted branch cannot see; ``without``
#: /``avoid``/``skip`` name the absence-intent verbs the same instructions
#: arrive in. Bare ``no`` is admitted for the inverted prohibitions
#: ("Under no circumstances create backup.dump", "in no way create") and
#: only those: a benign ``no`` names an absent property *of the deliverable*
#: ("create notes.md with no trailing newline") and follows its noun, so the
#: bounded window below keeps it away from the verb it must not govern.
_NEGATION_TOKEN_RE = re.compile(
    r"\b(?:never|not|no|cannot|avoid|skip|without)\b|n['\u2019]t", re.IGNORECASE
)

#: Clause boundaries: a negation token from an *earlier* clause (its own
#: refusal, its own condition, its own emphasis) must not silence this
#: clause's request. Commas and colons are boundaries too: English writes
#: the benign pre-verb shapes as "Without further ado, create notes.md" and
#: "I can't stress this enough: create notes.md", and the negation-shaped
#: word before that punctuation governs the *preamble* (the ado, the worry,
#: the emphasis), not the creation verb after it.
_CLAUSE_BREAKS = ".;!?,\n:"

#: How many tokens before the verb a negation may sit and still be read as
#: governing *that* verb. A negation modifying a creation verb is adjacent
#: to it ("never create", "do not create", "we don't ever write"); a
#: benign one names its own clause's object ("Skip the preamble and
#: write") and sits further back than two tokens. Keep this >= 1 — a zero
#: would make the slice below return the whole token list, not none of it.
_NEGATION_WINDOW_TOKENS = 2


@dataclass(frozen=True, slots=True)
class ArtifactVerification:
    """Presence-only check for explicitly named file deliverables."""

    requested: tuple[str, ...]
    present: tuple[str, ...]
    missing: tuple[str, ...]
    workspace_unavailable: bool = False

    @property
    def complete(self) -> bool:
        return not self.missing and not self.workspace_unavailable


def _is_negated_target(prompt: str, match: re.Match[str]) -> bool:
    """Whether a negation immediately governing the verb precedes this target."""
    prefix = prompt[: match.start()]
    boundary = max(prefix.rfind(break_) for break_ in _CLAUSE_BREAKS)
    # The window is the tail of the clause, not the whole clause: a negation
    # further back than ``_NEGATION_WINDOW_TOKENS`` governs some earlier
    # object (the preamble, the condition), not this target's verb.
    window = " ".join(prefix[boundary + 1 :].split()[-_NEGATION_WINDOW_TOKENS:])
    return _NEGATION_TOKEN_RE.search(window) is not None


def verify_requested_artifacts(
    prompt: str, workspace: Workspace | None
) -> ArtifactVerification | None:
    """Check clearly named file targets without guessing semantic completion.

    Only paths immediately following an explicit creation/mutation verb are
    considered, and a target whose clause negates it — a negation word
    *immediately governing the verb* (never/not/cannot/don't/avoid/skip/
    without/no) — is not a deliverable at all: the instruction asks
    for the file's *absence*, and a run that refuses to create it is
    complete, not incomplete. The negation must sit within two tokens of
    the creation verb to drop the target: one ended by a comma or colon
    ("Without further ado, create notes.md"), or one sitting further back
    ("Skip the preamble and write summary.md"), governs its own preamble
    instead, and the deliverable stays checked. Content quality, non-file
    deliverables and implied goals are not inferred.
    Paths are resolved through the workspace jail before checking
    regular-file presence; rooted forms (absolute, Windows-drive, UNC)
    cannot live inside the jail by construction and are statted directly
    instead — this checker runs in the operator's process, outside the
    jail, so a genuinely present rooted file is present, and only an
    absent one is missing.
    """
    requested = tuple(
        dict.fromkeys(
            match.group("path").rstrip("\x60'\"“”.,;:!?")
            for match in _ARTIFACT_TARGET_RE.finditer(prompt)
            if not _is_negated_target(prompt, match)
        )
    )
    if not requested:
        return None
    if workspace is None:
        return ArtifactVerification(
            requested=requested,
            present=(),
            missing=requested,
            workspace_unavailable=True,
        )

    present: list[str] = []
    missing: list[str] = []
    for raw_path in requested:
        relative = PurePosixPath(raw_path)
        # Rooted forms — POSIX-absolute, Windows drive, UNC (and any path
        # carrying a backslash) — can never resolve *inside* the jail by
        # construction, so they are not resolved through it. The checker
        # itself, though, runs in the operator's process (this CLI after the
        # run, never the jailed agent), so the rooted path is statted
        # directly: a genuinely present file is present, and only an absent
        # rooted target is missing. The blanket "missing" this loop used to
        # apply turned a file the operator could see into a factually wrong
        # exit-1 "incomplete request" line.
        if (
            relative.is_absolute()
            or (len(raw_path) >= 2 and raw_path[1] == ":")
            or "\\" in raw_path
        ):
            # ``is_file`` is the check, not a traversal of the jail: an
            # unreadable rooted path is absent for all this check can
            # honestly say, which is the missing classification.
            if Path(raw_path).is_file():
                present.append(raw_path)
            else:
                missing.append(raw_path)
            continue
        if not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
            missing.append(raw_path)
            continue
        try:
            target = assert_inside_workspace(
                workspace, workspace.root.joinpath(*relative.parts)
            )
            if target.is_file():
                present.append(raw_path)
            else:
                missing.append(raw_path)
        except (WorkspaceViolation, OSError, ValueError):
            missing.append(raw_path)
    return ArtifactVerification(
        requested=requested,
        present=tuple(present),
        missing=tuple(missing),
    )

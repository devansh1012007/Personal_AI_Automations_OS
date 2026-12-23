"""Conservative checks for explicitly requested file deliverables."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from paa.coder.workspace import Workspace, WorkspaceViolation, assert_inside_workspace

__all__ = ["ArtifactVerification", "verify_requested_artifacts"]

_ARTIFACT_TARGET_RE = re.compile(
    r"\b(?:create|write|save|generate|produce|make|add|update|edit)\s+"
    r"(?:(?:a|an|the|new|file|named|called)\s+|[\x60'\"“])*"
    r"(?P<path>(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+"
    r"\.[A-Za-z0-9][A-Za-z0-9_-]{0,15})",
    re.IGNORECASE,
)

#: Negation context: a match preceded by one of these within its clause is an
#: instruction to *not* produce the file ("Make sure we never create
#: backup.dump"), not a request for it. Extracting it as a deliverable turns
#: the correctly-refusing run into a false "incomplete request" and exit 1.
#: The ``n't`` alternative covers every contracted negation (don't,
#: doesn't, can't, won't) in both apostrophe spellings — the typographic
#: one is written as a ``\u2019`` escape rather than a literal so it cannot
#: become an ambiguous-unicode finding; ``without``/``avoid``/``skip``
#: name the absence-intent verbs the same instructions arrive in.
_NEGATION_TOKEN_RE = re.compile(r"\b(?:never|not|avoid|skip|without)\b|n['\u2019]t", re.IGNORECASE)

#: Clause boundaries: a negation token before the current clause (an earlier
#: sentence's own refusal) must not silence this clause's request.
_CLAUSE_BREAKS = ".;!?\n"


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
    """Whether a negation token precedes this target within the same clause."""
    prefix = prompt[: match.start()]
    boundary = max(prefix.rfind(break_) for break_ in _CLAUSE_BREAKS)
    return _NEGATION_TOKEN_RE.search(prefix[boundary + 1 :]) is not None


def verify_requested_artifacts(
    prompt: str, workspace: Workspace | None
) -> ArtifactVerification | None:
    """Check clearly named file targets without guessing semantic completion.

    Only paths immediately following an explicit creation/mutation verb are
    considered, and a target whose clause negates it (never/not/don't/
    avoid/skip/without) is not a deliverable at all: the instruction asks
    for the file's *absence*, and a run that refuses to create it is
    complete, not incomplete. Content quality, non-file deliverables and
    implied goals are not inferred. Paths are resolved through the workspace
    jail before checking regular-file presence.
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
        if (
            relative.is_absolute()
            or not relative.parts
            or any(part in ("", ".", "..") for part in relative.parts)
            or (len(raw_path) >= 2 and raw_path[1] == ":")
            or "\\" in raw_path
        ):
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

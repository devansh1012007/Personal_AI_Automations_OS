"""Presence checks for explicitly requested coder file deliverables."""

from __future__ import annotations

from pathlib import Path

from paa.coder.completion import verify_requested_artifacts
from paa.coder.workspace import Workspace


def test_extracts_file_targets_from_create_and_named_file_phrasing(
    tmp_path: Path,
) -> None:
    workspace = Workspace(root=tmp_path.resolve())
    prompt = (
        "Create notes.md containing three items. Read it back and then "
        "create a file named reports/summary.md containing just the word count."
    )

    result = verify_requested_artifacts(prompt, workspace)

    assert result is not None
    assert result.requested == ("notes.md", "reports/summary.md")
    assert result.missing == ("notes.md", "reports/summary.md")


def test_checks_file_presence_without_claiming_content_correctness(
    tmp_path: Path,
) -> None:
    workspace = Workspace(root=tmp_path.resolve())
    (tmp_path / "notes.md").write_text("notes", encoding="utf-8")
    (tmp_path / "summary.md").write_text("5", encoding="utf-8")

    result = verify_requested_artifacts(
        "Create notes.md, then create summary.md.", workspace
    )

    assert result is not None
    assert result.complete
    assert result.present == ("notes.md", "summary.md")
    assert result.missing == ()


def test_missing_workspace_makes_requested_files_unverifiable() -> None:
    result = verify_requested_artifacts("Create notes.md.", None)

    assert result is not None
    assert result.workspace_unavailable
    assert not result.complete
    assert result.missing == ("notes.md",)


def test_ignores_unrequested_mentions_of_file_names(tmp_path: Path) -> None:
    workspace = Workspace(root=tmp_path.resolve())

    result = verify_requested_artifacts(
        "Why does notes.md contain an old date?", workspace
    )

    assert result is None


def test_rejects_traversal_and_symlinked_paths_outside_the_workspace(
    tmp_path: Path,
) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("outside", encoding="utf-8")
    (workspace_root / "escape.md").symlink_to(outside)

    result = verify_requested_artifacts(
        "Create ../outside.md and create escape.md.", Workspace(workspace_root.resolve())
    )

    assert result is not None
    assert result.missing == ("../outside.md", "escape.md")
    assert result.present == ()


def test_negated_creation_instructions_are_not_deliverables(
    tmp_path: Path,
) -> None:
    workspace = Workspace(root=tmp_path.resolve())

    result = verify_requested_artifacts(
        "Make sure we never create backup.dump in this repo.", workspace
    )

    assert result is None


def test_contracted_negation_is_not_a_deliverable(tmp_path: Path) -> None:
    workspace = Workspace(root=tmp_path.resolve())

    result = verify_requested_artifacts("Don't write secrets.md to disk.", workspace)

    assert result is None


def test_negation_guard_is_per_target_not_per_prompt(tmp_path: Path) -> None:
    """A negated target is dropped; a positive one in the same prompt stays.

    The guard works per match, not per prompt: one forbidden file in a
    sentence that also requests a legitimate one must not silence the
    legitimate deliverable's presence check.
    """
    workspace = Workspace(root=tmp_path.resolve())

    result = verify_requested_artifacts(
        "Create notes.md and never create backup.dump.", workspace
    )

    assert result is not None
    assert result.requested == ("notes.md",)
    assert result.missing == ("notes.md",)


def test_absolute_and_windows_targets_are_reported_missing(
    tmp_path: Path,
) -> None:
    """Rooted paths are extracted and classified, not silently ignored.

    An absolute POSIX path, a Windows drive path and a UNC path cannot be
    resolved through the workspace jail by construction, so each is reported
    as a missing deliverable — the honest outcome for a request the jail
    cannot verify — rather than the request never matching at all.
    """
    workspace = Workspace(root=tmp_path.resolve())

    result = verify_requested_artifacts(
        r"Create /tmp/notes.md. Then write C:\notes.md to disk."
        r" Finally save \\server\share\notes.md.",
        workspace,
    )

    assert result is not None
    assert result.requested == ("/tmp/notes.md", "C:\\notes.md", "\\\\server\\share\\notes.md")
    assert result.missing == ("/tmp/notes.md", "C:\\notes.md", "\\\\server\\share\\notes.md")
    assert result.present == ()

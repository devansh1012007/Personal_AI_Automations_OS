"""Presence checks for explicitly requested coder file deliverables."""

from __future__ import annotations

from pathlib import Path

import pytest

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


@pytest.mark.parametrize(
    ("prompt", "deliverable"),
    [
        ("Without further ado, create notes.md.", "notes.md"),
        ("If the file does not exist, create notes.md.", "notes.md"),
        ("Don't worry about formatting, create notes.md.", "notes.md"),
        ("I can't stress this enough: create notes.md.", "notes.md"),
        ("Skip the preamble and write summary.md.", "summary.md"),
    ],
)
def test_benign_pre_verb_negation_keeps_the_deliverable(
    tmp_path: Path, prompt: str, deliverable: str
) -> None:
    """A preamble negation governs its own clause, not the deliverable verb.

    Each of these prompts asks for the file. The negation-shaped word sits
    before a *preamble* (the ado, the condition, the worry, the emphasis,
    the fluff to skip) that ends at a comma, a colon, or an
    "and"-joined clause — not before the creation verb itself. Reading
    such a prompt as negated silently dropped the deliverable: no presence
    check ran at all, which is the mirror image of counting a refusal as a
    request.
    """
    workspace = Workspace(root=tmp_path.resolve())

    result = verify_requested_artifacts(prompt, workspace)

    assert result is not None, prompt
    assert result.requested == (deliverable,)
    assert result.missing == (deliverable,)


@pytest.mark.parametrize(
    "prompt",
    [
        "Make sure we never create backup.dump in this repo.",
        "Don't write secrets.md to disk.",
        "Make sure we cannot create backup.dump in this repo.",
        "Under no circumstances create backup.dump.",
    ],
)
def test_genuine_prohibitions_are_still_not_deliverables(
    tmp_path: Path, prompt: str
) -> None:
    """The widened boundaries release preambles, not prohibitions.

    Every prompt here is a genuine instruction to keep the file absent, in
    the shapes the guard was built for: a negation directly adjacent to the
    creation verb (``never create``, ``Don't write``), the uncontracted
    ``cannot`` spelling the contracted-``n't`` branch cannot see, and the
    inverted ``under no circumstances`` — so each must still extract no
    deliverable at all after the clause boundaries widen.
    """
    workspace = Workspace(root=tmp_path.resolve())

    result = verify_requested_artifacts(prompt, workspace)

    assert result is None, prompt


def test_bare_no_describing_the_deliverable_is_not_a_negation(
    tmp_path: Path,
) -> None:
    """A benign ``no`` follows its noun, not the creation verb.

    Ordinary prompts say "create notes.md with no trailing newline": the
    ``no`` names an absent property *of the deliverable* and sits after the
    path, or more than two tokens from the next creation verb — so admitting
    bare ``no`` as a negation token must not drop these deliverables. Only
    a ``no`` within two tokens of the creation verb ("under no circumstances
    create") is read as governing it.
    """
    workspace = Workspace(root=tmp_path.resolve())

    single = verify_requested_artifacts(
        "create notes.md with no trailing newline", workspace
    )
    two_targets = verify_requested_artifacts(
        "create notes.md with no trailing newline then create summary.md.",
        workspace,
    )

    assert single is not None
    assert single.requested == ("notes.md",)
    assert two_targets is not None
    assert two_targets.requested == ("notes.md", "summary.md")


def test_absolute_and_windows_targets_are_reported_missing(
    tmp_path: Path,
) -> None:
    """Rooted paths are extracted and classified, not silently ignored.

    An absolute POSIX path, a Windows drive path and a UNC path cannot be
    resolved through the workspace jail by construction, so each *absent*
    rooted target is reported as missing — the honest outcome for a request
    the jail cannot verify — rather than the request never matching at all.
    The absolute case points under this test's own ``tmp_path`` so the
    verdict is a fact about a file the test controls, not about whatever
    happens to live at a hard-coded machine path.
    """
    workspace = Workspace(root=tmp_path.resolve())
    absent = tmp_path / "never-created.md"

    result = verify_requested_artifacts(
        f"Create {absent}. Then write C:\\notes.md to disk."
        r" Finally save \\server\share\notes.md.",
        workspace,
    )

    assert result is not None
    assert result.requested == (
        str(absent),
        "C:\\notes.md",
        "\\\\server\\share\\notes.md",
    )
    assert result.missing == (
        str(absent),
        "C:\\notes.md",
        "\\\\server\\share\\notes.md",
    )
    assert result.present == ()


def test_rooted_target_present_on_disk_is_present_not_missing(
    tmp_path: Path,
) -> None:
    """A rooted file that genuinely exists is present, not "missing".

    The rooted form cannot resolve inside the workspace jail, but the
    presence check itself is not jailed: it runs in the operator's process
    (the CLI after the run, never the sandboxed agent), and that process
    can stat the rooted path directly. Reporting a genuinely present file
    as missing made the CLI exit 1 on a factually wrong "incomplete
    request" line — the same class of lie as counting a refused
    deliverable as requested.
    """
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    rooted = tmp_path / "elsewhere" / "notes.md"
    rooted.parent.mkdir()
    rooted.write_text("present outside the jail", encoding="utf-8")

    result = verify_requested_artifacts(
        f"Create {rooted}.", Workspace(workspace_root.resolve())
    )

    assert result is not None
    assert result.requested == (str(rooted),)
    assert result.present == (str(rooted),)
    assert result.missing == ()
    assert result.complete

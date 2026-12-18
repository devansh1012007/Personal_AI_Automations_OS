"""The patch layer — path safety, planning, and the rollback journal.

``src/paa/validation/patch.py`` says of its own security boundary: *"safe_relative_path
is the one function in this module that must be correct."* It has never had a
test. The four escapes it names — traversal, absolute paths, the symlink
escape, and control characters — are the four that have each been a real CVE
class in archive and patch tooling, and each of them is asserted here.

The second half of the module is the transactional half: a dry run computes
the complete post-patch content of every file *before* a byte is written, and
:meth:`PatchApplier.apply` keeps a journal of exact prior bytes so a failure
half way through unwinds the whole patch. Both properties are asserted, and
the second one is asserted on bytes that are not text (via a hand-built plan
entry, because the planner refuses non-UTF-8 targets through the public API),
because "restores the prior content" means the prior *bytes*.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from paa.core.errors import ValidationError
from paa.validation.patch import (
    PatchAction,
    PatchApplier,
    PatchPlan,
    PatchPlanEntry,
    UnifiedDiffValidator,
    compute_patch_sha256,
    safe_relative_path,
)

# ---------------------------------------------------------------------------
# safe_relative_path — the four escape classes
# ---------------------------------------------------------------------------


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A workspace with a sibling directory outside it."""
    root = tmp_path / "workspace"
    root.mkdir()
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.txt").write_text("secret\n", encoding="utf-8")
    return root


#: Paths that escape by *traversal*.
#:
#: The forms that only traverse after normalisation are the ones a check for
#: a leading ``../`` would miss: the escape is not visible until the path is
#: resolved, and a path that stays textually relative while resolving
#: outside is the same attack with a different spelling.
TRAVERSALS: list[str] = [
    "../etc/passwd",
    "../../etc/passwd",
    "a/../../etc/passwd",
    "a/b/../../../etc/passwd",
    "./../etc/passwd",
    "..\\..\\etc\\passwd",
    "a\\..\\..\\etc\\passwd",
    "dir/..",
    "a/../b/../../c",
    "subdir/./../../escape.txt",
]


@pytest.mark.parametrize("path", TRAVERSALS)
def test_traversal_is_refused(path: str, workspace: Path) -> None:
    """A relative path that resolves outside the workspace is refused."""
    with pytest.raises(ValidationError):
        safe_relative_path(path, workspace)


#: Paths that are absolute, in the three spellings that matter.
ABSOLUTE_PATHS: list[str] = [
    "/etc/passwd",
    "/",
    "//server/share/file.txt",
    "\\\\server\\share\\file.txt",
    "C:\\Windows\\System32\\cmd.exe",
    "C:/Windows/System32",
    "d:/data/file.txt",
]


@pytest.mark.parametrize("path", ABSOLUTE_PATHS)
def test_absolute_paths_are_refused(path: str, workspace: Path) -> None:
    """An absolute path is refused whichever platform spells it."""
    with pytest.raises(ValidationError):
        safe_relative_path(path, workspace)


#: Paths carrying characters that truncate a path inside a C-level API.
CONTROL_PATHS: list[str] = [
    "a\x00b",
    "a\nb",
    "a\tb",
    "a\x1bb",
    "a\x7fb",
    "a\r\nb",
]


@pytest.mark.parametrize("path", CONTROL_PATHS)
def test_control_characters_are_refused(path: str, workspace: Path) -> None:
    """A NUL or a control character truncates the path a C API opens.

    The string that gets validated and the string that gets opened must be
    the same string, or the check is theatre.
    """
    with pytest.raises(ValidationError):
        safe_relative_path(path, workspace)


def test_a_symlinked_directory_cannot_be_used_to_escape(workspace: Path) -> None:
    """The symlink escape — the one a string-only check misses.

    ``link/evil.txt`` is textually relative and stays inside the workspace
    as a string. On disk it is not: ``link`` points outside, so the file
    lands next to the secret. The check is therefore asserted on the
    *resolved* path, which is the only spelling that means anything here.
    """
    (workspace / "link").symlink_to(workspace.parent / "outside", target_is_directory=True)

    with pytest.raises(ValidationError):
        safe_relative_path("link/evil.txt", workspace)

    with pytest.raises(ValidationError):
        safe_relative_path("link/secret.txt", workspace)


def test_a_symlinked_file_cannot_be_used_to_escape(workspace: Path) -> None:
    """The same escape through a symlink to a file."""
    (workspace / "filelink").symlink_to(workspace.parent / "outside" / "secret.txt")

    with pytest.raises(ValidationError):
        safe_relative_path("filelink", workspace)


def test_a_symlink_that_stays_inside_the_workspace_is_allowed(workspace: Path) -> None:
    """Containment is about where the path lands, not about symlinks.

    A rule that refused every symlink would be refused in practice, and a
    rule that is switched off protects nothing. The check is containment.
    """
    (workspace / "real.txt").write_text("real\n", encoding="utf-8")
    (workspace / "inside").symlink_to(workspace / "real.txt")

    assert safe_relative_path("inside", workspace) == Path("inside")


def test_an_ordinary_relative_path_is_accepted(workspace: Path) -> None:
    """The happy path, including the git ``a/`` and ``b/`` prefixes."""
    assert safe_relative_path("pkg/module.py", workspace) == Path("pkg/module.py")
    assert safe_relative_path("a/pkg/module.py", workspace) == Path("pkg/module.py")
    assert safe_relative_path("b/pkg/module.py", workspace) == Path("pkg/module.py")
    assert safe_relative_path("./pkg/module.py", workspace) == Path("pkg/module.py")
    assert safe_relative_path("a\\pkg\\module.py", workspace) == Path("pkg/module.py")


def test_a_directory_named_like_the_git_prefix_keeps_its_name(workspace: Path) -> None:
    """``a/`` is stripped only as a whole leading segment.

    A real directory called ``abc/`` must not lose its first character,
    which is what a naive ``startswith("a")`` strip would do to it.
    """
    assert safe_relative_path("abc/module.py", workspace) == Path("abc/module.py")


def test_an_empty_path_is_refused(workspace: Path) -> None:
    """A path with nothing in it names the workspace root, not a file."""
    for path in ("", "   ", "\t"):
        with pytest.raises(ValidationError):
            safe_relative_path(path, workspace)


def test_the_workspace_root_itself_is_refused(workspace: Path) -> None:
    """A path that resolves to the root is not a file inside it."""
    with pytest.raises(ValidationError):
        safe_relative_path(".", workspace)


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


def _diff(old_path: str, new_path: str, body: str) -> str:
    return f"--- a/{old_path}\n+++ b/{new_path}\n{body}"


ADD_LINE = "@@ -1,2 +1,3 @@\n line1\n line2\n+line3\n"


def test_a_dry_run_writes_nothing(tmp_path: Path) -> None:
    """The complete post-patch content is computed before a byte is written.

    This is what makes "a hunk that does not apply fails during planning"
    true: at planning time nothing has changed yet, so the half-applied
    state cannot be reached through a rejected hunk.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "file.txt"
    target.write_bytes(b"line1\nline2\n")

    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", ADD_LINE), workspace)

    assert plan.ok
    assert target.read_bytes() == b"line1\nline2\n"
    assert plan.entries[0].new_content == b"line1\nline2\nline3\n"


def test_a_hunk_that_does_not_apply_fails_at_planning(tmp_path: Path) -> None:
    """The content must match byte for byte; only the line number may drift."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"line1\nline2\n")

    body = "@@ -1,2 +1,3 @@\n something else\n entirely\n+line3\n"
    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", body), workspace)

    assert not plan.ok
    assert plan.entries[0].applies_cleanly is False
    assert "does not apply" in (plan.entries[0].reason or "")


def test_a_malformed_hunk_fails_at_planning(tmp_path: Path) -> None:
    """A header that disagrees with the body is a malformed patch.

    Models write plausible headers and then a different number of lines;
    catching it at planning time is what keeps the workspace out of a state
    no ledger event describes.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"line1\nline2\n")

    body = "@@ -1,5 +1,3 @@\n line1\n line2\n+line3\n"
    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", body), workspace)

    assert not plan.ok
    assert "malformed hunk" in (plan.entries[0].reason or "")


def test_a_escaping_path_poisons_the_whole_patch(tmp_path: Path) -> None:
    """One escaping file refuses the entire patch, not just itself.

    Applying "the safe parts" of a patch that tried to escape would commit
    an artifact whose author was demonstrably hostile or broken.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"line1\nline2\n")

    body = "@@ -1,2 +1,3 @@\n line1\n line2\n+line3\n"
    patch = _diff("file.txt", "file.txt", body) + _diff("../escape.txt", "../escape.txt", body)

    plan = UnifiedDiffValidator().dry_run(patch, workspace)

    assert not plan.ok
    assert plan.rejected
    assert not (workspace.parent / "escape.txt").exists()


def test_the_line_number_may_drift_but_the_content_may_not(tmp_path: Path) -> None:
    """Position is fuzzed; content is never fuzzed.

    Line-number arithmetic is exactly what a language model gets wrong,
    while the code it quotes is usually verbatim — so a miscounted ``@@``
    header must not fail a correct patch.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"a\nb\nc\nd\ne\n")

    body = "@@ -1,2 +1,3 @@\n c\n d\n+e\n"
    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", body), workspace)

    assert plan.ok
    assert plan.entries[0].new_content == b"a\nb\nc\nd\ne\ne\n"
    assert plan.entries[0].line_offset == 2


def test_a_patch_with_no_file_sections_is_refused() -> None:
    """There is nothing to apply, and guessing is not the job."""
    with pytest.raises(ValidationError):
        UnifiedDiffValidator().parse("just some text\n")


def test_a_hunk_before_any_file_header_is_refused() -> None:
    with pytest.raises(ValidationError):
        UnifiedDiffValidator().parse("@@ -1,1 +1,1 @@\n-a\n+b\n")


def test_a_file_header_without_a_hunk_is_refused() -> None:
    with pytest.raises(ValidationError):
        UnifiedDiffValidator().parse("--- a/x.txt\n+++ b/x.txt\n")


def test_a_dangling_minus_header_is_refused() -> None:
    with pytest.raises(ValidationError):
        UnifiedDiffValidator().parse("--- a/x.txt\n")


def test_a_removed_line_starting_with_two_dashes_is_body_not_a_header(
    tmp_path: Path,
) -> None:
    """A hunk line ``--- verbose`` removes ``-- verbose``; it is not a header.

    ``-- `` prefixes real content — SQL comments, Lisp arguments, option
    lists — and the removal marker turns them into the exact spelling of an
    old-file header. Before the fix the parser mistook such a line for one,
    demanded a ``+++ `` line that was never coming, and refused a valid
    patch (WS-H9).
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "options.txt").write_bytes(b"header\n-- verbose\nfooter\n")

    body = "@@ -1,3 +1,2 @@\n header\n--- verbose\n footer\n"
    patch = _diff("options.txt", "options.txt", body)
    parsed = UnifiedDiffValidator().parse(patch)
    assert parsed[0].hunks[0].source_lines == ["header", "-- verbose", "footer"]

    plan = UnifiedDiffValidator().dry_run(patch, workspace)

    assert not plan.rejected
    assert plan.ok
    assert plan.entries[0].new_content == b"header\nfooter\n"


def test_a_removed_and_added_pair_that_spells_a_header_is_still_body(
    tmp_path: Path,
) -> None:
    """``--- old`` followed by ``+++ new`` inside a hunk is not a file header.

    Before the fix the pair was read as a header for a file literally named
    ``old``, and the patch then failed with "declares a file but contains
    no hunks" (WS-H9).
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "notes.txt").write_bytes(b"keep\n-- old flag\ntail\n")

    body = "@@ -1,3 +1,3 @@\n keep\n--- old flag\n+++ new banner\n tail\n"
    plan = UnifiedDiffValidator().dry_run(_diff("notes.txt", "notes.txt", body), workspace)

    assert not plan.rejected
    assert plan.ok
    assert plan.entries[0].new_content == b"keep\n++ new banner\ntail\n"


def test_removed_and_added_lines_spelling_exact_header_paths_are_body(
    tmp_path: Path,
) -> None:
    """Hunk body bytes identical to a real ``--- a/x`` / ``+++ b/x`` pair stay body.

    The worst case of the ambiguity: the removed line's *content* is
    ``-- a/x`` and the added line's is ``++ b/x`` — spelled in the diff as
    ``--- a/x`` and ``+++ b/x``, byte-identical to a real file-header pair,
    disambiguated only by the declared hunk counts (WS-H9), exactly as GNU
    patch and ``git apply`` disambiguate.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "x.txt").write_bytes(b"one\n-- a/x\ntwo\n")

    body = "@@ -1,3 +1,3 @@\n one\n--- a/x\n+++ b/x\n two\n"
    patch = _diff("x.txt", "x.txt", body)
    parsed = UnifiedDiffValidator().parse(patch)
    assert len(parsed) == 1
    assert parsed[0].hunks[0].source_lines == ["one", "-- a/x", "two"]
    assert parsed[0].hunks[0].target_lines == ["one", "++ b/x", "two"]

    plan = UnifiedDiffValidator().dry_run(patch, workspace)

    assert not plan.rejected
    assert plan.ok
    assert plan.entries[0].new_content == b"one\n++ b/x\ntwo\n"


def test_a_real_header_after_a_completed_hunk_still_starts_a_new_file(
    tmp_path: Path,
) -> None:
    """Header detection returns once the hunk has its declared count.

    A hunk's run ends with its counts, not with the next ``--- `` — so a
    two-file patch whose first hunk is complete must still have its second
    ``--- ``/``+++ `` pair read as a header, even though that first hunk
    contains a removed line starting with ``-- ``.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "one.txt").write_bytes(b"a\n-- flag\nb\n")
    (workspace / "two.txt").write_bytes(b"x\ny\n")

    first = "@@ -1,3 +1,2 @@\n a\n--- flag\n b\n"
    second = "@@ -1,2 +1,3 @@\n x\n y\n+z\n"
    patch = _diff("one.txt", "one.txt", first) + _diff("two.txt", "two.txt", second)

    plan = UnifiedDiffValidator().dry_run(patch, workspace)

    assert not plan.rejected
    assert plan.ok
    assert plan.files_changed == ["one.txt", "two.txt"]
    assert plan.entries[0].new_content == b"a\nb\n"
    assert plan.entries[1].new_content == b"x\ny\nz\n"


def test_a_modify_gaining_a_trailing_newline_keeps_it(tmp_path: Path) -> None:
    """The new side decides, not the prior file (MAJOR-1).

    A hunk whose new side reaches the new end of file and carries no
    no-newline marker describes a newline-terminated file — even when the
    prior file had no trailing newline. Pre-fix, the plan dropped that
    newline (``b"a\\nb\\nd"``); the assertion below pins the corrected bytes.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"a\nb\nc")

    body = "@@ -3,1 +3,1 @@\n-c\n+d\n"
    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", body), workspace)

    assert plan.ok
    assert plan.entries[0].new_content == b"a\nb\nd\n"


def test_a_modify_not_reaching_eof_inherits_trailing_state(tmp_path: Path) -> None:
    """A hunk that never reaches the new end of file does not describe the
    trailer: a no-trailing-newline prior stays no-trailing."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"a\nb\nc")

    body = "@@ -1,2 +1,2 @@\n-a\n+a2\n b\n"
    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", body), workspace)

    assert plan.ok
    assert plan.entries[0].new_content == b"a2\nb\nc"


def test_the_patch_digest_ignores_the_transport_line_endings() -> None:
    """The same logical patch is one patch, whichever platform sent it.

    Otherwise the ledger's patch identity would depend on the transport
    rather than the content, and two identical patches would look like two
    different mutations during replay.
    """
    unix = _diff("file.txt", "file.txt", ADD_LINE)
    windows = unix.replace("\n", "\r\n")

    assert compute_patch_sha256(unix) == compute_patch_sha256(windows)
    assert compute_patch_sha256(unix) != compute_patch_sha256(unix + "trailing\n")


# ---------------------------------------------------------------------------
# Application and rollback
# ---------------------------------------------------------------------------


def test_a_mixed_line_ending_file_keeps_its_original_terminators(tmp_path: Path) -> None:
    """Untouched lines are rebuilt byte-exactly in a mixed-CRLF/LF file (F11).

    The rebuild used one global ``newline`` for the whole file, so in a mixed
    file the lines outside the patched hunks were converted to the dominant
    ending — the patch modified content the diff never described, invisibly
    to the hunk accounting and visibly to ``WorkspaceSnapshot`` content
    hashes as drift on untouched lines.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "mixed.txt").write_bytes(b"one\ntwo\r\nthree\n")

    body = "@@ -1,1 +1,1 @@\n-one\n+ONE\n"
    plan = UnifiedDiffValidator().dry_run(_diff("mixed.txt", "mixed.txt", body), workspace)

    assert plan.ok
    assert plan.entries[0].new_content == b"ONE\r\ntwo\r\nthree\n"


def test_apply_refuses_a_target_swapped_outside_after_planning(tmp_path: Path) -> None:
    """The plan→apply TOCTOU on ancestors is closed at apply time (F12).

    ``apply`` rebuilt the target from the plan and re-verified only file
    *content*; the realpath containment ran at dry-run time only, so an
    ancestor swapped to a symlink pointing outside between the two would be
    followed by ``os.replace`` and the write would land outside the
    workspace, unseen by the prior-hash check. Containment is re-asserted
    per entry now, through the same rollback unwind as a write failure.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    sub = workspace / "sub"
    sub.mkdir()
    target = sub / "second.txt"
    target.write_bytes(b"other\n")
    outside = tmp_path / "outside"
    outside.mkdir()

    body = "@@ -1,1 +1,2 @@\n other\n+more\n"
    plan = UnifiedDiffValidator().dry_run(
        _diff("sub/second.txt", "sub/second.txt", body), workspace
    )
    assert plan.ok

    # The workspace changes underneath the plan: sub/ becomes a symlink to a
    # directory outside, exactly the race the plan-time check cannot see.
    target.unlink()
    sub.rmdir()
    sub.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValidationError) as excinfo:
        PatchApplier().apply(plan)

    assert "escapes the workspace after symlink resolution" in str(excinfo.value)
    assert list(outside.iterdir()) == []
    assert not (outside / "second.txt").exists()


def test_the_prior_file_mode_survives_apply_and_rollback(tmp_path: Path) -> None:
    """``_atomic_write`` carries the prior mode through the replace (F13).

    ``mkstemp`` creates the temp file 0600 and ``os.replace`` swapped it in,
    so every patched file ended up 0600 — the exec bit of an executable
    script was lost by the patch and could not be restored by the rollback,
    which writes through the same helper.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "script.sh"
    target.write_bytes(b"line1\nline2\n")
    os.chmod(target, 0o755)

    plan = UnifiedDiffValidator().dry_run(_diff("script.sh", "script.sh", ADD_LINE), workspace)
    assert plan.ok

    applier = PatchApplier()
    journal = applier.apply(plan)

    assert stat.S_IMODE(target.stat().st_mode) == 0o755

    applier.rollback(journal)

    assert stat.S_IMODE(target.stat().st_mode) == 0o755


def test_apply_then_rollback_restores_the_exact_bytes(tmp_path: Path) -> None:
    """The round trip is byte-exact, not "close enough".

    The journal holds the prior bytes in memory precisely so a rollback can
    restore what was there — including a file whose line endings are not the
    ones the patch was written with. That the same holds for bytes that are
    not text at all is asserted separately, by
    ``test_rollback_restores_bytes_that_are_not_text`` (F19).
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "file.txt"
    original = b"line1\r\nline2\r\n"
    target.write_bytes(original)

    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", ADD_LINE), workspace)
    assert plan.ok

    applier = PatchApplier()
    journal = applier.apply(plan)

    assert target.read_bytes() == b"line1\r\nline2\r\nline3\r\n"

    applier.rollback(journal)

    assert target.read_bytes() == original


def test_rollback_restores_bytes_that_are_not_text(tmp_path: Path) -> None:
    """Rollback restores prior *bytes*, even bytes that are not text (F19).

    The planner refuses non-UTF-8 targets (it works in lines), so binary
    content cannot reach ``apply`` through the public API — a hand-built
    ``PatchPlanEntry`` is the route the audit itself suggested for taking
    binary bytes through the journal, and ``apply`` accepts it because it
    never re-decodes. What the journal restores must be exactly what was
    there.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "file.bin"
    original = b"\x00\xff\xfe\x01binary"
    target.write_bytes(original)

    entry = PatchPlanEntry(
        relative_path="file.bin",
        action=PatchAction.MODIFY,
        applies_cleanly=True,
        new_content=b"\x00\xff\xfe\x01patched",
    )
    plan = PatchPlan(workspace=workspace, entries=[entry], patch_sha256="0" * 64)

    applier = PatchApplier()
    journal = applier.apply(plan)

    assert target.read_bytes() == b"\x00\xff\xfe\x01patched"

    applier.rollback(journal)

    assert target.read_bytes() == original


def test_the_journal_records_the_prior_bytes(tmp_path: Path) -> None:
    """The journal is the undo log, and it must hold the *bytes*."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "file.txt"
    original = b"line1\nline2\n"
    target.write_bytes(original)

    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", ADD_LINE), workspace)
    journal = PatchApplier().apply(plan)

    assert journal.touched_paths == ["file.txt"]
    assert journal.entries[0].existed_before is True
    assert journal.entries[0].prior_bytes == original
    assert journal.to_payload()["entry_count"] == 1


def test_the_journal_records_a_file_that_did_not_exist(tmp_path: Path) -> None:
    """A created file is undone by removing it, not by writing empty bytes."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    body = "@@ -0,0 +1,1 @@\n+created\n"
    patch = "--- /dev/null\n+++ b/new.txt\n" + body
    plan = UnifiedDiffValidator().dry_run(patch, workspace)
    assert plan.ok

    applier = PatchApplier()
    journal = applier.apply(plan)

    assert (workspace / "new.txt").exists()
    assert journal.entries[0].existed_before is False
    assert journal.entries[0].prior_bytes is None

    applier.rollback(journal)

    assert not (workspace / "new.txt").exists()


def test_a_created_file_contains_exactly_what_the_diff_describes(tmp_path: Path) -> None:
    """The applied bytes are the bytes the diff describes.

    The planner's contract is that the dry run computes "the complete
    post-patch content". Before the TASK-2 fix this dry run planned
    ``b"created\n\n"`` — the phantom empty line from ``"".split("\n")`` —
    which is also the content whose sha256 the ledger records; the phantom
    is dropped now, and the file below carries exactly the line the author
    wrote.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    body = "@@ -0,0 +1,1 @@\n+created\n"
    patch = "--- /dev/null\n+++ b/new.txt\n" + body
    plan = UnifiedDiffValidator().dry_run(patch, workspace)
    assert plan.ok

    PatchApplier().apply(plan)

    assert (workspace / "new.txt").read_bytes() == b"created\n"


def test_a_failure_mid_patch_unwinds_the_whole_patch(tmp_path: Path) -> None:
    """A write that fails half way through leaves the prior bytes intact.

    Multi-file application cannot be atomic at the OS level, so the journal
    is what makes it *effectively* atomic. Without the unwind, a failed
    patch leaves a workspace that no ledger event describes.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    first = workspace / "first.txt"
    second_dir = workspace / "sub"
    second_dir.mkdir()
    second = second_dir / "second.txt"
    first_original = b"line1\nline2\n"
    second_original = b"other\n"
    first.write_bytes(first_original)
    second.write_bytes(second_original)

    patch = _diff("first.txt", "first.txt", ADD_LINE) + _diff(
        "sub/second.txt", "sub/second.txt", "@@ -1,1 +1,2 @@\n other\n+more\n"
    )
    plan = UnifiedDiffValidator().dry_run(patch, workspace)
    assert plan.ok, plan.failures()

    # The workspace changes underneath the plan: the directory the second
    # file lives in is replaced by a regular file, so writing into it fails.
    second.unlink()
    second_dir.rmdir()
    second_dir.write_text("not a directory\n", encoding="utf-8")

    applier = PatchApplier()
    with pytest.raises(ValidationError) as excinfo:
        applier.apply(plan)

    assert "rolled back" in str(excinfo.value)
    assert first.read_bytes() == first_original


def test_a_patch_that_does_not_apply_cleanly_is_refused_outright(tmp_path: Path) -> None:
    """A dirty plan is not applied at all — not even its clean parts."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "file.txt"
    target.write_bytes(b"line1\nline2\n")

    body = "@@ -1,2 +1,3 @@\n nothing like it\n neither this\n+line3\n"
    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", body), workspace)

    with pytest.raises(ValidationError):
        PatchApplier().apply(plan)

    assert target.read_bytes() == b"line1\nline2\n"


def test_a_patch_that_creates_an_existing_file_is_refused(tmp_path: Path) -> None:
    """A create against a file that is already there is not a create."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "new.txt").write_bytes(b"already here\n")

    body = "@@ -0,0 +1,1 @@\n+created\n"
    patch = "--- /dev/null\n+++ b/new.txt\n" + body
    plan = UnifiedDiffValidator().dry_run(patch, workspace)

    assert not plan.ok
    assert plan.entries[0].action is PatchAction.CREATE
    assert "already exists" in (plan.entries[0].reason or "")


def test_a_patch_that_deletes_a_missing_file_is_refused(tmp_path: Path) -> None:
    """A delete against a file that is not there changes nothing."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    body = "@@ -1,1 +0,0 @@\n-gone\n"
    patch = "--- a/gone.txt\n+++ /dev/null\n" + body
    plan = UnifiedDiffValidator().dry_run(patch, workspace)

    assert not plan.ok
    assert plan.entries[0].action is PatchAction.DELETE
    assert "does not exist" in (plan.entries[0].reason or "")


DELETE_BODY = "@@ -1,3 +0,0 @@\n-line1\n-line2\n-line3\n"


def _delete_patch(path: str, body: str) -> str:
    return f"--- a/{path}\n+++ /dev/null\n{body}"


def test_a_delete_patch_whose_hunks_match_the_file_is_planned(tmp_path: Path) -> None:
    """A delete whose hunks match the file applies, and the file is gone.

    The hunks of a delete carry what the author believes the file to
    contain; when that belief is right, the plan is clean and the applier
    removes the file.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "file.txt"
    target.write_bytes(b"line1\nline2\nline3\n")

    plan = UnifiedDiffValidator().dry_run(_delete_patch("file.txt", DELETE_BODY), workspace)

    assert plan.ok
    assert plan.entries[0].action is PatchAction.DELETE
    assert plan.entries[0].hunks_applied == 1
    assert plan.entries[0].new_content is None
    assert plan.entries[0].prior_sha256

    PatchApplier().apply(plan)

    assert not target.exists()


def test_a_delete_patch_with_hallucinated_content_is_refused(tmp_path: Path) -> None:
    """A delete whose body is stale or invented fails at planning.

    DELETE was the one action whose hunks were never matched against the
    file: only their *counts* were checked, so a patch with the right path
    and wrong content deleted the file anyway — the most destructive action
    was also the least verified. Content is never fuzzed, for deletes like
    for every other action.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "file.txt"
    target.write_bytes(b"line1\nline2\nline3\n")

    body = "@@ -1,3 +0,0 @@\n-something else\n-entirely\n-different\n"
    plan = UnifiedDiffValidator().dry_run(_delete_patch("file.txt", body), workspace)

    assert not plan.ok
    assert plan.entries[0].applies_cleanly is False
    assert "does not apply" in (plan.entries[0].reason or "")

    with pytest.raises(ValidationError):
        PatchApplier().apply(plan)

    assert target.exists()


def test_a_delete_patch_position_may_drift_but_content_may_not(tmp_path: Path) -> None:
    """The delete's line number is fuzzed exactly like a modify's."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"pad1\npad2\nline1\nline2\nline3\n")

    plan = UnifiedDiffValidator().dry_run(_delete_patch("file.txt", DELETE_BODY), workspace)

    assert plan.ok
    assert plan.entries[0].line_offset == 2


def test_a_delete_patch_of_a_non_utf8_file_is_refused_with_a_reason(tmp_path: Path) -> None:
    """A file the planner cannot decode cannot be verified, so not deleted."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.bin").write_bytes(b"\xff\xfe\x00binary\n")

    plan = UnifiedDiffValidator().dry_run(_delete_patch("file.bin", DELETE_BODY), workspace)

    assert not plan.ok
    assert "UTF-8" in (plan.entries[0].reason or "")


def test_the_plan_reports_what_it_would_do(tmp_path: Path) -> None:
    """The plan's payload is what the ledger records about a patch."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.txt").write_bytes(b"line1\nline2\n")

    plan = UnifiedDiffValidator().dry_run(_diff("file.txt", "file.txt", ADD_LINE), workspace)

    assert plan.files_changed == ["file.txt"]
    payload = plan.to_payload()
    assert payload["ok"] is True
    assert payload["entries"][0]["path"] == "file.txt"
    assert payload["entries"][0]["action"] == "MODIFY"
    assert payload["entries"][0]["hunks_applied"] == 1


def test_a_file_that_is_not_utf8_cannot_be_patched_as_text(tmp_path: Path) -> None:
    """Binary content is refused by the planner, with a reason.

    The patcher works in lines; a file it cannot decode is a file it would
    corrupt.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "file.bin").write_bytes(b"\xff\xfe\x00binary\n")

    body = "@@ -1,1 +1,2 @@\n binary\n+more\n"
    plan = UnifiedDiffValidator().dry_run(_diff("file.bin", "file.bin", body), workspace)

    assert not plan.ok
    assert "UTF-8" in (plan.entries[0].reason or "")

"""The scoped file read both ACP fronts answer ``fs/read_text_file`` with.

The rules are the coder fs tools' own (ADR-0045), reused through
:mod:`paa.coder.workspace` rather than restated: jail first (resolve against
the workspace root, collapsing ``..`` and following symlinks), protection
second (top-level ``.git``, any-depth ``.env*``), read cap at 64 KB with the
truncation *marked*, binary content refused. Two fronts share one helper
because two implementations of a security answer drift.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from paa.acp import protocol as wire
from paa.acp.fs import read_scoped_text_file
from paa.coder.fs_read_tools import MAX_READ_BYTES


class TestScope:
    async def test_an_in_scope_file_is_served(self, tmp_path: Path) -> None:
        (tmp_path / "notes.txt").write_text("hello from the workspace")
        served = read_scoped_text_file(tmp_path, str(tmp_path / "notes.txt"))
        assert served.content == "hello from the workspace"
        assert served.truncated is False

    async def test_a_relative_path_is_refused(self, tmp_path: Path) -> None:
        (tmp_path / "notes.txt").write_text("x")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, "notes.txt")
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_a_dotdot_escape_is_refused(self, tmp_path: Path) -> None:
        secret = tmp_path.parent / "outside-secret.txt"
        secret.write_text("outside")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / ".." / "outside-secret.txt"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_a_symlink_escape_is_refused(self, tmp_path: Path) -> None:
        """The jail resolves symlinks: a link inside the workspace pointing
        outside is an escape, not a loophole."""
        outside = tmp_path.parent / "outside-secret.txt"
        outside.write_text("outside")
        (tmp_path / "link.txt").symlink_to(outside)
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "link.txt"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_an_absolute_path_outside_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, "/etc/hostname")
        assert raised.value.code == wire.INVALID_PARAMS


class TestProtectedPaths:
    async def test_toplevel_git_is_refused(self, tmp_path: Path) -> None:
        config = tmp_path / ".git"
        config.mkdir()
        (config / "config").write_text("[core]")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(config / "config"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_env_is_refused_at_the_root(self, tmp_path: Path) -> None:
        (tmp_path / ".env").write_text("KEY=secret")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / ".env"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_env_variants_are_refused_at_any_depth(self, tmp_path: Path) -> None:
        nested = tmp_path / "deep" / "nested"
        nested.mkdir(parents=True)
        (nested / ".env.local").write_text("KEY=secret")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(nested / ".env.local"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_a_nested_git_directory_is_not_toplevel_git(self, tmp_path: Path) -> None:
        """ADR-0045's frozen set protects the *top-level* ``.git`` only; a
        ``.git`` directory in a subdirectory is ordinary data. Pinned here so
        the rule is a fact, not folklore."""
        nested = tmp_path / "sub" / ".git"
        nested.mkdir(parents=True)
        (nested / "config").write_text("[core]")
        served = read_scoped_text_file(tmp_path, str(nested / "config"))
        assert served.content == "[core]"

    async def test_the_refusal_names_the_reason_not_the_content(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / ".env").write_text("API_KEY=super-secret-value")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / ".env"))
        assert "super-secret-value" not in str(raised.value)


class TestFileSemantics:
    async def test_a_directory_is_invalid_params(self, tmp_path: Path) -> None:
        (tmp_path / "adir").mkdir()
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "adir"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_a_missing_file_is_resource_not_found(self, tmp_path: Path) -> None:
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "gone.txt"))
        assert raised.value.code == wire.RESOURCE_NOT_FOUND

    async def test_binary_content_is_refused(self, tmp_path: Path) -> None:
        (tmp_path / "blob.bin").write_bytes(b"ok\x00corrupted")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "blob.bin"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_non_utf8_content_is_refused(self, tmp_path: Path) -> None:
        (tmp_path / "latin.txt").write_bytes(b"caf\xe9")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "latin.txt"))
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_a_bom_is_stripped(self, tmp_path: Path) -> None:
        (tmp_path / "bom.txt").write_bytes("caf\u00e9".encode("utf-8-sig"))
        served = read_scoped_text_file(tmp_path, str(tmp_path / "bom.txt"))
        assert served.content == "café"


class TestLineWindows:
    async def test_line_is_one_based(self, tmp_path: Path) -> None:
        (tmp_path / "lines.txt").write_text("one\ntwo\nthree")
        served = read_scoped_text_file(tmp_path, str(tmp_path / "lines.txt"), line=2)
        assert served.content == "two\nthree"

    async def test_limit_bounds_the_count(self, tmp_path: Path) -> None:
        (tmp_path / "lines.txt").write_text("one\ntwo\nthree")
        served = read_scoped_text_file(
            tmp_path, str(tmp_path / "lines.txt"), line=1, limit=2
        )
        assert served.content == "one\ntwo"

    async def test_a_line_past_the_end_is_empty(self, tmp_path: Path) -> None:
        (tmp_path / "lines.txt").write_text("one")
        served = read_scoped_text_file(tmp_path, str(tmp_path / "lines.txt"), line=99)
        assert served.content == ""

    async def test_a_zero_line_is_invalid_params(self, tmp_path: Path) -> None:
        (tmp_path / "lines.txt").write_text("one")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "lines.txt"), line=0)
        assert raised.value.code == wire.INVALID_PARAMS

    async def test_a_string_limit_is_invalid_params(self, tmp_path: Path) -> None:
        (tmp_path / "lines.txt").write_text("one")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "lines.txt"), limit="5")
        assert raised.value.code == wire.INVALID_PARAMS


class TestReadCap:
    async def test_an_oversized_file_is_served_capped_and_marked(self, tmp_path: Path) -> None:
        (tmp_path / "big.txt").write_text("x" * (MAX_READ_BYTES + 100))
        served = read_scoped_text_file(tmp_path, str(tmp_path / "big.txt"))
        assert served.truncated is True
        assert len(served.content) == MAX_READ_BYTES

    async def test_a_file_exactly_at_the_cap_is_not_marked(self, tmp_path: Path) -> None:
        (tmp_path / "edge.txt").write_text("x" * MAX_READ_BYTES)
        served = read_scoped_text_file(tmp_path, str(tmp_path / "edge.txt"))
        assert served.truncated is False
        assert len(served.content) == MAX_READ_BYTES


class TestOffsetPaging:
    """Read by byte offset with a continuation cursor (issue #285).

    The 64 KB cap is per *call*, not per file: ``offset`` moves the read
    window forward from byte 0, and a truncated window carries
    ``next_offset`` — the offset the next call passes to continue. A
    ``line``/``limit`` window past the old cap is reachable by paging to the
    window that holds it, and the cursor is character-aligned, so walking
    the windows reassembles the file exactly.
    """

    async def test_a_window_past_the_cap_serves_real_content_and_the_cursor(
        self, tmp_path: Path
    ) -> None:
        payload = "a" * MAX_READ_BYTES + "b" * (MAX_READ_BYTES + 5)
        (tmp_path / "big.txt").write_text(payload)
        served = read_scoped_text_file(
            tmp_path, str(tmp_path / "big.txt"), offset=MAX_READ_BYTES
        )
        assert served.content == "b" * MAX_READ_BYTES
        assert served.truncated is True
        assert served.next_offset == 2 * MAX_READ_BYTES

    async def test_the_last_window_is_untruncated_and_carries_no_cursor(
        self, tmp_path: Path
    ) -> None:
        payload = "a" * MAX_READ_BYTES + "b" * 10
        (tmp_path / "big.txt").write_text(payload)
        served = read_scoped_text_file(
            tmp_path, str(tmp_path / "big.txt"), offset=MAX_READ_BYTES
        )
        assert served.content == "b" * 10
        assert served.truncated is False
        assert served.next_offset is None

    async def test_a_line_window_past_the_cap_returns_real_content(
        self, tmp_path: Path
    ) -> None:
        # 1024-byte lines: the cap holds exactly 64 of them, so every line
        # from 65 on lives past the cap — reachable only through a paged
        # window. Before issue #285 such a line was an unexplained "".
        line = "x" * 1023 + "\n"
        payload = line * 130  # 133120 bytes ≈ two windows
        (tmp_path / "lines.txt").write_text(payload)
        first = read_scoped_text_file(tmp_path, str(tmp_path / "lines.txt"))
        assert first.truncated is True
        assert first.next_offset == MAX_READ_BYTES
        second = read_scoped_text_file(
            tmp_path,
            str(tmp_path / "lines.txt"),
            offset=first.next_offset,
            line=2,
            limit=1,
        )
        # Window two starts at file line 65, so its line 2 is file line 66 —
        # real content, equal to what slicing the whole file would give.
        assert second.content == payload.split("\n")[65]

    async def test_paging_with_the_cursor_walks_the_whole_file(self, tmp_path: Path) -> None:
        # Three-byte characters throughout, so both window boundaries land
        # inside multi-byte characters: the walk still has to reassemble the
        # file exactly, which is what the cursor's step back guarantees.
        unit = "語" * 16 + "\n"  # 49 bytes per line
        text = unit * 3000  # 147000 bytes ≈ 2.2 windows
        (tmp_path / "cjk.txt").write_text(text)
        walked: list[str] = []
        offset: int | None = None
        calls = 0
        while True:
            served = read_scoped_text_file(
                tmp_path, str(tmp_path / "cjk.txt"), offset=offset
            )
            calls += 1
            walked.append(served.content)
            if not served.truncated:
                break
            assert served.next_offset is not None
            assert served.next_offset > (offset or 0)  # paging always moves forward
            offset = served.next_offset
        assert calls == 3
        assert "".join(walked) == text

    async def test_the_cursor_steps_back_over_a_split_character(
        self, tmp_path: Path
    ) -> None:
        # Byte MAX_READ_BYTES - 1 is the lead byte of a two-byte é; the first
        # window ends inside it, so the cursor steps back one byte and the
        # NEXT window decodes the é whole at its start instead of refusing.
        text = "a" * (MAX_READ_BYTES - 1) + "é" * 64
        (tmp_path / "split.txt").write_bytes(text.encode("utf-8"))
        first = read_scoped_text_file(tmp_path, str(tmp_path / "split.txt"))
        assert first.truncated is True
        assert first.next_offset == MAX_READ_BYTES - 1
        second = read_scoped_text_file(
            tmp_path, str(tmp_path / "split.txt"), offset=first.next_offset
        )
        assert second.content == "é" * 64
        assert second.truncated is False

    async def test_an_offset_past_eof_serves_empty_untruncated_content(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "tiny.txt").write_text("tiny")
        served = read_scoped_text_file(
            tmp_path, str(tmp_path / "tiny.txt"), offset=10_000
        )
        assert served.content == ""
        assert served.truncated is False
        assert served.next_offset is None

    async def test_an_offset_that_splits_a_character_is_refused(
        self, tmp_path: Path
    ) -> None:
        # é is two bytes; offset 1 lands on its trailing byte, which a fresh
        # decoder must refuse — page with the cursor instead (it is always
        # character-aligned).
        (tmp_path / "accent.txt").write_bytes(("é" * 32 + "tail").encode("utf-8"))
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "accent.txt"), offset=1)
        assert raised.value.code == wire.INVALID_PARAMS
        assert "not valid UTF-8" in raised.value.message

    async def test_a_bad_offset_is_invalid_params(self, tmp_path: Path) -> None:
        (tmp_path / "lines.txt").write_text("one")
        for bad in (-1, "65536", 1.5, True):
            with pytest.raises(wire.AcpError) as raised:
                read_scoped_text_file(
                    tmp_path, str(tmp_path / "lines.txt"), offset=bad
                )
            assert raised.value.code == wire.INVALID_PARAMS

    async def test_no_offset_is_the_byte_zero_window(self, tmp_path: Path) -> None:
        """Backward compatibility: no ``offset`` means byte 0, byte for byte."""
        payload = "a" * (2 * MAX_READ_BYTES)
        (tmp_path / "big.txt").write_text(payload)
        default = read_scoped_text_file(tmp_path, str(tmp_path / "big.txt"))
        explicit = read_scoped_text_file(
            tmp_path, str(tmp_path / "big.txt"), offset=0
        )
        assert explicit.content == default.content == "a" * MAX_READ_BYTES
        assert explicit.truncated == default.truncated is True
        assert explicit.next_offset == default.next_offset == MAX_READ_BYTES


class TestCappedSliceDecode:
    """The cap boundary must not turn a valid UTF-8 file into "binary".

    The coder fs tools decode their capped slice with an incremental
    decoder exactly so that "the cap split a character" is distinguished
    from "the file is not UTF-8" (ADR-0045; both ACP fronts share the
    rule through this helper). A whole-slice ``decode`` cannot make that
    distinction: a UTF-8 file whose 64 KB boundary lands inside a
    multi-byte character was refused outright.
    """

    async def test_a_cap_that_splits_a_character_is_served_not_refused(
        self, tmp_path: Path
    ) -> None:
        # Byte MAX_READ_BYTES - 1 is the lead byte of a two-byte é; the
        # whole-slice decode used to raise on exactly that file.
        text = "a" * (MAX_READ_BYTES - 1) + "é" * 64
        (tmp_path / "cjk.txt").write_bytes(text.encode("utf-8"))
        served = read_scoped_text_file(tmp_path, str(tmp_path / "cjk.txt"))
        assert served.truncated is True
        assert served.content == "a" * (MAX_READ_BYTES - 1)
        assert served.content.encode("utf-8") == text.encode("utf-8")[:MAX_READ_BYTES - 1]

    async def test_an_invalid_byte_near_the_cap_is_still_refused(
        self, tmp_path: Path
    ) -> None:
        # A genuinely invalid byte two bytes from the boundary must keep
        # refusing — tolerance is for the truncated tail, not for garbage.
        raw = b"a" * (MAX_READ_BYTES - 2) + b"\xe9" + b"tail of valid ascii beyond the cap"
        (tmp_path / "bad.txt").write_bytes(raw)
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "bad.txt"))
        assert raised.value.code == wire.INVALID_PARAMS
        assert "not valid UTF-8" in raised.value.message

    async def test_a_whole_file_ending_mid_character_is_refused(
        self, tmp_path: Path
    ) -> None:
        # Not truncated, flush fails: the file itself is not valid UTF-8.
        (tmp_path / "tail.txt").write_bytes(b"ok" + b"\xc3")
        with pytest.raises(wire.AcpError) as raised:
            read_scoped_text_file(tmp_path, str(tmp_path / "tail.txt"))
        assert raised.value.code == wire.INVALID_PARAMS


class TestSwapAfterTheCheck:
    """Issue #273: a file swapped for a symlink between the check and the open."""

    async def test_a_symlink_swapped_in_after_the_check_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from paa.acp.fs import read_scoped_text_file
        from paa.acp.protocol import AcpError

        workspace = tmp_path / "ws"
        workspace.mkdir()
        target = workspace / "notes.txt"
        target.write_text("in scope", encoding="utf-8")
        host_file = tmp_path / "host-secret.txt"
        host_file.write_text("HOST SECRET", encoding="utf-8")
        checked = target.resolve()

        original_is_file = Path.is_file

        def swap_after_check(self: Path) -> bool:
            result = original_is_file(self)
            if self == checked:
                checked.unlink()
                checked.symlink_to(host_file)
            return result

        monkeypatch.setattr(Path, "is_file", swap_after_check)
        with pytest.raises(AcpError) as refused:
            read_scoped_text_file(workspace, str(target))
        assert "HOST SECRET" not in str(refused.value)

    async def test_a_directory_swapped_in_after_the_check_is_refused_without_leaking_the_descriptor(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The same interleaving with a directory swapped in, not a symlink.

        A directory opens fine (``O_RDONLY`` on one succeeds), so the refusal
        must come from the regular-file confirmation — the intended "not a
        regular file" message, not ``os.fdopen``'s EISDIR — and it must not
        leak the opened descriptor: ``os.fdopen`` raises on a directory fd
        before a with-statement can own (and close) it, so an untrusted agent
        winning this race once per call would exhaust the long-lived server's
        descriptors one refusal at a time. The fd count is /proc/self/fd's
        length, transient listing fd included on both sides of the comparison.
        """
        from paa.acp.fs import read_scoped_text_file
        from paa.acp.protocol import AcpError

        workspace = tmp_path / "ws"
        workspace.mkdir()
        target = workspace / "notes.txt"
        target.write_text("in scope", encoding="utf-8")
        checked = target.resolve()

        original_is_file = Path.is_file

        def swap_after_check(self: Path) -> bool:
            result = original_is_file(self)
            if self == checked:
                checked.unlink()
                checked.mkdir()
            return result

        monkeypatch.setattr(Path, "is_file", swap_after_check)

        def open_fd_count() -> int:
            return len(os.listdir("/proc/self/fd"))

        baseline = open_fd_count()
        with pytest.raises(AcpError) as refused:
            read_scoped_text_file(workspace, str(target))
        assert "not a regular file" in str(refused.value)
        assert open_fd_count() == baseline

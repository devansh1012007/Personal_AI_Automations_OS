"""Session transcript (persistence, resume, compaction) and slash commands."""

from __future__ import annotations

from pathlib import Path

from paa.coder.commands import CommandRegistry, default_registry, parse_command_line
from paa.coder.session import Session, TurnRole


class TestSessionPersistence:
    def test_append_and_read(self) -> None:
        s = Session()
        s.user("hello")
        s.assistant("hi", tokens=5)
        assert [t.role for t in s.turns] == [TurnRole.USER, TurnRole.ASSISTANT]
        assert s.total_tokens() == 5

    def test_transcript_survives_resume(self, tmp_path: Path) -> None:
        s = Session(transcript_dir=tmp_path)
        sid = s.session_id
        s.user("remember this")
        s.assistant("noted", tokens=3)
        s.tool_call("read_file", {"path": "a"})
        s.tool_result("read_file", "contents")

        # Simulate a restart: resume from disk.
        resumed = Session.resume(sid, tmp_path)
        assert len(resumed.turns) == 4
        assert resumed.turns[0].content == "remember this"
        assert resumed.turns[3].content == "contents"

    def test_list_sessions(self, tmp_path: Path) -> None:
        Session("aaa", transcript_dir=tmp_path).user("x")
        Session("bbb", transcript_dir=tmp_path).user("y")
        assert Session.list_sessions(tmp_path) == ["aaa", "bbb"]

    def test_append_only_a_crash_loses_at_most_the_last_turn(self, tmp_path: Path) -> None:
        s = Session("s1", transcript_dir=tmp_path)
        s.user("one")
        s.user("two")
        # The file already has both lines flushed; a "crash" now loses nothing.
        path = tmp_path / "s1.jsonl"
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line]
        assert len(lines) == 2

    def test_resume_skips_a_torn_final_line(self, tmp_path: Path) -> None:
        """A crash can leave the final write mid-JSON: resume must skip it
        and recover the session, not die on the residue it exists to survive."""
        s = Session("s1", transcript_dir=tmp_path)
        s.user("one")
        s.user("two")
        path = tmp_path / "s1.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write('{"turn_id":"x","role":"user","cont')  # torn mid-write

        resumed = Session.resume("s1", tmp_path)

        assert [t.content for t in resumed.turns] == ["one", "two"]

    def test_resume_skips_lines_that_are_not_full_turns(self, tmp_path: Path) -> None:
        """A JSON line without a role (or not an object at all) is skipped
        the same way a torn line is — the readable history replays."""
        s = Session("s2", transcript_dir=tmp_path)
        s.user("keep me")
        path = tmp_path / "s2.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write('{"v": 1}\n')  # valid JSON, no role/content
            fh.write("[1, 2, 3]\n")  # valid JSON, not an object

        resumed = Session.resume("s2", tmp_path)

        assert [t.content for t in resumed.turns] == ["keep me"]


class TestCompaction:
    def test_compaction_shrinks_window_but_keeps_disk(self, tmp_path: Path) -> None:
        s = Session("s1", transcript_dir=tmp_path)
        for i in range(6):
            s.user(f"msg {i}")
        s.compact("summary of the first messages", keep_last=2)

        # In-memory window is the summary + last 2.
        window = s.window()
        assert window[0].role is TurnRole.SUMMARY
        assert len(window) == 3

        # On disk, every original turn plus the summary is preserved.
        resumed = Session.resume("s1", tmp_path)
        assert sum(1 for t in resumed.turns if t.role is TurnRole.USER) == 6

    def test_resume_restores_the_compacted_tail_window(self, tmp_path: Path) -> None:
        """The kept tail must survive a crash+resume: the file's append order
        puts the tail turns *before* the summary, so a plain replay would
        leave window() == [summary] and silently shrink the model's context.
        compact records the kept turn ids in the summary's metadata and
        resume restores them behind the summary."""
        s = Session("s1", transcript_dir=tmp_path)
        for i in range(6):
            s.user(f"msg {i}")
        s.compact("summary of the first messages", keep_last=2)
        pre_window = s.window()
        assert len(pre_window) == 3

        resumed = Session.resume("s1", tmp_path)

        assert resumed.window() == pre_window
        roles = [t.role for t in resumed.window()]
        assert roles == [TurnRole.SUMMARY, TurnRole.USER, TurnRole.USER]
        assert resumed.window()[1].content == "msg 4"
        assert resumed.window()[2].content == "msg 5"

    def test_resume_of_a_summary_without_kept_ids_replays_as_before(
        self, tmp_path: Path
    ) -> None:
        """A summary line with no recorded tail ids (hand-built transcript,
        or written before the field existed) replays exactly as before."""
        from paa.coder.session import Turn

        s = Session("legacy", transcript_dir=tmp_path)
        s.user("a")
        s.append(Turn(TurnRole.SUMMARY, "old summary"))

        resumed = Session.resume("legacy", tmp_path)

        assert [t.role for t in resumed.window()] == [TurnRole.SUMMARY]

    def test_window_returns_all_turns_before_any_compaction(self) -> None:
        s = Session()
        s.user("a")
        s.user("b")
        assert len(s.window()) == 2


class TestCommandParsing:
    def test_parses_command_and_args(self) -> None:
        assert parse_command_line("/model claude-sonnet-5") == ("model", "claude-sonnet-5")

    def test_bare_slash_is_not_a_command(self) -> None:
        assert parse_command_line("/") is None

    def test_normal_text_is_not_a_command(self) -> None:
        assert parse_command_line("please fix the bug") is None


class TestCommandRegistry:
    async def test_builtin_dispatch(self) -> None:
        reg = default_registry()
        result = await reg.dispatch("/help")
        assert result.handled and result.output

    async def test_unknown_command(self) -> None:
        reg = default_registry()
        result = await reg.dispatch("/nonsense")
        assert result.handled and "Unknown command" in (result.output or "")

    async def test_non_command_passes_through(self) -> None:
        reg = default_registry()
        result = await reg.dispatch("just a normal message")
        assert not result.handled

    async def test_mode_command_emits_action(self) -> None:
        reg = default_registry()
        result = await reg.dispatch("/mode plan")
        assert result.action.get("set_mode") == "plan"

    async def test_mode_without_argument_shows_usage(self) -> None:
        """'Show or set' must not swallow a bare /mode: the command is
        advertised as showing the mode, so with no argument it answers with
        a usage message (as /model does) instead of a silent, invisible
        handled=True with no output and no action."""
        reg = default_registry()
        result = await reg.dispatch("/mode")
        assert result.handled
        assert result.output is not None and result.output.startswith("Usage: /mode")
        assert result.action == {}
        # A whitespace-only argument is still "no argument".
        result = await reg.dispatch("/mode   ")
        assert result.output is not None and result.output.startswith("Usage: /mode")

    async def test_markdown_commands_load_and_expand(self, tmp_path: Path) -> None:
        (tmp_path / "review.md").write_text(
            "Review this code carefully:\n$ARGUMENTS", encoding="utf-8"
        )
        reg = CommandRegistry()
        loaded = reg.load_markdown_commands(tmp_path)
        assert loaded == 1

        result = await reg.dispatch("/review the auth module")
        assert result.handled
        assert "the auth module" in (result.prompt or "")

    async def test_positional_substitution(self, tmp_path: Path) -> None:
        (tmp_path / "greet.md").write_text("Hello $1 from $2", encoding="utf-8")
        reg = CommandRegistry()
        reg.load_markdown_commands(tmp_path)
        result = await reg.dispatch("/greet Ada Grace")
        assert result.prompt == "Hello Ada from Grace"

    def test_missing_command_dir_is_not_an_error(self, tmp_path: Path) -> None:
        reg = CommandRegistry()
        assert reg.load_markdown_commands(tmp_path / "nope") == 0

    async def test_unreadable_file_is_skipped_and_others_still_load(
        self, tmp_path: Path
    ) -> None:
        """One bad ``*.md`` must not abort the whole custom-command load.

        A non-UTF-8 (or unreadable) file is skipped with a warning so the
        rest of the operator's commands still register; before the skip, a
        single bad byte in one file dropped every other custom command.
        """
        (tmp_path / "good.md").write_text("Say hello to $ARGUMENTS", encoding="utf-8")
        (tmp_path / "broken.md").write_bytes(b"\xff\xfe\x00not-utf8")

        reg = CommandRegistry()
        loaded = reg.load_markdown_commands(tmp_path)

        assert loaded == 1
        result = await reg.dispatch("/good there")
        assert result.handled
        assert "there" in (result.prompt or "")

    async def test_stem_outside_the_dispatch_grammar_is_skipped(
        self, tmp_path: Path
    ) -> None:
        """A stem ``parse_command_line`` can never match is not registered.

        Registering it would count it as loaded while it answered "Unknown
        command" forever; the loader skips it so the loaded count matches
        dispatchable reality.
        """
        (tmp_path / "my cmd.md").write_text("x", encoding="utf-8")
        (tmp_path / "v1.2.md").write_text("x", encoding="utf-8")
        (tmp_path / "real.md").write_text("x", encoding="utf-8")

        reg = CommandRegistry()
        loaded = reg.load_markdown_commands(tmp_path)

        assert loaded == 1
        assert reg.names() == ["real"]

    async def test_positional_token_inside_the_arguments_survives_verbatim(
        self, tmp_path: Path
    ) -> None:
        """``$1..$9`` must not re-expand inside substituted argument text.

        Positionals substitute against the template first and ``$ARGUMENTS``
        is spliced last, so a ``$2`` the *user typed* in their own arguments
        lands in the prompt as literal text — the re-expansion bug turned it
        into another positional's value.
        """
        (tmp_path / "run.md").write_text("$1 and $ARGUMENTS", encoding="utf-8")
        reg = CommandRegistry()
        reg.load_markdown_commands(tmp_path)

        result = await reg.dispatch("/run $2 hello")

        assert result.prompt == "$2 and $2 hello"

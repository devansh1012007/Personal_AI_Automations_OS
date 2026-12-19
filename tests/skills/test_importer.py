"""Tests for the harness-asset importer (Claude Code / opencode → PAA formats)."""

from __future__ import annotations

from pathlib import Path

from paa.skills.importer import (
    HarnessAssets,
    ImportReport,
    import_harness_assets,
    scan_harness_assets,
)

CLAW_FRONTMATTER = """---
name: greeter
description: Greets a person warmly.
---
"""

SKILL_MD_BODY = """# Greeter

Say hello to the named person.
"""


class TestClaudeLayoutImport:
    """A full Claude Code tree imports into the personal drop zone and command dir."""

    def setup_source(self, tmp_path: Path) -> Path:
        src = tmp_path / "claude"
        greeter = src / "skills" / "greeter"
        greeter.mkdir(parents=True)
        (greeter / "SKILL.md").write_text(CLAW_FRONTMATTER + SKILL_MD_BODY, encoding="utf-8")
        (greeter / "main.py").write_text("print('hi')\n", encoding="utf-8")
        reserved = src / "skills" / "synced"
        reserved.mkdir()
        (reserved / "SKILL.md").write_text("---\nname: synced\n---\nbody\n", encoding="utf-8")
        spaced = src / "skills" / "My Tool"
        spaced.mkdir()
        (spaced / "SKILL.md").write_text("---\nname: my tool\n---\nbody\n", encoding="utf-8")
        cmds = src / "commands"
        cmds.mkdir()
        (cmds / "deploy.md").write_text(
            "---\ndescription: Deploy stuff\n---\n\nDeploy $ARGUMENTS now. Zero is $0.\n",
            encoding="utf-8",
        )
        nested = cmds / "frontend"
        nested.mkdir()
        (nested / "component.md").write_text("Build a $ARGUMENTS component.\n", encoding="utf-8")
        return src

    def test_skill_copied_byte_identical_and_normalized(self, tmp_path: Path) -> None:
        """SKILL.md bytes survive the copy; 'My Tool' lands as 'my-tool'."""
        src = self.setup_source(tmp_path)
        import_harness_assets(
            src, personal_dir=tmp_path / "personal", commands_dir=tmp_path / "cmds"
        )
        copied_skill_md = tmp_path / "personal" / "greeter" / "SKILL.md"
        assert copied_skill_md.read_bytes() == (
            src / "skills" / "greeter" / "SKILL.md"
        ).read_bytes()
        assert (tmp_path / "personal" / "my-tool" / "SKILL.md").is_file()

    def test_reserved_skill_refused(self, tmp_path: Path) -> None:
        """The reserved 'synced' directory name is skipped, not imported."""
        src = self.setup_source(tmp_path)
        report = import_harness_assets(
            src, personal_dir=tmp_path / "personal", commands_dir=tmp_path / "cmds"
        )
        assert not (tmp_path / "personal" / "synced").exists()
        assert any("synced" in entry and "reserved" in entry for entry in report.skipped)

    def test_frontmatter_stripped_arguments_preserved(self, tmp_path: Path) -> None:
        """The copied command body has no '---' fence but keeps $ARGUMENTS."""
        src = self.setup_source(tmp_path)
        import_harness_assets(
            src, personal_dir=tmp_path / "personal", commands_dir=tmp_path / "cmds"
        )
        body = (tmp_path / "cmds" / "deploy.md").read_text(encoding="utf-8")
        assert "description: Deploy stuff" not in body
        assert not body.startswith("---")
        assert "$ARGUMENTS" in body

    def test_dollar_zero_warning_recorded(self, tmp_path: Path) -> None:
        """A body containing $0 produces a review warning naming the file."""
        src = self.setup_source(tmp_path)
        report = import_harness_assets(
            src, personal_dir=tmp_path / "personal", commands_dir=tmp_path / "cmds"
        )
        assert any("deploy.md" in w and "$0" in w for w in report.warnings)

    def test_nested_command_flattened_with_colon(self, tmp_path: Path) -> None:
        """frontend/component.md imports as 'frontend:component.md'."""
        src = self.setup_source(tmp_path)
        import_harness_assets(
            src, personal_dir=tmp_path / "personal", commands_dir=tmp_path / "cmds"
        )
        assert (tmp_path / "cmds" / "frontend:component.md").is_file()


class TestOverwritePolicy:
    """Existing targets are never silently replaced."""

    def test_differing_target_refused(self, tmp_path: Path) -> None:
        """A target with different content is refused and named in skipped."""
        src = tmp_path / "src"
        cmds = src / "commands"
        cmds.mkdir(parents=True)
        (cmds / "deploy.md").write_text("Deploy $ARGUMENTS.\n", encoding="utf-8")
        out = tmp_path / "cmds"
        out.mkdir()
        (out / "deploy.md").write_text("Something else entirely.\n", encoding="utf-8")
        report = import_harness_assets(src, personal_dir=tmp_path / "p", commands_dir=out)
        assert (out / "deploy.md").read_text(encoding="utf-8") == "Something else entirely.\n"
        assert any(
            "refusing to overwrite" in entry and "deploy.md" in entry for entry in report.skipped
        )
        assert report.copied_commands == 0

    def test_identical_reimport_skipped(self, tmp_path: Path) -> None:
        """Re-importing unchanged assets reports 'already imported', not copied."""
        src = tmp_path / "src"
        cmds = src / "commands"
        cmds.mkdir(parents=True)
        (cmds / "deploy.md").write_text("Deploy $ARGUMENTS.\n", encoding="utf-8")
        personal = tmp_path / "p"
        out = tmp_path / "cmds"
        first = import_harness_assets(src, personal_dir=personal, commands_dir=out)
        assert first.copied_commands == 1
        second = import_harness_assets(src, personal_dir=personal, commands_dir=out)
        assert second.copied_commands == 0
        assert any("already imported" in entry for entry in second.skipped)


class TestScan:
    """scan_harness_assets recognises both harness layouts and edge cases."""

    def test_opencode_legacy_singular_discovered(self, tmp_path: Path) -> None:
        """Both 'commands/' and legacy 'command/' .md files are found."""
        src = tmp_path / "opencode"
        (src / "commands").mkdir(parents=True)
        (src / "commands" / "new.md").write_text("New $ARGUMENTS.\n", encoding="utf-8")
        (src / "command").mkdir()
        (src / "command" / "old.md").write_text("Old $ARGUMENTS.\n", encoding="utf-8")
        assets = scan_harness_assets(src)
        names = sorted(p.name for p in assets.commands)
        assert names == ["new.md", "old.md"]

    def test_bare_md_directory_treated_as_commands(self, tmp_path: Path) -> None:
        """A flat directory of .md files with no skills/commands subtree scans as commands."""
        src = tmp_path / "plain"
        src.mkdir()
        (src / "a.md").write_text("A $ARGUMENTS.\n", encoding="utf-8")
        (src / "b.md").write_text("B $ARGUMENTS.\n", encoding="utf-8")
        assets = scan_harness_assets(src)
        assert len(assets.commands) == 2
        assert assets.skills == ()

    def test_source_is_single_skill_dir(self, tmp_path: Path) -> None:
        """A source that directly contains SKILL.md is itself one skill directory."""
        src = tmp_path / "solo"
        src.mkdir()
        (src / "SKILL.md").write_text("---\nname: solo\n---\nbody\n", encoding="utf-8")
        assets = scan_harness_assets(src)
        assert assets.skills == (src,)

    def test_missing_source_returns_empty(self, tmp_path: Path) -> None:
        """A missing source yields empty assets and a zero-copy report, no exception."""
        assets = scan_harness_assets(tmp_path / "nope")
        assert assets == HarnessAssets()
        report = import_harness_assets(
            tmp_path / "nope", personal_dir=tmp_path / "p", commands_dir=tmp_path / "c"
        )
        assert report.copied_skills == 0
        assert report.copied_commands == 0
        assert report.skipped == ()
        assert report.warnings == ()


class TestReport:
    """ImportReport composition and consistency."""

    def test_add_composes_counts(self) -> None:
        """Adding two reports sums counts and concatenates tuples."""
        a = ImportReport(copied_skills=1, skipped=("x — a",))
        b = ImportReport(copied_commands=2, warnings=("y — b",))
        total = a + b
        assert total.copied_skills == 1
        assert total.copied_commands == 2
        assert total.skipped == ("x — a",)
        assert total.warnings == ("y — b",)

    def test_counts_match_outcome(self, tmp_path: Path) -> None:
        """Copied counts equal the number of files actually staged."""
        src = tmp_path / "src"
        (src / "skills" / "one").mkdir(parents=True)
        (src / "skills" / "one" / "SKILL.md").write_text("body\n", encoding="utf-8")
        (src / "commands").mkdir()
        (src / "commands" / "cmd.md").write_text("Go $ARGUMENTS.\n", encoding="utf-8")
        report = import_harness_assets(
            src, personal_dir=tmp_path / "p", commands_dir=tmp_path / "c"
        )
        assert report.copied_skills == 1
        assert report.copied_commands == 1
        assert (tmp_path / "p" / "one" / "SKILL.md").is_file()
        assert (tmp_path / "c" / "cmd.md").is_file()

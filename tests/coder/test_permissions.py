"""Tool-permission policy: modes, rules, and the deny-wins precedence."""

from __future__ import annotations

import pytest

from paa.coder.permissions import (
    DEFAULT_MUTATING_TOOLS,
    PermissionMode,
    PermissionOutcome,
    PermissionRule,
    ToolPermissionPolicy,
)


class TestModes:
    def test_ask_mode_asks_by_default(self) -> None:
        p = ToolPermissionPolicy(mode=PermissionMode.ASK)
        assert p.evaluate("bash", {"command": "ls"}).outcome is PermissionOutcome.ASK

    def test_bypass_allows_by_default(self) -> None:
        p = ToolPermissionPolicy(mode=PermissionMode.BYPASS)
        assert p.evaluate("bash", {"command": "ls"}).allowed

    def test_accept_edits_auto_allows_edit_tools_only(self) -> None:
        p = ToolPermissionPolicy(mode=PermissionMode.ACCEPT_EDITS)
        assert p.evaluate("write_file", {"path": "a"}).allowed
        # A non-edit tool still asks.
        assert p.evaluate("bash", {"command": "ls"}).outcome is PermissionOutcome.ASK

    def test_plan_mode_allows_reads_but_denies_writes(self) -> None:
        p = ToolPermissionPolicy(mode=PermissionMode.PLAN)
        assert p.evaluate("read_file", {"path": "a"}).allowed
        assert p.evaluate("write_file", {"path": "a"}).outcome is PermissionOutcome.DENY
        assert p.evaluate("bash", {"command": "rm x"}).outcome is PermissionOutcome.DENY

    @pytest.mark.parametrize(
        "tool",
        ["submit_task", "run_task", "remember_fact"],
    )
    def test_plan_mode_refuses_the_runtime_mutators(self, tool: str) -> None:
        """The plan-mode contract ("Every mutating tool is refused") holds
        from the one default set for every host: ``submit_task`` records
        task lineage, ``run_task`` executes a task and ``remember_fact``
        writes memory, and none of them matches the filesystem/shell globs —
        a bare-default policy must deny them in PLAN exactly as the
        classic agent path (which extends the set) does."""
        p = ToolPermissionPolicy(mode=PermissionMode.PLAN)
        decision = p.evaluate(tool, {})
        assert decision.outcome is PermissionOutcome.DENY
        assert decision.rule == "plan_mode"

    @pytest.mark.parametrize(
        "tool",
        ["submit_task", "run_task", "remember_fact"],
    )
    def test_plan_mode_refusal_of_runtime_mutators_beats_an_allow(
        self, tool: str
    ) -> None:
        # Precedence step 2 (plan refusal) sits above explicit allow.
        p = ToolPermissionPolicy(mode=PermissionMode.PLAN, allow=[f"{tool}(*)"])
        assert p.evaluate(tool, {}).outcome is PermissionOutcome.DENY

    def test_default_mutating_set_names_the_runtime_mutators(self) -> None:
        for name in ("submit_task", "run_task", "remember_fact"):
            assert name in DEFAULT_MUTATING_TOOLS


class TestPrecedence:
    def test_deny_beats_allow(self) -> None:
        p = ToolPermissionPolicy(
            mode=PermissionMode.BYPASS, allow=["bash(*)"], deny=["bash(rm*)"]
        )
        assert p.evaluate("bash", {"command": "rm -rf /"}).outcome is PermissionOutcome.DENY
        assert p.evaluate("bash", {"command": "ls"}).allowed

    def test_deny_wins_even_in_bypass(self) -> None:
        """Bypass skips prompts, not safety rules."""
        p = ToolPermissionPolicy(mode=PermissionMode.BYPASS, deny=["send_email(*)"])
        assert p.evaluate("send_email", {"to": "x"}).outcome is PermissionOutcome.DENY

    def test_deny_wins_even_in_plan_over_allow(self) -> None:
        p = ToolPermissionPolicy(mode=PermissionMode.PLAN, allow=["write_file(*)"])
        # Plan mode + explicit allow: deny-by-plan-mode still refuses the write.
        assert p.evaluate("write_file", {"path": "a"}).outcome is PermissionOutcome.DENY

    def test_allow_beats_mode_default(self) -> None:
        p = ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["read_file"])
        assert p.evaluate("read_file", {"path": "a"}).allowed


class TestArgumentPatterns:
    def test_argv_list_matches_shell_string_pattern(self) -> None:
        """A command as an argv list must match a rule written as a string —
        the same representation-independence the policy agent enforces."""
        p = ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["bash(git status*)"])
        assert p.evaluate("bash", {"command": ["git", "status", "--short"]}).allowed

    def test_prefix_glob(self) -> None:
        p = ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["bash(git *)"])
        assert p.evaluate("bash", {"command": "git log"}).allowed
        assert p.evaluate("bash", {"command": "curl x"}).outcome is PermissionOutcome.ASK


class TestRuleParsing:
    def test_parse_bare_tool(self) -> None:
        rule = PermissionRule.parse("read_file", PermissionOutcome.ALLOW)
        assert rule.tool == "read_file"
        assert rule.argument_pattern is None

    def test_parse_tool_with_args(self) -> None:
        rule = PermissionRule.parse("bash(git status*)", PermissionOutcome.ALLOW)
        assert rule.tool == "bash"
        assert rule.matches("bash", "git status --short")
        assert not rule.matches("bash", "rm -rf")


class TestUncompilablePatternFailsAtTheBoundary:
    def test_invalid_argument_pattern_raises_at_construction(self) -> None:
        """A deny rule whose regex cannot compile is the backstop vanishing.

        ``matches()``'s ``except re.error: return False`` would silently
        disable the rule — fail-open for exactly the DENY rules whose job
        is to refuse. The pattern is compiled once in ``__post_init__`` and
        a bad one is a loud ``ValueError`` at construction, never a silent
        no-op at decision time.
        """
        with pytest.raises(ValueError, match="invalid argument_pattern"):
            PermissionRule(
                outcome=PermissionOutcome.DENY,
                tool="bash",
                argument_pattern="[unclosed",
            )

    def test_invalid_pattern_is_refused_for_allow_and_ask_too(self) -> None:
        """The boundary check is outcome-independent: no rule may be a
        silent no-op, whatever it would have granted or refused."""
        for outcome in (PermissionOutcome.ALLOW, PermissionOutcome.ASK):
            with pytest.raises(ValueError, match="invalid argument_pattern"):
                PermissionRule(outcome=outcome, tool="bash", argument_pattern="[unclosed")

    def test_policy_add_rule_refuses_a_rule_that_cannot_compile(self) -> None:
        policy = ToolPermissionPolicy(mode=PermissionMode.BYPASS)
        with pytest.raises(ValueError, match="invalid argument_pattern"):
            policy.add_rule(
                PermissionRule(
                    outcome=PermissionOutcome.DENY,
                    tool="bash",
                    argument_pattern="[unclosed",
                )
            )

    def test_parse_escapes_operator_globs_so_the_spec_route_always_compiles(
        self,
    ) -> None:
        """The spec route escapes before compiling, so operator-written
        globs are pattern-safe; a bracket glob is a literal, matched by
        containment (deny keeps its unanchored search)."""
        rule = PermissionRule.parse("bash([unclosed)", PermissionOutcome.DENY)
        assert rule.argument_pattern == r"\[unclosed"
        assert rule.matches("bash", "echo [unclosed; rm -rf ~") is True

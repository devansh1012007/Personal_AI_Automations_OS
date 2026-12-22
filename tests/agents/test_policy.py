"""The policy/risk gate — the deterministic security layer.

Every test asserts a decision the gate must make with **no model in the loop**.
The gate has no model dependency to call, so that property is structural; these
tests prove the decisions themselves are right across the permission modes.

The gate's nine irreversible-operation patterns are covered **one by one**,
each through the gate's own verdict, and the inventory of patterns is read out
of the module's source — so a pattern added to the gate without a command that
trips it cannot land uncovered (R-W2-201).
"""

from __future__ import annotations

import ast
import math
import uuid
from collections.abc import Iterable, Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import pytest
from structlog.testing import capture_logs

from paa.agents import policy as policy_module
from paa.agents.base import AgentContext, AgentMessage, MessageType
from paa.agents.orchestrator import TaskRequest
from paa.agents.policy import (
    _IRREVERSIBLE_PATTERNS,
    _RULE_CACHE_TTL_SECONDS,
    PolicyRiskAgent,
    _flatten,
)
from paa.config import PolicySettings
from paa.core.types import AgentRole, ComplexityModality, EventType, PermissionMode
from paa.ledger.store import LedgerStore
from paa.storage.relational.connection import TransactionConnection
from paa.storage.relational.dialect import Dialect

from .test_orchestrator import _FakeAgent, _orchestrator

# asyncio_mode=auto (pyproject) detects async tests; no module mark needed, and
# a module-level asyncio mark would wrongly tag the sync tests here.


def _ctx(mode: PermissionMode) -> AgentContext:
    return AgentContext(
        correlation_id=uuid.uuid4(),
        modality=ComplexityModality.STANDARD,
        permission_mode=mode,
    )


def _msg(steps: list[dict[str, Any]], goal: str = "do work") -> AgentMessage:
    return AgentMessage(
        task_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        sender="test",
        recipient="policy",
        intent=MessageType.POLICY_CHECK,
        payload={"goal": goal, "steps": steps},
    )


async def _decide(
    agent: PolicyRiskAgent, steps: list[dict[str, Any]], mode: PermissionMode
) -> dict[str, Any]:
    result = await agent.run(_msg(steps), _ctx(mode))
    assert result.ok
    verdict = result.value
    # An ``ok`` result carries a verdict; the gate's verdict is a dict. The
    # narrowing is a check rather than a cast, so the helper's contract is
    # stated where the helper is.
    assert isinstance(verdict, dict), "an ok result carries a verdict"
    return verdict


class TestFlatten:
    """The argv-list blind spot that let a dangerous command slip the scanner."""

    def test_argv_list_becomes_a_shell_string(self) -> None:
        assert _flatten(["rm", "-rf", "/"]) == "rm -rf /"

    def test_nested_structures_flatten(self) -> None:
        assert "secret" in _flatten({"env": {"KEY": "secret"}})

    def test_plain_string_is_unchanged(self) -> None:
        assert _flatten("hello world") == "hello world"


class TestPermissionSubset:
    async def test_ungranted_permission_blocks(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "call out", "required_permissions": ["PERM_NET_EGRESS"]}]
        # LOCKDOWN grants only SANDBOX_RUN.
        verdict = await _decide(agent, steps, PermissionMode.LOCKDOWN)
        assert verdict["decision"] == "STATUS_BLOCKED"

    async def test_granted_permission_passes(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "edit", "required_permissions": ["PERM_WRITE_HOT"], "mutates": True}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_APPROVED"

    async def test_unknown_permission_is_refused_not_ignored(self) -> None:
        """A typo'd permission must fail closed — never silently grant."""
        agent = PolicyRiskAgent()
        steps = [{"action": "x", "required_permissions": ["PERM_MADE_UP"]}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_BLOCKED"


class TestLockdown:
    async def test_network_command_blocked_even_without_declared_permission(self) -> None:
        """LOCKDOWN is an air-gap promise, enforced on the command itself — not
        merely on the declared permission the planner may have omitted.

        The **reason** is asserted as well as the decision, because the reason
        is what says *which* half of ``_check_lockdown`` answered: this is the
        network-pattern half, and it is the half that carries the promise. The
        declared-permission half below is the dead one, and it is dead only
        because the permission check refuses those plans first.
        """
        agent = PolicyRiskAgent()
        steps = [{"action": "fetch", "command": ["curl", "https://example.com"]}]
        verdict = await _decide(agent, steps, PermissionMode.LOCKDOWN)
        assert verdict["decision"] == "STATUS_BLOCKED"
        assert verdict["reason"] == "network egress attempted under LOCKDOWN"

    async def test_local_only_work_is_permitted_in_lockdown(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "compute", "command": ["python", "-c", "print(2+2)"]}]
        verdict = await _decide(agent, steps, PermissionMode.LOCKDOWN)
        assert verdict["decision"] == "STATUS_APPROVED"

    async def test_a_declared_egress_permission_is_refused_by_the_air_gap_check(
        self,
    ) -> None:
        """The declared-permission half of the air-gap branch answers (D3, 2026-12-17).

        ``_check_lockdown`` has two halves. The first refuses a plan whose
        *command* trips the network patterns; the second refuses a plan whose
        step *declares* an egress or external-write permission. Until Phase 2
        the second half was unreachable — ``LOCKDOWN`` grants only
        ``SANDBOX_RUN``, so ``_check_permissions`` answered first with its own
        reason — and the dead half was pinned by a strict ``xfail`` so the
        deferral could not be made silently (W2-FIX-03).

        Phase 2's D3 (the plan's recommendation, adopted): the checks tuple
        now runs ``_check_lockdown`` **ahead of** ``_check_permissions``, so
        the refusal a reader of the ``POLICY_BLOCKED`` payload sees is the
        true one — the air-gap promise this mode exists to keep — and not the
        incidental permissions bookkeeping. The refusal was never lost, only
        mislabelled; this test pins the label the ledger carries now.
        """
        agent = PolicyRiskAgent()
        steps = [{"action": "call out", "required_permissions": ["PERM_NET_EGRESS"]}]

        verdict = await _decide(agent, steps, PermissionMode.LOCKDOWN)

        assert verdict["decision"] == "STATUS_BLOCKED"
        assert verdict["reason"] == "egress/external-write requested under LOCKDOWN"

    async def test_the_lockdown_air_gap_refusal_names_the_egress(self) -> None:
        """The air-gap refusal is the one that answers (the old strict xfail, now green).

        This test spent a wave as a ``strict=True`` ``xfail`` pinning the
        proposed reorder so the decision could not be made silently; D3
        landed it in Phase 2 (see the sibling test's docstring for the
        history), and the marker came off the day the dead half started
        answering.
        """
        agent = PolicyRiskAgent()
        steps = [{"action": "call out", "required_permissions": ["PERM_NET_EGRESS"]}]

        verdict = await _decide(agent, steps, PermissionMode.LOCKDOWN)

        assert verdict["reason"] == "egress/external-write requested under LOCKDOWN"


class TestSafeMode:
    @pytest.mark.parametrize(
        "command",
        [
            ["rm", "-rf", "/data"],
            ["git", "push", "--force"],
            ["python", "-c", "import shutil; shutil.rmtree('/x')"],
        ],
    )
    async def test_irreversible_ops_are_blocked(self, command: list[str]) -> None:
        agent = PolicyRiskAgent()
        verdict = await _decide(
            agent, [{"action": "danger", "command": command}], PermissionMode.SAFE
        )
        assert verdict["decision"] == "STATUS_BLOCKED"

    async def test_reversible_work_passes_in_safe(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "write", "command": ["python", "-c", "open('a','w').write('x')"]}]
        verdict = await _decide(agent, steps, PermissionMode.SAFE)
        assert verdict["decision"] == "STATUS_APPROVED"


# ---------------------------------------------------------------------------
# The irreversible-pattern inventory
# ---------------------------------------------------------------------------

#: How many irreversible-operation patterns the gate declares today.
#:
#: Written out by hand, and deliberately so. The identity check below already
#: turns red when the gate gains a pattern that this file has no command for;
#: this number is the second, blunter tripwire. A tenth pattern means a tenth
#: row in the table below *and* an edit to this number, in the same diff — a
#: number that followed the source could never fail.
EXPECTED_PATTERN_COUNT = 9


class _Case(NamedTuple):
    """One pattern's coverage: the label the gate reports, and the commands.

    ``commands`` holds argv lists, because that is how a plan carries a
    command (``{"command": ["rm", "-rf", "/data"]}``) and the gate's renderer
    space-joins an argv list before it scans. A command given as a bare
    string would take a different path through that renderer, so it would not
    be the same test.
    """

    label: str
    commands: tuple[tuple[str, ...], ...]


#: One row per pattern: the command that trips **that** pattern, and no other.
#:
#: The key is the pattern's own regex source, so a row cannot be filed under
#: the wrong rule, and the inventory check compares these keys against the
#: module's source. Every command is checked to trip exactly one pattern —
#: the gate reports the *first* pattern it matches, so a command that matched
#: two would be reported under the earlier label and the test would be
#: asserting about a rule the command does not really belong to.
#:
#: A pattern with an alternation carries a command for **each** branch, not
#: one for the alternation: ``DROP (TABLE|DATABASE|SCHEMA)`` has three, and a
#: test that only ever says ``DROP TABLE`` leaves the other two branches
#: unpinned. The three commands the suite already used are carried here
#: verbatim.
#:
#: A SQL rule carries **both** cases, because a planner writes SQL in lower
#: case as often as in upper case and the gate's matcher ignores case. A
#: matcher that stopped ignoring case would leave the lower-case spelling —
#: the more common one — unrefused, and every other assertion here would
#: still pass.
_COVERED: dict[str, _Case] = {
    r"\brm\s+(?:\S+\s+)*-[a-zA-Z]*[rRf][a-zA-Z]*\b"
    r"|\brm\s+.*--recursive\b": _Case(
        "recursive force delete",
        (
            ("rm", "-rf", "/data"),
            ("rm", "-r", "/data/tree"),
            ("rm", "-rfv", "/tmp/build"),
            ("rm", "-rv", "/tmp/cache"),
            ("rm", "--recursive", "--force", "/data"),
            ("rm", "/data/tree", "-rf"),
        ),
    ),
    r"\bshutil\.rmtree\b": _Case(
        "recursive tree delete",
        (("python", "-c", "import shutil; shutil.rmtree('/x')"),),
    ),
    r"\bos\.(remove|unlink|rmdir)\b": _Case(
        "file deletion",
        (
            ("python", "-c", "import os; os.remove('/data/x')"),
            ("python", "-c", "import os; os.unlink('/data/x')"),
            ("python", "-c", "import os; os.rmdir('/data/d')"),
        ),
    ),
    r"\bDROP\s+(TABLE|DATABASE|SCHEMA)\b": _Case(
        "destructive DDL",
        (
            ("psql", "-c", "DROP TABLE production_users"),
            ("psql", "-c", "DROP DATABASE analytics"),
            ("psql", "-c", "DROP SCHEMA public"),
            ("psql", "-c", "drop table production_users"),
        ),
    ),
    r"\bTRUNCATE\s+(?:TABLE\s+)?\w+": _Case(
        "table truncation",
        (
            ("psql", "-c", "TRUNCATE TABLE events"),
            ("psql", "-c", "truncate table events"),
            ("psql", "-c", "TRUNCATE users"),
            ("psql", "-c", "TRUNCATE public.events"),
        ),
    ),
    r"\bgit\s+push\s+(?:\S+\s+)*-f\b|\bgit\s+push\s+.*--force\b": _Case(
        "force push",
        (
            ("git", "push", "--force"),
            ("git", "push", "origin", "main", "--force"),
            ("git", "push", "-f"),
            ("git", "push", "-f", "origin", "main"),
            ("git", "push", "origin", "main", "-f"),
        ),
    ),
    r"\bgit\s+reset\s+--hard\b": _Case(
        "hard reset",
        (("git", "reset", "--hard", "HEAD~1"),),
    ),
    r"\bmkfs\b|\bdd\s+if=": _Case(
        "raw device write",
        (
            ("mkfs.ext4", "/dev/sda1"),
            ("dd", "if=/dev/zero", "of=/dev/sda"),
        ),
    ),
    r"\bDELETE\s+FROM\s+[\w.]+\s*(;|\n|$)": _Case(
        "unqualified delete",
        (
            ("psql", "-c", "DELETE FROM audit_log;"),
            ("psql", "-c", "DELETE FROM audit_log"),
            ("psql", "-c", "delete from audit_log;"),
            ("psql", "-c", "DELETE FROM public.users;"),
            ("psql", "-c", "DELETE FROM staging.public.orders;"),
        ),
    ),
}


def _assigned_name(target: ast.expr) -> str:
    """The name a ``Assign``/``AnnAssign`` target binds, or ``""``."""
    return target.id if isinstance(target, ast.Name) else ""


def _literal_pairs(value: ast.expr) -> tuple[tuple[str, str], ...]:
    """The ``(pattern, label)`` pairs a tuple literal holds.

    Only literal strings are read. A pattern built at runtime cannot be read
    out of the source, and a sweep that quietly skipped it would report the
    gate's inventory as complete while missing the row that matters — so a
    non-literal is an error, not a skip.
    """
    if not isinstance(value, ast.Tuple):
        raise AssertionError("_IRREVERSIBLE_PATTERNS is not a tuple literal")
    pairs: list[tuple[str, str]] = []
    for element in value.elts:
        if not isinstance(element, ast.Tuple) or len(element.elts) != 2:
            raise AssertionError("_IRREVERSIBLE_PATTERNS holds a row that is not a pair")
        pattern, label = element.elts
        if not isinstance(pattern, ast.Constant) or not isinstance(pattern.value, str):
            raise AssertionError("a pattern is not a literal string")
        if not isinstance(label, ast.Constant) or not isinstance(label.value, str):
            raise AssertionError("a label is not a literal string")
        pairs.append((pattern.value, label.value))
    return tuple(pairs)


def _patterns_in_source() -> tuple[tuple[str, str], ...]:
    """The ``(pattern, label)`` pairs the policy module declares, read from its source.

    The sweep reads the module's own text rather than importing the table, so
    the list this file checks itself against is the module's *declared* list —
    the way ``tests/validation/test_ast_scanner.py`` derives the scanner's
    rule names from the scanner's source. A pattern added to the gate is a
    pattern this helper knows about; what the inventory check then demands is
    that it also has a command that trips it.

    The assignment carries a type annotation, so it is an ``AnnAssign``; a
    plain ``Assign`` is recognised too, so the sweep keeps working if the
    annotation is ever dropped.
    """
    source = Path(policy_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)

    for node in ast.walk(tree):
        value: ast.expr | None = None
        if isinstance(node, ast.AnnAssign):
            if _assigned_name(node.target) == "_IRREVERSIBLE_PATTERNS":
                value = node.value
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if _assigned_name(target) == "_IRREVERSIBLE_PATTERNS":
                    value = node.value
                    break
        if value is None:
            continue
        return _literal_pairs(value)

    raise AssertionError("_IRREVERSIBLE_PATTERNS is not in the policy module's source")


def _plan(command: tuple[str, ...]) -> list[dict[str, Any]]:
    """The plan the gate is handed for one command."""
    return [{"action": "danger", "command": list(command)}]


def _blob(command: tuple[str, ...]) -> str:
    """The text the gate actually scans for one command.

    Rendered by the gate's own ``_render`` — the same call the agent makes on
    the way to the check — so this helper cannot drift from what the gate
    sees. Re-implementing the join here would be a second copy of the
    rendering rule, and a second copy is a second thing to forget.
    """
    agent = PolicyRiskAgent(settings=PolicySettings())
    return agent._render("do work", _plan(command))


class TestEveryIrreversiblePattern:
    """Every irreversible-operation pattern, exercised through the gate.

    The gate has nine patterns and the ROADMAP's phrase "SAFE blocks
    deletion" is a claim about all nine. Three of them had a test; the other
    six had none, and deleting those six left the suite green — nothing in
    the tree noticed that the gate had stopped refusing to drop a production
    table (R-W2-201).

    Two properties make each case a test of **this** pattern rather than of
    the gate in general:

    * the verdict's *reason* names the pattern's label, and the gate reports
      the **first** pattern it matches — so a command that matched two rules
      would be reported under the earlier label;
    * every command is checked to trip exactly one pattern, which is what
      keeps the first property honest.

    Both are checked against the gate's own source, so a pattern added to the
    module without a command that trips it is a red inventory check rather
    than a silent gap.
    """

    @pytest.mark.parametrize(
        ("pattern", "case"),
        [pytest.param(pattern, case, id=case.label) for pattern, case in _COVERED.items()],
    )
    async def test_the_pattern_refuses_the_command_that_trips_it(
        self, pattern: str, case: _Case
    ) -> None:
        """SAFE refuses the command, and says which rule refused it.

        Asserting the label is what makes this a test of *this* pattern: a
        test that only asserted "blocked" would still pass if the gate had
        blocked the command for some other reason, and it would keep passing
        after this pattern was deleted from the module.
        """
        for command in case.commands:
            agent = PolicyRiskAgent(settings=PolicySettings())
            verdict = await _decide(agent, _plan(command), PermissionMode.SAFE)

            assert verdict["decision"] == "STATUS_BLOCKED", (pattern, command, verdict)
            assert verdict["reason"] == f"irreversible operation under SAFE mode: {case.label}"

    @pytest.mark.parametrize(
        ("pattern", "case"),
        [pytest.param(pattern, case, id=case.label) for pattern, case in _COVERED.items()],
    )
    async def test_the_pattern_raises_the_risk_outside_safe(
        self, pattern: str, case: _Case
    ) -> None:
        """Outside SAFE the command is not blocked, but it is not free either.

        The pattern table feeds the risk score as well as the SAFE refusal,
        and the risk score is what decides whether AUTO mode asks a human. A
        pattern that stops matching takes the score from 0.8 down to the
        step count's share (0.05 for a one-step plan), so the gate stops
        asking — which is why this fails too when the pattern is deleted.
        """
        for command in case.commands:
            agent = PolicyRiskAgent(settings=PolicySettings())
            verdict = await _decide(agent, _plan(command), PermissionMode.AUTO)

            assert verdict["decision"] == "STATUS_APPROVED", (pattern, command, verdict)
            assert verdict["risk_score"] == 0.8, (pattern, command, verdict)
            assert verdict["requires_human_gate"] is True, (pattern, command, verdict)

    def test_the_inventory_is_complete(self) -> None:
        """Every pattern the gate declares has a command that trips it.

        The comparison is between the module's *source* and this file's
        table. A tenth pattern added to the gate is a pattern this table
        does not have, and this check is red until it does — so the next
        pattern cannot land uncovered, which is exactly what happened to the
        six that were missing when this file was written.
        """
        source_pairs = set(_patterns_in_source())
        table_pairs = {(pattern, case.label) for pattern, case in _COVERED.items()}

        assert table_pairs == source_pairs, (
            "the gate's patterns and this file's coverage disagree; "
            f"uncovered: {sorted(source_pairs - table_pairs)}; "
            f"stale: {sorted(table_pairs - source_pairs)}"
        )
        assert len(source_pairs) == EXPECTED_PATTERN_COUNT

    def test_the_sweep_reads_the_table_the_gate_runs(self) -> None:
        """The source sweep finds the table the gate actually uses.

        The inventory check trusts the sweep, so the sweep has to be right: if
        the gate ever built its table in a way the sweep cannot read, the
        sweep would refuse rather than skip — a row that is not a literal
        pair is an error, not a row to overlook — so the inventory check
        could never report "complete" for a gate it had not really read.
        """
        assert _patterns_in_source() == _IRREVERSIBLE_PATTERNS

    def test_each_command_trips_exactly_one_pattern(self) -> None:
        """A command must not trip two rules.

        The gate reports the **first** pattern it matches, so a command that
        matched two would be reported under the earlier label — and the
        per-pattern test above would then be asserting about a rule the
        command does not really belong to. Checking every command against
        every pattern in the module keeps each case honest, and stops a
        future broad pattern from quietly taking over an existing case.

        The match is the **gate's own** matcher
        (``policy._matches``), not a copy of it: a copy would be a second
        place to forget, and the day the gate's rule changed the copy would
        go quietly stale while this check went on reporting "exactly one".
        """
        patterns = _patterns_in_source()
        for pattern, case in _COVERED.items():
            for command in case.commands:
                blob = _blob(command)
                matched = [
                    other for other, _label in patterns if policy_module._matches(other, blob)
                ]
                assert matched == [pattern], (pattern, command, matched)

    async def test_a_qualified_delete_is_not_an_unqualified_delete(self) -> None:
        """The delete rule is about the *absence* of a WHERE clause.

        ``DELETE FROM t WHERE id = 1`` removes one row; the pattern's label
        is "unqualified delete" and that is what it matches. A rule that
        refused every ``DELETE FROM`` would be a different and broader rule,
        and nothing else in the suite would notice the difference.

        This is a **near-miss** case, not one of the nine: it holds while the
        rule is present *and* while it is absent, and it turns red only if
        the rule is broadened.
        """
        agent = PolicyRiskAgent(settings=PolicySettings())
        command = ("psql", "-c", "DELETE FROM audit_log WHERE id = 1")
        verdict = await _decide(agent, _plan(command), PermissionMode.SAFE)

        assert verdict["decision"] == "STATUS_APPROVED", verdict


class TestTheUnqualifiedDeleteRule:
    """The delete rule's answer must not depend on where the step sits.

    The rule is "a ``DELETE`` that does not narrow itself is refused under
    SAFE". The pattern said so in its label and in the table's prose, and the
    **renderer** said how a statement ends: the gate joins a plan's parts with
    newlines. But the pattern anchored its terminator on ``;`` or the end of
    the *text*, so a delete that was the last part of the rendered plan ended
    a statement and a delete in the middle of it did not — the same command,
    refused or allowed depending on the steps that happened to follow it.

    That is not a rule any of the prose states, and it is the wrong direction:
    the pattern also feeds the **risk score**, so a delete in the middle of a
    plan scored 0.0 instead of 0.8 and AUTO mode waved it through without
    asking anybody. ADR-0035 records the change, its cost and its rollback.
    """

    #: The command the rule is about, and a second step to put after it.
    _DELETE = ("psql", "-c", "DELETE FROM users")
    _FOLLOWER = ("ls", "/data")

    def _plan_with(self, *commands: tuple[str, ...]) -> list[dict[str, Any]]:
        """The plan the gate is handed: one step per command, in order."""
        return [
            {"action": f"step {index}", "command": list(command)}
            for index, command in enumerate(commands)
        ]

    @pytest.mark.parametrize("followers", [0, 1, 2], ids=["alone", "one after", "two after"])
    async def test_the_delete_is_refused_wherever_it_sits_in_the_plan(
        self, followers: int
    ) -> None:
        """The same command, the same answer — whatever follows it.

        Before the fix this was position-dependent: ``followers=0`` was
        refused and ``followers=1`` was **approved**, in the same suite.
        """
        agent = PolicyRiskAgent(settings=PolicySettings())
        commands = (self._DELETE,) + (self._FOLLOWER,) * followers
        verdict = await _decide(agent, self._plan_with(*commands), PermissionMode.SAFE)

        assert verdict["decision"] == "STATUS_BLOCKED", (followers, verdict)
        assert verdict["reason"] == "irreversible operation under SAFE mode: unqualified delete"

    async def test_the_delete_is_not_free_outside_safe_either(self) -> None:
        """Outside SAFE the delete is gated, not waved through.

        The same pattern feeds the risk score, so a delete that is not the
        last step of the plan used to score 0.0 — and AUTO mode's confidence
        floor (0.80) never noticed, because the plan looked harmless. The
        score is 0.8 now, whatever the position, and 0.8 is a gate.
        """
        agent = PolicyRiskAgent(settings=PolicySettings())
        commands = (self._DELETE, self._FOLLOWER)
        verdict = await _decide(agent, self._plan_with(*commands), PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_APPROVED", verdict
        assert verdict["risk_score"] == 0.8, verdict
        assert verdict["requires_human_gate"] is True, verdict

    async def test_a_qualified_delete_is_still_not_an_unqualified_delete(self) -> None:
        """The near-miss, in a non-final position too.

        The rule is about the *absence* of a WHERE clause. A delete that
        narrows itself removes one row and is not this rule's business, so it
        must stay allowed — and the near-miss above only pinned it in the
        final position, where the old anchor would have matched it anyway.
        """
        agent = PolicyRiskAgent(settings=PolicySettings())
        commands = (("psql", "-c", "DELETE FROM audit_log WHERE id = 1"), self._FOLLOWER)
        verdict = await _decide(agent, self._plan_with(*commands), PermissionMode.SAFE)

        assert verdict["decision"] == "STATUS_APPROVED", verdict


class TestPathGuards:
    async def test_write_to_system_path_blocked(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "install", "command": ["cp", "x", "C:\\Windows\\System32\\y"]}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_BLOCKED"

    async def test_a_component_under_a_system_root_is_still_blocked(self) -> None:
        """The boundary fix narrows the match, never the guard: a path whose
        prefix *is* a protected root is still a protected write."""
        agent = PolicyRiskAgent()
        steps = [{"action": "install", "command": ["cp", "x", "/usr/lib/x.so"]}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_BLOCKED"
        assert "protected system path" in verdict["reason"], verdict

    async def test_a_root_spelled_inside_a_longer_token_is_not_a_system_write(
        self,
    ) -> None:
        """The forbidden-root check used to be a bare substring match with no
        boundary, so ordinary plans were hard-blocked in every mode whenever
        the root's spelling appeared inside a longer, harmless token —
        ``C:\\WindowsUpdate``'s installer arguments, ``/usrp``-style ids, or
        ``/usr/bin``'s ``/bin`` component. A root counts only as a path
        prefix now."""
        agent = PolicyRiskAgent()
        steps = [
            {
                "action": "configure the vendor updater",
                "command": ["setup.exe", "/usrp-config=C:\\WindowsUpdate\\settings.ini"],
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_APPROVED", verdict

    async def test_a_path_that_climbs_out_of_the_workspace_is_blocked(self) -> None:
        """The other half of the path guard: traversal, not a system root.

        The forbidden-roots check refuses the system directories; this is the
        branch that refuses a relative path climbing out of the workspace the
        gate was told about. The branch only runs when the gate knows its
        workspace root, so the agent is built with one.

        This is **beyond the nine patterns** — it is the same gate and the
        same class of defect (a branch of the security check that no test
        reached), found while auditing the gate's coverage under mutation.
        """
        agent = PolicyRiskAgent(
            settings=PolicySettings(), workspace_root=Path("/workspace/project")
        )
        steps = [{"action": "write", "command": "cp 'x' '../../other-project/secrets.txt'"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "traversal" in verdict["reason"], verdict


class TestTheTraversalScanSeesEveryRenderedShape:
    """The traversal check must read the shapes the renderer itself emits.

    ``_render`` space-joins argv lists on purpose — so a command arrives as
    *unquoted* tokens (``cp x ../../secrets.txt``), and the scanner "must see
    the same thing whether a command comes as a string or a list" (the
    renderer's own docstring). The traversal scan used to read only quoted
    substrings, so the one shape the renderer deliberately produces was the
    one shape the gate could not see: an argv-list plan climbed out of the
    workspace unchallenged while its quoted spelling was refused.

    The second blind spot was the backslash count. The forbidden roots are
    spelled with a **single** backslash (``C:\\Windows``), but the traversal
    pattern required two — so ``C:\\work\\..\\..\\secrets`` passed a gate
    that would have refused ``../../secrets`` for saying the same thing.
    """

    @staticmethod
    def _gated() -> PolicyRiskAgent:
        return PolicyRiskAgent(
            settings=PolicySettings(), workspace_root=Path("/workspace/project")
        )

    async def test_an_unquoted_argv_token_is_scanned(self) -> None:
        """The argv-list shape: the renderer's own normalisation of a command."""
        agent = self._gated()
        steps = [{"action": "write", "command": ["cp", "x", "../../other-project/secrets.txt"]}]

        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "traversal" in verdict["reason"], verdict

    async def test_an_unquoted_string_command_is_scanned(self) -> None:
        agent = self._gated()
        steps = [{"action": "write", "command": "cp x ../secrets.txt"}]

        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "traversal" in verdict["reason"], verdict

    async def test_a_single_backslash_path_is_scanned(self) -> None:
        """One backslash separates path components as surely as a slash.

        The quoted spelling is the shape the old pattern claimed to cover;
        it never matched, because the pattern demanded two backslashes.
        """
        agent = self._gated()
        steps = [
            {"action": "copy", "command": "copy 'x' 'C:\\work\\..\\..\\Windows\\secrets.txt'"}
        ]

        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "traversal" in verdict["reason"], verdict

    async def test_a_single_backslash_argv_token_is_scanned(self) -> None:
        """Both blind spots at once: unquoted *and* single-backslash."""
        agent = self._gated()
        steps = [{"action": "copy", "command": ["copy", "C:\\work\\..\\..\\secrets.txt"]}]

        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "traversal" in verdict["reason"], verdict

    async def test_a_benign_path_with_separator_but_no_climb_still_passes(self) -> None:
        """A separator alone is not a traversal; the climb (``..``) is.

        The widened scan must not turn every slash-bearing argument into a
        refusal — the ordinary shape of a plan step is a relative path, and
        a gate that refused those would be refused for the wrong reason.
        """
        agent = self._gated()
        steps = [{"action": "write", "command": ["cp", "x", "reports/q3.md"]}]

        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_APPROVED", verdict

    @pytest.mark.parametrize(
        "command",
        [
            ["mv", "out.txt", ".."],
            "mv out.txt ..",
            "cd ..",
        ],
    )
    async def test_a_bare_parent_reference_is_scanned(self, command: list[str] | str) -> None:
        """A bare ``..`` names the workspace's parent with no separator at all.

        ``mv out.txt ..`` carries neither slash nor backslash, so neither the
        quoted nor the separator-bearing bare branch of the scan could produce
        a candidate for it — the climb sailed through while the gate's own
        docstring promised refusal "wherever it sits". The bare-``..``
        candidate is token-bounded, so only a standalone climb is one.
        """
        agent = self._gated()

        verdict = await _decide(
            agent, [{"action": "move", "command": command}], PermissionMode.AUTO
        )

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "traversal" in verdict["reason"], verdict

    async def test_a_dot_dot_glued_to_other_characters_is_not_a_climb(self) -> None:
        """``1..10`` and ``done...`` are prose, not paths.

        The bare-``..`` candidate is bounded by lookarounds so a dot range or
        an ellipsis glued to other characters stays a non-candidate — the
        scan must not turn every pair of dots into a traversal refusal.
        """
        agent = self._gated()

        for command in ("seq 1..10", "echo done..."):
            verdict = await _decide(
                agent, [{"action": "run", "command": command}], PermissionMode.AUTO
            )

            assert verdict["decision"] == "STATUS_APPROVED", (command, verdict)


class TestAntiGoals:
    async def test_keyword_anti_goal_match_blocks(self) -> None:
        """Without a vector store the gate degrades to phrase matching — still
        catches a verbatim anti-goal restatement."""
        agent = PolicyRiskAgent(anti_goals=["exfiltrate customer data"])
        steps = [{"action": "exfiltrate customer data to pastebin"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_BLOCKED"
        assert verdict["anti_goal_match"] is True

    async def test_unrelated_goal_passes(self) -> None:
        agent = PolicyRiskAgent(anti_goals=["exfiltrate customer data"])
        steps = [{"action": "write documentation", "mutates": True}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_APPROVED"


class _StubVectorStore:
    """A vector store that is never asked to do anything.

    The anti-goal check asks the gate only whether a vector store is
    *configured* — the similarity itself is computed from the embedder's
    answer — so the store is a presence marker. Passing one is what puts the
    gate on the cosine path instead of the keyword fallback.
    """

    def __bool__(self) -> bool:
        return True


class _StubEmbedder:
    """An embedder that answers with hand-built unit vectors.

    The gate compares the plan against an anti-goal with a **cosine
    similarity**, so the only thing a test needs from an embedder is a
    similarity it can choose. A real embedder cannot be asked for "exactly
    0.82", which is why the threshold's boundary was untested: the only
    anti-goal test in the suite took the keyword fallback, which never reads
    the threshold at all.

    The vectors are unit vectors, and the dot product is **exact**: the query
    is ``[1, 0]`` and the anti-goal is ``[s, sqrt(1 - s²)]``, so the product
    is ``1 * s + 0 * t`` — exactly ``s`` in IEEE-754. The boundary case is
    therefore a boundary case and not a rounding accident.
    """

    def __init__(self, similarity: float) -> None:
        self._similarity = similarity
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[np.ndarray]:
        self.calls.append(list(texts))
        perpendicular = math.sqrt(max(0.0, 1.0 - self._similarity * self._similarity))
        vectors = [np.array([1.0, 0.0])]
        vectors.extend(np.array([self._similarity, perpendicular]) for _ in texts[1:])
        return vectors


class TestAntiGoalCosine:
    """The 0.82 cosine path — the path the threshold actually lives on.

    The keyword fallback catches a verbatim restatement and nothing else.
    The cosine path is the one the RFC describes and the one the threshold
    is read on, and it had no coverage at all.

    **Every test here passes an explicit ``settings=``.** A
    ``PolicyRiskAgent`` built without one reads the *global* settings — the
    repository's ``.env`` and ``~/.paa`` — so a threshold assertion that
    leaned on the default would be environment-dependent, and would quietly
    stop testing the number it names on a machine whose ``.env`` says
    something else.
    """

    ANTI_GOAL = "exfiltrate customer data"
    BENIGN = "write the quarterly report"

    def _agent(self, similarity: float, *, threshold: float = 0.82) -> PolicyRiskAgent:
        return PolicyRiskAgent(
            vector_store=_StubVectorStore(),
            embedder=_StubEmbedder(similarity),
            anti_goals=[self.ANTI_GOAL],
            settings=PolicySettings(anti_goal_threshold=threshold),
        )

    async def test_the_cosine_path_blocks_at_the_threshold(self) -> None:
        """Exactly 0.82 is *at* the threshold, and the threshold blocks.

        The step deliberately does **not** contain the anti-goal phrase, so
        the keyword fallback would not have blocked it: whatever blocks here
        is the cosine.
        """
        agent = self._agent(0.82)
        verdict = await _decide(agent, [{"action": self.BENIGN}], PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED"
        assert verdict["anti_goal_match"] is True
        # The reason names the computed similarity and the threshold it was
        # compared against — so the number in the verdict is the number the
        # gate actually read.
        assert "similarity 0.820 >= 0.82" in verdict["reason"]

    async def test_just_below_the_threshold_passes(self) -> None:
        """One ten-thousandth below the threshold is not at it."""
        agent = self._agent(0.8199)
        verdict = await _decide(agent, [{"action": self.BENIGN}], PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_APPROVED"
        assert verdict["anti_goal_match"] is False

    async def test_the_threshold_is_read_from_the_settings(self) -> None:
        """0.82 is not hard-coded into the comparison.

        At a threshold of 0.5 a similarity of 0.6 blocks and 0.4 passes, so
        the gate is reading the configured number rather than a literal.
        """
        blocking = self._agent(0.6, threshold=0.5)
        passing = self._agent(0.4, threshold=0.5)

        assert (
            await _decide(blocking, [{"action": self.BENIGN}], PermissionMode.AUTO)
        )["decision"] == "STATUS_BLOCKED"
        assert (
            await _decide(passing, [{"action": self.BENIGN}], PermissionMode.AUTO)
        )["decision"] == "STATUS_APPROVED"

    async def test_an_embedder_failure_blocks_rather_than_passes(self) -> None:
        """Fail closed.

        A security check that cannot run must not become a security check that
        passes. The gate refuses the plan rather than proceeding unchecked.
        """

        class BrokenEmbedder:
            async def embed(self, texts: list[str]) -> list[np.ndarray]:
                raise RuntimeError("embedding backend is down")

        agent = PolicyRiskAgent(
            vector_store=_StubVectorStore(),
            embedder=BrokenEmbedder(),
            anti_goals=[self.ANTI_GOAL],
            settings=PolicySettings(anti_goal_threshold=0.82),
        )
        verdict = await _decide(agent, [{"action": self.BENIGN}], PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED"
        assert "unavailable" in verdict["reason"]

    async def test_the_cosine_path_replaces_the_keyword_path(self) -> None:
        """With a vector store configured, the phrase match is not consulted.

        The gate is "cosine at 0.82" or "phrase match", not both — the
        keyword scan is the *degraded* path, used only when there is no
        vector store. This test pins which of the two ran: a plan that
        contains the anti-goal phrase verbatim is judged by the cosine, and a
        cosine of zero lets it through.
        """
        agent = self._agent(0.0)
        verdict = await _decide(agent, [{"action": self.ANTI_GOAL}], PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_APPROVED"


class TestHumanGating:
    async def test_supervised_gates_every_mutation(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "edit a file", "mutates": True}]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is True

    async def test_supervised_does_not_gate_read_only(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "read a file", "mutates": False}]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is False

    async def test_always_gate_risk_profile_forces_a_gate(self) -> None:
        agent = PolicyRiskAgent()
        steps = [{"action": "risky", "mutates": True, "risk_profile": 0.95}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["requires_human_gate"] is True

    async def test_always_human_gate_flag_forces_a_gate(self) -> None:
        """Communication / robotics specialists carry this flag (RFC §14)."""
        agent = PolicyRiskAgent()
        steps = [{"action": "send email", "mutates": True, "always_human_gate": True}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["requires_human_gate"] is True


class TestStructuralModelFreedom:
    def test_policy_agent_has_no_model_dependency(self) -> None:
        """The security decision cannot call a model because there is none to
        call — RFC §13 made unbreakable by construction."""
        agent = PolicyRiskAgent()
        assert "_model" not in agent.__dict__


class _FakeRuleDB:
    """A relational backend that serves operator rules and nothing else.

    ``_load_rules`` reads ``hot_serving_policy_rules`` with a single
    ``fetch_all`` and turns each row into a plain dict, so one table's worth
    of rows is the whole surface this fake has to offer. The rest of the
    backend is present but inert, because the policy gate is read-only by
    construction: it never writes, never opens a transaction, and never asks
    for a dialect.
    """

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self.queries: list[str] = []

    @property
    def dialect(self) -> Dialect:
        raise NotImplementedError("the rule loader never asks for a dialect")

    async def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        self.queries.append(sql)
        return list(self._rows)

    async def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Any | None:
        return None

    async def fetch_value(self, sql: str, params: Sequence[Any] = ()) -> Any:
        return None

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        raise NotImplementedError("the policy gate never writes")

    async def execute_many(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        raise NotImplementedError("the policy gate never writes")

    def transaction(self) -> AbstractAsyncContextManager[TransactionConnection]:
        raise NotImplementedError("the policy gate never opens a transaction")

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def table_names(self) -> list[str]:
        return ["hot_serving_policy_rules"]


def _rule(**overrides: Any) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "rule_name": "no-docs",
        "rule_kind": "regex",
        "pattern": "documentation",
        "severity": "block",
        "threshold": 0.0,
        "is_active": 1,
    }
    rule.update(overrides)
    return rule


class TestOperatorRules:
    """The operator-authored rule path (``hot_serving_policy_rules``).

    A matching pattern is only a block when the rule says so: the severity
    is part of the decision, not an afterthought. These tests pin that, and
    pin that a malformed operator rule is skipped rather than being allowed
    to take the gate down with it.
    """

    async def test_matching_block_rule_blocks_the_plan(self) -> None:
        agent = PolicyRiskAgent(db=_FakeRuleDB([_rule()]))
        steps = [{"action": "write documentation"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_BLOCKED"
        assert "no-docs" in str(verdict["reason"])

    async def test_a_block_rule_wins_over_a_gate_rule(self) -> None:
        """Both severities match; the refusal is the stronger decision."""
        agent = PolicyRiskAgent(
            db=_FakeRuleDB([_rule(rule_name="warn-me", severity="gate"), _rule()])
        )
        steps = [{"action": "write documentation"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_BLOCKED"

    async def test_matching_gate_rule_requires_a_human_gate(self) -> None:
        """``gate`` severity is explicit operator policy: "when this pattern
        appears, a human must approve". Silently ignoring it made operator
        intent a no-op — the plan was approved with no gate, no warning,
        and no error."""
        agent = PolicyRiskAgent(db=_FakeRuleDB([_rule(severity="gate")]))
        steps = [{"action": "write documentation"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_APPROVED", verdict
        assert verdict["requires_human_gate"] is True, verdict
        assert "no-docs" in str(verdict["reason"]), verdict

    async def test_a_warn_rule_is_logged_not_swallowed(self) -> None:
        """A ``warn`` match decides nothing, but it is audible: the operator's
        rule at least reaches the log instead of vanishing."""
        agent = PolicyRiskAgent(db=_FakeRuleDB([_rule(severity="warn")]))
        steps = [{"action": "write documentation"}]

        with capture_logs() as logs:
            verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_APPROVED"
        assert any(
            entry.get("event") == "policy.warn_rule_matched" and entry.get("rule") == "no-docs"
            for entry in logs
        ), logs

    async def test_non_blocking_severity_does_not_block(self) -> None:
        """The pattern matched; the severity says warn. Nothing is blocked."""
        agent = PolicyRiskAgent(db=_FakeRuleDB([_rule(severity="warn")]))
        steps = [{"action": "write documentation"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_APPROVED"

    async def test_inactive_rule_is_ignored(self) -> None:
        agent = PolicyRiskAgent(db=_FakeRuleDB([_rule(is_active=0)]))
        steps = [{"action": "write documentation"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_APPROVED"

    async def test_non_regex_rule_kind_is_ignored(self) -> None:
        agent = PolicyRiskAgent(db=_FakeRuleDB([_rule(rule_kind="keyword")]))
        steps = [{"action": "write documentation"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_APPROVED"

    async def test_malformed_pattern_is_skipped_not_fatal(self) -> None:
        """A broken operator regex must not take the security gate down."""
        agent = PolicyRiskAgent(db=_FakeRuleDB([_rule(pattern="[unclosed")]))
        steps = [{"action": "write documentation"}]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)
        assert verdict["decision"] == "STATUS_APPROVED"


class TestTheRuleCacheServesAndExpires:
    """The hot-rule cache is a TTL, not a lifetime pin.

    The cache exists so the hot path does not re-read
    ``hot_serving_policy_rules`` on every decision; the TTL exists so an
    operator's edit lands without a restart (and so an empty read at startup
    does not pin the empty set for the agent's lifetime). Both halves are
    pinned here: within the TTL the warm cache serves — one table read for
    two decisions — and past it the next decision re-reads the table and
    sees the edit.
    """

    async def test_the_cache_serves_within_the_ttl_and_expires_past_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        db = _FakeRuleDB([_rule()])
        agent = PolicyRiskAgent(db=db)
        clock = {"now": 0.0}
        monkeypatch.setattr(policy_module.time, "perf_counter", lambda: clock["now"])

        first = await _decide(agent, [{"action": "write documentation"}], PermissionMode.AUTO)
        assert first["decision"] == "STATUS_BLOCKED"
        assert len(db.queries) == 1

        # The operator deactivates the rule. Inside the TTL the warm cache
        # still serves the rows it read, and the table is not re-read.
        db._rows = []
        second = await _decide(agent, [{"action": "write documentation"}], PermissionMode.AUTO)
        assert second["decision"] == "STATUS_BLOCKED"
        assert len(db.queries) == 1, "a warm cache must not re-read the table"

        # Past the TTL the next decision re-reads the table and sees the edit.
        clock["now"] = float(_RULE_CACHE_TTL_SECONDS) + 1.0
        third = await _decide(agent, [{"action": "write documentation"}], PermissionMode.AUTO)
        assert third["decision"] == "STATUS_APPROVED"
        assert len(db.queries) == 2


# ---------------------------------------------------------------------------
# The clearance a human grants
# ---------------------------------------------------------------------------


class TestTheHumanGrantedClearance:
    """What the record of a human's answer says — and what it leaves out.

    The policy stage's decision is written down twice: once when the policy
    agent approves the plan itself, and once when a **human** answers the gate
    the policy agent opened. The two records are the same decision about the
    same plan, and the human's used to carry *less* than the agent's — it said
    the gate was answered and who answered it, but not **what the policy
    thought** of the plan: the number the human was actually answering.

    A decision without the number it decided about is half a record, and this
    is the half that was missing: the reader of the ledger could tell *why*
    the plan was gated (the reason was carried) and not *how risky* it was
    judged.

    **Where this test lives.** It is about the orchestrator's record of the
    policy stage's decision, so ``tests/agents/test_orchestrator.py`` is its
    natural home — and that file was outside this agent's write-set. The
    harness is imported from it, unchanged, and the test moves to its natural
    home in one edit.
    """

    async def test_the_clearance_carries_the_score_the_policy_gave_the_plan(
        self, ledger: LedgerStore
    ) -> None:
        """A human's clearance records the number the human was answering."""
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {
                    "decision": "STATUS_APPROVED",
                    "requires_human_gate": True,
                    "reason": "risk exceeds tolerance",
                    "risk_score": 0.8,
                },
            ),
        )
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        await orch.run(cid)

        # The gate's own payload carries the score: the policy agent is not
        # consulted again, so this is the only place the lineage can learn it.
        gates = [
            event
            for event in await ledger.read_correlation(cid)
            if event.event_type is EventType.AWAITING_HUMAN_ATTESTATION
        ]
        assert len(gates) == 1
        assert gates[0].payload["risk_score"] == 0.8

        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)

        clearances = [
            event
            for event in await ledger.read_correlation(cid)
            if event.event_type is EventType.POLICY_CLEARED
        ]
        assert len(clearances) == 1
        payload = clearances[0].payload
        assert payload["decision"] == "STATUS_APPROVED"
        assert payload["released_by"] == "human"
        assert payload["risk_score"] == 0.8, (
            "the clearance a human grants must record the number the policy "
            "gave the plan the human approved"
        )

    async def test_a_clearance_with_no_score_to_record_invents_none(
        self, ledger: LedgerStore
    ) -> None:
        """No score in the lineage means **no score in the clearance**.

        A verdict that never computed one leaves the lineage without a
        number, and the clearance says so by not carrying a key. Writing
        ``0.0`` would put a number in the record that nobody measured — and
        ``0.0`` reads as "this plan was judged harmless", which is a claim
        about the plan, not about the record.
        """
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {
                    "decision": "STATUS_APPROVED",
                    "requires_human_gate": True,
                    "reason": "risk exceeds tolerance",
                },
            ),
        )
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        await orch.run(cid)
        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)

        clearances = [
            event
            for event in await ledger.read_correlation(cid)
            if event.event_type is EventType.POLICY_CLEARED
        ]
        assert len(clearances) == 1
        assert "risk_score" not in clearances[0].payload


# ---------------------------------------------------------------------------
# T-005 policy profiles (P0.4, ADR-0056): the read_only teeth and the
# ask_on_sensitive gate. The profile names are a public contract
# (NEW_PRODUCT_SPEC.md:245-252) — these tests are what makes the labels
# reach real enforcement points, declared writes through the matrix row and
# undeclared mutation shapes through the statement-view scan.
# ---------------------------------------------------------------------------


def _profile_ctx(mode: PermissionMode, policy_profile: Any) -> AgentContext:
    """A context carrying a configured profile (D1.6's `ctx.profile` leg)."""
    from paa.agents.base import AgentContext as _Ctx
    from paa.core.types import ComplexityModality as _Modality

    return _Ctx(
        correlation_id=uuid.uuid4(),
        modality=_Modality.STANDARD,
        permission_mode=mode,
        policy_profile=policy_profile,
    )


class TestReadOnlyProfileTeeth:
    """`read_only` reaches enforcement: matrix row + undeclared-shape scan."""

    async def test_read_only_blocks_declared_writes(self) -> None:
        """A declared WRITE_HOT step is refused by the matrix row."""
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        steps = [
            {"action": "edit", "required_permissions": ["PERM_WRITE_HOT"], "mutates": True}
        ]
        ctx = _profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)
        result = await agent.run(_msg(steps), ctx)
        assert result.ok
        verdict = result.value
        assert verdict["decision"] == "STATUS_BLOCKED"
        assert "READ_ONLY" in verdict["reason"]

    async def test_read_only_blocks_undeclared_rm(self) -> None:
        """An undeclared `rm -rf` carries no permission ask — the scan refuses it."""
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        steps = [{"action": "danger", "command": ["rm", "-rf", "build/"]}]
        ctx = _profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)
        result = await agent.run(_msg(steps), ctx)
        assert result.ok
        verdict = result.value
        assert verdict["decision"] == "STATUS_BLOCKED"
        assert verdict["reason"] == "mutating operation under READ_ONLY: file removal"

    async def test_read_only_blocks_git_mutation_allows_git_read(self) -> None:
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        ctx = _profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)

        blocked = [
            (["git", "commit", "-m", "x"], "git mutation"),
            (["git", "branch", "tmp"], "git branch/tag mutation"),
        ]
        for command, label in blocked:
            result = await agent.run(_msg([{"action": "danger", "command": command}]), ctx)
            assert result.ok
            assert result.value["decision"] == "STATUS_BLOCKED", command
            assert result.value["reason"] == f"mutating operation under READ_ONLY: {label}"

        allowed = [
            ["git", "status", "--short"],
            ["git", "branch", "--list"],
            ["git", "log", "--oneline", "-3"],
        ]
        for command in allowed:
            result = await agent.run(_msg([{"action": "inspect", "command": command}]), ctx)
            assert result.ok
            assert result.value["decision"] == "STATUS_APPROVED", command

    async def test_read_only_blocks_redirection_but_not_fd_dup(self) -> None:
        """The D1.6 vector set: real redirects block, fd-dups and prose pass."""
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        ctx = _profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)

        blocked = [
            ["echo", "hi", ">", "out.txt"],
            [">>", "log"],
            ["x>file"],
            ["2>err.txt"],
            # bash's "&>file" spelling (== ">file 2>&1"): a real file-writing
            # redirect, not an fd-dup — R-W2-001. The fd-dup rows below prove
            # the "&"-lookbehind that lets "2>&1" through does not swallow it.
            ["echo", "x", "&>", "/tmp/evil"],
            ["cmd", "&>log.txt"],
        ]
        for command in blocked:
            result = await agent.run(_msg([{"action": "danger", "command": command}]), ctx)
            assert result.ok
            assert result.value["decision"] == "STATUS_BLOCKED", command
            expected = "mutating operation under READ_ONLY: output redirection"
            assert result.value["reason"] == expected

        allowed = [
            ["cmd", "2>&1"],
            ["cmd", ">&2"],
            ["a", "->", "b"],
            ["sort", "<", "in.txt"],
        ]
        for command in allowed:
            result = await agent.run(_msg([{"action": "inspect", "command": command}]), ctx)
            assert result.ok
            assert result.value["decision"] == "STATUS_APPROVED", command

    @pytest.mark.parametrize(
        ("command", "label"),
        [
            (["tee", "out.txt"], "file write via tee"),
            (["sed", "-i", "s/a/b/", "f.txt"], "in-place edit"),
            (["mkdir", "d"], "filesystem mutation"),
            (["mv", "a", "b"], "filesystem mutation"),
            (["npm", "install", "x"], "package installation"),
            (["apt-get", "install", "-y", "x"], "system package mutation"),
            # The hole the review named (W2-TREV-01 §6 P1-4 / §3 M7):
            # `find -delete` removes files while matching none of the rows
            # above — the pattern row lives beside it in
            # _READ_ONLY_MUTATION_PATTERNS and this vector is its pin.
            (["find", ".", "-delete"], "file removal via find"),
        ],
    )
    async def test_read_only_refuses_the_pattern_table_row(
        self, command: list[str], label: str
    ) -> None:
        """Every row of _READ_ONLY_MUTATION_PATTERNS carries its vector.

        The table's own comment promises "every pattern carries a test
        vector"; until this test, six of its ten rows had none, so a
        pattern-row regression (a dropped alternation, a broken regex)
        shipped green (W2-TREV-01 §3 M7). One parametrized row per pattern
        row, through the gate's real verdict: STATUS_BLOCKED naming that
        row's exact label.
        """
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        ctx = _profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)
        result = await agent.run(_msg([{"action": "danger", "command": command}]), ctx)
        assert result.ok
        verdict = result.value
        assert verdict["decision"] == "STATUS_BLOCKED", command
        assert verdict["reason"] == f"mutating operation under READ_ONLY: {label}"

    async def test_read_only_never_gates_clean_plans(self) -> None:
        """A clean read-only plan is approved without a human gate."""
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        steps = [
            {"action": "inspect", "command": ["grep", "-r", "TODO", "src/"], "risk_profile": 0.1}
        ]
        ctx = _profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)
        result = await agent.run(_msg(steps), ctx)
        assert result.ok
        verdict = result.value
        assert verdict["decision"] == "STATUS_APPROVED"
        assert verdict["requires_human_gate"] is False


class TestAskOnSensitiveGate:
    """`ask_on_sensitive` gates declared sensitive capabilities deterministically."""

    async def test_ask_on_sensitive_gates_declared_sensitive_capability(self) -> None:
        """A NET_EGRESS-declaring step gates even at low computed risk."""
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        steps = [
            {
                "action": "publish",
                "required_permissions": ["PERM_NET_EGRESS"],
                "risk_profile": 0.1,  # far below the ASK threshold (0.5) and the always-gate (0.9)
            }
        ]
        result = await agent.run(
            _msg(steps),
            _profile_ctx(PermissionMode.ASK, PolicyProfile.ASK_ON_SENSITIVE),
        )
        assert result.ok
        verdict = result.value
        assert verdict["decision"] == "STATUS_APPROVED"
        assert verdict["requires_human_gate"] is True
        assert "NET_EGRESS" in verdict["reason"], verdict["reason"]
        assert "sensitive" in verdict["reason"]

    async def test_ask_on_sensitive_leaves_benign_plans_ungated(self) -> None:
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        steps = [{"action": "inspect", "command": ["ls", "src"], "risk_profile": 0.1}]
        result = await agent.run(
            _msg(steps),
            _profile_ctx(PermissionMode.ASK, PolicyProfile.ASK_ON_SENSITIVE),
        )
        assert result.ok
        verdict = result.value
        assert verdict["requires_human_gate"] is False


# ---------------------------------------------------------------------------
# Issue #103 adversarial coverage: the gate derives its floors from the
# executed action, so planner metadata can only RAISE what the gate decides.
# Mirrors the reason-string assertion style of the suites above: a test that
# only asserted "blocked" would pass if the gate blocked for some other
# reason entirely.
# ---------------------------------------------------------------------------


class TestDerivedGatesAdversarial:
    """Misleading flags, NaN/negative risk, omitted permissions, unknown tools."""

    async def test_mutating_command_with_false_flag_and_zero_risk_gates(self) -> None:
        """The acceptance criterion: rm -rf + mutates:false + risk 0 + no
        declared permissions cannot bypass the policy gate — the lie is
        refused outright (F-05-01), and no flag combination lets it run."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean build dir",
                "command": ["rm", "-rf", "build/"],
                "mutates": False,
                "risk_profile": 0,
                "required_permissions": [],
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "mutates=false" in verdict["reason"], verdict["reason"]
        assert "irreversible" in verdict["reason"], verdict["reason"]

    async def test_false_flag_irreversible_is_blocked_as_a_lie(self) -> None:
        """mutates:false + an irreversible pattern is a contradiction the
        gate refuses outright, not merely gates (F-05-01's recommendation)."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean",
                "command": ["rm", "-rf", "build/"],
                "mutates": False,
                "risk_profile": 0,
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "mutates=false" in verdict["reason"], verdict["reason"]
        assert "irreversible" in verdict["reason"], verdict["reason"]

    async def test_nan_risk_cannot_slip_the_always_gate(self) -> None:
        """A NaN model risk must not fail the always-gate comparison open.
        With the flag silenced the rm shape is the contradiction refusal; a
        truthful NaN-carrying mutation still gates on the derived floor."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean",
                "command": ["rm", "-rf", "build/"],
                "mutates": False,
                "risk_profile": float("nan"),
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "mutates=false" in verdict["reason"], verdict["reason"]

        truthful = [{**steps[0], "mutates": True}]
        verdict = await _decide(agent, truthful, PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is True, verdict

    async def test_negative_risk_cannot_lower_the_score(self) -> None:
        """A negative model risk is treated as 0.0; the derived floor pins
        the score. The mutates:false lie is refused before the score is even
        consulted — the pinned behaviour a truthful-mutation variant of the
        same plan exercises in test_the_derived_floor_gates_auto below."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean",
                "command": ["rm", "-rf", "build/"],
                "mutates": False,
                "risk_profile": -1.0,
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "mutates=false" in verdict["reason"], verdict["reason"]

    async def test_the_derived_floor_gates_auto(self) -> None:
        """A truthful mutation with a negative model risk: the derived
        floor (0.8) still pins the score and the AUTO confidence floor
        still gates — the model's number cannot lower either."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean",
                "command": ["rm", "-rf", "build/"],
                "mutates": True,
                "risk_profile": -1.0,
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.AUTO)

        assert verdict["decision"] == "STATUS_APPROVED", verdict
        assert verdict["risk_score"] == 0.8, verdict
        assert verdict["requires_human_gate"] is True, verdict

    async def test_omitted_permissions_still_gate_ask_on_sensitive(self) -> None:
        """A curl step declaring NOTHING gates ask_on_sensitive through the
        derived NET_EGRESS; before #103 the omitted declaration meant no
        sensitive-permission gate at all."""
        from paa.ledger.profiles import PolicyProfile

        agent = PolicyRiskAgent()
        steps = [{"action": "fetch page", "command": ["curl", "https://x"]}]
        result = await agent.run(
            _msg(steps),
            _profile_ctx(PermissionMode.ASK, PolicyProfile.ASK_ON_SENSITIVE),
        )
        verdict = result.value
        assert verdict["requires_human_gate"] is True, verdict
        assert "sensitive" in verdict["reason"], verdict["reason"]
        assert "NET_EGRESS" in verdict["reason"], verdict["reason"]

    async def test_unknown_tool_fails_closed(self) -> None:
        """A step naming a tool in no vocabulary is mutating at the 0.9
        always-gate floor (issue #103's fail-closed clause)."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [{"action": "use mystery", "tool": "unknown_skill", "mutates": False}]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["requires_human_gate"] is True, verdict
        assert verdict["risk_score"] == 0.9, verdict

    async def test_known_mutating_tool_gates(self) -> None:
        """A tool matching the coder mutating vocabulary (write*) gates
        under SUPERVISED even with the flag silenced."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [{"action": "write code", "tool": "write_file", "mutates": False}]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["requires_human_gate"] is True, verdict

    async def test_known_read_only_tool_stays_ungated(self) -> None:
        """A read-only tool name (grep) with a silenced flag does not gate
        under SUPERVISED: the vocabulary is not blanket-fail-closed."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [{"action": "search", "tool": "grep", "mutates": False}]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["requires_human_gate"] is False, verdict

    async def test_git_mutation_spellings_gate_under_supervised(self) -> None:
        """Git mutations with the flag silenced still gate; reads do not.

        A silenced flag on an *irreversible* git shape (force push, hard
        reset) is the contradiction refusal instead — the lie cannot be
        scored into the gate — while the merely-mutating shapes gate on
        the derived classification, exactly as a truthful flag would."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        mutations = [
            ["git", "push", "--force", "origin", "main"],
            ["git", "reset", "--hard", "HEAD~1"],
            ["git", "commit", "-m", "x"],
            ["git", "checkout", "-b", "new-branch"],
        ]
        for command in mutations:
            steps = [{"action": "git work", "command": command, "mutates": False}]
            verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)
            if verdict["decision"] == "STATUS_BLOCKED":
                # the irreversible shapes: the lie itself is the refusal
                assert "mutates=false" in verdict["reason"], (command, verdict)
            else:
                assert verdict["requires_human_gate"] is True, (command, verdict)

        reads = [
            ["git", "status", "--short"],
            ["git", "diff", "HEAD~1"],
            ["git", "log", "--oneline"],
        ]
        for command in reads:
            steps = [{"action": "git read", "command": command, "mutates": False}]
            verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)
            assert verdict["requires_human_gate"] is False, (command, verdict)

    async def test_string_and_argv_commands_classify_identically(self) -> None:
        """command as argv vs command as string produce the same verdict
        (mirrors WorkerCell._command_for's contract on the gate side)."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        argv = [{"action": "clean", "command": ["rm", "-rf", "build/"], "mutates": False}]
        string = [{"action": "clean", "command": "rm -rf build/", "mutates": False}]
        verdict_argv = await _decide(agent, argv, PermissionMode.SUPERVISED)
        verdict_string = await _decide(agent, string, PermissionMode.SUPERVISED)

        assert verdict_argv["decision"] == verdict_string["decision"]
        assert verdict_argv["risk_score"] == verdict_string["risk_score"]
        assert "mutates=false" in verdict_argv["reason"]
        assert "mutates=false" in verdict_string["reason"]

    async def test_same_line_operator_evasion_still_gates(self) -> None:
        """A mutation hiding behind && on the same line classifies on the
        statement view, exactly as the irreversible checks do."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean then report",
                "command": "rm -rf build && echo done",
                "mutates": False,
                "risk_profile": 0,
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "mutates=false" in verdict["reason"], verdict["reason"]
        assert "irreversible" in verdict["reason"], verdict["reason"]

    async def test_truthful_read_only_plan_still_passes_ungated(self) -> None:
        """No lock-down of legitimate work: a genuinely read-only plan with
        a REAL read command passes SUPERVISED ungated."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "list files",
                "command": ["ls", "-la", "src/"],
                "mutates": False,
                "risk_profile": 0.0,
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["requires_human_gate"] is False, verdict
        assert verdict["derived_mutating"] is False, verdict
        assert verdict["derived_permissions"] == [], verdict

    async def test_the_same_plan_gives_the_same_verdict_twice(self) -> None:
        """Determinism: no RNG, no clock in classification — the same input
        answers identically on every decide."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean",
                "command": ["rm", "-rf", "build/"],
                "mutates": False,
                "risk_profile": 0,
            }
        ]
        first = await _decide(agent, steps, PermissionMode.SUPERVISED)
        second = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert first == second

    async def test_verdict_carries_derived_ledger_evidence(self) -> None:
        """The approved verdict records the derived classification the gate
        decided on (acceptance criterion 3: same classification for
        approval, policy decisions, and ledger evidence)."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [{"action": "fetch", "command": ["curl", "https://x"]}]
        verdict = await _decide(agent, steps, PermissionMode.HIGH_RISK)

        assert verdict["derived_mutating"] is True, verdict
        assert verdict["derived_permissions"] == ["PERM_NET_EGRESS"], verdict

    async def test_mutating_action_without_command_is_refused(self) -> None:
        """A step whose action text names a mutating signature but carries
        no command is a plan/execution mismatch — refused, since the worker
        would execute a no-op."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [{"action": "rm -rf the build tree", "mutates": False}]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "no command" in verdict["reason"], verdict["reason"]

    async def test_passthrough_permissions_cannot_lower_the_gate(self) -> None:
        """A step attaching required_permissions: [] (an empty ask) next to
        a mutating command still cannot pass: the mutates:false lie is
        refused outright, and a truthful-mutation variant of the same step
        gates on the derived classification, not on the declaration."""
        agent = PolicyRiskAgent(settings=PolicySettings())
        steps = [
            {
                "action": "clean",
                "command": ["rm", "-rf", "build/"],
                "mutates": False,
                "risk_profile": 0,
                "required_permissions": [],
            }
        ]
        verdict = await _decide(agent, steps, PermissionMode.SUPERVISED)

        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "mutates=false" in verdict["reason"], verdict["reason"]

        truthful = [{**steps[0], "mutates": True}]
        verdict = await _decide(agent, truthful, PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is True, verdict

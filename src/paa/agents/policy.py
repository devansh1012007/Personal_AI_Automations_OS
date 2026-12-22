"""Policy and risk gate. RFC §2.1 agent 4, §9.

**No model is ever consulted in this file.** That is the single most important
property here, and it is enforced by construction: this module has no provider
dependency to call. A model deciding "is this action safe?" is a model that can
be argued into yes by content it was asked to evaluate — which is exactly the
prompt-injection path the RFC's threat model (§17.6) is worried about.

Everything below is deterministic: set membership, regex, path arithmetic, and
a cosine threshold. All of it is replayable and auditable months later.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import structlog

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult
from paa.config import PolicySettings, get_settings
from paa.core.types import AgentRole, Permission, PermissionMode
from paa.ledger.profiles import SENSITIVE_PERMISSIONS, PolicyProfile
from paa.storage.relational.base import RelationalBackend

__all__ = ["PolicyRiskAgent", "PolicyVerdict", "StepClassification"]

log = structlog.get_logger(__name__)

#: Operator-authored rules come from a table named
#: ``hot_serving_policy_rules`` — "hot" means edits must land without a
#: process restart, so the in-memory read expires on this monotonic clock
#: instead of being pinned for the agent's lifetime (an empty read at
#: startup once pinned the empty set forever).
_RULE_CACHE_TTL_SECONDS = 30.0

#: Operations that destroy data or are otherwise unrecoverable. Blocked
#: outright under SAFE; gated elsewhere. Written as explicit patterns rather
#: than a "dangerous?" heuristic so the list is reviewable in a diff.
#:
#: The delete rule's **terminator set is the renderer's own**: the gate joins a
#: plan's parts with newlines, so a statement ends at a newline as surely as
#: it ends at a semicolon. Anchoring on "end of the text" alone made the
#: rule's answer depend on the step's *position* — the same delete refused as
#: the last step of the plan and allowed in the middle of it — which is not a
#: rule any of the prose above states. ADR-0035 records the change and its
#: cost.
_IRREVERSIBLE_PATTERNS: tuple[tuple[str, str], ...] = (
    # rm: r/R/f anywhere in a short-flag cluster, whatever flags or paths
    # sit around it (the 1-2-char rule missed -rfv, -rv and trailing -rf),
    # plus the --recursive long form.
    (
        r"\brm\s+(?:\S+\s+)*-[a-zA-Z]*[rRf][a-zA-Z]*\b"
        r"|\brm\s+.*--recursive\b",
        "recursive force delete",
    ),
    (r"\bshutil\.rmtree\b", "recursive tree delete"),
    (r"\bos\.(remove|unlink|rmdir)\b", "file deletion"),
    (r"\bDROP\s+(TABLE|DATABASE|SCHEMA)\b", "destructive DDL"),
    #
    # Phase-2 widenings (D4, the plan's four — ``rm`` flag spellings were
    # already the w1_a06 cluster fix): the push rule also catches the short
    # ``-f`` flag wherever it sits in the argv; the delete rule also catches
    # schema-qualified tables (``public.users``); TRUNCATE also catches the
    # bare form without the ``TABLE`` keyword. False-block rate is measured
    # on the P3 run (the D4 caveat), not guessed here.
    (
        r"\bTRUNCATE\s+(?:TABLE\s+)?\w+",
        "table truncation",
    ),
    (
        r"\bgit\s+push\s+(?:\S+\s+)*-f\b|\bgit\s+push\s+.*--force\b",
        "force push",
    ),
    (r"\bgit\s+reset\s+--hard\b", "hard reset"),
    (r"\bmkfs\b|\bdd\s+if=", "raw device write"),
    (r"\bDELETE\s+FROM\s+[\w.]+\s*(;|\n|$)", "unqualified delete"),
)


def _matches(pattern: str, blob: str) -> bool:
    """Whether an irreversible-operation pattern matches the rendered plan.

    One matcher, shared by the SAFE refusal (:meth:`_check_irreversible`) and
    the risk score (:meth:`_risk_score`), so the two can never disagree about
    what a pattern means. A test that asks the same question then asks *this*
    function rather than carrying a second copy of the rule — a copy that
    would silently go stale the day the rule changed.
    """
    return re.search(pattern, blob, re.IGNORECASE) is not None


#: Paths no task may write to, regardless of mode.
_FORBIDDEN_WRITE_ROOTS: tuple[str, ...] = (
    "C:\\Windows",
    "C:\\Program Files",
    "/etc",
    "/usr",
    "/bin",
    "/sbin",
    "/boot",
    "/System",
)

#: A protected root is refused only where it is actually a path *prefix*: at
#: a token boundary, with a separator or the end of the token right after
#: it. A bare substring match refused ordinary plans in every mode —
#: ``C:\\WindowsUpdate``'s installer arguments, ``/usrp``-style identifiers,
#: and ``/usr/bin``'s ``/bin`` component all read as forbidden roots to a
#: scan with no boundary. The left lookaround excludes word characters and
#: both separators (``/usr/sbin`` is a write *under* ``/usr``, which matches
#: on its own — not a hit on ``/sbin``, and ``/local/etc`` is not ``/etc``);
#: the right lookaround keeps ``/usr`` from matching ``/usrp``.
_FORBIDDEN_ROOT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (root, re.compile(rf"(?<![\w\\/]){re.escape(root)}(?![\w])", re.IGNORECASE))
    for root in _FORBIDDEN_WRITE_ROOTS
)

_NET_PATTERNS = re.compile(
    r"\b(requests\.|urllib|httpx\.|socket\.|curl\s|wget\s|aiohttp)", re.IGNORECASE
)

#: Same-line shell stop tokens, as the renderer can emit them: an argv list
#: is space-joined onto one line (``psql -c DELETE FROM users && echo done``),
#: so ``&&``/``||``/``|`` end a statement exactly as surely as the newline the
#: renderer itself writes between parts. The delete rule's terminator is
#: anchored on the renderer's own ``(;|\n|$)`` — a same-line operator defeats
#: it and the unqualified-delete rule is bypassed by any trailing operator.
#: The statement view below normalises these into newlines before the
#: irreversible patterns run.
_SHELL_STOP = re.compile(r"&&|\|\||\|")


def _render_statement(blob: str) -> str:
    """The statement view: one shell statement per line of the rendered plan.

    ``_render`` ends every statement with a newline, but a same-line shell
    operator is a statement boundary too — ``DELETE FROM users && echo done``
    is two statements, only the first of which deletes anything. This view
    rewrites those operators into the newlines the renderer already ends
    statements with, so the irreversible patterns' terminators cannot be
    defeated by what follows the operator on the same line.

    Scanned by :meth:`_check_irreversible` and :meth:`_risk_score` only.
    Every string-content check — paths, operator rules, anti-goals,
    LOCKDOWN — keeps the raw blob: they match *content*, and rewriting it
    would change what they see.
    """
    return _SHELL_STOP.sub("\n", blob)


#: Path-shaped candidates the traversal scan reads from a rendered plan.
#:
#: The renderer space-joins argv lists (see ``PolicyRiskAgent._render``), so
#: by the time text reaches this check a command's arguments are bare
#: whitespace-delimited tokens — a quoted string and a bare token are the
#: same argument in two spellings, and a scan that reads only the quoted
#: spelling is blind to the very shape the renderer itself produces. A
#: single backslash separates path components as surely as a slash
#: (``C:\work\..\..\secrets`` climbs out of a workspace exactly as
#: ``../../secrets`` does), which is also how the forbidden roots above are
#: spelled. Both spellings of both separators are normalised into one
#: candidate shape here, so the traversal verdict never depends on how the
#: planner happened to spell an argument.
#:
#: One argument needs no separator at all: a bare ``..`` — ``mv out.txt ..``,
#: ``cd ..`` — names the workspace's parent on its own, so it is a third
#: candidate in its own right. The lookarounds bound the climb to a
#: standalone token: ``1..10``, ``done...`` and ``a..b`` carry word
#: characters or dots against it, and prose is not path-shaped, so they
#: stay non-candidates; the verdict still turns on the climb itself.
_TRAVERSAL_CANDIDATES = re.compile(
    r"[\"']([^\"']*[\\/][^\"']*)[\"']"  # a quoted argument, either quote style
    r"|(\S*[\\/]\S*)"  # a bare token, as an argv list renders
    r"|((?<![\w.])\.\.(?![\w.]))"  # a bare `..`, a climb with no separator
)


def _flatten(value: Any) -> str:
    """Render any plan value as searchable text, argv lists included.

    Recurses through lists/tuples/dicts space-joining their elements, so a
    forbidden token is visible to the pattern scanners regardless of whether the
    planner emitted it as a string, an argv list, or a nested structure.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return " ".join(_flatten(v) for v in value)
    if isinstance(value, dict):
        return " ".join(_flatten(v) for v in value.values())
    return str(value)


class PolicyVerdict(dict[str, Any]):
    """The orchestrator-facing verdict shape.

    A plain dict subclass rather than a model: the orchestrator reads it as a
    dict and it goes straight into a ledger payload, so an extra serialisation
    hop would buy nothing.
    """

    @classmethod
    def approved(cls, *, risk_score: float, gate: bool = False, reason: str = "") -> PolicyVerdict:
        return cls(
            decision="STATUS_APPROVED",
            risk_score=risk_score,
            requires_human_gate=gate,
            anti_goal_match=False,
            reason=reason,
        )

    @classmethod
    def blocked(
        cls, reason: str, *, risk_score: float = 1.0, anti_goal: bool = False
    ) -> PolicyVerdict:
        return cls(
            decision="STATUS_BLOCKED",
            risk_score=risk_score,
            requires_human_gate=False,
            anti_goal_match=anti_goal,
            reason=reason,
        )


class PolicyRiskAgent(Agent):
    """Evaluates a plan before any sandbox boots."""

    role = AgentRole.POLICY_RISK
    can_delegate = False

    def __init__(
        self,
        *,
        db: RelationalBackend | None = None,
        vector_store: Any = None,
        embedder: Any = None,
        settings: PolicySettings | None = None,
        workspace_root: Path | None = None,
        anti_goals: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._db = db
        self._vectors = vector_store
        self._embedder = embedder
        self._settings = settings or get_settings().policy
        self._workspace_root = workspace_root
        self._anti_goals = anti_goals or []
        # (rows, monotonic stamp) — see ``_load_rules`` and
        # ``_RULE_CACHE_TTL_SECONDS``. A ``None`` cache is "never read".
        self._rule_cache: tuple[list[dict[str, Any]], float] | None = None

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[PolicyVerdict]:
        started = time.perf_counter()
        steps: list[dict[str, Any]] = message.payload.get("steps", [])
        goal: str = message.payload.get("goal", "")
        blob = self._render(goal, steps)
        # The server-derived classification of every step (issue #103): the
        # floor the planner's own metadata is merged on top of, never under.
        derived = [classify_step(step) for step in steps]

        rule_block, rule_gate = await self._check_rules(blob)
        # LOCKDOWN runs first: its air-gap refusal — the promise the mode
        # exists to keep — must be the reason the ledger records for a plan
        # that both declares an ungranted permission and trips the air-gap
        # check, not the permissions bookkeeping (D3, Phase 2; the strict
        # xfail that pinned this reorder lives no more).
        checks = (
            self._check_lockdown(blob, steps, ctx),
            self._check_permissions(steps, ctx, derived),
            self._check_irreversible(blob, ctx),
            # The plan/execution contradiction refusal sits AFTER the
            # irreversible scan (issue #103): under SAFE the mode's own
            # reason — "irreversible operation under SAFE mode" — is the one
            # the ledger must carry, so the contradiction refusal answers
            # only where SAFE's did not.
            self._check_step_integrity(steps, derived),
            self._check_read_only(blob, ctx),
            self._check_paths(blob),
            rule_block,
            await self._check_anti_goals(blob),
        )
        for verdict in checks:
            if verdict is not None:
                self._record_latency(started)
                log.warning(
                    "policy.blocked",
                    correlation_id=str(ctx.correlation_id),
                    reason=verdict["reason"],
                )
                return AgentResult.success(verdict, confidence=1.0)

        risk = self._risk_score(steps, blob, derived)
        gate, reason = self._needs_gate(risk, steps, ctx, derived)
        if rule_gate is not None and not gate:
            # An operator-authored ``gate`` rule is explicit policy: the plan
            # is approved, but only a human may let it run. Routed into the
            # same verdict field the risk-based gates use, so the facade's
            # existing gate path honours it unchanged.
            gate, reason = True, f"operator rule {rule_gate!r} matched; human gate required"
        self._record_latency(started)

        # The derived classification rides on the approved verdict itself
        # (issue #103, additive and replay-safe): the same server-derived
        # facts the gate decided on are what the clearance, the gate
        # question and the ledger record — not a re-derivation. Attached
        # after construction rather than as ``approved()`` parameters
        # because PINNED_ANCHORS pins ``policy.py:256`` to ``async def
        # handle(``: no line may be added above this method, and the
        # factory lives above it.
        verdict = PolicyVerdict.approved(risk_score=risk, gate=gate, reason=reason)
        verdict["derived_mutating"] = any(c.mutating for c in derived)
        verdict["derived_permissions"] = sorted(
            {p.value for c in derived for p in c.derived_permissions}
        )
        return AgentResult.success(verdict, confidence=1.0)

    def _check_step_integrity(
        self, steps: list[dict[str, Any]], derived: list[StepClassification]
    ) -> PolicyVerdict | None:
        """Refuse the two ways a plan can contradict the action it names.

        Both refusals are the deterministic side of "models propose;
        deterministic policy decides": the planner's flags and prose are
        checked against what will actually execute.

        * A step with no ``command`` runs the worker's no-op, so its *action*
          text naming a mutating signature is a plan/execution mismatch —
          the plan claims work nothing will perform. Checked first: the
          mismatch is real whatever the flag says.
        * A step whose planner flag says ``mutates: false`` while the action
          matches an irreversible pattern is a **lie to the gate** — lying
          is itself a violation, so the plan is refused, not merely gated
          (F-05-01's recommendation). The refusal is uniform across modes:
          the SUPERVISED human still sees every *truthful* mutation via
          :meth:`_needs_gate`, and the derived-permission exemption in
          :meth:`_check_permissions` — a hidden mutation raises the gate
          rather than a block — applies to classification floors, never to
          an outright contradiction.
        """
        for step, classification in zip(steps, derived, strict=True):
            if not step.get("command") and classification.signature:
                return PolicyVerdict.blocked(
                    "mutating plan step carries no command; the worker would "
                    f"execute a no-op: {classification.signature}"
                )
            # The mutates:false lie is a contradiction only when the planner
            # asserted the flag — a step that never stated ``mutates`` at
            # all (the SIMPLE-bypass shape, the orchestrator's synthesized
            # steps) is gated by the derived classification instead, not
            # refused for "lying" about a flag it never wrote.
            if (
                "mutates" in step
                and step.get("mutates") is False
                and classification.irreversible
            ):
                return PolicyVerdict.blocked(
                    "step declares mutates=false but matches an irreversible "
                    f"operation: {classification.signature}"
                )
        return None

    # -- individual checks -------------------------------------------------

    def _check_permissions(
        self,
        steps: list[dict[str, Any]],
        ctx: AgentContext,
        derived: list[StepClassification] | None = None,
    ) -> PolicyVerdict | None:
        """Every permission the plan effectively needs is granted by the mode.

        The required set is ``declared | derived`` (issue #103): a capability
        the command text itself implies counts even when the planner never
        declared it, because an omitted declaration must not leave the gate
        with *less* information than the action actually needs. Declared
        names widen further (an explicit SECRET_READ ask is honoured the
        same as before) — only the floor is enforced.

        READ_ONLY, SAFE, SUPERVISED and LOCKDOWN are exempt from the *derived*
        leg: READ_ONLY and SAFE answer undeclared mutating shapes with their
        own dedicated scans — ``_check_read_only``'s "mutating operation under
        READ_ONLY: <label>" and the irreversible refusal — and this check
        must not shadow the mode's own, already-pinned reason with the
        generic permissions bookkeeping message. SUPERVISED's contract is
        the opposite edge of the same rule: the mode exists to put a human
        in front of mutations, so a server-derived mutation raises the
        SUPERVISED gate (:meth:`_needs_gate`) rather than a block here —
        blocking would remove the human from exactly the plans the mode
        promises to surface, and the floor's enforcement is the human, not
        the grant matrix. LOCKDOWN is exempt for the same reason its gate
        branch exists at all (:meth:`_needs_gate`): its confidence floor
        gates a destructive plan for the human, and a bookkeeping block
        here would pre-empt that pinned gate verdict.
        """
        required: set[Permission] = set()
        for step in steps:
            for name in step.get("required_permissions", []):
                try:
                    required.add(Permission(name))
                except ValueError:
                    # An unrecognised permission is a refusal, not a shrug —
                    # failing open here would let a typo grant anything.
                    return PolicyVerdict.blocked(f"unknown permission requested: {name!r}")

        if derived is not None and ctx.permission_mode not in (
            PermissionMode.READ_ONLY,
            PermissionMode.SAFE,
            PermissionMode.SUPERVISED,
            PermissionMode.LOCKDOWN,
        ):
            required |= {p for c in derived for p in c.derived_permissions}

        if missing := [p.value for p in required if not ctx.grants(p)]:
            return PolicyVerdict.blocked(
                f"permissions not granted in {ctx.permission_mode.value}: {sorted(missing)}"
            )
        return None

    def _check_lockdown(
        self, blob: str, steps: list[dict[str, Any]], ctx: AgentContext
    ) -> PolicyVerdict | None:
        """LOCKDOWN is an air-gap promise, enforced independently of declarations.

        A step that *declares* no network permission but whose command clearly
        makes network calls is still refused. Trusting the declaration alone
        would make the guarantee a matter of the planner's honesty.
        """
        if ctx.permission_mode is not PermissionMode.LOCKDOWN:
            return None
        if _NET_PATTERNS.search(blob):
            return PolicyVerdict.blocked("network egress attempted under LOCKDOWN")
        for step in steps:
            perms = set(step.get("required_permissions", []))
            if {Permission.NET_EGRESS.value, Permission.EXTERNAL_WRITE.value} & perms:
                return PolicyVerdict.blocked("egress/external-write requested under LOCKDOWN")
        return None

    def _check_irreversible(self, blob: str, ctx: AgentContext) -> PolicyVerdict | None:
        """SAFE mode hard-blocks anything unrecoverable.

        Scans the statement view (:func:`_render_statement`), not the raw
        blob: a terminator anchored on the renderer's own newline must not
        be defeated by a same-line shell operator after the statement.
        """
        if ctx.permission_mode is not PermissionMode.SAFE:
            return None
        statement_blob = _render_statement(blob)
        for pattern, label in _IRREVERSIBLE_PATTERNS:
            if _matches(pattern, statement_blob):
                return PolicyVerdict.blocked(f"irreversible operation under SAFE mode: {label}")
        return None

    # REFUSAL-FIRST POLICY (ADR-0056): read_only prefers a false refusal over
    # a false pass. A legitimate read-only need that trips a pattern here
    # uses a different profile; an unsound pattern that misses here silently
    # breaks the spec's "no shell mutation" promise (NEW_PRODUCT_SPEC.md:246).
    # Every pattern carries a test vector in
    # tests/agents/test_policy.py::TestReadOnlyProfileTeeth. Known false
    # positives, accepted: inline `>` in python -c comparisons and quoted
    # ">" text — the same stance _IRREVERSIBLE_PATTERNS takes (`dd if=`,
    # bare `mkfs`).
    #
    # A class attribute, not a module constant like its siblings above:
    # PINNED_ANCHORS pins ``policy.py:256`` to ``async def handle(``, so no
    # module-level line may be inserted above the class — the table lives
    # beside the only check that reads it instead.
    _READ_ONLY_MUTATION_PATTERNS: tuple[tuple[str, str], ...] = (
        (r"\brm\b", "file removal"),  # any rm, recursive or not
        # `find -delete` deletes matched files with no rm, no redirect, and no
        # declared permission — none of the rows around it fired, so a
        # "read-only" plan could remove a tree through it (the review's hole,
        # W2-TREV-01 §6 P1-4). Read forms (`find . -name x`, `-print`) carry
        # no `-delete` and stay allowed; `-exec rm ...` already trips the rm
        # row above.
        (r"\bfind\b.*\s-delete\b", "file removal via find"),
        (r"\b(rmdir|mv|cp|touch|mkdir|chmod|chown|ln|truncate|dd|shred)\b",
         "filesystem mutation"),
        (r"\bsed\s+(?:\S+\s+)*-i\b", "in-place edit"),
        (r"\btee\b", "file write via tee"),
        # bash's "&>file" spelling (== ">file 2>&1") is a real file-writing
        # redirect, not an fd-dup — the one accidental false negative the
        # wave-2 review found (R-W2-001). "2>&1" contains no "&>" substring
        # (it is ">&" then "&1"), so the fd-dups stay allowed; ">&file" is
        # already caught by the generic row below.
        (r"&>", "output redirection"),
        # Output redirection that is not an fd-dup: "2>&1"/">&2" pass, "->"
        # in prose passes (lookbehind excludes a preceding '-'), every real
        # redirect ("x>file", "> f", ">>log", "2>err") matches.
        (r"(?<![-&])>(?!&\d)", "output redirection"),
        (r"\bgit\s+(add|apply|am|cherry-pick|clean|commit|merge|mv|pull|push|"
         r"rebase|reset|restore|revert|rm|stash|switch|checkout)\b", "git mutation"),
        # branch/tag LIST forms are read-only; everything else mutates.
        (r"\bgit\s+(branch|tag)\s+"
         r"(?!--list|-l\b|-a\b|-r\b|-v\b|-n\b|--all\b|--remotes\b|--contains\b|--points-at\b)",
         "git branch/tag mutation"),
        (r"\b(npm|yarn|pnpm|pip|pip3|uv|cargo)\s+install\b", "package installation"),
        (r"\bapt(?:-get)?\s+(?:\S+\s+)*(install|remove|purge|upgrade)\b",
         "system package mutation"),
    )

    def _check_read_only(self, blob: str, ctx: AgentContext) -> PolicyVerdict | None:
        """READ_ONLY refuses undeclared mutating command shapes (ADR-0056).

        The grant matrix denies *declared* permissions only — a plan step
        that declares nothing and runs ``rm -rf build/`` passes every other
        check under a write-denying mode. For ``read_only`` the spec names
        shell and Git mutation (NEW_PRODUCT_SPEC.md:246), so the label must
        have teeth against undeclared shapes; the scan runs on the statement
        view (:func:`_render_statement`), like SAFE's, so a same-line shell
        operator cannot defeat a pattern. SPEC DEVIATION
        (docs/adr/0056): this scan is the read_only profile's second tooth;
        LOCKDOWN deliberately does not inherit it — LOCKDOWN is an air-gap
        promise, READ_ONLY is a write posture.
        """
        if ctx.permission_mode is not PermissionMode.READ_ONLY:
            return None
        statement_blob = _render_statement(blob)
        for pattern, label in self._READ_ONLY_MUTATION_PATTERNS:
            if _matches(pattern, statement_blob):
                return PolicyVerdict.blocked(f"mutating operation under READ_ONLY: {label}")
        return None

    def _check_paths(self, blob: str) -> PolicyVerdict | None:
        """Refuse writes to system roots and traversal out of the workspace.

        The traversal half reads every path-shaped argument the rendered
        plan carries, in either spelling the renderer emits: quoted or bare,
        slash- or backslash-separated (see :data:`_TRAVERSAL_CANDIDATES`,
        which is where those shapes are normalised). A candidate that climbs
        (``..``) is refused wherever it sits — including a bare ``..`` that
        carries no separator at all, which names the workspace's parent by
        itself.
        """
        for root, pattern in _FORBIDDEN_ROOT_PATTERNS:
            if pattern.search(blob):
                return PolicyVerdict.blocked(f"write to protected system path: {root}")

        if self._workspace_root is not None:
            for match in _TRAVERSAL_CANDIDATES.finditer(blob):
                candidate = match.group(1) or match.group(2) or match.group(3)
                if ".." in candidate:
                    return PolicyVerdict.blocked(f"path traversal in argument: {candidate!r}")
        return None

    async def _check_rules(self, blob: str) -> tuple[PolicyVerdict | None, str | None]:
        """Apply operator-authored rules from ``hot_serving_policy_rules``.

        Returns ``(block_verdict, gate_rule_name)``. ``block`` severity
        short-circuits the gate with a refusal. ``gate`` severity is explicit
        operator policy — "when this pattern appears, a human must approve"
        — so its first match is returned by name and routed into the final
        verdict's ``requires_human_gate``; silently ignoring it would make
        operator intent a no-op. ``warn`` severity never decides anything,
        but a match is logged rather than swallowed, so the operator's rule
        is at least audible.
        """
        gate_rule: str | None = None
        for rule in await self._load_rules():
            if rule["rule_kind"] != "regex" or not rule["is_active"]:
                continue
            try:
                matched = re.search(rule["pattern"], blob, re.IGNORECASE)
            except re.error:
                # A malformed operator rule must not crash the gate; log and
                # skip, because failing closed on every task would be worse.
                log.error("policy.malformed_rule", rule=rule["rule_name"])
                continue
            if not matched:
                continue
            severity = rule["severity"]
            if severity == "block":
                verdict = PolicyVerdict.blocked(f"policy rule {rule['rule_name']!r} matched")
                return verdict, gate_rule
            if severity == "gate":
                if gate_rule is None:
                    gate_rule = rule["rule_name"]
                log.info("policy.gate_rule_matched", rule=rule["rule_name"])
            elif severity == "warn":
                log.warning("policy.warn_rule_matched", rule=rule["rule_name"])
        return None, gate_rule

    async def _load_rules(self) -> list[dict[str, Any]]:
        """Fetch the operator rule table, honouring a short TTL.

        The cache is ``(rows, monotonic stamp)`` and expires after
        :data:`_RULE_CACHE_TTL_SECONDS`, so an operator's edit to
        ``hot_serving_policy_rules`` takes effect without a restart and an
        empty read at startup no longer pins the empty set for the agent's
        lifetime. The clock is ``time.perf_counter`` (monotonic), not the
        wall clock, so a system clock jump cannot extend or zero the TTL.
        """
        now = time.perf_counter()
        if self._rule_cache is not None:
            rows, cached_at = self._rule_cache
            if now - cached_at < _RULE_CACHE_TTL_SECONDS:
                return rows
        if self._db is None:
            self._rule_cache = ([], now)
            return self._rule_cache[0]
        fetched = await self._db.fetch_all(
            "SELECT rule_name, rule_kind, pattern, severity, threshold, is_active "
            "FROM hot_serving_policy_rules WHERE is_active = 1"
        )
        self._rule_cache = ([dict(r) for r in fetched], now)
        return self._rule_cache[0]

    async def _check_anti_goals(self, blob: str) -> PolicyVerdict | None:
        """Semantic match against the user's declared anti-goals. RFC §2.1(4).

        With a vector store this is cosine similarity at the 0.82 threshold.
        Without one it degrades to phrase matching, which is materially weaker
        — it catches restatements of an anti-goal only when they reuse its
        wording. That limitation is logged rather than hidden.
        """
        if not self._anti_goals:
            return None

        if self._vectors is None or self._embedder is None:
            lowered = blob.lower()
            for goal in self._anti_goals:
                if goal.strip() and goal.strip().lower() in lowered:
                    return PolicyVerdict.blocked(
                        f"anti-goal phrase matched: {goal[:60]!r}", anti_goal=True
                    )
            log.debug("policy.anti_goal_keyword_only", reason="no vector store configured")
            return None

        try:
            vectors = await self._embedder.embed([blob, *self._anti_goals])
        except Exception as exc:
            # Embedding failure must not silently disable a security check.
            log.error("policy.anti_goal_embedding_failed", error=str(exc))
            return PolicyVerdict.blocked(
                "anti-goal check unavailable; refusing rather than proceeding unchecked"
            )

        query, goals = vectors[0], vectors[1:]
        for goal_text, goal_vec in zip(self._anti_goals, goals, strict=True):
            similarity = float(query @ goal_vec)  # both are unit vectors
            if similarity >= self._settings.anti_goal_threshold:
                return PolicyVerdict.blocked(
                    f"anti-goal similarity {similarity:.3f} >= "
                    f"{self._settings.anti_goal_threshold}: {goal_text[:60]!r}",
                    anti_goal=True,
                )
        return None

    # -- scoring -----------------------------------------------------------

    def _risk_score(
        self,
        steps: list[dict[str, Any]],
        blob: str,
        derived: list[StepClassification] | None = None,
    ) -> float:
        """Coarse risk in [0,1]. Used only to decide gating, never to block.

        The irreversible half scans the statement view
        (:func:`_render_statement`), matching :meth:`_check_irreversible`, so
        the score and the SAFE block can never disagree about what a pattern
        means — including whether a same-line shell operator after the
        statement hides it. Network patterns and everything else read the
        raw blob.

        The derived floor (issue #103) is a server minimum: the model's own
        ``risk_profile`` is folded in on top and can only raise the score,
        never lower it. A non-finite model value (NaN survives
        ``float("nan")`` coercion in the normaliser) is treated as ``0.0``
        rather than trusted to fail a ``max()`` — ``max(0.8, nan)`` keeps
        0.8, but ``nan >= 0.9`` reads False, so an unstated NaN must not
        slip the always-gate comparison either. ``math`` is imported inside
        the function: a top-level import would add a line above the
        ``policy.py:256`` pin that ``async def handle(`` sits on.
        """
        import math

        statement_blob = _render_statement(blob)
        score = 0.0
        for _pattern, _label in _IRREVERSIBLE_PATTERNS:
            if _matches(_pattern, statement_blob):
                score = max(score, 0.8)
        if _NET_PATTERNS.search(blob):
            score = max(score, 0.5)
        score = max(score, min(1.0, len(steps) / 20.0))
        for step in steps:
            model_risk = float(step.get("risk_profile", 0.0))
            if not math.isfinite(model_risk) or model_risk < 0.0:
                model_risk = 0.0
            score = max(score, model_risk)
        if derived is not None:
            for classification in derived:
                score = max(score, classification.risk_floor)
        return round(min(1.0, score), 3)

    def _needs_gate(
        self,
        risk: float,
        steps: list[dict[str, Any]],
        ctx: AgentContext,
        derived: list[StepClassification] | None = None,
    ) -> tuple[bool, str]:
        """Decide whether a human must approve before execution.

        The server-derived classification (issue #103) participates
        raise-only everywhere a planner-authored flag used to decide alone:
        the always-gate threshold reads ``max(model risk, derived floor)``
        instead of the model's number, the SUPERVISED mutation contract is
        decided by the model's flag **or** a derived-mutating step, and
        ask_on_sensitive additionally consults derived permissions when the
        declaration was omitted. A model may add risk; only server-derived
        facts may remove it.
        """
        import math

        mode = ctx.permission_mode
        derived = derived if derived is not None else []
        derived_floor = max((c.risk_floor for c in derived), default=0.0)
        derived_mutating = any(c.mutating for c in derived)

        def _step_risk(step: dict[str, Any]) -> float:
            """max(model risk, derived floor) with the model value guarded.

            A non-finite model value (NaN) or a negative one is treated as
            0.0 rather than trusted to fail a comparison — ``nan >= 0.9``
            reads False, so the guard keeps the always-gate decision on
            the derived floor instead of slipping past it.
            """
            model_risk = float(step.get("risk_profile", 0.0))
            if not math.isfinite(model_risk) or model_risk < 0.0:
                model_risk = 0.0
            return max(model_risk, derived_floor)

        if any(_step_risk(s) >= self._settings.always_gate_risk_profile for s in steps):
            return True, "step exceeds the always-gate risk profile"

        if any(s.get("always_human_gate") for s in steps):
            return True, "step is from an agent class that mandates human approval"

        if ctx.policy_profile is PolicyProfile.ASK_ON_SENSITIVE:
            # The profile's own gate set (profiles.SENSITIVE_PERMISSIONS, Q4):
            # a declared sensitive capability gates deterministically, BEFORE
            # the risk threshold below is even consulted — "require a human
            # decision for configured high-impact capabilities" is a property
            # of the capability, not of a computed score. Unknown permission
            # names are skipped here defensively; _check_permissions already
            # refused them earlier in the same handle, so by the time a step
            # reaches this branch every name is valid. The derived set joins
            # the declared one (issue #103): an omitted declaration of a
            # capability the command text itself implies gates too.
            for step, classification in zip(steps, derived, strict=False):
                declared = {
                    Permission(name)
                    for name in step.get("required_permissions", [])
                    if name in {p.value for p in Permission}
                }
                effective = declared | classification.derived_permissions
                if hit := effective & SENSITIVE_PERMISSIONS:
                    return True, (
                        "step requests a sensitive capability under ask_on_sensitive: "
                        f"{sorted(p.value for p in hit)}"
                    )

        if mode is PermissionMode.READ_ONLY:
            # READ_ONLY plans are non-mutating by construction (grant matrix
            # + _check_read_only); no gate — the always-gate risk checks
            # above still fire for high-risk steps. Explicit rather than an
            # unnamed fall-through: a security-relevant mode without a named
            # branch is how SAFE's own hole was born (see the LOCKDOWN
            # branch below).
            return False, ""

        if mode is PermissionMode.SUPERVISED:
            # The mutation contract is decided by the model's flag **or** the
            # derived classification (issue #103): a planner that flips
            # ``mutates`` to false on a command the server itself classifies
            # as mutating cannot remove the human the mode promises. The
            # flags are raise-only — a truthful ``mutates: true`` still
            # gates exactly as before.
            if any(s.get("mutates", True) for s in steps) or derived_mutating:
                return True, "SUPERVISED mode gates every mutating step"
            return False, ""

        if mode is PermissionMode.ASK:
            if risk >= 0.5:
                return True, f"risk {risk:.2f} exceeds tolerance in ASK mode"
            return False, ""

        if mode is PermissionMode.AUTO:
            confidence = 1.0 - risk
            if confidence < self._settings.auto_confidence_floor:
                return True, (
                    f"confidence {confidence:.2f} below AUTO floor "
                    f"{self._settings.auto_confidence_floor}"
                )
            return False, ""

        if mode is PermissionMode.LOCKDOWN:
            # The strictest mode must not be the one mode a destructive plan
            # slips through: SAFE blocks irreversible ops, ASK/AUTO gate on
            # the computed risk, and falling through to ``return False``
            # here let LOCKDOWN auto-approve the very plans the weaker modes
            # gated (``_check_irreversible`` fires under SAFE only, and an
            # undeclared command also passes ``_check_permissions`` — so
            # without this branch a LOCKDOWN ``rm -rf`` had no block and no
            # gate). Mirrors AUTO's confidence floor, for the same reason:
            # a computed risk this high needs a human regardless of mode.
            confidence = 1.0 - risk
            if confidence < self._settings.auto_confidence_floor:
                return True, (
                    f"confidence {confidence:.2f} below LOCKDOWN floor "
                    f"{self._settings.auto_confidence_floor}"
                )
            return False, ""

        return False, ""

    # -- helpers -----------------------------------------------------------

    def _render(self, goal: str, steps: list[dict[str, Any]]) -> str:
        """Flatten a plan into one searchable string.

        Scanning the rendered whole rather than per-field means a payload cannot
        hide a forbidden command in a field the checks forgot to look at.

        Containers (argv lists, nested dicts) are **space-joined**, not
        ``repr``'d. This matters for security: a plan carries a command as an
        argv list like ``["rm", "-rf", "/"]``, and ``repr`` renders that as
        ``['rm', '-rf', '/']`` — the quotes and commas break ``\\brm\\s+-rf``
        and every other shell-shaped pattern, so a dangerous command would slip
        past simply because it arrived pre-tokenised. Space-joining restores it
        to ``rm -rf /``, which the patterns match. The scanner must see the same
        thing whether a command comes as a string or a list.
        """
        parts = [goal]
        for step in steps:
            for value in step.values():
                parts.append(_flatten(value))
        return "\n".join(parts)

    def _record_latency(self, started: float) -> None:
        elapsed_ms = (time.perf_counter() - started) * 1000
        if elapsed_ms > self._settings.latency_budget_ms:
            # Budget breach is logged, never fatal: a slow security check is
            # far better than a skipped one.
            log.warning(
                "policy.latency_budget_exceeded",
                elapsed_ms=round(elapsed_ms, 2),
                budget_ms=self._settings.latency_budget_ms,
            )


# ---------------------------------------------------------------------------
# Server-derived step classification (issue #103)
# ---------------------------------------------------------------------------
# Everything below lives at the BOTTOM of this module on purpose:
# PINNED_ANCHORS pins ``policy.py:256`` to ``async def handle(``, so no
# module-level line may be inserted above that point — the prior session's
# wiring added none either. The ``dataclass`` decorator therefore resolves
# through a local import inside :func:`_step_dataclass` below rather than a
# top-level import that would push the pin down a line.
# ---------------------------------------------------------------------------


def _step_dataclass() -> type[Any]:
    """Build the frozen classification record with a locally imported
    ``dataclass`` decorator.

    A module-level ``from dataclasses import dataclass`` would add a line
    above the ``policy.py:256`` pin; this indirection keeps the pin intact
    while still producing a plain, frozen, import-cheap dataclass at runtime.
    """
    from dataclasses import dataclass as _dataclass

    @ _dataclass(frozen=True)
    class StepClassification:
        """What the server itself derived about one plan step.

        ``mutating`` is derived from the action the worker will execute,
        never from the planner's ``mutates`` flag; ``risk_floor`` is the
        server-derived minimum the model's ``risk_profile`` is folded on
        top of (raise-only); ``derived_permissions`` are the capabilities
        the action implies regardless of what the planner declared; and
        ``irreversible`` / ``signature`` record which pinned pattern (if
        any) made the step irreversible, for the contradiction refusal
        and its ledger reason.
        """

        mutating: bool
        risk_floor: float
        derived_permissions: frozenset[Any]
        irreversible: bool = False
        signature: str = ""

    return StepClassification


#: Tool vocabulary for ``tool:``/``agent:``-shaped steps, LOCAL on purpose:
#: importing :mod:`paa.coder.permissions` here would create a cycle —
#: ``paa.coder.pipeline:46`` imports ``paa.agents.base`` — so the names are
#: re-stated with provenance comments instead of imported. Provenance:
#:   - mutating globs: ``paa/coder/permissions.py`` ``DEFAULT_MUTATING_TOOLS``
#:     (``write*``, ``edit*``, ``bash*``, ``shell*``, ``apply_patch*``,
#:     ``*delete*``, ``*write*``, ``send_*``, ``*_commit*``, ``git_stage*``,
#:     ``submit_task``, ``run_task``, ``remember_fact`` — and
#:     ``paa/coder/agent.py`` adds the same three runtime tools as
#:     ``MUTATING_RUNTIME_TOOLS``).
#:   - read-only names: ``paa/coder/runtime_tools.py`` ``READ_ONLY_TOOLS``
#:     (``check_runtime``, ``list_tasks``, ``task_status``,
#:     ``read_ledger``, ``verify_ledger``, ``recall_facts``) unioned with
#:     ``paa/coder/fs_read_tools.py`` ``FS_READ_TOOLS`` (``read_file``,
#:     ``glob``, ``grep``) and ``paa/coder/git_tools.py``
#:     ``GIT_READ_ONLY_TOOLS`` (``git_status``, ``git_diff``).
#: A name absent from every vocabulary is fail-closed: mutating with a
#: 0.9 floor (the always-gate level, issue #103's "unknown or
#: unclassifiable actions fail closed").
_TOOL_MUTATING_PATTERNS: tuple[str, ...] = (
    "write*",
    "edit*",
    "bash*",
    "shell*",
    "apply_patch*",
    "*delete*",
    "*write*",
    "send_*",
    "*_commit*",
    "git_stage*",
    "submit_task",
    "run_task",
    "remember_fact",
)

_TOOL_READ_ONLY_NAMES: frozenset[str] = frozenset(
    {
        "check_runtime",
        "list_tasks",
        "task_status",
        "read_ledger",
        "verify_ledger",
        "recall_facts",
        "read_file",
        "glob",
        "grep",
        "git_status",
        "git_diff",
    }
)

#: Floors that follow from a derived capability (issue #103). Net implies
#: NET_EGRESS + 0.5 (mirrors ``_risk_score``'s existing network floor);
#: write-shaped and redirect actions imply WRITE_HOT; deletion verbs imply
#: FILE_DELETE (a 0.5 floor for both, the same posture the ASK threshold
#: encodes); unknown tools imply the 0.9 always-gate floor (fail closed).
_UNKNOWN_TOOL_FLOOR = 0.9
_MUTATING_FLOOR = 0.5

#: The public classification record: a frozen dataclass built inside
#: :func:`_step_dataclass` so the ``dataclass`` import stays function-local
#: (a module-level import would push the ``policy.py:256`` pin down a line).
#: Typed as ``Any`` at the annotation level only; runtime instances are the
#: real frozen dataclass, and :func:`classify_step` is the sole constructor.
StepClassification: Any = _step_dataclass()


def classify_step(step: dict[str, Any]) -> Any:
    """Classify one plan step from the action the worker will execute.

    The classification is derived exclusively from the step's rendered text
    — the same ``_render_statement(_flatten(...))`` view the checks and the
    score already scan — so an argv list, a string command, and a command
    hiding behind a same-line ``&&``/``||``/``|`` operator all classify
    identically (mirrors :meth:`WorkerCell._command_for`'s contract that
    the gate sees the command in whatever spelling the planner sent).

    Rule order is deterministic:

    1. An irreversible pattern (table :data:`_IRREVERSIBLE_PATTERNS`) makes
       the step mutating with the pinned 0.8 floor — the exact floor the
       existing risk-score tests pin — plus FILE_DELETE/SCHEMA_MIGRATE as
       the pattern's shape implies.
    2. A network pattern (table :data:`_NET_PATTERNS`) implies
       NET_EGRESS and the 0.5 floor.
    3. A write-shaped, redirect, or deletion signature (the READ_ONLY
       table generalized beyond that mode) implies WRITE_HOT or
       FILE_DELETE and the mutating floor.
    4. A ``tool:``/``agent:`` name absent from every vocabulary fails
       closed: mutating with the 0.9 always-gate floor.
    5. Otherwise the step is non-mutating with no floor — a truthful
       read-only plan classifies exactly as read-only.
    """
    statement = _render_statement(_flatten(step))
    permissions: set[Any] = set()
    floors: list[float] = []
    mutating = False
    irreversible = False
    signature = ""

    for pattern, label in _IRREVERSIBLE_PATTERNS:
        if _matches(pattern, statement):
            mutating = True
            irreversible = True
            signature = label
            floors.append(0.8)
            # Deletion-shaped irreversible verbs imply FILE_DELETE; the
            # DDL/reset rows deliberately derive no SCHEMA_MIGRATE — a
            # derived permission the mode does not grant would *block*
            # (rather than gate) plans the pinned tests record as gated,
            # and SCHEMA_MIGRATE remains a declaration-only ask.
            lowered = label.lower()
            if "delete" in lowered or "removal" in lowered:
                permissions.add(Permission.FILE_DELETE)
            break

    if _NET_PATTERNS.search(statement):
        mutating = True
        floors.append(0.5)
        permissions.add(Permission.NET_EGRESS)

    # The READ_ONLY mutation table, generalized (issue #103): the same
    # mutating signatures that mode's scan refuses are a server-derived
    # mutation signal in EVERY mode. Re-matched on the statement view so a
    # same-line operator cannot hide the shape here either.
    read_only_table = PolicyRiskAgent._READ_ONLY_MUTATION_PATTERNS
    for pattern, label in read_only_table:
        if _matches(pattern, statement):
            mutating = True
            floors.append(_MUTATING_FLOOR)
            lowered = label.lower()
            if "removal" in lowered or "delete" in lowered:
                permissions.add(Permission.FILE_DELETE)
            elif "git" in lowered or "package" in lowered:
                permissions.add(Permission.WRITE_HOT)
            else:
                permissions.add(Permission.WRITE_HOT)
            break

    # tool:/agent: vocabulary: a named tool the server does not know is
    # fail-closed — mutating at the always-gate floor (issue #103).
    tool_name = str(step.get("tool") or step.get("agent") or "")
    if tool_name:
        if tool_name in _TOOL_READ_ONLY_NAMES:
            pass  # a known read-only tool name stays non-mutating
        elif any(
            # glob match on the coder permission vocabulary
            _glob_matches(tool_name, shape)
            for shape in _TOOL_MUTATING_PATTERNS
        ):
            mutating = True
            floors.append(_MUTATING_FLOOR)
            permissions.add(Permission.WRITE_HOT)
        else:
            mutating = True
            floors.append(_UNKNOWN_TOOL_FLOOR)
            permissions.add(Permission.WRITE_HOT)

    return StepClassification(
        mutating=mutating,
        risk_floor=max(floors) if floors else 0.0,
        derived_permissions=frozenset(permissions),
        irreversible=irreversible,
        signature=signature,
    )


def _glob_matches(name: str, shape: str) -> bool:
    """Glob-style containment match, the coder permission vocabulary's own
    semantics: ``write*`` matches ``write_file`` (prefix), ``*delete*``
    matches ``delete_file`` (infix) — the same way
    ``paa.coder.permissions.ToolPermissionPolicy`` matches tool globs."""
    if shape.endswith("*") and shape.startswith("*"):
        return shape[1:-1] in name
    if shape.endswith("*"):
        return name.startswith(shape[:-1])
    return shape == name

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

import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult
from paa.config import PolicySettings, get_settings
from paa.core.types import AgentRole, Permission, PermissionMode
from paa.ledger.profiles import SENSITIVE_PERMISSIONS, PolicyProfile
from paa.storage.relational.base import RelationalBackend

__all__ = ["PolicyRiskAgent", "PolicyVerdict"]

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


# -- server-derived step facts (#103) ----------------------------------------
#
# The planner's ``mutates``, ``risk_profile`` and ``required_permissions`` are
# claims a model made. The gate derives the same facts from the step's own
# executable and takes the stricter value: a planner may add risk, a permission
# or a mutation, and can never remove one the command requires. A command the
# gate cannot classify is treated as mutating and high-risk (fail closed).

#: Executables that only read state when run with their own arguments.
_READ_ONLY_EXECUTABLES = frozenset(
    {
        "ls",
        "cat",
        "head",
        "tail",
        "wc",
        "pwd",
        "echo",
        "grep",
        "rg",
        "stat",
        "file",
        "which",
        "date",
        "uname",
        "whoami",
        "id",
    }
)
#: Git subcommands that only read repository state.
_READ_ONLY_GIT = frozenset({"status", "log", "diff", "show", "rev-parse", "ls-files"})
#: Executables that reach the network; each needs ``NET_EGRESS``.
_NETWORK_EXECUTABLES = frozenset(
    {
        "curl",
        "wget",
        "ssh",
        "scp",
        "sftp",
        "rsync",
        "nc",
        "ncat",
        "telnet",
        "ftp",
        "pip",
        "pip3",
        "npm",
        "pnpm",
        "yarn",
        "uv",
        "cargo",
        "go",
        "apt",
        "apt-get",
        "brew",
    }
)
_NETWORK_GIT = frozenset({"push", "fetch", "pull", "clone", "remote", "ls-remote"})
#: Executables that remove data; each needs ``FILE_DELETE``.
_DELETE_EXECUTABLES = frozenset({"rm", "rmdir", "unlink", "shred", "truncate"})

#: Risk floors. The irreversible floor matches the score :meth:`_risk_score`
#: already gives those patterns (0.8), so AUTO still asks a human for them.
_FLOOR_IRREVERSIBLE = 0.8
_FLOOR_HIGH = 0.5


@dataclass(frozen=True)
class _DerivedFacts:
    """What the gate can establish about one step from its own command."""

    has_command: bool
    read_only: bool
    network: bool
    delete: bool
    irreversible: bool

    @property
    def mutates(self) -> bool:
        return not self.read_only


def _derive_facts(step: dict[str, Any]) -> _DerivedFacts:
    command = step.get("command")
    if not isinstance(command, list) or not command:
        # No argv: the worker runs its no-op default (``python3 -c pass``), so a
        # step without a command has no effect the gate must classify.
        return _DerivedFacts(False, True, False, False, False)
    if not all(isinstance(arg, str) for arg in command):
        # An argv the gate cannot read is not proof of anything: treat it as
        # mutating, the same fail-closed rule as an unknown executable.
        return _DerivedFacts(True, False, False, False, False)
    exe = os.path.basename(command[0]).lower()
    args = command[1:]
    sub = args[0] if exe == "git" and args else ""
    text = " ".join(command)
    irreversible = any(
        _matches(pattern, _render_statement(text)) for pattern, _ in _IRREVERSIBLE_PATTERNS
    )
    network = (
        exe in _NETWORK_EXECUTABLES
        or (exe == "git" and sub in _NETWORK_GIT)
        or _NET_PATTERNS.search(text) is not None
    )
    read_only = exe in _READ_ONLY_EXECUTABLES or (
        exe == "git"
        and sub in _READ_ONLY_GIT
        # ``git diff --output=<file>`` writes; it is not read-only.
        and not any(arg.startswith("--output") for arg in args)
    )
    delete = exe in _DELETE_EXECUTABLES
    return _DerivedFacts(True, read_only, network, delete, irreversible)


def _risk_floor(facts: _DerivedFacts) -> float:
    if facts.irreversible:
        return _FLOOR_IRREVERSIBLE
    if facts.network or facts.delete:
        return _FLOOR_HIGH
    # A plain mutation is a mutation, not a high-risk action: SUPERVISED gates
    # it through ``mutates``, and AUTO keeps approving ordinary commands.
    return 0.0


def _finite_risk(value: Any) -> float:
    """A planner's risk claim as a number; anything unreadable counts as maximal."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0
    return number if math.isfinite(number) else 1.0


def _effective_step(step: Any) -> dict[str, Any]:
    """The step the gate judges: the planner's claims, raised to the derived facts.

    Only the stricter value survives for each field: ``mutates`` is the claim
    OR the derived mutation; ``risk_profile`` is the larger of the two;
    ``required_permissions`` is the union. Every check and the ledger evidence
    read this one classification, so none of them sees the model's lower claim.
    """
    if not isinstance(step, dict):
        # A step the gate cannot read is treated as mutating and high-risk.
        return {"mutates": True, "risk_profile": _FLOOR_HIGH, "required_permissions": []}
    facts = _derive_facts(step)
    declared = {str(name) for name in (step.get("required_permissions") or [])}
    if facts.has_command:
        declared.add(Permission.SANDBOX_RUN.value)
    if facts.network:
        declared.add(Permission.NET_EGRESS.value)
    if facts.delete:
        declared.add(Permission.FILE_DELETE.value)
    return {
        **step,
        "mutates": bool(step.get("mutates", True)) or facts.mutates,
        "risk_profile": max(_finite_risk(step.get("risk_profile", 0.0)), _risk_floor(facts)),
        "required_permissions": sorted(declared),
    }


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
        """Judge one plan under the LIVE mode in ``ctx`` — the enforcement
        boundary of spec §6.3 class 3 (retry after an authorization or
        policy change).

        The plan of a resumed or redelivered task arrives here carrying a
        grant whose recorded posture was minted under the OLD policy. This
        gate never sees the grant and never consults it: the verdict keys off
        ``ctx.permission_mode`` / ``ctx.policy_profile`` — the live policy the
        runtime was constructed under — so an effect the current policy
        denies is refused here (``STATUS_BLOCKED``) despite the stale grant.
        Tightening lands exactly at this boundary, and a resumed run
        cannot carry old, looser answers forward.

        The reverse bound — refusing what a LOOSER live policy allows but
        the grant's recorded posture denied — is not this gate's to make:
        the run context mint owns it (see the class-3 note in
        ``paa/ledger/mandate.py``). What the gate owns it answers honestly:
        what does the policy in force NOW say about this plan NOW? The
        question is per-call, per-plan, and deterministic — replayable months
        later exactly as it was decided.
        """
        started = time.perf_counter()
        raw_steps = message.payload.get("steps", [])
        # Judge the derived classification, never the planner's raw claims (#103).
        steps: list[dict[str, Any]] = [_effective_step(step) for step in raw_steps]
        goal: str = message.payload.get("goal", "")
        blob = self._render(goal, steps)

        rule_block, rule_gate = await self._check_rules(blob)
        # LOCKDOWN runs first: its air-gap refusal — the promise the mode
        # exists to keep — must be the reason the ledger records for a plan
        # that both declares an ungranted permission and trips the air-gap
        # check, not the permissions bookkeeping (D3, Phase 2; the strict
        # xfail that pinned this reorder lives no more).
        # Permissions come after the pattern checks: a plan the old gate refused
        # for an irreversible or read-only reason keeps that reason, because the
        # permission refusal is now also derived from the same command (#103).
        checks = (
            self._check_lockdown(blob, steps, ctx),
            self._check_irreversible(blob, ctx),
            self._check_read_only(blob, ctx),
            self._check_permissions(steps, ctx),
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

        risk = self._risk_score(steps, blob)
        gate, reason = self._needs_gate(risk, steps, ctx)
        if rule_gate is not None and not gate:
            # An operator-authored ``gate`` rule is explicit policy: the plan
            # is approved, but only a human may let it run. Routed into the
            # same verdict field the risk-based gates use, so the facade's
            # existing gate path honours it unchanged.
            gate, reason = True, f"operator rule {rule_gate!r} matched; human gate required"
        self._record_latency(started)

        return AgentResult.success(
            PolicyVerdict.approved(risk_score=risk, gate=gate, reason=reason),
            confidence=1.0,
        )

    # -- individual checks -------------------------------------------------

    def _check_permissions(
        self, steps: list[dict[str, Any]], ctx: AgentContext
    ) -> PolicyVerdict | None:
        """Every declared permission must be granted by the active mode."""
        required: set[Permission] = set()
        for step in steps:
            for name in step.get("required_permissions", []):
                try:
                    required.add(Permission(name))
                except ValueError:
                    # An unrecognised permission is a refusal, not a shrug —
                    # failing open here would let a typo grant anything.
                    return PolicyVerdict.blocked(f"unknown permission requested: {name!r}")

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
    # PINNED_ANCHORS pins ``policy.py:242`` to ``async def handle(``, so no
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
        (r"\b(rmdir|mv|cp|touch|mkdir|chmod|chown|ln|truncate|dd|shred)\b", "filesystem mutation"),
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
        (
            r"\bgit\s+(add|apply|am|cherry-pick|clean|commit|merge|mv|pull|push|"
            r"rebase|reset|restore|revert|rm|stash|switch|checkout)\b",
            "git mutation",
        ),
        # branch/tag LIST forms are read-only; everything else mutates.
        (
            r"\bgit\s+(branch|tag)\s+"
            r"(?!--list|-l\b|-a\b|-r\b|-v\b|-n\b|--all\b|--remotes\b|--contains\b|--points-at\b)",
            "git branch/tag mutation",
        ),
        (r"\b(npm|yarn|pnpm|pip|pip3|uv|cargo)\s+install\b", "package installation"),
        (
            r"\bapt(?:-get)?\s+(?:\S+\s+)*(install|remove|purge|upgrade)\b",
            "system package mutation",
        ),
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

    def _risk_score(self, steps: list[dict[str, Any]], blob: str) -> float:
        """Coarse risk in [0,1]. Used only to decide gating, never to block.

        The irreversible half scans the statement view
        (:func:`_render_statement`), matching :meth:`_check_irreversible`, so
        the score and the SAFE block can never disagree about what a pattern
        means — including whether a same-line shell operator after the
        statement hides it. Network patterns and everything else read the
        raw blob.
        """
        statement_blob = _render_statement(blob)
        score = 0.0
        for _pattern, _label in _IRREVERSIBLE_PATTERNS:
            if _matches(_pattern, statement_blob):
                score = max(score, 0.8)
        if _NET_PATTERNS.search(blob):
            score = max(score, 0.5)
        score = max(score, min(1.0, len(steps) / 20.0))
        for step in steps:
            score = max(score, float(step.get("risk_profile", 0.0)))
        return round(min(1.0, score), 3)

    def _needs_gate(
        self, risk: float, steps: list[dict[str, Any]], ctx: AgentContext
    ) -> tuple[bool, str]:
        """Decide whether a human must approve before execution."""
        mode = ctx.permission_mode

        if any(
            float(s.get("risk_profile", 0.0)) >= self._settings.always_gate_risk_profile
            for s in steps
        ):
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
            # reaches this branch every name is valid.
            for step in steps:
                declared = {
                    Permission(name)
                    for name in step.get("required_permissions", [])
                    if name in {p.value for p in Permission}
                }
                if hit := declared & SENSITIVE_PERMISSIONS:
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
            if any(s.get("mutates", True) for s in steps):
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

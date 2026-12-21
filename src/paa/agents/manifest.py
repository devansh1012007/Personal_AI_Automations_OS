"""Subagent manifests and the registry that refuses dishonest rows (ADR-0059).

A subagent is a **registry row**, not a new runtime. A
:class:`SubagentManifest` says what a subagent may do — its capabilities,
its write scope, its limits — and *how honestly PAA will see it do that*:
the harness kind, the mediation mode, the evidence tier, the bypass paths.
Assignment is code (:mod:`paa.agents.dispatch`); registration is where the
lies stop.

Two rules the registry enforces, mirroring ADR-0059's decision text:

* a row whose ``harness_kind`` is external (``acp`` or ``command``) MUST
  carry a ``binding_id`` that exists in the thread harness registry
  (:mod:`paa.thread.harness`) — a registry that names a harness it cannot
  launch is a registry that lies about what it can run;
* a manifest may not claim an ``evidence_tier`` above its binding's
  ``evidence_tier_cap`` — refused with ``TIER_OVERCLAIM``. The tier a
  segment records is capped by what the binding can *prove* (ADR-0060), so
  a manifest claiming more than its harness is the same lie one layer up.

Expertise is earned, not labelled (ADR-0059 §3): every shipped row says
``expertise="labelled"`` until the routing eval (labelled subtasks,
deterministic assertions, 95% at Gate 2) and the outcome eval agree — a
capability a manifest lists is a claim, and the manifest says so.

Registration refusals raise; *dispatch* refusals are data the caller
journals (:mod:`paa.agents.dispatch`) and never raise into a negotiation.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from paa.core.errors import PaaError

__all__ = [
    "EXPERTISE_STATES",
    "EXTERNAL_HARNESS_KINDS",
    "HARNESS_KINDS",
    "TIER_OVERCLAIM",
    "UNKNOWN_BINDING",
    "SubagentManifest",
    "SubagentRegistry",
    "shipped_registry",
]

#: The harness kinds a manifest may declare. ``internal`` is PAA's own
#: agents; ``acp`` and ``command`` are the external kinds — work PAA does
#: not run itself, whose manifest must bind a thread-harness row.
HARNESS_KINDS: tuple[str, ...] = ("internal", "acp", "command")

#: The kinds whose rows MUST carry a ``binding_id`` (ADR-0059).
EXTERNAL_HARNESS_KINDS: frozenset[str] = frozenset({"acp", "command"})

#: The expertise states, weakest first. ``labelled`` is a claim the
#: manifest makes about itself; ``evaluated`` is what the routing eval and
#: the outcome eval have both agreed to (ADR-0059 §3, Gate 2).
EXPERTISE_STATES: tuple[str, ...] = ("labelled", "evaluated")

#: The evidence tiers, weakest first (ADR-0060): T1 observed (manifest
#: facts plus the worktree diff), T2 mediated (through the ACP or
#: record-proxy boundary), T3 contained (under the recorder). Ordered, so
#: "above the binding's cap" is a comparison, not a judgement call.
_EVIDENCE_TIERS: tuple[str, ...] = ("T1", "T2", "T3")

#: The registry's two named registration refusals. They ride the raised
#: :class:`PaaError`'s ``details['reason']`` so the caller — and the
#: journal — can match on the reason without parsing prose.
TIER_OVERCLAIM: Final = "TIER_OVERCLAIM"
UNKNOWN_BINDING: Final = "UNKNOWN_BINDING"


@dataclass(frozen=True, slots=True)
class SubagentManifest:
    """One subagent the orchestrator may route to (ADR-0059's row shape).

    Frozen: a manifest is a declared contract, and a contract that could
    change after registration would make every past dispatch decision
    unverifiable against the row it was made from.

    ``spend_cap`` is a *note*, not an enforcement handle: for external
    rows PAA sees no token counts from the CLI (ADR-0060 §4), so the cap
    is enforced at the provider dashboard and recorded here as such. The
    dispatcher surfaces it as an enforcement obligation, never pretends to
    enforce it.

    ``source_package_digest`` / ``source_package_version`` (additive,
    WS3, interop spec §7.4) bind a registry row to the installed
    specialist package that shipped it: the exact .paapkg digest the
    installer registered and the package version it carries. Both default
    to ``None`` — every built-in row is unbound, and an unbound row
    dispatches exactly as before (the dispatcher's check (10) stays a
    documented pass-through for it). A bound row is dispatched only when
    the dispatch-time trust boundary
    (:class:`paa.agents.dispatch.PackageTrustBoundary`, implemented by the
    §7.4 specialist runtime over the install registry) answers that the
    package is registered, not revoked, and still binds *this* manifest
    id and version — the digest is the identity, and a manifest bound to
    a package the registry does not hold is a row that lies about what
    backs it.
    """

    id: str
    version: str
    capabilities: frozenset[str]
    harness_kind: str
    mediation_mode: str
    evidence_tier: str
    resume: str
    write_scope: frozenset[str]
    env_allowlist: frozenset[str]
    known_bypass_paths: frozenset[str]
    expertise: str
    binding_id: str | None = None
    concurrency_cap: int = 1
    wall_clock_limit_s: int | None = None
    spend_cap: str | None = None
    source_package_digest: str | None = None
    """The exact installed package digest backing this row, or ``None``.

    Accepts legacy bare v1 SHA-256 and the current versioned ``v2:<hex>``
    package hash. The installer stores the signed package manifest's
    digest verbatim; dispatch and the §7.4 runtime compare that exact
    identity, never a normalized or package-name-derived substitute."""
    source_package_version: str | None = None
    """The package version ``source_package_digest`` resolves to, or ``None``."""

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.version.strip():
            raise PaaError(
                "a manifest needs a non-empty id and version",
                manifest=self.id,
            )
        if self.harness_kind not in HARNESS_KINDS:
            raise PaaError(
                f"harness_kind {self.harness_kind!r} is not one of {HARNESS_KINDS}",
                manifest=self.id,
                harness_kind=self.harness_kind,
            )
        if self.expertise not in EXPERTISE_STATES:
            raise PaaError(
                f"expertise {self.expertise!r} is not one of {EXPERTISE_STATES} — "
                "a manifest cannot invent a third honesty state",
                manifest=self.id,
                expertise=self.expertise,
            )
        if self.evidence_tier not in _EVIDENCE_TIERS:
            raise PaaError(
                f"evidence tier {self.evidence_tier!r} is not one of "
                f"{_EVIDENCE_TIERS}",
                manifest=self.id,
                evidence_tier=self.evidence_tier,
            )
        if not 1 <= self.concurrency_cap <= 2:
            raise PaaError(
                "concurrency_cap must be 1 or 2 in v1 (ADR-0059: it starts "
                "at 1 and never exceeds 2)",
                manifest=self.id,
                concurrency_cap=self.concurrency_cap,
            )
        if self.wall_clock_limit_s is not None and self.wall_clock_limit_s <= 0:
            raise PaaError(
                "wall_clock_limit_s must be positive when declared",
                manifest=self.id,
                wall_clock_limit_s=self.wall_clock_limit_s,
            )
        if self.harness_kind == "internal" and self.binding_id is not None:
            raise PaaError(
                "an internal manifest names no harness binding — binding_id "
                "is the external rows' field",
                manifest=self.id,
                binding_id=self.binding_id,
            )
        if self.harness_kind in EXTERNAL_HARNESS_KINDS and not (
            self.binding_id or ""
        ).strip():
            raise PaaError(
                "an external manifest MUST bind a thread-harness row (ADR-0059)",
                manifest=self.id,
                harness_kind=self.harness_kind,
            )
        if self.source_package_digest is not None:
            digest = self.source_package_digest
            # Validate the versioned value verbatim; never strip signed framing.
            bare_digest = digest[3:] if digest.startswith("v2:") else digest
            if len(bare_digest) != 64 or not all(
                c in "0123456789abcdef" for c in bare_digest
            ):
                raise PaaError(
                    "source_package_digest must be a v1 hex sha256 or v2:<hex> digest",
                    manifest=self.id,
                    source_package_digest=f"<{len(digest)} chars>",
                )


class SubagentRegistry:
    """Every subagent manifest the orchestrator may route to.

    Registration is where the two ADR-0059 rules bite: an external row
    must bind a thread-harness row that actually exists, and may not claim
    an evidence tier above that binding's cap. Both refusals raise — they
    are operator-facing boundary conditions, not runtime negotiations.

    The slot counter (``acquire`` / ``release`` / ``live_count``) is the
    one deliberate piece of state here: the in-process seam ADR-0059's
    dispatcher spends, not a distributed lease. It counts
    dispatched-but-not-released assignments per manifest; the orchestrator
    releases when a subagent finishes, the way it releases delegation
    edges.
    """

    def __init__(self, rows: Iterable[SubagentManifest] = ()) -> None:
        self._rows: dict[str, SubagentManifest] = {}
        self._live: dict[str, int] = {}
        for row in rows:
            self.register(row)

    def register(self, manifest: SubagentManifest) -> None:
        """Validate and admit one manifest. Raises on any breach."""
        if manifest.id in self._rows:
            raise PaaError(
                "manifest id already registered",
                manifest=manifest.id,
            )
        if manifest.harness_kind in EXTERNAL_HARNESS_KINDS:
            self._check_binding(manifest)
        self._rows[manifest.id] = manifest

    def _check_binding(self, manifest: SubagentManifest) -> None:
        """The external row's two rules, against the thread harness registry.

        Function-level import, deliberately: the thread package's init
        chain is the heaviest in the tree, and a manifest module that
        pulled it at import time would make every registry construction
        pay for it — the same lazy discipline ``paa.core.types`` documents
        for ``PolicyProfile``.
        """
        from paa.thread.errors import ThreadError
        from paa.thread.harness import get_binding, known_harnesses

        binding_id = manifest.binding_id or ""
        try:
            binding = get_binding(binding_id)
        except ThreadError as exc:
            raise PaaError(
                "manifest binds a harness the thread harness registry does not hold",
                reason=UNKNOWN_BINDING,
                manifest=manifest.id,
                binding_id=manifest.binding_id,
                known=known_harnesses(),
            ) from exc
        if _EVIDENCE_TIERS.index(manifest.evidence_tier) > _EVIDENCE_TIERS.index(
            binding.evidence_tier_cap
        ):
            raise PaaError(
                "manifest claims an evidence tier above what its binding can prove",
                reason=TIER_OVERCLAIM,
                manifest=manifest.id,
                evidence_tier=manifest.evidence_tier,
                binding=manifest.binding_id,
                evidence_tier_cap=binding.evidence_tier_cap,
            )

    def get(self, manifest_id: str) -> SubagentManifest:
        """The manifest registered under ``id``, or a refusal naming the options."""
        manifest = self._rows.get(manifest_id)
        if manifest is None:
            raise PaaError(
                "unknown subagent manifest",
                manifest=manifest_id,
                known=self.ids(),
            )
        return manifest

    def list(self) -> tuple[SubagentManifest, ...]:
        """Every registered manifest, sorted by id for stable output — the
        order :mod:`paa.agents.dispatch` walks candidates in, so a decision
        is reproducible from the registry's contents alone."""
        return tuple(self._rows[name] for name in sorted(self._rows))

    def ids(self) -> tuple[str, ...]:
        """Every registered manifest id, sorted for stable output."""
        return tuple(sorted(self._rows))

    def live_count(self, manifest_id: str) -> int:
        """Dispatched-but-not-released assignments for one manifest."""
        return self._live.get(manifest_id, 0)

    def acquire(self, manifest_id: str) -> None:
        """Take one concurrency slot; refuses past the manifest's cap.

        The dispatcher checks before it assigns; this is the defensive
        backstop, so a caller that bypasses the check cannot oversubscribe
        a manifest silently.
        """
        manifest = self.get(manifest_id)
        live = self._live.get(manifest_id, 0)
        if live >= manifest.concurrency_cap:
            raise PaaError(
                "concurrency cap already spent",
                manifest=manifest_id,
                cap=manifest.concurrency_cap,
                live=live,
            )
        self._live[manifest_id] = live + 1

    def release(self, manifest_id: str) -> None:
        """Return the slot a finished subagent held.

        Releasing below zero is a caller bug, refused by name — a double
        release would otherwise silently widen a manifest's concurrency.
        """
        self.get(manifest_id)
        live = self._live.get(manifest_id, 0)
        if live == 0:
            raise PaaError(
                "release without a live assignment",
                manifest=manifest_id,
                live=live,
            )
        if live == 1:
            self._live.pop(manifest_id, None)
        else:
            self._live[manifest_id] = live - 1


def shipped_registry() -> SubagentRegistry:
    """A fresh registry seeded with the shipped rows (ADR-0059's manifest list).

    Four internal roles (the RFC's hierarchy, minus the roles that never
    take delegated work) and the three external rows, one per Task-B
    binding. Constructing it pulls the thread package — the external rows
    validate their bindings at registration — so a caller that only ever
    routes to internal rows can build its own registry from
    :class:`SubagentManifest` values and never pays for it.

    Every shipped row is ``expertise="labelled"``: the routing eval has not
    run, so every capability these rows list is a claim, and the rows say
    so. Flipping a row to ``evaluated`` is Gate 2's decision, not a code
    change's side effect.
    """
    return SubagentRegistry(rows=_SHIPPED_ROWS)


_WORKER = SubagentManifest(
    id="worker",
    version="1",
    capabilities=frozenset({"refactor", "test-fix", "research"}),
    harness_kind="internal",
    mediation_mode="in-process",
    evidence_tier="T2",
    resume="ledger-replay",
    write_scope=frozenset({"workspace"}),
    env_allowlist=frozenset(),
    known_bypass_paths=frozenset(),
    expertise="labelled",
)

_CODING_SPECIALIST = SubagentManifest(
    id="coding_specialist",
    version="1",
    capabilities=frozenset({"refactor", "test-fix"}),
    harness_kind="internal",
    mediation_mode="in-process",
    evidence_tier="T2",
    resume="ledger-replay",
    write_scope=frozenset({"workspace"}),
    env_allowlist=frozenset(),
    known_bypass_paths=frozenset(),
    expertise="labelled",
)

_CRITIC = SubagentManifest(
    id="critic",
    version="1",
    capabilities=frozenset({"review"}),
    harness_kind="internal",
    mediation_mode="in-process",
    evidence_tier="T2",
    resume="ledger-replay",
    write_scope=frozenset(),  # critique is ledger content, never workspace writes
    env_allowlist=frozenset(),
    known_bypass_paths=frozenset(),
    expertise="labelled",
)

_STRATEGIC_PLANNER = SubagentManifest(
    id="strategic_planner",
    version="1",
    capabilities=frozenset({"planning", "research"}),
    harness_kind="internal",
    mediation_mode="in-process",
    evidence_tier="T2",
    resume="ledger-replay",
    write_scope=frozenset(),  # plans are ledger content, never workspace writes
    env_allowlist=frozenset(),
    known_bypass_paths=frozenset(),
    expertise="labelled",
)

#: The three external rows, one per thread-harness binding (ADR-0060's
#: honesty surface, one layer up): tier T1 because their bindings are
#: command rows (PAA holds the manifest and the worktree diff, nothing
#: more), spend caps recorded as provider-enforced notes, bypass paths
#: mirrored from the bindings so a report can name them without opening
#: the harness registry.
_CLAUDE_CODE = SubagentManifest(
    id="claude-code",
    version="1",
    capabilities=frozenset({"refactor", "test-fix"}),
    harness_kind="command",
    mediation_mode="unmediated",
    evidence_tier="T1",
    resume="vendor-session",
    write_scope=frozenset({"workspace"}),
    env_allowlist=frozenset({"ANTHROPIC_API_KEY"}),
    known_bypass_paths=frozenset(
        {
            "native shell tool (Bash) executes host commands the recorder does not see",
            "network egress: the model API and any URL a tool fetches leave unmediated",
            "package managers reachable through the native shell (npm, pip)",
        }
    ),
    expertise="labelled",
    binding_id="claude-code",
    wall_clock_limit_s=1800,
    spend_cap="provider-enforced: PAA sees no token counts from the CLI (ADR-0060 §4)",
)

_CODEX = SubagentManifest(
    id="codex",
    version="1",
    capabilities=frozenset({"refactor", "test-fix"}),
    harness_kind="command",
    mediation_mode="unmediated",
    evidence_tier="T1",
    resume="vendor-session",
    write_scope=frozenset({"workspace"}),
    env_allowlist=frozenset({"OPENAI_API_KEY", "CODEX_HOME"}),
    known_bypass_paths=frozenset(
        {
            "native shell executes inside codex's own sandbox policy, which PAA does not witness",
            "network egress: the model API and any URL a tool fetches leave unmediated",
            "package managers reachable through the model's shell (npm, pip)",
        }
    ),
    expertise="labelled",
    binding_id="codex",
    wall_clock_limit_s=1800,
    spend_cap="provider-enforced: PAA sees no token counts from the CLI (ADR-0060 §4)",
)

_OPENCODE = SubagentManifest(
    id="opencode",
    version="1",
    capabilities=frozenset({"refactor", "test-fix"}),
    harness_kind="command",
    mediation_mode="unmediated",
    evidence_tier="T1",
    resume="vendor-session",
    write_scope=frozenset({"workspace"}),
    env_allowlist=frozenset(),
    known_bypass_paths=frozenset(
        {
            "native shell tool executes host commands the recorder does not see",
            "network egress: the provider API and any URL a tool fetches leave unmediated",
            "package managers reachable through the native shell (npm, pip)",
        }
    ),
    expertise="labelled",
    binding_id="opencode",
    wall_clock_limit_s=1800,
    spend_cap="provider-enforced: PAA sees no token counts from the CLI (ADR-0060 §4)",
)

_SHIPPED_ROWS: tuple[SubagentManifest, ...] = (
    _WORKER,
    _CODING_SPECIALIST,
    _CRITIC,
    _STRATEGIC_PLANNER,
    _CLAUDE_CODE,
    _CODEX,
    _OPENCODE,
)

"""The §7.4 specialist runtime: resolve by exact digest, verify the
installed artifact, start only through the declared adapter, revoke.

The installer (spec §7.3) decides *whether* a specialist package is
trusted; this module decides *how a trusted package actually runs*:

1. **Resolution is by exact digest, never by name** (§7.4's first rule).
   :meth:`SpecialistRuntime.resolve` takes a subagent manifest id plus at
   least one digest — the package digest the installer registered, the
   manifest digest over the declaration's canonical form, or both — and
   refuses anything else. A name-only lookup at runtime would let a
   package *replace* the implementation behind a stable name; the digest
   is the identity, so the name is only a cross-check.
2. **The disk must match the registry.** :meth:`SpecialistRuntime.verify_installed_artifact`
   recomputes the content digest over the staged implementation through a
   narrow :class:`ArtifactDigestBoundary` and refuses ``ARTIFACT_DRIFT``
   when it differs from the approved declaration — the registry approved
   an artifact, and a loader that skips this check would start whatever
   replaced it.
3. **The declared adapter is the only way in.** :meth:`SpecialistRuntime.start`
   maps the declaration's ``harness_kind`` onto the Wave 2 adapter stack
   (:class:`~paa.agents.invocation.SubagentAdapter`; the internal adapter
   is per-invocation, so factories are registered the way the
   orchestrator registers its own) and refuses ``HARNESS_MISMATCH`` when
   the host-minted context names a different kind. A package cannot
   choose a wider harness than its declaration admits.
4. **The specialist gets only the run-scoped facade** (§6.2/§6.3).
   ``start`` mints a :class:`~paa.pipelines.rpc_contracts.RunScopedTokenClaims`
   through an injected :class:`TokenMintingBoundary` (the Wave 3
   :class:`~paa.pipelines.run_tokens.TokenLedger` satisfies it
   structurally), with granted capabilities and allowed effects taken
   from the *admitted* mandate intersected with the declaration's
   *requests* — never the raw declaration. The same ∩-narrowed grant is
   enforced on the DELIVERED context: the
   :class:`~paa.agents.invocation.InvocationContext` the adapter receives
   carries it in the additive tail fields ``granted_capabilities`` /
   ``granted_effects`` (``None`` everywhere else — the orchestrator's W2
   path passes a full mandate and is untouched; the delivered narrowing
   is the specialist path's guarantee). The rest of the structural
   guarantee is the context itself: every other authority-bearing field
   the adapter sees is a host-minted
   fact, the context has no field a package could set, and no method on
   the runtime hands out a :class:`~paa.ledger.store.LedgerStore`, a
   policy agent, a filesystem path handle or a credential broker — the
   only filesystem surface in the module returns digests, never bytes
   or paths.

Revocation (§7.4's tail): :meth:`SpecialistRuntime.revoke` records a
revocation *event* through the install-registry boundary — additive, so
existing invocation evidence is never rewritten — and from that moment
``resolve`` refuses ``REVOKED`` and dispatch gate 10 answers
``PACKAGE_REVOKED`` for new dispatches. Live invocations follow the
declaration's own ``resume_policy``: :meth:`SpecialistRuntime.terminate_policy`
returns the documented action (``park`` or ``terminate``).
:meth:`SpecialistRuntime.revoke_run` is the token-side lever (a run's
run-scoped tokens do not survive the run), riding the same token
boundary.

Layering: this module lives in ``paa.marketplace`` and imports
``paa.agents`` — the package layer is built on the agent contracts, never
the reverse. The dispatch-side half of the trust check is
:class:`paa.agents.dispatch.PackageTrustBoundary`; this module implements
it (:class:`RegistryPackageTrustBoundary`) over the install registry, so
the dispatcher never needs to know the marketplace exists.

The W4a contract
----------------

The installer's durable persistence lands in parallel; this module
defines the two boundaries it must satisfy and consumes nothing else:

* :class:`SpecialistInstallRecord` — the frozen, closed record the
  §7.3 installer persists after its gates pass: the approved
  :class:`~paa.marketplace.specialist_package.SpecialistDeclaration`,
  the exact package digest it registered under (the revocation key and
  the dispatch gate's key — the installer's own framing; the runtime
  compares strings, never parses them), the staged ``install_root`` the
  artifact lives at, the publisher identity, and the per-gate
  :class:`~paa.marketplace.specialist_package.InstallGateEvidence` rows.
* :class:`SpecialistInstallRegistry` — the registry over those records:
  exact-digest lookup, manifest-indexed candidates, the revocation set,
  and the additive revocation-event sink.

v1 deferrals, named: (1) the internal harness's *agent materialization*
— importing the staged entrypoint into an
:class:`~paa.agents.base.Agent` the adapter can wrap — is the host
composition root's factory (registered via
:meth:`SpecialistRuntime.register_adapter_factory`), not something this
module does: a loader that imported package code to "check" it would be
the hole §7.4 closes; (2) the declaration's limit requests
(wall-clock/concurrency/spend) ride the dispatch decision and the
invocation obligations the orchestrator mints — the runtime neither
re-checks nor re-enforces them here; (3) dependency pins and the smoke
test are installer gates, not load-time checks; (4) the in-process
internal adapter necessarily shares the host process (ADR-0051's honesty
rule) — ``start`` therefore caps the result's attested evidence tier at
the declaration's ``evidence_tier_cap`` and never lets a mediation mode
the package does not run under read as stronger evidence than it is.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Final, Protocol, runtime_checkable

from paa.agents.dispatch import PackageTrustBoundary, PackageTrustVerdict
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationResult,
    SubagentAdapter,
)
from paa.core.errors import PaaError
from paa.marketplace.specialist_package import (
    InstallGateEvidence,
    SpecialistDeclaration,
)
from paa.pipelines.rpc_contracts import RunScopedToken, RunScopedTokenClaims
from paa.pipelines.run_tokens import TokenLedger

__all__ = [
    "ADAPTER_NOT_REGISTERED",
    "AMBIGUOUS_RESOLUTION",
    "ARTIFACT_DRIFT",
    "DEFAULT_TOKEN_TTL_S",
    "HARNESS_MISMATCH",
    "HARNESS_UNSUPPORTED",
    "MANIFEST_BINDING_MISMATCH",
    "MANIFEST_DIGEST_MISMATCH",
    "PARK",
    "RESOLUTION_REQUIRES_DIGEST",
    "REVOKED",
    "RUN_ID_REQUIRED",
    "TERMINATE",
    "UNKNOWN_PACKAGE",
    "ArtifactDigestBoundary",
    "RegistryPackageTrustBoundary",
    "ResolvedSpecialist",
    "SpecialistInstallRecord",
    "SpecialistInstallRegistry",
    "SpecialistRuntime",
    "TokenMintingBoundary",
]

#: The named runtime refusals. They ride the raised :class:`PaaError`'s
#: ``details['reason']`` so the host — and the journal — can match on the
#: reason without parsing prose. The dispatch-side vocabulary
#: (:data:`paa.agents.dispatch.DISPATCH_REFUSALS`) names the same trust
#: facts with its own codes (``PACKAGE_REVOKED`` et al.); this is the
#: loader's vocabulary for the load path, kept distinct because the two
#: surfaces refuse at different layers.
RESOLUTION_REQUIRES_DIGEST: Final = "RESOLUTION_REQUIRES_DIGEST"
UNKNOWN_PACKAGE: Final = "UNKNOWN_PACKAGE"
MANIFEST_DIGEST_MISMATCH: Final = "MANIFEST_DIGEST_MISMATCH"
AMBIGUOUS_RESOLUTION: Final = "AMBIGUOUS_RESOLUTION"
REVOKED: Final = "REVOKED"
ARTIFACT_DRIFT: Final = "ARTIFACT_DRIFT"
HARNESS_UNSUPPORTED: Final = "HARNESS_UNSUPPORTED"
HARNESS_MISMATCH: Final = "HARNESS_MISMATCH"
MANIFEST_BINDING_MISMATCH: Final = "MANIFEST_BINDING_MISMATCH"
RUN_ID_REQUIRED: Final = "RUN_ID_REQUIRED"
#: The same vocabulary word the orchestrator's placeholder raises: a
#: harness kind no adapter serves refuses, it never falls through to a
#: weaker execution path.
ADAPTER_NOT_REGISTERED: Final = "ADAPTER_NOT_REGISTERED"

#: The documented termination/park actions :meth:`SpecialistRuntime.
#: terminate_policy` returns — the declaration's ``resume_policy``
#: translated onto a revoked package's live invocations.
PARK: Final = "park"
TERMINATE: Final = "terminate"

#: The v1 validity window for a minted run-scoped token. The contract's
#: ``expires_at`` is epoch seconds and mandatory; a fixed default with a
#: constructor dial keeps the runtime honest without inventing a policy
#: framework (raising it is a host decision, not a package's option).
DEFAULT_TOKEN_TTL_S: Final = 3600.0

#: Evidence tiers, weakest first — the ordered vocabulary the manifest
#: registry, the adapters and the declaration's ``evidence_tier_cap``
#: share (ADR-0060).
_TIERS: Final = ("T1", "T2", "T3")

#: The declaration content digest's shape (§7.2's closed contract) — the
#: one digest this module parses rather than compares verbatim, because
#: it is computed here over the declaration's canonical form.
_HEX64: Final = "0123456789abcdef"


def _declaration_digest(declaration: SpecialistDeclaration) -> str:
    """Hex sha256 over the declaration's canonical form — the manifest digest.

    The digest the §7.3 installer persists and ``resolve`` matches by
    exact string equality; recomputed from the record's own declaration,
    so there is no second stored copy to drift.
    """
    return hashlib.sha256(declaration.canonical()).hexdigest()


def _is_hex64(value: str) -> bool:
    return len(value) == 64 and all(c in _HEX64 for c in value)


@dataclass(frozen=True, slots=True)
class SpecialistInstallRecord:
    """The closed install-registry row the §7.3 installer persists (W4a contract).

    What the installer *approved* — nothing the runtime may widen:

    * ``declaration`` — the approved :class:`SpecialistDeclaration`; the
      single source for the manifest digest (recomputed over its
      canonical form), the implementation content digest, the harness
      kind, the resume policy and the capability *requests*.
    * ``package_digest`` — the exact digest string the installer
      registered the package under: the resolution key for
      ``resolve(package_digest=...)``, the revocation key, and the
      dispatch gate-10 key. The framing is the installer's (the existing
      .paapkg content hash is version-prefixed); the runtime compares it
      verbatim and never parses it.
    * ``install_root`` — where the approved artifact is staged, read by
      the :class:`ArtifactDigestBoundary` at verification time.
    * ``gate_evidence`` — the per-gate outcomes the installer recorded
      (§7.3 gate 10: persist gate evidence). Revocation never rewrites
      these rows; it only adds an event beside them.
    """

    package_digest: str
    declaration: SpecialistDeclaration
    install_root: str
    publisher_key_id: str
    signature_algorithm: str
    gate_evidence: tuple[InstallGateEvidence, ...] = ()

    @property
    def declaration_digest(self) -> str:
        """The manifest digest: sha256 over the declaration's canonical form."""
        return _declaration_digest(self.declaration)

    @property
    def manifest_id(self) -> str:
        """The SubagentManifest identity this record's package binds."""
        return self.declaration.subagent_manifest_id

    @property
    def manifest_version(self) -> str:
        """The bound SubagentManifest version."""
        return self.declaration.subagent_manifest_version


@runtime_checkable
class SpecialistInstallRegistry(Protocol):
    """The install-registry boundary the W4a installer's registry satisfies.

    The narrow surface the loader needs — lookups by exact digest, a
    manifest-indexed candidate scan (the one place more than one record
    is possible), the revocation set, and the additive revocation-event
    sink. Persistence, transactionality and the install gates are the
    installer's; the runtime only reads records and appends revocation
    events. Every method is a pure registry read except
    ``record_revocation``, which appends — never rewrites.
    """

    def record_for_package(self, package_digest: str) -> SpecialistInstallRecord | None:
        """The record registered under exactly ``package_digest``, or ``None``."""
        ...

    def records_for_manifest(self, subagent_manifest_id: str) -> tuple[
        SpecialistInstallRecord, ...
    ]:
        """Every record binding the named manifest id (candidates only —
        the runtime narrows by exact declaration digest itself)."""
        ...

    def is_revoked(self, package_digest: str) -> bool:
        """Whether the package digest is in the revocation set."""
        ...

    def record_revocation(self, package_digest: str, reason: str) -> None:
        """Append one revocation event (additive; never rewrites a record)."""
        ...


@runtime_checkable
class ArtifactDigestBoundary(Protocol):
    """The narrow filesystem surface: digest in, digest out.

    The §7.4 verification needs exactly one fact about the staged
    artifact — its content digest — and nothing else: not the bytes, not
    a directory listing, not a path handle. The framing (what the
    installer hashed, how it walks the staged tree) is the installer
    side's; the runtime compares the answer to the approved declaration
    digest. Tests inject a fake; the production boundary recomputes over
    ``install_root`` the same way gate 2 did.
    """

    def implementation_digest(self, install_root: str, entrypoint: str) -> str:
        """The recomputed content digest over the staged implementation."""
        ...


@runtime_checkable
class TokenMintingBoundary(Protocol):
    """The token authority the runtime mints through (the Wave 3 ledger).

    :class:`~paa.pipelines.run_tokens.TokenLedger` satisfies this
    structurally (pinned by :func:`_as_token_boundary`). The runtime is
    a *client* of the authority, never a second one: it builds claims
    from host-minted facts and the ledger owns the secrets, the
    revocation set and the evidence.
    """

    def mint(self, claims: RunScopedTokenClaims) -> RunScopedToken:
        """Issue one bearer for ``claims`` and register it by digest."""
        ...

    def revoke_run(self, run_id: uuid.UUID) -> int:
        """Revoke every token bound to ``run_id``; return the count."""
        ...


@dataclass(frozen=True, slots=True)
class ResolvedSpecialist:
    """One §7.4 resolution: the package bound to everything it was approved as.

    A projection of the install record plus the digests computed from it
    — package identity and version, both digests, the signer identity,
    the gate evidence and the declaration. Everything downstream (the
    token claims, the dispatch gate, an audit row) reads from this one
    frozen object, so no caller re-derives a digest differently.
    """

    package_name: str
    package_version: str
    package_digest: str
    declaration_digest: str
    content_digest: str
    publisher_key_id: str
    signature_algorithm: str
    manifest_id: str
    manifest_version: str
    gate_evidence: tuple[InstallGateEvidence, ...]
    declaration: SpecialistDeclaration
    record: SpecialistInstallRecord


class SpecialistRuntime:
    """The §7.4 loader: exact-digest resolution, artifact verification,
    declared-adapter start, additive revocation.

    Collaborators are injected at construction and treated as read-only
    facts — the same discipline the Wave 2 adapters use — so tests (and a
    host composing a different registry) never reach into module state:

    * ``install_registry`` — the :class:`SpecialistInstallRegistry` the
      W4a installer's registry will satisfy;
    * ``artifact_digests`` — the :class:`ArtifactDigestBoundary` that
      recomputes staged-implementation digests the way gate 2 did;
    * ``tokens`` — the :class:`TokenMintingBoundary` (the Wave 3
      :class:`~paa.pipelines.run_tokens.TokenLedger` in production);
    * ``token_ttl_s`` — the minted claims' validity window;
    * ``clock`` — epoch seconds, injectable for deterministic tests.

    Adapters register per harness kind through
    :meth:`register_adapter` / :meth:`register_adapter_factory` — the
    orchestrator's own seam shape. A kind nobody registered refuses
    ``ADAPTER_NOT_REGISTERED``; there is no weaker fallback path.
    """

    def __init__(
        self,
        *,
        install_registry: SpecialistInstallRegistry,
        artifact_digests: ArtifactDigestBoundary,
        tokens: TokenMintingBoundary,
        token_ttl_s: float = DEFAULT_TOKEN_TTL_S,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._install_registry = _as_install_registry(install_registry)
        self._artifact_digests = artifact_digests
        self._tokens = tokens
        self._token_ttl_s = token_ttl_s
        self._clock = clock if clock is not None else time.time
        self._adapters: dict[AdapterKind, SubagentAdapter] = {}
        self._adapter_factories: dict[AdapterKind, Callable[[], SubagentAdapter]] = {}

    # -- adapter registration (the orchestrator's seam shape) -----------------

    def register_adapter(self, kind: AdapterKind, adapter: SubagentAdapter) -> None:
        """Register (or replace) the adapter that executes one harness kind.

        The seam for stateless adapters; a per-invocation adapter (the
        internal one) registers through :meth:`register_adapter_factory`.
        An object without ``invoke`` is refused at the seam, the way the
        orchestrator refuses one.
        """
        if not callable(getattr(adapter, "invoke", None)):
            raise PaaError(
                "an adapter must implement the SubagentAdapter protocol (invoke)",
                adapter_kind=kind.value,
            )
        self._adapters[kind] = adapter

    def register_adapter_factory(
        self, kind: AdapterKind, factory: Callable[[], SubagentAdapter]
    ) -> None:
        """Register (or replace) the zero-argument factory for one kind.

        The internal adapter is per-invocation state, so its registry row
        is a factory. The factory takes no arguments: the composition
        root closes over whatever it needs (the staged entrypoint, the
        child context minting) — the runtime never imports package code
        itself, and that deliberate blindness is the structural half of
        "the package chooses nothing".
        """
        if not callable(factory):
            raise PaaError(
                "an adapter factory must be callable",
                adapter_kind=kind.value,
            )
        self._adapter_factories[kind] = factory

    def _adapter_for(self, kind: AdapterKind) -> SubagentAdapter:
        """The adapter for one kind, or the named refusal — no weaker fallback."""
        factory = self._adapter_factories.get(kind)
        if factory is not None:
            return factory()
        adapter = self._adapters.get(kind)
        if adapter is not None:
            return adapter
        raise PaaError(
            "no adapter is registered for the declared harness kind",
            reason=ADAPTER_NOT_REGISTERED,
            adapter_kind=kind.value,
        )

    # -- resolution (exact digests, never names) ------------------------------

    def resolve(
        self,
        subagent_manifest_id: str,
        *,
        manifest_digest: str | None = None,
        package_digest: str | None = None,
    ) -> ResolvedSpecialist:
        """Resolve a specialist by exact package and/or manifest digest.

        The §7.4 rule: the digest is the identity. At least one digest is
        mandatory — a name-only lookup refuses
        ``RESOLUTION_REQUIRES_DIGEST`` — and a demanded digest must match
        exactly: an unknown one refuses ``UNKNOWN_PACKAGE``, a found
        record that binds a different manifest id, or whose declaration
        digest disagrees with a demanded ``manifest_digest``, refuses
        ``MANIFEST_DIGEST_MISMATCH``. Two records matching one manifest
        digest is registry corruption and refuses
        ``AMBIGUOUS_RESOLUTION`` rather than picking one. A revoked
        package refuses ``REVOKED`` — revocation blocks new resolutions,
        and therefore new dispatches.
        """
        if manifest_digest is None and package_digest is None:
            raise PaaError(
                "resolution is by exact digest: pass manifest_digest and/or "
                "package_digest — a name-only lookup would let a package "
                "replace the implementation behind a stable name (spec §7.4)",
                reason=RESOLUTION_REQUIRES_DIGEST,
                manifest_id=subagent_manifest_id,
            )
        record = self._resolve_record(subagent_manifest_id, manifest_digest, package_digest)
        if self._install_registry.is_revoked(record.package_digest):
            raise PaaError(
                "the package is revoked: ineligible for new resolution",
                reason=REVOKED,
                package_digest=record.package_digest,
                manifest_id=subagent_manifest_id,
            )
        return self._resolved(record)

    def _resolve_record(
        self,
        subagent_manifest_id: str,
        manifest_digest: str | None,
        package_digest: str | None,
    ) -> SpecialistInstallRecord:
        """The one record the demanded digests pin, or the named refusal."""
        if package_digest is not None:
            record = self._install_registry.record_for_package(package_digest)
            if record is None:
                raise PaaError(
                    "no install record is registered under the demanded "
                    "package digest",
                    reason=UNKNOWN_PACKAGE,
                    package_digest=package_digest,
                    manifest_id=subagent_manifest_id,
                )
            if record.manifest_id != subagent_manifest_id:
                raise PaaError(
                    "the record bound to the demanded package digest binds a "
                    "different subagent manifest",
                    reason=MANIFEST_DIGEST_MISMATCH,
                    package_digest=package_digest,
                    demanded_manifest_id=subagent_manifest_id,
                    bound_manifest_id=record.manifest_id,
                )
            if manifest_digest is not None and (
                record.declaration_digest != manifest_digest
            ):
                raise PaaError(
                    "the record's declaration digest disagrees with the "
                    "demanded manifest digest",
                    reason=MANIFEST_DIGEST_MISMATCH,
                    package_digest=package_digest,
                    demanded_manifest_digest=manifest_digest,
                    record_declaration_digest=record.declaration_digest,
                )
            return record
        # manifest_digest-only: exact match over the manifest-indexed
        # candidates — the id narrows the scan, the digest picks the row.
        assert manifest_digest is not None  # for the type checker; checked above
        if not _is_hex64(manifest_digest):
            raise PaaError(
                "manifest_digest is not a hex sha256 digest and cannot match "
                "any record's declaration digest",
                reason=UNKNOWN_PACKAGE,
                manifest_id=subagent_manifest_id,
            )
        candidates = [
            record
            for record in self._install_registry.records_for_manifest(
                subagent_manifest_id
            )
            if record.declaration_digest == manifest_digest
        ]
        if not candidates:
            raise PaaError(
                "no install record's declaration digest matches the demanded "
                "manifest digest",
                reason=UNKNOWN_PACKAGE,
                manifest_id=subagent_manifest_id,
            )
        if len({record.package_digest for record in candidates}) > 1:
            raise PaaError(
                "multiple install records match the demanded manifest digest",
                reason=AMBIGUOUS_RESOLUTION,
                manifest_id=subagent_manifest_id,
                matches=len(candidates),
            )
        return candidates[0]

    @staticmethod
    def _resolved(record: SpecialistInstallRecord) -> ResolvedSpecialist:
        """The frozen projection every downstream consumer reads."""
        declaration = record.declaration
        return ResolvedSpecialist(
            package_name=declaration.package_name,
            package_version=declaration.package_version,
            package_digest=record.package_digest,
            declaration_digest=record.declaration_digest,
            content_digest=declaration.content_digest,
            publisher_key_id=record.publisher_key_id,
            signature_algorithm=record.signature_algorithm,
            manifest_id=record.manifest_id,
            manifest_version=record.manifest_version,
            gate_evidence=record.gate_evidence,
            declaration=declaration,
            record=record,
        )

    # -- artifact verification (disk must match the registry) -----------------

    def verify_installed_artifact(
        self,
        record: SpecialistInstallRecord,
        boundary: ArtifactDigestBoundary | None = None,
    ) -> ResolvedSpecialist:
        """Verify the staged artifact IS the artifact the registry approved.

        Recomputes the content digest over the staged implementation —
        through the injected boundary, or the runtime's own — and refuses
        ``ARTIFACT_DRIFT`` when it disagrees with the declaration's
        approved ``content_digest``. The record's declaration is the
        approved contract, so its content digest *is* the record's: there
        is no second stored copy to disagree with. Returns the resolved
        specialist the verified record projects to.
        """
        reader = boundary if boundary is not None else self._artifact_digests
        computed = reader.implementation_digest(
            record.install_root, record.declaration.implementation_entrypoint
        )
        if computed != record.declaration.content_digest:
            raise PaaError(
                "the installed artifact is not the artifact the registry "
                "approved",
                reason=ARTIFACT_DRIFT,
                package_digest=record.package_digest,
                approved=record.declaration.content_digest,
                observed=computed,
            )
        return self._resolved(record)

    # -- the run-scoped facade (§6.2/§6.3) ------------------------------------

    def mint_run_token(
        self,
        record: SpecialistInstallRecord,
        ctx: InvocationContext,
        *,
        run_id: uuid.UUID | None = None,
    ) -> RunScopedToken:
        """Mint the specialist's run-scoped token for one invocation.

        The claims carry the package identity and both digests, the run
        and correlation ids from the host-minted context, and — the §7.2
        closing rule — authority *derived*, never requested:

        * ``capabilities`` — the admitted mandate's capability grant
          (the delegated grant when one is expressed, the admitted
          manifest's own capabilities otherwise) intersected with the
          declaration's ``declared_capabilities`` requests;
        * ``allowed_effects`` — the admitted write grant intersected
          with the declaration's ``write_scope`` requests. A read-only
          mandate admits an over-broad declaration to nothing.

        ``allowed_subagent_manifests`` is empty in v1: a package calling
        other subagents is a deferral, and an empty set authorizes no
        ``call_agent`` at all. The bearer is the token boundary's secret;
        this module neither sees nor logs it.
        """
        run = run_id if run_id is not None else self._run_id_of(ctx)
        capabilities, effects = _granted_scope(ctx, record.declaration)
        claims = RunScopedTokenClaims(
            package_id=record.declaration.package_name,
            package_version=record.declaration.package_version,
            package_digest=record.package_digest,
            declaration_digest=record.declaration_digest,
            run_id=run,
            correlation_id=ctx.correlation_id,
            capabilities=capabilities,
            allowed_effects=effects,
            allowed_subagent_manifests=frozenset(),
            expires_at=self._clock() + self._token_ttl_s,
        )
        return self._tokens.mint(claims)

    @staticmethod
    def _run_id_of(ctx: InvocationContext) -> uuid.UUID:
        """The run a token binds: the context's parent task, as a UUID.

        The orchestrator mints ``parent_task_id`` from the run's task
        identity, so it is the host-derived run scope; a context that
        does not carry a parseable one is refused — a token scoped to no
        run would be a credential with no leash (``RUN_ID_REQUIRED``).
        """
        try:
            return uuid.UUID(ctx.parent_task_id)
        except ValueError as exc:
            raise PaaError(
                "the invocation context carries no parseable run identity "
                "for the run-scoped token",
                reason=RUN_ID_REQUIRED,
                invocation_id=ctx.invocation_id,
                correlation_id=ctx.correlation_id,
            ) from exc

    # -- starting (the declared adapter, only) ---------------------------------

    async def start(
        self,
        record: SpecialistInstallRecord,
        ctx: InvocationContext,
        *,
        run_id: uuid.UUID | None = None,
    ) -> InvocationResult:
        """Start the specialist through the adapter its declaration declares.

        The §7.4 order, every step before the child exists: refuse a
        revoked package (``REVOKED`` — revocation blocks new starts, not
        just dispatches), refuse drifted artifacts (``ARTIFACT_DRIFT``),
        refuse a harness the declaration does not declare
        (``HARNESS_UNSUPPORTED`` for an unknown kind, ``HARNESS_MISMATCH``
        when the context names another), refuse a context bound to a
        different manifest than the record approves
        (``MANIFEST_BINDING_MISMATCH``), resolve the adapter for the
        declared kind (``ADAPTER_NOT_REGISTERED`` when none serves it —
        resolved BEFORE the token is minted, so an unregistered kind
        leaves no orphan ledger row), mint the run-scoped token, and only
        then invoke it.

        The context the adapter receives is the host-minted Wave 2 fact
        with exactly one derivation applied: its capability grant — the
        additive tail fields ``granted_capabilities``/``granted_effects``
        on :class:`~paa.agents.invocation.InvocationContext` (``None`` on
        every other construction path) — is set to the admitted mandate ∩
        the declaration's requests (:func:`_granted_scope`), the same
        derivation the minted token's claims carry. The mandate fields
        stay untouched: they are the §5.4 record of what was admitted;
        the delivered fields are the narrower grant the child can
        exercise. That delivered-context narrowing is the specialist
        path's guarantee — the orchestrator's own internal-child context
        construction (the W2 path) passes a full mandate and leaves the
        granted sets ``None``, and this runtime never touches that path.
        Beyond that one derivation the runtime adds no field, widens no
        environment, and hands over no store, policy agent, filesystem
        handle or credential broker, because it holds none to hand. The
        returned result's attested evidence tier is capped at the
        declaration's ``evidence_tier_cap`` (ADR-0051 honesty: the
        in-process internal adapter necessarily shares the host process,
        so the tier it attests is bounded by what the package's own
        declaration claims it can prove).
        """
        if self._install_registry.is_revoked(record.package_digest):
            raise PaaError(
                "the package is revoked: ineligible for a new start",
                reason=REVOKED,
                package_digest=record.package_digest,
                invocation_id=ctx.invocation_id,
            )
        self.verify_installed_artifact(record)
        kind = self._declared_kind(record.declaration)
        if kind is not ctx.adapter_kind:
            raise PaaError(
                "the invocation context names a harness the declaration "
                "does not declare",
                reason=HARNESS_MISMATCH,
                declared=record.declaration.harness_kind,
                context_kind=ctx.adapter_kind.value,
                invocation_id=ctx.invocation_id,
            )
        if (
            ctx.manifest.id != record.manifest_id
            or ctx.manifest.version != record.manifest_version
        ):
            raise PaaError(
                "the invocation context is bound to a manifest the record "
                "does not approve",
                reason=MANIFEST_BINDING_MISMATCH,
                record_manifest=f"{record.manifest_id}@{record.manifest_version}",
                context_manifest=f"{ctx.manifest.id}@{ctx.manifest.version}",
                invocation_id=ctx.invocation_id,
            )
        # The adapter exists BEFORE anything is minted: an unregistered
        # kind refuses with no token in the ledger to orphan (no ledger
        # row for a start that never ran).
        adapter = self._adapter_for(kind)
        self.mint_run_token(record, ctx, run_id=run_id)
        capabilities, effects = _granted_scope(ctx, record.declaration)
        delivered = replace(
            ctx, granted_capabilities=capabilities, granted_effects=effects
        )
        result = await adapter.invoke(delivered)
        return _tier_capped_result(result, record.declaration)

    @staticmethod
    def _declared_kind(declaration: SpecialistDeclaration) -> AdapterKind:
        """The AdapterKind the declaration names, or ``HARNESS_UNSUPPORTED``."""
        try:
            return AdapterKind(declaration.harness_kind)
        except ValueError as exc:
            raise PaaError(
                "the declaration names a harness kind no runtime adapter "
                "vocabulary knows",
                reason=HARNESS_UNSUPPORTED,
                harness_kind=declaration.harness_kind,
                package_digest=declaration.content_digest,
            ) from exc

    # -- revocation (additive evidence, forward-only effect) -------------------

    def revoke(self, package_digest: str, *, reason: str = "") -> None:
        """Revoke a package: ineligible for new dispatches and starts.

        Records one revocation *event* through the registry boundary —
        additive, beside the gate evidence, never rewriting a record, a
        digest or an existing invocation's evidence (§7.4: "revocation
        cannot silently rewrite their evidence"). From this call on,
        ``resolve`` refuses ``REVOKED``, ``start`` refuses ``REVOKED``,
        and dispatch gate 10 answers ``PACKAGE_REVOKED`` for new
        dispatches. Live invocations follow
        :meth:`terminate_policy`.

        A digest with no install record refuses ``UNKNOWN_PACKAGE`` — a
        revocation is a statement about something that was installed, and
        accepting an unregistered digest would record a silent no-op that
        reads in the journal as a real revocation. Re-revoking an
        already-revoked digest stays allowed (idempotent: the revocation
        set is a set, and each call appends one more event beside the
        others).
        """
        if not package_digest:
            raise PaaError(
                "a revocation names a package digest",
                reason="REVOCATION_REQUIRES_DIGEST",
            )
        if self._install_registry.record_for_package(package_digest) is None:
            raise PaaError(
                "no install record is registered under this package "
                "digest — nothing was installed, so there is nothing to "
                "revoke",
                reason=UNKNOWN_PACKAGE,
                package_digest=package_digest,
            )
        self._install_registry.record_revocation(package_digest, reason)

    def revoke_run(self, run_id: uuid.UUID) -> int:
        """Revoke every run-scoped token bound to ``run_id``; return the count.

        The token-side lever: a run's tokens do not outlive the run's
        authority. Rides the same token boundary the mints go through —
        this module is never a second token authority.
        """
        return self._tokens.revoke_run(run_id)

    def terminate_policy(self, record: SpecialistInstallRecord) -> str:
        """The documented action for a revoked package's live invocations.

        The declaration's own ``resume_policy``, translated:
        ``"park"`` parks the invocation (the outcome-unknown path — the
        invocation is parked, never silently re-executed), anything else
        (the v1 vocabulary's ``"none"``) terminates it. Recorded, not
        improvised: the caller journals the returned action.
        """
        return PARK if record.declaration.resume_policy == "park" else TERMINATE


@dataclass(frozen=True, slots=True)
class RegistryPackageTrustBoundary:
    """Dispatch's :class:`~paa.agents.dispatch.PackageTrustBoundary`, implemented
    over the install registry.

    The wiring the layering rule wants: the dispatcher asks one narrow
    question about one digest; this object answers it from the registry
    the installer maintains — known (a registered record), revoked (the
    revocation set), manifest-bound (the record still binds the
    dispatching row's manifest id and version). Deterministic registry
    reads; nothing here mutates anything.
    """

    registry: SpecialistInstallRegistry

    def package_trust(
        self, package_digest: str, manifest_id: str, manifest_version: str
    ) -> PackageTrustVerdict:
        record = self.registry.record_for_package(package_digest)
        if record is None:
            return PackageTrustVerdict(
                known=False, revoked=False, manifest_binding_matches=False
            )
        return PackageTrustVerdict(
            known=True,
            revoked=self.registry.is_revoked(package_digest),
            manifest_binding_matches=(
                record.manifest_id == manifest_id
                and record.manifest_version == manifest_version
            ),
        )


def _granted_scope(
    ctx: InvocationContext, declaration: SpecialistDeclaration
) -> tuple[frozenset[str], frozenset[str]]:
    """The admitted mandate ∩ the declaration's requests — never the requests.

    The admitted side is the dispatcher's own vocabulary: the delegated
    grant's capability/write sets when the mandate expresses delegated
    authority (the fail-closed expressed-grant rule), or the admitted
    manifest's capabilities and the grant's allowed write scope
    otherwise. The intersection is the §7.2 closing rule in code: an
    over-broad declaration requesting ``workspace`` under a read-only
    mandate derives an empty effect set, not a granted one.
    """
    mandate = ctx.mandate
    delegated_any = (
        mandate.delegated_write_domains_expressed
        or bool(mandate.delegated_write_domains)
        or bool(mandate.delegated_capabilities)
    )
    if delegated_any:
        admitted_capabilities = mandate.delegated_capabilities
        admitted_effects = mandate.delegated_write_domains
    else:
        admitted_capabilities = ctx.manifest.capabilities
        admitted_effects = mandate.allowed_write_scope
    return (
        admitted_capabilities & declaration.declared_capabilities,
        admitted_effects & declaration.write_scope,
    )


def _tier_capped_result(
    result: InvocationResult, declaration: SpecialistDeclaration
) -> InvocationResult:
    """Cap the attested tier at the declaration's ``evidence_tier_cap``.

    The adapters already cap at the manifest's tier; the declaration is
    the package's own claim about what it can prove, and a start through
    the runtime cannot attest above it (ADR-0051's honesty rule for the
    mediation mode the package actually ran under). A result at or below
    the cap passes through untouched.
    """
    achieved = result.evidence_tier_achieved
    cap = declaration.evidence_tier_cap
    if achieved in _TIERS and cap in _TIERS and _TIERS.index(achieved) > _TIERS.index(
        cap
    ):
        return replace(result, evidence_tier_achieved=cap)
    return result


def _as_token_boundary(ledger: TokenLedger) -> TokenMintingBoundary:
    """The structural pin: :class:`TokenLedger` satisfies the mint boundary.

    Identity at runtime, checked by mypy at rest — if the ledger's
    ``mint``/``revoke_run`` signatures ever drift from the boundary, this
    line stops compiling before a host can wire a drifted ledger in.
    """
    return ledger


def _as_trust_boundary(
    boundary: RegistryPackageTrustBoundary,
) -> PackageTrustBoundary:
    """The structural pin: the registry-backed boundary satisfies dispatch's
    :class:`~paa.agents.dispatch.PackageTrustBoundary` Protocol."""
    return boundary


def _as_install_registry(
    registry: SpecialistInstallRegistry,
) -> SpecialistInstallRegistry:
    """The structural pin for the wiring path: whatever is handed to
    :class:`SpecialistRuntime` as its install registry really exposes the
    four-record surface (:meth:`SpecialistInstallRegistry.record_for_package`,
    ``records_for_manifest``, ``is_revoked``, ``record_revocation``).

    Called in the runtime's constructor, so a registry that has drifted
    from the Protocol — a missing method, a renamed one — is refused at
    wiring time, before any resolution can silently mis-answer. The
    runtime-checkable Protocol's isinstance check pins the method set at
    runtime; the return annotation pins it for mypy the way
    :func:`_as_token_boundary` pins the ledger.
    """
    if not isinstance(registry, SpecialistInstallRegistry):
        raise TypeError(
            "install_registry does not satisfy SpecialistInstallRegistry "
            "(record_for_package / records_for_manifest / is_revoked / "
            "record_revocation)"
        )
    return registry

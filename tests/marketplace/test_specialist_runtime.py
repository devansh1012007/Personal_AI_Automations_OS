"""The §7.4 specialist runtime: exact-digest resolution, artifact
verification, declared-adapter start, additive revocation.

Every test maps to one §7.4 sentence: the runtime resolves by exact
package and manifest digest (never by name), verifies the installed
artifact is the artifact the registry approved, starts the specialist
only through the declared runtime adapter while supplying only the
Workstream 2 run-scoped facade, and makes a revoked package ineligible
for new dispatches without rewriting any existing evidence.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import replace
from typing import Any

import pytest

from paa.agents.dispatch import (
    DispatchMandate,
    EnforcementObligations,
    PackageTrustVerdict,
)
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
)
from paa.agents.manifest import SubagentManifest
from paa.core.errors import PaaError
from paa.core.types import PolicyProfile
from paa.marketplace.specialist_package import SpecialistDeclaration
from paa.marketplace.specialist_runtime import (
    ADAPTER_NOT_REGISTERED,
    AMBIGUOUS_RESOLUTION,
    ARTIFACT_DRIFT,
    HARNESS_MISMATCH,
    HARNESS_UNSUPPORTED,
    MANIFEST_BINDING_MISMATCH,
    MANIFEST_DIGEST_MISMATCH,
    PARK,
    RESOLUTION_REQUIRES_DIGEST,
    REVOKED,
    RUN_ID_REQUIRED,
    TERMINATE,
    UNKNOWN_PACKAGE,
    RegistryPackageTrustBoundary,
    ResolvedSpecialist,
    SpecialistInstallRecord,
    SpecialistRuntime,
    TokenMintingBoundary,
    _as_token_boundary,
)
from paa.pipelines.rpc_contracts import RunScopedTokenClaims
from paa.pipelines.run_tokens import TokenEvidence, TokenLedger

_IMPL_DIGEST = hashlib.sha256(b"impl-bytes").hexdigest()
_OTHER_DIGEST = hashlib.sha256(b"other-bytes").hexdigest()


def _raw(**overrides: Any) -> dict[str, Any]:
    """A valid closed §7.2 declaration body, overridden per test."""
    raw: dict[str, Any] = {
        "package_name": "refactor-pro",
        "package_version": "1.2.0",
        "content_digest": _IMPL_DIGEST,
        "publisher_key_id": "publisher:alpha",
        "signature_algorithm": "ed25519",
        "manifest_schema_version": "1.0.0",
        "implementation_entrypoint": "impl/main.py",
        "runtime_range": ">=3.11,<4",
        "subagent_manifest_id": "refactor_pro",
        "subagent_manifest_version": "1.0.0",
        "declared_capabilities": ["refactor", "workspace-write"],
        "harness_kind": "internal",
        "mediation_mode": "none",
        "evidence_tier_cap": "T2",
        "known_bypass_paths": [],
        "write_scope": ["workspace"],
        "env_allowlist": [],
        "required_permissions": [],
        "resume_policy": "park",
        "idempotency_semantics": "at-least-once per idempotency key",
        "eval_corpus_version": "1.0.0",
        "eval_min_score": 0.95,
    }
    raw.update(overrides)
    return raw


def _declaration(**overrides: Any) -> SpecialistDeclaration:
    return SpecialistDeclaration.parse(_raw(**overrides))


def _record(**overrides: Any) -> SpecialistInstallRecord:
    base = SpecialistInstallRecord(
        package_digest="pkg" + "0" * 61,  # the installer's framing; never parsed here
        declaration=_declaration(),
        install_root="/staging/refactor-pro",
        publisher_key_id="publisher:alpha",
        signature_algorithm="ed25519",
    )
    overrides.setdefault("declaration", base.declaration)
    overrides.setdefault("package_digest", base.package_digest)
    overrides.setdefault("install_root", base.install_root)
    overrides.setdefault("publisher_key_id", base.publisher_key_id)
    overrides.setdefault("signature_algorithm", base.signature_algorithm)
    return SpecialistInstallRecord(**overrides)


class _FakeRegistry:
    """The SpecialistInstallRegistry surface over an in-memory dict."""

    def __init__(self, *records: SpecialistInstallRecord) -> None:
        self._records = {record.package_digest: record for record in records}
        self._revoked: set[str] = set()
        self.events: list[tuple[str, str]] = []

    def record_for_package(self, package_digest: str) -> SpecialistInstallRecord | None:
        return self._records.get(package_digest)

    def records_for_manifest(
        self, subagent_manifest_id: str
    ) -> tuple[SpecialistInstallRecord, ...]:
        return tuple(
            record
            for record in self._records.values()
            if record.manifest_id == subagent_manifest_id
        )

    def is_revoked(self, package_digest: str) -> bool:
        return package_digest in self._revoked

    def record_revocation(self, package_digest: str, reason: str) -> None:
        self._revoked.add(package_digest)
        self.events.append((package_digest, reason))


class _FakeArtifacts:
    """The ArtifactDigestBoundary: returns the one digest it was given."""

    def __init__(self, digest: str = _IMPL_DIGEST) -> None:
        self.digest = digest
        self.calls: list[tuple[str, str]] = []

    def implementation_digest(self, install_root: str, entrypoint: str) -> str:
        self.calls.append((install_root, entrypoint))
        return self.digest


class _SpyTokens:
    """A TokenMintingBoundary over a real ledger, recording minted claims."""

    def __init__(self) -> None:
        self.ledger = TokenLedger(clock=lambda: 1_000.0)
        self.minted: list[RunScopedTokenClaims] = []

    def mint(self, claims: RunScopedTokenClaims) -> Any:
        self.minted.append(claims)
        return self.ledger.mint(claims)

    def revoke_run(self, run_id: uuid.UUID) -> int:
        return self.ledger.revoke_run(run_id)


class _FakeAdapter:
    """A SubagentAdapter standing in for one harness kind's executor."""

    def __init__(self, tier: str = "T2") -> None:
        self.tier = tier
        self.contexts: list[InvocationContext] = []

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        self.contexts.append(ctx)
        return InvocationResult(
            outcome=InvocationOutcome.COMPLETED,
            evidence_tier_achieved=self.tier,
            result_text="done",
        )


def _manifest(**overrides: Any) -> SubagentManifest:
    kwargs: dict[str, Any] = {
        "id": "refactor_pro",
        "version": "1.0.0",
        "capabilities": frozenset({"refactor"}),
        "harness_kind": "internal",
        "mediation_mode": "in-process",
        "evidence_tier": "T2",
        "resume": "ledger-replay",
        "write_scope": frozenset({"workspace"}),
        "env_allowlist": frozenset(),
        "known_bypass_paths": frozenset(),
        "expertise": "labelled",
    }
    kwargs.update(overrides)
    return SubagentManifest(**kwargs)


def _mandate(**overrides: Any) -> DispatchMandate:
    base = DispatchMandate(
        policy=PolicyProfile.WORKSPACE_WRITE,
        allowed_write_scope=frozenset({"workspace"}),
        budget_remaining=5,
    )
    return replace(base, **overrides)


def _ctx(
    manifest: SubagentManifest | None = None,
    *,
    kind: AdapterKind = AdapterKind.INTERNAL,
    mandate: Any | None = None,
    parent_task_id: str | None = None,
) -> InvocationContext:
    return InvocationContext(
        invocation_id="inv-1",
        correlation_id="corr-1",
        parent_task_id=parent_task_id or str(uuid.uuid4()),
        child_task_id="child-1",
        manifest=manifest or _manifest(),
        mandate=mandate or _mandate(),
        obligations=EnforcementObligations(
            wall_clock_limit_s=60,
            wall_clock_enforced_by="paa",
            spend_cap=None,
            spend_enforced_by="paa",
        ),
        adapter_kind=kind,
        task_prompt="refactor the module",
        timeout_s=60,
    )


def _runtime(
    registry: _FakeRegistry | None = None,
    artifacts: _FakeArtifacts | None = None,
    tokens: _SpyTokens | None = None,
    **overrides: Any,
) -> SpecialistRuntime:
    return SpecialistRuntime(
        install_registry=registry or _FakeRegistry(),
        artifact_digests=artifacts or _FakeArtifacts(),
        tokens=tokens or _SpyTokens(),
        **overrides,
    )


class TestExactDigestResolution:
    """§7.4's first sentence: resolution is by exact digest, never a name."""

    def test_resolution_by_exact_package_digest_binds_everything(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        resolved = _runtime(registry).resolve(
            "refactor_pro", package_digest=record.package_digest
        )
        assert isinstance(resolved, ResolvedSpecialist)
        assert resolved.package_name == "refactor-pro"
        assert resolved.package_version == "1.2.0"
        assert resolved.package_digest == record.package_digest
        assert resolved.declaration_digest == record.declaration_digest
        assert resolved.content_digest == _IMPL_DIGEST
        assert resolved.publisher_key_id == "publisher:alpha"
        assert resolved.signature_algorithm == "ed25519"
        assert resolved.manifest_id == "refactor_pro"
        assert resolved.manifest_version == "1.0.0"
        assert resolved.declaration is record.declaration
        assert resolved.record is record

    def test_resolution_by_exact_manifest_digest(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        resolved = _runtime(registry).resolve(
            "refactor_pro", manifest_digest=record.declaration_digest
        )
        assert resolved.package_digest == record.package_digest

    def test_a_name_only_lookup_is_refused(self) -> None:
        registry = _FakeRegistry(_record())
        with pytest.raises(PaaError) as excinfo:
            _runtime(registry).resolve("refactor_pro")
        assert excinfo.value.details["reason"] == RESOLUTION_REQUIRES_DIGEST

    def test_an_unknown_package_digest_refuses(self) -> None:
        registry = _FakeRegistry(_record())
        with pytest.raises(PaaError) as excinfo:
            _runtime(registry).resolve("refactor_pro", package_digest="f" * 64)
        assert excinfo.value.details["reason"] == UNKNOWN_PACKAGE

    def test_a_package_bound_to_another_manifest_refuses(self) -> None:
        record = _record()
        with pytest.raises(PaaError) as excinfo:
            _runtime(_FakeRegistry(record)).resolve(
                "some_other_manifest", package_digest=record.package_digest
            )
        assert excinfo.value.details["reason"] == MANIFEST_DIGEST_MISMATCH

    def test_a_disagreeing_manifest_digest_refuses(self) -> None:
        record = _record()
        with pytest.raises(PaaError) as excinfo:
            _runtime(_FakeRegistry(record)).resolve(
                "refactor_pro",
                package_digest=record.package_digest,
                manifest_digest=_OTHER_DIGEST,
            )
        assert excinfo.value.details["reason"] == MANIFEST_DIGEST_MISMATCH

    def test_a_manifest_digest_matching_no_record_refuses(self) -> None:
        registry = _FakeRegistry(_record())
        with pytest.raises(PaaError) as excinfo:
            _runtime(registry).resolve("refactor_pro", manifest_digest=_OTHER_DIGEST)
        assert excinfo.value.details["reason"] == UNKNOWN_PACKAGE

    def test_a_malformed_manifest_digest_refuses(self) -> None:
        with pytest.raises(PaaError) as excinfo:
            _runtime(_FakeRegistry(_record())).resolve(
                "refactor_pro", manifest_digest="not-a-digest"
            )
        assert excinfo.value.details["reason"] == UNKNOWN_PACKAGE

    def test_two_records_under_one_manifest_digest_refuse_ambiguously(self) -> None:
        declaration = _declaration()
        registry = _FakeRegistry(
            _record(package_digest="a" * 64, declaration=declaration),
            _record(package_digest="b" * 64, declaration=declaration),
        )
        with pytest.raises(PaaError) as excinfo:
            _runtime(registry).resolve(
                "refactor_pro", manifest_digest=record_digest(declaration)
            )
        assert excinfo.value.details["reason"] == AMBIGUOUS_RESOLUTION

    def test_a_revoked_package_refuses_resolution(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        runtime = _runtime(registry)
        runtime.revoke(record.package_digest, reason="operator key rotation")
        with pytest.raises(PaaError) as excinfo:
            runtime.resolve("refactor_pro", package_digest=record.package_digest)
        assert excinfo.value.details["reason"] == REVOKED


def record_digest(declaration: SpecialistDeclaration) -> str:
    """The manifest digest a record computes — the test-side mirror."""
    import hashlib as _hashlib

    return _hashlib.sha256(declaration.canonical()).hexdigest()


class TestArtifactVerification:
    """§7.4's second sentence: the disk must still be the approved artifact."""

    def test_the_staged_artifact_matching_the_approved_digest_verifies(self) -> None:
        record = _record()
        artifacts = _FakeArtifacts(_IMPL_DIGEST)
        resolved = _runtime(artifacts=artifacts).verify_installed_artifact(record)
        assert resolved.package_digest == record.package_digest
        # The boundary read exactly the staged location and entrypoint.
        assert artifacts.calls == [(record.install_root, "impl/main.py")]

    def test_a_replaced_implementation_refuses_as_artifact_drift(self) -> None:
        record = _record()
        artifacts = _FakeArtifacts(_OTHER_DIGEST)
        with pytest.raises(PaaError) as excinfo:
            _runtime(artifacts=artifacts).verify_installed_artifact(record)
        assert excinfo.value.details["reason"] == ARTIFACT_DRIFT
        assert excinfo.value.details["approved"] == _IMPL_DIGEST
        assert excinfo.value.details["observed"] == _OTHER_DIGEST

    def test_start_refuses_a_drifted_artifact_before_any_adapter_runs(self) -> None:
        record = _record()
        adapter = _FakeAdapter()
        runtime = _runtime(
            registry=_FakeRegistry(record),
            artifacts=_FakeArtifacts(_OTHER_DIGEST),
            tokens=_SpyTokens(),
        )
        runtime.register_adapter(AdapterKind.INTERNAL, adapter)
        with pytest.raises(PaaError) as excinfo:

            asyncio.run(runtime.start(record, _ctx()))
        assert excinfo.value.details["reason"] == ARTIFACT_DRIFT
        assert adapter.contexts == []  # nothing ran


class TestDeclaredAdapterStart:
    """§7.4's third sentence: start only through the declared runtime adapter."""

    def test_start_runs_through_the_declared_harness_adapter(self) -> None:
        record = _record()
        internal = _FakeAdapter()
        command = _FakeAdapter()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=_SpyTokens())
        runtime.register_adapter(AdapterKind.INTERNAL, internal)
        runtime.register_adapter(AdapterKind.COMMAND, command)

        result = asyncio.run(runtime.start(record, _ctx()))
        assert result.outcome is InvocationOutcome.COMPLETED
        assert internal.contexts != []  # the declared kind's adapter ran
        assert command.contexts == []

    def test_a_context_naming_another_harness_refuses(self) -> None:
        record = _record()  # declares internal
        runtime = _runtime(registry=_FakeRegistry(record), tokens=_SpyTokens())
        runtime.register_adapter(AdapterKind.COMMAND, _FakeAdapter())

        with pytest.raises(PaaError) as excinfo:
            asyncio.run(runtime.start(record, _ctx(kind=AdapterKind.COMMAND)))
        assert excinfo.value.details["reason"] == HARNESS_MISMATCH

    def test_an_unknown_harness_kind_refuses(self) -> None:
        record = _record(declaration=_declaration(harness_kind="docker"))
        runtime = _runtime(registry=_FakeRegistry(record), tokens=_SpyTokens())

        with pytest.raises(PaaError) as excinfo:
            asyncio.run(runtime.start(record, _ctx()))
        assert excinfo.value.details["reason"] == HARNESS_UNSUPPORTED

    def test_a_context_bound_to_another_manifest_refuses(self) -> None:
        record = _record()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=_SpyTokens())
        runtime.register_adapter(AdapterKind.INTERNAL, _FakeAdapter())

        with pytest.raises(PaaError) as excinfo:
            asyncio.run(runtime.start(record, _ctx(manifest=_manifest(id="worker"))))
        assert excinfo.value.details["reason"] == MANIFEST_BINDING_MISMATCH

    def test_a_kind_nobody_registered_refuses_before_anything_is_minted(self) -> None:
        record = _record()  # internal; no adapter registered
        tokens = _SpyTokens()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=tokens)

        with pytest.raises(PaaError) as excinfo:
            asyncio.run(runtime.start(record, _ctx()))
        assert excinfo.value.details["reason"] == ADAPTER_NOT_REGISTERED
        # The adapter lookup runs BEFORE the token mint: an unregistered
        # kind leaves no orphan ledger row behind.
        assert tokens.minted == []

    def test_start_refuses_a_revoked_package(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        runtime = _runtime(registry=registry, tokens=_SpyTokens())
        runtime.register_adapter(AdapterKind.INTERNAL, _FakeAdapter())
        runtime.revoke(record.package_digest, reason="revoked mid-flight")

        with pytest.raises(PaaError) as excinfo:
            asyncio.run(runtime.start(record, _ctx()))
        assert excinfo.value.details["reason"] == REVOKED

    def test_the_attested_tier_never_exceeds_the_declaration_cap(self) -> None:
        record = _record()  # evidence_tier_cap T2
        adapter = _FakeAdapter(tier="T3")  # claims contained-tier evidence
        runtime = _runtime(registry=_FakeRegistry(record), tokens=_SpyTokens())
        runtime.register_adapter(AdapterKind.INTERNAL, adapter)

        result = asyncio.run(runtime.start(record, _ctx()))
        assert result.evidence_tier_achieved == "T2"

    def test_a_factory_serves_a_per_invocation_internal_adapter(self) -> None:
        record = _record()
        adapters: list[_FakeAdapter] = []
        runtime = _runtime(registry=_FakeRegistry(record), tokens=_SpyTokens())
        runtime.register_adapter_factory(
            AdapterKind.INTERNAL, lambda: adapters.append(_FakeAdapter()) or adapters[-1]
        )

        asyncio.run(runtime.start(record, _ctx()))
        assert len(adapters) == 1


class TestTheRunScopedFacade:
    """The §6.2/§6.3 facade: host-minted facts only, requests intersected."""

    def test_token_claims_carry_package_identity_digests_run_and_correlation(
        self,
    ) -> None:
        record = _record()
        tokens = _SpyTokens()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=tokens)
        ctx = _ctx()
        runtime.mint_run_token(record, ctx)
        claims = tokens.minted[0]
        assert claims.package_id == "refactor-pro"
        assert claims.package_version == "1.2.0"
        assert claims.package_digest == record.package_digest
        assert claims.declaration_digest == record.declaration_digest
        assert claims.correlation_id == "corr-1"
        assert claims.run_id == uuid.UUID(ctx.parent_task_id)
        assert claims.allowed_subagent_manifests == frozenset()

    def test_granted_capabilities_are_the_admitted_grant_intersected_with_the_requests(
        self,
    ) -> None:
        record = _record()  # requests {"refactor", "workspace-write"}
        tokens = _SpyTokens()
        adapter = _FakeAdapter()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=tokens)
        runtime.register_adapter(AdapterKind.INTERNAL, adapter)
        # The mandate delegated only "refactor" — the extra declared
        # request never widens the grant (§7.2's closing rule).
        mandate = _mandate(
            delegated_write_domains_expressed=True,
            delegated_write_domains=frozenset({"workspace"}),
            delegated_capabilities=frozenset({"refactor"}),
        )
        asyncio.run(runtime.start(record, _ctx(mandate=mandate)))
        claims = tokens.minted[0]
        assert claims.capabilities == frozenset({"refactor"})
        assert claims.allowed_effects == frozenset({"workspace"})
        # The DELIVERED context carries the same narrowed grant — the
        # child exercises the ∩ set, not the raw mandate or declaration.
        delivered = adapter.contexts[0]
        assert delivered.granted_capabilities == frozenset({"refactor"})
        assert delivered.granted_effects == frozenset({"workspace"})
        # The §5.4 mandate facts stay intact on the delivered context.
        assert delivered.mandate.delegated_capabilities == frozenset({"refactor"})
        assert delivered.mandate.delegated_write_domains == frozenset({"workspace"})

    def test_an_over_broad_declaration_under_a_read_only_mandate_grants_nothing(
        self,
    ) -> None:
        record = _record()  # declares write scope {"workspace"}
        tokens = _SpyTokens()
        adapter = _FakeAdapter()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=tokens)
        runtime.register_adapter(AdapterKind.INTERNAL, adapter)
        # No delegated authority expressed; the admitted grant is the
        # read-only posture's empty write scope and the manifest's own
        # capabilities — the declaration's write request intersects to
        # nothing, so the granted effect set is empty.
        asyncio.run(
            runtime.start(
                record, _ctx(mandate=_mandate(allowed_write_scope=frozenset()))
            )
        )
        claims = tokens.minted[0]
        assert claims.allowed_effects == frozenset()
        assert claims.capabilities == frozenset({"refactor"})
        # The DELIVERED context is narrowed the same way: the child sees
        # an empty effect grant and only the intersected capabilities,
        # even though its manifest and mandate say more.
        delivered = adapter.contexts[0]
        assert delivered.granted_effects == frozenset()
        assert delivered.granted_capabilities == frozenset({"refactor"})
        assert delivered.mandate.allowed_write_scope == frozenset()

    def test_start_delivers_the_narrowed_grant_and_the_orchestrator_path_stays_none(
        self,
    ) -> None:
        """The narrowing is a specialist-path fact, not a ctx rewrite.

        A context that never went through the runtime (the orchestrator's
        W2 path) keeps the additive fields ``None`` — every existing
        construction is unchanged — while the runtime's delivered copy
        carries exactly the ∩ grant and nothing else changed.
        """
        record = _record()
        adapter = _FakeAdapter()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=_SpyTokens())
        runtime.register_adapter(AdapterKind.INTERNAL, adapter)
        ctx = _ctx()
        assert ctx.granted_capabilities is None  # W2 path untouched
        assert ctx.granted_effects is None
        asyncio.run(runtime.start(record, ctx))
        delivered = adapter.contexts[0]
        # The mandate's own grant admits both "refactor" and the
        # manifest's capabilities; the declaration requests
        # {"refactor", "workspace-write"} — the ∩ is capabilities
        # {"refactor"} and effects {"workspace"}.
        assert delivered.granted_capabilities == frozenset({"refactor"})
        assert delivered.granted_effects == frozenset({"workspace"})
        # One derivation, everything else byte-identical: same mandate
        # facts, same identity, same obligations.
        assert delivered.mandate is ctx.mandate
        assert delivered.manifest is ctx.manifest
        assert delivered.obligations is ctx.obligations
        assert delivered.invocation_id == ctx.invocation_id
        assert delivered.env_release == ctx.env_release

    def test_a_non_parseable_parent_task_refuses_the_run_scope(self) -> None:
        record = _record()
        tokens = _SpyTokens()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=tokens)
        with pytest.raises(PaaError) as excinfo:
            runtime.mint_run_token(record, _ctx(parent_task_id="not-a-uuid"))
        assert excinfo.value.details["reason"] == RUN_ID_REQUIRED
        assert tokens.minted == []

    def test_claims_expire_on_the_injected_clock_plus_the_ttl(self) -> None:
        record = _record()
        tokens = _SpyTokens()
        runtime = _runtime(
            registry=_FakeRegistry(record),
            tokens=tokens,
            token_ttl_s=120.0,
            clock=lambda: 1_000.0,
        )
        ctx = _ctx()
        runtime.mint_run_token(record, ctx)
        assert tokens.minted[0].expires_at == 1_000.0 + 120.0

    def test_start_registers_the_token_with_the_boundary(self) -> None:
        record = _record()
        tokens = _SpyTokens()
        runtime = _runtime(registry=_FakeRegistry(record), tokens=tokens)
        runtime.register_adapter(AdapterKind.INTERNAL, _FakeAdapter())

        asyncio.run(runtime.start(record, _ctx()))
        assert len(tokens.minted) == 1

    def test_the_real_token_ledger_satisfies_the_mint_boundary(self) -> None:
        # The structural pin: the Wave 3 ledger is the production boundary.
        pinned: TokenMintingBoundary = _as_token_boundary(TokenLedger())
        assert pinned is not None


class TestRevocation:
    """§7.4's tail: revocation blocks new dispatches, never rewrites evidence."""

    def test_revoke_records_one_additive_event(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        runtime = _runtime(registry=registry)
        runtime.revoke(record.package_digest, reason="key rotated")
        assert registry.events == [(record.package_digest, "key rotated")]

    def test_revocation_never_rewrites_the_record_or_its_evidence(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        runtime = _runtime(registry=registry)
        before_record = record
        before_evidence = record.gate_evidence
        before_declaration = record.declaration
        runtime.revoke(record.package_digest, reason="key rotated")
        # The frozen record is untouched: same object, same declaration,
        # same evidence rows — revocation is an event beside them.
        assert record is before_record
        assert record.gate_evidence is before_evidence
        assert record.declaration is before_declaration
        assert registry.record_for_package(record.package_digest) == before_record

    def test_revoke_run_revokes_the_runs_tokens_through_the_boundary(self) -> None:
        run_id = uuid.uuid4()
        tokens = _SpyTokens()
        claims = RunScopedTokenClaims(
            package_id="refactor-pro",
            package_version="1.2.0",
            package_digest="p" * 64,
            declaration_digest="d" * 64,
            run_id=run_id,
            correlation_id="corr-1",
            capabilities=frozenset({"refactor"}),
            allowed_effects=frozenset(),
            allowed_subagent_manifests=frozenset(),
            expires_at=2_000.0,
        )
        tokens.ledger.mint(claims)
        runtime = _runtime(tokens=tokens)
        assert runtime.revoke_run(run_id) == 1
        rows: tuple[TokenEvidence, ...] = tokens.ledger.evidence_records()
        assert rows[0].revoked is True

    def test_terminate_policy_follows_the_declaration_resume_policy(self) -> None:
        assert _runtime().terminate_policy(_record()) == PARK
        assert _runtime().terminate_policy(
            _record(declaration=_declaration(resume_policy="none"))
        ) == TERMINATE

    def test_revoke_without_a_digest_refuses(self) -> None:
        with pytest.raises(PaaError):
            _runtime().revoke("")

    def test_revoking_an_unregistered_digest_refuses(self) -> None:
        """A revocation names something that was installed: a digest with
        no install record refuses UNKNOWN_PACKAGE instead of silently
        recording a no-op that would read in the journal as a real
        revocation."""
        registry = _FakeRegistry(_record())
        runtime = _runtime(registry=registry)
        with pytest.raises(PaaError) as excinfo:
            runtime.revoke("f" * 64, reason="typo'd digest")
        assert excinfo.value.details["reason"] == UNKNOWN_PACKAGE
        assert registry.events == []  # nothing was recorded

    def test_re_revoking_an_installed_digest_stays_idempotent(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        runtime = _runtime(registry=registry)
        runtime.revoke(record.package_digest, reason="first")
        runtime.revoke(record.package_digest, reason="second")
        assert registry.is_revoked(record.package_digest)
        assert [reason for _, reason in registry.events] == ["first", "second"]


class TestTheDispatchTrustBoundary:
    """The registry-backed boundary dispatch's gate 10 consults."""

    def test_the_verdicts_answer_known_revoked_and_binding(self) -> None:
        record = _record()
        registry = _FakeRegistry(record)
        boundary = RegistryPackageTrustBoundary(registry=registry)
        assert boundary.package_trust(
            record.package_digest, "refactor_pro", "1.0.0"
        ) == PackageTrustVerdict(
            known=True, revoked=False, manifest_binding_matches=True
        )
        registry.record_revocation(record.package_digest, "reason")
        assert boundary.package_trust(
            record.package_digest, "refactor_pro", "1.0.0"
        ).revoked is True
        assert boundary.package_trust(
            record.package_digest, "refactor_pro", "2.0.0"
        ).manifest_binding_matches is False
        assert boundary.package_trust("f" * 64, "refactor_pro", "1.0.0") == (
            PackageTrustVerdict(
                known=False, revoked=False, manifest_binding_matches=False
            )
        )

    def test_the_registry_boundary_satisfies_the_dispatch_protocol(self) -> None:
        from paa.agents.dispatch import PackageTrustBoundary

        boundary: PackageTrustBoundary = RegistryPackageTrustBoundary(
            registry=_FakeRegistry(_record())
        )
        assert boundary.package_trust("x" * 64, "m", "1") is not None


class TestNoDirectAuthoritySurface:
    """§7.4: no package gets direct store, policy, filesystem or broker access.

    The structural fact, asserted: the runtime exposes no attribute whose
    name or type is a store, a policy agent, a sandbox, a workspace path
    or a credential broker — its only filesystem-shaped collaborator is
    the digest boundary, whose answer is a digest string.
    """

    def test_the_runtime_holds_no_store_policy_or_path_handle(self) -> None:
        runtime = _runtime(registry=_FakeRegistry(_record()))
        for name in ("ledger", "ledger_store", "policy", "sandbox", "workspace",
                     "credentials", "credential_broker", "store"):
            assert not hasattr(runtime, name)
        assert isinstance(runtime._artifact_digests.digest, str)  # digest in, digest out



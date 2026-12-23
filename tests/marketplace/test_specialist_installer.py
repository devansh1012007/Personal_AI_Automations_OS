"""The specialist installer: the §7.3 flow end to end, and every refusal.

The acceptance matrix is the interop spec's §7.5, first six bullets: a
valid trusted Ed25519 package installs; invalid signature, unknown
signer, HMAC-only fallback, digest mismatch, traversal, unsupported ABI,
untrusted dependency, over-broad permission and failed smoke all refuse
with their named code; an update changes the digest and reruns every
gate; a failed install leaves no active registry row and no orphaned
executable. No network, no model, and the only key material is what
:mod:`paa.marketplace.signing` generates in-process.

Minimal installs SKIP this suite, honestly: the trusted lane signs and
verifies real Ed25519 packages, and on a minimal install (no
``cryptography``) the signing backend is the HMAC dev fallback —
``signing_is_secure()`` is False — so the installer fails closed on
every trusted installation (§7.1) and these rows would honestly fail
rather than pass. The same line tests/evals/test_matrix.py takes for
its verifying bundles: a suite that cannot run truthfully on a shape
states that instead of turning the shape into failures.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "cryptography",
    reason="the trusted-lane installer gates need real Ed25519 (the attest extra)",
)

from paa.improve.gate import DECISION_APPROVED, DECISION_REJECTED, HumanDecision
from paa.marketplace.package import PackageManifest, SkillPackage
from paa.marketplace.signing import generate_keypair, sign
from paa.marketplace.specialist_installer import (
    _SPECIALIST_REGISTRY_DDL,
    REVIEW_ARTIFACT_NAME,
    ROUTING_TRUST_THRESHOLD,
    SPECIALIST_REGISTRY_TABLE,
    RoutingEvidence,
    SpecialistCapabilityReview,
    SpecialistInstaller,
    SpecialistInstallOutcome,
    SpecialistRefusal,
    SpecialistReviewApprover,
    _bare_digest,
    _payload_digest,
)
from paa.marketplace.specialist_package import (
    MANIFEST_SCHEMA_VERSION,
    SpecialistDeclaration,
)
from paa.sandbox.base import IsolationLevel
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner

#: The v1 smoke contract's pass bar: the entrypoint resolves and exits 0.
_ENTRYPOINT = b"import sys\n\nsys.exit(0)\n"
_FAILING_ENTRYPOINT = b"import sys\n\nsys.exit(3)\n"

#: The (name, version) the happy path installs; refusals reuse it.
_NAME = "demo.specialist"
_VERSION = "1.0.0"

#: The §7.3 gates in flow order — the ten gates that can refuse.
_GATES = [
    "signature",
    "content_hash",
    "declaration",
    "compatibility",
    "ast_scan",
    "permissions",
    "smoke_test",
    "harness_conformance",
    "routing_evidence",
    "capability_review",
]

#: Plus the registration record the row carries after them.
_GATE_SEQUENCE = [*_GATES, "register"]


# -- the package builder -----------------------------------------------------


def _payload(entrypoint: bytes = _ENTRYPOINT) -> dict[str, bytes]:
    """The implementation files, before the declaration is added."""
    return {
        "main.py": entrypoint,
        "impl.py": b"def run(q):\n    return q\n",
    }


def _declaration_dict(
    files: dict[str, bytes], *, name: str = _NAME, version: str = _VERSION, **over: object
) -> dict[str, Any]:
    """A valid closed declaration over ``files``.

    The content digest covers the payload EXCLUDING the declaration
    member itself — a digest over bytes that carry it would be
    self-referential, so the installer's framing is the one a publisher
    can actually produce.
    """
    payload = {n: b for n, b in files.items() if n != "specialist.json"}
    base: dict[str, Any] = {
        "package_name": name,
        "package_version": version,
        "content_digest": _payload_digest(payload),
        "publisher_key_id": "test-key-1",
        "signature_algorithm": "ed25519",
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "implementation_entrypoint": "main.py",
        "runtime_range": f">={sys.version_info.major}.{sys.version_info.minor}",
        "subagent_manifest_id": name,
        "subagent_manifest_version": "1.0.0",
        "declared_capabilities": ["echo"],
        "harness_kind": "internal",
        "mediation_mode": "none",
        "evidence_tier_cap": "T1",
        "known_bypass_paths": [],
        "write_scope": [],
        "env_allowlist": [],
        "required_permissions": [],
        "resume_policy": "none",
        "idempotency_semantics": "at-most-once per invocation id",
        "eval_corpus_version": "0.1.0",
        "eval_min_score": 0.95,
    }
    base.update(over)
    return base


def _package(
    private_b64: str,
    public_b64: str,
    *,
    name: str = _NAME,
    version: str = _VERSION,
    entrypoint: bytes = _ENTRYPOINT,
    extra_files: dict[str, bytes] | None = None,
    kind: str = "specialist",
    **decl_over: object,
) -> SkillPackage:
    """A signed specialist ``.paapkg``, built the way a publisher would."""
    files = _payload(entrypoint)
    if extra_files:
        files.update(extra_files)
    declaration = _declaration_dict(files, name=name, version=version, **decl_over)
    files["specialist.json"] = json.dumps(declaration).encode("utf-8")
    manifest = PackageManifest(
        package_name=name,
        version=version,
        kind=kind,
        publisher="acme",
        description="a demo specialist",
        entrypoints=["main.py"],
        required_permissions=[],
        publisher_key=public_b64,
        content_hash=SkillPackage.hash_files(files),
    )
    manifest.signature = sign(manifest.signing_bytes(), private_b64)
    return SkillPackage(manifest, files)


async def _trust_key(db: Database, public_key: str) -> None:
    from paa.storage.relational.database import to_iso, utc_now

    await db.execute(
        "INSERT INTO marketplace_trusted_keys "
        "(key_id, public_key, owner, added_at) VALUES (?,?,?,?) "
        "ON CONFLICT(key_id) DO UPDATE SET public_key = excluded.public_key, "
        "owner = excluded.owner, added_at = excluded.added_at",
        ("test-key-1", public_key, "acme", to_iso(utc_now())),
    )


def _human_approver(
    *, decision: str = DECISION_APPROVED, approver_kind: str = "human"
) -> SpecialistReviewApprover:
    """A scripted decision seam. The real reviewer is a human; the seam is
    what a test wires instead of a terminal."""

    async def approve(review: SpecialistCapabilityReview) -> HumanDecision:
        return HumanDecision(
            decision=decision,
            approver_kind=approver_kind,
            approver_id="operator-1",
            note="scripted",
        )

    return approve


async def _row(db: Database, name: str = _NAME, version: str = _VERSION) -> Any:
    await db.execute(_SPECIALIST_REGISTRY_DDL)
    return await db.fetch_one(
        f"SELECT * FROM {SPECIALIST_REGISTRY_TABLE} "
        "WHERE package_name = ? AND version = ?",
        (name, version),
    )


async def _row_count(db: Database) -> int:
    await db.execute(_SPECIALIST_REGISTRY_DDL)
    row = await db.fetch_one(
        f"SELECT COUNT(*) AS n FROM {SPECIALIST_REGISTRY_TABLE}"
    )
    return int(row["n"]) if row is not None else 0


# -- the happy path ------------------------------------------------------------


class TestTheHappyPath:
    async def test_a_trusted_ed25519_package_installs(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=_human_approver(),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))

        assert report.installed, report.reason
        assert report.refusal_code is None
        assert report.outcome is SpecialistInstallOutcome.INSTALLED
        assert report.signature_state.value == "valid"
        # Every §7.3 gate ran, in order, plus the registration record.
        assert report.passed_gates == _GATES
        assert [e.gate for e in report.gate_evidence] == _GATE_SEQUENCE
        assert all(e.passed for e in report.gate_evidence)
        # An unevaluated capability installs as an unproven claim — the
        # honest default, never trusted routing.
        assert report.routing_status == "unproven_claim"
        assert report.decision is not None
        assert report.decision.approver_kind == "human"

    async def test_the_row_records_digests_signer_and_full_evidence(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64)
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=_human_approver(),
        )
        report = await installer.install(package)

        row = await _row(db)
        assert row is not None
        # The C1 digest column: the row persists the .paapkg digest — the
        # resolution/revocation/gate-10 key — in the bare shape the manifest
        # layer consults with, not the framed ``v2:`` spelling.
        assert row["package_digest"] == _bare_digest(report.package_digest)
        assert len(row["package_digest"]) == 64
        declaration = SpecialistDeclaration.parse(
            json.loads(row["declaration"])
        )
        assert row["content_digest"] == declaration.content_digest
        assert row["manifest_digest"] == hashlib.sha256(
            declaration.canonical()
        ).hexdigest()
        assert row["manifest_digest"] == report.manifest_digest
        assert row["publisher_key_id"] == "test-key-1"
        assert row["publisher_key"] == kp.public_b64
        assert row["routing_status"] == "unproven_claim"
        assert row["signature_state"] == "valid"
        evidence = json.loads(row["gate_evidence"])
        assert [e["gate"] for e in evidence] == _GATE_SEQUENCE
        # The review the human gave travels with the row it cleared.
        assert json.loads(row["install_evidence"])["review"]["decision"][
            "approver_kind"
        ] == "human"
        # The staged tree holds the gated bytes plus the review artifact.
        staged = tmp_path / "home" / "specialists" / "installed" / _NAME / _VERSION
        assert report.staged == staged
        assert (staged / "main.py").read_bytes() == _ENTRYPOINT
        assert (staged / REVIEW_ARTIFACT_NAME).is_file()

    async def test_a_capability_within_the_mandate_installs_and_records_the_ask(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64, write_scope=["worktree"])
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            mandate_permissions=frozenset({"worktree"}),
            approver=_human_approver(),
        )
        report = await installer.install(package)
        assert report.installed, report.reason
        permission_evidence = next(
            e for e in report.gate_evidence if e.gate == "permissions"
        )
        # The REQUEST is recorded verbatim — recorded, not granted (§7.2).
        assert "worktree" in permission_evidence.detail


# -- the refusal matrix (§7.5) ---------------------------------------------------


class TestTheRefusalMatrix:
    async def _install(
        self,
        tmp_path: Path,
        db: Database,
        package: SkillPackage,
        *,
        trusted_key: bool = True,
        **over: Any,
    ) -> Any:
        kp_public = package.manifest.publisher_key
        if trusted_key:
            await _trust_key(db, kp_public)
        sandbox = over.pop("sandbox", SubprocessSandbox())
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=sandbox,
            home=tmp_path / "home",
            approver=_human_approver(),
            **over,
        )
        return await installer.install(package)

    async def test_an_invalid_signature_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64)
        package.manifest.signature = sign(b"other bytes", kp.private_b64)
        report = await self._install(tmp_path, db, package)
        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.SIGNATURE_INVALID
        assert report.refused_at == "signature"
        assert await _row_count(db) == 0

    async def test_an_unknown_signer_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        # The signature is real; the key is simply not in the trust store.
        package = _package(kp.private_b64, kp.public_b64)
        report = await self._install(tmp_path, db, package, trusted_key=False)
        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.SIGNER_UNTRUSTED

    async def test_an_unsigned_package_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64)
        package.manifest.signature = ""
        report = await self._install(tmp_path, db, package)
        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.SIGNATURE_MISSING

    async def test_the_hmac_fallback_fails_closed(
        self, tmp_path: Path, db: Database, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64)
        monkeypatch.setattr(
            "paa.marketplace.specialist_installer.signing_is_secure",
            lambda: False,
        )
        report = await self._install(tmp_path, db, package)
        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.SIGNING_INSECURE
        # §7.1, pinned: there is no unsigned-install opt-in on this path.
        assert await _row_count(db) == 0

    async def test_a_declaration_with_a_non_ed25519_algorithm_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(
            kp.private_b64, kp.public_b64, signature_algorithm="hmac-sha256"
        )
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.SIGNING_INSECURE

    async def test_a_digest_mismatch_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64, content_digest="b" * 64)
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.DIGEST_MISMATCH
        assert report.refused_at == "declaration"

    async def test_a_traversal_member_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(
            kp.private_b64, kp.public_b64, extra_files={"../evil.py": b"evil"}
        )
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.MEMBER_UNSAFE

    async def test_an_off_contract_declaration_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        files = _payload()
        declaration = _declaration_dict(files)
        declaration["grants_itself"] = "everything"
        files["specialist.json"] = json.dumps(declaration).encode("utf-8")
        manifest = PackageManifest(
            package_name=_NAME,
            version=_VERSION,
            kind="specialist",
            publisher="acme",
            entrypoints=["main.py"],
            publisher_key=kp.public_b64,
            content_hash=SkillPackage.hash_files(files),
        )
        manifest.signature = sign(manifest.signing_bytes(), kp.private_b64)
        report = await self._install(tmp_path, db, SkillPackage(manifest, files))
        assert report.refusal_code is SpecialistRefusal.DECLARATION_INVALID

    async def test_an_identity_mismatch_between_manifest_and_declaration_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        # The manifest names 2.0.0, the declaration 1.0.0 — and the manifest
        # is signed over exactly what it names, so the mismatch survives to
        # the identity check instead of dying at the signature gate.
        files = _payload()
        declaration = _declaration_dict(files)
        files["specialist.json"] = json.dumps(declaration).encode("utf-8")
        manifest = PackageManifest(
            package_name=_NAME,
            version="2.0.0",
            kind="specialist",
            publisher="acme",
            entrypoints=["main.py"],
            publisher_key=kp.public_b64,
            content_hash=SkillPackage.hash_files(files),
        )
        manifest.signature = sign(manifest.signing_bytes(), kp.private_b64)
        report = await self._install(tmp_path, db, SkillPackage(manifest, files))
        assert report.refusal_code is SpecialistRefusal.IDENTITY_MISMATCH

    async def test_an_unsupported_abi_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64, runtime_range=">=99.0")
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.RUNTIME_UNSUPPORTED
        assert report.refused_at == "compatibility"

    async def test_an_unparseable_runtime_range_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64, runtime_range="3.12")
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.RUNTIME_UNSUPPORTED

    async def test_a_requires_paa_floor_above_the_facade_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64, requires_paa=">=99.0")
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.REQUIRES_PAA_EXCLUDED

    async def test_an_unsupported_declaration_schema_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(
            kp.private_b64, kp.public_b64, manifest_schema_version="9.9.9"
        )
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.SCHEMA_VERSION_UNSUPPORTED

    async def test_an_unsatisfied_dependency_pin_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(
            kp.private_b64, kp.public_b64, dependency_pins={"structlog": "==99.0.0"}
        )
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.DEPENDENCY_UNSATISFIED

    async def test_an_unverifiable_dependency_pin_refuses_until_attested(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(
            kp.private_b64,
            kp.public_b64,
            dependency_pins={"no-such-dist-anywhere": "==1.0.0"},
        )
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.DEPENDENCY_UNVERIFIED

        # With the operator's external attestation the gate records the pin
        # as operator-verified-external — never as silently passed.
        report = await self._install(
            tmp_path, db, package, allow_external_dependency_attestation=True
        )
        assert report.installed, report.reason
        compatibility = next(
            e for e in report.gate_evidence if e.gate == "compatibility"
        )
        assert "operator-verified-external" in compatibility.detail

    async def test_an_over_broad_permission_request_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64, write_scope=["ledger"])
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.PERMISSION_OVERBROAD
        assert "the host mandate" in (report.reason or "")

    async def test_docker_smoke_uses_the_worker_image_python(
        self, tmp_path: Path, db: Database
    ) -> None:
        class DockerLikeDryRunSandbox(DryRunSandbox):
            @property
            def name(self) -> str:
                return "docker"

            @property
            def isolation_level(self) -> IsolationLevel:
                return IsolationLevel.NAMESPACE

            def python_interpreter(self) -> str:
                # The real DockerBackend returns the worker image's own
                # interpreter (see sandbox/docker_backend.py); the smoke
                # test routes through that contract, so the fixture must
                # mirror it rather than the host default.
                return "python3"

        kp = generate_keypair()
        sandbox = DockerLikeDryRunSandbox()
        report = await self._install(
            tmp_path,
            db,
            _package(kp.private_b64, kp.public_b64),
            sandbox=sandbox,
        )

        assert report.installed, report.reason
        assert sandbox.last_invocation is not None
        assert sandbox.last_invocation["command"][0] == "python3"

    async def test_a_failed_smoke_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(
            kp.private_b64, kp.public_b64, entrypoint=_FAILING_ENTRYPOINT
        )
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.SMOKE_FAILED
        assert report.refused_at == "smoke_test"
        assert await _row_count(db) == 0

    async def test_an_unknown_harness_kind_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64, harness_kind="quantum")
        report = await self._install(tmp_path, db, package)
        assert report.refusal_code is SpecialistRefusal.HARNESS_UNKNOWN


# -- the human boundary and routing evidence (§7.3.8-9) --------------------------


class TestReviewAndRouting:
    async def _installer(
        self,
        tmp_path: Path,
        db: Database,
        public_b64: str,
        *,
        approver: SpecialistReviewApprover | None = None,
        **over: Any,
    ) -> SpecialistInstaller:
        await _trust_key(db, public_b64)
        return SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=approver if approver is not None else _human_approver(),
            **over,
        )

    async def test_trusted_routing_without_evidence_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(
            tmp_path, db, kp.public_b64, trusted_routing=True
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.refusal_code is SpecialistRefusal.ROUTING_UNPROVEN
        assert report.refused_at == "routing_evidence"
        assert await _row_count(db) == 0

    async def test_a_below_threshold_score_cannot_mark_the_capability_trusted(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(
            tmp_path,
            db,
            kp.public_b64,
            trusted_routing=True,
            routing_evidence=RoutingEvidence(
                corpus_version="0.1.0",
                score=ROUTING_TRUST_THRESHOLD - 0.01,
                approver_kind="human",
                approver_id="gate-2",
            ),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.refusal_code is SpecialistRefusal.ROUTING_UNPROVEN
        assert "below" in (report.reason or "")

    async def test_evidence_for_another_corpus_is_not_evidence(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(
            tmp_path,
            db,
            kp.public_b64,
            trusted_routing=True,
            routing_evidence=RoutingEvidence(
                corpus_version="9.9.9",
                score=0.99,
                approver_kind="human",
                approver_id="gate-2",
            ),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.refusal_code is SpecialistRefusal.ROUTING_UNPROVEN

    async def test_a_non_human_gate_2_record_is_not_evidence(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(
            tmp_path,
            db,
            kp.public_b64,
            trusted_routing=True,
            routing_evidence=RoutingEvidence(
                corpus_version="0.1.0",
                score=0.99,
                approver_kind="model",
                approver_id="gpt-9",
            ),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.refusal_code is SpecialistRefusal.ROUTING_UNPROVEN

    async def test_qualifying_gate_2_evidence_grants_the_trusted_lane(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(
            tmp_path,
            db,
            kp.public_b64,
            trusted_routing=True,
            routing_evidence=RoutingEvidence(
                corpus_version="0.1.0",
                score=0.97,
                approver_kind="human",
                approver_id="gate-2",
            ),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.installed, report.reason
        assert report.routing_status == "trusted"
        row = await _row(db)
        assert row["routing_status"] == "trusted"

    async def test_a_refused_review_leaves_no_trace(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(
            tmp_path,
            db,
            kp.public_b64,
            approver=_human_approver(decision=DECISION_REJECTED),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.refusal_code is SpecialistRefusal.REVIEW_REFUSED
        assert report.decision is not None
        assert report.decision.decision == DECISION_REJECTED
        assert await _row_count(db) == 0
        staged = tmp_path / "home" / "specialists" / "installed" / _NAME / _VERSION
        assert not staged.exists()

    async def test_an_elevated_ask_needs_a_human_and_refuses_a_non_human_one(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        # The mandate grants the ask, so the permission gate passes and the
        # install reaches the review — where a non-human decision refuses.
        installer = await self._installer(
            tmp_path,
            db,
            kp.public_b64,
            mandate_permissions=frozenset({"worktree"}),
            approver=_human_approver(approver_kind="agent"),
        )
        report = await installer.install(
            _package(kp.private_b64, kp.public_b64, write_scope=["worktree"])
        )
        assert report.refusal_code is SpecialistRefusal.REVIEW_NOT_HUMAN
        assert report.review is not None
        assert report.review.review_required is True

    async def test_a_first_package_from_a_new_key_needs_a_human(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        # The ask is minimal — no write scope, no env, no permissions, T1,
        # no trusted routing — but the key has never installed a
        # specialist before, so this is NEW publisher trust (§7.3.9) and
        # the human boundary holds even here.
        installer = await self._installer(
            tmp_path, db, kp.public_b64, approver=_human_approver(approver_kind="agent")
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.refusal_code is SpecialistRefusal.REVIEW_NOT_HUMAN
        assert report.review is not None
        assert report.review.review_required is True
        assert await _row_count(db) == 0

        # With a human approver the same first package installs.
        installer = await self._installer(tmp_path, db, kp.public_b64)
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.installed, report.reason

    async def test_a_second_package_from_a_known_key_needs_no_human(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        first_installer = await self._installer(tmp_path, db, kp.public_b64)
        assert (await first_installer.install(_package(kp.private_b64, kp.public_b64))).installed

        # The key now has install history, so its next minimal package is
        # not new publisher trust: a non-human approver suffices.
        agent_installer = await self._installer(
            tmp_path, db, kp.public_b64, approver=_human_approver(approver_kind="agent")
        )
        report = await agent_installer.install(
            _package(kp.private_b64, kp.public_b64, name="second.specialist")
        )
        assert report.installed, report.reason
        assert report.review is not None
        assert report.review.review_required is False

    async def test_no_approver_wired_refuses_by_default(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert not report.installed
        assert report.decision is not None
        assert report.decision.approver_kind == "installer"
        assert report.decision.approver_id == "unwired-specialist-review"


# -- updates, reinstalls and zero trace -------------------------------------------


class TestUpdatesAndZeroTrace:
    async def _installer(
        self, tmp_path: Path, db: Database, public_b64: str, **over: Any
    ) -> SpecialistInstaller:
        await _trust_key(db, public_b64)
        return SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=_human_approver(),
            **over,
        )

    async def test_an_update_is_a_new_content_addressed_version(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(tmp_path, db, kp.public_b64)
        first = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert first.installed
        old_row = await _row(db, _NAME, _VERSION)
        old_digest = old_row["content_digest"]

        second_package = _package(
            kp.private_b64, kp.public_b64, version="1.0.1", eval_min_score=0.9
        )
        second = await installer.install(second_package)
        assert second.installed, second.reason
        # The update reran EVERY gate: the evidence list is the full fresh
        # sequence, not a carried-over record.
        assert [e.gate for e in second.gate_evidence] == _GATE_SEQUENCE
        assert second.manifest_digest != first.manifest_digest
        # Two content-addressed versions coexist; neither mutated the other.
        assert await _row_count(db) == 2
        assert (await _row(db, _NAME, "1.0.1"))["content_digest"]
        assert (await _row(db, _NAME, _VERSION))["content_digest"] == old_digest

    async def test_a_same_version_offer_under_a_new_digest_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(tmp_path, db, kp.public_b64)
        assert (await installer.install(_package(kp.private_b64, kp.public_b64))).installed
        incumbent = await _row(db)
        incumbent_digest = incumbent["content_digest"]

        # Same (name, version), different bytes: an update wearing a stable
        # identity's digest slot is the one thing the row must never allow.
        rebuilt = _package(kp.private_b64, kp.public_b64)
        rebuilt.files["impl.py"] = b"def run(q):\n    return 'different'\n"
        # Re-derive the declaration's digest over the new payload.
        declaration = json.loads(rebuilt.files["specialist.json"])
        payload = {
            n: b for n, b in rebuilt.files.items() if n != "specialist.json"
        }
        declaration["content_digest"] = _payload_digest(payload)
        rebuilt.files["specialist.json"] = json.dumps(declaration).encode("utf-8")
        # The manifest's signed content hash must cover the new bytes too.
        rebuilt.manifest.content_hash = SkillPackage.hash_files(rebuilt.files)
        rebuilt.manifest.signature = sign(
            rebuilt.manifest.signing_bytes(), kp.private_b64
        )

        report = await installer.install(rebuilt)
        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.DIGEST_CONFLICT
        # The incumbent row and its staged bytes are untouched.
        assert (await _row(db))["content_digest"] == incumbent_digest
        staged = tmp_path / "home" / "specialists" / "installed" / _NAME / _VERSION
        assert (staged / "impl.py").read_bytes() == b"def run(q):\n    return q\n"

    async def test_a_mutated_declaration_behind_a_stable_identity_refuses(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(tmp_path, db, kp.public_b64)
        assert (await installer.install(_package(kp.private_b64, kp.public_b64))).installed
        incumbent = await _row(db)

        # Same payload bytes (so the SAME content digest — the declaration
        # member is excluded from the payload digest), but a MUTATED
        # declaration: eval_min_score lowered, evidence_tier_cap widened.
        # The contract changed behind a stable (name, version); only the
        # declaration digest can tell, and it must refuse.
        mutated = _package(
            kp.private_b64,
            kp.public_b64,
            eval_min_score=0.5,
            evidence_tier_cap="T3",
        )
        unchanged = _package(kp.private_b64, kp.public_b64)
        original_declaration = json.loads(unchanged.files["specialist.json"])
        mutated_declaration = json.loads(mutated.files["specialist.json"])
        assert original_declaration["content_digest"] == mutated_declaration["content_digest"]
        assert mutated_declaration["eval_min_score"] == 0.5
        assert mutated_declaration["evidence_tier_cap"] == "T3"

        report = await installer.install(mutated)
        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.DIGEST_CONFLICT
        assert report.refused_at == "declaration"
        # The incumbent row is untouched: no digest, no declaration, no
        # evidence was re-attested in place.
        after = await _row(db)
        assert after["content_digest"] == incumbent["content_digest"]
        assert after["manifest_digest"] == incumbent["manifest_digest"]
        assert after["declaration"] == incumbent["declaration"]
        assert after["gate_evidence"] == incumbent["gate_evidence"]
        assert after["installed_at"] == incumbent["installed_at"]

    async def test_a_failed_install_leaves_no_row_and_no_orphan(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(tmp_path, db, kp.public_b64)
        report = await installer.install(
            _package(kp.private_b64, kp.public_b64, entrypoint=_FAILING_ENTRYPOINT)
        )
        assert not report.installed
        assert await _row_count(db) == 0
        installed_root = tmp_path / "home" / "specialists" / "installed"
        assert not installed_root.exists() or not any(installed_root.iterdir())
        # The shared marketplace table was never this flow's registry.
        shared = await db.fetch_one(
            "SELECT COUNT(*) AS n FROM marketplace_packages WHERE package_name = ?",
            (_NAME,),
        )
        assert int(shared["n"]) == 0

    async def test_an_idempotent_reinstall_reruns_every_gate(
        self, tmp_path: Path, db: Database
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(tmp_path, db, kp.public_b64)
        package = _package(kp.private_b64, kp.public_b64)
        first = await installer.install(package)
        assert first.installed
        second = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert second.installed, second.reason
        assert [e.gate for e in second.gate_evidence] == _GATE_SEQUENCE
        assert await _row_count(db) == 1
        assert (await _row(db))["manifest_digest"] == second.manifest_digest


# -- the installer↔runtime join (§7.3 → §7.4 through one object) -----------------


class _RecordingRegistry:
    """The SpecialistInstallRegistry surface over records added in tests."""

    def __init__(self) -> None:
        self._records: dict[str, Any] = {}
        self._revoked: set[str] = set()

    def add(self, record: Any) -> None:
        self._records[record.package_digest] = record

    def record_for_package(self, package_digest: str) -> Any | None:
        return self._records.get(package_digest)

    def records_for_manifest(self, subagent_manifest_id: str) -> tuple[Any, ...]:
        return tuple(
            record
            for record in self._records.values()
            if record.declaration.subagent_manifest_id == subagent_manifest_id
        )

    def is_revoked(self, package_digest: str) -> bool:
        return package_digest in self._revoked

    def record_revocation(self, package_digest: str, reason: str) -> None:
        self._revoked.add(package_digest)


class _StagedDigests:
    """The ArtifactDigestBoundary over the installer's real staged tree:

    recomputes the payload digest exactly the way gate 2 did (excluding
    the declaration and review artifacts), so the join test verifies the
    disk for real rather than canned strings.
    """

    def implementation_digest(self, install_root: str, entrypoint: str) -> str:
        root = Path(install_root)
        files = {
            str(path.relative_to(root)): path.read_bytes()
            for path in sorted(root.rglob("*"))
            if path.is_file()
            and path.name not in ("specialist.json", REVIEW_ARTIFACT_NAME)
        }
        return _payload_digest(files)


class _ChildAdapter:
    """A SubagentAdapter fake: records the contexts it is handed."""

    def __init__(self) -> None:
        self.contexts: list[Any] = []

    async def invoke(self, ctx: Any) -> Any:
        from paa.agents.invocation import InvocationOutcome, InvocationResult

        self.contexts.append(ctx)
        return InvocationResult(
            outcome=InvocationOutcome.COMPLETED,
            evidence_tier_achieved="T1",
            result_text="done",
        )


class _JoinTokens:
    """A TokenMintingBoundary over the real Wave 3 ledger, recording mints."""

    def __init__(self) -> None:
        from paa.pipelines.run_tokens import TokenLedger

        self.ledger = TokenLedger(clock=lambda: 1_000.0)
        self.minted: list[Any] = []

    def mint(self, claims: Any) -> Any:
        self.minted.append(claims)
        return self.ledger.mint(claims)

    def revoke_run(self, run_id: Any) -> int:
        return self.ledger.revoke_run(run_id)


class TestTheInstallerRuntimeJoin:
    """One object joins the two halves: the §7.3 installer's report
    populates the §7.4 runtime's registry, and resolve → verify → start
    runs through it — "installs and dispatches" demonstrated end to end."""

    async def test_an_installed_package_resolves_verifies_and_starts(
        self, tmp_path: Path, db: Database
    ) -> None:
        import uuid as _uuid

        from paa.agents.dispatch import DispatchMandate, EnforcementObligations
        from paa.agents.invocation import AdapterKind, InvocationContext
        from paa.agents.manifest import SubagentManifest
        from paa.core.types import PolicyProfile
        from paa.marketplace.specialist_runtime import (
            SpecialistRuntime,
            _as_install_registry,
        )

        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=_human_approver(),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.installed, report.reason

        # The record is the installer's own projection of its report —
        # not a hand-built stand-in.
        record = installer.install_record(report)
        assert record.package_digest == report.package_digest
        assert record.package_digest.startswith("v2:")
        assert record.declaration is report.declaration
        assert record.install_root == str(report.staged)

        registry = _RecordingRegistry()
        registry.add(record)
        tokens = _JoinTokens()
        runtime = SpecialistRuntime(
            install_registry=_as_install_registry(registry),
            artifact_digests=_StagedDigests(),
            tokens=tokens,
        )
        adapter = _ChildAdapter()
        runtime.register_adapter(AdapterKind.INTERNAL, adapter)

        # resolve → verify_installed_artifact → start, through the ONE
        # registry object the installer's record populated.
        resolved = runtime.resolve(
            record.manifest_id, package_digest=record.package_digest
        )
        assert resolved.declaration is record.declaration
        verified = runtime.verify_installed_artifact(resolved.record)
        assert verified.package_digest == record.package_digest

        manifest = SubagentManifest(
            id=record.manifest_id,
            version=record.manifest_version,
            capabilities=frozenset({"echo"}),
            harness_kind="internal",
            mediation_mode="in-process",
            evidence_tier="T1",
            resume="ledger-replay",
            write_scope=frozenset(),
            env_allowlist=frozenset(),
            known_bypass_paths=frozenset(),
            expertise="labelled",
            source_package_digest=record.package_digest,
            source_package_version=record.manifest_version,
        )
        assert manifest.source_package_digest == record.package_digest
        assert manifest.source_package_version == record.manifest_version
        ctx = InvocationContext(
            invocation_id="inv-join-1",
            correlation_id="corr-join-1",
            parent_task_id=str(_uuid.uuid4()),
            child_task_id="child-join-1",
            manifest=manifest,
            mandate=DispatchMandate(
                policy=PolicyProfile.WORKSPACE_WRITE,
                allowed_write_scope=frozenset(),
                budget_remaining=5,
            ),
            obligations=EnforcementObligations(
                wall_clock_limit_s=60,
                wall_clock_enforced_by="paa",
                spend_cap=None,
                spend_enforced_by="paa",
            ),
            adapter_kind=AdapterKind.INTERNAL,
            task_prompt="echo",
            timeout_s=60,
        )
        # The orchestrator-style construction keeps the additive fields
        # at their None defaults — existing constructions are unchanged.
        assert ctx.granted_capabilities is None
        assert ctx.granted_effects is None
        result = await runtime.start(record, ctx)
        assert result.outcome.value == "completed"
        assert len(adapter.contexts) == 1
        assert len(tokens.minted) == 1
        # The delivered context carries the ∩-narrowed grant.
        assert adapter.contexts[0].granted_capabilities == frozenset({"echo"})
        assert adapter.contexts[0].granted_effects == frozenset()

    async def test_a_drifted_wiring_is_refused_at_the_pin(self) -> None:
        from paa.marketplace.specialist_runtime import _as_install_registry

        class Broken:
            pass

        try:
            _as_install_registry(Broken())
        except TypeError as exc:
            assert "SpecialistInstallRegistry" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("a registry without the surface must refuse")


class TestRegistrationRollback:
    async def _installer(
        self, tmp_path: Path, db: Database, public_key: str
    ) -> SpecialistInstaller:
        await _trust_key(db, public_key)
        return SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=_human_approver(),
        )

    @staticmethod
    def _fail_registry_insert(monkeypatch: Any, db: Database) -> None:
        original_execute = db.execute

        async def fail_registry_insert(sql: str, params: Any = ()) -> int:
            if "INSERT INTO marketplace_specialist_packages" in sql:
                raise RuntimeError("injected registry write failure")
            return await original_execute(sql, params)

        monkeypatch.setattr(db, "execute", fail_registry_insert)

    async def test_failed_first_registration_removes_the_staged_tree(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(tmp_path, db, kp.public_b64)
        self._fail_registry_insert(monkeypatch, db)

        report = await installer.install(_package(kp.private_b64, kp.public_b64))

        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.STAGE_FAILED
        assert await _row_count(db) == 0
        parent = tmp_path / "home" / "specialists" / "installed" / _NAME
        assert not parent.exists() or list(parent.iterdir()) == []

    async def test_failed_reinstall_restores_bytes_and_registry_row(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        kp = generate_keypair()
        installer = await self._installer(tmp_path, db, kp.public_b64)
        first = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert first.installed, first.reason
        incumbent_row = await _row(db)
        target = installer.staged_dir(_NAME, _VERSION)
        incumbent_bytes = b"# incumbent installation must survive rollback\n"
        (target / "impl.py").write_bytes(incumbent_bytes)

        self._fail_registry_insert(monkeypatch, db)
        failed = await installer.install(_package(kp.private_b64, kp.public_b64))

        assert not failed.installed
        assert failed.refusal_code is SpecialistRefusal.STAGE_FAILED
        after = await _row(db)
        assert after["content_digest"] == incumbent_row["content_digest"]
        assert after["manifest_digest"] == incumbent_row["manifest_digest"]
        assert after["declaration"] == incumbent_row["declaration"]
        assert after["gate_evidence"] == incumbent_row["gate_evidence"]
        assert after["installed_at"] == incumbent_row["installed_at"]
        assert (target / "impl.py").read_bytes() == incumbent_bytes
        siblings = list(target.parent.iterdir())
        assert target in siblings
        assert not any(".staging-" in path.name for path in siblings)
        assert not any(".backup-" in path.name for path in siblings)
        assert await _row_count(db) == 1

        # A conditional ON CONFLICT update can decline to update the row
        # (rowcount == 0) without raising. Treat that outcome as a failed
        # registration too, and restore the same incumbent bytes.
        original_execute = db.execute

        async def decline_registry_update(sql: str, params: Any = ()) -> int:
            if "INSERT INTO marketplace_specialist_packages" in sql:
                return 0
            return await original_execute(sql, params)

        monkeypatch.setattr(db, "execute", decline_registry_update)
        declined = await installer.install(_package(kp.private_b64, kp.public_b64))

        assert not declined.installed
        assert declined.refusal_code is SpecialistRefusal.STAGE_FAILED
        after_decline = await _row(db)
        assert after_decline["content_digest"] == incumbent_row["content_digest"]
        assert after_decline["manifest_digest"] == incumbent_row["manifest_digest"]
        assert after_decline["installed_at"] == incumbent_row["installed_at"]
        assert (target / "impl.py").read_bytes() == incumbent_bytes
        siblings = list(target.parent.iterdir())
        assert target in siblings
        assert not any(".staging-" in path.name for path in siblings)
        assert not any(".backup-" in path.name for path in siblings)
        assert await _row_count(db) == 1


"""The DB-backed production install registry (C1) over real evidence rows.

The Wave-4 suite proved the installer and the §7.4 runtime against test
fakes; nothing production ever answered the registry Protocol. These tests
pin the production read model —
:class:`paa.marketplace.specialist_registry.SpecialistInstallRegistry` —
against rows a *real* installer wrote into a real SQLite file, on a
second, synchronous connection the registry owns, so every verdict
(known / revoked / manifest-binding) is answered from durable evidence
rather than an in-memory stand-in, and a revocation written by one
registry instance is read back by the next (restart semantics — the
revocation store is operator state, not process state).

Minimal installs SKIP this suite honestly, exactly as the installer suite
does: without ``cryptography`` the trusted lane cannot sign real Ed25519
packages, and a registry over rows no gate ever produced would not be
testing the registry.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

import pytest
import structlog

pytest.importorskip(
    "cryptography",
    reason="the trusted-lane install that writes the rows needs real Ed25519 "
    "(the attest extra)",
)

from paa.config import Settings
from paa.core.errors import PaaError
from paa.marketplace.signing import generate_keypair
from paa.marketplace.specialist_installer import (
    SpecialistInstaller,
    _bare_digest,
)
from paa.marketplace.specialist_package import SpecialistDeclaration
from paa.marketplace.specialist_registry import (
    SPECIALIST_REVOCATIONS_TABLE,
    SpecialistInstallRegistry,
    StagedTreeDigests,
    manifest_row,
)
from paa.marketplace.specialist_runtime import (
    RegistryPackageTrustBoundary,
    SpecialistRuntime,
    _declaration_digest,
)
from paa.pipelines.rpc_contracts import RunScopedToken, RunScopedTokenClaims
from paa.runtime import _wire_specialists
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner
from tests.marketplace.test_specialist_installer import (
    _NAME,
    _VERSION,
    _declaration_dict,
    _human_approver,
    _package,
    _trust_key,
)

#: The shape the evidence table had before the ``package_digest`` column
#: existed — a table an older installer build created, which the registry's
#: guarded ALTER must upgrade in place rather than refuse to read.
_LEGACY_DDL = (
    "CREATE TABLE IF NOT EXISTS marketplace_specialist_packages ("
    " id TEXT PRIMARY KEY,"
    " package_name TEXT NOT NULL,"
    " version TEXT NOT NULL,"
    " content_digest TEXT NOT NULL,"
    " manifest_digest TEXT NOT NULL,"
    " publisher_key_id TEXT NOT NULL,"
    " publisher_key TEXT NOT NULL,"
    " signature TEXT NOT NULL,"
    " signature_state TEXT NOT NULL,"
    " routing_status TEXT NOT NULL,"
    " declaration TEXT NOT NULL,"
    " gate_evidence TEXT NOT NULL,"
    " install_evidence TEXT NOT NULL,"
    " installed_at TEXT NOT NULL,"
    " CONSTRAINT uq_specialist_pkg UNIQUE (package_name, version)"
    ")"
)


async def _installed(
    db: Database, tmp_path: Path
) -> tuple[Any, SpecialistInstallRegistry]:
    """One real install and the registry over the same file, on its own conn.

    The installer writes through the async ``Database`` (connection one);
    the registry reads through its own synchronous connection (connection
    two) — the two-connection shape the production boot actually has.
    """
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
    registry = SpecialistInstallRegistry(tmp_path / "test.db", tmp_path / "home")
    # The boot step's own order: the module-owned tables are ensured before
    # the first consult (Runtime.build calls the same method).
    registry.ensure_tables()
    return report, registry


def _boundary(registry: SpecialistInstallRegistry) -> RegistryPackageTrustBoundary:
    return RegistryPackageTrustBoundary(registry=registry)


class _UnmintingTokens:
    """A token-authority stand-in for a resolve-only consult.

    The §7.4 manifest-digest-only door never mints: reaching ``mint``
    here would mean the door did more than resolve.
    """

    def mint(self, claims: RunScopedTokenClaims) -> RunScopedToken:
        raise AssertionError("resolution must not mint a run token")

    def revoke_run(self, run_id: uuid.UUID) -> int:
        return 0


class TestVerdictsOverRealRows:
    async def test_an_installed_row_is_known_and_bound(
        self, tmp_path: Path, db: Database
    ) -> None:
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        record = registry.record_for_package(bare)
        assert record is not None
        # The record is the row's own projection: the approved declaration,
        # the staged root reconstructed from the layout's keys, and the full
        # gate evidence the installer persisted.
        assert record.declaration.subagent_manifest_id == _NAME
        assert record.declaration.subagent_manifest_version == "1.0.0"
        assert record.install_root == str(report.staged)
        assert [e.gate for e in record.gate_evidence][-1] == "register"
        assert registry.records_for_manifest(_NAME) == (record,)
        verdict = _boundary(registry).package_trust(bare, _NAME, "1.0.0")
        assert verdict.known and not verdict.revoked
        assert verdict.manifest_binding_matches

    async def test_the_binding_verdict_is_answered_per_manifest_identity(
        self, tmp_path: Path, db: Database
    ) -> None:
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        boundary = _boundary(registry)
        # Same digest, another manifest id: known, bound to the row's own
        # identity — the mismatch verdict gate 10 refuses on.
        other = boundary.package_trust(bare, "some_other_manifest", "1.0.0")
        assert other.known and not other.manifest_binding_matches
        other_version = boundary.package_trust(bare, _NAME, "9.9.9")
        assert other_version.known and not other_version.manifest_binding_matches
        unknown = boundary.package_trust("f" * 64, _NAME, "1.0.0")
        assert not unknown.known

    async def test_the_row_answers_the_bare_digest_the_gate_consults_with(
        self, tmp_path: Path, db: Database
    ) -> None:
        # The manifest layer's source_package_digest is validated to the
        # bare hex64 shape; the row must answer that exact spelling.
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        assert len(bare) == 64
        record = registry.record_for_package(bare)
        assert record is not None
        # And the projected manifest row is valid exactly as the manifest
        # layer validates it — the bare digest binds.
        row = manifest_row(record)
        assert row.source_package_digest == bare
        assert row.source_package_version == _VERSION
        assert row.harness_kind == "internal"
        assert row.capabilities == frozenset({"echo"})


class TestRevocationDurability:
    async def test_a_revocation_persists_across_a_second_registry_instance(
        self, tmp_path: Path, db: Database
    ) -> None:
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        assert not registry.is_revoked(bare)
        registry.record_revocation(bare, "operator key rotation")
        # Restart semantics: a registry the next boot builds reads the same
        # revocation back — the store is operator state, never process state.
        second = SpecialistInstallRegistry(tmp_path / "test.db", tmp_path / "home")
        assert second.is_revoked(bare)
        verdict = _boundary(second).package_trust(bare, _NAME, "1.0.0")
        assert verdict.known and verdict.revoked
        assert verdict.manifest_binding_matches

    async def test_a_revoke_is_idempotent_and_keeps_the_first_event(
        self, tmp_path: Path, db: Database
    ) -> None:
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        registry.record_revocation(bare, "first reason")
        registry.record_revocation(bare, "second reason")
        row = registry._conn.execute(
            # The table name is the registry module's own constant's table,
            # spelled out in the SQL literal: no interpolated parts.
            "SELECT reason FROM marketplace_specialist_revocations "
            "WHERE package_digest = ?",
            (bare,),
        ).fetchone()
        assert row is not None
        rows = list(
            registry._conn.execute(
                f"SELECT COUNT(*) AS n FROM {SPECIALIST_REVOCATIONS_TABLE}"
            )
        )
        assert rows[0]["n"] == 1
        assert row["reason"] == "first reason"


class TestFailClosedOverHostileRows:
    async def test_a_malformed_declaration_row_answers_unknown(
        self, tmp_path: Path, db: Database
    ) -> None:
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        await db.execute(
            "UPDATE marketplace_specialist_packages SET declaration = ? "
            "WHERE package_name = ?",
            ("{not json at all", _NAME),
        )
        assert registry.record_for_package(bare) is None
        verdict = _boundary(registry).package_trust(bare, _NAME, "1.0.0")
        assert not verdict.known

    async def test_a_valid_json_but_invalid_declaration_answers_unknown(
        self, tmp_path: Path, db: Database
    ) -> None:
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        await db.execute(
            "UPDATE marketplace_specialist_packages SET declaration = ? "
            "WHERE package_name = ?",
            (json.dumps({"package_name": "x"}), _NAME),
        )
        assert registry.record_for_package(bare) is None
        assert registry.installed_records() == ()
        assert registry.records_for_manifest(_NAME) == ()

    async def test_a_legacy_row_with_no_digest_column_is_refused_not_guessed(
        self, tmp_path: Path
    ) -> None:
        # A table an older installer build created: no package_digest
        # column, one row the registry never got the digest for.
        path = tmp_path / "legacy.db"
        conn = sqlite3.connect(str(path))
        conn.execute(_LEGACY_DDL)
        declaration = _declaration_dict({})
        conn.execute(
            "INSERT INTO marketplace_specialist_packages "
            "(id, package_name, version, content_digest, manifest_digest, "
            " publisher_key_id, publisher_key, signature, signature_state, "
            " routing_status, declaration, gate_evidence, install_evidence, "
            " installed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "id-1",
                _NAME,
                _VERSION,
                declaration["content_digest"],
                "m" * 64,
                "k",
                "key",
                "sig",
                "valid",
                "unproven_claim",
                json.dumps(declaration),
                "[]",
                "{}",
                "2026-01-01T00:00:00+00:00",
            ),
        )
        conn.commit()
        conn.close()
        registry = SpecialistInstallRegistry(path, tmp_path / "home")
        registry.ensure_tables()
        # The guarded ALTER ran above; the row's digest is NULL, and NULL
        # never equals a digest — the row answers nothing.
        assert registry.record_for_package("a" * 64) is None
        assert registry.installed_records() == ()
        # The manifest-indexed scan holds the same rule: a NULL-digest row
        # must not project a record, or the §7.4 manifest-digest-only door
        # would resolve and start a package gate 10 refuses UNTRUSTED_PACKAGE
        # (a fabricated "None" digest binds no package at all).
        assert registry.records_for_manifest(_NAME) == ()
        runtime = SpecialistRuntime(
            install_registry=registry,
            artifact_digests=StagedTreeDigests(),
            tokens=_UnmintingTokens(),
        )
        with pytest.raises(PaaError) as refusal:
            runtime.resolve(
                _NAME,
                manifest_digest=_declaration_digest(
                    SpecialistDeclaration.parse(declaration)
                ),
            )
        assert refusal.value.details["reason"] == "UNKNOWN_PACKAGE"
        # Once the digest is back-filled by the operator, the same row
        # answers — the column is the only thing that was missing.
        conn = sqlite3.connect(str(path))
        conn.execute(
            "UPDATE marketplace_specialist_packages SET package_digest = ?",
            ("a" * 64,),
        )
        conn.commit()
        conn.close()
        assert registry.record_for_package("a" * 64) is not None


class TestTwoConnections:
    async def test_a_registry_sees_a_row_another_connection_installed_after(
        self, tmp_path: Path, db: Database
    ) -> None:
        # The registry's reads are per-consult, not a boot snapshot: the
        # installer commits through connection one (the async Database)
        # while this registry — built before the install — answers from
        # connection two.
        registry = SpecialistInstallRegistry(
            tmp_path / "test.db", tmp_path / "home"
        )
        assert registry.record_for_package("f" * 64) is None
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
        bare = _bare_digest(report.package_digest)
        record = registry.record_for_package(bare)
        assert record is not None
        assert record.manifest_id == _NAME


class TestTheProductionArtifactBoundary:
    async def test_the_staged_tree_digest_matches_the_approved_declaration(
        self, tmp_path: Path, db: Database
    ) -> None:
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        record = registry.record_for_package(bare)
        assert record is not None
        boundary = StagedTreeDigests()
        computed = boundary.implementation_digest(
            record.install_root, record.declaration.implementation_entrypoint
        )
        assert computed == record.declaration.content_digest
        # Drift is refused, not raised as an OSError: unreadable tree
        # answers the ARTIFACT_DRIFT refusal (fail-closed, never a crash).
        with pytest.raises(PaaError) as refusal:
            boundary.implementation_digest(
                str(tmp_path / "nowhere" / "at" / "all"), "main.py"
            )
        assert refusal.value.details["reason"] == "ARTIFACT_DRIFT"

    async def test_a_nested_declaration_named_member_is_payload_not_exclusion(
        self, tmp_path: Path, db: Database
    ) -> None:
        """A nested ``docs/specialist.json`` is payload, not the declaration.

        Gate 2 excluded only the exact root member ``specialist.json``
        from the approved digest; a member of the same basename nested
        deeper in the archive is payload that digest covered. The
        verify-time walk must spell its exclusions by exact relative
        POSIX path — the same member set gate 2 used — or such a legal
        package installs and then fails verification forever: computed
        over fewer files than were approved, the drift never resolves.
        """
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=_human_approver(),
        )
        report = await installer.install(
            _package(
                kp.private_b64,
                kp.public_b64,
                extra_files={"docs/specialist.json": b'{"note": "docs"}\n'},
            )
        )
        assert report.installed, report.reason
        registry = SpecialistInstallRegistry(tmp_path / "test.db", tmp_path / "home")
        registry.ensure_tables()
        record = registry.record_for_package(_bare_digest(report.package_digest))
        assert record is not None
        boundary = StagedTreeDigests()
        computed = boundary.implementation_digest(
            record.install_root, record.declaration.implementation_entrypoint
        )
        assert computed == record.declaration.content_digest


class TestRevocationFailClosed:
    async def test_an_unreadable_revocation_store_answers_revoked(
        self, tmp_path: Path, db: Database
    ) -> None:
        """TREV R-W2-005 — the fail-closed catch arm, pinned directly.

        The garbage-file test in the orphan suite exercises the sweep path
        only; here the evidence table still answers (the package is known
        and bound) while the revocation read cannot be. The verdict must
        then be *revoked* — an unanswerable revocation question is not
        "not revoked" — and that verdict is exactly what gate 10 refuses a
        revoked package's dispatch on.
        """
        report, registry = await _installed(db, tmp_path)
        bare = _bare_digest(report.package_digest)
        # The store reads: the honest answer is "not revoked".
        assert not registry.is_revoked(bare)
        # Drop the revocation store after the boot step created it — the
        # evidence row stays consultable, the revocation read cannot be
        # answered.
        registry._conn.execute(
            # The table name is the registry module's own constant's table,
            # spelled out in the SQL literal: no interpolated parts.
            "DROP TABLE marketplace_specialist_revocations"
        )
        with structlog.testing.capture_logs() as logs:
            assert registry.is_revoked(bare) is True
        warnings = [
            e for e in logs if e["event"] == "specialist_registry.revocation_read_failed"
        ]
        assert len(warnings) == 1
        assert warnings[0]["package_digest"] == bare[:12]
        # And the verdict the dispatch-side consult composes: known, bound,
        # revoked — the PACKAGE_REVOKED refusal gate 10 makes.
        verdict = _boundary(registry).package_trust(bare, _NAME, "1.0.0")
        assert verdict.known
        assert verdict.revoked
        assert verdict.manifest_binding_matches


class TestTheRuntimeClosesTheConnectionItOpened:
    """REV MINOR-1 (R-W2-004) — the degrade arm's promise, pinned here.

    The arm's own comment says degrade-never-raise must not be
    degrade-and-leak; it used to call the *async* ``close()`` from a sync
    ``except`` — a coroutine object dropped un-awaited, the connection open
    until GC. The registry this suite documents ("the runtime that built
    this registry is the one that closes it") gained a sync ``dispose``, and
    this test pins the boot that fails after opening one: the connection is
    closed synchronously, not leaked.
    """

    async def test_a_failed_wiring_degrades_without_leaking_the_connection(
        self, db: Database, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        built: list[SpecialistInstallRegistry] = []
        real_init = SpecialistInstallRegistry.__init__

        def _recording_init(
            registry_self: SpecialistInstallRegistry, db_path: Path | str, home: Path | str
        ) -> None:
            real_init(registry_self, db_path, home)
            built.append(registry_self)

        monkeypatch.setattr(SpecialistInstallRegistry, "__init__", _recording_init)

        def _unreadable_boot_step(registry_self: SpecialistInstallRegistry) -> None:
            raise sqlite3.OperationalError("the boot step cannot read its tables")

        monkeypatch.setattr(
            SpecialistInstallRegistry, "ensure_tables", _unreadable_boot_step
        )

        boundary, rows, registry = _wire_specialists(db, settings)
        assert boundary is None and rows is None and registry is None
        # The connection the failed wiring opened is closed — the degrade
        # path's own promise, delivered synchronously (a connection still
        # open would answer the probe below; a closed one refuses).
        assert len(built) == 1
        with pytest.raises(sqlite3.ProgrammingError):
            built[0]._conn.execute("SELECT 1")

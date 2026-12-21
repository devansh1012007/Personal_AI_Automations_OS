"""The specialist install state travels in a ``paa-backup/1`` set (R-FIN-002).

Fail-first: before the fix, neither ``marketplace_specialist_packages`` nor
``marketplace_specialist_revocations`` was exported and ``specialists/
installed`` was no file-tree root — a backup of a home with an installed
(and a revoked) specialist restored a machine that had silently lost the
install evidence, the revocation history and the digest-bound payload tree,
with no signal to the operator at all (dispatch stayed fail-closed, so no
corruption — but the state did not travel).

The install is a *real* one — the marketplace suite's own fixtures (a
genuine Ed25519 keypair, the real five-gate installer, the real staging
layout) — so the rows these tests round-trip are exactly the rows the
production installer writes, publisher public key, signature and gate
evidence included. The no-secrets direction for those rows is pinned in
``tests/backup/test_no_secrets.py`` (the scan refuses a secret-shaped row
in the new tables like any other row); this file pins the CARRY direction:
export → wipe → import into a fresh home → the record, the revocation and
the tree survive *and resolve* (``record_for_package`` answers post-restore,
and the staged-tree digest boundary recomputes the approved content digest
over the restored bytes).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip(
    "cryptography",
    reason="the real specialist install these tests round-trip needs real "
    "Ed25519 (the attest extra)",
)

from tests.backup.conftest import reset_to_booted_empty as _reset_to_booted_empty
from tests.marketplace.test_specialist_installer import (
    _NAME,
    _human_approver,
    _package,
    _trust_key,
)

from paa.backup.exporter import export_backup
from paa.backup.importer import import_backup
from paa.backup.manifest import (
    DERIVED_EXCLUDED_TABLES,
    EXPORTED_TABLES,
    FILE_TREE_ROOTS,
)
from paa.config import get_settings
from paa.marketplace.signing import generate_keypair
from paa.marketplace.specialist_installer import (
    REVIEW_ARTIFACT_NAME,
    SpecialistInstaller,
    _bare_digest,
)
from paa.marketplace.specialist_registry import (
    SpecialistInstallRegistry,
    StagedTreeDigests,
)
from paa.marketplace.specialist_runtime import RegistryPackageTrustBoundary
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner


async def _install_one_specialist(paa_home: Path) -> tuple[str, Path, dict[str, bytes]]:
    """One real gated install + one revocation, in the home the backup takes.

    Returns the bare package digest (the key every read side consults
    with), the staged tree path, and the tree's bytes (the restoration
    asserts byte-exactness against them, not against itself).
    """
    settings = get_settings()
    db = Database(settings.storage.sqlite_path)
    await db.connect()
    try:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=paa_home,
            approver=_human_approver(),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.installed, report.reason
        assert report.staged is not None
        tree_bytes = {
            path.relative_to(report.staged).as_posix(): path.read_bytes()
            for path in sorted(report.staged.rglob("*"))
            if path.is_file()
        }
    finally:
        await db.close()

    registry = SpecialistInstallRegistry(settings.storage.sqlite_path, paa_home)
    try:
        registry.ensure_tables()
        bare = _bare_digest(report.package_digest)
        registry.record_revocation(bare, "operator revoked before the backup")
    finally:
        registry.dispose()
    return bare, report.staged, tree_bytes


class TestSpecialistStateTravels:
    async def test_install_record_revocation_and_tree_survive_a_restore(
        self, paa_home: Path, seeded_home, tmp_path: Path
    ) -> None:
        """The R-FIN-002 pin: the whole specialist install state round-trips
        and *resolves* on the far side — evidence row, revocation store and
        digest-bound payload tree alike."""
        bare, staged, tree_bytes = await _install_one_specialist(paa_home)
        settings = get_settings()

        # -- export: both tables carry their rows; the tree is in the set.
        out = tmp_path / "specialist-backup"
        result = export_backup(settings, out)
        assert result.table_rows["marketplace_specialist_packages"] == 1
        assert result.table_rows["marketplace_specialist_revocations"] == 1
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert "marketplace_specialist_packages" in manifest["tables"]
        assert "marketplace_specialist_revocations" in manifest["tables"]
        carried = [entry["path"] for entry in manifest["files"]]
        assert any(
            path.startswith("specialists/installed/") and path.endswith("/main.py")
            for path in carried
        ), "the digest-bound payload tree must travel (R-FIN-002)"

        # -- wipe: the home returns to a booted-empty install (DB, lake,
        # trees — specialists included).
        await _reset_to_booted_empty(paa_home)
        assert not staged.exists()

        # -- import into the wiped home: the state comes back.
        report = await import_backup(settings, out)
        assert report.ok, (report.chain_problems, report.missing_blob_refs)
        assert report.table_rows["marketplace_specialist_packages"] == 1
        assert report.table_rows["marketplace_specialist_revocations"] == 1

        # -- and it resolves: the registry reads the restored row, the tree
        # re-verifies against the approved declaration's content digest, the
        # revocation store still answers revoked.
        registry = SpecialistInstallRegistry(settings.storage.sqlite_path, paa_home)
        try:
            record = registry.record_for_package(bare)
            assert record is not None
            assert record.declaration.subagent_manifest_id == _NAME
            assert record.install_root == str(staged)
            assert [e.gate for e in record.gate_evidence][-1] == "register"
            for name, payload in tree_bytes.items():
                assert (staged / name).read_bytes() == payload
            assert (staged / REVIEW_ARTIFACT_NAME).is_file()
            boundary = StagedTreeDigests()
            computed = boundary.implementation_digest(
                record.install_root, record.declaration.implementation_entrypoint
            )
            assert computed == record.declaration.content_digest
            assert registry.is_revoked(bare)
            verdict = RegistryPackageTrustBoundary(registry=registry).package_trust(
                bare, _NAME, "1.0.0"
            )
            assert verdict.known and verdict.revoked
        finally:
            registry.dispose()

    async def test_a_home_without_specialists_exports_them_at_zero_rows(
        self, paa_home: Path, seeded_home, tmp_path: Path
    ) -> None:
        """The set stays self-describing in the other direction: a home that
        never ran the specialist wiring still names both tables (the
        exporter's snapshot-side ensure), honestly at zero rows, and the
        import of that set creates the tables so a later boot consults an
        install history that is empty rather than absent."""
        settings = get_settings()
        out = tmp_path / "plain-backup"
        result = export_backup(settings, out)
        assert result.table_rows["marketplace_specialist_packages"] == 0
        assert result.table_rows["marketplace_specialist_revocations"] == 0

        await _reset_to_booted_empty(paa_home)
        report = await import_backup(settings, out)
        assert report.ok
        assert report.table_rows["marketplace_specialist_packages"] == 0
        assert report.table_rows["marketplace_specialist_revocations"] == 0

        registry = SpecialistInstallRegistry(settings.storage.sqlite_path, paa_home)
        try:
            assert registry.record_for_package("f" * 64) is None
            assert not registry.is_revoked("f" * 64)
        finally:
            registry.dispose()


class TestTheContractIsPinned:
    """The manifest vocabulary itself names the specialist state — the pin
    that failed (circularly) before R-FIN-002: the export test asserted the
    manifest's tables equal ``EXPORTED_TABLES`` while nothing asserted the
    specialist tables belonged to either set."""

    def test_the_specialist_tables_are_in_the_exported_set(self) -> None:
        assert "marketplace_specialist_packages" in EXPORTED_TABLES
        assert "marketplace_specialist_revocations" in EXPORTED_TABLES
        assert "marketplace_specialist_packages" not in DERIVED_EXCLUDED_TABLES
        assert "marketplace_specialist_revocations" not in DERIVED_EXCLUDED_TABLES

    def test_the_installed_tree_is_a_file_tree_root(self) -> None:
        assert "specialists/installed" in FILE_TREE_ROOTS

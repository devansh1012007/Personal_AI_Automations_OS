"""The C6 crash-window reconciliation sweep over the staged tree.

§7.3's named deferral: registration writes the staged bytes BEFORE the
evidence row is inserted, and the zero-trace cleanup covers raised
exceptions only — so a process dying between the two leaves a directory
with no backing row. These tests pin the sweep
(:meth:`paa.marketplace.specialist_registry.SpecialistInstallRegistry.
reconcile_staging`) against exactly that window and against hostile
shapes of it: an orphan is removed, a row-backed tree is never touched
(byte drift on a row-backed tree is ``ARTIFACT_DRIFT``'s business, not the
sweep's), the sweep is idempotent, hostile directory names cannot make it
reach outside the installed root, and no shape of the tree can make it
raise — a boot-time sweep never blocks the boot.

The real-install rows come from the real installer, exactly as the
installer suite builds them; minimal installs SKIP honestly for the same
reason (no ``cryptography``, no trusted lane, no rows a gate produced).
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "cryptography",
    reason="row-backed trees come from a real trusted-lane install "
    "(the attest extra)",
)

from paa.core.errors import PaaError
from paa.marketplace.signing import generate_keypair
from paa.marketplace.specialist_installer import (
    REVIEW_ARTIFACT_NAME,
    SpecialistInstaller,
    SpecialistRefusal,
    _release_package_lock,
    _try_package_lock,
    _tx_marker_path,
)
from paa.marketplace.specialist_registry import (
    SpecialistInstallRegistry,
    StagedTreeDigests,
)
from paa.marketplace.specialist_runtime import ARTIFACT_DRIFT
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner
from tests.marketplace.test_specialist_installer import (
    _NAME,
    _VERSION,
    _human_approver,
    _package,
    _row,
    _row_count,
    _trust_key,
)


def _registry(db_path: Path, home: Path) -> SpecialistInstallRegistry:
    """The registry over the file, with the boot step's tables ensured."""
    registry = SpecialistInstallRegistry(db_path, home)
    registry.ensure_tables()
    return registry


def _plant(home: Path, name: str, version: str) -> Path:
    """One orphan-shaped staging dir: bytes on disk, no evidence row."""
    target = home / "specialists" / "installed" / name / version
    target.mkdir(parents=True, exist_ok=True)
    (target / "main.py").write_bytes(b"import sys\n\nsys.exit(0)\n")
    return target


class TestTheSweep:
    async def test_a_planted_orphan_is_removed(
        self, tmp_path: Path, db: Database
    ) -> None:
        home = tmp_path / "home"
        orphan = _plant(home, "ghost.specialist", "1.0.0")
        registry = _registry(tmp_path / "test.db", home)
        assert registry.reconcile_staging() == 1
        assert not orphan.exists()

    async def test_a_row_backed_dir_survives_even_with_drifted_bytes(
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
        staged = Path(report.staged)
        # The sweep must not touch a row-backed tree even when its bytes
        # drifted: drift is ARTIFACT_DRIFT's business at verify time.
        (staged / "impl.py").write_bytes(b"tampered\n")
        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 0
        assert staged.is_dir()
        assert (staged / REVIEW_ARTIFACT_NAME).is_file()

    async def test_the_second_sweep_finds_nothing(
        self, tmp_path: Path, db: Database
    ) -> None:
        home = tmp_path / "home"
        _plant(home, "ghost.specialist", "1.0.0")
        _plant(home, "another.ghost", "2.0.0")
        registry = _registry(tmp_path / "test.db", home)
        assert registry.reconcile_staging() == 2
        assert registry.reconcile_staging() == 0

    async def test_a_missing_installed_root_is_not_an_orphan_situation(
        self, tmp_path: Path, db: Database
    ) -> None:
        # A fresh boot with no installs ever: no tree, no rows, no sweep.
        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 0

    async def test_files_and_shallow_dirs_are_not_the_layouts_product(
        self, tmp_path: Path, db: Database
    ) -> None:
        home = tmp_path / "home"
        root = home / "specialists" / "installed"
        root.mkdir(parents=True)
        (root / "stray.txt").write_text("not a staging dir")
        (root / "only_name").mkdir()  # a name level with no version child
        registry = _registry(tmp_path / "test.db", home)
        # Neither shape is ``installed/<name>/<version>/`` — the sweep
        # deletes only the layout's own product, never everything it finds.
        assert registry.reconcile_staging() == 0
        assert (root / "stray.txt").exists()
        assert (root / "only_name").is_dir()

    async def test_the_installers_in_flight_trees_are_not_the_sweeps_business(
        self, tmp_path: Path, db: Database
    ) -> None:
        """The installer's hidden-named working trees survive the sweep.

        The installer stages at ``installed/<name>/.<version>.staging-<hex>``
        and swaps through ``.<version>.backup-<hex>`` — deliberately
        dot-prefixed siblings of the plain ``<version>`` directory. A sweep
        that treats them as version candidates kills a concurrent install
        (or destroys the incumbent backup mid-rollback); the sweep's
        business is the layout's plain ``<version>`` shape only.
        """
        home = tmp_path / "home"
        name_dir = home / "specialists" / "installed" / "mid.install"
        staging = name_dir / f".1.0.0.staging-{uuid.uuid4().hex}"
        backup = name_dir / f".1.0.0.backup-{uuid.uuid4().hex}"
        for in_flight in (staging, backup):
            in_flight.mkdir(parents=True)
            (in_flight / "main.py").write_bytes(b"import sys\n\nsys.exit(0)\n")
        # A plain-shaped orphan beside them stays the sweep's business.
        orphan = _plant(home, "ghost.specialist", "1.0.0")
        registry = _registry(tmp_path / "test.db", home)
        assert registry.reconcile_staging() == 1
        assert not orphan.exists()
        assert staging.is_dir()
        assert backup.is_dir()


class TestHostileShapes:
    async def test_a_traversal_shaped_name_stays_inside_the_root(
        self, tmp_path: Path, db: Database
    ) -> None:
        home = tmp_path / "home"
        # A hostile *name component*: the sweep's paths come from listing
        # the root, so the name is a literal child directory — it cannot
        # reach out of the installed root no matter what it spells.
        orphan = _plant(home, "..%2f..%2fescape", "1.0.0")
        outside = tmp_path / "outside"
        outside.mkdir()
        registry = _registry(tmp_path / "test.db", home)
        assert registry.reconcile_staging() == 1
        assert not orphan.exists()
        assert outside.is_dir() and list(outside.iterdir()) == []

    async def test_a_symlinked_version_dir_is_never_followed_out(
        self, tmp_path: Path, db: Database
    ) -> None:
        home = tmp_path / "home"
        target = tmp_path / "secret-tree"
        target.mkdir()
        (target / "keep.txt").write_text("outside the root")
        name_dir = home / "specialists" / "installed" / "linked.specialist"
        name_dir.mkdir(parents=True)
        (name_dir / "1.0.0").symlink_to(target, target_is_directory=True)
        registry = _registry(tmp_path / "test.db", home)
        # The sweep neither follows the link (the secret tree is untouched)
        # nor deletes through it — its reach ends at the installed root.
        assert registry.reconcile_staging() == 0
        assert (target / "keep.txt").exists()
        assert (name_dir / "1.0.0").is_symlink()

    @pytest.mark.skipif(
        os.geteuid() == 0,
        reason="root reads through mode-000 directories, so the refusal "
        "under test cannot be produced as root",
    )
    async def test_an_unreadable_orphan_is_logged_not_raised(
        self, tmp_path: Path, db: Database
    ) -> None:
        home = tmp_path / "home"
        orphan = _plant(home, "locked.specialist", "1.0.0")
        orphan.chmod(0o000)
        registry = _registry(tmp_path / "test.db", home)
        # A directory the sweep cannot remove is a warning and a survivor,
        # never a raised exception out of a boot-time sweep.
        assert registry.reconcile_staging() == 0
        assert orphan.exists()
        orphan.chmod(0o700)

    async def test_an_unreadable_registry_deletes_nothing_and_raises_nothing(
        self, tmp_path: Path, db: Database
    ) -> None:
        # A registry whose database cannot be answered: the sweep cannot
        # positively say "no row", so it deletes nothing — unknown is not
        # an orphan verdict — and raises nothing out of a boot-time sweep.
        home = tmp_path / "home"
        kept = _plant(home, "kept.specialist", "1.0.0")
        garbage = tmp_path / "garbage.db"
        garbage.write_bytes(b"not a database at all")
        registry = SpecialistInstallRegistry(garbage, home)
        assert registry.reconcile_staging() == 0
        assert kept.is_dir()


class TestTheRealWindow:
    async def test_a_row_backed_dir_with_no_row_left_by_the_crash(
        self, tmp_path: Path, db: Database
    ) -> None:
        """The exact crash product: bytes landed, the row never did.

        The install stages the bytes and only then inserts the row; killing
        the process between the two (the deferred window) is simulated here
        by planting the same layout the installer would have staged — and
        the sweep deletes exactly it, while the real install beside it
        survives.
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
        staged = Path(report.staged)
        crash_window = _plant(
            tmp_path / "home", "half.installed", "1.0.0"
        )
        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 1
        assert not crash_window.exists()
        assert staged.is_dir()
        # The planted orphan used the layout's own shape, not the installer's
        # row: the sweep decided by the row, not by the bytes.
        assert (staged / "main.py").exists()


class _SimulatedCrash(BaseException):
    """Bypasses ``except Exception`` rollback like SIGKILL while releasing flock."""


class TestCrashRecovery:
    async def _install_incumbent(
        self, tmp_path: Path, db: Database
    ) -> tuple[Any, SpecialistInstaller, Path, dict[str, Any]]:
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
        row = await _row(db)
        assert report.staged is not None
        return kp, installer, Path(report.staged), row

    async def test_crash_after_target_to_backup_restores_incumbent(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        kp, installer, target, row = await self._install_incumbent(tmp_path, db)
        original_replace = Path.replace

        def crash_after_backup(self: Path, dest: Path | str) -> Path:
            result = original_replace(self, dest)
            if ".backup-" in Path(dest).name:
                raise _SimulatedCrash("killed after target->backup")
            return result

        monkeypatch.setattr(Path, "replace", crash_after_backup)
        with pytest.raises(_SimulatedCrash):
            await installer.install(_package(kp.private_b64, kp.public_b64))
        monkeypatch.setattr(Path, "replace", original_replace)

        assert not target.exists()
        with pytest.raises(PaaError) as exc_info:
            StagedTreeDigests().implementation_digest(str(target), "")
        assert exc_info.value.details["reason"] == ARTIFACT_DRIFT

        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)
        assert marker.is_file()
        assert json.loads(marker.read_text(encoding="utf-8"))["phase"] == "prepared"

        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 1
        assert target.is_dir()
        digest = StagedTreeDigests().implementation_digest(str(target), "")
        assert digest == row["content_digest"]
        siblings = list(target.parent.iterdir())
        assert not any(".backup-" in p.name for p in siblings)
        assert not any(".staging-" in p.name for p in siblings)
        assert not marker.exists()
        assert registry.reconcile_staging() == 0

    async def test_crash_after_staging_to_target_restores_incumbent_backup(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        kp, installer, target, row = await self._install_incumbent(tmp_path, db)
        original_execute = db.execute

        async def crash_before_db_write(sql: str, params: Any = ()) -> int:
            if "INSERT INTO marketplace_specialist_packages" in sql:
                # Mutate the promoted target so recovery must actually restore
                # the verified incumbent backup rather than leaving new bytes.
                (target / "impl.py").write_bytes(b"# uncommitted replacement bytes\n")
                raise _SimulatedCrash("killed after staging->target")
            return await original_execute(sql, params)

        monkeypatch.setattr(db, "execute", crash_before_db_write)
        with pytest.raises(_SimulatedCrash):
            await installer.install(_package(kp.private_b64, kp.public_b64))
        monkeypatch.setattr(db, "execute", original_execute)

        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)
        assert marker.is_file()
        assert (
            json.loads(marker.read_text(encoding="utf-8"))["phase"]
            == "staging_promoted"
        )
        digest_before = StagedTreeDigests().implementation_digest(str(target), "")
        assert digest_before != row["content_digest"]

        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 1
        assert target.is_dir()
        digest_after = StagedTreeDigests().implementation_digest(str(target), "")
        assert digest_after == row["content_digest"]
        siblings = list(target.parent.iterdir())
        assert not any(".backup-" in p.name for p in siblings)
        assert not any(".staging-" in p.name for p in siblings)
        assert not marker.exists()
        assert registry.reconcile_staging() == 0

    async def test_crash_after_db_write_finalizes_and_removes_backup(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        kp, installer, target, row = await self._install_incumbent(tmp_path, db)
        original_replace = Path.replace

        def crash_after_db_commit(self: Path, dest: Path | str) -> Path:
            result = original_replace(self, dest)
            dest_path = Path(dest)
            if dest_path.name.endswith(".tx.json"):
                data = json.loads(dest_path.read_text(encoding="utf-8"))
                if data.get("phase") == "db_committed":
                    raise _SimulatedCrash("killed after db commit")
            return result

        monkeypatch.setattr(Path, "replace", crash_after_db_commit)
        with pytest.raises(_SimulatedCrash):
            await installer.install(_package(kp.private_b64, kp.public_b64))
        monkeypatch.setattr(Path, "replace", original_replace)

        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)
        assert marker.is_file()
        assert (
            json.loads(marker.read_text(encoding="utf-8"))["phase"] == "db_committed"
        )
        siblings_before = list(target.parent.iterdir())
        assert any(".backup-" in p.name for p in siblings_before)

        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 1
        assert target.is_dir()
        digest = StagedTreeDigests().implementation_digest(str(target), "")
        assert digest == row["content_digest"]
        siblings_after = list(target.parent.iterdir())
        assert not any(".backup-" in p.name for p in siblings_after)
        assert not any(".staging-" in p.name for p in siblings_after)
        assert not marker.exists()
        assert registry.reconcile_staging() == 0

    async def test_live_installer_lock_skips_recovery(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        kp, installer, target, row = await self._install_incumbent(tmp_path, db)
        original_replace = Path.replace

        def crash_after_backup(self: Path, dest: Path | str) -> Path:
            result = original_replace(self, dest)
            if ".backup-" in Path(dest).name:
                raise _SimulatedCrash("killed after target->backup")
            return result

        monkeypatch.setattr(Path, "replace", crash_after_backup)
        with pytest.raises(_SimulatedCrash):
            await installer.install(_package(kp.private_b64, kp.public_b64))
        monkeypatch.setattr(Path, "replace", original_replace)

        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)
        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        lock_fd = _try_package_lock(installer.installed_root, _NAME, _VERSION)
        assert lock_fd is not None
        try:
            assert registry.reconcile_staging() == 0
            assert marker.is_file()
            assert not target.exists()
        finally:
            _release_package_lock(lock_fd)

        assert registry.reconcile_staging() == 1
        assert target.is_dir()
        assert StagedTreeDigests().implementation_digest(str(target), "") == (
            row["content_digest"]
        )
        assert not marker.exists()

    async def test_ambiguous_digests_fail_closed_without_promoting(
        self, tmp_path: Path, db: Database
    ) -> None:
        _, installer, target, row = await self._install_incumbent(tmp_path, db)
        tx_id = uuid.uuid4().hex
        backup = target.with_name(f".{target.name}.backup-{tx_id}")
        staging = target.with_name(f".{target.name}.staging-{tx_id}")
        target.replace(backup)
        (backup / "impl.py").write_bytes(b"# tampered backup\n")
        staging.mkdir()
        (staging / "impl.py").write_bytes(b"# tampered staging\n")
        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)
        marker.write_text(
            json.dumps(
                {
                    "schema": "specialist-install-tx/1",
                    "package_name": _NAME,
                    "version": _VERSION,
                    "tx_id": tx_id,
                    "phase": "backup_moved",
                    "staging_dir": staging.name,
                    "backup_dir": backup.name,
                    "staged_content_digest": "0" * 64,
                    "staged_manifest_digest": "0" * 64,
                }
            ),
            encoding="utf-8",
        )
        assert row["content_digest"] != "0" * 64

        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 0
        assert not target.exists()
        assert backup.is_dir()
        assert staging.is_dir()
        assert marker.is_file()

    async def test_missing_target_with_committed_staging_promotes_staging(
        self, tmp_path: Path, db: Database
    ) -> None:
        _, installer, target, row = await self._install_incumbent(tmp_path, db)
        tx_id = uuid.uuid4().hex
        backup = target.with_name(f".{target.name}.backup-{tx_id}")
        staging = target.with_name(f".{target.name}.staging-{tx_id}")
        # Move the verified tree to staging and leave a drifted/missing backup
        # and missing target so recovery must take the staging_promoted arm.
        target.replace(staging)
        backup.mkdir()
        (backup / "impl.py").write_bytes(b"# stale backup bytes\n")
        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)
        marker.write_text(
            json.dumps(
                {
                    "schema": "specialist-install-tx/1",
                    "package_name": _NAME,
                    "version": _VERSION,
                    "tx_id": tx_id,
                    "phase": "backup_moved",
                    "staging_dir": staging.name,
                    "backup_dir": backup.name,
                    "staged_content_digest": row["content_digest"],
                    "staged_manifest_digest": row["manifest_digest"],
                }
            ),
            encoding="utf-8",
        )

        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 1
        assert target.is_dir()
        assert StagedTreeDigests().implementation_digest(str(target), "") == (
            row["content_digest"]
        )
        siblings = list(target.parent.iterdir())
        assert not any(".backup-" in p.name for p in siblings)
        assert not any(".staging-" in p.name for p in siblings)
        assert not marker.exists()
        assert registry.reconcile_staging() == 0


class TestPostCommitFailures:
    """An ordinary exception after the registry row committed is not a rollback.

    The rollback handler exists to keep the row and the tree aligned; once
    ``Database.execute`` has committed the row, the promoted target is the
    tree the row attests, so a failed post-commit marker write must leave it
    in place (and must never delete the marker boot recovery would read).
    """

    @staticmethod
    def _installer(tmp_path: Path, db: Database) -> SpecialistInstaller:
        return SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=tmp_path / "home",
            approver=_human_approver(),
        )

    async def test_marker_failure_after_commit_keeps_the_committed_tree(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        import errno

        import paa.marketplace.specialist_installer as installer_module

        original_write = installer_module._write_tx_marker

        def fail_on_db_committed(path: Path, payload: Any) -> None:
            if payload.get("phase") == "db_committed":
                raise OSError(errno.ENOSPC, "No space left on device")
            original_write(path, payload)

        monkeypatch.setattr(installer_module, "_write_tx_marker", fail_on_db_committed)
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = self._installer(tmp_path, db)
        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)

        # First install: no incumbent to restore, so a rollback here would
        # strand a committed row over a deleted tree with no marker left.
        first = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert first.installed, first.reason
        assert first.refusal_code is None
        target = Path(first.staged)
        row = await _row(db)
        assert row is not None
        assert (
            StagedTreeDigests().implementation_digest(str(target), "")
            == row["content_digest"]
        )
        assert not marker.exists()
        assert not any(p.name.startswith(f".{_VERSION}.") for p in target.parent.iterdir())

        # Replacement: the new tree stays and the incumbent backup goes.
        second = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert second.installed, second.reason
        assert Path(second.staged) == target
        assert (
            StagedTreeDigests().implementation_digest(str(target), "")
            == row["content_digest"]
        )
        assert not marker.exists()
        assert not any(p.name.startswith(f".{_VERSION}.") for p in target.parent.iterdir())
        # Nothing is left for the boot sweep to repair.
        assert _registry(tmp_path / "test.db", tmp_path / "home").reconcile_staging() == 0

    async def test_a_failed_marker_removal_leaves_the_marker_for_the_boot_sweep(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        import errno

        import paa.marketplace.specialist_installer as installer_module

        original_write = installer_module._write_tx_marker

        def fail_on_db_committed(path: Path, payload: Any) -> None:
            if payload.get("phase") == "db_committed":
                raise OSError(errno.ENOSPC, "No space left on device")
            original_write(path, payload)

        original_remove = installer_module._remove_tx_marker
        removals: list[str] = []

        def refuse_first_removal(path: Path) -> None:
            # The real helper logs an OSError and returns; model the first
            # attempt failing that way and every later one succeeding.
            removals.append(path.name)
            if len(removals) == 1:
                return
            original_remove(path)

        monkeypatch.setattr(installer_module, "_write_tx_marker", fail_on_db_committed)
        monkeypatch.setattr(installer_module, "_remove_tx_marker", refuse_first_removal)
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = self._installer(tmp_path, db)
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert report.installed, report.reason
        target = Path(report.staged)
        marker = _tx_marker_path(installer.installed_root, _NAME, _VERSION)
        assert marker.is_file()
        assert json.loads(marker.read_text(encoding="utf-8"))["phase"] == "staging_promoted"

        # The sweep finalizes against the row's digest: the committed tree
        # stays, the stale marker goes, nothing is restored over it.
        registry = _registry(tmp_path / "test.db", tmp_path / "home")
        assert registry.reconcile_staging() == 1
        assert target.is_dir()
        row = await _row(db)
        assert (
            StagedTreeDigests().implementation_digest(str(target), "")
            == row["content_digest"]
        )
        assert not marker.exists()
        assert registry.reconcile_staging() == 0

    async def test_a_lock_acquisition_failure_is_a_refusal_not_a_raise(
        self, tmp_path: Path, db: Database, monkeypatch: Any
    ) -> None:
        import errno

        import paa.marketplace.specialist_installer as installer_module

        def unwritable_root(*args: Any, **kwargs: Any) -> int | None:
            raise PermissionError(errno.EACCES, "Permission denied")

        monkeypatch.setattr(installer_module, "_try_package_lock", unwritable_root)
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = self._installer(tmp_path, db)
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
        assert not report.installed
        assert report.refusal_code is SpecialistRefusal.STAGE_FAILED
        assert report.reason.startswith("registration failed (PermissionError)")
        assert "could not be acquired" in report.reason
        assert await _row_count(db) == 0
        assert not installer.staged_dir(_NAME, _VERSION).exists()

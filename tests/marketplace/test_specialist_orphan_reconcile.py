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

import os
import uuid
from pathlib import Path

import pytest

pytest.importorskip(
    "cryptography",
    reason="row-backed trees come from a real trusted-lane install "
    "(the attest extra)",
)

from paa.marketplace.signing import generate_keypair
from paa.marketplace.specialist_installer import (
    REVIEW_ARTIFACT_NAME,
    SpecialistInstaller,
)
from paa.marketplace.specialist_registry import SpecialistInstallRegistry
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner
from tests.marketplace.test_specialist_installer import (
    _human_approver,
    _package,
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

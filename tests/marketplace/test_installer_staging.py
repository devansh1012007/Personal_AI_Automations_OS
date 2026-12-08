"""Installer: the smoke gate's member-name validation, before anything is staged.

FX-08 regression pins. The staging loop writes a package's member names to
disk and then executes one of them, and the installer can be handed a package
built in memory — names no archive loader ever validated — so every name is
checked as a *string* (``_unsafe_member_reason``) before a single byte is
written. These tests pin both the string rules and the public refusal shape:
an unsafe member is a smoke-gate refusal naming the offending member, and a
refused package leaves zero registry rows and zero filesystem trace.
"""

from __future__ import annotations

import pytest

from paa.core.types import PermissionMode
from paa.marketplace.installer import (
    InstallGate,
    PackageInstaller,
    _unsafe_member_reason,
)
from paa.marketplace.package import PackageManifest, SkillPackage
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner

#: An entrypoint the smoke gate can actually run: exit 0 with one JSON object
#: on stdout — the skill contract's own pass bar.
_ENTRYPOINT = b'import json\nprint(json.dumps({"status": "ok"}))\n'


def _staged_package(members: dict[str, bytes], entrypoint: str) -> SkillPackage:
    """A package built in memory, bypassing the archive loader entirely —
    the exact shape the finding describes: names no loader ever validated."""
    manifest = PackageManifest(
        package_name="staging_probe",
        version="1.0.0",
        kind="skill",
        publisher="acme",
        description="member-name validation probe",
        entrypoints=[entrypoint],
    )
    manifest.content_hash = SkillPackage.hash_files(members)
    return SkillPackage(manifest, members)


class TestInstallerMemberNameRules:
    """The staging validator's string rules, name by name."""

    @pytest.mark.parametrize(
        ("member", "why"),
        [
            ("", "empty"),
            ("main\x00.py", "NUL byte"),
            ("C:/evil/main.py", "Windows drive component"),
            ("C:", "Windows drive component"),
            ("sub/C:/evil/main.py", "Windows drive component"),
            ("sub/C:main.py", "Windows drive component"),
            ("C:\\evil\\main.py", "backslash"),
            ("dir\\main.py", "backslash"),
            ("\\\\srv\\share\\main.py", "backslash"),
            ("\\main.py", "backslash"),
            ("/etc/passwd", "absolute"),
            ("../escaped/main.py", "climbs out"),
            ("a/../b.py", "climbs out"),
            ("sub/", "does not name a file"),
            (".", "does not name a file"),
            ("./", "does not name a file"),
            ("a/.", "does not name a file"),
        ],
    )
    def test_an_unsafe_member_name_is_rejected(self, member: str, why: str) -> None:
        reason = _unsafe_member_reason(member)
        assert reason is not None
        assert why in reason

    @pytest.mark.parametrize(
        "member",
        [
            "main.py",
            "skills/search/main.py",
            "data.json",
            "a/./b.py",  # an interior "." collapses inside the staging root
            "..x/main.py",  # a literal name that merely begins with dots
            "C",  # a bare letter is not a drive
        ],
    )
    def test_a_safe_member_name_passes(self, member: str) -> None:
        assert _unsafe_member_reason(member) is None


class TestInstallerStagingRefusals:
    """The public surface: an unsafe member is a smoke-gate refusal, not a write."""

    async def _rows(self, db: Database) -> int:
        return await db.fetch_value("SELECT COUNT(*) FROM marketplace_packages") or 0

    def _installer(self, db: Database) -> PackageInstaller:
        """The production shape, wired the way the gate tests wire it."""
        return PackageInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            allow_unverified=True,
        )

    async def test_a_drive_component_mid_name_is_refused(self, db: Database) -> None:
        """``sub/C:/evil/main.py`` must be refused, not staged.

        A drive is dangerous anywhere in a member name, not only at the
        front: on a Windows host ``stage / "sub/C:/evil/main.py"`` resets the
        join to ``C:/evil/main.py`` — the member replaces the staging root —
        and a bare ``sub/C:main.py`` is drive-relative. A validator that
        anchored the drive check at the name's start let both through.
        """
        installer = self._installer(db)
        pkg = _staged_package({"sub/C:/evil/main.py": _ENTRYPOINT}, "sub/C:/evil/main.py")

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "unsafe path" in (report.reason or "")
        assert "sub/C:/evil/main.py" in (report.reason or "")
        assert await self._rows(db) == 0

    async def test_a_zip_directory_member_is_refused_not_crashed(
        self, db: Database
    ) -> None:
        """A directory entry (``"sub/"``) is refused, not written.

        Third-party zip tools ship directory entries whose names end in ``/``.
        The staging loop cannot write one: it either collides with the
        directory a later member creates or writes onto a directory already
        there — an ``OSError`` raised out of ``install()``, the archive
        choosing the exception type. The name is refused instead, as a gate
        refusal with zero trace.
        """
        installer = self._installer(db)
        pkg = _staged_package({"sub/": b"", "main.py": _ENTRYPOINT}, "main.py")

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "unsafe path" in (report.reason or "")
        assert await self._rows(db) == 0

    async def test_an_interior_backslash_member_is_refused(self, db: Database) -> None:
        """``dir\\main.py`` is refused — the backslash is a separator somewhere.

        On POSIX it is one contained (if odd) filename; on a Windows host it
        nests; on either it is not a name the archive conventions allow a
        member to carry, and ambiguity between hosts is itself the attack.
        """
        installer = self._installer(db)
        pkg = _staged_package({"dir\\main.py": _ENTRYPOINT}, "dir\\main.py")

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "backslash" in (report.reason or "")
        assert await self._rows(db) == 0

    async def test_an_unstageable_member_refuses_rather_than_escaping(
        self, db: Database
    ) -> None:
        """A name the string rules pass but the filesystem refuses is a refusal.

        A component longer than the filesystem's ``NAME_MAX`` (255 on Linux)
        survives every string rule — nothing about it escapes the staging
        root — but the write would raise ``OSError`` out of ``install()``.
        The gate closes on it instead: a report, not a raw exception.
        """
        unwriteable = "a" * 300 + ".py"
        installer = self._installer(db)
        pkg = _staged_package({unwriteable: _ENTRYPOINT}, unwriteable)

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "could not be staged" in (report.reason or "")
        assert unwriteable[:64] in (report.reason or "")
        assert await self._rows(db) == 0

    async def test_a_safe_nested_package_stages_and_installs(self, db: Database) -> None:
        """Nested forward-slash names stage and install — no over-rejection."""
        installer = self._installer(db)
        pkg = _staged_package({"skills/search/main.py": _ENTRYPOINT}, "skills/search/main.py")

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert report.installed
        assert InstallGate.SMOKE_TEST in report.passed_gates
        assert await self._rows(db) == 1

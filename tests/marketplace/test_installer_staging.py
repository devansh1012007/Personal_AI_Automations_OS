"""The smoke gate's staging contract: member-name string rules and the
fail-closed staging loop.

The staging loop writes a package's member names to disk and then executes
one of them, and the installer can be handed a package built in memory — so
every name is validated as a *string* before anything touches the
filesystem (``_unsafe_member_reason``), and a name the string rules pass but
the host still cannot write must come back as a refusal, never as a raw
exception escaping ``install()``. These tests pin both halves: the rule
table at the string level, and the public ``install()`` surface for the
shapes that motivated each rule (FX-08 / WS-H4).
"""

from __future__ import annotations

from typing import Any

import pytest

from paa.core.types import PermissionMode
from paa.marketplace.installer import InstallGate, PackageInstaller, _unsafe_member_reason
from paa.marketplace.package import PackageManifest, SkillPackage
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner

#: An entrypoint the smoke gate can actually run: exit 0 with one JSON
#: object on stdout — the skill contract's own pass bar.
_ENTRYPOINT = b'import json\nprint(json.dumps({"status": "ok"}))\n'

# -- the string rules, pinned verbatim --------------------------------------

_EMPTY = "the member name is empty"
_NUL = "the member name contains a NUL byte"
_BACKSLASH = "the member name contains a backslash separator"
_ABSOLUTE = "the member name is absolute"
_CLIMB = "the member name climbs out of the staging root"
_DRIVE = "the member name contains a Windows drive component"
_DIR_ENTRY = "the member name is a directory entry"

#: (member name, the rule that refuses it). Mid-name drives are the
#: finding's own bug class one level deeper: on a Windows host
#: ``Path(stage) / "sub/C:/evil/main.py"`` resets the join to
#: ``C:/evil/main.py`` and ``sub/C:main.py`` is drive-relative — both
#: escape the staging root. ``a:b/x.py`` is the deliberate fail-closed
#: over-rejection: such a name could never stage on the Windows target
#: host anyway.
_UNSAFE_MEMBERS: list[tuple[str, str]] = [
    ("", _EMPTY),
    ("main\x00.py", _NUL),
    ("C:/evil/main.py", _DRIVE),
    ("sub/C:/evil/main.py", _DRIVE),
    ("sub/C:main.py", _DRIVE),
    ("a:b/x.py", _DRIVE),
    ("C:\\evil\\main.py", _BACKSLASH),
    ("dir\\main.py", _BACKSLASH),
    ("\\\\srv\\share\\main.py", _BACKSLASH),
    ("dir\\..\\evil.py", _BACKSLASH),
    ("\\\\evil.py", _BACKSLASH),
    ("/abs/main.py", _ABSOLUTE),
    ("../escaped/main.py", _CLIMB),
    ("a/../../evil.py", _CLIMB),
    ("sub/", _DIR_ENTRY),
    (".", _DIR_ENTRY),
    ("sub/.", _DIR_ENTRY),
]

_UNSAFE_IDS = [
    "empty",
    "nul-byte",
    "drive-at-start",
    "drive-mid-name",
    "drive-relative-segment",
    "colon-name",
    "backslash-drive",
    "backslash-interior",
    "unc-path",
    "backslash-climb",
    "backslash-leading",
    "posix-absolute",
    "dotdot-climb",
    "dotdot-deep",
    "dir-entry-slash",
    "dir-entry-dot",
    "dir-entry-trailing-dot",
]

#: Names that must stay stageable — the non-over-rejection half of the
#: contract. ``a/./b.py`` stages through the dot segment to ``a/b.py``;
#: ``..x`` is a dot-led name, not a climb; ``C`` is a bare drive letter
#: with no colon, a legal POSIX filename.
_SAFE_MEMBERS: list[str] = [
    "main.py",
    "sub/dir/main.py",
    "a/./b.py",
    "..x/main.py",
    "C",
    "a..b/c...d/main.py",
]


class TestMemberStringRules:
    """The rule table of ``_unsafe_member_reason``, one case per rule."""

    @pytest.mark.parametrize(("name", "expected_reason"), _UNSAFE_MEMBERS, ids=_UNSAFE_IDS)
    def test_unsafe_member_names_are_refused(self, name: str, expected_reason: str) -> None:
        assert _unsafe_member_reason(name) == expected_reason

    @pytest.mark.parametrize("name", _SAFE_MEMBERS)
    def test_safe_member_names_are_not_over_rejected(self, name: str) -> None:
        assert _unsafe_member_reason(name) is None


# -- the public surface ------------------------------------------------------


class _HealthySandbox:
    """A sandbox that passes its own health check and must never be asked
    to run: every refusal test below expects the gate to refuse inside the
    staging path, before any execution."""

    async def healthcheck(self) -> bool:
        return True

    async def run(self, spec: Any) -> Any:
        raise AssertionError("a package refused at staging must never reach the sandbox")


def _installer(db: Database, sandbox: Any) -> PackageInstaller:
    """The production shape: a real scanner, the given sandbox, and the
    explicit unsigned-install opt-in, so a test reaches the smoke gate."""
    return PackageInstaller(
        db, scanner=AstSecurityScanner(), sandbox=sandbox, allow_unverified=True
    )


def _staged_package(members: dict[str, bytes], entrypoint: str) -> SkillPackage:
    """A package whose smoke gate would stage exactly ``members``.

    Built in memory on purpose: the staging loop must treat an in-memory
    package exactly like one loaded from an archive, and the member names
    no archive loader ever validated are precisely the surface these tests
    pin.
    """
    manifest = PackageManifest(
        package_name="staging_probe",
        version="1.0.0",
        kind="skill",
        publisher="acme",
        entrypoints=[entrypoint],
    )
    manifest.content_hash = SkillPackage.hash_files(members)
    return SkillPackage(manifest, members)


class TestStagingRefusals:
    """Each staging hazard is a smoke-gate refusal naming the member —
    a returned report, not a raised exception — and leaves zero rows."""

    async def _rows(self, db: Database) -> int:
        return await db.fetch_value("SELECT COUNT(*) FROM marketplace_packages") or 0

    async def test_a_mid_name_drive_component_is_refused(self, db: Database) -> None:
        """``sub/C:/evil/main.py`` passes a start-anchored drive check but
        resets the ``Path`` join to ``C:/evil/main.py`` on a Windows host."""
        installer = _installer(db, sandbox=_HealthySandbox())
        members = {"sub/C:/evil/main.py": _ENTRYPOINT}

        report = await installer.install(
            _staged_package(members, "sub/C:/evil/main.py"), mode=PermissionMode.AUTO
        )

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        reason = report.reason or ""
        assert "unsafe path" in reason
        assert "drive" in reason
        assert await self._rows(db) == 0

    async def test_a_zip_directory_entry_is_refused_not_crashed(self, db: Database) -> None:
        """A ``sub/`` member (common in third-party zips) names a directory,
        not a file: the old loop crashed out of ``install()`` with
        ``IsADirectoryError``/``FileExistsError`` — the archive choosing the
        exception type. A returned report is the not-crashed proof."""
        installer = _installer(db, sandbox=_HealthySandbox())
        members = {"sub/": b"", "main.py": _ENTRYPOINT}

        report = await installer.install(
            _staged_package(members, "main.py"), mode=PermissionMode.AUTO
        )

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        reason = report.reason or ""
        assert "unsafe path" in reason
        assert "directory entry" in reason
        assert await self._rows(db) == 0

    async def test_an_interior_backslash_member_is_refused(self, db: Database) -> None:
        """``dir\\main.py`` is two directories on Windows and climbs with
        ``..`` there; only a *leading* backslash used to be rejected."""
        installer = _installer(db, sandbox=_HealthySandbox())
        members = {"dir\\main.py": _ENTRYPOINT}

        report = await installer.install(
            _staged_package(members, "dir\\main.py"), mode=PermissionMode.AUTO
        )

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        reason = report.reason or ""
        assert "unsafe path" in reason
        assert "backslash" in reason
        assert await self._rows(db) == 0

    async def test_an_unstageable_member_is_refused_rather_than_escaping(
        self, db: Database
    ) -> None:
        """A 300-character member passes every string rule but the host
        cannot write it (``NAME_MAX`` is 255 here): the staging loop's
        fail-closed ``except OSError`` turns it into a refusal naming the
        member, bounded, with the exception's *type* only — its message
        quotes publisher bytes and is never included."""
        installer = _installer(db, sandbox=_HealthySandbox())
        long_name = "x" * 300 + ".json"
        members = {long_name: b"{}", "main.py": _ENTRYPOINT}

        report = await installer.install(
            _staged_package(members, "main.py"), mode=PermissionMode.AUTO
        )

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        reason = report.reason or ""
        assert "cannot be staged" in reason
        assert "(OSError)" in reason
        assert "x" * 64 in reason, "the quoted member must be bounded to 64 characters"
        assert long_name not in reason, "the whole member name must never reach the message"
        assert await self._rows(db) == 0


class TestSafeStagingStillInstalls:
    """The hardening must not over-reject: a safe nested package still
    stages, runs its entrypoint, and installs."""

    async def test_a_safe_nested_package_stages_and_installs(self, db: Database) -> None:
        installer = _installer(db, sandbox=SubprocessSandbox())
        members = {
            "lib/core.py": b"def run(q):\n    return q\n",
            "main.py": _ENTRYPOINT,
        }

        report = await installer.install(
            _staged_package(members, "main.py"), mode=PermissionMode.AUTO
        )

        assert report.installed
        assert InstallGate.SMOKE_TEST in report.passed_gates
        rows = await db.fetch_value("SELECT COUNT(*) FROM marketplace_packages") or 0
        assert rows == 1

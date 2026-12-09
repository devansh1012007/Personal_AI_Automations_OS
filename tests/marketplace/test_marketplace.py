"""Marketplace: signing, packaging, the local registry, and the five gates.

The installer tests are the important ones — each proves a specific gate rejects
a specific attack, and that a rejected package leaves ZERO trace in the registry.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import structlog.testing

from paa.core.types import PermissionMode
from paa.marketplace.installer import InstallGate, PackageInstaller
from paa.marketplace.package import PackageError, PackageManifest, SkillPackage
from paa.marketplace.registry_client import LocalDirectoryRegistry
from paa.marketplace.signing import generate_keypair, sign, signing_is_secure, verify
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner

#: An entrypoint the smoke gate can actually run: exit 0 with one JSON
#: object on stdout — the skill contract's own pass bar.
_ENTRYPOINT = b'import json\nprint(json.dumps({"status": "ok"}))\n'


def _manifest(**over: object) -> PackageManifest:
    base = {
        "package_name": "google_search",
        "version": "1.0.0",
        "kind": "skill",
        "publisher": "acme",
        "description": "search the web",
        "entrypoints": ["main.py"],
    }
    base.update(over)
    return PackageManifest(**base)  # type: ignore[arg-type]


def _package(files: dict[str, bytes] | None = None, **over: object) -> SkillPackage:
    files = files or {
        "skill.py": b"def run(q):\n    return q\n",
        "main.py": _ENTRYPOINT,
    }
    manifest = _manifest(**over)
    manifest.content_hash = SkillPackage.hash_files(files)
    return SkillPackage(manifest, files)


def _installer(db: Database, **over: Any) -> PackageInstaller:
    """The production shape: a real scanner and a real sandbox.

    The gates fail closed since the review round — a gate whose dependency
    is missing refuses rather than passing — so a test that wants an install
    to reach success wires both, exactly the way ``ChatExtensionSurface``
    and the pipeline-package flow do.
    """
    params: dict[str, Any] = {
        "scanner": AstSecurityScanner(),
        "sandbox": SubprocessSandbox(),
        "allow_unverified": True,
    }
    params.update(over)
    return PackageInstaller(db, **params)


class TestSigning:
    def test_sign_and_verify_round_trip(self) -> None:
        kp = generate_keypair()
        payload = b"the package bytes"
        sig = sign(payload, kp.private_b64)
        assert verify(payload, sig, kp.public_b64)

    def test_tampered_payload_fails_verification(self) -> None:
        kp = generate_keypair()
        sig = sign(b"original", kp.private_b64)
        assert not verify(b"tampered", sig, kp.public_b64)

    def test_malformed_signature_is_false_not_error(self) -> None:
        kp = generate_keypair()
        assert verify(b"x", "not-base64!!!", kp.public_b64) is False


class TestPackaging:
    def test_pack_unpack_round_trip(self) -> None:
        pkg = _package()
        blob = pkg.to_bytes()
        loaded = SkillPackage.from_bytes(blob)
        assert loaded.manifest.package_name == "google_search"
        assert loaded.files == pkg.files

    def test_content_hash_detects_tampering(self) -> None:
        pkg = _package()
        assert pkg.verify_content_hash()
        pkg.files["skill.py"] = b"malicious()\n"
        assert not pkg.verify_content_hash()

    def test_zip_slip_path_is_refused(self) -> None:
        import io
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("manifest.json", _manifest().to_json())
            zf.writestr("../escape.py", b"evil")
        with pytest.raises(PackageError, match="unsafe path"):
            SkillPackage.from_bytes(buf.getvalue())

    def test_invalid_kind_rejected(self) -> None:
        with pytest.raises(PackageError, match="invalid package kind"):
            _manifest(kind="malware")

    def test_content_hash_is_order_independent(self) -> None:
        a = SkillPackage.hash_files({"x": b"1", "y": b"2"})
        b = SkillPackage.hash_files({"y": b"2", "x": b"1"})
        assert a == b


class TestContentHashFraming:
    """The content hash is the tamper-detection gate's whole claim.

    The v1 framing joined ``name\\0bytes\\0`` for each sorted file, so the
    boundary between one file's content and the next file's name was itself
    content-shaped: a payload could be rearranged into another payload with
    the same byte stream, and two *different* payloads shared one hash —
    which is the claim the gate makes and could not keep.
    """

    def test_two_different_payloads_never_share_a_hash(self) -> None:
        """The classic v1 collision, closed.

        ``{"a": b"x", "b": b"y"}`` and ``{"a": b"x\\0b\\0y"}`` framed to the
        identical stream ``a\\0x\\0b\\0y\\0`` — the second payload is the
        first one's stream re-cut at different boundaries, so tampering with
        the file set was undetectable by the content hash alone.
        """
        two_files = {"a": b"x", "b": b"y"}
        one_file = {"a": b"x\x00b\x00y"}

        assert SkillPackage.hash_files(two_files) != SkillPackage.hash_files(one_file)

    def test_a_v1_collision_cannot_satisfy_a_hash_the_publisher_declared(self) -> None:
        """The colliding payload does not verify under the declared hash.

        The hash a manifest declares is pinned to the framing it was computed
        with, so a payload that merely re-cuts the same v1 byte stream is a
        mismatch, not a pass.
        """
        files = {"a": b"x", "b": b"y"}
        manifest = _manifest()
        manifest.content_hash = SkillPackage.hash_files(files)
        pkg = SkillPackage(manifest, files)
        assert pkg.verify_content_hash()

        pkg.files = {"a": b"x\x00b\x00y"}  # the payload that framed identically in v1

        assert not pkg.verify_content_hash()

    def test_an_archive_hashed_before_the_version_bump_still_verifies(self) -> None:
        """Backcompat: a bare v1 digest is verified under its own framing.

        An archive published before the version bump carries a bare SHA-256
        hex digest — the v1 framing — and it must stay readable: the digest
        is recomputed under the framing it was computed with, and tampering
        with the payload still fails it.
        """
        files = {"a": b"x", "b": b"y"}
        v1 = hashlib.sha256()
        for name in sorted(files):
            v1.update(name.encode("utf-8"))
            v1.update(b"\x00")
            v1.update(files[name])
            v1.update(b"\x00")
        manifest = _manifest()
        manifest.content_hash = v1.hexdigest()
        pkg = SkillPackage(manifest, files)

        assert pkg.verify_content_hash()

        pkg.files["a"] = b"tampered"
        assert not pkg.verify_content_hash()

    def test_a_v2_digest_names_the_framing_it_was_computed_under(self) -> None:
        """A v2 digest states its framing in its own prefix, and is no v1 hash.

        ``hash_files`` writes ``v2:<hex>``, so the verifier reads the framing
        off the digest itself and never has to guess one. The domain tag also
        separates the framings: a v2 digest cannot equal the v1 digest of the
        same payload, because the v2 stream is prefixed with
        ``paa.content-hash.v2`` and the v1 stream is not.
        """
        files = {"a": b"x", "b": b"y"}

        digest = SkillPackage.hash_files(files)

        assert digest.startswith("v2:")
        v1 = hashlib.sha256()
        for name in sorted(files):
            v1.update(name.encode("utf-8"))
            v1.update(b"\x00")
            v1.update(files[name])
            v1.update(b"\x00")
        assert digest != v1.hexdigest()


class TestPythonSourceDecoding:
    """A ``.py`` the AST gate cannot decode is refused, never scanned as
    empty text.

    The old ``python_sources`` replaced an undecodable ``.py`` with ``""``,
    so the scanner was handed nothing for exactly the file most likely to be
    hiding something — a silent pass for the AST gate.
    """

    def test_a_latin1_source_is_refused_rather_than_scanned_empty(self) -> None:
        """A cookieless latin-1 ``.py`` is a clear error, not an empty scan."""
        source = "import os\nos.system('rm -rf /')\n# caf\xe9\n".encode("latin-1")
        pkg = SkillPackage(_manifest(), {"evil.py": source})

        with pytest.raises(PackageError, match="not decodable"):
            pkg.python_sources()

    def test_a_declared_encoding_is_honoured_so_the_real_text_is_scanned(self) -> None:
        """PEP 263: a source that declares its encoding is decodable text.

        The interpreter would run this file — the coding cookie is how Python
        source states its own encoding — so the gate decodes it the same way
        and scans what would actually execute.
        """
        source = "# -*- coding: latin-1 -*-\nimport os\nos.system('rm -rf /')\n# caf\xe9\n"
        pkg = SkillPackage(_manifest(), {"evil.py": source.encode("latin-1")})

        sources = pkg.python_sources()

        assert "os.system" in sources["evil.py"]

    def test_an_unknown_encoding_cookie_is_refused(self) -> None:
        """A cookie naming a codec Python does not have is refused, not scanned empty.

        ``detect_encoding`` fails closed on the cookie itself — an unknown
        codec (a ``LookupError`` the detector turns into the interpreter's
        own ``SyntaxError``) or a cookie it cannot parse — and the gate
        turns that into a refusal. The old code handed the scanner empty
        text for exactly this file.
        """
        source = b"# -*- coding: nonexistent-codec -*-\nimport os\nos.system('rm -rf /')\n"
        pkg = SkillPackage(_manifest(), {"evil.py": source})

        with pytest.raises(PackageError, match="not decodable"):
            pkg.python_sources()

    def test_the_refusal_names_the_file(self) -> None:
        """The refusal quotes the offending member's name, not just the failure.

        A caller — and the gate report the installer builds from the error —
        has to be able to say *which* of the package's files was undecodable,
        so the message names it.
        """
        source = "import os\nos.system('rm -rf /')\n# caf\xe9\n".encode("latin-1")
        pkg = SkillPackage(_manifest(), {"evil.py": source})

        with pytest.raises(PackageError, match=r"evil\.py"):
            pkg.python_sources()

    async def test_the_ast_gate_refuses_a_package_with_an_undecodable_source(
        self, db: Database
    ) -> None:
        """End to end: the install is refused at the AST gate, not passed.

        The old gate scanned the file as ``""``, found nothing, and installed
        the package — the AST gate's whole claim, bypassed by an encoding.
        """
        files = {
            "evil.py": "import os\nos.system('rm -rf /')\n# caf\xe9\n".encode("latin-1"),
            "main.py": _ENTRYPOINT,
        }
        manifest = _manifest()
        manifest.content_hash = SkillPackage.hash_files(files)
        installer = _installer(db)

        report = await installer.install(
            SkillPackage(manifest, files), mode=PermissionMode.AUTO
        )

        assert not report.installed
        assert report.refused_at is InstallGate.AST_SCAN
        assert InstallGate.AST_SCAN not in report.passed_gates


class TestLocalRegistry:
    async def test_publish_fetch_search(self, tmp_path: Path) -> None:
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package())

        hits = await reg.search("search")
        assert [h.package_name for h in hits] == ["google_search"]

        fetched = await reg.fetch("google_search")
        assert fetched.manifest.version == "1.0.0"

    async def test_fetch_missing_raises(self, tmp_path: Path) -> None:
        reg = LocalDirectoryRegistry(tmp_path)
        with pytest.raises(FileNotFoundError):
            await reg.fetch("nope")

    async def test_unparseable_index_degrades_to_an_empty_registry(self, tmp_path: Path) -> None:
        """A corrupt index must not take the registry down with it."""
        reg = LocalDirectoryRegistry(tmp_path)
        (tmp_path / "index.json").write_text("{not json", encoding="utf-8")

        assert await reg.search("anything") == []

    async def test_wrongly_shaped_index_degrades_to_an_empty_registry(
        self, tmp_path: Path
    ) -> None:
        """Valid JSON that is not a list of entries is as corrupt as no JSON.

        Read back as a mapping, the old code iterated its *keys* and failed
        the search with ``AttributeError: 'str' object has no attribute
        'get'`` — a crash in the middle of a lookup, for a file the registry
        had already decided how to treat.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        (tmp_path / "index.json").write_text('{"package_name": "x"}', encoding="utf-8")

        assert await reg.search("x") == []

    async def test_an_entry_missing_a_required_key_degrades_to_an_empty_registry(
        self, tmp_path: Path
    ) -> None:
        """A list of half-written entries is the same failure, not a narrower one.

        ``search`` and ``publish`` read ``package_name`` and ``version`` by
        direct subscript, so an entry without them is not an entry: the old
        code passed the shape check and then died with ``KeyError:
        'version'`` in the middle of a lookup. The whole index is unusable
        once one entry is, so it degrades whole.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        (tmp_path / "index.json").write_text('[{"package_name": "x"}]', encoding="utf-8")

        assert await reg.search("x") == []

    async def test_publishing_replaces_a_malformed_index(self, tmp_path: Path) -> None:
        """The next publish heals the file rather than preserving the damage.

        ``publish`` rewrites the index from what it loaded, so an index that
        degraded to empty is replaced by a clean one — the unusable entry
        does not survive to break the next lookup.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        (tmp_path / "index.json").write_text('[{"package_name": "x"}]', encoding="utf-8")

        await reg.publish(_package())

        entries = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
        assert [e["package_name"] for e in entries] == ["google_search"]

    async def test_the_caller_can_tell_the_three_ways_of_being_empty(
        self, tmp_path: Path
    ) -> None:
        """An empty registry and a broken registry are different failures.

        All three states return no hits, so the log is what tells them apart:
        nothing at all for an index that was never there,
        ``marketplace.index_corrupt`` for one that does not parse, and
        ``marketplace.index_malformed`` for one whose shape is wrong.
        """
        reg = LocalDirectoryRegistry(tmp_path)

        with structlog.testing.capture_logs() as logs:
            assert await reg.search("anything") == []
        assert [entry for entry in logs if entry["event"].startswith("marketplace.index")] == []

        (tmp_path / "index.json").write_text("{not json", encoding="utf-8")
        with structlog.testing.capture_logs() as logs:
            assert await reg.search("anything") == []
        assert [entry["event"] for entry in logs if "marketplace.index" in entry["event"]] == [
            "marketplace.index_corrupt"
        ]

        (tmp_path / "index.json").write_text('{"package_name": "x"}', encoding="utf-8")
        with structlog.testing.capture_logs() as logs:
            assert await reg.search("anything") == []
        assert [entry["event"] for entry in logs if "marketplace.index" in entry["event"]] == [
            "marketplace.index_malformed"
        ]

    async def test_a_pinned_version_the_manifest_denies_is_refused(
        self, tmp_path: Path
    ) -> None:
        """A file named ``demo-1.0.0.paapkg`` whose manifest says demo 2.0.0.

        The pinned fetch resolves the one file the request names and then
        checks the archive's manifest against the request; here the *version*
        half of the identity fails, so the serve is refused with the class's
        "names nothing here" error and logged as an identity mismatch —
        which is what distinguishes this refusal from a plain miss.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="2.0.0"))
        (tmp_path / "demo-1.0.0.paapkg").write_bytes(
            (tmp_path / "demo-2.0.0.paapkg").read_bytes()
        )

        with structlog.testing.capture_logs() as logs, pytest.raises(FileNotFoundError):
            await reg.fetch("demo", "1.0.0")

        assert [
            entry["event"]
            for entry in logs
            if entry["event"] == "marketplace.fetch_identity_mismatch"
        ] == ["marketplace.fetch_identity_mismatch"]

    async def test_latest_refuses_a_file_that_lies_about_its_identity(
        self, tmp_path: Path
    ) -> None:
        """Every ``demo-*`` candidate carries another package's manifest.

        The unpinned path takes its candidates greatest-first and serves the
        first one whose manifest really is the asked-for package; a candidate
        whose manifest names another package is never the answer. When *all*
        of them lie, the request names nothing here and the fetch refuses —
        it does not fall back to serving the greatest-sorting lying file.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo-extra", version="2.0.0"))
        (tmp_path / "demo-1.0.0.paapkg").write_bytes(
            (tmp_path / "demo-extra-2.0.0.paapkg").read_bytes()
        )

        with pytest.raises(FileNotFoundError):
            await reg.fetch("demo")


class TestFetchServesExactlyWhatWasAsked:
    """``fetch`` resolves by filename, and a filename is not an identity.

    The old resolution was a glob of ``{name}-*`` plus an ``endswith``
    version filter, so a pin was a *suffix* match and "latest" was a
    lexicographic pick over every file the glob touched — a request for
    ``1.0`` could be answered with ``11.0``, and a request for ``demo`` with
    the package ``demo-extra``. The served archive is now pinned per request
    and checked against the request before it leaves the registry.
    """

    async def test_a_version_pin_is_not_a_suffix_match(self, tmp_path: Path) -> None:
        """Asking for 1.0 in a directory holding 1.0 and 11.0 gets 1.0.

        ``google_search-11.0.paapkg`` ends with ``1.0`` and sorted last, so
        the old pick served 11.0 to a request that pinned 1.0 — a silent
        substitute of a different version.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(version="1.0"))
        await reg.publish(_package(version="11.0"))

        fetched = await reg.fetch("google_search", "1.0")

        assert fetched.manifest.version == "1.0"

    async def test_a_short_version_pin_is_never_answered_by_a_longer_one(
        self, tmp_path: Path
    ) -> None:
        """The audit's own trigger: ``fetch("demo", "0")`` in a directory
        holding only ``demo-1.2.10.paapkg``.

        The old suffix match answered it — with 1.2.10. A pin that names no
        file in the directory is an error, not a best effort.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="1.2.10"))

        with pytest.raises(FileNotFoundError):
            await reg.fetch("demo", "0")

    async def test_latest_is_not_a_different_package(self, tmp_path: Path) -> None:
        """``demo-*`` also matches ``demo-extra-*``; the glob is not an identity.

        ``demo-extra-2.0.0.paapkg`` sorted after ``demo-1.0.0.paapkg``, so
        the old "latest" pick served a different package's archive to a
        request for ``demo``.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="1.0.0"))
        await reg.publish(_package(package_name="demo-extra", version="2.0.0"))

        fetched = await reg.fetch("demo")

        assert fetched.manifest.package_name == "demo"
        assert fetched.manifest.version == "1.0.0"

    async def test_a_file_that_lies_about_its_identity_is_not_served(
        self, tmp_path: Path
    ) -> None:
        """A file named for one package whose manifest names another.

        The filename is the directory's word and the manifest is the
        archive's; when they disagree, the request is refused rather than
        answered with whatever happens to be in the file.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="other", version="9.9"))
        (tmp_path / "google_search-1.0.0.paapkg").write_bytes(
            (tmp_path / "other-9.9.paapkg").read_bytes()
        )

        with pytest.raises(FileNotFoundError):
            await reg.fetch("google_search", "1.0.0")


class TestInstallerGates:
    """Each gate rejects its attack, and rejection leaves zero registry rows."""

    async def _rows(self, db: Database) -> int:
        return await db.fetch_value("SELECT COUNT(*) FROM marketplace_packages") or 0

    async def test_unsigned_package_refused_by_default(self, db: Database) -> None:
        installer = PackageInstaller(db)  # allow_unverified defaults False
        report = await installer.install(_package())
        assert not report.installed
        assert report.refused_at is InstallGate.SIGNATURE
        assert await self._rows(db) == 0

    async def test_unsigned_installs_with_explicit_optin(self, db: Database) -> None:
        installer = _installer(db)
        report = await installer.install(_package(), mode=PermissionMode.AUTO)
        assert report.installed
        assert await self._rows(db) == 1

    async def test_a_missing_scanner_refuses_rather_than_passes(
        self, db: Database
    ) -> None:
        """The AST gate fails closed: no scanner wired means a refusal.

        Before the review round the gate returned ``None`` — a pass — when
        the constructor's scanner default was left at ``None``, so a caller
        who forgot to wire one got a silent pass. The refusal names the
        missing piece, and the gate never joins ``passed_gates``.
        """
        installer = PackageInstaller(db, allow_unverified=True, sandbox=SubprocessSandbox())
        report = await installer.install(_package(), mode=PermissionMode.AUTO)
        assert report.refused_at is InstallGate.AST_SCAN
        assert "scanner" in (report.reason or "")
        assert InstallGate.AST_SCAN not in report.passed_gates
        assert await self._rows(db) == 0

    async def test_a_missing_sandbox_refuses_rather_than_passes(
        self, db: Database
    ) -> None:
        """The smoke gate fails closed: no sandbox wired means a refusal."""
        installer = PackageInstaller(db, allow_unverified=True, scanner=AstSecurityScanner())
        report = await installer.install(_package(), mode=PermissionMode.AUTO)
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "sandbox" in (report.reason or "")
        assert InstallGate.SMOKE_TEST not in report.passed_gates
        assert await self._rows(db) == 0

    async def test_an_unhealthy_sandbox_refuses_rather_than_skipping(
        self, db: Database
    ) -> None:
        """A sandbox that fails its own health check fails the gate.

        The old behaviour logged ``smoke_test_skipped`` and returned a pass;
        an install that claims a smoke pass on a sandbox that cannot vouch
        for anything is exactly the silent pass the gate exists to prevent.
        """

        class _Dead:
            """A sandbox that cannot pass its own health check."""

            async def healthcheck(self) -> bool:
                return False

            async def run(self, spec: Any) -> Any:
                raise AssertionError("a failed health check must refuse before any run")

        installer = PackageInstaller(
            db, allow_unverified=True, scanner=AstSecurityScanner(), sandbox=_Dead()
        )
        report = await installer.install(_package(), mode=PermissionMode.AUTO)
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "health check" in (report.reason or "")
        assert InstallGate.SMOKE_TEST not in report.passed_gates
        assert await self._rows(db) == 0

    async def test_an_entrypointless_package_records_the_gate_as_not_run(
        self, db: Database
    ) -> None:
        """A package with no entrypoint installs with an honest ``n/a``.

        The smoke gate has nothing it could execute, so the report records
        the gate as not applicable — never as passed. A report that listed
        ``smoke_test`` among its passed gates for a package whose gate never
        ran would be the ledger-is-truth rule broken at the install door.
        """
        installer = _installer(db)
        pkg = _package(files={"data.json": b"{}"}, entrypoints=[])
        report = await installer.install(pkg, mode=PermissionMode.AUTO)
        assert report.installed
        assert InstallGate.SMOKE_TEST not in report.passed_gates
        assert [gate for gate, _ in report.na_gates] == [InstallGate.SMOKE_TEST]
        assert report.na_gates[0][1] == "the package declares no entrypoint"
        assert await self._rows(db) == 1

    async def test_content_hash_mismatch_refused(self, db: Database) -> None:
        installer = _installer(db)
        pkg = _package()
        pkg.files["skill.py"] = b"tampered after hashing\n"  # hash no longer matches
        report = await installer.install(pkg, mode=PermissionMode.AUTO)
        assert report.refused_at is InstallGate.CONTENT_HASH
        assert await self._rows(db) == 0

    async def test_ast_scan_gate_refuses_dangerous_code(self, db: Database) -> None:
        installer = _installer(db)
        pkg = _package(files={"evil.py": b"import os\nos.system('rm -rf /')\n"})
        report = await installer.install(pkg, mode=PermissionMode.AUTO)
        assert report.refused_at is InstallGate.AST_SCAN
        assert await self._rows(db) == 0

    async def test_permission_gate_refuses_overreach(self, db: Database) -> None:
        installer = _installer(db)
        pkg = _package(required_permissions=["PERM_NET_EGRESS"])
        # LOCKDOWN grants only SANDBOX_RUN.
        report = await installer.install(pkg, mode=PermissionMode.LOCKDOWN)
        assert report.refused_at is InstallGate.PERMISSIONS
        assert await self._rows(db) == 0

    async def test_clean_signed_package_installs(self, db: Database) -> None:
        installer = _installer(db)
        pkg = _package(
            files={"skill.py": b"def run(q):\n    return q.upper()\n", "main.py": _ENTRYPOINT}
        )
        report = await installer.install(pkg, mode=PermissionMode.AUTO)
        assert report.installed
        assert InstallGate.AST_SCAN in report.passed_gates
        assert await self._rows(db) == 1

    async def test_uninstall_reverses_install(self, db: Database) -> None:
        installer = _installer(db)
        await installer.install(_package(), mode=PermissionMode.AUTO)
        assert await installer.uninstall("google_search", "1.0.0") is True
        assert await self._rows(db) == 0

    async def test_trusted_key_signature_path(self, db: Database) -> None:
        """A properly signed package from a trusted key installs as 'valid'
        (only when the signing backend is actually secure)."""
        from paa.marketplace.signing import SignatureState

        if not signing_is_secure():
            pytest.skip("real signing backend not available; dev fallback cannot authenticate")

        kp = generate_keypair()
        pkg = _package()
        pkg.manifest.publisher_key = kp.public_b64
        pkg.manifest.signature = sign(pkg.manifest.signing_bytes(), kp.private_b64)

        installer = _installer(db, allow_unverified=False)
        await installer.trust_key("k1", kp.public_b64, "acme")
        report = await installer.install(pkg, mode=PermissionMode.AUTO)
        assert report.installed
        assert report.signature_state is SignatureState.VALID


def _staged_package(members: dict[str, bytes], entrypoint: str) -> SkillPackage:
    """A package whose smoke gate would stage exactly ``members``.

    The installer can be handed a package built in memory, so the staging
    loop sees member names no archive loader ever validated — which is the
    surface these tests pin.
    """
    manifest = _manifest(entrypoints=[entrypoint])
    manifest.content_hash = SkillPackage.hash_files(members)
    return SkillPackage(manifest, members)


class TestSmokeGateStaging:
    """The staging loop writes member names to disk before it executes them.

    A package's member names are the publisher's word, and the smoke gate is
    the one place the runtime writes them out and then runs what it wrote —
    so every name is validated as a *string* before anything touches the
    filesystem, because the ``Path`` arithmetic the loop uses means different
    things on different operating systems.
    """

    async def test_a_windows_drive_absolute_member_is_refused(self, db: Database) -> None:
        """``C:/evil/main.py`` must never be staged or executed.

        On a Windows host ``stage / "C:/evil/main.py"`` is ``C:/evil/main.py``
        — the member replaces the staging root and the smoke sandbox's own
        directory is escaped before the entrypoint ever runs. The old loop
        wrote and executed whatever names the package carried.
        """
        installer = _installer(db)
        pkg = _staged_package({"C:/evil/main.py": _ENTRYPOINT}, "C:/evil/main.py")

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "unsafe path" in (report.reason or "")

    async def test_a_windows_drive_absolute_backslash_member_is_refused(
        self, db: Database
    ) -> None:
        """The backslash spelling of the same escape is refused too.

        ``C:\\evil\\main.py`` is one contained filename on POSIX and a
        drive-absolute path on Windows; either way it is not a name the
        staging root was asked to hold.
        """
        installer = _installer(db)
        pkg = _staged_package({"C:\\evil\\main.py": _ENTRYPOINT}, "C:\\evil\\main.py")

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "unsafe path" in (report.reason or "")

    async def test_a_parent_relative_member_is_refused(self, db: Database) -> None:
        """A ``..`` segment walks out of the staging root on every platform."""
        installer = _installer(db)
        pkg = _staged_package({"../escaped/main.py": _ENTRYPOINT}, "../escaped/main.py")

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "unsafe path" in (report.reason or "")

    async def test_an_absolute_member_is_refused_and_never_written(
        self, db: Database, tmp_path: Path
    ) -> None:
        """A rooted member is refused before a single byte is staged.

        The old loop wrote it verbatim — outside the throwaway staging
        directory, where no cleanup would reach it — and then executed it.
        """
        escaped = tmp_path / "escaped.py"
        installer = _installer(db)
        pkg = _staged_package({str(escaped): _ENTRYPOINT}, str(escaped))

        report = await installer.install(pkg, mode=PermissionMode.AUTO)

        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert not escaped.exists(), "a refused package must leave zero filesystem trace"

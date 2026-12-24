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
from hypothesis import given
from hypothesis import strategies as st

from paa.core.types import PermissionMode
from paa.marketplace.installer import InstallGate, PackageInstaller
from paa.marketplace.package import PackageError, PackageManifest, SkillPackage
from paa.marketplace.registry_client import LocalDirectoryRegistry, _latest_key
from paa.marketplace.signing import generate_keypair, sign, signing_is_secure, verify
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner

#: An entrypoint the smoke gate can actually run: exit 0 with one JSON
#: object on stdout — the skill contract's own pass bar.
_ENTRYPOINT = b'import json\nprint(json.dumps({"status": "ok"}))\n'

#: The characters a publishable version may carry — ``_VERSION_RE``'s own
#: alphabet, drawn from so the ordering property test spans exactly the
#: grammar the registry accepts (the shape's "first character is
#: alphanumeric" rule is irrelevant to the ordering invariant, which must
#: hold for any strings at all).
_PUBLISHABLE_VERSION_CHARS = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ._+~-"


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

    async def test_latest_is_version_ordered_not_filename_ordered(
        self, tmp_path: Path
    ) -> None:
        """The issue's own case: 1.9.0 on disk alongside 1.10.0.

        The unpinned walk used to sort ``Path`` objects — byte-wise string
        comparison, where ``"1.9.0" > "1.10.0"`` — so a request for the
        latest ``demo`` was served the *older* package. "Latest" now orders
        candidates by real version precedence, and the unpinned fetch
        answers 1.10.0.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="1.9.0"))
        await reg.publish(_package(package_name="demo", version="1.10.0"))

        fetched = await reg.fetch("demo")

        assert fetched.manifest.version == "1.10.0"

    async def test_a_release_outranks_its_own_prerelease(
        self, tmp_path: Path
    ) -> None:
        """1.10.0 and 1.10.0-rc1 on disk: the release is the latest.

        SemVer rule 9 — a prerelease has lower precedence than its own
        release. The filename string order happens to agree here (the
        ``.paapkg`` suffix flips ``-`` below ``.``), so this pins the
        precedence rule itself: a future key that sorts prereleases above
        releases fails here even when string order would have saved it.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="1.10.0-rc1"))
        await reg.publish(_package(package_name="demo", version="1.10.0"))

        fetched = await reg.fetch("demo")

        assert fetched.manifest.version == "1.10.0"

    async def test_numeric_prerelease_identifiers_compare_numerically(
        self, tmp_path: Path
    ) -> None:
        """2.0.0-9 and 2.0.0-10 on disk: the tenth is the latest.

        SemVer rule 11 — numeric prerelease identifiers compare
        numerically. As strings ``"2.0.0-9" > "2.0.0-10"``, so the old
        filename order served the *ninth* candidate build to a request
        for the newest.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="2.0.0-9"))
        await reg.publish(_package(package_name="demo", version="2.0.0-10"))

        fetched = await reg.fetch("demo")

        assert fetched.manifest.version == "2.0.0-10"

    async def test_an_unparseable_version_loses_to_a_semver_one(
        self, tmp_path: Path
    ) -> None:
        """``abc`` publishes (the version grammar is open) but never wins.

        The registry accepts any ``_VERSION_RE``-shaped version, so
        "latest" must be a total order over that *open* grammar, not just
        over semver: an unparseable version sorts below every parseable
        one, deterministically tie-broken by its own string. As a filename
        ``demo-abc.paapkg`` sorted above ``demo-1.0.0.paapkg``, so the old
        order served it as "latest".
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="abc"))
        await reg.publish(_package(package_name="demo", version="1.0.0"))

        fetched = await reg.fetch("demo")

        assert fetched.manifest.version == "1.0.0"

    async def test_an_unparseable_version_is_still_served_when_it_is_all_there_is(
        self, tmp_path: Path
    ) -> None:
        """A registry holding only ``demo-abc`` still answers ``fetch("demo")``.

        The bottom tier is a *ranking*, not a refusal: the registry serves
        what it holds, manifest-verified, and only a miss — no candidate
        whose manifest is the asked-for package at the version its own
        filename names — is an error. A directory whose one version does
        not parse as semver is not an empty registry.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="abc"))

        fetched = await reg.fetch("demo")

        assert fetched.manifest.version == "abc"

    async def test_build_metadata_ties_break_deterministically(
        self, tmp_path: Path
    ) -> None:
        """1.0.0+b1 and 1.0.0+b2: equal precedence, one deterministic answer.

        SemVer rule 10 — build metadata is ignored by precedence, so the
        two files have no defined "newer". The pick falls to a stable
        tie-break (the version string) instead of glob order or a coin
        flip, and two consecutive unpinned fetches over the same directory
        answer identically — "latest" must be a selection, not a sample.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="1.0.0+b1"))
        await reg.publish(_package(package_name="demo", version="1.0.0+b2"))

        first = await reg.fetch("demo")
        second = await reg.fetch("demo")

        assert first.manifest.version == "1.0.0+b2"
        assert second.manifest.version == first.manifest.version

    async def test_a_semver_shape_outranks_a_looser_one(self, tmp_path: Path) -> None:
        """``1.0`` and ``1.0.0`` both publish; ``1.0.0`` is the latest.

        The open grammar and the semver grammar meet in one directory, and
        the rule is stated rather than accidental: a parseable semver
        version outranks a shape semver cannot read. The old string order
        served ``1.0`` here — ``"demo-1.0.paapkg" > "demo-1.0.0.paapkg"``
        as strings.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="1.0"))
        await reg.publish(_package(package_name="demo", version="1.0.0"))

        fetched = await reg.fetch("demo")

        assert fetched.manifest.version == "1.0.0"

    async def test_a_file_that_lies_about_its_version_is_not_served(
        self, tmp_path: Path
    ) -> None:
        """A file named ``demo-1.10.0.paapkg`` whose manifest says demo 9.9.

        The unpinned walk's guard is the manifest, and it now checks the
        full identity the filename claims: a file whose manifest names the
        asked-for package but *not* the version its filename claims is a
        lie, and a lie about being the newest must not win "latest". The
        walk skips it — logged with the same identity-mismatch event the
        pinned path emits — and serves the newest honest file instead;
        the old walk served the greatest-sorting file's manifest, 9.9,
        here.
        """
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="9.9"))
        (tmp_path / "demo-1.10.0.paapkg").write_bytes(
            (tmp_path / "demo-9.9.paapkg").read_bytes()
        )
        await reg.publish(_package(package_name="demo", version="1.9.0"))

        with structlog.testing.capture_logs() as logs:
            fetched = await reg.fetch("demo")

        assert fetched.manifest.version == "1.9.0"
        assert [
            entry["event"]
            for entry in logs
            if entry["event"] == "marketplace.fetch_identity_mismatch"
        ] == ["marketplace.fetch_identity_mismatch"]

    @given(
        a=st.text(alphabet=_PUBLISHABLE_VERSION_CHARS, min_size=1, max_size=64),
        b=st.text(alphabet=_PUBLISHABLE_VERSION_CHARS, min_size=1, max_size=64),
    )
    def test_the_latest_key_is_a_total_order_over_the_publishable_grammar(
        self, a: str, b: str
    ) -> None:
        """For any two publishable versions, exactly one of <, ==, > holds.

        "Latest" is a *selection*, and a selection over the registry's
        open version grammar needs an order that is total — every pair
        comparable, no pair raising, no pair silently unordered — or the
        newest file depends on which two the glob returned. The key
        provides totality by construction: every key is the same six-tuple
        shape, and the trailing original string tie-breaks whatever the
        grammar itself cannot order. Deterministic too: the same version
        keys to the same tuple every time, so the same directory answers
        the same "latest" on every fetch.
        """
        ka, kb = _latest_key(a), _latest_key(b)

        assert (ka < kb) + (ka == kb) + (ka > kb) == 1
        assert _latest_key(a) == ka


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

    async def test_smoke_gate_runs_under_the_backend_interpreter(
        self, db: Database
    ) -> None:
        """#128: the host's sys.executable is not visible inside the worker
        image, so the smoke gate must take the interpreter from the backend."""
        seen: list[Any] = []

        class _Recording:
            def python_interpreter(self) -> str:
                return "python3"

            async def healthcheck(self) -> bool:
                return True

            async def run(self, spec: Any) -> Any:
                seen.append(spec)
                from paa.sandbox.base import SandboxResult

                return SandboxResult(exit_code=0, stdout='{"status": "ok"}')

        installer = PackageInstaller(
            db,
            allow_unverified=True,
            scanner=AstSecurityScanner(),
            sandbox=_Recording(),
        )
        await installer.install(_package(), mode=PermissionMode.AUTO)
        assert seen, "the smoke gate never reached the sandbox"
        assert seen[0].command[0] == "python3"

    async def test_a_fabricated_pass_from_no_containment_refuses(
        self, db: Database
    ) -> None:
        """Exit 0 + JSON is the *shape* of a pass, not the proof of one.

        A backend that reports ``isolation_level=NONE`` executed nothing a
        sandbox could vouch for — a canned result from a dry-run double
        looks exactly like a pass. The gate records what actually ran, and
        nothing did, so it refuses like the no-sandbox and health-check
        cases do.
        """

        class _Fabricating:
            """A sandbox that passes its health check and 'runs' nothing."""

            def python_interpreter(self) -> str:
                return "python3"

            async def healthcheck(self) -> bool:
                return True

            async def run(self, spec: Any) -> Any:
                from paa.sandbox.base import SandboxResult

                return SandboxResult(exit_code=0, stdout='{"status": "ok"}')

        installer = PackageInstaller(
            db,
            allow_unverified=True,
            scanner=AstSecurityScanner(),
            sandbox=_Fabricating(),
        )
        report = await installer.install(_package(), mode=PermissionMode.AUTO)
        assert not report.installed
        assert report.refused_at is InstallGate.SMOKE_TEST
        assert "no containment" in (report.reason or "")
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


# -- WS-M12 (P2 wave) -------------------------------------------------------


class TestSameVersionReinstall:
    """A same-version reinstall rewrites the row that attests the bytes.

    A trusted publisher republishing ``(name, 1.0.0)`` with different code
    passes all five gates against the *new* manifest, and the staged files
    are overwritten with the new content — so a row that kept the incumbent's
    ``manifest``, ``content_hash``, ``signature`` or ``trust_score`` would
    attest bytes that are no longer on disk or signed, exactly the audit
    corruption the five-gate design promises not to leave behind.
    """

    async def _installed_row(self, db: Database, files: dict[str, bytes]) -> Any:
        installer = _installer(db)
        report = await installer.install(_package(files=files), mode=PermissionMode.AUTO)
        assert report.installed, report.reason
        row = await db.fetch_one("SELECT * FROM marketplace_packages")
        assert row is not None
        return row

    async def test_a_reinstall_updates_the_whole_attestation(self, db: Database) -> None:
        first = await self._installed_row(
            db, {"skill.py": b"def run(q):\n    return 'v1'\n", "main.py": _ENTRYPOINT}
        )
        second_files = {
            "skill.py": b"def run(q):\n    return 'v2'\n",
            "main.py": _ENTRYPOINT,
        }
        second = _package(files=second_files)
        second_row = await self._installed_row(db, second_files)

        # Still one row — the conflict key did its job.
        count = await db.fetch_value("SELECT COUNT(*) FROM marketplace_packages")
        assert count == 1

        # The row now attests the *new* bytes, not the incumbent's.
        assert second_row["content_hash"] == second.manifest.content_hash
        assert second_row["content_hash"] != first["content_hash"]
        assert json.loads(second_row["manifest"])["content_hash"] == second.manifest.content_hash

        # And trust_score agrees with signature_state — the old row could
        # carry 'unverified' with trust_score 1.0 (or the reverse).
        assert second_row["trust_score"] == (
            1.0 if second_row["signature_state"] == "valid" else 0.0
        )

    async def test_a_reinstall_of_identical_bytes_keeps_a_consistent_row(
        self, db: Database
    ) -> None:
        files = {"skill.py": b"def run(q):\n    return q\n", "main.py": _ENTRYPOINT}
        first = await self._installed_row(db, files)
        second = await self._installed_row(db, files)

        assert second["content_hash"] == first["content_hash"]
        assert second["trust_score"] == first["trust_score"]


class TestNestedManifestIsPayload:
    """``from_directory`` excludes the *root* manifest, not every file named
    ``manifest.json``.

    A browser-extension or node package bundled inside the skill legitimately
    carries a nested ``manifest.json``; the old basename comparison dropped
    it silently — out of ``files``, out of the content hash and out of the
    built archive — so the ``.paapkg`` was missing files the source directory
    has, with no warning.
    """

    def test_a_nested_manifest_travels_with_the_package(self, tmp_path: Path) -> None:
        root = tmp_path / "skill"
        (root / "extension").mkdir(parents=True)
        (root / "main.py").write_bytes(_ENTRYPOINT)
        (root / "extension" / "manifest.json").write_bytes(b'{"name": "nested-ext"}')

        pkg = SkillPackage.from_directory(root, manifest=_manifest())

        assert "extension/manifest.json" in pkg.files
        assert "manifest.json" not in pkg.files
        # The nested bytes are committed to the content hash: tampering with
        # them is detectable, which they would not be if they were dropped.
        assert pkg.verify_content_hash()

        loaded = SkillPackage.from_bytes(pkg.to_bytes())
        assert loaded.files == pkg.files
        assert loaded.manifest.content_hash == pkg.manifest.content_hash

    def test_the_root_manifest_is_still_not_payload(self, tmp_path: Path) -> None:
        root = tmp_path / "skill"
        root.mkdir()
        (root / "main.py").write_bytes(_ENTRYPOINT)
        (root / "manifest.json").write_bytes(b'{"should": "be excluded"}')

        pkg = SkillPackage.from_directory(root, manifest=_manifest())

        assert pkg.files == {"main.py": _ENTRYPOINT}


class TestTheLoaderRefusesEscapeShapedMembers:
    """The zip-slip guard is a *string* rule set that means the same thing on
    every host.

    A member the loader accepts is written to disk verbatim by every staging
    consumer — the smoke gate and the chat surface's ``_stage`` — so a name
    that is absolute, drive-shaped or backslash-separated on *any* platform
    the tree runs on is refused at the door, before any ``Path`` join can
    resolve it to somewhere outside the unpacking root.
    """

    def _archive_with_member(self, member: str) -> bytes:
        import io
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("manifest.json", _manifest().to_json())
            zf.writestr(member, b"evil")
        return buf.getvalue()

    @pytest.mark.parametrize(
        ("member", "why"),
        [
            ("C:/evil.py", "drive"),
            ("sub/C:/evil/main.py", "drive"),
            ("sub/C:evil.py", "drive"),
            ("a:b/x.py", "drive"),
            ("C:\\evil.py", "backslash"),
            ("..\\evil.py", "backslash"),
            ("dir\\main.py", "backslash"),
            ("\\\\srv\\share\\main.py", "backslash"),
            ("//evil/share/main.py", "absolute"),
            ("/abs/main.py", "absolute"),
            ("../escaped/main.py", "climbs"),
            ("a/../../evil.py", "climbs"),
        ],
    )
    def test_an_escape_shaped_member_is_refused(self, member: str, why: str) -> None:
        with pytest.raises(PackageError, match="unsafe path") as excinfo:
            SkillPackage.from_bytes(self._archive_with_member(member))
        assert why in str(excinfo.value)

    @pytest.mark.parametrize(
        "member",
        [
            "main.py",
            "sub/dir/main.py",
            "a/./b.py",
            "..x/main.py",
            "C",
            "a..b/c...d/main.py",
        ],
    )
    def test_a_safe_member_is_not_over_rejected(self, member: str) -> None:
        pkg_bytes = self._archive_with_member(member)
        loaded = SkillPackage.from_bytes(pkg_bytes)
        assert member in loaded.files


class TestTheIndexSurvivesUnreadableFiles:
    """An index that cannot be *read* is as unusable as one that cannot
    parse, and both must degrade to an empty registry rather than fail a
    search in the middle of a lookup.

    ``read_text(encoding="utf-8")`` raised ``UnicodeDecodeError`` for a
    hand-edited/latin-1 index and ``OSError`` for an unreadable one before
    ``json.loads`` ever ran — both escaped the only handler the method had.
    """

    async def test_a_non_utf8_index_degrades_to_an_empty_registry(
        self, tmp_path: Path
    ) -> None:
        reg = LocalDirectoryRegistry(tmp_path)
        (tmp_path / "index.json").write_bytes(b'\xff\xfe[{"package_name": "x"}]')

        with structlog.testing.capture_logs() as logs:
            assert await reg.search("x") == []

        corrupt = [e for e in logs if e["event"] == "marketplace.index_corrupt"]
        assert len(corrupt) == 1
        assert corrupt[0]["reason"] == "not-utf-8"

    async def test_an_unreadable_index_degrades_to_an_empty_registry(
        self, tmp_path: Path
    ) -> None:
        """A directory where the index should be is the robust way to be
        unreadable (a chmod race works too, but root ignores chmod)."""
        reg = LocalDirectoryRegistry(tmp_path)
        (tmp_path / "index.json").mkdir()

        with structlog.testing.capture_logs() as logs:
            assert await reg.search("x") == []

        unreadable = [e for e in logs if e["event"] == "marketplace.index_unreadable"]
        assert len(unreadable) == 1
        assert unreadable[0]["reason"] == "IsADirectoryError"


class TestManifestIdentityShapes:
    """``package_name`` and ``version`` become filename material, so they are
    validated against a closed shape where the manifest is built.

    A manifest named ``../evil`` used to pass the constructor — which checked
    types and the kind, never the identity's shape — and the pipeline publish
    flow would write ``<parent-of-hub>/evil-<version>.paapkg``: a write
    primitive outside the registry directory with attacker-chosen bytes.
    """

    @pytest.mark.parametrize(
        "bad",
        [
            "../evil",
            "a/b",
            "a\\b",
            "C:evil",
            "",
            ".",
            "..",
            "a" * 65,
        ],
    )
    def test_a_traversal_shaped_package_name_is_refused(self, bad: str) -> None:
        with pytest.raises(PackageError, match="safe package identity"):
            _manifest(package_name=bad)

    @pytest.mark.parametrize(
        "bad",
        ["../1.0", "1/2", "1\\2", "C:1.0", "", "1" * 65],
    )
    def test_a_traversal_shaped_version_is_refused(self, bad: str) -> None:
        with pytest.raises(PackageError, match="safe package identity"):
            _manifest(version=bad)

    @pytest.mark.parametrize(
        ("name", "version"),
        [
            ("google_search", "1.0.0"),
            ("demo.echo", "1.2.3"),
            ("Demo-2", "0.1.0"),
            ("demo-extra", "1.0"),
            ("demo", "1.2.3-beta.1"),
            ("demo", "1.2.3+build.1"),
        ],
    )
    def test_ordinary_identities_are_not_over_rejected(self, name: str, version: str) -> None:
        manifest = _manifest(package_name=name, version=version)
        assert manifest.package_name == name
        assert manifest.version == version

    async def test_publish_refuses_an_identity_that_names_a_file_outside_the_hub(
        self, tmp_path: Path
    ) -> None:
        """The write is pinned to the hub, the same way a fetch read is.

        The constructor's closed shape is the first half of the guard; this
        is the second — an identity that reaches ``publish`` by any other
        road (an older build, a hand-mutated manifest) cannot walk the write
        outside the registry directory.
        """
        pkg = _package()
        pkg.manifest.package_name = "../evil"  # bypass the constructor's shape
        reg = LocalDirectoryRegistry(tmp_path)

        with pytest.raises(PackageError, match="outside the registry"):
            await reg.publish(pkg)

        assert not (tmp_path.parent / "evil-1.0.0.paapkg").exists()
        assert not list(tmp_path.glob("*.paapkg"))

    async def test_a_publish_inside_the_hub_is_untouched(self, tmp_path: Path) -> None:
        reg = LocalDirectoryRegistry(tmp_path)
        await reg.publish(_package(package_name="demo", version="1.0.0"))
        assert (tmp_path / "demo-1.0.0.paapkg").is_file()


class TestTheSigningKeyRefusals:
    """A corrupt key file is a named failure, not a raw traceback.

    Appended at the file tail on purpose: the docs' line-range citations of
    this suite (e.g. flexability-audit's 315-375) pin the tests that lived
    here when they were written, so new tests land after them instead of
    shifting the cited lines.
    """

    def test_a_corrupt_private_key_is_a_named_refusal(self) -> None:
        """``sign`` guards its decode, so a corrupt key crashes publish with a
        ``ValueError("malformed signing key: …")`` — never a raw
        ``binascii.Error`` traceback quoting the publisher's bytes from
        inside base64.
        """
        with pytest.raises(ValueError, match="malformed signing key"):
            sign(b"payload", "not-valid-base64!!!")

    @pytest.mark.skipif(
        not signing_is_secure(),
        reason="the 32-byte pre-check is the Ed25519 loader's contract",
    )
    def test_a_wrong_length_raw_key_is_a_named_refusal(self) -> None:
        """The loader's own ValueError would quote nothing useful; the
        32-byte length is the contract, and it is checked before the load."""
        import base64

        with pytest.raises(ValueError, match="expected 32 raw bytes"):
            sign(b"payload", base64.b64encode(b"short").decode())

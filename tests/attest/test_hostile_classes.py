"""The hostile classes the tamper matrix had not yet pinned: path
traversal, symlink escape, duplicate field, oversized evidence payload.

The spec's P0.3 acceptance names the hostile input a bundle verifier
must survive (NEW_PRODUCT_SPEC.md P0.3: malformed archive, oversized
payload, decompression bomb, path traversal, symlink, duplicate field,
invalid UTF-8, algorithm confusion). The existing matrix pinned the
malformed-archive, bomb, UTF-8 and algorithm-confusion classes; this
file pins the remaining four, each against the shipped door:

* **Path traversal** — a blob's path is built only from a digest that
  survived ``_HEX64_RE.fullmatch`` (``src/paa/attest/verify.py``,
  ``_read_blob``); a traversal-shaped or non-hex digest is refused as
  ``malformed content digest`` *before any path is constructed*, on
  both surfaces that carry digests: the signed blob index and the
  signed evidence rows the consistency door walks. The refusal is a
  structured check result, never an exception, and it names the defect
  instead of the path it did not open.
* **Symlink** — the blob lookup follows symlinks (``is_file``), so
  containment is the *hash door*, not filesystem paranoia: a symlink
  that delivers foreign bytes fails ``content does not hash to its
  name`` exactly like an in-place edit, and a symlink that delivers
  the true signed bytes still verifies — the artifact is its bytes,
  wherever the filesystem presents them from. Neither variant mutates
  or writes anything.
* **Duplicate field** — the signature is over the *canonical* JSON of
  the parsed manifest, so a duplicated field cannot create a divergent
  reading: byte-identical duplicates are inert (the bundle still
  verifies), and a duplicated field whose last occurrence diverges is
  just a manifest edit — it fails the signature door like any edit,
  as a structured verdict.
* **Oversized evidence payload** — the size bound applies to every
  blob read, including the embedded observe bundles the consistency
  door parses: a fat evidence blob fails the consistency door with the
  bound named (``blob exceeds the verifier's size bound``), the
  ``stat``-before-read check keeping the oversized payload from being
  read at all.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from paa.attest.bundle import (
    Approval,
    build_bundle,
    load_or_generate_key,
    read_manifest,
)
from paa.attest.verify import read_section, verify_bundle
from paa.observe.bundle import ObserveBundle

pytestmark = pytest.mark.requires_attest


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=ws, check=True)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    return home


@pytest.fixture()
def git_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "README.md").write_text("hello\n", encoding="utf-8")
    _git(ws, "init", "-q")
    _git(ws, "config", "user.email", "t@example.invalid")
    _git(ws, "config", "user.name", "T")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "initial")
    (ws / "feature.txt").write_text("the change\n", encoding="utf-8")
    return ws


def _fake_observe_bundle(ws: Path, *, run_id: str = "run-0001") -> Path:
    bundle = ObserveBundle(
        run_id=run_id,
        command=("pytest", "-q"),
        workspace=str(ws),
        child={"exit_code": 0},
        classification={"state": "clean_exit"},
    )
    bundle.finalise()
    path = ws.parent / f"observe-{run_id}" / "bundle.json"
    bundle.write(path)
    return path


@pytest.fixture()
def built(git_ws: Path, tmp_path: Path) -> Path:
    """A complete, honestly-built bundle with one observed test."""
    out = tmp_path / "bundle"
    build_bundle(
        out_dir=out,
        workspace=git_ws,
        goal="ship the feature",
        test_bundles=[_fake_observe_bundle(git_ws)],
        approvals=[
            Approval(
                approver_kind="cli",
                approver_id="operator",
                decision="approved",
                recorded_at="2026-11-25T00:00:00+00:00",
            )
        ],
        key=load_or_generate_key(tmp_path / "home" / "attest" / "attest-key.json"),
    )
    return out


def _blob_path(bundle: Path, digest: str) -> Path:
    return bundle / "blobs" / digest[:2] / digest[2:4] / f"{digest}.bin"


def _section_digest(bundle: Path, name: str) -> str:
    manifest = read_manifest(bundle / "manifest.json")
    return next(
        str(s["sha256"]) for s in manifest["sections"] if s["name"] == name
    )


def _check(result: object, name: str) -> object:
    return next(c for c in result.checks if c.name == name)


def _evidence_row(bundle: Path) -> tuple[dict, str]:
    """The bundle's single observe-evidence row and its blob digest."""
    section = read_section(bundle, _section_digest(bundle, "evidence"))
    assert section is not None
    row = section["bundles"][0]
    return row, str(row["sha256"])


class TestThePathTraversalDoor:
    """A digest that never was a digest cannot become a path."""

    @pytest.mark.parametrize(
        "digest",
        [
            "../../etc/passwd",
            "z" * 64,  # right length, not hex: the regex is the door
            "…gggg",  # not even ASCII
            "../" * 21 + "x",
            "A" * 64,  # uppercase hex: the alphabet is [0-9a-f] only
            "ab" * 33,  # right alphabet, one char too long
            "",  # an empty name was never a digest either
            "a" * 64 + "../../x",  # hex prefix with trailing garbage:
            # the case that discriminates anchoring — a match()-style
            # regex would accept the 64-hex prefix and only fullmatch
            # (or the shipped ^…$ anchors) refuse it
        ],
    )
    def test_a_traversal_digest_in_the_blob_index_is_refused_before_a_path_is_built(
        self, built: Path, digest: str
    ) -> None:
        """The signed index is edited to name a traversal-shaped digest.
        The blobs door refuses it as ``malformed content digest`` — the
        hex64 regex rejects the name before ``_read_blob`` builds any
        path from it, so nothing outside the bundle is opened, and the
        verdict is a structured check result (the manifest edit also
        breaks the signature door, as any edit does)."""
        manifest = json.loads(
            (built / "manifest.json").read_text(encoding="utf-8")
        )
        entry = next(
            b for b in manifest["blobs"] if b["role"].startswith("evidence:")
        )
        entry["sha256"] = digest
        (built / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
        )

        result = verify_bundle(built)
        assert result.ok is False
        blobs = _check(result, "blobs")
        assert blobs.ok is False
        assert "malformed content digest" in blobs.detail
        assert str(entry["role"]) in blobs.detail
        # The refusal is a structured check result: the verifier returned
        # a verdict (no exception escaped), and the hostile digest is
        # quoted only as inert data — the repo's own
        # untrusted-details-are-printed-literally contract — never opened
        # as a path.

    def test_a_traversal_digest_in_an_evidence_row_is_refused_by_the_consistency_door(
        self, built: Path
    ) -> None:
        """The evidence SECTION blob is rewritten in place so its signed
        row cites a traversal-shaped digest (the row's ``sha256`` names
        the embedded observe bundle — a different blob — so the section,
        not the bundle blob, is where a hostile row lives). The
        consistency door reads that row and refuses it before
        constructing any path — the same hex64 regex, on the second
        surface digests ride."""
        row, _ = _evidence_row(built)
        row["sha256"] = "../../etc/passwd"
        section_digest = _section_digest(built, "evidence")
        _blob_path(built, section_digest).write_bytes(
            json.dumps(
                {"v": 1, "bundles": [row]}, separators=(",", ":"), sort_keys=True
            ).encode("utf-8")
        )

        result = verify_bundle(built)
        assert result.ok is False
        consistency = _check(result, "consistency")
        assert consistency.ok is False
        assert "malformed content digest" in consistency.detail
        assert f"evidence:{row['run_id']}" in consistency.detail
        # The rewritten section blob also fails the hash door — in-place
        # tamper is named there too; the point is the consistency door
        # never treated the hostile row as a path.


class TestTheSymlinkDoor:
    """Containment is the hash, not the filesystem: a symlink is read,
    and what it delivers is held to the signed digest."""

    def test_a_symlinked_blob_delivering_foreign_bytes_fails_the_hash_door(
        self, built: Path, tmp_path: Path
    ) -> None:
        """Swap one evidence blob for a symlink to attacker bytes outside
        the bundle: the lookup follows the link, reads the bytes, and
        the hash door names the substitution — same verdict as an
        in-place edit, nothing written, nothing swallowed."""
        _, digest = _evidence_row(built)
        attacker = tmp_path / "attacker" / "payload.bin"
        attacker.parent.mkdir(parents=True, exist_ok=True)
        attacker.write_bytes(b"attacker bytes\n")
        blob = _blob_path(built, digest)
        blob.unlink()
        blob.symlink_to(attacker)

        result = verify_bundle(built)
        assert result.ok is False
        blobs = _check(result, "blobs")
        assert blobs.ok is False
        assert "content does not hash to its name" in blobs.detail

    def test_a_symlinked_blob_delivering_the_true_bytes_still_verifies(
        self, built: Path, tmp_path: Path
    ) -> None:
        """The bound is the content, not the path: a symlink that
        delivers the exact signed bytes — from outside the bundle —
        verifies green, because the hash door is what the signature
        stands behind. A verifier that refused the link instead would
        be inventing a filesystem rule the hash does not need."""
        _, digest = _evidence_row(built)
        true_bytes = _blob_path(built, digest).read_bytes()
        outside = tmp_path / "outside" / f"{digest}.bin"
        outside.parent.mkdir(parents=True, exist_ok=True)
        outside.write_bytes(true_bytes)
        blob = _blob_path(built, digest)
        blob.unlink()
        blob.symlink_to(outside)

        result = verify_bundle(built)
        assert result.ok, [c.detail for c in result.checks]


class TestTheDuplicateFieldDoor:
    """The signature is over canonical JSON: a duplicate field cannot
    make one manifest mean two things."""

    def test_a_duplicated_field_with_identical_bytes_verifies_unchanged(
        self, built: Path
    ) -> None:
        """A manifest whose bytes carry one key twice — same value — is
        the same artifact after parsing, so the signature (over the
        canonical form) holds and the bundle verifies. Duplicates are
        resolved, not exploited."""
        manifest = json.loads(
            (built / "manifest.json").read_text(encoding="utf-8")
        )
        original_line = f'  "bundle_id": "{manifest["bundle_id"]}",\n'
        manifest_text = (built / "manifest.json").read_text(encoding="utf-8")
        assert original_line in manifest_text
        edited = manifest_text.replace(
            original_line,
            original_line + original_line,
            1,
        )
        (built / "manifest.json").write_text(edited, encoding="utf-8")

        result = verify_bundle(built)
        assert result.ok, [c.detail for c in result.checks]

    def test_a_duplicated_field_with_a_divergent_value_is_a_manifest_edit(
        self, built: Path
    ) -> None:
        """Duplicate ``bundle_id`` with a different value LAST: parsing
        resolves last-wins, the canonical re-serialization no longer
        matches the signed bytes, and the signature door names the
        edit — a structured verdict, not a crash, and not a second
        reading that slips past the signature."""
        manifest = json.loads(
            (built / "manifest.json").read_text(encoding="utf-8")
        )
        forged = manifest["bundle_id"] + "-forged"
        original_line = f'  "bundle_id": "{manifest["bundle_id"]}",\n'
        manifest_text = (built / "manifest.json").read_text(encoding="utf-8")
        assert original_line in manifest_text
        duplicate_line = f'  "bundle_id": "{forged}",\n'
        edited = manifest_text.replace(
            original_line, original_line + duplicate_line, 1
        )
        (built / "manifest.json").write_text(edited, encoding="utf-8")

        result = verify_bundle(built)
        assert result.ok is False
        signature = _check(result, "signature")
        assert signature.ok is False
        assert "signed_over" in signature.detail


class TestTheOversizedEvidenceDoor:
    """The size bound holds on the consistency path too: an oversized
    evidence blob is refused, bound named, before it is read."""

    def test_an_oversized_evidence_blob_fails_the_consistency_door_naming_the_bound(
        self, built: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The bomb test pins the bound on the blobs door; this pins the
        evidence variant: the embedded observe bundle the consistency
        door parses is replaced with an oversized payload, and the
        refusal arrives from BOTH doors that read it, with the stat
        check firing before any oversized read."""
        import paa.attest.verify as verify_module

        monkeypatch.setattr(verify_module, "MAX_BLOB_BYTES", 1024)
        _, digest = _evidence_row(built)
        _blob_path(built, digest).write_bytes(b"x" * 4096)

        result = verify_bundle(built)
        assert result.ok is False
        blobs = _check(result, "blobs")
        assert blobs.ok is False
        assert "blob exceeds the verifier's size bound" in blobs.detail
        consistency = _check(result, "consistency")
        assert consistency.ok is False
        assert "evidence:" in consistency.detail
        assert "blob exceeds the verifier's size bound" in consistency.detail

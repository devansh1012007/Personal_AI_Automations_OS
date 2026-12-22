"""Secrets never travel in a ``paa-backup/1`` set — the negative tests.

Two directions, both required by the brief's security item:

* **by path** — the attest key, broker credentials, the API token and
  ``.env`` are excluded from the file walk outright; a distinctive
  marker planted in each must be absent from *every byte* of the
  exported set, while a marker planted in a deliberately *included*
  tree (the vault) proves the scan can detect (not vacuous).
* **by shape** — a row that carries secret-looking material (the attest
  bundle's corpus: an AWS key shape in a signal payload) refuses the
  export *at the source* rather than shipping a leaked credential
  inside "data".
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paa.backup.errors import BackupRefusal
from paa.backup.exporter import export_backup
from paa.backup.manifest import SECRET_EXCLUDED_PATHS
from paa.config import get_settings
from paa.storage.relational.database import Database, to_iso

#: An AWS-access-key shape, assembled at runtime from halves so no
#: secret-shaped literal ever sits in this file's own bytes (the same
#: discipline the attest corpus test applies to itself).
_AWS_KEY_SHAPE = "AK" + "IA" + "IOSFODNN7EXAMPLE"

#: Distinctive markers that no secret-shape regex matches (the export
#: must succeed for the path-exclusion scan to be meaningful).
_ATTEST_KEY_PRIVATE = "NOSECRETS-ATTEST-PRIVATE-HALF"
_CREDENTIAL_MARKER = "NOSECRETS-BROKER-CREDENTIAL-BODY"
_API_TOKEN_MARKER = "NOSECRETS-API-TOKEN-BODY"
_ENV_MARKER = "NOSECRETS-DOTENV-BODY"
#: A marker in a tree that DOES travel — proves the scan detects.
_VAULT_MARKER = b"vault-strategic-memory-marker"

#: A nested ``.env`` line with a real OpenAI-key shape, assembled at
#: runtime from halves so no secret-shaped literal ever sits in this
#: file's own bytes (the same discipline ``_AWS_KEY_SHAPE`` applies).
_NESTED_ENV_LINE = "OPENAI_API_KEY=sk-" + "nested" + "envbody000000"
#: Markers for the nested secret files (no secret-shape regex matches
#: them, so an export that wrongly bundles them *succeeds* — and the
#: marker bytes are what the test then catches).
_NESTED_CREDENTIAL_MARKER = "NOSECRETS-NESTED-CREDENTIALS-BODY"
_NESTED_TOKEN_MARKER = "NOSECRETS-NESTED-API-TOKEN-BODY"
_NESTED_KEY_MARKER = '{"private_b64": "TOP-SECRET-KEY-MATERIAL"}'
#: Ordinary nested files that must still travel (no over-blocking).
_NESTED_NOTES_BODY = "nested-workspace-notes-body"


def _seed_secrets(paa_home: Path) -> None:
    (paa_home / "attest").mkdir(parents=True, exist_ok=True)
    (paa_home / "attest" / "attest-key.json").write_text(
        json.dumps(
            {
                "algorithm": "hmac-dev-fallback",
                "public_b64": "c2VlZC1wdWJsaWMtaGFsZg==",
                "private_b64": _ATTEST_KEY_PRIVATE,
                "secure": False,
            }
        ),
        encoding="utf-8",
    )
    creds = paa_home / "credentials"
    creds.mkdir(parents=True, exist_ok=True)
    (creds / "broker.json").write_text(_CREDENTIAL_MARKER, encoding="utf-8")
    (paa_home / "api-token").write_text(_API_TOKEN_MARKER, encoding="utf-8")
    (paa_home / ".env").write_text(f"MARKER={_ENV_MARKER}\n", encoding="utf-8")


async def test_secret_files_never_travel_and_included_trees_do(
    paa_home: Path, seeded_home, tmp_path: Path
) -> None:
    """Path exclusion: every secret marker is absent from every byte of
    the exported set; the vault marker (a tree that travels) is present."""
    _seed_secrets(paa_home)
    vault = paa_home / "vault" / "governance" / "decisions.md"
    vault.parent.mkdir(parents=True, exist_ok=True)
    vault.write_bytes(_VAULT_MARKER)

    backup_dir = tmp_path / "no-secrets-backup"
    export_backup(get_settings(), backup_dir)

    markers = [
        _ATTEST_KEY_PRIVATE.encode(),
        _CREDENTIAL_MARKER.encode(),
        _API_TOKEN_MARKER.encode(),
        _ENV_MARKER.encode(),
    ]
    files = [p for p in backup_dir.rglob("*") if p.is_file()]
    assert files, "the backup set has files to scan"
    scanned = 0
    for path in files:
        raw = path.read_bytes()
        scanned += 1
        for marker in markers:
            assert marker not in raw, f"{marker!r} leaked into {path}"

    # The scan is not vacuous: the vault marker IS in the set.
    vault_hits = [
        path for path in files if _VAULT_MARKER in path.read_bytes()
    ]
    assert vault_hits, "the vault tree must travel — the scan detects it"
    assert scanned > 0

    # The manifest states the exclusion list, so a reader can see the
    # boundary was deliberate.
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["secrets_excluded"] == list(SECRET_EXCLUDED_PATHS)
    # The attest key traveled as identity only: a digest of the public
    # half, never the material.
    import hashlib

    assert manifest["signing_material"]["attest_key_id"] == hashlib.sha256(
        b"c2VlZC1wdWJsaWMtaGFsZg=="
    ).hexdigest()


async def test_nested_secret_files_under_walked_trees_never_travel(
    paa_home: Path, seeded_home, tmp_path: Path
) -> None:
    """Component exclusion: a secret-shaped *name* nested inside a walked
    tree is excluded exactly as its root-anchored sibling is.

    ``workspaces/<task>/.env``, a ``credentials/`` directory under a skills
    root and ``workspaces/<x>/api-token`` are the shapes untrusted plan-step
    commands and git clones drop exactly there — a root-anchored-only read
    of the exclusion list carries them byte-exact. Ordinary nested files
    (including one whose *name merely contains* the token name) must still
    travel: the component rule matches names, not substrings."""
    env = paa_home / "workspaces" / "task-1" / ".env"
    env.parent.mkdir(parents=True, exist_ok=True)
    env.write_text(f"{_NESTED_ENV_LINE}\n", encoding="utf-8")
    creds = paa_home / "skills" / "personal" / "x" / "credentials" / "key.pem"
    creds.parent.mkdir(parents=True, exist_ok=True)
    creds.write_text(_NESTED_CREDENTIAL_MARKER, encoding="utf-8")
    token = paa_home / "workspaces" / "x" / "api-token"
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text(_NESTED_TOKEN_MARKER, encoding="utf-8")
    # A copy of the real signing key dropped inside a walked tree ships the
    # same secret as a root key would: the name entry excludes it too.
    key = paa_home / "workspaces" / "task-1" / "attest-key.json"
    key.write_text(_NESTED_KEY_MARKER, encoding="utf-8")
    notes = paa_home / "workspaces" / "task-1" / "notes.md"
    notes.write_text(_NESTED_NOTES_BODY, encoding="utf-8")
    adjacent = paa_home / "workspaces" / "task-1" / "api-token-notes.md"
    adjacent.write_text(_NESTED_NOTES_BODY, encoding="utf-8")

    backup_dir = tmp_path / "nested-no-secrets-backup"
    export_backup(get_settings(), backup_dir)

    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    bundled = {entry["path"] for entry in manifest["files"]}
    assert "workspaces/task-1/.env" not in bundled
    assert "skills/personal/x/credentials/key.pem" not in bundled
    assert "workspaces/x/api-token" not in bundled
    assert "workspaces/task-1/attest-key.json" not in bundled
    assert "workspaces/task-1/notes.md" in bundled
    assert "workspaces/task-1/api-token-notes.md" in bundled

    # The markers are absent from every byte of the set, while the
    # ordinary nested files travel byte-exact (no over-blocking).
    markers = [
        _NESTED_ENV_LINE.encode(),
        _NESTED_CREDENTIAL_MARKER.encode(),
        _NESTED_TOKEN_MARKER.encode(),
        _NESTED_KEY_MARKER.encode(),
    ]
    files = [p for p in backup_dir.rglob("*") if p.is_file()]
    assert files, "the backup set has files to scan"
    for path in files:
        raw = path.read_bytes()
        for marker in markers:
            assert marker not in raw, f"{marker!r} leaked into {path}"
    notes_copy = backup_dir / "files" / "workspaces" / "task-1" / "notes.md"
    assert notes_copy.read_bytes() == notes.read_bytes()


async def test_a_key_file_with_non_ascii_public_b64_refuses_by_name(
    paa_home: Path, seeded_home, tmp_path: Path
) -> None:
    """A hostile key file is a named refusal, never a traceback: the
    signing-material identity is the digest of base64 *text*, which is
    ASCII by definition, so a non-ASCII ``public_b64`` refuses the export
    with the door's own refusal vocabulary."""
    key = paa_home / "attest" / "attest-key.json"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text(
        json.dumps(
            {
                "algorithm": "hmac-dev-fallback",
                "public_b64": "público-não-ascii-ε",
                "private_b64": _ATTEST_KEY_PRIVATE,
                "secure": False,
            }
        ),
        encoding="utf-8",
    )

    backup_dir = tmp_path / "non-ascii-key-backup"
    with pytest.raises(BackupRefusal, match="non-ASCII public_b64"):
        export_backup(get_settings(), backup_dir)
    # Nothing shippable was left behind — the refusal discards the staging.
    assert not backup_dir.exists() or not any(backup_dir.iterdir())


async def test_a_row_with_secret_shaped_material_refuses_the_export(
    paa_home: Path, seeded_home, tmp_path: Path
) -> None:
    """Shape exclusion: a signal row carrying an AWS-key-shaped value
    refuses the export at the source — a leaked credential inside
    "data" is a refusal, not a shipped backup."""
    db = Database(get_settings().storage.sqlite_path)
    await db.connect()
    try:
        await db.execute(
            "INSERT INTO cold_lake_signals (id, received_at, channel, external_id, "
            "raw_payload, content_hash, sync_status, arrival_seq) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                to_iso(datetime.now(UTC)),
                "leaky-channel",
                "external-leak",
                json.dumps({"note": f"the operator pasted a key: {_AWS_KEY_SHAPE}"}),
                "0" * 64,
                "processed",
                2,
            ),
        )
    finally:
        await db.close()

    backup_dir = tmp_path / "leaky-backup"
    with pytest.raises(BackupRefusal, match="secret-looking material"):
        export_backup(get_settings(), backup_dir)
    # Nothing was written — the refusal is at the source, before the
    # export directory was laid down.
    assert not backup_dir.exists() or not any(backup_dir.iterdir())


async def test_a_specialist_evidence_row_with_secret_shaped_material_refuses(
    paa_home: Path, seeded_home, tmp_path: Path
) -> None:
    """The R-FIN-002 extension: the two specialist tables now travel, so
    the no-secrets row scan must reach them exactly as it reaches every
    other table. The rows' honest fields — publisher *public* keys and
    signatures, evidence material, not credentials — never trip the corpus
    (the pinning suite proves the clean rows export); a row carrying a
    secret-shaped value in any field is a refusal at the source, the same
    sentence, the same rule, no exemption for the new tables."""
    from paa.marketplace.specialist_registry import SpecialistInstallRegistry

    settings = get_settings()
    # The owning module's own door creates the table the leak lands in —
    # the same ensure a boot runs (the evidence table is module-owned).
    registry = SpecialistInstallRegistry(settings.storage.sqlite_path, paa_home)
    try:
        registry.ensure_tables()
    finally:
        registry.dispose()

    db = Database(settings.storage.sqlite_path)
    await db.connect()
    try:
        await db.execute(
            "INSERT INTO marketplace_specialist_packages "
            "(id, package_name, version, content_digest, manifest_digest, "
            " publisher_key_id, publisher_key, signature, signature_state, "
            " routing_status, declaration, gate_evidence, install_evidence, "
            " installed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(uuid.uuid4()),
                "leaky.specialist",
                "1.0.0",
                "0" * 64,
                "1" * 64,
                "leak-key-1",
                "the-public-half-not-a-secret",
                "a-signature-not-a-secret",
                "valid",
                "unproven_claim",
                json.dumps({"package_name": "leaky.specialist"}),
                "[]",
                json.dumps({"note": f"pasted: {_AWS_KEY_SHAPE}"}),
                to_iso(datetime.now(UTC)),
            ),
        )
    finally:
        await db.close()

    backup_dir = tmp_path / "leaky-specialist-backup"
    with pytest.raises(BackupRefusal, match="secret-looking material"):
        export_backup(get_settings(), backup_dir)
    assert not backup_dir.exists() or not any(backup_dir.iterdir())

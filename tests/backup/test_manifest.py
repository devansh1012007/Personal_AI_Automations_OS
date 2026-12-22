"""The ``paa-backup/1`` manifest contract (D2, INV-09's format design).

Every assertion here is a refusal or a tolerance the format pins: version
gates that name their pairs, additive-only survival of unknown fields,
traversal-shaped paths refused, contradictions (duplicate digests with
different sizes) refused, and bounds that make an oversized manifest a
named refusal rather than a memory hazard. Fail-first: none of this exists
before ``paa/backup/manifest.py`` lands.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paa.backup.errors import BackupRefusal
from paa.backup.manifest import (
    BACKUP_SCHEMA,
    BOUNDARIES,
    DERIVED_EXCLUDED_TABLES,
    EXPORTED_TABLES,
    FORMAT_VERSION,
    LEDGER_TABLE,
    MAX_LIST_ENTRIES,
    load_manifest,
    manifest_bytes,
    parse_manifest,
    safe_relative_path,
    write_manifest,
)
from paa.storage.relational.database import SCHEMA_VERSION


def _base_manifest() -> dict:
    """A minimal well-formed manifest: one table, nothing else."""
    return {
        "schema": BACKUP_SCHEMA,
        "format_version": FORMAT_VERSION,
        "paa_version": "4.1.0",
        "created_at": "2026-12-21T00:00:00+00:00",
        "schema_version": SCHEMA_VERSION,
        "substrate": {"relational": "sqlite", "coldlake": "filesystem"},
        "snapshot": {"method": "sqlite-backup-api", "boundary": 3, "consistent": True},
        "tables": {
            LEDGER_TABLE: {
                "rows": 3,
                "sha256": "a" * 64,
                "file": f"tables/{LEDGER_TABLE}.jsonl",
                "columns": ["sequence_id", "event_id"],
            }
        },
        "blobs": [
            {
                "sha256": "b" * 64,
                "size_bytes": 10,
                "compressed_bytes": 8,
                "file": f"blobs/{'b' * 64}.zst",
            }
        ],
        "files": [
            {
                "path": "vault/governance/mission.md",
                "sha256": "c" * 64,
                "size_bytes": 5,
                "file": "files/vault/governance/mission.md",
            }
        ],
        "derived": {
            "excluded_tables": list(DERIVED_EXCLUDED_TABLES),
            "rebuild": ["correlation_head:replay-ledger"],
        },
        "signing_material": {"attest_key_id": None, "algorithm": "ed25519", "secure": True},
        "secrets_excluded": ["attest/attest-key.json"],
        "provenance": {"workspace_paths": [], "absolute_host_paths": []},
    }


class TestFormatIdentity:
    def test_the_schema_and_version_pair_is_pinned(self) -> None:
        assert BACKUP_SCHEMA == "paa-backup/1"
        assert FORMAT_VERSION == 1

    def test_a_well_formed_manifest_parses(self) -> None:
        manifest = parse_manifest(_base_manifest())
        assert manifest.snapshot_method == "sqlite-backup-api"
        assert manifest.snapshot_boundary == 3
        assert manifest.tables[LEDGER_TABLE].rows == 3
        assert manifest.tables[LEDGER_TABLE].columns == ("sequence_id", "event_id")
        assert manifest.blobs[0].sha256 == "b" * 64
        assert manifest.files[0].path == "vault/governance/mission.md"
        assert manifest.unknown_top_level == ()
        assert manifest.unknown_tables == ()

    def test_wrong_schema_string_is_refused_by_name(self) -> None:
        data = _base_manifest() | {"schema": "paa-backup/2"}
        with pytest.raises(BackupRefusal, match="paa-backup/2"):
            parse_manifest(data)

    def test_unknown_format_version_is_refused_by_name(self) -> None:
        data = _base_manifest() | {"format_version": 2}
        with pytest.raises(BackupRefusal, match="format_version is 2"):
            parse_manifest(data)

    def test_newer_schema_version_is_refused_by_name(self) -> None:
        data = _base_manifest() | {"schema_version": SCHEMA_VERSION + 1}
        with pytest.raises(BackupRefusal, match="newer schema"):
            parse_manifest(data)

    def test_older_schema_version_is_refused_too(self) -> None:
        data = _base_manifest() | {"schema_version": SCHEMA_VERSION - 1}
        with pytest.raises(BackupRefusal, match="older schema"):
            parse_manifest(data)

    def test_non_object_manifest_is_refused(self) -> None:
        with pytest.raises(BackupRefusal, match="does not hold a JSON object"):
            parse_manifest([])

    def test_unknown_top_level_keys_survive_and_are_reported(self) -> None:
        # The additive-only rule: a newer /1 manifest's extra field must
        # not break this build's read — it is collected, not fatal.
        data = _base_manifest() | {"future_field": {"anything": True}}
        manifest = parse_manifest(data)
        assert manifest.unknown_top_level == ("future_field",)

    def test_unknown_tables_are_carried_and_reported(self) -> None:
        data = _base_manifest()
        data["tables"]["hot_serving_future_table"] = {
            "rows": 0,
            "sha256": "d" * 64,
            "file": "tables/hot_serving_future_table.jsonl",
        }
        manifest = parse_manifest(data)
        assert manifest.unknown_tables == ("hot_serving_future_table",)
        assert "hot_serving_future_table" in manifest.tables


class TestHostileManifests:
    def test_table_file_field_must_match_its_name(self) -> None:
        data = _base_manifest()
        data["tables"][LEDGER_TABLE]["file"] = "tables/other.jsonl"
        with pytest.raises(BackupRefusal, match="must be exactly"):
            parse_manifest(data)

    def test_table_name_must_not_be_a_path(self) -> None:
        data = _base_manifest()
        data["tables"]["../../etc/passwd"] = {
            "rows": 0,
            "sha256": "d" * 64,
            "file": "tables/../../etc/passwd.jsonl",
        }
        with pytest.raises(BackupRefusal, match="not a table name"):
            parse_manifest(data)

    def test_blob_file_must_be_its_own_digest(self) -> None:
        data = _base_manifest()
        data["blobs"][0]["file"] = "blobs/../../../../escape.zst"
        with pytest.raises(BackupRefusal, match="the digest is the"):
            parse_manifest(data)

    def test_blob_digest_must_be_hex64(self) -> None:
        data = _base_manifest()
        data["blobs"][0]["sha256"] = "../escape"
        with pytest.raises(BackupRefusal, match="64-char lowercase hex"):
            parse_manifest(data)

    def test_duplicate_digest_with_different_sizes_is_refused(self) -> None:
        data = _base_manifest()
        data["blobs"].append(
            {
                "sha256": "b" * 64,
                "size_bytes": 11,
                "compressed_bytes": 8,
                "file": f"blobs/{'b' * 64}.zst",
            }
        )
        with pytest.raises(BackupRefusal, match="appears twice with different sizes"):
            parse_manifest(data)

    def test_traversal_file_path_is_refused(self) -> None:
        data = _base_manifest()
        data["files"][0] = {
            "path": "../outside/vault.md",
            "sha256": "c" * 64,
            "size_bytes": 5,
            "file": "files/../outside/vault.md",
        }
        with pytest.raises(BackupRefusal, match="parent-escaping"):
            parse_manifest(data)

    def test_absolute_file_path_is_refused(self) -> None:
        data = _base_manifest()
        data["files"][0] = {
            "path": "/etc/passwd",
            "sha256": "c" * 64,
            "size_bytes": 5,
            "file": "files//etc/passwd",
        }
        with pytest.raises(BackupRefusal, match="relative POSIX path"):
            parse_manifest(data)

    def test_backslash_and_colon_paths_are_refused(self) -> None:
        with pytest.raises(BackupRefusal, match="character refused"):
            safe_relative_path(r"..\\etc", where="test")
        with pytest.raises(BackupRefusal, match="character refused"):
            safe_relative_path("C:/evil", where="test")

    def test_oversized_entry_lists_are_refused(self) -> None:
        data = _base_manifest()
        data["files"] = [
            {
                "path": f"vault/f{i}",
                "sha256": "c" * 64,
                "size_bytes": 1,
                "file": f"files/vault/f{i}",
            }
            for i in range(MAX_LIST_ENTRIES + 1)
        ]
        with pytest.raises(BackupRefusal, match="oversized manifest"):
            parse_manifest(data)

    def test_row_count_over_the_cap_is_refused(self) -> None:
        data = _base_manifest()
        data["tables"][LEDGER_TABLE]["rows"] = 5_000_001
        with pytest.raises(BackupRefusal, match=r"over the \S+ cap"):
            parse_manifest(data)

    def test_duplicate_file_paths_are_refused(self) -> None:
        data = _base_manifest()
        data["files"].append(dict(data["files"][0]))
        with pytest.raises(BackupRefusal, match="appears twice"):
            parse_manifest(data)


class TestLoadWrite:
    def test_write_then_load_round_trips(self, tmp_path: Path) -> None:
        root = tmp_path / "backup"
        root.mkdir()
        payload = write_manifest(root, _base_manifest())
        assert payload == manifest_bytes(_base_manifest())
        manifest = load_manifest(root)
        assert manifest.tables[LEDGER_TABLE].rows == 3
        assert manifest.manifest_sha256

    def test_missing_manifest_is_a_named_refusal(self, tmp_path: Path) -> None:
        with pytest.raises(BackupRefusal, match=r"no manifest\.json"):
            load_manifest(tmp_path)

    def test_corrupt_manifest_is_a_named_refusal(self, tmp_path: Path) -> None:
        (tmp_path / "manifest.json").write_text("{not json", encoding="utf-8")
        with pytest.raises(BackupRefusal, match="not valid JSON"):
            load_manifest(tmp_path)

    def test_manifest_bytes_are_deterministic(self) -> None:
        data = _base_manifest()
        assert manifest_bytes(data) == manifest_bytes(json.loads(json.dumps(data)))


class TestBoundaryVocabulary:
    def test_the_import_boundaries_are_the_fault_class_10_set(self) -> None:
        # {manifest, blobs, ledger-batch-k, tables, files, rebuild, verify}
        # — ledger-batch-k is the ledger boundary at batch granularity, so
        # the named set is the seven boundaries the interruption tests walk.
        assert BOUNDARIES == (
            "manifest",
            "blobs",
            "ledger",
            "tables",
            "files",
            "rebuild",
            "verify",
        )

    def test_the_export_table_set_excludes_derived_and_operational_tables(self) -> None:
        for banned in (
            "system_state_correlation_head",
            "hot_serving_execution_runs",
            "improvement_reflections",
            "improvement_skill_weights",
            "queue_messages",
            "queue_locks",
            "schema_migrations",
        ):
            assert banned not in EXPORTED_TABLES
            assert banned in DERIVED_EXCLUDED_TABLES
        assert LEDGER_TABLE in EXPORTED_TABLES
        assert "marketplace_trusted_keys" in EXPORTED_TABLES

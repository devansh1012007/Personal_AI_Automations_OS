"""``paa backup verify``'s library core — the offline verification layers.

Fail-first: nothing here exists before ``paa/backup/verifier.py``. The
tamper cases are the spec's own exit line ("a backup containing data but
no way to verify it") made executable: flip a byte, see the refusal; flip
a payload *field* (file digest re-fixed to hide the edit) and the chain
recompute still catches it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paa.backup import verifier
from paa.backup.errors import BackupVerificationError
from paa.backup.exporter import export_backup
from paa.backup.manifest import LEDGER_TABLE, load_manifest
from paa.backup.verifier import read_jsonl_rows, verify_backup
from paa.config import get_settings


@pytest.fixture
def backup_dir(seeded_home, tmp_path: Path) -> Path:
    out = tmp_path / "backup"
    export_backup(get_settings(), out)
    return out


class TestCleanVerification:
    def test_a_clean_backup_verifies_with_no_chain_problems(self, backup_dir: Path) -> None:
        report = verify_backup(backup_dir)
        assert report.ok
        assert report.chain_problems == {}
        assert report.table_rows[LEDGER_TABLE] == len(backup_dir and _ledger_rows(backup_dir))
        assert report.blobs_verified == 1
        assert report.files_verified >= 2
        assert report.unknown_top_level == ()

    def test_the_report_carries_the_boundary_and_unknowns(self, backup_dir: Path) -> None:
        manifest = load_manifest(backup_dir)
        report = verify_backup(backup_dir)
        assert report.boundary == manifest.snapshot_boundary

    def test_against_home_reports_the_attest_key_state(
        self, backup_dir: Path, seeded_home
    ) -> None:
        report = verify_backup(backup_dir, home=seeded_home.home)
        # The seed wrote no attest key — the honest "missing" sentence.
        assert report.key_report and report.key_report.startswith("attest key: missing")

        key = seeded_home.home / "attest" / "attest-key.json"
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text(
            json.dumps(
                {
                    "algorithm": "ed25519",
                    "private_b64": "x",
                    "public_b64": "seed-public-half",
                    "created_at": "2026-12-21T00:00:00+00:00",
                    "secure": True,
                }
            ),
            encoding="utf-8",
        )
        again = verify_backup(backup_dir, home=seeded_home.home)
        assert "differs from the backup's" in again.key_report


class TestTamperRefusals:
    def test_a_flipped_byte_in_the_ledger_jsonl_is_refused(self, backup_dir: Path) -> None:
        path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
        raw = bytearray(path.read_bytes())
        raw[10] ^= 0xFF
        path.write_bytes(bytes(raw))
        with pytest.raises(BackupVerificationError, match="sha256 mismatch"):
            verify_backup(backup_dir)

    def test_a_flipped_blob_byte_is_refused(self, backup_dir: Path) -> None:
        from tests.backup.conftest import BLOB_DIGEST

        path = backup_dir / "blobs" / f"{BLOB_DIGEST}.zst"
        raw = bytearray(path.read_bytes())
        raw[-3] ^= 0xFF
        path.write_bytes(bytes(raw))
        # The manifest still pins the old digest; either the file hash or
        # the zstd frame refuses to be what the manifest says it is.
        with pytest.raises(BackupVerificationError):
            verify_backup(backup_dir)

    def test_a_missing_file_artifact_is_refused_by_name(self, backup_dir: Path) -> None:
        mission = backup_dir / "files" / "vault" / "governance" / "mission.md"
        mission.unlink()
        with pytest.raises(BackupVerificationError, match="is missing"):
            verify_backup(backup_dir)

    def test_a_payload_field_edit_is_caught_by_the_chain_recompute(
        self, backup_dir: Path
    ) -> None:
        """The sneaky tamper: edit the row AND re-fix the manifest digest.

        File-level hashing alone would pass — the attacker re-hashed their
        own edit into the manifest. The chain recompute is the layer that
        still refuses: the stored ``event_hash`` no longer matches the
        fields it commits to.
        """
        path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        rows[0]["payload"] = json.dumps({"goal": "tampered"})
        path.write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8"
        )
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        import hashlib

        manifest["tables"][LEDGER_TABLE]["sha256"] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

        report = verify_backup(backup_dir)
        assert not report.ok
        assert report.chain_problems
        assert any(
            "digest mismatch" in problem
            for problems in report.chain_problems.values()
            for problem in problems
        )

    def test_a_broken_chain_link_is_reported_even_with_matching_hashes(
        self, backup_dir: Path
    ) -> None:
        path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        rows[1]["prev_hash"] = "1" * 64
        path.write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8"
        )
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        import hashlib

        manifest["tables"][LEDGER_TABLE]["sha256"] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

        report = verify_backup(backup_dir)
        assert any(
            "broken chain link" in problem
            for problems in report.chain_problems.values()
            for problem in problems
        )


class TestCanonicalTableSet:
    def test_a_manifest_that_drops_a_canonical_table_is_refused(
        self, backup_dir: Path
    ) -> None:
        """A manifest that drops a canonical table verifies nothing.

        The per-file checks pass green over the tables that remain, the
        ledger chain is whole, and the set would restore a partial home
        with exit 0 — so the missing table is a named verification
        failure, not a silence.
        """
        dropped = "hot_serving_sessions"
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        del manifest["tables"][dropped]
        (backup_dir / "tables" / f"{dropped}.jsonl").unlink()
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

        with pytest.raises(
            BackupVerificationError, match=rf"canonical table\(s\).*{dropped}"
        ):
            verify_backup(backup_dir)


class TestBoundedReads:
    def test_an_oversized_jsonl_line_is_refused(self, backup_dir: Path) -> None:
        path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
        path.write_text("x" * (16 * 1024 * 1024 + 1) + "\n", encoding="utf-8")
        with pytest.raises(BackupVerificationError, match="line cap"):
            read_jsonl_rows(path, where="ledger")

    def test_a_table_over_the_row_cap_refuses_without_reading_the_rest(
        self, backup_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The row cap fires while reading, not after materialization.

        The corrupt line behind the cap is the proof it stopped: a
        reader that loaded the whole file would refuse on it instead.
        The real cap is five million rows (pinned by the manifest
        suite); the mechanism is what is pinned here.
        """
        monkeypatch.setattr(verifier, "MAX_TABLE_ROWS", 3)
        path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
        path.write_text("{}\n" * 4 + "not json at all\n", encoding="utf-8")
        with pytest.raises(BackupVerificationError, match="row cap"):
            read_jsonl_rows(path, where="ledger")

    def test_a_row_count_under_the_cap_keeps_the_count_refusal(
        self, backup_dir: Path
    ) -> None:
        """Under the cap, the row/count refusal stays where it was and
        names both numbers — the cap bounds a hostile file, it does not
        move the manifest's own count contract."""
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["tables"][LEDGER_TABLE]["rows"] = 1
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        with pytest.raises(BackupVerificationError, match="manifest pins 1 rows"):
            verify_backup(backup_dir)

    def test_a_manifest_without_a_ledger_table_is_refused(self, backup_dir: Path) -> None:
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        del manifest["tables"][LEDGER_TABLE]
        # The manifest must remain internally consistent (table entry gone
        # but the file still present) — parse still succeeds.
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        with pytest.raises(BackupVerificationError, match="no system_state_ledger table"):
            verify_backup(backup_dir)


class TestHostileSortKeys:
    def test_a_non_integer_state_version_is_a_named_refusal_not_a_crash(
        self, backup_dir: Path
    ) -> None:
        """The lineage is ordered by ``state_version`` before any
        per-row validation runs; a mixed-type column must become a named
        row refusal inside the verifier, never a ``TypeError`` out of
        the door (the CLI does not catch one)."""
        path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        rows[0]["state_version"] = "1"  # a string among the integers
        path.write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8"
        )
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        import hashlib

        manifest["tables"][LEDGER_TABLE]["sha256"] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

        report = verify_backup(backup_dir)  # must not raise TypeError
        assert not report.ok
        assert any(
            "state_version" in problem
            for problems in report.chain_problems.values()
            for problem in problems
        )

    def test_a_boolean_state_version_is_a_named_refusal_not_a_silent_pass(
        self, backup_dir: Path
    ) -> None:
        """``True`` is an ``int`` subclass, so it survives the naive
        ``isinstance(version, int)`` check, sorts beside ``1``, and —
        because ``int(True) == 1`` — recomputes to the SAME digest as the
        row's original integer: the row verifies green. The explicit
        ``bool`` rejection is load-bearing; this pins it."""
        path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        rows[0]["state_version"] = True
        path.write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8"
        )
        manifest_path = backup_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        import hashlib

        manifest["tables"][LEDGER_TABLE]["sha256"] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

        report = verify_backup(backup_dir)
        assert not report.ok
        assert any(
            "state_version" in problem
            for problems in report.chain_problems.values()
            for problem in problems
        )


def _ledger_rows(backup_dir: Path) -> list[dict]:
    path = backup_dir / "tables" / f"{LEDGER_TABLE}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]

"""Portable backup / export / import / restore (D2, spec §6.1).

One package, three doors over one format:

``paa backup export`` (:mod:`paa.backup.exporter`)
    Writes a ``paa-backup/1`` directory — manifest + per-table JSONL +
    blobs + files — under a page-consistent SQLite snapshot boundary.
``paa backup import`` (:mod:`paa.backup.importer`)
    Restores such a directory into an *empty* install, idempotently at
    every durable boundary, with the ledger chain verified before any
    write and the derived state rebuilt after them.
``paa backup verify`` (:mod:`paa.backup.verifier`)
    Checks a backup set against its own manifest offline — and optionally
    against a home — so "a backup containing data but no way to verify or
    restore it" (spec §6.1's refusal) can never be produced here.

The format itself lives in :mod:`paa.backup.manifest`; the refusal
vocabulary in :mod:`paa.backup.errors`. Secrets never travel: the attest
key, broker credentials, the API token and ``.env`` are excluded by name,
and the manifest carries the attest key's *identity* (a SHA-256 over the
public half's base64 text — an identifier, not secret material) so a
restored install can report whether it can re-verify the source's signed
evidence. D-005 rulings are binding scope: telemetry and ``improvement_*``
tables are excluded as derived, queue state is excluded as machine-local,
and a Postgres-backed relational store refuses fail-closed in v1
(SQLite-first) rather than pretend a backup it cannot snapshot.
"""

from __future__ import annotations

from paa.backup.errors import BackupRefusal, BackupVerificationError
from paa.backup.manifest import (
    BACKUP_SCHEMA,
    BOUNDARIES,
    DERIVED_EXCLUDED_TABLES,
    EXPORTED_TABLES,
    FORMAT_VERSION,
    LEDGER_TABLE,
    SECRET_EXCLUDED_PATHS,
    Manifest,
    parse_manifest,
)

__all__ = [
    "BACKUP_SCHEMA",
    "BOUNDARIES",
    "DERIVED_EXCLUDED_TABLES",
    "EXPORTED_TABLES",
    "FORMAT_VERSION",
    "LEDGER_TABLE",
    "SECRET_EXCLUDED_PATHS",
    "BackupRefusal",
    "BackupVerificationError",
    "Manifest",
    "parse_manifest",
]

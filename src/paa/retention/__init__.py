"""Data retention / compaction lifecycle (spec §6.2). Wave-3 D3, task T-306.

The one policy module for everything that bounds the runtime's stored state:
queue done/dead rows, recovery marks, execution-run traces, cold-lake blobs
and staging, and SQLite maintenance cadence. The ledger is deliberately
absent from anything that deletes — see :class:`paa.config.RetentionSettings`
for the per-domain policy statements.
"""

from __future__ import annotations

from paa.retention.sweeper import (
    BATCH_SIZE,
    RETENTION_VACUUM_FILENAME,
    DomainReport,
    LedgerCensus,
    RetentionReport,
    RetentionSweeper,
)

__all__ = [
    "BATCH_SIZE",
    "RETENTION_VACUUM_FILENAME",
    "DomainReport",
    "LedgerCensus",
    "RetentionReport",
    "RetentionSweeper",
]

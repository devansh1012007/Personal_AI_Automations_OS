"""Registry ordering and id-uniqueness on a mixed facade lineage (T-101).

The facade path (``paa pipeline coder.tool-loop``) journals
``PIPELINE_CALL_*`` rows and ``TOOL_CALL_*`` rows onto ONE correlation with
two independent 1..N seq counters (W0-INV-01 §6.1). Two consequences are
pinned here:

* effect ids never collide across the two journals (the tool-call family
  derives from the session:call discriminator);
* ``effects_for_scope`` walks newest-first by the row's **state_version** —
  the ledger's own replay order — not by ``owner.seq``, which is ambiguous
  on such a lineage.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from paa.core.types import EventType, new_correlation_id
from paa.effects.registry import EffectRegistry
from paa.effects.spec import (
    CompensationAction,
    CompensationSpec,
    EffectKind,
    EffectSpec,
    OwnerRef,
    effect_id_for,
    effect_id_for_tool_call,
)
from paa.ledger.events import LedgerEvent
from paa.pipelines.journal import CallJournal
from tests.effects.conftest import FakeBlobStore


def _tool_effect(lineage: str, seq: int, session: str, call: str, path: str) -> EffectSpec:
    return EffectSpec(
        effect_id=effect_id_for_tool_call(lineage, session, call),
        kind=EffectKind.FILE_WRITE,
        scope=lineage,
        owner=OwnerRef(
            lineage,
            seq,
            "TOOL_CALL_COMPLETED",
            discriminator=f"{session}:{call}:COMPLETED",
        ),
        compensation=CompensationSpec(action=CompensationAction.REMOVE, path=path),
    )


async def _append_tool_row(
    ledger, lineage: uuid.UUID, effect: EffectSpec, call: str
) -> None:
    await ledger.append(
        LedgerEvent.create(
            lineage,
            EventType.TOOL_CALL_PROPOSED,
            attempt=0,
            discriminator=f"sess-1:{call}:PROPOSED",
            payload={"v": 2, "session_id": "sess-1", "call_id": call, "tool": "write_file"},
        )
    )
    await ledger.append(
        LedgerEvent.create(
            lineage,
            EventType.TOOL_CALL_COMPLETED,
            attempt=0,
            discriminator=f"sess-1:{call}:COMPLETED",
            payload={
                "v": 2,
                "session_id": "sess-1",
                "call_id": call,
                "tool": "write_file",
                "result_sha256": "e" * 64,
                "args_sha256": "a" * 64,
                "isolation_level": "NONE",
                "effect": effect.to_payload(),
            },
        )
    )


class TestMixedFacadeLineageOrdering:
    async def test_effects_walk_lifo_by_state_version_not_owner_seq(
        self, ledger, tmp_path: Path
    ) -> None:
        """A pipeline call with seq=2 applied BEFORE a tool call whose owner
        seq is 1: the rollback order must follow the ledger's replay order
        (state_version), so the later tool mutation compensates first."""
        run_id = new_correlation_id()
        blobs = FakeBlobStore()
        journal = CallJournal(ledger, run_id, blob_store=blobs)
        await journal.run_started("facade.demo", "1.0.0")
        pipeline_effect = EffectSpec.for_call(
            run_id,
            2,
            EffectKind.FILE_WRITE,
            CompensationSpec(action=CompensationAction.REMOVE, path="pipeline.txt"),
        )
        await journal.call_proposed(2, "fs.write", {"path": "pipeline.txt"})
        (tmp_path / "pipeline.txt").write_bytes(b"p\n")
        (tmp_path / "tool.txt").write_bytes(b"t\n")
        await journal.call_completed(2, "fs.write", {"written": True}, effect=pipeline_effect)

        tool_effect = _tool_effect(str(run_id), 1, "sess-1", "call-1", "tool.txt")
        await _append_tool_row(ledger, run_id, tool_effect, "call-1")

        registry = EffectRegistry(ledger)
        effects = await registry.effects_for_scope(run_id)
        # state_version order, newest-first: the tool row landed after the
        # pipeline row, so it walks FIRST despite its lower owner.seq.
        assert [e.spec.effect_id for e in effects] == [
            tool_effect.effect_id,
            pipeline_effect.effect_id,
        ]
        # descending owner-seq order would say [2, 1] — the old owner.seq sort.
        assert [e.spec.owner.seq for e in effects] == [1, 2]

    async def test_rollback_on_mixed_lineage_compensates_in_state_version_order(
        self, ledger, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        from paa.effects.rollback import rollback_scope

        run_id = new_correlation_id()
        journal = CallJournal(ledger, run_id, blob_store=blob_store)
        await journal.run_started("facade.demo", "1.0.0")
        pipeline_effect = EffectSpec.for_call(
            run_id,
            2,
            EffectKind.FILE_WRITE,
            CompensationSpec(action=CompensationAction.REMOVE, path="pipeline.txt"),
        )
        await journal.call_proposed(2, "fs.write", {"path": "pipeline.txt"})
        (tmp_path / "pipeline.txt").write_bytes(b"p\n")
        (tmp_path / "tool.txt").write_bytes(b"t\n")
        await journal.call_completed(2, "fs.write", {"written": True}, effect=pipeline_effect)
        tool_effect = _tool_effect(str(run_id), 1, "sess-1", "call-1", "tool.txt")
        await _append_tool_row(ledger, run_id, tool_effect, "call-1")

        report = await rollback_scope(
            ledger, run_id, workspace_root=tmp_path, blob_store=blob_store
        )
        assert report.exit_code == 0
        # The tool effect (later in replay order) compensates first.
        assert [e.effect_id for e in report.entries] == [
            tool_effect.effect_id,
            pipeline_effect.effect_id,
        ]
        assert not (tmp_path / "tool.txt").exists()
        assert not (tmp_path / "pipeline.txt").exists()

    async def test_tool_and_pipeline_effect_ids_never_collide_on_one_lineage(
        self, ledger
    ) -> None:
        run_id = new_correlation_id()
        journal = CallJournal(ledger, run_id, blob_store=FakeBlobStore())
        await journal.run_started("facade.demo", "1.0.0")
        pipeline_effect = EffectSpec.for_call(
            run_id, 1, EffectKind.IRREVERSIBLE
        )
        await journal.call_proposed(1, "mail.send", {"to": "world"})
        await journal.call_completed(1, "mail.send", {"sent": True}, effect=pipeline_effect)
        tool_effect = _tool_effect(str(run_id), 1, "sess-1", "call-1", "tool.txt")
        await _append_tool_row(ledger, run_id, tool_effect, "call-1")

        registry = EffectRegistry(ledger)
        effects = await registry.effects_for_scope(run_id)
        ids = {e.spec.effect_id for e in effects}
        assert len(ids) == 2  # seq=1 on both journals must NOT collapse to one id
        assert tool_effect.effect_id == effect_id_for_tool_call(str(run_id), "sess-1", "call-1")
        assert pipeline_effect.effect_id == effect_id_for(run_id, 1)
        assert tool_effect.effect_id != pipeline_effect.effect_id

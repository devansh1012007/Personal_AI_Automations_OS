"""``builtin.acp-client`` resumes an agent session by its recorded id (#416).

Every exchange's ``acp.exchange`` row and result carry the agent's session
id; the next run's ``session_id`` param hands it back and the facade loads
that session (``session/load``) instead of creating a new one. Driven against
the checked-in fake agent over the real wire, with the real call journal.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest

from paa.core.types import EventType
from paa.pipelines.acp_client import AcpClientPipeline, AcpExchangeFacade
from paa.pipelines.base import PipelineTask
from paa.pipelines.journal import CallJournal
from paa.sandbox.subprocess_backend import SubprocessSandbox

_FAKE_AGENT = Path(__file__).resolve().parents[1] / "acp" / "fake_agent.py"


def _command(workspace: Path) -> list[str]:
    return [
        sys.executable,
        str(_FAKE_AGENT),
        "--scenario",
        "stream",
        "--workspace",
        str(workspace),
    ]


def _facade(ledger: Any, workspace: Path) -> AcpExchangeFacade:
    return AcpExchangeFacade(
        sandbox=SubprocessSandbox(),
        journal=CallJournal(ledger, uuid.uuid4()),
        workspace=workspace,
        ledger=ledger,
    )


async def _rows(ledger: Any, kind: EventType) -> list[Any]:
    from datetime import UTC, datetime

    return await ledger.events_since(
        datetime(1970, 1, 1, tzinfo=UTC), event_types=[kind], descending=False
    )


class TestThePipelineResumeDoor:
    async def test_a_recorded_id_is_loaded_and_journalled_as_resumed(
        self, ledger: Any, tmp_path: Path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        first = await _facade(ledger, workspace).acp_exchange(
            _command(workspace), prompt="one", timeout_s=60
        )
        assert first.stop_reason == "end_turn"
        assert first.session_id == "fake-agent-session"

        second = await _facade(ledger, workspace).acp_exchange(
            _command(workspace),
            prompt="two",
            timeout_s=60,
            resume_session_id=first.session_id,
        )
        assert second.stop_reason == "end_turn"
        assert second.session_id == first.session_id

        proposed = await _rows(ledger, EventType.PIPELINE_CALL_PROPOSED)
        rows = [row for row in proposed if row.payload.get("method") == "acp.exchange"]
        assert len(rows) == 2
        # The resume id is part of the resumed call's identity (a distinct
        # fingerprint over the same command, workspace and prompt hash) and
        # never rides the row as content: the shape preview renders strings
        # by length and digest only, and the id itself appears nowhere.
        assert rows[0].payload["fingerprint"] != rows[1].payload["fingerprint"]
        assert first.session_id not in str(rows[1].payload)
        completed = await _rows(ledger, EventType.PIPELINE_CALL_COMPLETED)
        ids = [
            json.loads(row.payload["result_json"]).get("session_id")
            for row in completed
            if row.payload.get("method") == "acp.exchange"
        ]
        assert ids == [first.session_id, first.session_id]

    async def test_an_unknown_id_fails_the_exchange_and_closes_its_row(
        self, ledger: Any, tmp_path: Path
    ) -> None:
        from paa.acp.protocol import RESOURCE_NOT_FOUND, AcpError

        workspace = tmp_path / "ws"
        workspace.mkdir()
        with pytest.raises(AcpError) as raised:
            await _facade(ledger, workspace).acp_exchange(
                _command(workspace),
                prompt="one",
                timeout_s=60,
                resume_session_id="never-created",
            )
        assert raised.value.code == RESOURCE_NOT_FOUND
        failed = await _rows(ledger, EventType.PIPELINE_CALL_FAILED)
        assert failed and failed[0].payload.get("method") == "acp.exchange"

    async def test_the_pipeline_reads_the_id_from_the_task_params(
        self, ledger: Any, tmp_path: Path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        facade = _facade(ledger, workspace)
        task = PipelineTask(
            correlation_id=uuid.uuid4(),
            session_id=None,
            goal="continue",
            params={
                "agent_command": " ".join(_command(workspace)),
                "session_id": "  fake-agent-session  ",
                "timeout_s": 60,
            },
        )
        result = await AcpClientPipeline().run(task, facade)
        assert result.metrics["session_id"] == "fake-agent-session"

    def test_a_non_string_id_is_refused_by_name(self) -> None:
        from paa.core.errors import PaaError

        task = PipelineTask(
            correlation_id=uuid.uuid4(),
            session_id=None,
            goal="continue",
            params={"agent_command": "agent", "session_id": 42},
        )
        with pytest.raises(PaaError, match="'session_id' param must be a string"):
            AcpClientPipeline()._resume_session_id_from(task)
        absent = PipelineTask(
            correlation_id=uuid.uuid4(), session_id=None, goal="g", params={}
        )
        assert AcpClientPipeline()._resume_session_id_from(absent) == ""

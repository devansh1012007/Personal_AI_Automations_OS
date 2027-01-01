"""Tests for monitoring_bridge and control-plane monitoring/compaction routes."""

from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from paa.agents.budget import BudgetLedger
from paa.api import create_app
from paa.api.monitoring_bridge import build_monitoring_summary, compact_session_turns
from paa.runtime import Runtime


def _unauth_client(runtime: Runtime) -> TestClient:
    return TestClient(create_app(runtime))


class TestBuildMonitoringSummary:
    def test_empty_inputs_and_non_git_workspace(self, tmp_path: Path) -> None:
        summary = build_monitoring_summary(
            workspace_root=tmp_path,
            ledger_store=None,
            sessions_dict={},
            model_name="echo",
            context_limit=10_000,
        )
        assert summary["agents"] == []
        assert summary["processes"] == []
        assert summary["changed_files_count"] == 0
        assert summary["error_count"] == 0
        assert isinstance(summary["generated_at"], str) and summary["generated_at"]

        ctx = summary["context"]
        assert ctx == {
            "estimated_tokens": 0,
            "limit_tokens": 10_000,
            "utilization_pct": 0.0,
            "turn_count": 0,
            "compactable": False,
        }

        cost = summary["cost"]
        assert cost["currency"] == "USD"
        assert cost["pricing_known"] is False
        assert cost["estimated_usd"] is None
        assert cost["input_tokens"] == 0
        assert cost["output_tokens"] == 0
        assert cost["model"] == "echo"

    def test_honest_cost_with_pricing_and_unreported_samples(self, tmp_path: Path) -> None:
        priced = build_monitoring_summary(
            workspace_root=tmp_path,
            ledger_store=None,
            sessions_dict={},
            model_name="gpt-test",
            prompt_usd_per_mtok=2.0,
            completion_usd_per_mtok=10.0,
            token_samples=[(1000, 500), (None, None)],
        )
        cost = priced["cost"]
        assert cost["pricing_known"] is True
        assert cost["input_tokens"] == 1000
        assert cost["output_tokens"] == 500
        assert cost["reported_samples"] == 1
        assert cost["unreported_samples"] == 1
        assert cost["estimated_usd"] == pytest.approx(0.007)

        unreported_only = build_monitoring_summary(
            workspace_root=tmp_path,
            ledger_store=None,
            sessions_dict={},
            prompt_usd_per_mtok=2.0,
            completion_usd_per_mtok=10.0,
            token_samples=[(None, None)],
        )
        assert unreported_only["cost"]["pricing_known"] is True
        assert unreported_only["cost"]["estimated_usd"] is None
        assert unreported_only["cost"]["unreported_samples"] == 1

    def test_agents_errors_context_and_budget_ledger(self, tmp_path: Path) -> None:
        store_stub: dict[str, Any] = {
            "agents": [
                {
                    "task_id": "t-1",
                    "goal": "Investigate drift",
                    "status": "running",
                    "updated_at": "2027-01-01T00:00:00+00:00",
                    "pending_gates": [{"role": "planner", "question": "Approve?"}],
                }
            ],
            "events": [
                {"event_type": "TASK_REQUESTED"},
                {"event_type": "CHAT_TURN_FAILED"},
                {"event_type": "POLICY_DENIED"},
            ],
        }
        sessions = {
            "s-1": [
                {"role": "user", "content": "a" * 400},
                {"role": "assistant", "content": "b" * 400},
                {"role": "user", "content": "c" * 400},
                {"role": "assistant", "content": "d" * 400},
                {"role": "user", "content": "e" * 400},
            ]
        }
        budget = BudgetLedger(total_steps=10)
        budget.reserve("inv-1", 3)

        summary = build_monitoring_summary(
            workspace_root=tmp_path,
            ledger_store=store_stub,
            sessions_dict=sessions,
            context_limit=1000,
            budget_ledger=budget,
            processes=[{"pid": 1234, "command": "pytest", "status": "running"}],
        )
        assert len(summary["agents"]) == 1
        assert summary["agents"][0]["id"] == "t-1"
        assert summary["agents"][0]["name"] == "Investigate drift"
        assert summary["agents"][0]["status"] == "running"
        assert len(summary["agents"][0]["pending_gates"]) == 1
        assert summary["error_count"] == 2
        assert summary["context"]["turn_count"] == 5
        assert summary["context"]["estimated_tokens"] == 500
        assert summary["context"]["utilization_pct"] == 50.0
        assert summary["context"]["compactable"] is True
        assert summary["budget"]["remaining_steps"] == 7
        assert summary["processes"] == [
            {"pid": 1234, "command": "pytest", "status": "running", "started_at": None}
        ]

    def test_counts_git_changed_files(self, tmp_path: Path) -> None:
        git_bin = shutil.which("git")
        if git_bin is None:
            pytest.skip("git not installed")
        subprocess.run([git_bin, "init"], cwd=str(tmp_path), check=True, capture_output=True)
        (tmp_path / "one.txt").write_text("hello\n", encoding="utf-8")
        (tmp_path / "two.txt").write_text("world\n", encoding="utf-8")

        summary = build_monitoring_summary(
            workspace_root=tmp_path,
            ledger_store=None,
            sessions_dict={},
        )
        assert summary["changed_files_count"] == 2


class TestCompactSessionTurns:
    def test_short_session_is_noop(self) -> None:
        turns = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there"},
        ]
        result = compact_session_turns(turns, keep_recent=4)
        assert result["compacted"] is False
        assert result["original_turns"] == 2
        assert result["remaining_turns"] == 2
        assert result["saved_estimated_chars"] == 0
        assert result["summary"] == ""
        assert result["turns"] == turns

    def test_long_session_compacts_older_and_preserves_recent(self) -> None:
        turns = [
            {"role": "user", "content": f"Turn {i} " + ("detail " * 40)}
            if i % 2 == 0
            else {"role": "assistant", "content": f"Reply {i} " + ("answer " * 40)}
            for i in range(8)
        ]
        result = compact_session_turns(turns, keep_recent=4)
        assert result["compacted"] is True
        assert result["original_turns"] == 8
        assert result["remaining_turns"] == 5
        assert result["saved_estimated_chars"] > 0
        assert "Compacted summary of 4 earlier turns" in result["summary"]
        assert result["turns"][0]["role"] == "system"
        assert result["turns"][0]["compacted"] is True
        assert result["turns"][1:] == turns[-4:]

        # Deterministic check
        result_again = compact_session_turns(turns, keep_recent=4)
        assert result_again == result


class TestMonitoringAndCompactEndpoints:
    def test_auth_required(self, runtime: Runtime) -> None:
        with _unauth_client(runtime) as client:
            assert client.get("/monitoring/summary").status_code == 401
            sid = str(uuid.uuid4())
            assert client.post(f"/chat/sessions/{sid}/compact").status_code == 401

    def test_monitoring_summary_200_shape(self, client: TestClient) -> None:
        resp = client.get("/monitoring/summary")
        assert resp.status_code == 200
        data: dict[str, Any] = resp.json()
        assert isinstance(data["agents"], list)
        assert isinstance(data["processes"], list)
        assert isinstance(data["context"], dict)
        for key in (
            "estimated_tokens",
            "limit_tokens",
            "utilization_pct",
            "turn_count",
            "compactable",
        ):
            assert key in data["context"]
        assert isinstance(data["cost"], dict)
        for key in ("currency", "pricing_known", "estimated_usd", "input_tokens", "output_tokens"):
            assert key in data["cost"]
        assert isinstance(data["changed_files_count"], int)
        assert isinstance(data["error_count"], int)
        assert isinstance(data["generated_at"], str)

    def test_compact_missing_session_returns_404(self, client: TestClient) -> None:
        missing = str(uuid.uuid4())
        resp = client.post(f"/chat/sessions/{missing}/compact", json={"keep_recent": 4})
        assert resp.status_code == 404

    def test_compact_invalid_session_id_returns_400(self, client: TestClient) -> None:
        resp = client.post("/chat/sessions/not-a-uuid/compact")
        assert resp.status_code == 400

    def test_compact_session_in_place_after_turns(self, client: TestClient) -> None:
        created = client.post("/chat/sessions", json={"scope": "personal", "name": "Compact test"})
        assert created.status_code == 201
        sid = created.json()["session_id"]

        for idx in range(3):
            turn_resp = client.post(
                f"/chat/sessions/{sid}/turns",
                json={"message": f"Message {idx} " + ("context " * 30)},
            )
            assert turn_resp.status_code == 200

        # 3 user + 3 assistant = 6 turns -> keep_recent=2 compacts 4 older turns
        summary_before = client.get("/monitoring/summary", params={"session_id": sid})
        assert summary_before.status_code == 200
        assert summary_before.json()["context"]["turn_count"] == 6
        assert summary_before.json()["context"]["compactable"] is True

        compacted = client.post(f"/chat/sessions/{sid}/compact", json={"keep_recent": 2})
        assert compacted.status_code == 200
        cdata = compacted.json()
        assert cdata["compacted"] is True
        assert cdata["original_turns"] == 6
        assert cdata["remaining_turns"] == 3
        assert cdata["saved_estimated_chars"] > 0

        summary_after = client.get("/monitoring/summary", params={"session_id": sid})
        assert summary_after.status_code == 200
        assert summary_after.json()["context"]["turn_count"] == 3

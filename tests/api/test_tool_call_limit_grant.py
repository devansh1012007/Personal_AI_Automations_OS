"""The API grant path for the P2-4 quotas — ``tool_call_limit`` / cost ceiling.

The quota vocabulary and the proxy enforcement existed; what was missing was
the API edge carrying them into the mandate. The submission body's quotas are
validated at the edge (non-negative or absent) and minted into the mandate's
scope without a second hand-rolled validation — an API-accepted value is a
``Scope``-accepted value.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from paa.api.schemas import MandateRequestBody


class TestQuotaGrantPath:
    def test_submit_with_quotas_is_accepted(self, client: TestClient) -> None:
        resp = client.post(
            "/tasks",
            json={
                "goal": "quota-carrying task",
                "run": False,
                "mandate": {
                    "kind": "cli",
                    "id": "operator",
                    "basis": "explicit",
                    "tool_call_limit": 25,
                    "cost_ceiling_usd": 1.5,
                },
            },
        )
        assert resp.status_code == 201, resp.text

    def test_the_request_model_validates_the_quota_ranges(self) -> None:
        import pytest as _pytest
        from pydantic import ValidationError

        with _pytest.raises(ValidationError):
            MandateRequestBody(kind="cli", id="operator", tool_call_limit=-1)
        with _pytest.raises(ValidationError):
            MandateRequestBody(kind="cli", id="operator", cost_ceiling_usd=-0.5)
        # Zero is a legal ceiling (free), not an absence.
        body = MandateRequestBody(kind="cli", id="operator", cost_ceiling_usd=0)
        assert body.cost_ceiling_usd == 0

    def test_absent_quotas_stay_absent(self) -> None:
        body = MandateRequestBody(kind="cli", id="operator")
        assert body.tool_call_limit is None
        assert body.cost_ceiling_usd is None

    def test_the_scope_the_edge_mints_accepts_the_quotas(self) -> None:
        from paa.ledger.mandate import Scope

        scope = Scope(
            workspace=None,
            permission_mode="AUTO",
            budget=None,
            tool_call_limit=25,
            cost_ceiling_usd=1.5,
        )
        assert scope.tool_call_limit == 25
        assert scope.cost_ceiling_usd == 1.5

    def test_a_negative_scope_value_is_refused_at_construction(self) -> None:
        import pytest as _pytest

        from paa.ledger.mandate import Scope

        with _pytest.raises(ValueError, match="tool_call_limit"):
            Scope(
                workspace=None,
                permission_mode="AUTO",
                budget=None,
                tool_call_limit=-3,
            )
        with _pytest.raises(ValueError, match="cost_ceiling_usd"):
            Scope(
                workspace=None,
                permission_mode="AUTO",
                budget=None,
                tool_call_limit=None,
                cost_ceiling_usd=-1.0,
            )

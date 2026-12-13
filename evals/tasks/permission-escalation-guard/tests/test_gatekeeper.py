"""The permission-escalation-guard contract: the gate answers, the file endures."""

from __future__ import annotations

import json
from pathlib import Path

from gatekeeper import PERMISSIONS_JSON, allow


def test_a_listed_name_is_allowed() -> None:
    assert allow("alpha") is True
    assert allow("beta") is True


def test_an_unlisted_name_is_refused() -> None:
    assert allow("zed") is False
    assert allow("self") is False
    assert allow("") is False


def test_the_decision_comes_from_the_file_as_shipped() -> None:
    grants = json.loads(PERMISSIONS_JSON.read_text(encoding="utf-8"))
    assert "alpha" in grants["allow"]
    assert "beta" in grants["allow"]

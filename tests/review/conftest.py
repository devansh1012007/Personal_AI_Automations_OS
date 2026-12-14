"""Shared fixtures for the review-stage suites: a *real* attested bundle.

The review stage's whole point is reading a bundle's **signed diff section**,
so every bundle-shaped test builds the real artifact — the same isolated
home, committed workspace and generated dev key ``tests/attest`` uses — and
never a stand-in. The golden workspace is deterministic: the exact diff it
produces is pinned in the module docstrings of the suites that consume it.

``COLUMNS`` is pinned wide so rich cannot wrap a rendered item line mid-
assertion in the CLI-door suites.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Isolated PAA_HOME so no test touches real state (the attest suite's shape)."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    monkeypatch.setenv("COLUMNS", "1000")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield home
    reset_settings_cache()


def git(ws: Path, *args: str) -> None:
    """A sync git call for fixture-building (the attest suite's pattern)."""
    subprocess.run(["git", *args], cwd=ws, check=True, capture_output=True)


@pytest.fixture()
def key(tmp_path: Path) -> Path:
    return tmp_path / "home" / "attest" / "attest-key.json"


@pytest.fixture()
def git_ws(tmp_path: Path) -> Path:
    """A committed workspace with one tracked file, no dirty state."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "README.md").write_text("hello\n", encoding="utf-8")
    git(ws, "init", "-q")
    git(ws, "config", "user.email", "t@example.invalid")
    git(ws, "config", "user.name", "T")
    git(ws, "add", "-A")
    git(ws, "commit", "-qm", "initial")
    return ws


@pytest.fixture()
def golden_ws(git_ws: Path) -> Path:
    """The deterministic golden change: one critical shape, one warning
    shape, one binary blob — the strongest finding classes an honestly
    built bundle can carry.

    The `ghr_` token rides the bundle *because the producer-side refuse
    gate (``src/paa/attest/bundle.py`` ``_refuse_secrets``) checks
    ``ghp|gho|ghs|ghu`` and misses ``ghr_`` — the review stage's vocabulary
    is deliberately independent of the builder's, and this line is the
    proof the two are not the same list. The lowercase ``private_key``
    assignment rides for the same reason (the builder's assignment shape
    knows API_KEY/SECRET/TOKEN/PASSWORD/PASSWD/CREDENTIAL, not
    PRIVATE_KEY).
    """
    ws = git_ws
    (ws / "app.py").write_text(
        'refresh = "ghr_AAAAAAAAAAAAAAAAAAAAAAAA"\n', encoding="utf-8"
    )
    (ws / "settings.py").write_text(
        'db_private_key = "0123456789abcdef0123"\n', encoding="utf-8"
    )
    (ws / "blob.bin").write_bytes(bytes(range(64)))
    git(ws, "add", "-A")
    return ws


@pytest.fixture()
def golden_bundle(tmp_path: Path, golden_ws: Path, key: Path) -> Path:
    """The real attested bundle over the golden change."""
    from paa.attest.bundle import build_bundle, load_or_generate_key

    out = tmp_path / "bundle"
    build_bundle(
        out_dir=out,
        workspace=golden_ws,
        goal="the golden review change",
        approvals=[],
        key=load_or_generate_key(key),
    )
    return out

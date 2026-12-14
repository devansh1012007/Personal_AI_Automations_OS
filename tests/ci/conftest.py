"""Shared fixtures for the tests/ci suites that need a REAL attested bundle.

Only the real-door contract test (T-W4-003) needs a genuinely attested
bundle, so the isolation fixture is explicit here — requested through the
fixture chain, not autouse: the workflow-shape, binding and summary units
are file/subprocess tests and must not depend on an isolated PAA_HOME.

The fixtures mirror ``tests/review/conftest.py`` (the same isolated home,
committed workspace, generated dev key and golden change) — copied rather
than imported because pytest conftest fixtures are per-package and the two
lanes must stay independently runnable. ``COLUMNS`` is pinned wide so rich
cannot wrap the JSON door's payload mid-parse.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture()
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


@pytest.fixture()
def key(tmp_path: Path) -> Path:
    return tmp_path / "home" / "attest" / "attest-key.json"


@pytest.fixture()
def git_ws(tmp_path: Path) -> Path:
    """A committed workspace with one tracked file, no dirty state."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True, capture_output=True)
    for args in (("config", "user.email", "t@example.invalid"), ("config", "user.name", "T")):
        subprocess.run(["git", *args], cwd=ws, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=ws, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=ws, check=True, capture_output=True)
    return ws


@pytest.fixture()
def golden_ws(git_ws: Path) -> Path:
    """The deterministic golden change (the review conftest's shape): one
    critical finding shape, one warning shape, one binary blob."""
    ws = git_ws
    (ws / "app.py").write_text(
        'refresh = "[REDACTED:github_token]"\n', encoding="utf-8"
    )
    (ws / "settings.py").write_text(
        'db_private_key = "0123456789abcdef0123"\n', encoding="utf-8"
    )
    (ws / "blob.bin").write_bytes(bytes(range(64)))
    subprocess.run(["git", "add", "-A"], cwd=ws, check=True, capture_output=True)
    return ws


@pytest.fixture()
def golden_bundle(tmp_path: Path, golden_ws: Path, key: Path, _isolated_home: Path) -> Path:
    """The real attested bundle over the golden change (real crypto, real git)."""
    from paa.attest.bundle import build_bundle, load_or_generate_key

    out = tmp_path / "bundle"
    build_bundle(
        out_dir=out,
        workspace=golden_ws,
        goal="the real-door contract bundle",
        approvals=[],
        key=load_or_generate_key(key),
    )
    return out

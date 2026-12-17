"""The boot sandbox acquire, driven: the unattended refusal (P2-1).

``_acquire_sandbox`` bounds the auto walk so boot degrades *fast*. Phase 2
adds the other half of the honesty rule: an **unattended** boot (the
``paa serve`` daemon) may not take the fast degrade silently — a probe
timeout or failure refuses with ``ProcessSandboxRefused`` instead of
handing the daemon a subprocess backend nobody is watching. Interactive
boots keep the fast degrade exactly as before.

The walk itself is faked (a real one would spend half a minute probing
daemons — see ``test_sandbox_probe_bound.py``, which pins the arithmetic
this file stays out of).
"""

from __future__ import annotations

from typing import Any

import pytest

from paa.config import Settings
from paa.runtime import _acquire_sandbox
from paa.sandbox import ProcessSandboxRefused


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("PAA_HOME", str(tmp_path / "home"))
    from paa.config import reset_settings_cache

    reset_settings_cache()
    return Settings()


def _failing_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """A get_sandbox whose *auto* probe always fails — the degrade-trigger.

    The explicit-subprocess fallback leg still works: the acquire's own
    degrade path calls ``get_sandbox(SandboxSettings(backend="subprocess"))``
    after the failure, and patching that leg away would test a stub, not
    the acquire. Only the auto walk fails.
    """

    async def _boom(*args: Any, **kwargs: Any) -> Any:
        settings_arg = args[0] if args else None
        if settings_arg is None or getattr(settings_arg, "backend", "auto") == "auto":
            raise RuntimeError("probe exploded")
        from paa.config import SandboxSettings
        from paa.sandbox.subprocess_backend import SubprocessSandbox

        return SubprocessSandbox(SandboxSettings(backend="subprocess"))

    monkeypatch.setattr("paa.sandbox.get_sandbox", _boom)


class TestTheUnattendedAcquire:
    async def test_an_interactive_probe_failure_still_degrades_fast(
        self, monkeypatch: pytest.MonkeyPatch, _isolated_settings: Settings
    ) -> None:
        from paa.sandbox.subprocess_backend import SubprocessSandbox

        _failing_probe(monkeypatch)

        sb = await _acquire_sandbox(_isolated_settings)

        assert isinstance(sb, SubprocessSandbox)

    async def test_an_unattended_probe_failure_refuses_instead_of_degrading(
        self, monkeypatch: pytest.MonkeyPatch, _isolated_settings: Settings
    ) -> None:
        _failing_probe(monkeypatch)

        with pytest.raises(ProcessSandboxRefused) as refused:
            await _acquire_sandbox(_isolated_settings, unattended=True)

        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in str(refused.value)

    async def test_an_unattended_probe_failure_with_the_hatch_degrades(
        self,
        monkeypatch: pytest.MonkeyPatch,
        _isolated_settings: Settings,
        tmp_path: Any,
    ) -> None:
        from paa.sandbox.subprocess_backend import SubprocessSandbox

        _failing_probe(monkeypatch)
        monkeypatch.setenv("PAA_ALLOW_PROCESS_SANDBOX", "1")
        from paa.config import reset_settings_cache

        reset_settings_cache()
        settings = Settings()

        sb = await _acquire_sandbox(settings, unattended=True)

        assert isinstance(sb, SubprocessSandbox)

    async def test_the_walks_own_refusal_passes_through_untouched(
        self, monkeypatch: pytest.MonkeyPatch, _isolated_settings: Settings
    ) -> None:
        """When the walk itself refuses (unattended + weak backend), the
        acquire does not re-wrap or re-word it: the message the walk built
        already names the backend, the class and the hatch."""

        async def _refuses(*_args: Any, **_kwargs: Any) -> Any:
            raise ProcessSandboxRefused(backend="subprocess", isolation="PROCESS")

        monkeypatch.setattr("paa.sandbox.get_sandbox", _refuses)

        with pytest.raises(ProcessSandboxRefused) as refused:
            await _acquire_sandbox(_isolated_settings, unattended=True)

        assert refused.value.backend == "subprocess"

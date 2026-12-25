"""The ``auto`` selection walk, pinned as measured (W9-C9.2).

``backend="auto"`` is the laptop default, which makes its three rules
the containment posture most runs actually get:

* the preference order is **strongest-first** — docker (possibly
  gVisor) before WSL2 namespaces before a bare host process — and it
  is a module constant, not a comment, so the walk and the ranking it
  implies cannot drift apart;
* auto **never fails, it degrades** — but it degrades *loudly*: landing
  on PROCESS-level isolation emits ``sandbox.weak_isolation_selected``
  naming the backend, the caps that actually landed (Job Objects on
  Windows, the sampled watchdog elsewhere) and the doc that compares the
  Windows backends for untrusted skills (#88), because a silent
  downgrade is the dangerous version of this factory;
* an **explicitly named** backend is returned *without* a healthcheck —
  an operator who wrote ``backend="docker"`` wants a loud failure at
  run time, not a quiet substitute weaker than they asked for — and
  without the fallback warning, which exists to announce the *walk's*
  degradation, not a name the operator chose themselves.

The healthchecks are faked per class, not per instance, so the walk
cannot succeed by accident of which object it built; the probes record
the order they ran in, so "strongest-first" is asserted on the
*sequence*, not on the constant alone.
"""

from __future__ import annotations

from typing import Any

import pytest
import structlog

import paa.sandbox
from paa.config import SandboxSettings
from paa.sandbox import build_backend, get_sandbox
from paa.sandbox._win32 import IS_WINDOWS
from paa.sandbox.base import IsolationLevel
from paa.sandbox.docker_backend import DockerSandbox
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.sandbox.wsl_backend import WslSandbox


def _fake_healthcheck(
    monkeypatch: pytest.MonkeyPatch,
    cls: type[Any],
    answers: dict[str, list[bool]],
) -> None:
    """Patch one backend class's healthcheck, recording the probe order."""

    async def _probe(self: Any) -> bool:
        answer = answers[self.name].pop(0)
        answers.setdefault("__probed__", []).append(self.name)
        return answer

    monkeypatch.setattr(cls, "healthcheck", _probe)


class TestThePreferenceOrder:
    def test_the_order_constant_is_strongest_first(self) -> None:
        """docker → wsl → subprocess, and nothing weaker sits earlier.

        The order is the ranking: every candidate before subprocess
        declares real containment, and dry-run (NONE) is not on the walk
        at all — an auto that could land on dry-run would be an auto
        that executes nothing while reporting a backend.
        """
        from paa.sandbox import _AUTO_ORDER

        assert _AUTO_ORDER == ("docker", "wsl", "subprocess")
        for name in _AUTO_ORDER[:-1]:
            backend = {"docker": DockerSandbox, "wsl": WslSandbox}[name](
                SandboxSettings()
            )
            assert backend.isolation_level.is_real_containment, name

    async def test_auto_takes_the_first_healthy_strongest_backend(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Docker healthy → selected, and WSL is never even probed."""
        answers = {"docker": [True], "wsl": [True]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        sb = await get_sandbox(SandboxSettings(backend="auto"))

        assert isinstance(sb, DockerSandbox)
        assert sb.isolation_level.is_real_containment
        assert answers["__probed__"] == ["docker"]

    async def test_auto_skips_an_unhealthy_stronger_backend(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Docker unhealthy → the walk continues to WSL, in order."""
        answers = {"docker": [False], "wsl": [True]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        sb = await get_sandbox(SandboxSettings(backend="auto"))

        assert isinstance(sb, WslSandbox)
        assert answers["__probed__"] == ["docker", "wsl"]


class TestTheLoudDegradation:
    async def test_auto_degrades_to_subprocess_with_the_weak_isolation_warning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No container backend healthy → subprocess, PROCESS, and a warning.

        The warning is the contract: it names the backend that was
        landed on, the isolation level that means, and — since #88 — the
        caps that actually landed, the remediation and the doc that holds
        the Windows backend comparison table. A downgrade this visible
        can be acted on; a silent one can only be discovered.
        """
        answers = {"docker": [False], "wsl": [False]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        with structlog.testing.capture_logs() as logs:
            sb = await get_sandbox(SandboxSettings(backend="auto"))

        assert isinstance(sb, SubprocessSandbox)
        assert sb.isolation_level is IsolationLevel.PROCESS
        warnings = [
            e for e in logs if e["event"] == "sandbox.weak_isolation_selected"
        ]
        assert len(warnings) == 1
        assert warnings[0]["backend"] == "subprocess"
        assert warnings[0]["isolation"] == "PROCESS"
        # The caps field names the mechanism this host degraded to. The
        # suite runs on both platforms (the platforms CI job runs it on
        # windows-latest too), so the expectation follows the one
        # constant the package is allowed to consult.
        expected_caps = (
            "Windows Job Object caps (kernel-enforced memory, kill-on-job-close)"
            if IS_WINDOWS
            else "sampled-RSS watchdog caps (best-effort memory only)"
        )
        assert warnings[0]["caps"] == expected_caps
        impact = warnings[0]["impact"]
        assert "weaker than the WSL2 or Docker backends" in impact
        assert "backend=wsl or backend=docker" in impact
        assert "docs/modules/sandbox.md" in impact

    async def test_the_windows_fallback_warning_names_job_objects(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """On Windows the warning says *job objects*, by name (#88).

        The issue's finding was that the default Windows isolation is
        "job objects plus an AST pre-scan" and nothing in the selection
        path named that. ``PROCESS`` hides two mechanisms of different
        strength behind one level — the Job Object is a kernel-enforced
        ceiling, the watchdog is best-effort between samples — and the
        operator reading the warning is deciding whether to install WSL2
        or Docker, so the warning must name the mechanism the host
        landed on. The suite verifies that by flipping the platform
        constant, exactly the way ``test_win32`` contract-tests the
        Windows branches off-Windows.
        """
        answers = {"docker": [False], "wsl": [False]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)
        monkeypatch.setattr(paa.sandbox, "IS_WINDOWS", True)

        with structlog.testing.capture_logs() as logs:
            sb = await get_sandbox(SandboxSettings(backend="auto"))

        assert isinstance(sb, SubprocessSandbox)
        warnings = [
            e for e in logs if e["event"] == "sandbox.weak_isolation_selected"
        ]
        assert len(warnings) == 1
        assert warnings[0]["caps"] == (
            "Windows Job Object caps (kernel-enforced memory, kill-on-job-close)"
        )
        assert "weaker than the WSL2 or Docker backends" in warnings[0]["impact"]
        assert "docs/modules/sandbox.md" in warnings[0]["impact"]

    async def test_a_real_containment_pick_does_not_warn(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The warning fires for the degradation, not for the factory."""
        answers = {"docker": [True], "wsl": [True]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        with structlog.testing.capture_logs() as logs:
            await get_sandbox(SandboxSettings(backend="auto"))

        assert not [e for e in logs if e["event"] == "sandbox.weak_isolation_selected"]


class TestTheExplicitContract:
    async def test_an_explicit_backend_is_returned_without_a_healthcheck(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``backend="docker"`` must not probe, even with a daemon absent.

        The healthcheck is patched to *record and refuse*: if the
        factory probed an explicit backend, this test fails on the probe
        itself rather than on a downstream symptom.
        """
        probed: list[str] = []

        async def _must_not_run(self: Any) -> bool:
            probed.append(self.name)
            return False

        monkeypatch.setattr(DockerSandbox, "healthcheck", _must_not_run)

        sb = await get_sandbox(SandboxSettings(backend="docker"))

        assert isinstance(sb, DockerSandbox)
        assert probed == []

    @pytest.mark.parametrize("name", ["wsl", "docker"])
    async def test_an_explicit_real_containment_backend_is_not_warned_about(
        self, name: str
    ) -> None:
        """``backend="wsl"`` / ``backend="docker"``: no fallback warning (#88).

        The warning exists to announce the *auto walk's* degradation to
        job objects. An operator who named the namespace backend chose
        it — the loud failure at run time is what they asked for — and a
        warning there would train operators to ignore the one that
        matters. The selection is logged as the explicit kind instead.
        """
        with structlog.testing.capture_logs() as logs:
            sb = await get_sandbox(SandboxSettings(backend=name))

        assert sb.isolation_level.is_real_containment
        assert not [e for e in logs if e["event"] == "sandbox.weak_isolation_selected"]
        selected = [e for e in logs if e["event"] == "sandbox.backend_selected"]
        assert selected and selected[0]["backend"] == name
        assert selected[0]["mode"] == "explicit"
        assert selected[0]["isolation"] in {"NAMESPACE", "VM"}


class TestTheUnattendedRefusal:
    """P2-1: an unattended door does not get the silent degrade.

    The plan's acceptance is exact: "an unattended run with only the
    process backend refuses by name; with the explicit flag it runs."
    The refusal names the backend, the containment class and the escape
    hatch, so an operator reading it can act without reading ADR-0006
    first. The signal is the ``unattended`` keyword the *entry point*
    passes — the serve daemon and the ``--unattended`` record door —
    never an environment sniff (plan-review F-007).
    """

    async def test_unattended_with_only_subprocess_refuses_by_name(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        answers = {"docker": [False], "wsl": [False]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        from paa.sandbox import ProcessSandboxRefused

        with pytest.raises(ProcessSandboxRefused) as refused:
            await get_sandbox(SandboxSettings(backend="auto"), unattended=True)

        assert refused.value.backend == "subprocess"
        assert refused.value.isolation == "PROCESS"
        message = str(refused.value)
        assert "subprocess" in message
        assert "advisory containment" in message
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in message
        assert "unattended" in message

    async def test_unattended_with_the_escape_hatch_runs_and_warns(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With the explicit flag it runs — and still says what it landed on."""
        answers = {"docker": [False], "wsl": [False]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        with structlog.testing.capture_logs() as logs:
            sb = await get_sandbox(
                SandboxSettings(backend="auto"),
                unattended=True,
                allow_process_sandbox=True,
            )

        assert isinstance(sb, SubprocessSandbox)
        assert sb.isolation_level is IsolationLevel.PROCESS
        warnings = [
            e for e in logs if e["event"] == "sandbox.weak_isolation_selected"
        ]
        assert len(warnings) == 1
        assert warnings[0]["backend"] == "subprocess"

    async def test_unattended_with_real_containment_available_never_refuses(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        answers = {"docker": [True], "wsl": [True]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        sb = await get_sandbox(SandboxSettings(backend="auto"), unattended=True)

        assert isinstance(sb, DockerSandbox)

    async def test_an_explicit_subprocess_choice_is_never_the_unattended_refusal(
        self,
    ) -> None:
        """``backend="subprocess"`` is the operator's own explicit choice:
        no healthcheck, no refusal — the loud failure at run time is what
        they asked for."""
        sb = await get_sandbox(
            SandboxSettings(backend="subprocess"), unattended=True
        )

        assert isinstance(sb, SubprocessSandbox)

    async def test_interactive_runs_keep_the_warning_and_never_refuse(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The default caller — an interactive session — degrades loudly,
        exactly as before the unattended refusal existed."""
        answers = {"docker": [False], "wsl": [False]}
        _fake_healthcheck(monkeypatch, DockerSandbox, answers)
        _fake_healthcheck(monkeypatch, WslSandbox, answers)

        sb = await get_sandbox(SandboxSettings(backend="auto"))

        assert isinstance(sb, SubprocessSandbox)


class TestBuildBackendRefusalVocabulary:
    def test_the_unknown_backend_refusal_does_not_offer_auto(self) -> None:
        """``build_backend``'s ValueError must not list "auto" as expected.

        "auto" is a value of ``SandboxSettings.backend`` resolved by
        :func:`get_sandbox` — the only entry point that can *probe* it — and
        is deliberately absent from ``build_backend``'s match. Naming it in
        the refusal sent a caller who passed the setting straight through in
        a circle: the message claimed to expect the very value the function
        rejects. The refusal names the four constructible backends and
        points "auto" at the resolver instead.
        """
        with pytest.raises(ValueError, match="unknown sandbox backend 'auto'") as excinfo:
            build_backend("auto")
        message = str(excinfo.value)
        assert "subprocess" in message and "wsl" in message
        assert "docker" in message and "dryrun" in message
        # "auto" appears only as the pointer to get_sandbox, never as an
        # accepted spelling of build_backend's own contract.
        assert "get_sandbox() for backend='auto'" in message
        assert "expected one of subprocess, wsl, docker, dryrun, auto" not in message

    def test_every_listed_backend_is_actually_constructible(self) -> None:
        """The refusal's promised set is the truth: each name builds."""
        for name, cls in (
            ("subprocess", SubprocessSandbox),
            ("wsl", WslSandbox),
            ("docker", DockerSandbox),
            ("dryrun", DryRunSandbox),
        ):
            assert isinstance(build_backend(name), cls)

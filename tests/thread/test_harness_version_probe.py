"""Launch-time verification of installed harness versions."""

from __future__ import annotations

import sys

import pytest

from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.thread.errors import ThreadError
from paa.thread.harness import BindingContext, HarnessBinding


def _argv(context: BindingContext) -> tuple[str, ...]:
    del context
    return (sys.executable,)


async def test_version_probe_accepts_a_binary_inside_its_declared_range() -> None:
    binding = HarnessBinding(
        name="python-probe",
        description="test version probe",
        argv_factory=_argv,
        version_range=">=3.0.0",
        verified=True,
    )

    output = await binding.verify_installed_version(
        SubprocessSandbox(), binary=sys.executable, env={}
    )

    assert output is not None
    assert "Python" in output


async def test_version_probe_refuses_a_binary_outside_its_declared_range() -> None:
    binding = HarnessBinding(
        name="python-probe",
        description="test version probe",
        argv_factory=_argv,
        version_range="==0.0.0",
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    assert "==0.0.0" in str(excinfo.value)
    assert "update the CLI" in str(excinfo.value)


def test_version_probe_args_must_be_a_nonempty_argv_tuple() -> None:
    with pytest.raises(ThreadError, match="version_args"):
        HarnessBinding(
            name="invalid-probe",
            description="invalid version probe",
            argv_factory=_argv,
            version_range=">=3.0.0",
            version_args=(),
            verified=True,
        )

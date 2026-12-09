"""The boot sandbox-probe bound outlives the whole "auto" probe walk.

``get_sandbox("auto")`` probes docker, then WSL, then subprocess —
sequentially — and each probed backend bounds its own healthcheck (Docker
20s, WSL 15s). The outer bound in :mod:`paa.runtime` exists so the **inner**
probe is always what gives out first and can kill the daemon child it
started: a shorter outer bound would cancel the inner wait mid-walk, and a
cancelled probe leaves that child running — a leaked process per boot, the
exact failure the bound exists to prevent. The bound therefore has to exceed
the *sum* of the walk's per-backend probe budgets, not any single one (the
Windows-shaped walk: docker CLI installed, Docker Desktop stopped ⇒ 20s,
then ``wsl.exe`` present ⇒ its 15s probe starts at t=20s).

A real walk cannot be driven here (it would spend half a minute probing
docker daemons), so this file pins the arithmetic the bound rests on.
"""

from __future__ import annotations

from paa.runtime import _SANDBOX_PROBE_BOUND_SECONDS
from paa.sandbox.docker_backend import (
    _HEALTHCHECK_TIMEOUT_SECONDS as _DOCKER_PROBE_SECONDS,
)
from paa.sandbox.wsl_backend import (
    _HEALTHCHECK_TIMEOUT_SECONDS as _WSL_PROBE_SECONDS,
)


def test_the_outer_bound_exceeds_the_whole_auto_probe_walk() -> None:
    """Outer bound > docker probe + WSL probe (+ epsilon), worst case first."""
    walk_budget = _DOCKER_PROBE_SECONDS + _WSL_PROBE_SECONDS
    assert walk_budget >= 30.0  # the walk the comments describe is this long
    assert walk_budget < _SANDBOX_PROBE_BOUND_SECONDS, (
        "an outer bound at or below the walk's sum can cancel a *second* "
        "probe mid-flight and leak its daemon child — the leak the bound "
        "exists to prevent"
    )


def test_the_bound_is_still_a_real_bound() -> None:
    """The bound stays tight enough to degrade fast (never minutes)."""
    assert _SANDBOX_PROBE_BOUND_SECONDS <= 60.0

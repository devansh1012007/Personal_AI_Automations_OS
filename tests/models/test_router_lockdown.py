"""LOCKDOWN never reaches the frontier — asserted against a spy, not a policy.

The escalation *policy* was covered: every assertion in
``test_router_policy.py`` calls
:meth:`~paa.models.router.EscalatingModelRouter.evaluate` and reads its
verdict. Not one of them **made a call**. A policy can be correct and the
router can still cross the boundary, because the router has more moving parts
than the policy does — a force flag, a provider that fails, a frontier that
is wired, a healthcheck that probes. This file closes that gap by watching
the providers themselves.

``EchoProvider`` is the spy: it records every request it was handed in
``calls`` and counts them in ``call_count``. The frontier's count is the one
that matters — under ``LOCKDOWN`` it must be **zero**, and the local's must
be **one**: a request that leaves the machine under an air-gap promise is the
failure this module exists to make impossible, and it is a failure that
cannot be undone once it has happened.

The ledger is consulted too, because "the frontier was not called" and "the
boundary was not crossed" are different claims and only the second one is
the promise. A router that called the frontier and wrote no audit record
would satisfy the first and break the second.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from paa.config import ModelSettings, PolicySettings, Settings
from paa.core.types import ComplexityModality, EventType, PermissionMode
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.models.base import CompletionRequest, Message, ModelTier, ModelUnavailableError
from paa.models.echo_provider import EchoProvider
from paa.models.router import EscalatingModelRouter


def _request() -> CompletionRequest:
    return CompletionRequest(messages=(Message.user("diagnose this"),))


class _HealthcheckSpy(EchoProvider):
    """``EchoProvider`` that also counts the healthcheck probes it receives.

    ``EchoProvider`` records *generations*; it says nothing about
    ``healthcheck`` calls, and the frontier's healthcheck is the one call
    that can leave the machine without a completion ever being requested.
    """

    def __init__(
        self,
        *,
        name: str = "frontier-echo",
        tier: ModelTier = ModelTier.FRONTIER,
    ) -> None:
        super().__init__(name=name, tier=tier)
        self.healthcheck_count = 0

    async def healthcheck(self) -> bool:
        self.healthcheck_count += 1
        return await super().healthcheck()


def _router(
    local: EchoProvider,
    frontier: EchoProvider | None = None,
    ledger: LedgerStore | None = None,
) -> EscalatingModelRouter:
    """A router over echo providers, on the default policy settings."""
    return EscalatingModelRouter(
        local, frontier, settings=ModelSettings(), ledger_store=ledger
    )


async def _escalations(ledger: LedgerStore, correlation_id: uuid.UUID) -> list[LedgerEvent]:
    events = await ledger.read_correlation(correlation_id)
    return [e for e in events if e.event_type is EventType.MODEL_ESCALATED]


# -- the frontier is never called --------------------------------------------


@pytest.mark.parametrize("modality", list(ComplexityModality))
async def test_lockdown_never_calls_the_frontier(modality: ComplexityModality) -> None:
    """Every modality, every time: the frontier's call count is zero.

    ``MAX`` is in the table deliberately: it is the modality the escalation
    floor is satisfied by, so it is the one under which a router that
    consulted the floor before the permission mode would escalate.
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = _router(local, frontier)

    response = await router.complete(
        _request(),
        modality=modality,
        permission_mode=PermissionMode.LOCKDOWN,
    )

    assert frontier.call_count == 0
    # The local answered instead — LOCKDOWN means *local only*, not *no
    # answer*. A router that refused the call outright would satisfy the
    # first assertion and break the mode's actual contract.
    assert local.call_count == 1
    assert response.provider == "echo"


async def test_force_escalate_does_not_bypass_lockdown() -> None:
    """``force_escalate`` is a cost shortcut, not a permission override.

    The flag skips the local attempt so the caller does not pay for an
    answer it has already judged unusable. It must not skip the *policy*:
    a caller that could reach a frontier model from ``LOCKDOWN`` would make
    the air-gap promise a convention rather than a boundary.
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = _router(local, frontier)

    await router.complete(
        _request(),
        modality=ComplexityModality.MAX,
        permission_mode=PermissionMode.LOCKDOWN,
        force_escalate=True,
    )

    assert frontier.call_count == 0
    # The blocked path calls the local whatever the flag says: the decision
    # was taken before the flag was consulted, so the flag never reaches the
    # branch that would have skipped it.
    assert local.call_count == 1


async def test_a_failing_local_under_lockdown_does_not_reach_the_frontier() -> None:
    """The failure path is where an air-gap promise is usually broken.

    A router that escalates because the local model happened to fail has
    broken a security guarantee *silently*, at exactly the moment the user
    was least able to notice. The local failure is raised instead.
    """
    local = EchoProvider(fail_times=1)
    frontier = _HealthcheckSpy()
    router = _router(local, frontier)

    with pytest.raises(ModelUnavailableError) as excinfo:
        await router.complete(
            _request(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.LOCKDOWN,
        )

    assert frontier.call_count == 0
    assert excinfo.value.details["escalation_block_reason"] == (
        "permission_mode_forbids_escalation"
    )


# -- the ledger records no crossing -----------------------------------------


async def test_lockdown_writes_no_escalation_event(ledger: LedgerStore) -> None:
    """No ``MODEL_ESCALATED`` event, because no boundary was crossed.

    An audit record for an escalation that did not happen is as wrong as a
    missing one: the ledger is the truth, and a reader counting escalations
    to answer "how often did work leave this machine?" must not have to
    subtract the ones that never did.
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = _router(local, frontier, ledger)
    correlation_id = uuid.uuid4()

    await router.complete(
        _request(),
        modality=ComplexityModality.MAX,
        permission_mode=PermissionMode.LOCKDOWN,
        correlation_id=correlation_id,
    )

    assert await _escalations(ledger, correlation_id) == []


async def test_a_failing_local_under_lockdown_writes_no_escalation_event(
    ledger: LedgerStore,
) -> None:
    """The failure path writes no audit record either.

    The same rule: the record exists to say "work left the machine". Nothing
    left, so nothing is written — including when the local failed, which is
    the situation in which a router is most tempted to reach for the
    frontier.
    """
    local = EchoProvider(fail_times=1)
    frontier = _HealthcheckSpy()
    router = _router(local, frontier, ledger)
    correlation_id = uuid.uuid4()

    with pytest.raises(ModelUnavailableError):
        await router.complete(
            _request(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.LOCKDOWN,
            correlation_id=correlation_id,
        )

    assert await _escalations(ledger, correlation_id) == []


# -- the healthcheck is a crossing too --------------------------------------


async def test_lockdown_does_not_probe_the_frontier() -> None:
    """``healthcheck`` is a network call, and it is gated like any other.

    A hosted provider's healthcheck issues an authenticated HTTP GET. A
    router that probed the frontier under ``LOCKDOWN`` would carry the
    credential to a hosted endpoint and leave the machine — while looking,
    from the caller's side, like the safest call in the system.

    The frontier's key is **absent** from the report rather than ``False``:
    it was not asked, which is not the same as "asked, and it cannot serve".
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = _router(local, frontier)

    report = await router.healthcheck(permission_mode=PermissionMode.LOCKDOWN)

    assert frontier.healthcheck_count == 0
    assert "frontier:frontier-echo" not in report
    assert report["local:echo"] is True


async def test_the_frontier_is_probed_when_escalation_is_permitted() -> None:
    """The gate must not cost the frontier its healthcheck in the normal case.

    Without this, a healthcheck that simply never probed the frontier would
    satisfy the assertion above while leaving the router unable to tell an
    operator whether the frontier is usable.
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = _router(local, frontier)

    report = await router.healthcheck(permission_mode=PermissionMode.ASK)

    assert frontier.healthcheck_count == 1
    assert report["frontier:frontier-echo"] is True


# -- the mode the router was built with ---------------------------------------


def _settings(tmp_path: Path, mode: PermissionMode) -> Settings:
    """A whole ``Settings`` whose policy carries ``mode``.

    ``_env_file=None``: the repository's own ``.env`` names a local provider
    and a model, and a test that asserted on the defaults must not be decided
    by a file that is not part of it.
    """
    return Settings(
        _env_file=None,
        home=tmp_path,
        policy=PolicySettings(mode=mode),
    )


async def test_a_router_built_with_lockdown_does_not_probe_the_frontier(
    tmp_path: Path,
) -> None:
    """The mode the router was constructed with is the mode it acts on.

    The mode was available at construction — ``Settings.policy.mode`` — and
    the constructor used to throw it away, narrowing the argument to its
    model half and keeping nothing else. The healthcheck then defaulted to
    ``ASK``, the *permissive* mode, so a router built by a LOCKDOWN
    deployment probed the frontier like any other: the safe behaviour was
    opt-in by accident, on the one method whose whole purpose is to look
    safe.
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = EscalatingModelRouter(
        local, frontier, settings=_settings(tmp_path, PermissionMode.LOCKDOWN)
    )

    report = await router.healthcheck()

    assert frontier.healthcheck_count == 0
    assert "frontier:frontier-echo" not in report
    assert report["local:echo"] is True


async def test_a_router_built_with_ask_does_probe_the_frontier(tmp_path: Path) -> None:
    """The other side of the same door: honouring the mode is not blocking.

    A gate that refused the frontier under every mode would satisfy the
    test above while making the healthcheck useless — "the frontier is not
    in the report" would mean nothing, because it would never be there.
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = EscalatingModelRouter(
        local, frontier, settings=_settings(tmp_path, PermissionMode.ASK)
    )

    report = await router.healthcheck()

    assert frontier.healthcheck_count == 1
    assert report["frontier:frontier-echo"] is True


async def test_a_router_without_a_known_mode_fails_closed() -> None:
    """A router that does not know its mode does not assume it may escalate.

    ``ModelSettings`` — the model half, which is what half the call sites
    hold — carries no permission mode at all, so a router built from it
    cannot know whether escalation is permitted. The safe answer is the
    restrictive one: ``LOCKDOWN`` forbids escalation, and "no" is the answer
    that cannot leak. A caller that knows the mode passes it; a caller that
    does not gets the frontier left unprobed.
    """
    local = EchoProvider()
    frontier = _HealthcheckSpy()
    router = _router(local, frontier)  # settings=ModelSettings(): no mode in it

    report = await router.healthcheck()

    assert frontier.healthcheck_count == 0
    assert "frontier:frontier-echo" not in report
    assert report["local:echo"] is True


# -- the entry points default to the constructed mode ------------------------


async def test_complete_without_a_mode_uses_the_mode_the_router_was_built_with(
    tmp_path: Path,
) -> None:
    """``complete`` defaults to the constructed mode, not to ``ASK``.

    The constructor's fail-closed rule — "unknown → ``LOCKDOWN``,
    known → the deployment's mode" — governed only ``healthcheck`` while the
    two entry points that actually escalate carried
    ``permission_mode=PermissionMode.ASK``, the *permissive* mode: a router
    built by a LOCKDOWN deployment escalated on a local failure whenever the
    caller omitted the mode, and the audit payload recorded ``ASK``. In-tree
    callers pass the mode explicitly, but the router is the public entry
    point, and its own documented posture ("the mode the router acts on, not
    the mode it guesses") was false for the methods that matter most.
    """
    local = EchoProvider(fail_times=1)
    frontier = _HealthcheckSpy()
    router = EscalatingModelRouter(
        local, frontier, settings=_settings(tmp_path, PermissionMode.LOCKDOWN)
    )

    with pytest.raises(ModelUnavailableError) as excinfo:
        await router.complete(_request(), modality=ComplexityModality.COMPLEX)

    assert frontier.call_count == 0
    assert excinfo.value.details["escalation_block_reason"] == (
        "permission_mode_forbids_escalation"
    )
    # The refusal names the mode it was refused under — the constructed one.
    assert excinfo.value.details["permission_mode"] == PermissionMode.LOCKDOWN.value


async def test_complete_structured_without_a_mode_also_fails_closed(
    tmp_path: Path,
) -> None:
    """The structured entry point is the one most likely to escalate.

    A schema failure is itself an escalation trigger, so a permissive default
    here would be the last place one could hide. The mode omitted is the mode
    the router was built with — ``LOCKDOWN`` for a router that does not know
    better — and the frontier is not reached.
    """
    local = EchoProvider(fail_times=1)
    frontier = _HealthcheckSpy()
    router = EscalatingModelRouter(
        local, frontier, settings=_settings(tmp_path, PermissionMode.LOCKDOWN)
    )

    with pytest.raises(ModelUnavailableError) as excinfo:
        await router.complete_structured(
            _request(),
            {"type": "object"},
            modality=ComplexityModality.COMPLEX,
        )

    assert frontier.call_count == 0
    assert excinfo.value.details["escalation_block_reason"] == (
        "permission_mode_forbids_escalation"
    )


async def test_complete_without_a_mode_fails_closed_when_the_router_has_no_mode() -> None:
    """A router built from ``ModelSettings`` knows no mode and does not guess one.

    The same construction the healthcheck test pins above, held for the entry
    point that actually sends work out: no mode in, ``LOCKDOWN`` out, frontier
    untouched.
    """
    local = EchoProvider(fail_times=1)
    frontier = _HealthcheckSpy()
    router = _router(local, frontier)  # settings=ModelSettings(): no mode in it

    with pytest.raises(ModelUnavailableError):
        await router.complete(_request(), modality=ComplexityModality.COMPLEX)

    assert frontier.call_count == 0


async def test_the_omitted_mode_reaches_the_audit_payload(
    tmp_path: Path, ledger: LedgerStore
) -> None:
    """The escalation record says which mode actually governed the call.

    The finding's sharpest edge: the audit payload recorded ``ASK`` for a
    router that reported itself ``LOCKDOWN`` — two components disagreeing
    about the same host. With the constructed mode as the default, the record
    and the property answer the same question.
    """
    local = EchoProvider(fail_times=1)
    frontier = _HealthcheckSpy()
    router = EscalatingModelRouter(
        local,
        frontier,
        settings=_settings(tmp_path, PermissionMode.ASK),
        ledger_store=ledger,
    )
    correlation_id = uuid.uuid4()

    await router.complete(
        _request(),
        modality=ComplexityModality.COMPLEX,
        correlation_id=correlation_id,
    )

    assert router.permission_mode is PermissionMode.ASK
    assert frontier.call_count == 1
    escalations = await _escalations(ledger, correlation_id)
    assert len(escalations) == 1
    assert escalations[0].payload["permission_mode"] == PermissionMode.ASK.value

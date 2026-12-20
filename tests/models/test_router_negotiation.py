"""The §8.3 gate wired into the router: refusals before calls, guards before audit.

What this file pins, on top of the pure-negotiation suite
(:mod:`tests.models.test_router_negotiation`'s sibling
:mod:`tests.models.test_negotiation`):

- **The compatibility adapter** (§8.3 bullet 7 / §8.5 bullet 1): an
  unwired router — the default — behaves exactly as before, and a wired
  router whose gate cannot resolve a candidate sheet passes through.
  Same provider names, same request shapes, same responses.
- **Capability mismatch refuses instead of dropping content** (§8.5
  bullet 6): a request whose schema no candidate proves gets a
  :class:`~paa.models.negotiation.NegotiationRefusedError` naming the
  gap, and *no provider is contacted* — least of all with the requirement
  stripped off.
- **The provenance rule at route level**: a candidate that merely declares
  the required capability is refused exactly like one that lacks it.
- **Local-first refuses unexpected hosted escalation** (§8.5 bullet 5):
  with only hosted candidates able to serve, the refusal is
  ``ESCALATION_UNAUTHORIZED`` — before any call; with a local candidate
  that then *fails*, the escalation boundary refuses the same way, before
  the audit write, so no ``MODEL_ESCALATED`` record exists for a crossing
  that never happened.
- **Fallback obeys the same-requirements rule** (§8.3 bullet 3): an
  escalation target that cannot prove the same requirements is refused —
  there is no weaker fallback.
- **The credential canary** (§8.4 / §8.5 bullet 7): a secret value parked
  in the ambient environment never appears in a negotiation log record, a
  refusal error, or a decision payload — the gate's inputs are
  descriptors and a typed request, so there is no path a value could
  travel, and this test exists to keep it that way.
- **Usage honesty at the router** (§8.3 bullet 6 / §8.5 bullet 8): a
  provider that reports nothing leaves the surfaced usage an explicit
  ``None`` — an unknown — and the aggregate counters simply do not move;
  no invented zero is logged as a fact anywhere.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import structlog.testing

from paa.config import ModelSettings
from paa.core.types import ComplexityModality, PermissionMode
from paa.models.base import (
    CompletionRequest,
    CompletionResponse,
    Message,
    ModelProvider,
    ModelTier,
    ModelUnavailableError,
    StructuredTurn,
)
from paa.models.echo_provider import EchoProvider
from paa.models.negotiation import (
    CAPABILITY_UNSATISFIED,
    ESCALATION_UNAUTHORIZED,
    NO_ELIGIBLE_PROVIDER,
    NegotiationGate,
    NegotiationRefusedError,
    PolicyContext,
)
from paa.models.router import EscalatingModelRouter

from .conftest import assert_no_key_leak
from .test_negotiation import descriptor_for

CANARY = "sk-canary-abcdef0123456789ZYXWVU"
CANARY_NAME = "CANARY_PROVIDER_KEY"


def _local_eligible(**kwargs: Any) -> Any:
    """The local slot's descriptor: provider id ``echo``, trusted facts."""
    return descriptor_for("echo", **kwargs)


def _hosted_eligible(**kwargs: Any) -> Any:
    """The frontier slot's descriptor: provider id ``anthropic``, hosted."""
    return descriptor_for("anthropic", locality="hosted", **kwargs)


def _authorized(**kwargs: Any) -> PolicyContext:
    return PolicyContext(escalation_authorized=True, **kwargs)


def _router(
    gate: NegotiationGate | None,
    *,
    local: ModelProvider | None = None,
    frontier: ModelProvider | None = None,
) -> EscalatingModelRouter:
    return EscalatingModelRouter(
        local if local is not None else EchoProvider(),
        frontier,
        settings=ModelSettings(),
        negotiation=gate,
    )


def _request() -> CompletionRequest:
    return CompletionRequest(messages=(Message.user("diagnose this"),))


def _schema() -> dict[str, Any]:
    return {"type": "object", "properties": {"answer": {"type": "string"}}}


def _escalation_kwargs() -> dict[str, Any]:
    """Call kwargs that let the *base* policy permit escalation.

    The negotiation guards must be the thing refusing in the refusal
    tests, not the pre-existing permission-mode rule — so every
    escalation-path test runs under a mode and modality the base policy
    permits, and asserts the gate's refusal on top of it.
    """
    return {
        "modality": ComplexityModality.COMPLEX,
        "permission_mode": PermissionMode.AUTO,
    }


class _SilentProvider(ModelProvider):
    """A provider shaped like a real one that reports **no** usage at all.

    Echo computes synthetic counts, so it cannot model the provider this
    file needs: one that answers correctly and reports 0/0 — the shape
    :meth:`TurnUsage.from_response` maps to the explicit unknown.
    """

    @property
    def name(self) -> str:
        return "silent"

    @property
    def tier(self) -> ModelTier:
        return ModelTier.LOCAL

    @property
    def model(self) -> str:
        return "silent-1"

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        return CompletionResponse(
            text='{"answer": "ok"}', model=self.model, provider=self.name
        )

    async def healthcheck(self) -> bool:
        return True


# ---------------------------------------------------------------------------
# The compatibility adapter — §8.5 bullet 1 is a hard pin
# ---------------------------------------------------------------------------


class TestCompatibilityPin:
    async def test_unwired_router_serves_builtins_exactly_as_before(self) -> None:
        """No gate: same names resolve, same shapes accepted, same answers."""
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(None, frontier=frontier)

        assert router.negotiation is None

        response = await router.complete(_request())
        assert response.provider == "echo"
        assert response.text.startswith("[echo]")
        assert frontier.call_count == 0

        structured = await router.complete_structured_with_usage(
            _request(), _schema()
        )
        # Echo honours a schema by rendering its minimal instance — every
        # declared property filled, strings as the property's own name.
        assert structured.payload == {"answer": "answer"}

        # The escalation path itself is untouched: local fails, frontier
        # serves, exactly the pre-negotiation behaviour.
        failing = EchoProvider(fail_times=1)
        router = _router(None, local=failing, frontier=frontier)
        escalated = await router.complete(
            _request(), **_escalation_kwargs()
        )
        assert escalated.provider == "anthropic"
        assert frontier.call_count == 1

    async def test_wired_router_with_no_resolvable_sheet_passes_through(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The descriptorless default gate declines to gate — compat holds.

        Patched at the resolver so the pin stays true after Wave 5a lands
        a real discovery module.
        """
        monkeypatch.setattr("paa.models.negotiation._discover_entries", lambda: ())
        router = _router(NegotiationGate(), frontier=None)
        response = await router.complete(_request())
        assert response.provider == "echo"

    async def test_wired_router_serves_a_built_in_name_through_its_descriptor(
        self,
    ) -> None:
        """A gate with an enabled ``echo`` descriptor routes to ``echo``."""
        gate = NegotiationGate([_local_eligible()], context=PolicyContext())
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(gate, frontier=frontier)
        response = await router.complete(_request())
        assert response.provider == "echo"
        assert frontier.call_count == 0


# ---------------------------------------------------------------------------
# Capability refusals — §8.5 bullet 6, before any provider is contacted
# ---------------------------------------------------------------------------


class TestCapabilityRefusalsAtRoute:
    async def test_capability_mismatch_refuses_without_dropping_content(self) -> None:
        """No candidate proves structured output: refusal, zero provider calls."""
        gate = NegotiationGate(
            [_local_eligible(), _hosted_eligible()],  # neither proves the fact
            context=PolicyContext(),
        )
        local = EchoProvider()
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(gate, local=local, frontier=frontier)

        with pytest.raises(NegotiationRefusedError) as caught:
            await router.complete_structured_with_usage(_request(), _schema())

        error = caught.value
        assert error.refusal_code == CAPABILITY_UNSATISFIED
        assert "fact:structured_output" in error.details["unsatisfied"]
        assert local.call_count == 0
        assert frontier.call_count == 0

    async def test_a_declared_only_capability_is_refused_the_same_way(self) -> None:
        """The provenance rule at route level: declared never counts."""
        gate = NegotiationGate(
            [
                _local_eligible(
                    facts={"structured_output": True},
                    provenance={"structured_output": "declared"},
                )
            ],
            context=PolicyContext(),
        )
        local = EchoProvider()
        router = _router(gate, local=local)

        with pytest.raises(NegotiationRefusedError) as caught:
            await router.complete_structured_with_usage(_request(), _schema())

        assert caught.value.refusal_code == CAPABILITY_UNSATISFIED
        assert local.call_count == 0

    async def test_a_refusal_is_not_an_escalation_trigger(self) -> None:
        """A negotiation refusal must not read as ``ModelUnavailableError``.

        The router escalates on provider unavailability; a policy refusal
        is the *answer*, and wrapping it in the routable failure class
        would turn a refused request into a frontier call attempt.
        """
        gate = NegotiationGate(
            [_local_eligible()], context=PolicyContext()
        )
        router = _router(gate)
        with pytest.raises(NegotiationRefusedError) as caught:
            await router.complete_structured_with_usage(_request(), _schema())
        assert not isinstance(caught.value, ModelUnavailableError)


# ---------------------------------------------------------------------------
# The escalation guards — §8.5 bullet 5 and the same-requirements fallback
# ---------------------------------------------------------------------------


class TestEscalationGuards:
    async def test_unexpected_hosted_escalation_refuses_before_any_call(self) -> None:
        """Only hosted candidates can serve; the mandate is local-only.

        The refusal happens at the pre-route check — before the local
        attempt, before any network-shaped object is touched.
        """
        gate = NegotiationGate(
            [
                _local_eligible(),  # cannot prove structured output
                _hosted_eligible(
                    facts={"structured_output": True},
                    provenance={"structured_output": "statically-verified"},
                ),
            ],
            context=PolicyContext(escalation_authorized=False),
        )
        local = EchoProvider()
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(gate, local=local, frontier=frontier)

        with pytest.raises(NegotiationRefusedError) as caught:
            await router.complete_structured_with_usage(_request(), _schema())

        assert caught.value.refusal_code == ESCALATION_UNAUTHORIZED
        assert local.call_count == 0
        assert frontier.call_count == 0

    async def test_a_failed_local_with_unauthorised_egress_refuses(
        self,
    ) -> None:
        """Local served the check, failed the call — escalation still refuses.

        And the refusal fires *before the audit write*: no
        ``MODEL_ESCALATED``-shaped warning exists for a crossing that
        never happened.
        """
        gate = NegotiationGate(
            [_local_eligible(), _hosted_eligible()],
            context=PolicyContext(escalation_authorized=False),
        )
        local = EchoProvider(fail_times=1)
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(gate, local=local, frontier=frontier)

        with structlog.testing.capture_logs() as logs, pytest.raises(
            NegotiationRefusedError
        ) as caught:
            await router.complete(_request(), **_escalation_kwargs())

        assert caught.value.refusal_code == ESCALATION_UNAUTHORIZED
        assert local.call_count == 1
        assert frontier.call_count == 0
        assert not any(event.get("event") == "model.escalation_unlogged" for event in logs)

    async def test_fallback_to_a_candidate_missing_a_requirement_refuses(
        self,
    ) -> None:
        """§8.3 bullet 3: no weaker fallback — the refusal stands."""
        gate = NegotiationGate(
            [
                _local_eligible(
                    facts={"structured_output": True},
                    provenance={"structured_output": "statically-verified"},
                ),
                _hosted_eligible(),  # the frontier cannot prove the fact
            ],
            context=_authorized(),
        )
        local = EchoProvider(fail_times=1)
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(gate, local=local, frontier=frontier)

        with pytest.raises(NegotiationRefusedError) as caught:
            await router.complete_structured_with_usage(
                _request(), _schema(), **_escalation_kwargs()
            )

        assert caught.value.refusal_code == CAPABILITY_UNSATISFIED
        assert "fact:structured_output" in caught.value.details["unsatisfied"]
        assert frontier.call_count == 0

    async def test_fallback_to_an_unlisted_target_refuses(self) -> None:
        """A frontier with no enabled descriptor cannot be verified — refused."""
        gate = NegotiationGate(
            [_local_eligible()],  # no ``anthropic`` descriptor presented
            context=_authorized(),
        )
        local = EchoProvider(fail_times=1)
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(gate, local=local, frontier=frontier)

        with pytest.raises(NegotiationRefusedError) as caught:
            await router.complete(_request(), **_escalation_kwargs())

        assert caught.value.refusal_code == NO_ELIGIBLE_PROVIDER
        assert frontier.call_count == 0

    async def test_an_authorized_eligible_escalation_still_serves(self) -> None:
        """Negotiation must not over-refuse: the legitimate path flows."""
        gate = NegotiationGate(
            [
                _local_eligible(
                    facts={"structured_output": True},
                    provenance={"structured_output": "statically-verified"},
                ),
                _hosted_eligible(
                    facts={"structured_output": True},
                    provenance={"structured_output": "statically-verified"},
                ),
            ],
            context=_authorized(),
        )
        local = EchoProvider(fail_times=1)
        frontier = EchoProvider(name="anthropic", tier=ModelTier.FRONTIER)
        router = _router(gate, local=local, frontier=frontier)

        escalated = await router.complete_structured_with_usage(
            _request(), _schema(), **_escalation_kwargs()
        )
        assert isinstance(escalated, StructuredTurn)
        assert local.call_count == 1
        assert frontier.call_count == 1


# ---------------------------------------------------------------------------
# The credential canary — §8.4 / §8.5 bullet 7
# ---------------------------------------------------------------------------


class TestCredentialCanary:
    async def test_the_canary_never_surfaces_on_a_real_invocation_path(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The value rides a REAL provider through negotiate+route, and stays put.

        The router's frontier slot is a provider built the way production
        builds one — :class:`~paa.models.anthropic_provider.AnthropicProvider`
        via :func:`paa.models.registry.build_provider` with
        ``api_key_env=ACME_CANARY_KEY``, the canary parked in the ambient
        environment. A fake httpx transport (no network) serves the call, so
        the value legitimately lives in provider memory and in the request
        headers the provider writes — a real invocation path through
        negotiate → route → escalate → complete — and the assertion is
        that no log record, no decision payload and no error rendering
        carries it.
        """
        from paa.models.anthropic_provider import AnthropicProvider
        from paa.models.registry import build_provider

        from .conftest import RequestRecorder, mock_client

        monkeypatch.setenv(CANARY_NAME, CANARY)
        recorder = RequestRecorder(
            lambda request: httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": "ok"}],
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                },
            )
        )
        provider = build_provider(
            "anthropic",
            settings=ModelSettings(),
            api_key_env=CANARY_NAME,
            client=mock_client(recorder),
        )
        assert isinstance(provider, AnthropicProvider)
        # The provider really holds the canary — the value is where it
        # belongs (provider memory); every emitted surface is what must be
        # clean.
        assert provider.has_credentials is True

        gate = NegotiationGate(
            [_hosted_eligible(credentials=(CANARY_NAME,))],
            context=_authorized(),
        )
        router = EscalatingModelRouter(
            EchoProvider(fail_times=1),
            provider,
            settings=ModelSettings(),
            negotiation=gate,
        )

        with structlog.testing.capture_logs() as logs:
            response = await router.complete(
                _request(), **_escalation_kwargs()
            )
            assert response.text == "ok"
            assert recorder.header("x-api-key") == CANARY  # it really flew

        rendered_logs = repr(logs)
        assert CANARY not in rendered_logs
        assert_no_key_leak(rendered_logs, key=CANARY)

    async def test_the_canary_value_never_reaches_any_emitted_record(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A secret parked in the ambient environment never leaks.

        The value is set so it *is* ambient for the process; negotiation's
        inputs are descriptors and a typed request, so the only honest way
        the value could surface is through a path this suite forbids. The
        descriptor carries the secret's NAME, and the name is a name — the
        assertion is about the value.
        """
        monkeypatch.setenv(CANARY_NAME, CANARY)
        gate = NegotiationGate(
            [
                _local_eligible(credentials=(CANARY_NAME,)),
                _hosted_eligible(credentials=(CANARY_NAME,)),
            ],
            context=PolicyContext(),
        )
        router = _router(gate)

        with structlog.testing.capture_logs() as logs:
            response = await router.complete(_request())
            assert response.provider == "echo"

        rendered_logs = repr(logs)
        assert CANARY not in rendered_logs
        assert_no_key_leak(rendered_logs, key=CANARY)

        # And the refusal path: build a gate that must refuse and check
        # the raised error's every rendering.
        refusing = NegotiationGate(
            [_local_eligible(credentials=(CANARY_NAME,))],
            context=PolicyContext(),
        )
        router = _router(refusing)
        with pytest.raises(NegotiationRefusedError) as caught:
            await router.complete_structured_with_usage(_request(), _schema())
        error = caught.value
        blobs = [str(error), error.message, repr(error.details), error.to_payload().__str__()]
        assert_no_key_leak(*blobs, key=CANARY)
        for blob in blobs:
            assert CANARY not in blob

    async def test_the_decision_record_carries_no_credential_field(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The negotiated log line is closed-keyed and value-free by shape."""
        monkeypatch.setenv(CANARY_NAME, CANARY)
        gate = NegotiationGate(
            [_local_eligible(credentials=(CANARY_NAME,))],
            context=PolicyContext(),
        )
        router = _router(gate)
        with structlog.testing.capture_logs() as logs:
            await router.complete(_request())

        negotiated = [event for event in logs if event.get("event") == "model.negotiated"]
        assert len(negotiated) == 1
        record = negotiated[0]
        # ``log_level`` is the capture harness's own key; the rest is
        # exactly the decision record's closed payload.
        assert set(record) == {
            "event",
            "log_level",
            "provider_id",
            "model_id",
            "selected_facts",
            "locality",
            "usage_fidelity",
            "fallback_reason",
            "candidates_presented",
            "eligible_count",
            "outcome",
        }
        assert record["provider_id"] == "echo"
        assert record["locality"] == "local"
        assert CANARY not in repr(record)


# ---------------------------------------------------------------------------
# Usage honesty at the router — §8.3 bullet 6 / §8.5 bullet 8
# ---------------------------------------------------------------------------


class TestUsageHonestyAtRouter:
    async def test_unreported_usage_stays_an_unknown_end_to_end(self) -> None:
        """A 0/0 provider surfaces ``None`` usage; counters do not invent zeros."""
        router = _router(None, local=_SilentProvider())
        turn = await router.complete_structured_with_usage(_request(), _schema())

        assert isinstance(turn, StructuredTurn)
        assert turn.usage is None
        counters = router.token_usage()["local:silent"]
        assert counters["prompt_tokens"] == 0
        assert counters["completion_tokens"] == 0

        with structlog.testing.capture_logs() as logs:
            await router.complete(_request())
        # No log line claims tokens were spent: the only usage-shaped
        # fields are the aggregate counters, which stayed at zero because
        # nothing was *reported* — an under-count, never a logged fact.
        assert not any(
            "prompt_tokens" in event and event.get("prompt_tokens")
            for event in logs
        )

    async def test_the_negotiated_record_labels_untrusted_usage(self) -> None:
        """The record's usage fidelity follows the descriptor's provenance."""
        gate = NegotiationGate([_local_eligible()], context=PolicyContext())
        router = _router(gate)
        with structlog.testing.capture_logs() as logs:
            await router.complete(_request())
        negotiated = [event for event in logs if event.get("event") == "model.negotiated"]
        assert negotiated[0]["usage_fidelity"] == "none"


# ---------------------------------------------------------------------------
# Determinism at the router boundary
# ---------------------------------------------------------------------------


class TestNegotiatedLogDeterminism:
    async def test_the_record_is_identical_across_repeated_calls(self) -> None:
        """Same request, same candidates → byte-identical decision record."""
        gate = NegotiationGate(
            [_local_eligible(), _hosted_eligible()],
            context=PolicyContext(),
        )
        router = _router(gate)
        records = []
        for _ in range(2):
            with structlog.testing.capture_logs() as logs:
                await router.complete(_request())
            records.append(
                next(e for e in logs if e.get("event") == "model.negotiated")
            )
        assert records[0] == records[1]

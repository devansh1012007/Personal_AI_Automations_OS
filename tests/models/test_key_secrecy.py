"""No API key ever reaches a log line, a ledger payload, or a router error.

The escalation boundary is the privacy promise, and a credential that
crosses it is not a near miss: it is a copy of the key in the ledger, in the
log aggregator, and in whatever the operator pastes into a bug report.

**What is claimed, exactly.** No API key reaches:

* a **log line** — every captured structlog record;
* a **ledger payload** — the ``MODEL_ESCALATED`` event's payload, which the
  ledger stores verbatim and forever;
* an **error the router raises** — its message, its details, its exception
  **chain** (``__cause__`` and ``__context__``) and the **rendered
  traceback**.

The third one is the one this file was rewritten for. The wave-2 version of
this file claimed that no key "ever reaches ... an exception" while its
assertion looked only at ``str(error)`` and ``error.details``: the router
raised ``... from exc``, so the provider's own unscrubbed exception was the
error's ``__cause__`` and the key was in the rendered traceback — the surface
an operator actually pastes into a bug report. The claim is now the one the
assertion can see, and the assertion sees the chain and the traceback.

**What is not claimed.** A *provider's* exception is the provider's to
scrub, and the router does not vouch for it: the router never attaches it to
an error of its own, so it cannot ride along on one, but a provider that
raises an error carrying its own key still has that key in that error. What
the router guarantees is about the errors **it** raises, and about every
copy it makes of a provider's diagnosis: those are scrubbed, at any depth,
before they are attached or recorded.

**The leak this file was born to close** was on the **escalation** path: it
copied ``str(error)`` into the ``MODEL_ESCALATED`` ledger payload and into
the ``model.escalated`` log line with no scrub at all — and ``str(error)``
renders the exception's ``details``, which for a schema failure include the
model's *own output*, because ``validate_against_schema`` quotes the
offending instance into its message. A provider that echoed a credential back
put it straight into ``schema_errors``. The chain was the *second* leak, and
the quieter one: it was not in the message and not in the details, so an
assertion that looked at those two could not see it.

Every assertion here goes through the house helper
``assert_no_key_leak`` — there is one, and a fourth copy of it would be a
fourth thing to keep in step.
"""

from __future__ import annotations

import json
import traceback
import uuid
from typing import Any

import pytest
import structlog.testing

from paa.config import ModelSettings
from paa.core.types import ComplexityModality, EventType, PermissionMode
from paa.ledger.store import LedgerStore
from paa.models.base import (
    CompletionRequest,
    CompletionResponse,
    Message,
    ModelProvider,
    ModelTier,
    ModelUnavailableError,
    StructuredOutputError,
    redact,
)
from paa.models.echo_provider import EchoProvider
from paa.models.router import EscalatingModelRouter

from .conftest import FAKE_KEY, assert_no_key_leak

#: A schema the model's output cannot satisfy when it carries the key: the
#: ``enum`` check is what quotes the offending instance into the error.
_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"token": {"type": "string", "enum": ["ok"]}},
    "required": ["token"],
}

#: The model's own output, carrying the credential.
_MODEL_OUTPUT = json.dumps({"token": FAKE_KEY})


def _request() -> CompletionRequest:
    return CompletionRequest(messages=(Message.user("give me the token"),))


class _FixedTextProvider(ModelProvider):
    """Answers with one fixed string — the model's own output, verbatim.

    The point of driving the *real* ``complete_structured`` is that the
    error message is then built by ``validate_against_schema`` out of the
    model's own output, which is how a credential reaches ``schema_errors``
    in production. A hand-written ``StructuredOutputError`` would exercise
    the exception's constructor and not the path that fills it.
    """

    def __init__(
        self,
        text: str,
        *,
        name: str = "local",
        tier: ModelTier = ModelTier.LOCAL,
    ) -> None:
        # ``max_retries=0``: one attempt, so the failure is the schema
        # failure and not a repair attempt's.
        super().__init__(max_retries=0)
        self._text = text
        self._name = name
        self._tier = tier
        self.calls = 0

    @property
    def name(self) -> str:
        return self._name

    @property
    def tier(self) -> ModelTier:
        return self._tier

    @property
    def model(self) -> str:
        return "fixed-text"

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.calls += 1
        return CompletionResponse(
            text=self._text,
            model=self.model,
            provider=self.name,
            finish_reason="stop",
        )

    async def healthcheck(self) -> bool:
        return True


class _UnscrubbedDetailProvider(ModelProvider):
    """Fails the way a provider that forgot to scrub its own detail does.

    :class:`~paa.models.base.ModelUnavailableError` redacts the *message* it
    is given and carries its ``**details`` verbatim, so a provider that
    puts a credential in a detail leaves it in ``str(error)``. The HTTP
    provider scrubs its own body excerpt; the router must not *depend* on
    every provider doing so, because the local-only path does not.

    The exception it raised is **kept** (:attr:`raised`), so a test can ask
    the sharpest question there is: is the provider's own exception attached
    to the error the router raised? "Is the key in it" is the question the
    wave-2 assertion asked; "is it attached at all" is the one that cannot
    be answered by a pattern the router happens to know.
    """

    def __init__(self) -> None:
        self.raised: Exception | None = None

    @property
    def name(self) -> str:
        return "local"

    @property
    def tier(self) -> ModelTier:
        return ModelTier.LOCAL

    @property
    def model(self) -> str:
        return "unscrubbed"

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        error = ModelUnavailableError(
            "model endpoint returned HTTP 401",
            provider=self.name,
            status_code=401,
            body_excerpt=f"invalid api key: {FAKE_KEY}",
        )
        self.raised = error
        raise error

    async def healthcheck(self) -> bool:
        return False


def _router(
    local: ModelProvider,
    *,
    frontier: ModelProvider | None = None,
    ledger: LedgerStore | None = None,
) -> EscalatingModelRouter:
    return EscalatingModelRouter(
        local, frontier, settings=ModelSettings(), ledger_store=ledger
    )


# -- the exception itself ----------------------------------------------------


async def test_the_schema_failure_carries_no_key() -> None:
    """The exception's own text and details are clean.

    ``PaaError.__str__`` renders every detail verbatim, and ``to_payload``
    merges them into the ledger payload, so a key in ``details`` is a key in
    every message and every record the exception touches.
    """
    provider = _FixedTextProvider(_MODEL_OUTPUT)

    with pytest.raises(StructuredOutputError) as excinfo:
        await provider.complete_structured(_request(), _SCHEMA)

    error = excinfo.value
    assert_no_key_leak(str(error), error.details, error.schema_errors)
    # Scrubbed, not dropped: the operator still needs the diagnosis.
    assert error.schema_errors == ["$.token: '***REDACTED***' is not one of ['ok']"]


# -- the escalation path -----------------------------------------------------


async def test_the_escalation_payload_carries_no_key(ledger: LedgerStore) -> None:
    """The ``MODEL_ESCALATED`` payload is clean.

    This is the record that says reasoning material left the machine, and it
    is the record that is kept forever. A credential in it is a credential
    in the ledger.
    """
    local = _FixedTextProvider(_MODEL_OUTPUT)
    frontier = EchoProvider(name="frontier-echo", tier=ModelTier.FRONTIER)
    router = _router(local, frontier=frontier, ledger=ledger)
    correlation_id = uuid.uuid4()

    await router.complete_structured(
        _request(),
        _SCHEMA,
        modality=ComplexityModality.COMPLEX,
        permission_mode=PermissionMode.ASK,
        correlation_id=correlation_id,
    )

    events = await ledger.read_correlation(correlation_id)
    escalations = [e for e in events if e.event_type is EventType.MODEL_ESCALATED]
    assert len(escalations) == 1
    payload = escalations[0].payload
    assert_no_key_leak(payload, payload.get("local_error"))
    # The diagnosis survives the scrub — a payload that says nothing is not
    # an audit record.
    assert "REDACTED" in str(payload["local_error"])


async def test_no_log_line_carries_no_key(ledger: LedgerStore) -> None:
    """Every captured log line is clean.

    The escalation log line carries the payload, so the payload's scrub is
    the log line's scrub — but the assertion is made on the *logs*, because
    the logs are what an operator pastes into a bug report.
    """
    local = _FixedTextProvider(_MODEL_OUTPUT)
    frontier = EchoProvider(name="frontier-echo", tier=ModelTier.FRONTIER)
    router = _router(local, frontier=frontier, ledger=ledger)

    with structlog.testing.capture_logs() as logs:
        await router.complete_structured(
            _request(),
            _SCHEMA,
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.ASK,
            correlation_id=uuid.uuid4(),
        )

    escalated = [entry for entry in logs if entry.get("event") == "model.escalated"]
    assert len(escalated) == 1
    for entry in logs:
        assert_no_key_leak(entry)


async def test_the_escalation_payload_scrubs_the_provider_details(
    ledger: LedgerStore,
) -> None:
    """A detail the provider did not scrub is scrubbed on the way in.

    The escalation path copies the provider's diagnosis — its message *and*
    its details — into the payload. The local-only path scrubs what it
    copies; this path did not, so a provider that left a credential in a
    detail put it in the ledger.
    """
    local = _UnscrubbedDetailProvider()
    frontier = EchoProvider(name="frontier-echo", tier=ModelTier.FRONTIER)
    router = _router(local, frontier=frontier, ledger=ledger)
    correlation_id = uuid.uuid4()

    await router.complete(
        _request(),
        modality=ComplexityModality.COMPLEX,
        permission_mode=PermissionMode.ASK,
        correlation_id=correlation_id,
    )

    events = await ledger.read_correlation(correlation_id)
    escalations = [e for e in events if e.event_type is EventType.MODEL_ESCALATED]
    assert len(escalations) == 1
    payload = escalations[0].payload
    assert_no_key_leak(payload, payload.get("local_error"))
    assert "REDACTED" in str(payload["local_error"])


async def test_the_local_only_path_still_carries_no_key() -> None:
    """The path that already scrubbed must keep scrubbing — chain included.

    A guard, not a claim about the fix: the local-only path attaches the
    provider's details as ``underlying_*`` and scrubs them. The escalation
    path now does the same, and this test is what says the two agree.

    The **chain** is part of the claim, and it is the half the wave-2
    assertion could not see. The provider's own exception is the one object
    in this story that can hold a credential the router does not recognise:
    the router scrubs the *copy* of the diagnosis it attaches, but a chained
    exception is not a copy — it is the provider's object, and
    ``traceback.format_exception`` renders it. So the router's error carries
    the diagnosis as data and carries **no exception at all**.
    """
    local = _UnscrubbedDetailProvider()
    router = _router(local)

    with pytest.raises(ModelUnavailableError) as excinfo:
        await router.complete(
            _request(),
            modality=ComplexityModality.STANDARD,
            permission_mode=PermissionMode.ASK,
        )

    error = excinfo.value
    assert_no_key_leak(str(error), error.details)
    assert error.details["underlying_body_excerpt"] == "invalid api key: ***REDACTED***"
    # The provider's exception is **not attached**: not as the cause, not as
    # the context. This is the assertion the wave-2 version of this file
    # could not make — it looked at the message and the details, and the
    # provider's exception was in neither.
    assert error.__cause__ is None
    assert error.__context__ is None
    assert local.raised is not None
    assert error.__cause__ is not local.raised
    assert error.__context__ is not local.raised
    # And the rendered traceback — the text an operator pastes into a bug
    # report — is clean.
    assert_no_key_leak("".join(traceback.format_exception(error)))


async def test_the_no_frontier_path_carries_no_key_either() -> None:
    """The second path that used to chain the provider's exception.

    ``_route`` raised ``... from local_error`` when escalation was permitted
    and no frontier was wired — the same leak, on the path where the
    provider's failure is the very reason the frontier was needed. The
    diagnosis is not lost by dropping the chain: it is in the details,
    scrubbed, where it is safe.
    """
    local = _UnscrubbedDetailProvider()
    router = _router(local)  # no frontier: escalation is permitted, nothing can serve it

    with pytest.raises(ModelUnavailableError) as excinfo:
        await router.complete(
            _request(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.ASK,
        )

    error = excinfo.value
    assert_no_key_leak(str(error), error.details)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert local.raised is not None
    assert error.__cause__ is not local.raised
    assert error.__context__ is not local.raised
    assert_no_key_leak("".join(traceback.format_exception(error)))
    # The diagnosis survives the scrub, as data rather than as a chain.
    assert error.details["underlying_body_excerpt"] == "invalid api key: ***REDACTED***"


# -- the generic redactor's key-named shapes ---------------------------------


#: A credential that does not also match the ``sk-``/``Bearer`` shapes. The
#: generic patterns are the only defence against it — the caller's own
#: ``secrets=`` pass cannot catch a key it was never handed, which is exactly
#: what a provider echoing request material back produces.
_BARE_SECRET = "a1b2c3d4e5f6g7h8"


@pytest.mark.parametrize(
    "text",
    [
        # The kwarg and header forms — the shapes the pattern always caught,
        # pinned so the JSON tolerance below cannot cost them.
        f"api_key: {_BARE_SECRET}",
        f"x-api-key: {_BARE_SECRET}",
        f"x_api_key={_BARE_SECRET}",
        f"authorization: {_BARE_SECRET}",
        # The JSON form — the canonical shape of a provider error body. The
        # closing quote sits between the key word and the separator, and the
        # old ``\b...\b\s*[:=]`` shape required the separator directly after
        # the word: the secret landed verbatim in ``str(error)`` and the
        # ledger payload.
        f'"api_key": "{_BARE_SECRET}"',
        f'"x-api-key": "{_BARE_SECRET}"',
        f'"authorization": "{_BARE_SECRET}"',
        f'"api_key" : "{_BARE_SECRET}"',
        # The prose form upstream services phrase it in — a space inside the
        # key name, which ``api[_-]?key`` could not cross.
        f"Invalid API key: {_BARE_SECRET}",
        f"invalid api key: {_BARE_SECRET}",
    ],
)
def test_key_named_credentials_are_redacted_in_every_shape(text: str) -> None:
    """``api_key``/``x-api-key``/``authorization`` values never survive ``redact``.

    ``redact`` is the load-bearing boundary applied unconditionally by
    ``ModelUnavailableError`` and ``StructuredOutputError`` to material built
    out of the provider's own output — and provider error bodies are
    routinely JSON, so the quoted form is not an exotic spelling, it is the
    common one.
    """
    redacted = redact(text)
    assert _BARE_SECRET not in redacted
    assert "***REDACTED***" in redacted


@pytest.mark.parametrize(
    "text",
    [
        # A setting's *name* names where a secret lives; it is not one.
        "PAA_MODELS__ESCALATION_API_KEY_ENV=ANTHROPIC_API_KEY",
        "s3_secret_key_env=PAA_S3_SECRET_KEY",
        # The word without a separator is prose, not an assignment.
        "the api keys are listed below",
        "rotate your api key tonight",
    ],
)
def test_the_redactor_does_not_eat_names_or_prose(text: str) -> None:
    """Over-reach would corrupt the very diagnosis the redactor exists to keep.

    A redactor that replaced a configuration *name* (or an arbitrary sentence
    containing the words) would make the scrubbed error unreadable, and an
    unreadable error is a diagnosis lost — the same failure as leaking, seen
    from the operator's side.
    """
    assert redact(text) == text


async def test_a_provider_error_echoing_a_json_key_is_scrubbed() -> None:
    """End to end: the canonical leak shape through the exception boundary.

    A provider answers with a JSON error body quoting ``"api_key": "…"``.
    The body excerpt lands in the raised error's details — and the quoted
    form is what the old pattern walked past.
    """

    class _JsonEchoProvider(ModelProvider):
        name = "json-echo"
        tier = ModelTier.FRONTIER
        model = "json-echo-1"

        async def complete(self, request: CompletionRequest) -> CompletionResponse:
            raise ModelUnavailableError(
                'denied: {"api_key": "' + _BARE_SECRET + '" is invalid}',
                provider=self.name,
            )

        async def healthcheck(self) -> bool:
            return False

    local = _JsonEchoProvider()
    router = _router(local)  # no frontier: the local failure is raised as-is

    with pytest.raises(ModelUnavailableError) as excinfo:
        await router.complete(
            _request(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.ASK,
        )

    assert_no_key_leak(str(excinfo.value), excinfo.value.details)


def test_the_bearer_fragment_follows_the_key_parameter() -> None:
    """``assert_no_key_leak`` derives ``Bearer <prefix>`` from ``key``.

    The helper hardcoded ``"Bearer sk-test"`` — byte-identical only for the
    default ``FAKE_KEY``. A caller passing ``key=<custom>`` got a no-op
    bearer check against a credential it never sent, while its own
    credential's bearer form slipped through unasserted. (row 646)
    """
    custom = "sk-CUSTOM0123456789"

    # The custom key's own bearer fragment is a leak, and is caught.
    with pytest.raises(AssertionError, match="bearer credential leaked"):
        assert_no_key_leak(f"Bearer {custom[:7]}", key=custom)

    # The default key's bearer fragment was never sent — not a leak here.
    assert_no_key_leak("Bearer sk-test", key=custom)

    # The custom key itself is still checked, in any shape.
    with pytest.raises(AssertionError, match="API key leaked"):
        assert_no_key_leak(f"Bearer {custom}", key=custom)

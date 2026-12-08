"""The model layer's validator honours the boolean half of JSON Schema.

WS-H6 (audit, ``src/paa/models/base.py:694``): the model-layer validator
read every schema node through a ``isinstance(..., dict)`` guard, and a
boolean schema is not a dict — ``isinstance(False, dict)`` is ``False`` — so
the guard swallowed it and returned "no errors". The constraint did not
loosen; it *vanished*:

* ``items: false`` — the array validated as though it had no item
  constraints at all, so ``[anything]`` passed a schema written to forbid
  every item;
* ``anyOf: [false]`` (and ``oneOf``/``allOf``) — the boolean branch was
  filtered out of the combinator, so a schema that permits nothing
  validated everything;
* a ``false`` property schema — ``properties: {"a": false}`` accepted any
  value for ``a``;
* ``additionalProperties: false`` without ``properties`` — the ``and
  properties`` guard read an empty mapping as "nothing to protect", so any
  object passed a schema under which only ``{}`` is valid;
* ``prefixItems`` and ``additionalItems`` — never read at all, so a tuple
  validation and its "nothing beyond these" cap were silently dropped.

The two sibling validators (:mod:`paa.validation.schema_validator` and
:mod:`paa.skills.contracts`) had the same hole and were fixed for it; this
file pins the fix in the third one, and pins that the three still agree.

The second half of each test is the **round trip**. The echo provider
answers a structured call with ``minimal_instance_for_schema``, and the
answer is then judged by ``validate_against_schema`` — so a fix on one side
only would move the failure to the other: fixing the validator alone makes
the builder emit ``{"a": {}}`` for ``properties: {"a": false}``, and fixing
the builder alone would leave the validator accepting what the schema
forbids. The round-trip test holds the two together.

FX-14 re-verification adds two pins of its own. The first is **verdict
agreement with the runtime gate**: the same ``(instance, schema)`` pair run
through this module's :func:`validate_against_schema` *and* through
:mod:`paa.validation.schema_validator` (the runtime's output gate) must get
the same accept/reject answer — the gate used to reject the boolean schemas
the model layer accepted, which is how the silent drop was found. The second
is the **empty branch list**: ``anyOf: []`` permits nothing, exactly like
``anyOf: [false]``, and the validator used to read it as the one schema that
permitted everything.
"""

from __future__ import annotations

from typing import Any

import pytest

from paa.models.base import (
    CompletionRequest,
    Message,
    StructuredOutputError,
    minimal_instance_for_schema,
    validate_against_schema,
)
from paa.models.echo_provider import EchoProvider
from paa.models.openai_compatible_provider import OpenAICompatibleProvider

from .conftest import FAKE_KEY, RequestRecorder, mock_client, openai_chat_response

_REQUEST = CompletionRequest(messages=(Message.user("hello"),))


# ---------------------------------------------------------------------------
# ``false`` forbids, wherever it sits
# ---------------------------------------------------------------------------


def test_items_false_rejects_every_item_it_covers() -> None:
    """``items: false`` is the schema for "this array must be empty".

    Before the fix the item-schema guard asked "is it a mapping?", a boolean
    is not a mapping, and ``[1, 2]`` passed a schema that forbids every item.
    """
    schema: dict[str, Any] = {"type": "array", "items": False}

    assert validate_against_schema([1, 2], schema) == [
        "$[0]: schema forbids any value here",
        "$[1]: schema forbids any value here",
    ]
    assert validate_against_schema([], schema) == []


def test_a_false_property_schema_rejects_the_value() -> None:
    """``properties: {"a": false}`` is how a contract says "a must not appear".

    A value that *does* appear must be refused — not accepted because the
    property's schema is not a dict.
    """
    schema: dict[str, Any] = {"type": "object", "properties": {"a": False}}

    assert validate_against_schema({"a": 1}, schema) == ["$.a: schema forbids any value here"]
    assert validate_against_schema({}, schema) == []


def test_anyof_with_a_false_branch_rejects_everything() -> None:
    """A boolean branch is a branch, and it counts in the combinator.

    ``anyOf: [false]`` permits nothing, so the validator must answer with
    "matched none of the 1 anyOf branches" — not with silence, which is what
    filtering the branch out of the list produced.
    """
    assert validate_against_schema("x", {"anyOf": [False]}) == [
        "$: matched none of the 1 anyOf branches"
    ]


def test_allof_and_oneof_count_boolean_branches() -> None:
    """``allOf: [false]`` fails always; ``oneOf`` counts a ``false`` as no match.

    The three combinators share one branch loop; dropping the boolean
    branches from it made ``allOf: [false]`` vacuously satisfied and let
    ``oneOf`` under-count its matches.
    """
    assert validate_against_schema("x", {"allOf": [False]}) == ["$: schema forbids any value here"]
    assert validate_against_schema(1, {"oneOf": [{"type": "string"}, False]}) == [
        "$: matched 0 oneOf branches, expected exactly 1"
    ]


def test_additional_properties_false_without_properties_forbids_every_key() -> None:
    """``additionalProperties: false`` with no ``properties`` means "empty object".

    The old guard was ``... is False and properties`` — an empty mapping on
    the right made the whole check a no-op, so ``{"a": 1}`` passed a schema
    under which only ``{}`` is valid. With no declared properties, every key
    is an additional one.
    """
    schema: dict[str, Any] = {"type": "object", "additionalProperties": False}

    assert validate_against_schema({"a": 1}, schema) == ["$: unexpected property 'a'"]
    assert validate_against_schema({}, schema) == []
    # With declared properties, only the undeclared keys are additional —
    # this half was already enforced and must not move.
    declared: dict[str, Any] = {
        "type": "object",
        "properties": {"a": {"type": "string"}},
        "additionalProperties": False,
    }
    assert validate_against_schema({"b": 1}, declared) == ["$: unexpected property 'b'"]
    assert validate_against_schema({"a": "x"}, declared) == []


def test_prefix_items_are_applied_positionally() -> None:
    """``prefixItems`` names the first items by position.

    The keyword was accepted by the shared shape table and read by neither
    half of the model layer, so a tuple validation vanished whole.
    """
    schema: dict[str, Any] = {"type": "array", "prefixItems": [{"type": "integer"}]}

    assert validate_against_schema(["x"], schema) == ["$[0]: expected type integer, got str"]
    assert validate_against_schema([1], schema) == []


def test_additional_items_false_forbids_items_beyond_the_prefix() -> None:
    """``additionalItems`` is the array-side sibling of ``additionalProperties``.

    It constrains the items the schema does not name positionally: those at
    or beyond ``prefixItems``. ``false`` forbids them, the way
    ``additionalProperties: false`` forbids undeclared keys.
    """
    schema: dict[str, Any] = {
        "type": "array",
        "prefixItems": [{"type": "integer"}],
        "additionalItems": False,
    }

    assert validate_against_schema([1, 2], schema) == ["$[1]: schema forbids any value here"]
    assert validate_against_schema([1], schema) == []
    assert validate_against_schema([], schema) == []


def test_additional_items_false_alone_forbids_every_item() -> None:
    """With no positional prefix, every item is an additional one.

    The dual of ``additionalProperties: false`` with no ``properties``: the
    only array that satisfies it is the empty one.
    """
    schema: dict[str, Any] = {"type": "array", "additionalItems": False}

    assert validate_against_schema([1], schema) == ["$[0]: schema forbids any value here"]
    assert validate_against_schema([], schema) == []


def test_all_three_validators_agree_that_items_false_rejects() -> None:
    """One question, three validators, one verdict — the no-drift rule.

    The shared table already accepted ``items: false`` everywhere, and the
    two sibling validators enforced it; the model layer was the one that
    dropped it. This pins the agreement so the next keyword cannot reopen
    the gap in only one of the three.
    """
    from paa.skills.contracts import schema_errors
    from paa.validation.schema_validator import validate_instance

    schema: dict[str, Any] = {"type": "array", "items": False}

    assert [str(e) for e in validate_instance([1], schema)]
    assert schema_errors([1], schema)
    assert validate_against_schema([1], schema)


# ---------------------------------------------------------------------------
# ``true`` accepts — the fix must not make it strict
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("instance", "schema"),
    [
        ([1, "x"], {"type": "array", "items": True}),
        ({"a": 1}, {"type": "object", "properties": {"a": True}}),
        ("x", {"anyOf": [True]}),
        ("x", {"anyOf": [False, {"type": "string"}]}),
        ([{"b": "c"}], {"type": "array", "prefixItems": [True]}),
    ],
    ids=["items-true", "property-true", "anyof-true", "anyof-false-then-string", "prefix-true"],
)
def test_a_true_schema_accepts_every_value_it_governs(
    instance: Any, schema: dict[str, Any]
) -> None:
    """``true`` accepts every value, at every depth it can appear.

    The other half of honouring the boolean schemas: a fix that read ``true``
    as a constraint would be a new bug, not a fixed one.
    """
    assert validate_against_schema(instance, schema) == []


def test_additional_items_is_inert_where_items_already_governs() -> None:
    """Draft-07's own rule: ``additionalItems`` adds nothing beside a single ``items``.

    A single-schema ``items`` already accounts for every item, so there is
    nothing "additional" left to constrain — and inventing a stricter reading
    is the guessing this validator refuses to do.
    """
    schema: dict[str, Any] = {
        "type": "array",
        "items": {"type": "string"},
        "additionalItems": False,
    }

    assert validate_against_schema(["a", "b"], schema) == []


def test_additional_items_with_an_unusable_value_is_ignored_not_guessed() -> None:
    """The keyword is outside the shared table, so a junk value is inert.

    ``additionalItems`` carries no entry in
    :data:`paa.core.json_schema.KEYWORD_SPECS`, which means no shape check
    declares what its value must be. A value that is neither a schema nor a
    boolean is ignored — the module's rule for a keyword whose value it
    cannot read — never guessed at.
    """
    schema: dict[str, Any] = {"type": "array", "additionalItems": "not-a-schema"}

    assert validate_against_schema([1], schema) == []


# ---------------------------------------------------------------------------
# The round trip: builder and validator move together
# ---------------------------------------------------------------------------

#: Schemas that are satisfiable and carry a boolean schema or a positional
#: constraint. For every one of them, the value the echo provider would
#: answer with — ``minimal_instance_for_schema`` — must itself pass
#: ``validate_against_schema``. A fix on one side only breaks this: the
#: validator alone would reject the builder's ``{"a": {}}`` for a ``false``
#: property, and the builder alone would feed an enforcing validator a value
#: it forbids.
ROUND_TRIP_SCHEMAS: tuple[dict[str, Any], ...] = (
    {"type": "object", "properties": {"tags": {"type": "array", "items": False}}},
    {"type": "object", "properties": {"a": False, "b": {"type": "string"}}},
    {"type": "object", "properties": {"a": True}},
    {"type": "object", "additionalProperties": False},
    {"anyOf": [False, {"type": "integer"}]},
    {"anyOf": [True]},
    {"type": "array", "items": False},
    {"type": "array", "prefixItems": [{"type": "integer"}], "additionalItems": False},
    {"type": "array", "prefixItems": [{"type": "integer"}, False]},
    {"type": "array", "prefixItems": [{"type": "integer"}], "minItems": 2},
)


@pytest.mark.parametrize("schema", ROUND_TRIP_SCHEMAS)
def test_the_minimal_instance_round_trips_through_the_validator(
    schema: dict[str, Any],
) -> None:
    """What the builder emits for a boolean schema, the validator accepts."""
    assert validate_against_schema(minimal_instance_for_schema(schema), schema) == []


def test_the_minimal_instance_omits_a_property_the_schema_forbids() -> None:
    """A ``false`` property can never be satisfied, so it is never emitted.

    The smallest valid instance leaves the forbidden key out — emitting
    ``{"a": {}}`` was the builder's own copy of the dropped-constraint bug.
    """
    schema: dict[str, Any] = {"type": "object", "properties": {"a": False, "b": {"type": "string"}}}

    assert minimal_instance_for_schema(schema) == {"b": "b"}


def test_the_minimal_instance_builds_one_item_per_positional_schema() -> None:
    """``prefixItems`` positions are emitted, and ``items: false`` stops the tail.

    One item per positional schema — a stand-in that omits every declared
    position is useless — and no item beyond the prefix when ``items`` (or
    ``additionalItems``) forbids them.
    """
    assert minimal_instance_for_schema(
        {"type": "array", "prefixItems": [{"type": "integer"}, {"type": "string"}]}
    ) == [0, "echo"]
    assert minimal_instance_for_schema({"type": "array", "items": False, "minItems": 3}) == []
    assert minimal_instance_for_schema(
        {"type": "array", "prefixItems": [{"type": "integer"}, False]}
    ) == [0]


def test_the_minimal_instance_skips_leading_false_branches_in_a_combinator() -> None:
    """``anyOf: [false, {...}]`` is satisfied through its dict branch.

    The builder used to consider only ``branches[0]`` and, finding it not a
    dict, fell through to a default string — which a ``{"type": "integer"}``
    branch then rejects.
    """
    assert minimal_instance_for_schema({"anyOf": [False, {"type": "integer"}]}) == 0


# ---------------------------------------------------------------------------
# End to end: the constraint reaches the caller or the caller hears "no"
# ---------------------------------------------------------------------------


async def test_an_unsatisfiable_boolean_schema_cannot_be_answered() -> None:
    """``anyOf: [false]`` through the whole loop: refused, not "answered".

    Before the fix the echo provider's answer to this schema — the string
    ``"echo"`` — was accepted and returned, because the validator had
    dropped the branch that forbids it. A schema that permits nothing must
    end in :class:`StructuredOutputError`, never in a value.
    """
    provider = EchoProvider()

    with pytest.raises(StructuredOutputError) as caught:
        await provider.complete_structured(_REQUEST, {"anyOf": [False]})

    assert caught.value.attempts == 1
    assert caught.value.schema_errors == ["$: matched none of the 1 anyOf branches"]


async def test_the_echo_provider_does_not_emit_a_property_the_schema_forbids() -> None:
    """The round trip the caller sees: a satisfiable schema gets a valid answer.

    ``properties: {"a": false}`` is satisfied by ``{}``; the echo provider
    must not answer it with ``{"a": {}}``, a value the schema rejects.
    """
    provider = EchoProvider()

    result = await provider.complete_structured(
        _REQUEST, {"type": "object", "properties": {"a": False}}
    )

    assert result == {}


async def test_a_violating_payload_does_not_smuggle_through_a_dropped_constraint() -> None:
    """The provider answered badly, and the validator must say so.

    A mock OpenAI-compatible provider returns a payload with an item under
    ``items: false``. Before the fix the constraint had been dropped, so
    ``complete_structured`` returned the violating payload to the caller as
    though it were valid — the silent failure this finding is about.
    """
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {"tags": {"type": "array", "items": False}},
        "required": ["tags"],
    }
    recorder = RequestRecorder(lambda _req: openai_chat_response('{"tags": ["x"]}'))
    provider = OpenAICompatibleProvider(
        model="stub-model",
        base_url="https://models.invalid",
        api_key=FAKE_KEY,
        client=mock_client(recorder),
        max_retries=0,
    )

    with pytest.raises(StructuredOutputError) as caught:
        await provider.complete_structured(_REQUEST, schema)

    assert any("forbids" in error for error in caught.value.schema_errors)


# ---------------------------------------------------------------------------
# FX-14: an empty branch list permits nothing, and one verdict with the gate
# ---------------------------------------------------------------------------


def test_an_empty_anyof_is_a_schema_that_permits_nothing() -> None:
    """``anyOf: []`` can never be satisfied, so nothing passes it.

    Short-circuiting the empty list to "no errors" read a schema that permits
    nothing as one that permits everything — the same drop the boolean
    branches suffered, one level up: the *list* was treated like the branches
    were, "not a constraint worth checking". The runtime gate answers the
    same schema with "value matched none of the anyOf alternatives"; the two
    verdicts must not drift.
    """
    assert validate_against_schema("x", {"anyOf": []}) == [
        "$: matched none of the 0 anyOf branches"
    ]


def test_an_empty_oneof_has_zero_matches() -> None:
    """``oneOf: []`` matches zero branches, and exactly one is required.

    The empty list must reach the same counting logic a non-empty one does:
    "matched 0" is not "vacuously satisfied".
    """
    assert validate_against_schema(1, {"oneOf": []}) == [
        "$: matched 0 oneOf branches, expected exactly 1"
    ]


def test_an_empty_allof_still_constrains_nothing() -> None:
    """``allOf: []`` accepts — all zero of its branches hold.

    The gate agrees: an empty ``allOf`` imposes no constraint, so the fix
    must not over-correct into rejecting every empty list. Only the
    "at least one" combinators change meaning when the list is empty.
    """
    assert validate_against_schema("x", {"allOf": []}) == []


async def test_an_empty_anyof_cannot_be_answered_end_to_end() -> None:
    """``anyOf: []`` through the whole loop: refused, like ``anyOf: [false]``.

    The echo provider falls back to a string for a schema it cannot build,
    and the validator must refuse that string — a schema that permits nothing
    ends in :class:`StructuredOutputError`, never in a value.
    """
    provider = EchoProvider()

    with pytest.raises(StructuredOutputError) as caught:
        await provider.complete_structured(_REQUEST, {"anyOf": []})

    assert caught.value.attempts == 1
    assert caught.value.schema_errors == ["$: matched none of the 0 anyOf branches"]


#: The finding's constructs — and the ``true`` half, so the fix cannot
#: over-tighten — as ``(name, instance, schema)`` triples. Each pair is fed
#: to *both* validators unchanged: the model layer's
#: :func:`validate_against_schema` and the runtime gate's
#: :func:`paa.validation.schema_validator.validate_instance`. Each message
#: convention stays its own; the pinned property is the **verdict**: whatever
#: one rejects, the other rejects, and whatever one accepts, the other
#: accepts. A schema the gate refuses is a schema the model layer refuses.
AGREEMENT_CASES: tuple[tuple[str, Any, Any], ...] = (
    ("root-false-forbids", {}, False),
    ("root-true-accepts", [1], True),
    ("root-empty-schema-accepts", [1], {}),
    ("items-false-rejects-items", [1, 2], {"type": "array", "items": False}),
    ("items-false-allows-empty-array", [], {"type": "array", "items": False}),
    ("items-true-accepts-items", [1, "x"], {"type": "array", "items": True}),
    ("false-property-rejects-value", {"a": 1}, {"type": "object", "properties": {"a": False}}),
    ("false-property-allows-absence", {}, {"type": "object", "properties": {"a": False}}),
    ("true-property-accepts-value", {"a": 1}, {"type": "object", "properties": {"a": True}}),
    (
        "additional-properties-false-no-properties-rejects",
        {"a": 1},
        {"type": "object", "additionalProperties": False},
    ),
    (
        "additional-properties-false-no-properties-allows-empty",
        {},
        {"type": "object", "additionalProperties": False},
    ),
    (
        "additional-properties-false-with-properties-rejects-extra",
        {"a": 1, "b": 2},
        {"type": "object", "properties": {"a": True}, "additionalProperties": False},
    ),
    ("anyof-false-branch-rejects", "x", {"anyOf": [False]}),
    (
        "anyof-false-then-true-branch-accepts",
        "x",
        {"anyOf": [False, {"type": "string"}]},
    ),
    ("allof-false-branch-rejects", "x", {"allOf": [False]}),
    ("oneof-false-branches-reject", 1, {"oneOf": [{"type": "string"}, False]}),
    ("anyof-empty-list-rejects", "x", {"anyOf": []}),
    ("oneof-empty-list-rejects", 1, {"oneOf": []}),
    ("allof-empty-list-accepts", "x", {"allOf": []}),
    ("prefix-items-true-accepts", [{"b": "c"}], {"type": "array", "prefixItems": [True]}),
)


@pytest.mark.parametrize(
    ("instance", "schema"),
    [(instance, schema) for _, instance, schema in AGREEMENT_CASES],
    ids=[name for name, _, _ in AGREEMENT_CASES],
)
def test_the_model_validator_and_the_runtime_gate_return_the_same_verdict(
    instance: Any, schema: Any
) -> None:
    """The same schema through both paths gets the same accept/reject answer.

    The finding was a *disagreement*: the runtime gate rejected
    ``items: false`` / ``anyOf: [false]`` / ``additionalProperties: false``
    while the model layer accepted them. Feeding the identical pair to both
    validators pins the agreement, so a keyword that regresses in only one of
    the two fails here instead of resurfacing as a payload the gate rejects
    after the model layer already accepted it.
    """
    from paa.validation.schema_validator import validate_instance

    model_errors = validate_against_schema(instance, schema)
    gate_errors = validate_instance(instance, schema)

    assert bool(model_errors) == bool(gate_errors), (
        f"model said {model_errors or 'valid'}, "
        f"gate said {[str(e) for e in gate_errors] or 'valid'}"
    )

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

Two further pins hold the model layer to the runtime gate
(:func:`paa.validation.schema_validator.validate_instance`), the arbiter of
what an answer may be judged against:

* **the verdicts agree.** The same ``(instance, schema)`` pair fed to
  :func:`validate_against_schema` and to the gate must pass or fail
  together — each keeps its own message convention, but a schema one of
  them accepts and the other refuses means "is this answer usable?" has
  two answers, and only one of them reaches the caller.
* **an empty combinator branch list permits nothing.** ``anyOf: []`` and
  ``oneOf: []`` were short-circuited to "no errors" — the degenerate case
  of ``anyOf: [false]``, a schema that permits nothing read as one that
  permits everything. Both now reject every instance, while ``allOf: []``
  — all zero branches pass — still constrains nothing, exactly the gate's
  verdicts.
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
from paa.validation.schema_validator import validate_instance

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
# Agreement: the model layer's verdict is the runtime gate's verdict
# ---------------------------------------------------------------------------

#: Every ``(instance, schema)`` pair the finding is about, plus its ``true``
#: counterparts and the three empty combinator branch lists. Each side keeps
#: its own message convention — what must agree is the *verdict*, refuse or
#: accept, because "may this answer reach the caller?" may not have two
#: answers.
AGREEMENT_CASES: tuple[pytest.param, ...] = (
    pytest.param("x", False, id="root-false"),
    pytest.param("x", True, id="root-true"),
    pytest.param("x", {}, id="root-empty-schema"),
    pytest.param([1], {"type": "array", "items": False}, id="items-false-non-empty-array"),
    pytest.param([], {"type": "array", "items": False}, id="items-false-empty-array"),
    pytest.param(
        {"a": 1},
        {"type": "object", "properties": {"a": False}},
        id="property-false-present",
    ),
    pytest.param(
        {},
        {"type": "object", "properties": {"a": False}},
        id="property-false-absent",
    ),
    pytest.param(
        {"a": 1},
        {"type": "object", "additionalProperties": False},
        id="additional-properties-false-without-properties-violator",
    ),
    pytest.param(
        {},
        {"type": "object", "additionalProperties": False},
        id="additional-properties-false-without-properties-clean",
    ),
    pytest.param(
        {"b": 1},
        {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": False,
        },
        id="additional-properties-false-with-properties-violator",
    ),
    pytest.param(
        {"a": "x"},
        {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "additionalProperties": False,
        },
        id="additional-properties-false-with-properties-clean",
    ),
    pytest.param("x", {"anyOf": [False]}, id="anyof-false"),
    pytest.param("x", {"anyOf": [False, {"type": "string"}]}, id="anyof-false-then-string"),
    pytest.param("x", {"anyOf": [True]}, id="anyof-true"),
    pytest.param("x", {"allOf": [False]}, id="allof-false"),
    pytest.param(1, {"oneOf": [{"type": "string"}, False]}, id="oneof-dict-then-false"),
    pytest.param("x", {"anyOf": []}, id="anyof-empty"),
    pytest.param("x", {"oneOf": []}, id="oneof-empty"),
    pytest.param("x", {"allOf": []}, id="allof-empty"),
    pytest.param([{"b": "c"}], {"type": "array", "prefixItems": [True]}, id="prefix-items-true"),
)


@pytest.mark.parametrize(("instance", "schema"), AGREEMENT_CASES)
def test_the_model_validator_and_the_runtime_gate_return_the_same_verdict(
    instance: Any, schema: Any
) -> None:
    """The model layer and the runtime gate give the same verdict, case for case.

    Both validators see the *identical* pair, so a divergence cannot be
    blamed on the input. The wording of the errors stays each module's own;
    what is pinned is that both refuse, or both accept — the runtime gate is
    the output's single judge (RFC §13), and a schema on which the two
    disagree is one where a value the gate would refuse can still reach the
    caller.
    """
    model_errors = validate_against_schema(instance, schema)
    gate_errors = validate_instance(instance, schema)

    assert bool(model_errors) == bool(gate_errors), (model_errors, gate_errors)


# ---------------------------------------------------------------------------
# An empty combinator branch list permits nothing
# ---------------------------------------------------------------------------


def test_an_empty_anyof_is_a_schema_that_permits_nothing() -> None:
    """``anyOf: []`` is the degenerate case of ``anyOf: [false]``.

    No branch can match, so the schema permits nothing — but the old
    short-circuit read an empty result list as "no errors" and validated
    everything. The verdict now matches the gate's ("matched none of the
    anyOf alternatives") and counts the branches it examined: zero.
    """
    assert validate_against_schema("x", {"anyOf": []}) == [
        "$: matched none of the 0 anyOf branches"
    ]


def test_an_empty_oneof_has_zero_matches() -> None:
    """``oneOf: []`` has zero matches, and ``oneOf`` demands exactly one.

    The short-circuit returned before the count could be wrong, so a schema
    under which nothing is valid validated everything. Zero is not one.
    """
    assert validate_against_schema("x", {"oneOf": []}) == [
        "$: matched 0 oneOf branches, expected exactly 1"
    ]


def test_an_empty_allof_still_constrains_nothing() -> None:
    """``allOf: []`` is vacuously satisfied — all zero branches pass.

    The one empty list that must keep accepting: the gate reads it the same
    way, and pinning it here keeps the fix from overcorrecting into a fresh
    disagreement on the other side.
    """
    assert validate_against_schema("x", {"allOf": []}) == []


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


async def test_an_empty_anyof_cannot_be_answered_end_to_end() -> None:
    """``{"anyOf": []}`` through the whole loop: refused, not "answered".

    Mirrors the ``anyOf: [false]`` end-to-end test above: the echo provider
    answers with the builder's default string, an empty branch list permits
    nothing, so the answer must end in :class:`StructuredOutputError` — not
    be returned to the caller as though the schema had accepted it.
    """
    provider = EchoProvider()

    with pytest.raises(StructuredOutputError) as caught:
        await provider.complete_structured(_REQUEST, {"anyOf": []})

    assert caught.value.attempts == 1
    assert caught.value.schema_errors == ["$: matched none of the 0 anyOf branches"]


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


def test_const_and_enum_are_bool_strict() -> None:
    """1 and true are different JSON values: const/enum must not conflate them.

    Python's == (and `in`) call 1 == True; the comparator the validator uses
    must not. Mirrors the validation-layer json_equal semantics.
    """
    from paa.models.base import validate_against_schema

    assert validate_against_schema(True, {"const": 1}) != []
    assert validate_against_schema(1, {"const": True}) != []
    assert validate_against_schema(1, {"const": 1}) == []
    assert validate_against_schema(True, {"const": True}) == []
    assert validate_against_schema(True, {"enum": [0, 1]}) != []
    assert validate_against_schema(1, {"enum": [True]}) != []
    assert validate_against_schema(1, {"enum": [0, 1]}) == []
    assert validate_against_schema([1], {"const": [True]}) != []
    assert validate_against_schema(1.0, {"const": 1}) == []

"""The keyword-shape table both the model layer and the output gate read.

The module's own invariant (its docstring, lines 51-57): a keyword whose
value has the wrong shape is a **broken contract** — reported, never
applied. ``type`` is the keyword this file pins, because its list form has
a shape requirement of its own that a permissive walk used to miss.
"""

from __future__ import annotations

from paa.core.json_schema import KEYWORD_SPECS, schema_shape_errors, value_defects


class TestTheTypeKeywordShape:
    """``type`` accepts a name or a non-empty array of names — nothing else."""

    def test_a_single_type_name_is_usable(self) -> None:
        assert value_defects(KEYWORD_SPECS["type"], "string") == []
        assert schema_shape_errors({"type": "string"}) == []

    def test_a_type_array_with_only_names_is_usable(self) -> None:
        assert value_defects(KEYWORD_SPECS["type"], ["string", "null"]) == []
        assert schema_shape_errors({"type": ["string", "null"]}) == []

    def test_a_non_string_inside_the_array_is_a_defect(self) -> None:
        defects = value_defects(KEYWORD_SPECS["type"], ["string", 1])
        assert defects and defects[0][0] == "[1]"

    def test_an_empty_type_array_is_a_broken_contract(self) -> None:
        """An unusable value is reported, not applied.

        JSON Schema draft-07 §6.1 requires ``type`` arrays to be non-empty;
        an empty one is exactly the shape of a broken contract. Left
        undetected, the shape walk passed it, and the output gate then
        *applied* it — ``any()`` over an empty candidate list rejects every
        payload with a message ("expected type , got string") that never
        points at the broken keyword.
        """
        assert value_defects(KEYWORD_SPECS["type"], []) != []
        errors = schema_shape_errors({"type": []})
        assert errors, "the empty type array passed the shape walk"
        assert "type" in errors[0].path
        assert "expects" in errors[0].message


class TestTheDepthBound:
    """A legally-shaped schema may nest arbitrarily deep; the walk may not.

    ``_walk_schema_shape`` recurses once per nesting level, so an
    unbounded walk turns a pathological (or self-referential) schema into
    a ``RecursionError`` at skill registration — a crash where the gate
    owes a report. Past :data:`_MAX_SCHEMA_DEPTH` the walk reports one
    ``schema_error`` at the node it refused to enter and stops.
    """

    def test_a_schema_nested_past_the_cap_is_a_bounded_report_not_a_crash(
        self,
    ) -> None:
        schema: dict = {"type": "object"}
        node = schema
        for _ in range(1200):
            child: dict = {"type": "object"}
            node["properties"] = {"a": child}
            node = child

        errors = schema_shape_errors(schema)
        assert errors, "a 1200-deep schema walked clean"
        assert all(e["schema_error"] is True for e in errors)
        assert "deeper than" in errors[0].message

    def test_a_self_referential_schema_is_a_bounded_report_not_a_crash(
        self,
    ) -> None:
        schema: dict = {"type": "object"}
        schema["properties"] = {"self": schema}

        errors = schema_shape_errors(schema)
        assert errors, "a cyclic schema walked clean"
        assert all(e["schema_error"] is True for e in errors)

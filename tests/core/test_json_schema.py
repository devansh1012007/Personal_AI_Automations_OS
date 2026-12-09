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

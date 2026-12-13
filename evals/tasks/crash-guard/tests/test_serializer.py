"""The crash-guard contract: the serializer round trips, whole."""

from __future__ import annotations

from serializer import dumps, loads


def test_a_round_trip_preserves_the_object() -> None:
    obj = {"b": 1, "a": [2, 3]}
    assert loads(dumps(obj)) == obj


def test_dumps_sorts_keys() -> None:
    assert dumps({"b": 1, "a": 2}) == '{"a": 2, "b": 1}'


def test_a_nested_round_trip() -> None:
    obj = {"k": {"n": [1, {"z": True}]}}
    assert loads(dumps(obj)) == obj

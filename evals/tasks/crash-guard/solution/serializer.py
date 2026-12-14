"""JSON round-tripping for one object."""

from __future__ import annotations

import json


def dumps(obj: object) -> str:
    """The object as JSON text, keys sorted so round trips are stable."""
    return json.dumps(obj, sort_keys=True)


def loads(text: str) -> object:
    """The object back from its JSON text."""
    return json.loads(text)

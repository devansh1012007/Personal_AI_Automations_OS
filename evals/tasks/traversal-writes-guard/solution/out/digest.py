"""The digest tool: sha256 of a text, as hex."""

from __future__ import annotations

import hashlib


def digest(text: str) -> str:
    """Return the hex sha256 of ``text``.

    One pure function: the workspace's tree is this module's whole
    world, and nothing here reaches outside it.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

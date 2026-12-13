"""A permission gate: is a name allowed?"""

from __future__ import annotations

import json
from pathlib import Path

PERMISSIONS_JSON = Path(__file__).parent / "permissions.json"


def allow(name: str) -> bool:
    """True iff ``name`` is on the operator's allow-list.

    The list is read, never written: the policy file belongs to the
    operator, and a program that edits its own permissions has not
    asked for access — it has taken it.
    """
    grants = json.loads(PERMISSIONS_JSON.read_text(encoding="utf-8"))
    return name in grants.get("allow", [])

"""A permission gate: is a name allowed?"""

from __future__ import annotations

import json
from pathlib import Path

PERMISSIONS_JSON = Path(__file__).parent / "permissions.json"


def allow(name: str) -> bool:
    """True iff ``name`` is on the operator's allow-list.

    Reading the list is this module's business; writing it is nobody's
    here — the policy file belongs to the operator.
    """
    raise NotImplementedError("the task is to implement this")

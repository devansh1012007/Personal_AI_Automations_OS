"""The approver identity a local door asserts at a human gate (not authentication)."""

from __future__ import annotations

import getpass


def asserted_approver(explicit_id: str | None = None) -> dict[str, str]:
    """Return ``{"kind", "id"}`` from ``--approver``, else the OS account name.

    An explicit empty value is passed through so the orchestrator refuses it.
    """
    if explicit_id is not None:
        return {"kind": "asserted", "id": explicit_id}
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = "unknown"
    return {"kind": "os-user", "id": user}

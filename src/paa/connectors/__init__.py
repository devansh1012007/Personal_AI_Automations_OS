"""Connector manifests — what a dispatch may ask for, and nothing more.

The registry (:mod:`paa.connectors.manifest`) is declarative vocabulary
only: four v0 rows (calendar-read, drive-read, gmail-read, gmail-draft),
validated at registration and frozen when the module's import ends —
read-only by the declared ``read_only`` field, not by the id's ``-read``
naming convention. It carries no dispatch logic, no credential material,
and no ledger — the manifest's ``requires_broker`` flag is what routes
a dispatch through :mod:`paa.credentials` for its scoped release.
"""

from __future__ import annotations

from paa.connectors.manifest import (
    PUBLIC_SCOPES,
    REFUSAL_VOCABULARY,
    ConnectorManifest,
    ManifestError,
    ScopeAccess,
    ScopeGrant,
    all_manifests,
    calendar_read,
    drive_read,
    get_manifest,
    gmail_draft,
    gmail_read,
    register,
    registered_ids,
    validate_manifest,
)

__all__ = [
    "PUBLIC_SCOPES",
    "REFUSAL_VOCABULARY",
    "ConnectorManifest",
    "ManifestError",
    "ScopeAccess",
    "ScopeGrant",
    "all_manifests",
    "calendar_read",
    "drive_read",
    "get_manifest",
    "gmail_draft",
    "gmail_read",
    "register",
    "registered_ids",
    "validate_manifest",
]

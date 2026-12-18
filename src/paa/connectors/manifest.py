"""Connector manifests — the read-before-write vocabulary dispatch consumes.

Each connector the ambient orchestrator can dispatch is described by one
frozen manifest row: an id, its scopes each marked read or write, a
per-minute rate limit, the capability name (``mandate_entry``) a dispatch
would have to require, the transport (``"mcp"`` in v0), and whether the
credential broker is required. The four v0 rows are stubs — read-only
calendar, drive and gmail, plus gmail **draft** as the single write
surface — and the registry validates at registration, so a bad row fails
at import, never at dispatch time.

ADR-0062's read-before-write rule is structural here, not advisory:

INVARIANTS (the lines this module holds at all costs):

1. **A ``-read`` connector can never carry a write scope.** The id is the
   contract; :func:`validate_manifest` refuses any write mark on a
   ``-read`` id (``WRITE_SCOPE_ON_READ_ID``).
2. **A write scope never travels alone.** A manifest carrying any write
   scope must also carry at least one read scope on the same connector —
   a writer that cannot read drafts back is a blind writer
   (``WRITE_WITHOUT_READ``).
3. **Non-public scopes require the broker.** A manifest claiming
   ``requires_broker=False`` while carrying any scope outside
   :data:`PUBLIC_SCOPES` is refused (``BROKER_REQUIRED``) — no connector
   reaches credential material without the scoped release door.
4. **``send_refused`` is a lock, not a label.** A manifest carrying
   ``send_refused=True`` is refused the moment its own vocabulary (any
   scope name or its mandate entry) mentions send
   (``SEND_REFUSED_CONTRADICTION``); gmail-draft can therefore never grow
   a send action without the registry failing first.
5. **The vocabulary is closed.** Transport is ``"mcp"`` only in v0, rate
   limits are positive integers, ids are lowercase hyphen-bound tokens,
   and the registry refuses duplicates and unknown ids — dispatch never
   meets a row it cannot interpret.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Final

from paa.core.errors import PaaError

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

# ---------------------------------------------------------------------------
# Refusal vocabulary
# ---------------------------------------------------------------------------

MANIFEST_ID_INVALID: Final[str] = "MANIFEST_ID_INVALID"
SCOPE_NAME_INVALID: Final[str] = "SCOPE_NAME_INVALID"
SCOPE_EMPTY: Final[str] = "SCOPE_EMPTY"
WRITE_SCOPE_ON_READ_ID: Final[str] = "WRITE_SCOPE_ON_READ_ID"
WRITE_WITHOUT_READ: Final[str] = "WRITE_WITHOUT_READ"
BROKER_REQUIRED: Final[str] = "BROKER_REQUIRED"
SEND_REFUSED_CONTRADICTION: Final[str] = "SEND_REFUSED_CONTRADICTION"
TRANSPORT_UNKNOWN: Final[str] = "TRANSPORT_UNKNOWN"
RATE_LIMIT_INVALID: Final[str] = "RATE_LIMIT_INVALID"
MANDATE_ENTRY_REQUIRED: Final[str] = "MANDATE_ENTRY_REQUIRED"
MANIFEST_UNKNOWN: Final[str] = "MANIFEST_UNKNOWN"
MANIFEST_DUPLICATE: Final[str] = "MANIFEST_DUPLICATE"

#: The machine-readable refusal vocabulary of this module.
REFUSAL_VOCABULARY: Final[frozenset[str]] = frozenset(
    {
        MANIFEST_ID_INVALID,
        SCOPE_NAME_INVALID,
        SCOPE_EMPTY,
        WRITE_SCOPE_ON_READ_ID,
        WRITE_WITHOUT_READ,
        BROKER_REQUIRED,
        SEND_REFUSED_CONTRADICTION,
        TRANSPORT_UNKNOWN,
        RATE_LIMIT_INVALID,
        MANDATE_ENTRY_REQUIRED,
        MANIFEST_UNKNOWN,
        MANIFEST_DUPLICATE,
    }
)


class ManifestError(PaaError):
    """A connector manifest was refused or not found.

    ``details["reason"]`` is one of :data:`REFUSAL_VOCABULARY`; details are
    manifest field values only — a manifest never carries secret material,
    so every detail is ledger-serialisable as-is.
    """


# ---------------------------------------------------------------------------
# The manifest row
# ---------------------------------------------------------------------------


class ScopeAccess(str, Enum):
    """The read|write mark on one scope — ADR-0062's read-before-write rule."""

    READ = "read"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class ScopeGrant:
    """One scope with its access mark."""

    name: str
    access: ScopeAccess


@dataclass(frozen=True, slots=True)
class ConnectorManifest:
    """One connector's dispatch contract — the row a dispatch consumes.

    ``id`` is the connector's name (the ``-read`` suffix is load-bearing:
    invariant 1). ``scopes`` are marked read|write. ``mandate_entry`` is
    the capability name a dispatch would require to run the connector.
    ``send_refused`` is vocabulary the gmail-draft row carries to state —
    and lock — that it drafts only, never sends.
    """

    id: str
    scopes: tuple[ScopeGrant, ...]
    rate_limit_per_minute: int
    mandate_entry: str
    transport: str = "mcp"
    requires_broker: bool = True
    send_refused: bool = False


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_ID_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SCOPE_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9_]+)+$")

#: Scopes readable without credential material. Anything outside this set
#: is non-public and pulls invariant 3 in.
PUBLIC_SCOPES: Final[frozenset[str]] = frozenset({"public.rss", "public.weather"})

#: The one legal transport in v0.
_TRANSPORT_MCP: Final[str] = "mcp"


def _refuse(reason: str, manifest: ConnectorManifest, **details: object) -> ManifestError:
    return ManifestError(
        f"connector manifest {manifest.id!r} refused ({reason})",
        reason=reason,
        manifest_id=manifest.id,
        **details,
    )


def validate_manifest(manifest: ConnectorManifest) -> None:
    """Refuse any manifest row that breaks the invariants; return otherwise.

    Checks, in order: id shape, transport, rate limit, mandate entry, scope
    marks (names, non-empty, the write-on-read-id ban, read-before-write),
    the broker requirement over non-public scopes, and the
    ``send_refused`` lock. Refusals raise :class:`ManifestError`; a
    manifest that survives them is exactly what the registry stores.
    """
    if not _ID_RE.fullmatch(manifest.id):
        raise _refuse(
            MANIFEST_ID_INVALID,
            manifest,
            detail="ids are lowercase hyphen-bound tokens",
        )
    if manifest.transport != _TRANSPORT_MCP:
        raise _refuse(
            TRANSPORT_UNKNOWN,
            manifest,
            detail=f"v0 transports: {[_TRANSPORT_MCP]}",
        )
    if not isinstance(manifest.rate_limit_per_minute, int) or isinstance(
        manifest.rate_limit_per_minute, bool
    ):
        raise _refuse(
            RATE_LIMIT_INVALID, manifest, detail="rate limit must be an integer"
        )
    if manifest.rate_limit_per_minute <= 0:
        raise _refuse(
            RATE_LIMIT_INVALID,
            manifest,
            rate_limit=manifest.rate_limit_per_minute,
            detail="rate limit must be positive",
        )
    if not manifest.mandate_entry.strip():
        raise _refuse(MANDATE_ENTRY_REQUIRED, manifest)
    if not manifest.scopes:
        raise _refuse(SCOPE_EMPTY, manifest)
    for grant in manifest.scopes:
        if not isinstance(grant.name, str) or not grant.name.strip():
            raise _refuse(SCOPE_NAME_INVALID, manifest, detail="scope names must be strings")
        if not _SCOPE_NAME_RE.fullmatch(grant.name):
            raise _refuse(
                SCOPE_NAME_INVALID,
                manifest,
                scope=grant.name,
                detail="scope names are dotted lowercase tokens",
            )
    write_marks = [grant for grant in manifest.scopes if grant.access is ScopeAccess.WRITE]
    read_marks = [grant for grant in manifest.scopes if grant.access is ScopeAccess.READ]
    if manifest.id.endswith("-read") and write_marks:
        raise _refuse(
            WRITE_SCOPE_ON_READ_ID,
            manifest,
            write_scopes=[grant.name for grant in write_marks],
        )
    if write_marks and not read_marks:
        raise _refuse(
            WRITE_WITHOUT_READ,
            manifest,
            write_scopes=[grant.name for grant in write_marks],
        )
    non_public = [grant.name for grant in manifest.scopes if grant.name not in PUBLIC_SCOPES]
    if non_public and not manifest.requires_broker:
        raise _refuse(
            BROKER_REQUIRED,
            manifest,
            non_public_scopes=non_public,
        )
    if manifest.send_refused:
        # The send_refused lock (invariant 4): the manifest's own vocabulary
        # must stay free of send-capable words — no "send" in any scope name
        # or the mandate entry, and every write scope must be draft-scoped
        # (a generic message-write scope is a send by another name).
        violations: list[str] = []
        if "send" in manifest.mandate_entry.casefold():
            violations.append(manifest.mandate_entry)
        for grant in manifest.scopes:
            folded = grant.name.casefold()
            is_draft_scoped = folded.endswith("drafts")
            if "send" in folded or (
                grant.access is ScopeAccess.WRITE and not is_draft_scoped
            ):
                violations.append(grant.name)
        if violations:
            raise _refuse(
                SEND_REFUSED_CONTRADICTION,
                manifest,
                send_vocabulary=sorted(set(violations)),
            )


# ---------------------------------------------------------------------------
# The registry
# ---------------------------------------------------------------------------

_REGISTRY: dict[str, ConnectorManifest] = {}


def register(manifest: ConnectorManifest) -> None:
    """Validate then register a manifest; duplicates are refused."""
    validate_manifest(manifest)
    if manifest.id in _REGISTRY:
        raise ManifestError(
            f"connector manifest {manifest.id!r} is already registered",
            reason=MANIFEST_DUPLICATE,
            manifest_id=manifest.id,
        )
    _REGISTRY[manifest.id] = manifest


def get_manifest(connector_id: str) -> ConnectorManifest:
    """One registered manifest, or ``MANIFEST_UNKNOWN``."""
    manifest = _REGISTRY.get(connector_id)
    if manifest is None:
        raise ManifestError(
            f"no connector manifest is registered under {connector_id!r}",
            reason=MANIFEST_UNKNOWN,
            manifest_id=connector_id,
        )
    return manifest


def registered_ids() -> tuple[str, ...]:
    """Every registered connector id, sorted."""
    return tuple(sorted(_REGISTRY))


def all_manifests() -> tuple[ConnectorManifest, ...]:
    """Every registered manifest, sorted by id."""
    return tuple(_REGISTRY[connector_id] for connector_id in sorted(_REGISTRY))


# The four v0 stub rows. Registration validates each at import: a bad row
# fails here, never at dispatch time.
calendar_read: Final[ConnectorManifest] = ConnectorManifest(
    id="calendar-read",
    scopes=(ScopeGrant("calendar.events", ScopeAccess.READ),),
    rate_limit_per_minute=60,
    mandate_entry="calendar.read",
)
drive_read: Final[ConnectorManifest] = ConnectorManifest(
    id="drive-read",
    scopes=(ScopeGrant("drive.files", ScopeAccess.READ),),
    rate_limit_per_minute=60,
    mandate_entry="drive.read",
)
gmail_read: Final[ConnectorManifest] = ConnectorManifest(
    id="gmail-read",
    scopes=(ScopeGrant("gmail.messages", ScopeAccess.READ),),
    rate_limit_per_minute=60,
    mandate_entry="gmail.read",
)
gmail_draft: Final[ConnectorManifest] = ConnectorManifest(
    id="gmail-draft",
    scopes=(
        ScopeGrant("gmail.messages", ScopeAccess.READ),
        ScopeGrant("gmail.drafts", ScopeAccess.WRITE),
    ),
    rate_limit_per_minute=30,
    mandate_entry="gmail.draft",
    send_refused=True,
)

for _row in (calendar_read, drive_read, gmail_read, gmail_draft):
    register(_row)
del _row

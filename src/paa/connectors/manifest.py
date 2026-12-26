"""Connector manifests — the read-before-write vocabulary dispatch consumes.

Each connector the ambient orchestrator can dispatch is described by one
frozen manifest row: an id, its scopes each marked read or write, a
per-minute rate limit, the capability name (``mandate_entry``) a dispatch
would have to require, the transport (``"mcp"`` in v0), whether the
credential broker is required, and whether the row is read-only. The four
v0 rows are stubs — read-only calendar, drive and gmail, plus gmail
**draft** as the single write surface — and the registry validates at
registration and freezes when this module's import ends, so a bad row
fails at import, never at dispatch time.

ADR-0062's read-before-write rule is structural here, not advisory:

INVARIANTS (the lines this module holds at all costs):

1. **A read-only connector can never carry a write scope.** The
   :attr:`~ConnectorManifest.read_only` field is the contract — declared
   per row and defaulted to ``True`` — and :func:`validate_manifest`
   refuses any write mark on a row that declares itself read-only
   (``WRITE_SCOPE_ON_READ_ONLY``). The ``-read`` id suffix of the v0 rows
   is a naming convention, not the check: ``calendar-readonly`` and
   ``gmail-read-v2`` are read-only exactly when their rows declare it,
   and a row declaring ``read_only=False`` is judged by the field,
   whatever its id looks like.
2. **A write scope never travels alone.** A manifest carrying any write
   scope must also carry at least one read scope on the same connector —
   a writer that cannot read drafts back is a blind writer
   (``WRITE_WITHOUT_READ``).
3. **Non-public scopes require the broker.** A manifest claiming
   ``requires_broker=False`` while carrying any scope outside
   :data:`PUBLIC_SCOPES` is refused (``BROKER_REQUIRED``) — no connector
   reaches credential material without the scoped release door.
4. **``send_refused`` is a registration-time naming check, not a
   dispatch-time lock.** A manifest carrying ``send_refused=True`` is
   refused when its own vocabulary mentions send — the word ``send`` in
   any scope name or the mandate entry, or a write scope that is not
   drafts-scoped (``SEND_REFUSED_CONTRADICTION``). The check is lexical
   and runs only at registration: dispatch itself has no send gate
   yet, so the lock holds exactly as far as the naming rule does —
   gmail-draft cannot *declare* a send-shaped scope or mandate without
   the registry failing first.
5. **The vocabulary is closed.** Transport is ``"mcp"`` only in v0, rate
   limits are positive integers, ids are lowercase hyphen-bound tokens,
   and the registry refuses duplicates and unknown ids — dispatch never
   meets a row it cannot interpret. The registry also freezes when this
   module's import ends: registration and direct writes both fail loudly
   after that, so the rows dispatch can see are exactly the rows this
   module body validated.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Final, cast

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
WRITE_SCOPE_ON_READ_ONLY: Final[str] = "WRITE_SCOPE_ON_READ_ONLY"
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
        WRITE_SCOPE_ON_READ_ONLY,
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

    ``id`` is the connector's name — a label, not the contract: the
    read-only line is :attr:`read_only`, declared per row and defaulted
    ``True`` (invariant 1), so a ``-read``-suffixed id is a naming
    convention while ``calendar-readonly`` and ``gmail-read-v2`` ids are
    read-only exactly when their rows say so. ``scopes`` are marked
    read|write. ``mandate_entry`` is the capability name a dispatch would
    require to run the connector. ``send_refused`` is vocabulary the
    gmail-draft row carries to declare that it drafts only, never sends —
    a declaration this module enforces as a registration-time naming
    check (invariant 4), not a dispatch-time lock.
    """

    id: str
    scopes: tuple[ScopeGrant, ...]
    rate_limit_per_minute: int
    mandate_entry: str
    transport: str = "mcp"
    requires_broker: bool = True
    read_only: bool = True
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
    marks (names, non-empty, the write-on-read-only ban, read-before-write),
    the broker requirement over non-public scopes, and the
    ``send_refused`` naming check. Refusals raise :class:`ManifestError`;
    a manifest that survives them is exactly what the registry stores.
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
    if manifest.read_only and write_marks:
        # Invariant 1, structural: the declared field is the contract — the
        # id's ``-read`` suffix is a naming convention this check never
        # reads, so ``calendar-readonly`` declares its way in or out.
        raise _refuse(
            WRITE_SCOPE_ON_READ_ONLY,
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
        # The send_refused naming check (invariant 4): a lexical scan of
        # the row's own vocabulary at registration — no "send" in any
        # scope name or the mandate entry, and every write scope
        # drafts-scoped (a generic message-write scope is a send by
        # another name). This is a naming check, not a dispatch-time
        # gate: dispatch itself has no send check yet, so the lock
        # reaches exactly as far as the names do.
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

#: The registry: a plain dict while this module's body registers its rows,
#: frozen into a read-only view the moment the body ends. After import,
#: neither ``register()`` nor a direct ``_REGISTRY[...]`` write can add,
#: drop, or replace a row — both fail loudly on the frozen mapping.
_REGISTRY: Mapping[str, ConnectorManifest] = {}


def register(manifest: ConnectorManifest) -> None:
    """Validate then register a manifest; duplicates are refused.

    Registration is an import-time act: the rows a dispatch can see are
    the rows this module's body registers, and the registry freezes when
    the body ends. A post-import ``register()`` call still validates its
    row and still refuses duplicates, then fails loudly on the frozen
    mapping (``TypeError``) instead of quietly growing the vocabulary —
    the same failure a direct ``_REGISTRY`` write produces.
    """
    validate_manifest(manifest)
    if manifest.id in _REGISTRY:
        raise ManifestError(
            f"connector manifest {manifest.id!r} is already registered",
            reason=MANIFEST_DUPLICATE,
            manifest_id=manifest.id,
        )
    # The one write into the registry. The mapping is a plain dict while
    # this module's body registers its rows; after the body freezes it
    # below, this same line raises the mappingproxy ``TypeError`` every
    # post-import mutation attempt must fail loudly with. The cast is
    # the price of that: an honest ``Mapping`` annotation would forbid
    # the import-time writes that build the registry in the first place.
    cast("dict[str, ConnectorManifest]", _REGISTRY)[manifest.id] = manifest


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


# The four v0 stub rows. Each declares its read_only line explicitly: the
# field supersedes the old ``-read`` id-suffix rule (invariant 1), and the
# three read rows declare ``read_only=True`` so the registry's refusal
# behaviour for the existing ids is exactly what the suffix convention
# used to give them. Registration validates each at import: a bad row
# fails here, never at dispatch time.
calendar_read: Final[ConnectorManifest] = ConnectorManifest(
    id="calendar-read",
    scopes=(ScopeGrant("calendar.events", ScopeAccess.READ),),
    rate_limit_per_minute=60,
    mandate_entry="calendar.read",
    read_only=True,
)
drive_read: Final[ConnectorManifest] = ConnectorManifest(
    id="drive-read",
    scopes=(ScopeGrant("drive.files", ScopeAccess.READ),),
    rate_limit_per_minute=60,
    mandate_entry="drive.read",
    read_only=True,
)
gmail_read: Final[ConnectorManifest] = ConnectorManifest(
    id="gmail-read",
    scopes=(ScopeGrant("gmail.messages", ScopeAccess.READ),),
    rate_limit_per_minute=60,
    mandate_entry="gmail.read",
    read_only=True,
)
gmail_draft: Final[ConnectorManifest] = ConnectorManifest(
    id="gmail-draft",
    scopes=(
        ScopeGrant("gmail.messages", ScopeAccess.READ),
        ScopeGrant("gmail.drafts", ScopeAccess.WRITE),
    ),
    rate_limit_per_minute=30,
    mandate_entry="gmail.draft",
    read_only=False,
    send_refused=True,
)

for _row in (calendar_read, drive_read, gmail_read, gmail_draft):
    register(_row)
del _row

# The freeze: the registry becomes a read-only view of exactly the rows
# above. From here on every mutation attempt — ``register()`` of a new
# row, a direct ``_REGISTRY[...]`` write or ``del`` — fails loudly
# (``TypeError``) rather than quietly changing the vocabulary dispatch
# consumes.
_REGISTRY = MappingProxyType(_REGISTRY)

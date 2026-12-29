"""The credential broker v0 — scoped releases to connector processes.

ROADMAP H2.5 v0 and ADR-0062 §5's answer to "how does a connector process
get a token?". A connector manifest (:mod:`paa.connectors.manifest`)
declares the scopes a dispatch needs; the broker holds the credentials
file-backed under ``PAA_HOME/credentials/`` and releases a value to a
**named consumer** only when the consumer's requested scopes are a subset
of the credential's own scopes. The release leaves as an env-var-safe
dict the caller injects into a child process environment — the plaintext
crosses exactly one boundary (broker → child env) and nowhere else.

INVARIANTS (the lines this module holds at all costs):

1. **The broker NEVER takes a ledger or journal.** Its constructor's only
   parameter is its store; there is no ledger import, no journal import,
   and no logging call anywhere in this module — a release that is never
   logged and never recorded cannot leak through a log or an event
   payload. Journaling is the *caller's* operation, and what the caller
   journals is :func:`redacted_release`, never the release itself.
2. **A credential rests at mode 0600 or not at all.** :meth:`put` enforces
   ``0600`` on write; :meth:`get` verifies the mode before reading and
   refuses a file found wider (``CREDENTIAL_FILE_MODE``) — a widened file
   is treated as tampering, a symlinked one as redirection — both refused
   unread, never treated as a convenience.
3. **Scope containment is the only release door.** A release requires the
   consumer's requested scopes ⊆ the credential's scopes; any scope
   outside the credential's set is a refusal (``SCOPE_EXCEEDED``), never a
   truncation.
4. **Redaction is fixed-length.** :func:`redact` returns the same mask for
   every input — nothing about a value's content or length survives any
   place the value (or a name derived from one) might be displayed.
5. **The value never appears in a key or a repr.** The release dict's keys
   are env-var names only; :class:`Credential`, the store and the broker
   render redacted. Reading the plaintext requires the explicit, single
   call site the caller already owns: injecting the dict into a child env.
6. **Two stored names never share an env key.** :func:`env_key` sanitises
   punctuation, so ``stripe.key`` and ``stripe_key`` would release under
   one variable and silently overwrite each other at the spawn site. A
   name whose key an *other* stored name already holds is refused by
   :meth:`CredentialStore.put` and :meth:`Broker.release` alike
   (``CREDENTIAL_ENV_KEY_COLLISION``); the release-side check is the gate,
   because a colliding pair can still reach disk by hand.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from paa.core.errors import PaaError

__all__ = [
    "REDACTED_MASK",
    "REFUSAL_VOCABULARY",
    "Broker",
    "Credential",
    "CredentialError",
    "CredentialStore",
    "env_key",
    "redact",
    "redacted_release",
]

# ---------------------------------------------------------------------------
# Refusal vocabulary
# ---------------------------------------------------------------------------

CREDENTIAL_NAME_INVALID: Final[str] = "CREDENTIAL_NAME_INVALID"
CREDENTIAL_ENV_KEY_COLLISION: Final[str] = "CREDENTIAL_ENV_KEY_COLLISION"
CREDENTIAL_NOT_FOUND: Final[str] = "CREDENTIAL_NOT_FOUND"
CREDENTIAL_FILE_MODE: Final[str] = "CREDENTIAL_FILE_MODE"
CREDENTIAL_FILE_CORRUPT: Final[str] = "CREDENTIAL_FILE_CORRUPT"
CREDENTIAL_SCHEMA_UNKNOWN: Final[str] = "CREDENTIAL_SCHEMA_UNKNOWN"
CREDENTIAL_VALUE_REQUIRED: Final[str] = "CREDENTIAL_VALUE_REQUIRED"
CONSUMER_REQUIRED: Final[str] = "CONSUMER_REQUIRED"
SCOPE_INVALID: Final[str] = "SCOPE_INVALID"
SCOPE_EXCEEDED: Final[str] = "SCOPE_EXCEEDED"

#: The machine-readable refusal vocabulary of this module. A caller that
#: journals refusals surfaces ``str(exc.details["reason"])`` from inside
#: this set, so the ledger's refusal column cannot drift from the broker's.
REFUSAL_VOCABULARY: Final[frozenset[str]] = frozenset(
    {
        CREDENTIAL_NAME_INVALID,
        CREDENTIAL_ENV_KEY_COLLISION,
        CREDENTIAL_NOT_FOUND,
        CREDENTIAL_FILE_MODE,
        CREDENTIAL_FILE_CORRUPT,
        CREDENTIAL_SCHEMA_UNKNOWN,
        CREDENTIAL_VALUE_REQUIRED,
        CONSUMER_REQUIRED,
        SCOPE_INVALID,
        SCOPE_EXCEEDED,
    }
)


class CredentialError(PaaError):
    """The broker or its store refused an operation.

    ``details["reason"]`` is one of :data:`REFUSAL_VOCABULARY`; every other
    detail is ledger-serialisable and names no credential value — refusals
    carry the credential *name* and the scope arithmetic, never the value,
    a prefix of it, or its length.
    """


# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------

#: The one fixed-length mask :func:`redact` returns. Its length is
#: deliberately independent of the input: a mask that grew with the value
#: would leak the credential's length through every display site.
REDACTED_MASK: Final[str] = "*" * 12


def redact(value: object) -> str:
    """A fixed-length mask for any place a value might be displayed.

    Constant output for every input — including ``None``, ints and other
    non-string shapes a caller might hand it from a loose ``dict[str, str]``
    boundary — so a caller can blanket-apply it without a type check and
    without leaking anything about what it masked.
    """
    return REDACTED_MASK


def redacted_release(release: Mapping[str, str]) -> dict[str, str]:
    """The journal-safe form of a release: same env keys, masked values.

    This is the shape a caller puts into a ledger payload or a log line.
    The release dict itself is for the child process environment only.
    """
    return {key: redact(value) for key, value in release.items()}


def env_key(name: str) -> str:
    """The env-var name a credential is released under.

    ``PAA_CREDENTIAL_`` + the sanitised upper-case credential name, so the
    key is always a legal POSIX environment variable name (never a digit
    lead, never punctuation) and never derived from the *value*.

    Sanitisation is not injective (for example ``stripe.key`` and
    ``stripe_key`` both map to ``PAA_CREDENTIAL_STRIPE_KEY``); releases are
    keyed by ``env_key(name)``, not raw ``name``, so colliding names are
    refused with ``CREDENTIAL_ENV_KEY_COLLISION`` by
    :meth:`CredentialStore.put` and :meth:`Broker.release`.
    """
    return "PAA_CREDENTIAL_" + re.sub(r"[^A-Za-z0-9]", "_", name).upper()


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------

_FILE_MODE: Final[int] = 0o600
_DIR_MODE: Final[int] = 0o700
_STORE_SCHEMA: Final[str] = "paa-credential/1"
_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


@dataclass(frozen=True, slots=True, repr=False)
class Credential:
    """One stored credential, as read back from disk.

    Redaction is the default rendering — the plaintext exists only for the
    release path to move into a child environment.
    """

    name: str
    value: str
    scopes: frozenset[str]

    def __repr__(self) -> str:
        return (
            f"Credential(name={self.name!r}, "
            f"scopes={sorted(self.scopes)!r}, value={redact(self.value)!r})"
        )

    def __str__(self) -> str:
        return self.__repr__()


def _check_name(name: str) -> None:
    if not _NAME_RE.fullmatch(name):
        raise CredentialError(
            "credential name must be a safe single filename segment",
            reason=CREDENTIAL_NAME_INVALID,
            name=name,
        )


def _find_env_key_collision(name: str, existing_names: Iterable[str]) -> str | None:
    """Return an existing distinct name whose ``env_key`` equals ``env_key(name)``."""
    target_key = env_key(name)
    for existing in existing_names:
        if existing != name and env_key(existing) == target_key:
            return existing
    return None


class CredentialStore:
    """File-backed credential store at ``<home>/credentials/<name>.json``.

    ``home`` is injected (in production the runtime's ``PAA_HOME``; in
    tests a temp dir) — the store never reads settings, so it never
    becomes a second settings cache to invalidate. Each credential is one
    JSON document, ``0600``, in a ``0700`` directory:

    ``{"schema": "paa-credential/1", "name": ..., "value": ..., "scopes": [...]}``
    """

    def __init__(self, home: Path) -> None:
        self._home = Path(home)
        self._root = self._home / "credentials"

    @property
    def root(self) -> Path:
        """The credentials directory (a path, never a credential)."""
        return self._root

    def _path(self, name: str) -> Path:
        _check_name(name)
        return self._root / f"{name}.json"

    def _ensure_dir(self) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        os.chmod(self._root, _DIR_MODE)

    def put(self, name: str, value: str, scopes: Iterable[str] = ()) -> None:
        """Write (or overwrite) one credential, mode enforced at ``0600``.

        The mode is set on the open descriptor — the file is never
        world-readable even for the instant between create and chmod — and
        re-enforced on every overwrite, so a file an operator (or an
        accident) widened is tightened again by the next write.

        Refuses with ``CREDENTIAL_ENV_KEY_COLLISION`` if *another* stored
        credential already maps to the same :func:`env_key`. Overwriting
        the same ``name`` is permitted while no such other name is stored;
        a colliding pair already on disk is resolved by deleting one of the pair.
        """
        _check_name(name)
        if not isinstance(value, str) or not value.strip():
            raise CredentialError(
                "a credential value must be a non-empty string",
                reason=CREDENTIAL_VALUE_REQUIRED,
                name=name,
            )
        scope_set = frozenset(scopes)
        if any(not isinstance(scope, str) or not scope.strip() for scope in scope_set):
            raise CredentialError(
                "credential scopes must be non-empty strings",
                reason=SCOPE_INVALID,
                name=name,
            )
        collides_with = _find_env_key_collision(name, self.list_names())
        if collides_with is not None:
            raise CredentialError(
                "credential name collides with an existing credential's env key",
                reason=CREDENTIAL_ENV_KEY_COLLISION,
                name=name,
                collides_with=collides_with,
                env_key=env_key(name),
            )
        payload = {
            "schema": _STORE_SCHEMA,
            "name": name,
            "value": value,
            "scopes": sorted(scope_set),
        }
        data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self._ensure_dir()
        path = self._path(name)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, _FILE_MODE)
        try:
            view = memoryview(data.encode("utf-8"))
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fchmod(fd, _FILE_MODE)
        finally:
            os.close(fd)

    def get(self, name: str) -> Credential:
        """Read one credential back, refusing a file found wider than ``0600``.

        The mode check runs *before* the file is opened for reading: a
        credential whose permissions widened (an editor, a backup tool, an
        attacker) is tampering, refused with ``CREDENTIAL_FILE_MODE`` and
        naming the mode seen — the caller journals the refusal, the value
        never moves.
        """
        path = self._path(name)
        if path.is_symlink():
            # A symlinked credential file is someone redirecting the store —
            # the pointer is refused before any stat or read follows it.
            raise CredentialError(
                "the credential path is a symlink — the store is file-backed "
                "and refuses indirection",
                reason=CREDENTIAL_FILE_CORRUPT,
                name=name,
                symlink=True,
            )
        try:
            st = os.stat(path)
        except FileNotFoundError:
            raise CredentialError(
                "no credential is stored under that name",
                reason=CREDENTIAL_NOT_FOUND,
                name=name,
            ) from None
        except OSError as exc:
            raise CredentialError(
                "the credential file could not be stat'd",
                reason=CREDENTIAL_FILE_CORRUPT,
                name=name,
                error=type(exc).__name__,
            ) from exc
        seen = stat.S_IMODE(st.st_mode)
        if seen != _FILE_MODE:
            raise CredentialError(
                "the credential file's mode is wider than 0600 — refused, "
                "never read",
                reason=CREDENTIAL_FILE_MODE,
                name=name,
                expected=oct(_FILE_MODE),
                actual=oct(seen),
            )
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CredentialError(
                "the credential file could not be parsed",
                reason=CREDENTIAL_FILE_CORRUPT,
                name=name,
                error=type(exc).__name__,
            ) from exc
        if not isinstance(payload, dict) or payload.get("schema") != _STORE_SCHEMA:
            raise CredentialError(
                "the credential file's schema is not recognised",
                reason=CREDENTIAL_SCHEMA_UNKNOWN,
                name=name,
            )
        value = payload.get("value")
        scopes = payload.get("scopes")
        if payload.get("name") != name or not isinstance(value, str):
            raise CredentialError(
                "the credential file's content does not match its name",
                reason=CREDENTIAL_FILE_CORRUPT,
                name=name,
            )
        if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
            raise CredentialError(
                "the credential file's scope list is malformed",
                reason=CREDENTIAL_FILE_CORRUPT,
                name=name,
            )
        return Credential(name=name, value=value, scopes=frozenset(scopes))

    def delete(self, name: str) -> None:
        """Remove one credential; a missing name is a refusal, not a shrug."""
        path = self._path(name)
        try:
            path.unlink()
        except FileNotFoundError:
            raise CredentialError(
                "no credential is stored under that name",
                reason=CREDENTIAL_NOT_FOUND,
                name=name,
            ) from None
        except OSError as exc:
            raise CredentialError(
                "the credential file could not be removed",
                reason=CREDENTIAL_FILE_CORRUPT,
                name=name,
                error=type(exc).__name__,
            ) from exc

    def list_names(self) -> tuple[str, ...]:
        """The stored credential names, sorted (names only, never values)."""
        if not self._root.is_dir():
            return ()
        return tuple(sorted(path.stem for path in self._root.glob("*.json") if path.is_file()))


# ---------------------------------------------------------------------------
# The broker
# ---------------------------------------------------------------------------


class Broker:
    """Releases scoped credentials to named consumers — and nothing else.

    The constructor's only parameter is the store (invariant 1: no ledger,
    no journal, no logger is ever handed in or reached for). One instance
    per runtime; callers pass :meth:`release`'s dict straight into a child
    process env and journal :func:`redacted_release` alongside the
    manifest row that justified it.
    """

    def __init__(self, store: CredentialStore) -> None:
        self._store = store

    @property
    def store(self) -> CredentialStore:
        """The store this broker releases from (a path, never a value)."""
        return self._store

    def __repr__(self) -> str:
        return f"Broker(store=CredentialStore({str(self._store.root)!r}))"

    def release(
        self,
        consumer: str,
        name: str,
        requested_scopes: Iterable[str] = (),
    ) -> dict[str, str]:
        """Release one credential to ``consumer`` under ``env_key(name)``.

        Releases are keyed by :func:`env_key`, not raw ``name``. The
        consumer names what wants the token (``"connector:calendar-read"``
        in a dispatch, say) so a refusal names the asker. The grant rule is
        subset containment only: every requested scope must already be in
        the credential's own scope set — the broker never widens, unions,
        or invents scopes (invariant 3). The returned dict is exactly one
        entry, ``{env_key(name): value}``, shaped for
        ``{**os.environ, **release}`` at the child-process spawn site.

        Refusals: ``CONSUMER_REQUIRED``, ``CREDENTIAL_NOT_FOUND``,
        ``CREDENTIAL_NAME_INVALID``, ``CREDENTIAL_ENV_KEY_COLLISION``,
        ``CREDENTIAL_FILE_MODE``, ``SCOPE_EXCEEDED`` (with
        ``missing_scopes`` — the arithmetic, never the value).
        """
        if not consumer.strip():
            raise CredentialError(
                "a release needs a named consumer — an anonymous release is "
                "an unauditable one",
                reason=CONSUMER_REQUIRED,
                name=name,
            )
        credential = self._store.get(name)
        collides_with = _find_env_key_collision(name, self._store.list_names())
        if collides_with is not None:
            raise CredentialError(
                "credential name collides with another stored credential's env key",
                reason=CREDENTIAL_ENV_KEY_COLLISION,
                consumer=consumer,
                name=name,
                collides_with=collides_with,
                env_key=env_key(name),
            )
        requested = frozenset(requested_scopes)
        missing = sorted(requested - credential.scopes)
        if missing:
            raise CredentialError(
                "the consumer's requested scopes exceed the credential's "
                "scopes — refused, never narrowed",
                reason=SCOPE_EXCEEDED,
                consumer=consumer,
                credential=name,
                missing_scopes=missing,
            )
        return {env_key(name): credential.value}

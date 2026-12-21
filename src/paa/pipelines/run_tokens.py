"""The run-scoped token authority — mint, verify, revoke, evidence (spec §6.3).

:class:`TokenLedger` is the host-side implementation of the frozen
:class:`~paa.pipelines.rpc_contracts.TokenVerifier` Protocol: it owns the
issued-token registry, the revocation set, expiry and the per-token request
rate for one host process. The contract types
(:class:`~paa.pipelines.rpc_contracts.RunScopedTokenClaims`,
:class:`~paa.pipelines.rpc_contracts.RunScopedToken`) and the refusal
vocabulary (:class:`~paa.pipelines.rpc_contracts.TokenVerificationError`)
live in the shared contract module and are frozen there; this module only
implements the authority over them.

Authority, not a second authority (§6.3): the ledger stores the caller's
claims **verbatim** — the granted capabilities, allowed effects and allowed
subagent manifests come from the host's ``compute_grants``/mandate path and
are never widened, re-derived or "repaired" here. ``verify`` hands back the
very frozen claims object that was minted (identity, not a copy), so the
wire answer cannot disagree with what the host granted at mint time.

Credential hygiene: the ledger is the only place the bearer secret lives
(in memory, inside the minted token), and it never reaches a log, a repr or
durable evidence. Durable evidence is **digests only**, exposed through
:meth:`TokenLedger.evidence_records`; :func:`redact_bearer` is the one
permitted way to put a bearer fragment into a log line. Note one honest
limitation: ``mint`` returns the frozen contract's
:class:`~paa.pipelines.rpc_contracts.RunScopedToken`, whose dataclass
``__repr__`` (owned by the contract module) would print the bearer — hosts
must not repr tokens; use :func:`redact_bearer` instead.

Operator lifecycle: **one ledger per host process**, constructed at process
start and handed to the RPC host. The registry is per-ledger-instance, so
tokens issued by one process cannot survive into another: a host restart
constructs a fresh ledger with an empty registry, and a bearer replayed
across the restart is refused with the ``unknown`` reason. Nothing here is
persisted — the only records meant to leave the process are the digest
evidence rows.

Verification precedence (each refusal is a
:class:`~paa.pipelines.rpc_contracts.TokenVerificationError` whose
``reason`` is the controlled string):

======================  ====================================================
reason                  when
======================  ====================================================
``unknown``             the bearer does not match any token in this
                        ledger's registry (never issued here, expired away
                        by ``expire_cleanup``, or replayed across a host
                        restart)
``cross_run``           the token's claims bind another run's id — checked
                        **before** the state checks, so a copied-to-
                        another-run token is named as such even when it
                        has also expired or been revoked (the frozen
                        Protocol's "even if the bearer is otherwise valid")
``expired``             the injectable clock has reached
                        ``claims.expires_at`` (validity is exclusive: at
                        ``expires_at`` the token is already expired)
``revoked``             the token's digest is in the revocation set
``rate_limited``        more successful verifications inside the trailing
                        60-second sliding window than
                        ``claims.rate_limit_per_min``
======================  ====================================================

v1 deferrals, named: (1) refused verification attempts do not consume the
rate window, so a flood of invalid attempts cannot lock a token (the host's own
call-count budget is the flood defence and it counts refused
verifications: the host increments its call counter BEFORE verifying,
so a flood of refused bearers exhausts ``max_calls`` like any other
flood); (2) no synchronization — the
ledger is called from the host's single asyncio event loop, like every
other host-owned run state in this platform. (The former deferral (1) —
verify-by-rescan — is closed: :meth:`TokenLedger.verify` now resolves a
bearer through a per-process index keyed by ``sha256(bearer)`` in O(1),
with the binding digest still recomputed and constant-time-compared so
the index can never authenticate on its own.)
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from paa.pipelines.rpc_contracts import (
    RunScopedToken,
    RunScopedTokenClaims,
    TokenVerificationError,
    TokenVerifier,
)

__all__ = [
    "RATE_WINDOW_SECONDS",
    "TokenEvidence",
    "TokenLedger",
    "redact_bearer",
]

#: The sliding window the per-minute rate limit is enforced over (§6.3's
#: "request-rate limits"): the trailing 60 seconds, pruned by the injectable
#: clock on every verification. Fixed, not configurable — a wider or narrower
#: window is a contract change to what ``rate_limit_per_min`` *means*, not a
#: caller's option.
RATE_WINDOW_SECONDS: Final = 60.0


def redact_bearer(bearer: str) -> str:
    """The log-safe stand-in for a bearer: a short digest fragment, never the secret.

    Operators occasionally need to correlate two log lines that both saw the
    same token; the full 256-bit bearer must never be one of them. The
    sha256 prefix is correlation, not disclosure — it does not reconstruct
    the bearer and it is not the token's evidence digest (that one binds
    claims *and* secret; this one binds the secret alone and lives only in
    the log line that asked for it).
    """
    fragment = hashlib.sha256(bearer.encode("utf-8")).hexdigest()[:12]
    return f"<redacted bearer sha256:{fragment}>"


@dataclass(frozen=True, slots=True)
class TokenEvidence:
    """One durable-evidence row about a live token: digest and claims-bound facts.

    This is the projection the host is allowed to persist or journal about a
    token (§6.3 "store only a token identifier or digest in durable
    evidence"; §6.4 "persist hashes and bounded, redacted summaries"). It
    carries the digest — which attests claims *and* secret without
    disclosing either — plus the bounded identity facts an operator needs
    to audit a run. There is no bearer field and no way to add one: the
    bearer never touches evidence.
    """

    digest: str
    package_id: str
    package_version: str
    run_id: uuid.UUID
    correlation_id: str
    capabilities: tuple[str, ...]
    expires_at: float
    revoked: bool


class _TokenState:
    """One live token's private ledger state: the token plus its rate window.

    The bearer lives here, inside the minted token object, and nowhere else;
    the ``__repr__`` is redaction by construction — a digest prefix and the
    window size, never the secret (S105 hygiene: the state object must be
    safe to drop into any debug dump the host takes).
    """

    __slots__ = ("canonical", "hits", "token")

    def __init__(self, token: RunScopedToken) -> None:
        self.token = token
        #: The canonical claims bytes, computed ONCE at mint and reused by
        #: every digest recomputation — ``verify``'s rescan no longer re-
        #: serializes the claims per candidate per verification.
        self.canonical: bytes = token.claims.canonical()
        #: Timestamps (from the injectable clock) of this token's *successful*
        #: verifications inside the trailing window — the sliding-window state.
        self.hits: deque[float] = deque()

    def __repr__(self) -> str:
        return (
            f"_TokenState(digest={self.token.digest[:12]}..., "
            f"hits={len(self.hits)})"
        )


class TokenLedger:
    """The per-process authority over run-scoped tokens (spec §6.3).

    Implements the frozen
    :class:`~paa.pipelines.rpc_contracts.TokenVerifier` Protocol
    structurally — the pin is :func:`_as_verifier` below, checked by mypy.
    The registry is keyed by token digest and held in memory on this
    instance only; the revocation set is a set of digests that outlives the
    registry entries it names (a revoked digest can never become valid
    again, even after its token is cleaned away — though a cleaned token
    verifies as ``unknown`` regardless, because the bearer no longer
    matches anything).
    """

    def __init__(self, clock: Callable[[], float] | None = None) -> None:
        """One ledger per host process; ``clock`` is injectable for tests.

        The clock returns epoch seconds and drives both expiry and the rate
        window, so tests (and a host replaying determinism) never sleep.
        """
        self._clock = clock if clock is not None else time.time
        self._tokens: dict[str, _TokenState] = {}
        self._revoked: set[str] = set()
        #: The bearer index — ``sha256(bearer)`` → the live state that mint
        #: it. Memory-only, per-process, exactly where the bearer itself
        #: already lives (inside ``_TokenState.token``); maintained in lock
        #: step with ``_tokens`` (mint adds, ``expire_cleanup`` drops) so the
        #: lookup structure never disagrees with the registry. It is a
        #: derived view with no authority of its own: a hit still recomputes
        #: the binding digest and constant-time-compares, and a miss or
        #: mismatch refuses ``unknown`` — see :meth:`verify`.
        self._by_bearer: dict[str, _TokenState] = {}

    # -- minting -------------------------------------------------------------

    def mint(self, claims: RunScopedTokenClaims) -> RunScopedToken:
        """Issue one fresh bearer for ``claims`` and register it by digest.

        The bearer comes from the frozen contract's own default (32 random
        bytes, hex) — this module mints no second secret format. The claims
        are stored **verbatim**: no widening, no re-derivation, no
        normalization. The caller's obligations: build the claims from the
        host's ``compute_grants``/mandate path (the ledger refusing to
        widen claims does not make the ledger the authority over them) and
        never log the returned token's bearer — it is a secret, and the
        contract type's dataclass repr would print it.
        """
        token = RunScopedToken(claims)
        state = _TokenState(token)
        self._tokens[token.digest] = state
        self._by_bearer[self._bearer_index_key(token.bearer)] = state
        return token

    @staticmethod
    def _bearer_index_key(bearer: str) -> str:
        """The index key for one bearer: ``sha256(bearer)`` alone.

        The same construction :func:`redact_bearer` already uses for log
        correlation — it binds the secret alone (never the claims) and is
        preimage-resistant, so the index never carries a claim fact and can
        never authenticate on its own. Two different mints hold two
        different bearers by construction (32 fresh random bytes), so the
        key is collision-free in practice; a repeated mint with the *same*
        bearer string overwrites the entry, mirroring what the digest-keyed
        registry itself would do for identical claims.
        """
        return hashlib.sha256(bearer.encode("utf-8")).hexdigest()

    # -- verification (the frozen TokenVerifier Protocol) ---------------------

    def verify(self, bearer: str, serving_run_id: uuid.UUID) -> RunScopedTokenClaims:
        """Verify a presented bearer for ``serving_run_id``; return the claims.

        Locating the token is **by bearer index, then by recomputed digest**:
        the evidence digest binds the canonical claims *and* the bearer, so a
        presented bearer alone cannot index the registry's authoritative rows
        — but ``sha256(bearer)`` can address a *derived* lookup keyed by the
        secret alone. The index is memory-only, per-process, exactly where the
        bearer itself already lives, and holds no authority of its own: on a
        hit the ledger still recomputes the binding digest over the cached
        canonical claims bytes and constant-time-compares it through
        ``RunScopedToken.verify_digest``; a miss, a hash collision or any
        other mismatch falls through to ``unknown``. The index is maintained
        in lock step with the registry (mint adds, ``expire_cleanup`` drops),
        so a revoked token is still *found* by its bearer and keeps its named
        ``revoked`` reason — revocation does not remove the registry row, and
        the index must not narrow the refusal vocabulary.

        Verification is O(1): two hashes (the index key, the binding digest)
        and one dict lookup, independent of the live-token count; the O(n)
        rescan it replaces is still observable in the linear oracle the
        equality tests hold against. The returned claims are the minted
        frozen object itself: read-only by construction, never widened,
        never re-copied with edits. Refusals are
        :class:`~paa.pipelines.rpc_contracts.TokenVerificationError` with
        the controlled ``reason`` strings; the error text never quotes the
        presented bearer.
        """
        if not isinstance(bearer, str) or not bearer:
            raise TokenVerificationError(
                "unknown", "the presented bearer is not a non-empty string"
            )
        bearer_bytes = bearer.encode("utf-8")  # loop-invariant: encode once
        found: _TokenState | None = self._by_bearer.get(
            self._bearer_index_key(bearer)
        )
        if found is not None:
            candidate = hashlib.sha256(found.canonical + bearer_bytes).hexdigest()
            if not found.token.verify_digest(candidate):
                # A collision or a wrong entry: the index can never
                # authenticate on its own, so the miss falls through to the
                # same refusal an absent key gets.
                found = None
        if found is None:
            raise TokenVerificationError(
                "unknown", "the bearer does not match any token in this ledger"
            )
        token = found.token
        claims = token.claims
        # Scope before state: a token bound to another run is named as
        # cross_run even when it has also expired or been revoked, so the
        # recorded reason always names the scope violation (the copied- or
        # replayed-elsewhere signal) rather than a less specific state.
        if claims.run_id != serving_run_id:
            raise TokenVerificationError(
                "cross_run",
                f"claims bind run {claims.run_id}; the serving run is {serving_run_id}",
            )
        now = self._clock()
        if now >= claims.expires_at:
            raise TokenVerificationError(
                "expired",
                f"claims expired at {claims.expires_at}; the clock reads {now:.3f}",
            )
        if token.digest in self._revoked:
            raise TokenVerificationError(
                "revoked", f"token digest {token.digest} is in the revocation set"
            )
        window = found.hits
        cutoff = now - RATE_WINDOW_SECONDS
        while window and window[0] <= cutoff:
            window.popleft()
        if len(window) >= claims.rate_limit_per_min:
            raise TokenVerificationError(
                "rate_limited",
                f"{len(window)} verifications inside the trailing "
                f"{RATE_WINDOW_SECONDS:g}s window exceed rate_limit_per_min="
                f"{claims.rate_limit_per_min}",
            )
        window.append(now)
        return claims

    # -- revocation ----------------------------------------------------------

    def revoke(self, digest: str) -> bool:
        """Revoke one token by its evidence digest; True if a live token had it.

        The digest goes into the revocation set even when no live token
        carries it (idempotent), so a digest an operator revoked stays
        revoked for the ledger's lifetime.
        """
        self._revoked.add(digest)
        return digest in self._tokens

    def revoke_run(self, run_id: uuid.UUID) -> int:
        """Revoke every token whose claims bind ``run_id``; return the count.

        This is the "tokens must not survive into unrelated runs" lever for
        the run that is *ending*: the host revokes by run, not by bearer,
        so a package cannot hold a run's authority past the run.
        """
        matches = [
            digest
            for digest, state in self._tokens.items()
            if state.token.claims.run_id == run_id
        ]
        self._revoked.update(matches)
        return len(matches)

    # -- lifecycle -----------------------------------------------------------

    def expire_cleanup(self) -> int:
        """Drop registry entries whose claims have expired; return the count.

        Revoked digests survive the cleanup (they are in the revocation
        set, not the registry). Cleanup is hygiene, not enforcement: an
        expired token is refused as ``expired`` with or without it.
        """
        now = self._clock()
        stale = [
            digest
            for digest, state in self._tokens.items()
            if state.token.claims.expires_at <= now
        ]
        for digest in stale:
            # The index drops with the registry row: a cleaned token's
            # bearer must address nothing afterwards (it verifies unknown).
            state = self._tokens.pop(digest)
            self._by_bearer.pop(self._bearer_index_key(state.token.bearer), None)
        return len(stale)

    # -- evidence ------------------------------------------------------------

    def evidence_records(self) -> tuple[TokenEvidence, ...]:
        """The durable-evidence view: digest and claims-bound facts, no bearers.

        One row per live registry entry, ordered by digest for
        determinism. Revoked-but-cleaned digests appear nowhere — their
        tokens verify as ``unknown`` and the revocation set's own digests
        are the operator's record of them.
        """
        return tuple(
            TokenEvidence(
                digest=digest,
                package_id=state.token.claims.package_id,
                package_version=state.token.claims.package_version,
                run_id=state.token.claims.run_id,
                correlation_id=state.token.claims.correlation_id,
                capabilities=tuple(sorted(state.token.claims.capabilities)),
                expires_at=state.token.claims.expires_at,
                revoked=digest in self._revoked,
            )
            for digest, state in sorted(self._tokens.items())
        )

    def __repr__(self) -> str:
        """Counts only — no digest list, no claims, and no bearer by construction."""
        return (
            f"TokenLedger(live_tokens={len(self._tokens)}, "
            f"revoked_digests={len(self._revoked)})"
        )


def _as_verifier(ledger: TokenLedger) -> TokenVerifier:
    """The structural pin: :class:`TokenLedger` implements the frozen Protocol.

    Identity at runtime, checked by mypy at rest — if the ledger's
    ``verify`` signature ever drifts from
    :class:`~paa.pipelines.rpc_contracts.TokenVerifier`, this line stops
    compiling before a host can wire a drifted ledger in.
    """
    return ledger

"""The run-scoped token authority under test (spec §6.3, wave 3).

The contract types and the refusal vocabulary are frozen in
``paa.pipelines.rpc_contracts``; what this file owns is the *authority
behaviour*: mint/verify roundtrip, every refusal reason with its controlled
string, revocation scope, sliding-window rate limits on an injectable
clock, and the durable-evidence rule — digests only, never the bearer.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import FrozenInstanceError, asdict
from typing import Any

import pytest

from paa.pipelines.rpc_contracts import (
    RunScopedTokenClaims,
    TokenVerificationError,
    TokenVerifier,
)
from paa.pipelines.run_tokens import (
    RATE_WINDOW_SECONDS,
    TokenEvidence,
    TokenLedger,
    redact_bearer,
)

_RUN = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
_OTHER_RUN = uuid.UUID("00000000-0000-0000-0000-0000000000bb")

#: The real constructor, captured before any test patches the module attr.
_REAL_SHA256 = hashlib.sha256


class _Clock:
    """The injectable clock: tests move time, nothing sleeps."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def _claims(**overrides: object) -> RunScopedTokenClaims:
    fields: dict[str, object] = dict(
        package_id="pkg.demo",
        package_version="1.0.0",
        package_digest="a" * 64,
        declaration_digest="b" * 64,
        run_id=_RUN,
        correlation_id="corr-1",
        capabilities=frozenset({"think"}),
        allowed_effects=frozenset({"fs.write"}),
        allowed_subagent_manifests=frozenset({"sub.researcher"}),
        expires_at=1_000_000_000_000.0,  # far past any real clock; expiry tests override
    )
    fields.update(overrides)
    return RunScopedTokenClaims(**fields)  # type-checked construction only


def _refusal(exc: TokenVerificationError) -> str:
    return exc.reason


class TestMintAndVerify:
    """The happy path, and the no-second-authority rule."""

    def test_mint_then_verify_roundtrips_the_claims_verbatim(self) -> None:
        """verify() returns the minted frozen object itself — never a widened copy."""
        ledger = TokenLedger()
        claims = _claims()
        token = ledger.mint(claims)
        assert ledger.verify(token.bearer, _RUN) is claims
        assert claims.capabilities == frozenset({"think"})
        assert claims.allowed_effects == frozenset({"fs.write"})

    def test_the_claims_object_is_read_only_by_construction(self) -> None:
        ledger = TokenLedger()
        claims = ledger.mint(_claims()).claims
        with pytest.raises(FrozenInstanceError):
            claims.capabilities = frozenset({"admin"})

    def test_each_mint_of_the_same_claims_issues_a_fresh_bearer(self) -> None:
        ledger = TokenLedger()
        first = ledger.mint(_claims())
        second = ledger.mint(_claims())
        assert first.bearer != second.bearer
        assert first.digest != second.digest
        assert ledger.verify(first.bearer, _RUN) == ledger.verify(
            second.bearer, _RUN
        )

    def test_the_ledger_satisfies_the_frozen_verifier_protocol(self) -> None:
        """The structural pin from run_tokens._as_verifier, exercised at runtime."""
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        verifier: TokenVerifier = ledger
        assert verifier.verify(token.bearer, _RUN).correlation_id == "corr-1"

    def test_the_expiry_boundary_is_exclusive(self) -> None:
        """Valid while the clock is strictly before expires_at; expired at it."""
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(expires_at=100.0))
        clock.now = 99.999
        ledger.verify(token.bearer, _RUN)
        clock.now = 100.0
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "expired"


class TestRefusals:
    """Every reason string of the frozen vocabulary, on its named cause."""

    def test_an_unregistered_bearer_is_unknown(self) -> None:
        ledger = TokenLedger()
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify("no-such-bearer", _RUN)
        assert _refusal(excinfo.value) == "unknown"

    def test_a_bearer_from_another_ledger_is_unknown(self) -> None:
        """Registry is per-ledger-instance: tokens do not survive into other ledgers."""
        token = TokenLedger().mint(_claims())
        with pytest.raises(TokenVerificationError) as excinfo:
            TokenLedger().verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "unknown"

    def test_a_replayed_bearer_across_a_host_restart_is_unknown(self) -> None:
        """Operator lifecycle: a restarted host builds a fresh ledger — replay = unknown."""
        bearer = TokenLedger().mint(_claims()).bearer
        restarted = TokenLedger()
        with pytest.raises(TokenVerificationError) as excinfo:
            restarted.verify(bearer, _RUN)
        assert _refusal(excinfo.value) == "unknown"

    def test_an_expired_token_is_refused_as_expired(self) -> None:
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims())
        clock.now = token.claims.expires_at + 1.0
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "expired"

    def test_a_revoked_digest_is_refused_as_revoked(self) -> None:
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        assert ledger.revoke(token.digest) is True
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "revoked"

    def test_a_token_scoped_to_another_run_is_cross_run(self) -> None:
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _OTHER_RUN)
        assert _refusal(excinfo.value) == "cross_run"

    def test_cross_run_is_named_even_when_the_token_also_expired_and_revoked(self) -> None:
        """Scope before state: the recorded reason names the scope violation."""
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims())
        ledger.revoke(token.digest)
        clock.now = token.claims.expires_at + 1.0
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _OTHER_RUN)
        assert _refusal(excinfo.value) == "cross_run"

    def test_a_malformed_bearer_is_unknown_and_never_quoted(self) -> None:
        ledger = TokenLedger()
        for bearer in ("", 7):
            with pytest.raises(TokenVerificationError) as excinfo:
                ledger.verify(bearer, _RUN)
            assert _refusal(excinfo.value) == "unknown"
            assert "7" not in str(excinfo.value)


class TestRevocationScope:
    """revoke_run is the run-scoped lever; revoke is the digest lever."""

    def test_revoke_run_hits_only_its_own_run(self) -> None:
        ledger = TokenLedger()
        a = ledger.mint(_claims(run_id=_RUN))
        b = ledger.mint(_claims(run_id=_OTHER_RUN))
        assert ledger.revoke_run(_RUN) == 1
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(a.bearer, _RUN)
        assert _refusal(excinfo.value) == "revoked"
        ledger.verify(b.bearer, _OTHER_RUN)  # untouched run still verifies

    def test_revoke_run_with_no_tokens_revokes_nothing(self) -> None:
        ledger = TokenLedger()
        assert ledger.revoke_run(_RUN) == 0

    def test_revoke_of_an_unknown_digest_returns_false_but_sticks(self) -> None:
        ledger = TokenLedger()
        assert ledger.revoke("deadbeef") is False
        assert ledger.revoke("deadbeef") is False  # idempotent


class TestRateLimit:
    """The per-token sliding window, driven by the injectable clock."""

    def test_verifications_past_the_limit_are_refused_as_rate_limited(self) -> None:
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(rate_limit_per_min=2))
        ledger.verify(token.bearer, _RUN)
        ledger.verify(token.bearer, _RUN)
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "rate_limited"

    def test_the_window_slides_so_the_token_recovers(self) -> None:
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(rate_limit_per_min=1))
        ledger.verify(token.bearer, _RUN)  # the hit lands at t=0
        clock.now = RATE_WINDOW_SECONDS - 0.5  # still inside the trailing window
        with pytest.raises(TokenVerificationError):
            ledger.verify(token.bearer, _RUN)
        clock.now = RATE_WINDOW_SECONDS  # the hit slid out at exactly one window
        ledger.verify(token.bearer, _RUN)

    def test_refused_attempts_do_not_consume_the_window(self) -> None:
        """A flood of invalid attempts must not lock the token (v1 rule, pinned)."""
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(rate_limit_per_min=1))
        ledger.verify(token.bearer, _RUN)
        clock.now = 10.0
        for _ in range(5):
            with pytest.raises(TokenVerificationError) as excinfo:
                ledger.verify(token.bearer, _RUN)
            assert _refusal(excinfo.value) == "rate_limited"
        clock.now = RATE_WINDOW_SECONDS + 1.0
        ledger.verify(token.bearer, _RUN)

    def test_the_rate_limit_is_per_token(self) -> None:
        clock = _Clock()
        ledger = TokenLedger(clock)
        first = ledger.mint(_claims(rate_limit_per_min=1))
        second = ledger.mint(_claims(rate_limit_per_min=1))
        ledger.verify(first.bearer, _RUN)
        ledger.verify(second.bearer, _RUN)  # the other token's window is its own

    def test_a_revoked_token_reads_revoked_even_inside_its_rate_window(self) -> None:
        """Rate is checked last: the revocation reason wins over the window."""
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(rate_limit_per_min=1))
        ledger.verify(token.bearer, _RUN)
        with pytest.raises(TokenVerificationError):
            ledger.verify(token.bearer, _RUN)  # rate_limited
        ledger.revoke(token.digest)
        clock.now = RATE_WINDOW_SECONDS + 1.0  # window slid; revocation remains
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "revoked"


class TestLifecycle:
    """Cleanup drops expired registry entries and nothing else."""

    def test_expire_cleanup_drops_only_expired_entries(self) -> None:
        clock = _Clock()
        ledger = TokenLedger(clock)
        short = ledger.mint(_claims(expires_at=100.0))
        long = ledger.mint(_claims(expires_at=200.0))
        clock.now = 100.0  # expiry is exclusive: at expires_at it is stale
        assert ledger.expire_cleanup() == 1
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(short.bearer, _RUN)
        assert _refusal(excinfo.value) == "unknown"
        ledger.verify(long.bearer, _RUN)

    def test_a_cleaned_expired_token_is_unknown_not_expired(self) -> None:
        """After cleanup the bearer matches nothing: the reason is unknown."""
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(expires_at=50.0))
        clock.now = 60.0
        ledger.expire_cleanup()
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "unknown"

    def test_a_revoked_digest_survives_the_cleanup(self) -> None:
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(expires_at=50.0))
        ledger.revoke(token.digest)
        clock.now = 60.0
        ledger.expire_cleanup()
        assert ledger.revoke(token.digest) is False  # no longer a live token
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "unknown"


class TestBearerIndex:
    """The O(1) bearer index: constant work, no authority of its own.

    The index is a derived lookup keyed by ``sha256(bearer)``; every refusal
    reason the rescan produced must survive it unchanged (the negative
    batteries above already run through the indexed path), the located
    claims must be the same object the linear scan would locate, and the
    hash count during one verify must be constant in the live-token count.
    """

    @staticmethod
    def _counting_sha256(counter: list[int]) -> Any:
        """A hashlib.sha256 stand-in that counts constructions."""

        def construct(data: bytes = b"") -> Any:
            counter[0] += 1
            return _REAL_SHA256(data)

        return construct

    def test_one_verification_hashes_a_constant_number_of_times(self) -> None:
        """2 hashes (index key + binding digest) at N=1, 8 and 64 live tokens.

        The rescan this replaces hashed once per live token, so this count
        is the structural pin that the fix is O(1) — no timing, no flake.
        The patch is a plain save/restore of the module attribute so the
        window covers exactly one ``verify`` call.
        """
        for live in (1, 8, 64):
            ledger = TokenLedger()
            for index in range(live):
                ledger.mint(_claims(correlation_id=f"corr-{index}"))
            token = ledger.mint(_claims(correlation_id="target"))
            counter = [0]
            original = hashlib.sha256
            hashlib.sha256 = self._counting_sha256(counter)
            try:
                claims = ledger.verify(token.bearer, _RUN)
            finally:
                hashlib.sha256 = original
            assert claims.correlation_id == "target"
            assert counter[0] == 2, f"live={live}: {counter[0]} hash constructions"

    def test_a_miss_costs_one_hash_not_two(self) -> None:
        """An unregistered bearer is one index lookup and no binding digest."""
        ledger = TokenLedger()
        ledger.mint(_claims())
        counter = [0]
        original = hashlib.sha256
        hashlib.sha256 = self._counting_sha256(counter)
        try:
            with pytest.raises(TokenVerificationError) as excinfo:
                ledger.verify("never-minted", _RUN)
        finally:
            hashlib.sha256 = original
        assert _refusal(excinfo.value) == "unknown"
        assert counter[0] == 1  # the index key; no candidate was recomputed

    def test_the_index_never_authenticates_on_its_own(self) -> None:
        """A wrong state under a real bearer's key refuses as unknown.

        Hash collisions and registry/index disagreement cannot mint
        authority: the binding digest is still recomputed against the
        entry the index named, and a mismatch falls through to the same
        refusal an absent key gets.
        """
        ledger = TokenLedger()
        real = ledger.mint(_claims(correlation_id="real"))
        decoy = ledger.mint(_claims(correlation_id="decoy"))
        key = hashlib.sha256(real.bearer.encode("utf-8")).hexdigest()
        ledger._by_bearer[key] = ledger._tokens[decoy.digest]
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(real.bearer, _RUN)
        assert _refusal(excinfo.value) == "unknown"
        # restore the entry the mint wrote, and the same bearer verifies:
        ledger._by_bearer[key] = ledger._tokens[real.digest]
        assert ledger.verify(real.bearer, _RUN).correlation_id == "real"

    def test_the_indexed_lookup_agrees_with_the_linear_scan(self) -> None:
        """Outcome equality against the linear oracle the rescan used to be.

        The oracle rescans the registry, recomputes binding digests, then
        applies the same refusal precedence verify() applies (locate →
        cross_run → expired → revoked); the indexed verify must produce the
        identical outcome — the same claims object, or the same reason
        string — for every bearer in the battery, malformed ones included.
        The rate window is out of the battery (no clock motion here); its
        own behaviour is pinned by TestRateLimit above.
        """
        clock = _Clock(start=10.0)
        ledger = TokenLedger(clock)
        live = ledger.mint(_claims(correlation_id="live"))
        revoked = ledger.mint(_claims(correlation_id="revoked"))
        expired = ledger.mint(_claims(correlation_id="gone", expires_at=5.0))
        ledger.revoke(revoked.digest)

        def linear_outcome(bearer: object, run_id: uuid.UUID) -> object:
            if not isinstance(bearer, str) or not bearer:
                return "unknown"
            encoded = bearer.encode("utf-8")
            state: Any = None
            for candidate_state in ledger._tokens.values():
                digest = hashlib.sha256(candidate_state.canonical + encoded).hexdigest()
                if candidate_state.token.verify_digest(digest):
                    state = candidate_state
                    break
            if state is None:
                return "unknown"
            claims = state.token.claims
            if claims.run_id != run_id:
                return "cross_run"
            if clock.now >= claims.expires_at:
                return "expired"
            if state.token.digest in ledger._revoked:
                return "revoked"
            return claims

        cases: list[tuple[object, uuid.UUID]] = [
            (live.bearer, _RUN),
            (revoked.bearer, _RUN),
            (expired.bearer, _RUN),
            (live.bearer, _OTHER_RUN),
            ("never-minted", _RUN),
            ("", _RUN),
            (7, _RUN),
        ]
        for bearer, run_id in cases:
            expected = linear_outcome(bearer, run_id)
            if isinstance(expected, str):
                with pytest.raises(TokenVerificationError) as excinfo:
                    ledger.verify(bearer, run_id)
                assert _refusal(excinfo.value) == expected, (bearer, run_id)
            else:
                assert ledger.verify(bearer, run_id) is expected

    def test_cleanup_drops_the_index_entry_with_the_registry_row(self) -> None:
        """A cleaned token's bearer addresses nothing afterwards."""
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims(expires_at=50.0))
        clock.now = 60.0
        assert ledger.expire_cleanup() == 1
        key = hashlib.sha256(token.bearer.encode("utf-8")).hexdigest()
        assert key not in ledger._by_bearer
        with pytest.raises(TokenVerificationError) as excinfo:
            ledger.verify(token.bearer, _RUN)
        assert _refusal(excinfo.value) == "unknown"


class TestEvidence:
    """Durable evidence is digests and claims-bound facts, never the bearer."""

    def test_evidence_rows_carry_digest_and_claims_facts(self) -> None:
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        (row,) = ledger.evidence_records()
        assert row == TokenEvidence(
            digest=token.digest,
            package_id="pkg.demo",
            package_version="1.0.0",
            run_id=_RUN,
            correlation_id="corr-1",
            capabilities=("think",),
            expires_at=1_000_000_000_000.0,
            revoked=False,
        )

    def test_the_evidence_view_flips_the_revoked_flag(self) -> None:
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        ledger.revoke(token.digest)
        (row,) = ledger.evidence_records()
        assert row.revoked is True

    def test_no_bearer_hex_appears_anywhere_in_the_evidence_view(self) -> None:
        """The grep-like assertion: serialize everything; the bearer is absent."""
        ledger = TokenLedger()
        tokens = [ledger.mint(_claims(correlation_id=f"corr-{i}")) for i in range(3)]
        ledger.revoke(tokens[0].digest)
        dumped = json.dumps(
            [asdict(row) for row in ledger.evidence_records()], default=str
        )
        for token in tokens:
            assert token.bearer not in dumped
        # ...and the digests really are what got serialized:
        assert all(token.digest in dumped for token in tokens)


class TestCredentialHygiene:
    """Bearer never logged: reprs, error strings and the redaction helper."""

    def test_ledger_reprs_carry_no_bearer(self) -> None:
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        assert token.bearer not in repr(ledger)
        assert token.bearer not in str(ledger)
        assert "live_tokens=1" in repr(ledger)

    def test_every_refusal_string_carries_no_bearer(self) -> None:
        clock = _Clock()
        ledger = TokenLedger(clock)
        token = ledger.mint(_claims())
        clock.now = token.claims.expires_at + 1.0
        for bearer, run_id in (
            (token.bearer, _OTHER_RUN),
            (token.bearer, _RUN),
            ("never-minted", _RUN),
        ):
            with pytest.raises(TokenVerificationError) as excinfo:
                ledger.verify(bearer, run_id)
            assert token.bearer not in str(excinfo.value)

    def test_redact_bearer_correlates_without_disclosing(self) -> None:
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        redacted = redact_bearer(token.bearer)
        assert token.bearer not in redacted
        assert token.bearer.lower() not in redacted.lower()
        assert redacted == redact_bearer(token.bearer)  # stable for correlation
        assert redacted != redact_bearer("another-bearer")

    def test_the_private_state_repr_is_redaction_by_construction(self) -> None:
        ledger = TokenLedger()
        token = ledger.mint(_claims())
        (state,) = ledger._tokens.values()
        assert token.bearer not in repr(state)
        assert token.digest[:12] in repr(state)

"""The capture-side honest limits (W2-IMPL-02, T-106, build spec P-106).

What is pinned here
-------------------
* The per-file capture cap: ``capture_prior`` / ``capture_prior_for_delete``
  refuse a prior state larger than the cap BEFORE reading anything — a named
  :class:`~paa.effects.files.CaptureCapExceeded` carrying ``size`` and
  ``cap`` as data, and the blob store receives nothing (a spy counts the
  puts). A prior exactly at the cap is captured.
* The posture two-branch seam ``capture_prior_for_mutation``: under the cap
  the posture is not observable (both capture identically); over it, a
  rollback-required posture refuses the mutation (the named exception), any
  other posture proceeds without a captured prior and hands back the
  ``irreversible_reason`` the effect must then record.
* Symlinks are captured as links, never followed: the link itself is the
  prior state (``remove`` of the recorded link path — the target's bytes
  are never read through it), a link resolving outside the workspace hits
  the jail's fail-closed refusal, a symlink at a DELETE target is a named
  refusal (``recreate`` would materialize a regular file where a link
  lived), and a FIFO at a capture target is the non-file refusal.
* The per-path lock: writers on one resolved path serialize (no
  interleaved half-states), writers on distinct paths do not block each
  other, and two link aliases of one file share one lock (the key is the
  *resolved* path).
* Binary byte-exact capture: NUL/0xFF/high-byte content survives
  capture → mutate → restore byte-for-byte; a restore lands at the umask
  default mode, not the prior's (the recreate-only mode boundary).
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from paa.config import EffectsSettings, get_settings, reset_settings_cache
from paa.core.errors import SandboxError
from paa.effects.files import (
    CaptureCapExceeded,
    CaptureDecision,
    apply_compensation,
    capture_prior,
    capture_prior_for_delete,
    capture_prior_for_mutation,
    per_path_lock,
)
from paa.effects.spec import CompensationAction
from tests.effects.conftest import FakeBlobStore


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


#: Byte-exactness corpus: NULs, 0xFF, a UTF-16-ish high-byte pair, and a
#: lone 0x0D — no text-mode path may translate, drop or append any of them.
_BINARY_BYTES = b"\x00\xff\xfe\x00\x00\x41\x0d\x0a\xff\x00\x80\x81"


class TestTheCaptureCap:
    def test_a_prior_exactly_at_the_cap_is_captured(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "at.txt").write_bytes(b"12345678")
        spec = capture_prior(tmp_path, "at.txt", blob_store, max_bytes=8)
        assert spec.action is CompensationAction.RESTORE
        assert spec.prior_sha256 == _sha_bytes(b"12345678")
        assert blob_store.puts == [spec.prior_sha256]

    def test_over_cap_refuses_before_reading(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "big.txt").write_bytes(b"123456789")
        with pytest.raises(CaptureCapExceeded, match="exceeds the capture cap") as exc:
            capture_prior(tmp_path, "big.txt", blob_store, max_bytes=8)
        # The refusal is data, not prose to parse: size and cap as keys.
        assert exc.value.details["size"] == 9
        assert exc.value.details["cap"] == 8
        # Refused BEFORE reading: the blob store received nothing.
        assert blob_store.puts == []

    def test_over_cap_refuses_for_delete_before_reading(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "big.txt").write_bytes(b"123456789")
        with pytest.raises(CaptureCapExceeded, match="exceeds the capture cap"):
            capture_prior_for_delete(tmp_path, "big.txt", blob_store, max_bytes=8)
        assert blob_store.puts == []

    def test_a_prior_exactly_at_the_cap_is_captured_for_delete(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        """The delete vocabulary's at-cap twin (TREV-01 T-R-W2-006): a
        prior exactly AT the cap is captured — the boundary is ``>``,
        never ``>=`` — and carries the recreate vocabulary (bytes AND
        mode), not the write vocabulary."""
        (tmp_path / "at.bin").write_bytes(b"12345678")
        os.chmod(tmp_path / "at.bin", 0o640)
        spec = capture_prior_for_delete(tmp_path, "at.bin", blob_store, max_bytes=8)
        assert spec.action is CompensationAction.RECREATE
        assert spec.prior_sha256 == _sha_bytes(b"12345678")
        assert spec.prior_mode == 0o640
        assert blob_store.puts == [spec.prior_sha256]

    def test_the_cap_resolves_from_settings_by_default(
        self, tmp_path: Path, blob_store: FakeBlobStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No ``max_bytes`` argument → the configured cap governs (the
        config-key wiring, live: a settings-level cap of 6 refuses a
        7-byte prior and captures a 6-byte one)."""
        monkeypatch.setenv("PAA_EFFECTS__MAX_CAPTURE_BYTES", "6")
        reset_settings_cache()
        try:
            (tmp_path / "seven.txt").write_bytes(b"1234567")
            (tmp_path / "six.txt").write_bytes(b"123456")
            with pytest.raises(CaptureCapExceeded):
                capture_prior(tmp_path, "seven.txt", blob_store)
            spec = capture_prior(tmp_path, "six.txt", blob_store)
            assert spec.action is CompensationAction.RESTORE
            # One put for the captured prior, none for the refused one.
            assert blob_store.puts == [spec.prior_sha256]
        finally:
            reset_settings_cache()


class TestThePostureSeam:
    def test_under_the_cap_both_postures_capture_identically(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "small.txt").write_bytes(b"tiny")
        for require_rollback in (True, False):
            decision = capture_prior_for_mutation(
                tmp_path, "small.txt", blob_store,
                require_rollback=require_rollback, max_bytes=8,
            )
            assert decision.compensation is not None
            assert decision.compensation.action is CompensationAction.RESTORE
            assert decision.irreversible_reason is None

    def test_rollback_required_refuses_over_cap(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "big.txt").write_bytes(b"123456789")
        with pytest.raises(CaptureCapExceeded, match="mutation refused") as exc:
            capture_prior_for_mutation(
                tmp_path, "big.txt", blob_store,
                require_rollback=True, max_bytes=8,
            )
        assert exc.value.details["size"] == 9
        assert exc.value.details["cap"] == 8
        assert blob_store.puts == []

    def test_any_other_posture_proceeds_without_capture(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "big.txt").write_bytes(b"123456789")
        decision = capture_prior_for_mutation(
            tmp_path, "big.txt", blob_store,
            require_rollback=False, max_bytes=8,
        )
        # The two branches' other half: the effect records irreversible
        # with the named reason instead of being refused.
        assert isinstance(decision, CaptureDecision)
        assert decision.compensation is None
        assert decision.irreversible_reason is not None
        assert "capture cap exceeded (9 > 8 bytes)" in decision.irreversible_reason
        assert blob_store.puts == []

    def test_rollback_required_refuses_over_cap_for_the_delete_vocabulary(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        """The seam's ``for_delete`` twin: over the cap, the two branches
        decide identically whichever capture vocabulary the mutation
        names — a rollback-required posture refuses the DELETE too."""
        (tmp_path / "big.txt").write_bytes(b"123456789")
        with pytest.raises(CaptureCapExceeded, match="mutation refused") as exc:
            capture_prior_for_mutation(
                tmp_path, "big.txt", blob_store,
                require_rollback=True, max_bytes=8, for_delete=True,
            )
        assert exc.value.details["size"] == 9
        assert exc.value.details["cap"] == 8
        assert blob_store.puts == []

    def test_any_other_posture_proceeds_without_capture_for_the_delete_vocabulary(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "big.txt").write_bytes(b"123456789")
        decision = capture_prior_for_mutation(
            tmp_path, "big.txt", blob_store,
            require_rollback=False, max_bytes=8, for_delete=True,
        )
        assert isinstance(decision, CaptureDecision)
        assert decision.compensation is None
        assert decision.irreversible_reason is not None
        assert "capture cap exceeded (9 > 8 bytes)" in decision.irreversible_reason
        assert blob_store.puts == []

    def test_under_the_cap_for_delete_captures_recreate_identically(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        """Under the cap the posture is not observable for the delete
        vocabulary either — both branches capture the recreate spec."""
        (tmp_path / "at.bin").write_bytes(b"12345678")
        for require_rollback in (True, False):
            decision = capture_prior_for_mutation(
                tmp_path, "at.bin", blob_store,
                require_rollback=require_rollback, max_bytes=8, for_delete=True,
            )
            assert decision.compensation is not None
            assert decision.compensation.action is CompensationAction.RECREATE
            assert decision.irreversible_reason is None


class TestSymlinkSemantics:
    def test_in_jail_link_captured_as_link_not_target(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "real.txt").write_bytes(b"target bytes")
        (tmp_path / "link.txt").symlink_to(tmp_path / "real.txt")
        spec = capture_prior(tmp_path, "link.txt", blob_store)
        # The link itself is the prior state: the undo is remove of the
        # recorded link path — never a restore of the target's bytes.
        assert spec.action is CompensationAction.REMOVE
        assert spec.path == "link.txt"
        assert spec.prior_sha256 is None
        assert spec.prior_bytes_ref is None
        # The target's bytes were never read through the link.
        assert blob_store.puts == []

    def test_a_dangling_link_is_the_creation_remove(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "dangling.txt").symlink_to(tmp_path / "nowhere.txt")
        spec = capture_prior(tmp_path, "dangling.txt", blob_store)
        assert spec.action is CompensationAction.REMOVE
        assert spec.path == "dangling.txt"
        assert blob_store.puts == []

    def test_a_link_resolving_outside_the_jail_refuses(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        outside = tmp_path.parent / "outside-target.txt"
        outside.write_bytes(b"outside bytes")
        (tmp_path / "escape.txt").symlink_to(outside)
        try:
            with pytest.raises(SandboxError, match="escapes the workspace jail"):
                capture_prior(tmp_path, "escape.txt", blob_store)
            assert blob_store.puts == []
        finally:
            outside.unlink()

    def test_a_symlink_delete_target_is_a_named_refusal(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "real.txt").write_bytes(b"target bytes")
        (tmp_path / "link.txt").symlink_to(tmp_path / "real.txt")
        with pytest.raises(SandboxError, match="symlink"):
            capture_prior_for_delete(tmp_path, "link.txt", blob_store)
        assert blob_store.puts == []

    def test_the_posture_seam_composes_with_link_semantics(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "real.txt").write_bytes(b"target bytes")
        (tmp_path / "link.txt").symlink_to(tmp_path / "real.txt")
        decision = capture_prior_for_mutation(
            tmp_path, "link.txt", blob_store, require_rollback=True
        )
        assert decision.compensation is not None
        assert decision.compensation.action is CompensationAction.REMOVE
        assert decision.irreversible_reason is None
        assert blob_store.puts == []

    @pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX-only FIFO")
    def test_a_fifo_at_the_capture_target_is_the_non_file_refusal(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        os.mkfifo(tmp_path / "pipe")
        with pytest.raises(SandboxError, match="non-file"):
            capture_prior(tmp_path, "pipe", blob_store)


class TestThePerPathLock:
    def test_same_path_writers_serialize(self, tmp_path: Path) -> None:
        events: list[str] = []
        gate = threading.Barrier(2)

        def worker(tag: str) -> None:
            gate.wait()
            with per_path_lock(tmp_path, "a.txt"):
                events.append(f"enter-{tag}")
                time.sleep(0.05)
                events.append(f"exit-{tag}")

        threads = [
            threading.Thread(target=worker, args=(tag,)) for tag in ("A", "B")
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10.0)
        # Both threads raced the lock from a common barrier; the lock kept
        # their critical sections disjoint (no interleaved half-states).
        assert events in (
            ["enter-A", "exit-A", "enter-B", "exit-B"],
            ["enter-B", "exit-B", "enter-A", "exit-A"],
        )

    def test_distinct_paths_do_not_block_each_other(self, tmp_path: Path) -> None:
        acquired = threading.Event()

        def grab_other() -> None:
            with per_path_lock(tmp_path, "b.txt"):
                acquired.set()

        with per_path_lock(tmp_path, "a.txt"):
            thread = threading.Thread(target=grab_other)
            thread.start()
            # While a.txt is held, b.txt's lock is free (keyed, not global).
            assert acquired.wait(timeout=5.0), "distinct paths must not share a lock"
        thread.join(timeout=5.0)

    def test_link_aliases_share_one_lock(self, tmp_path: Path) -> None:
        (tmp_path / "real.txt").write_bytes(b"x")
        (tmp_path / "alias.txt").symlink_to(tmp_path / "real.txt")
        acquired = threading.Event()

        def grab_real() -> None:
            with per_path_lock(tmp_path, "real.txt"):
                acquired.set()

        with per_path_lock(tmp_path, "alias.txt"):
            thread = threading.Thread(target=grab_real)
            thread.start()
            # The alias resolves to the same key: the second acquirer waits
            # for the first's critical section to end.
            assert not acquired.wait(timeout=0.3), "aliases must share one lock"
        thread.join(timeout=5.0)
        assert acquired.is_set()


class TestBinaryByteExactness:
    def test_binary_capture_restores_byte_exact(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        (tmp_path / "blob.bin").write_bytes(_BINARY_BYTES)
        spec = capture_prior(tmp_path, "blob.bin", blob_store)
        assert spec.prior_sha256 == _sha_bytes(_BINARY_BYTES)
        # Mutate, then compensate: the prior bytes return byte-for-byte.
        (tmp_path / "blob.bin").write_bytes(b"clobbered")
        outcome = apply_compensation(tmp_path, spec, blob_store)
        assert outcome.outcome == "restored"
        restored = (tmp_path / "blob.bin").read_bytes()
        assert restored == _BINARY_BYTES
        assert _sha_bytes(restored) == spec.prior_sha256

    def test_a_restored_mode_is_the_umask_default_not_the_prior(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        """The mode boundary: only ``recreate`` carries a mode — a
        ``restore`` lands at the umask default, exactly like a fresh
        ``write_bytes`` (pinned so nobody reads "byte-exact" as
        mode-exact)."""
        (tmp_path / "mode.txt").write_bytes(b"prior")
        os.chmod(tmp_path / "mode.txt", 0o640)
        spec = capture_prior(tmp_path, "mode.txt", blob_store)
        (tmp_path / "mode.txt").unlink()
        (tmp_path / "fresh.txt").write_bytes(b"fresh")
        apply_compensation(tmp_path, spec, blob_store)
        restored_mode = stat.S_IMODE((tmp_path / "mode.txt").stat().st_mode)
        fresh_mode = stat.S_IMODE((tmp_path / "fresh.txt").stat().st_mode)
        assert restored_mode == fresh_mode


class TestTheCapConfig:
    def test_the_default_cap_is_one_mebibyte(self) -> None:
        assert EffectsSettings().max_capture_bytes == 1_048_576

    @pytest.mark.parametrize("bad", [0, -1])
    def test_a_non_positive_cap_is_refused(self, bad: int) -> None:
        with pytest.raises(ValidationError):
            EffectsSettings(max_capture_bytes=bad)

    def test_the_cap_wires_from_the_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_EFFECTS__MAX_CAPTURE_BYTES", "6")
        reset_settings_cache()
        try:
            assert get_settings().effects.max_capture_bytes == 6
        finally:
            reset_settings_cache()

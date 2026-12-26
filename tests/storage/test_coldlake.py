"""Cold lake tests — content-addressed storage, signal intake, artifact archival.

Everything here is byte-oriented on purpose. ``Path.write_text``/``read_text``
translate ``\\n`` to ``\\r\\n`` on Windows, so a file's on-disk sha256 would not
match the digest of the string it was written from, and every content-addressing
assertion would fail for a reason that has nothing to do with the code under
test. ``write_bytes``/``read_bytes`` throughout.
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import io
import json
import os
import pathlib
import threading
import time
from pathlib import Path

import pytest
import zstandard

from paa.core.errors import StorageError
from paa.storage.coldlake import (
    ArtifactArchive,
    BlobRef,
    ContentAddressedStore,
    SignalRepository,
)
from paa.storage.coldlake.cas import STAGING_GRACE_SECONDS, export_to_file
from paa.storage.coldlake.errors import BlobFailure, MalformedRequest, NotFound
from paa.storage.relational.database import Database

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

#: Deliberately tiny so "larger than one chunk" costs kilobytes, not megabytes.
CHUNK = 1024


@pytest.fixture
def cas(tmp_path: Path) -> ContentAddressedStore:
    return ContentAddressedStore(tmp_path / "cold_lake", zstd_level=3, chunk_size=CHUNK)


@pytest.fixture
def signals(db: Database, cas: ContentAddressedStore) -> SignalRepository:
    # A 64-byte threshold keeps the "oversized payload" fixtures readable while
    # exercising exactly the same offload path a 40 MB attachment would take.
    return SignalRepository(db, cas, inline_threshold_bytes=64)


@pytest.fixture
def artifacts(db: Database, cas: ContentAddressedStore) -> ArtifactArchive:
    return ArtifactArchive(db, cas)


class CountingReader(io.RawIOBase):
    """A stream that records how large each read request was.

    This is how "streams in chunks" gets *proved* rather than asserted about:
    if the implementation ever slurped the whole payload, ``max_read`` would
    equal the payload size instead of the chunk size.
    """

    def __init__(self, payload: bytes) -> None:
        self._buffer = io.BytesIO(payload)
        self.reads: list[int] = []

    def read(self, size: int = -1) -> bytes:  # type: ignore[override]
        chunk = self._buffer.read(size)
        self.reads.append(size)
        return chunk

    @property
    def max_read(self) -> int:
        return max(self.reads) if self.reads else 0


def blob_files(cas: ContentAddressedStore) -> list[Path]:
    """Every file actually sitting in the blob tree."""
    return sorted(p for p in (cas.root / "blobs").rglob("*") if p.is_file())


def corrupt_in_place(path: Path, replacement: bytes = b"tampered content") -> None:
    """Replace a blob's bytes with a *valid* zstd frame of different content.

    Writing garbage would be caught by the decompressor, which proves nothing
    about hash verification. A well-formed frame decompresses cleanly and can
    only be caught by checking the digest — which is the guarantee under test.
    """
    path.write_bytes(zstandard.ZstdCompressor(level=3).compress(replacement))


# ---------------------------------------------------------------------------
# CAS — round-trip and addressing
# ---------------------------------------------------------------------------


def test_put_and_get_roundtrip(cas: ContentAddressedStore) -> None:
    payload = b'{"channel": "email", "body": "hello"}'
    ref = cas.put(payload)

    assert ref.sha256 == hashlib.sha256(payload).hexdigest()
    assert ref.size_bytes == len(payload)
    assert ref.uri == f"cas://{ref.sha256}"
    assert cas.get(ref.sha256) == payload
    assert cas.exists(ref.sha256)


def test_hash_is_taken_over_raw_not_compressed_bytes(tmp_path: Path) -> None:
    """A blob's address must not depend on the zstd level that wrote it.

    Otherwise re-compressing the archive would rename every blob in it, and
    every ``blob_uri`` in the database would dangle.
    """
    payload = b"x" * 4096
    low = ContentAddressedStore(tmp_path / "low", zstd_level=1)
    high = ContentAddressedStore(tmp_path / "high", zstd_level=19)

    assert low.put(payload).sha256 == high.put(payload).sha256


def test_identical_content_deduplicates(cas: ContentAddressedStore) -> None:
    """Content addressing means dedup is free — same bytes, one blob, no bookkeeping."""
    payload = b"the same attachment on twenty different emails"

    first = cas.put(payload)
    second = cas.put(payload)

    assert first.sha256 == second.sha256
    assert len(blob_files(cas)) == 1
    assert cas.get(first.sha256) == payload


def test_different_content_does_not_collide(cas: ContentAddressedStore) -> None:
    a = cas.put(b"payload one")
    b = cas.put(b"payload two")

    assert a.sha256 != b.sha256
    assert len(blob_files(cas)) == 2
    assert cas.get(a.sha256) == b"payload one"
    assert cas.get(b.sha256) == b"payload two"


def test_blob_path_is_fanned_out(cas: ContentAddressedStore) -> None:
    """Two levels of fan-out keep any one directory small on NTFS."""
    ref = cas.put(b"anything")
    stored = blob_files(cas)[0]

    assert stored.parent.name == ref.sha256[2:4]
    assert stored.parent.parent.name == ref.sha256[:2]
    assert stored.name == f"{ref.sha256}.zst"


def test_uncompressed_blobs_roundtrip(cas: ContentAddressedStore) -> None:
    payload = b"already-compressed bytes gain nothing from zstd"
    ref = cas.put(payload, compress=False)

    assert blob_files(cas)[0].suffix == ".bin"
    assert cas.get(ref.sha256) == payload
    assert cas.stat(ref.sha256) is not None


# ---------------------------------------------------------------------------
# CAS — corruption detection
# ---------------------------------------------------------------------------


def test_corrupted_blob_fails_hash_verification(cas: ContentAddressedStore) -> None:
    """The worst failure mode this layer has: silent bit-rot in the archive."""
    ref = cas.put(b"the original, authoritative payload")
    corrupt_in_place(blob_files(cas)[0])

    with pytest.raises(StorageError) as excinfo:
        cas.get(ref.sha256)

    assert "hash verification" in str(excinfo.value)
    assert excinfo.value.substrate == "cas"
    assert excinfo.value.details["expected"] == ref.sha256


def test_unreadable_frame_is_reported_as_a_storage_error(cas: ContentAddressedStore) -> None:
    """Truncation and scrambling surface as StorageError, not a codec exception."""
    ref = cas.put(b"a payload that will be mangled")
    blob_files(cas)[0].write_bytes(b"not a zstd frame at all")

    with pytest.raises(StorageError):
        cas.get(ref.sha256)


def test_streamed_read_detects_corruption_at_the_end(cas: ContentAddressedStore) -> None:
    """Streaming cannot verify up front, but it must still refuse to stay silent."""
    payload = b"y" * (CHUNK * 4)
    ref = cas.put(payload)
    corrupt_in_place(blob_files(cas)[0], b"z" * (CHUNK * 4))

    with pytest.raises(StorageError, match="hash verification"):
        b"".join(cas.get_stream(ref.sha256))


def test_missing_blob_raises(cas: ContentAddressedStore) -> None:
    absent = hashlib.sha256(b"never stored").hexdigest()

    assert not cas.exists(absent)
    assert cas.stat(absent) is None
    with pytest.raises(StorageError, match="not found"):
        cas.get(absent)


def test_digest_shaped_like_a_path_is_refused(cas: ContentAddressedStore) -> None:
    """A digest becomes directory components, so traversal must die at the door."""
    for hostile in ("../../etc/passwd", "..", "a" * 63, "g" * 64, ""):
        with pytest.raises(StorageError):
            cas.get(hostile)


def test_export_to_file_reports_an_uncreatable_destination_in_the_vocabulary(
    cas: ContentAddressedStore, tmp_path: Path
) -> None:
    """Every filesystem operation in export_to_file sits inside the boundary.

    The destination directory's creation used to run *before* the try, so a
    parent that could not be created escaped as a raw ``OSError`` — outside
    the error vocabulary every other failure in this layer is translated
    into.
    """
    ref = cas.put(b"payload to export")
    blocker = tmp_path / "blocked"
    blocker.write_bytes(b"a file where a directory should be")

    with pytest.raises(StorageError) as excinfo:
        export_to_file(cas, ref.sha256, blocker / "out.bin")
    assert isinstance(excinfo.value.__cause__, OSError)


# ---------------------------------------------------------------------------
# CAS — streaming
# ---------------------------------------------------------------------------


def test_put_stream_reads_in_chunks(cas: ContentAddressedStore) -> None:
    """Never load a whole payload: the source is only ever asked for one chunk."""
    payload = b"".join(bytes([i % 256]) * CHUNK for i in range(12))  # 12 KiB, 12x chunk
    reader = CountingReader(payload)

    ref = cas.put_stream(reader)  # type: ignore[arg-type]

    assert ref.sha256 == hashlib.sha256(payload).hexdigest()
    assert ref.size_bytes == len(payload)
    assert reader.max_read == CHUNK, "payload was slurped instead of streamed"
    assert len(reader.reads) > 1
    assert cas.get(ref.sha256) == payload


def test_get_stream_yields_multiple_chunks(cas: ContentAddressedStore) -> None:
    payload = b"".join(bytes([i % 256]) * CHUNK for i in range(8))
    ref = cas.put(payload)

    chunks = list(cas.get_stream(ref.sha256))

    assert len(chunks) > 1, "a payload of 8 chunks came back in one piece"
    assert max(len(c) for c in chunks) <= CHUNK
    assert b"".join(chunks) == payload


def test_put_stream_deduplicates_against_put(cas: ContentAddressedStore) -> None:
    """Both write paths must agree on an address, or dedup silently stops working."""
    payload = b"identical content, two different code paths" * 100

    inline = cas.put(payload)
    streamed = cas.put_stream(io.BytesIO(payload))

    assert inline.sha256 == streamed.sha256
    assert len(blob_files(cas)) == 1


def test_put_stream_size_hint_is_checked(cas: ContentAddressedStore) -> None:
    """A wrong hint is a caller bug; storing the blob anyway would bake it in."""
    with pytest.raises(StorageError, match="declared size"):
        cas.put_stream(io.BytesIO(b"twelve bytes"), size=999)


def test_writes_fsync_the_staging_file_before_the_rename(
    cas: ContentAddressedStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The crash invariant needs the data blocks on disk before the rename.

    ``os.replace`` is atomic, but on a journaled filesystem the rename can be
    made durable while the renamed file's data blocks are not yet flushed —
    leaving a truncated or empty file at a *valid* content address, the one
    state the staging discipline promises cannot happen. The staging file is
    therefore fsynced before every rename, in both write paths.
    """
    fsyncs = {"n": 0}
    real_fsync = os.fsync

    def counting_fsync(fd: int) -> None:
        fsyncs["n"] += 1
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", counting_fsync)
    try:
        cas.put(b"committed through _commit")
        cas.put_stream(io.BytesIO(b"streamed through put_stream"))
    finally:
        monkeypatch.undo()

    assert fsyncs["n"] >= 2, "the rename ran without an fsync of the staging file"
    streamed = cas.put_stream(io.BytesIO(b"dedup probe"))
    assert cas.get(streamed.sha256) == b"dedup probe"


def test_put_stream_leaves_no_staging_files(cas: ContentAddressedStore) -> None:
    """A crash is the only thing allowed to leave staging behind — not this path."""
    cas.put_stream(io.BytesIO(b"payload"), size=7)
    with pytest.raises(StorageError):
        cas.put_stream(io.BytesIO(b"payload"), size=999)

    assert list((cas.root / "staging").glob("*.part")) == []


def test_put_stream_blames_a_codec_failure_on_the_substrate_even_with_a_hint(
    cas: ContentAddressedStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``ZstdError`` is the caller's size mistake only when the bytes disagree.

    The hint makes the failure a ``MalformedRequest`` only when the bytes
    actually read disagree with it. The codec failing with every byte already
    handed to it — an allocation failure inside the compressor, say — is the
    substrate failing, and reporting that as a malformed request would point
    the caller at their own ``size`` for something that is not theirs and does
    not fail identically on a retry.
    """

    class _FailingWriter:
        def write(self, chunk: bytes) -> int:
            raise zstandard.ZstdError("allocation failed inside the codec")

        def __enter__(self) -> _FailingWriter:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

    class _FailingCompressor:
        """Duck-typed stand-in for ``ZstdCompressor``.

        Not a subclass: zstandard's types are C extension types with
        non-standard GC semantics, and a segfault under the interpreter's
        garbage collector is not a result, whatever it proves.
        """

        def __init__(self, level: int) -> None:
            self.level = level

        def stream_writer(self, sink: object, size: int, closefd: bool) -> _FailingWriter:
            return _FailingWriter()

    monkeypatch.setattr(zstandard, "ZstdCompressor", _FailingCompressor)

    # 12 bytes are read (one chunk) before the codec raises, so the bytes
    # read agree with the hint: the mismatch clause must not fire.
    with pytest.raises(StorageError, match="could not be compressed") as caught:
        cas.put_stream(io.BytesIO(b"twelve bytes"), size=12)

    assert isinstance(caught.value, BlobFailure)
    assert not isinstance(caught.value, MalformedRequest)


def test_put_stream_reports_a_source_read_failure_as_a_payload_read(
    cas: ContentAddressedStore,
) -> None:
    """The caller's stream failing is not the blob substrate failing.

    An ``OSError`` raised by the *source* — a host file that vanished
    mid-stream — used to fall into ``put_stream``'s staging-write handler
    and surface as ``NotFound("blob not found")`` with the staging path
    blamed: the vocabulary's judgement that the *archive* is missing a blob,
    made about a payload the archive never even saw.
    """

    class _DyingSource(io.RawIOBase):
        def read(self, size: int = -1) -> bytes:
            raise OSError(errno.ENOENT, "host file vanished")

    with pytest.raises(StorageError, match="payload source could not be read") as caught:
        cas.put_stream(_DyingSource())  # type: ignore[arg-type]

    assert caught.value.details.get("op") == "read"
    assert not isinstance(caught.value, NotFound), (
        "the archive was blamed for a host-file read"
    )


def test_delete_answers_false_when_the_blob_vanishes_mid_delete(
    cas: ContentAddressedStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The already-deleted race is a ``False``, not the ``NotFound`` translation.

    A concurrent ``delete()`` or GC sweep can remove the blob between the
    lookup and the ``unlink``. The contract — "a blob that is not there is
    not an error; the answer is False" — makes that a ``False``, while the
    ``OSError`` translation would raise ``NotFound`` for an unlink that, in
    effect, succeeded (someone else did it).
    """
    ref = cas.put(b"delete-race")
    real_unlink = Path.unlink

    def vanishing_unlink(self: Path, missing_ok: bool = False) -> None:
        if self.suffix == ".zst" and "blobs" in self.parts:
            raise FileNotFoundError(errno.ENOENT, "gone", str(self))
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", vanishing_unlink)
    try:
        assert cas.delete(ref.sha256) is False
    finally:
        monkeypatch.undo()


def test_clear_staging_spares_a_part_file_an_in_flight_write_is_using(
    cas: ContentAddressedStore,
) -> None:
    """The sweep's contract is 'abandoned by a crash', not 'open right now'.

    A ``.part`` younger than :data:`STAGING_GRACE_SECONDS` may belong to an
    in-flight ``put_stream``: on POSIX the unlink would succeed under the
    open handle and the writer's own ``stat`` of the scratch file would then
    fail, turning a healthy write into ``NotFound("blob not found")``. Only
    a ``.part`` past the grace period is swept.
    """
    young = cas.root / "staging" / "in-flight.part"
    old = cas.root / "staging" / "abandoned.part"
    young.write_bytes(b"being written right now")
    old.write_bytes(b"left behind by a crash")
    aged = time.time() - STAGING_GRACE_SECONDS - 60
    os.utime(old, (aged, aged))

    removed = cas.clear_staging()

    assert removed == 1
    assert young.exists(), "the sweep deleted a staging file an in-flight write owns"
    assert not old.exists()


# ---------------------------------------------------------------------------
# CAS — metadata
# ---------------------------------------------------------------------------


def test_stat_reports_both_sizes(cas: ContentAddressedStore) -> None:
    payload = b"a" * 8192  # compresses hard, so the two sizes clearly differ
    ref = cas.put(payload)

    stat = cas.stat(ref.sha256)

    assert stat is not None
    assert stat.size_bytes == 8192
    assert stat.compressed_bytes < stat.size_bytes
    assert stat.compression_ratio < 1.0
    assert stat.uri == ref.uri


def test_stat_recovers_size_when_the_frame_declares_none(cas: ContentAddressedStore) -> None:
    """A streamed write without a hint has no declared size; stat must still be right.

    This is the fallback path that counts by decompressing, and it is the one
    that silently returns nonsense if it regresses.
    """
    payload = b"b" * (CHUNK * 3)
    ref = cas.put_stream(io.BytesIO(payload))  # no size hint

    stat = cas.stat(ref.sha256)

    assert stat is not None
    assert stat.size_bytes == len(payload)


def test_iter_blobs_and_total_bytes(cas: ContentAddressedStore) -> None:
    refs = [cas.put(f"payload number {i}".encode()) for i in range(5)]

    listed = list(cas.iter_blobs())

    assert {r.sha256 for r in listed} == {r.sha256 for r in refs}
    assert [r.sha256 for r in listed] == sorted(r.sha256 for r in listed)
    # total_bytes is the on-disk (compressed) footprint.
    assert cas.total_bytes() == sum(r.compressed_bytes for r in listed)


def test_total_bytes_tolerates_a_file_vanished_mid_sweep(
    cas: ContentAddressedStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file deleted between the listing and the stat makes the total approximate.

    The GC sweep can delete a blob while a caller is walking the archive.
    ``total_bytes`` used to raise ``NotFound`` on exactly that race — the
    race its own comment calls tolerable — while the sibling enumerator
    ``iter_blobs`` tolerated it. Now the vanished file is skipped and the
    caller walking the archive for a report gets a number, not a crash.
    """
    cas.put(b"alpha payload")
    cas.put(b"beta payload")
    victim = blob_files(cas)[0]

    real_stat = pathlib.Path.stat
    calls = {"n": 0}

    def flaky_stat(self: pathlib.Path, *args: object, **kwargs: object) -> object:
        if self == victim:
            calls["n"] += 1
            if calls["n"] >= 2:
                # The first stat is the listing's is_file(); the second is
                # the size stat the sweep races on.
                victim.unlink(missing_ok=True)
                raise FileNotFoundError(errno.ENOENT, "no such file", str(self))
        return real_stat(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(pathlib.Path, "stat", flaky_stat)
    try:
        total = cas.total_bytes()
    finally:
        monkeypatch.undo()

    assert calls["n"] >= 2, "the race window was never exercised"
    remaining = sum(p.stat().st_size for p in blob_files(cas))
    assert total == remaining


def test_delete_removes_a_blob(cas: ContentAddressedStore) -> None:
    ref = cas.put(b"transient payload")

    assert cas.delete(ref.sha256) is True
    assert not cas.exists(ref.sha256)
    assert cas.delete(ref.sha256) is False  # idempotent, not an error


def test_blobref_uri_parsing() -> None:
    digest = hashlib.sha256(b"x").hexdigest()

    assert BlobRef.parse_uri(f"cas://{digest}") == digest
    for hostile in ("http://example.com/x", f"cas://{digest[:10]}", digest):
        with pytest.raises(StorageError):
            BlobRef.parse_uri(hostile)


# ---------------------------------------------------------------------------
# Signals — intake and idempotency
# ---------------------------------------------------------------------------


async def test_record_and_get_roundtrip(signals: SignalRepository) -> None:
    signal = (await signals.record("email", {"subject": "hello", "from": "a@b.c"}, "msg-1")).signal

    fetched = await signals.get(signal.id)

    assert fetched is not None
    assert fetched.channel == "email"
    assert fetched.external_id == "msg-1"
    assert fetched.sync_status == "unprocessed"
    assert await signals.payload_json(fetched) == {"subject": "hello", "from": "a@b.c"}
    assert await signals.verify_payload(fetched)


async def test_record_is_idempotent_on_channel_and_external_id(
    signals: SignalRepository, db: Database
) -> None:
    """A webhook retry and a poller replay must not file the same event twice."""
    first = await signals.record("email", {"n": 1}, "msg-1")
    second = await signals.record("email", {"n": 2}, "msg-1")

    assert first.created is True
    assert second.created is False
    assert second.signal.id == first.signal.id
    # The incumbent wins: the payload is *not* overwritten by the replay.
    assert await signals.payload_json(second.signal) == {"n": 1}
    assert await db.fetch_value("SELECT COUNT(*) FROM cold_lake_signals") == 1


async def test_concurrent_records_of_one_event_split_the_created_flag(
    signals: SignalRepository, db: Database
) -> None:
    """Two deliveries of one event racing: exactly one insert wins (#292).

    Both calls pass the pre-check before either INSERT lands, so the loser
    is arbitrated by the unique index — the outcome the ``created`` flag
    exists to report. Whatever the interleaving, one call must learn it
    wrote the row and the other must learn it was beaten, because the flag
    is derived from the insert outcome rather than from a caller-side
    pre-read both calls can pass.
    """
    first, second = await asyncio.gather(
        signals.record("email", {"n": 1}, "race-1"),
        signals.record("email", {"n": 2}, "race-1"),
    )

    assert {first.created, second.created} == {True, False}
    assert first.signal.id == second.signal.id
    assert await db.fetch_value("SELECT COUNT(*) FROM cold_lake_signals") == 1


async def test_same_external_id_on_another_channel_is_distinct(
    signals: SignalRepository,
) -> None:
    """The key is (channel, external_id) — ids are only unique within a channel."""
    email = (await signals.record("email", {"n": 1}, "shared-id")).signal
    slack = (await signals.record("slack", {"n": 2}, "shared-id")).signal

    assert email.id != slack.id


async def test_signals_without_an_external_id_are_never_deduplicated(
    signals: SignalRepository, db: Database
) -> None:
    """No key means no claim of sameness; two identical payloads are two events."""
    a = await signals.record("cron", {"tick": True})
    b = await signals.record("cron", {"tick": True})

    assert a.created is True
    assert b.created is True
    assert a.signal.id != b.signal.id
    assert await db.fetch_value("SELECT COUNT(*) FROM cold_lake_signals") == 2


async def test_record_rejects_non_json_payloads(signals: SignalRepository) -> None:
    with pytest.raises(StorageError, match="not valid JSON"):
        await signals.record("email", "this is not json")
    with pytest.raises(StorageError, match="UTF-8"):
        await signals.record("email", b"\xff\xfe binary")


async def test_string_payloads_are_stored_verbatim(signals: SignalRepository) -> None:
    """Raw history means byte-identical: no re-encoding, no key reordering."""
    raw = '{"z": 1, "a": 2}'
    signal = (await signals.record("webhook", raw)).signal

    assert signal.raw_payload == raw


# ---------------------------------------------------------------------------
# Signals — payload offload
# ---------------------------------------------------------------------------


async def test_oversized_payload_goes_to_the_cas(
    signals: SignalRepository, cas: ContentAddressedStore, db: Database
) -> None:
    """A big payload must leave the row, or every unprocessed-poll drags it along."""
    body = "x" * 5000
    signal = (await signals.record("email", {"body": body}, "big-1")).signal

    assert signal.is_offloaded
    assert signal.blob_uri is not None
    # The row keeps a pointer, not the payload.
    assert len(signal.raw_payload) < 200
    assert body not in signal.raw_payload
    assert json.loads(signal.raw_payload)["_cas_uri"] == signal.blob_uri

    stored_row = await db.fetch_one(
        "SELECT raw_payload, blob_uri FROM cold_lake_signals WHERE id = ?", (signal.id,)
    )
    assert stored_row is not None
    assert body not in stored_row["raw_payload"]
    assert stored_row["blob_uri"] == signal.blob_uri

    # And the real payload is intact behind the pointer.
    assert await signals.payload_json(signal) == {"body": body}
    assert cas.exists(BlobRef.parse_uri(signal.blob_uri))


async def test_content_hash_is_the_cas_address(signals: SignalRepository) -> None:
    """One value identifies the payload in the row and in the blob store."""
    signal = (await signals.record("email", {"body": "y" * 5000}, "big-2")).signal

    assert signal.blob_uri is not None
    assert BlobRef.parse_uri(signal.blob_uri) == signal.content_hash


async def test_small_payloads_stay_inline(signals: SignalRepository) -> None:
    signal = (await signals.record("email", {"n": 1}, "small-1")).signal

    assert not signal.is_offloaded
    assert signal.blob_uri is None
    assert await signals.payload_json(signal) == {"n": 1}


async def test_identical_oversized_payloads_share_one_blob(
    signals: SignalRepository, cas: ContentAddressedStore
) -> None:
    body = {"body": "z" * 5000}
    first = (await signals.record("email", body, "dup-1")).signal
    second = (await signals.record("email", body, "dup-2")).signal

    assert first.id != second.id
    assert first.blob_uri == second.blob_uri
    assert len(blob_files(cas)) == 1


# ---------------------------------------------------------------------------
# Signals — lifecycle
# ---------------------------------------------------------------------------


async def test_claim_unprocessed_is_exclusive(signals: SignalRepository) -> None:
    """Two pollers must never both believe they own a signal."""
    for i in range(3):
        await signals.record("email", {"n": i}, f"msg-{i}")

    claimed = await signals.claim_unprocessed(limit=2)
    remaining = await signals.claim_unprocessed(limit=10)

    assert len(claimed) == 2
    assert all(s.sync_status == "processing" for s in claimed)
    assert len(remaining) == 1
    assert {s.id for s in claimed}.isdisjoint({s.id for s in remaining})
    assert await signals.claim_unprocessed(limit=10) == []


async def test_record_offloads_the_cas_put_to_a_worker_thread(
    signals: SignalRepository, cas: ContentAddressedStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The blocking CAS put inside the ``record`` coroutine runs off the loop.

    ``record`` runs on the shared server loop (the API, MCP server and chat
    loop all await it), and an offloaded payload's put is 1-3 blocking network
    round trips on the S3 backend — so the put goes to a worker thread, the
    way the BlobStore contract tells event-loop callers to drive it.
    """
    real_put = cas.put
    loop_thread = threading.current_thread()

    def probing_put(payload: bytes) -> object:
        assert threading.current_thread() is not loop_thread, (
            "cas.put ran on the event loop thread"
        )
        return real_put(payload)

    monkeypatch.setattr(cas, "put", probing_put)

    big = "x" * 65  # one byte over the 64-byte inline threshold
    signal = (await signals.record("email", {"body": big})).signal

    assert signal.blob_uri is not None


async def test_payload_bytes_offloads_the_cas_get_to_a_worker_thread(
    signals: SignalRepository, cas: ContentAddressedStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The blocking CAS read inside ``payload_bytes`` runs off the loop.

    Reading an offloaded payload through the CAS is hash-verified on every
    read — and deliberately synchronous. The repository wraps the read in
    ``asyncio.to_thread`` itself, so one oversized payload cannot stall every
    concurrent request on the loop for the duration of the fetch.
    """
    big = "y" * 65
    signal = (await signals.record("email", {"body": big})).signal
    real_get = cas.get
    loop_thread = threading.current_thread()

    def probing_get(digest: str) -> bytes:
        assert threading.current_thread() is not loop_thread, (
            "cas.get ran on the event loop thread"
        )
        return real_get(digest)

    monkeypatch.setattr(cas, "get", probing_get)

    assert await signals.payload_bytes(signal) == json.dumps(
        {"body": big}, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


async def test_claim_unprocessed_returns_only_the_rows_it_flipped(
    signals: SignalRepository, db: Database
) -> None:
    """The claim's UPDATE is guarded: a row a racer won is not claimed again.

    On the server substrate the claim transaction runs under READ COMMITTED
    with no row locks, so a racer can flip a row between this claimer's
    SELECT and its UPDATE; an unguarded ``WHERE id IN (...)`` would re-mark
    the racer's rows and return them as claimed too — the duplicated-memory
    failure the docstring warns about. The flip is therefore guarded by the
    status itself and reports exactly the rows it flipped (``RETURNING id``);
    here the same machinery is exercised by pre-flipping one row behind the
    runtime's back before claiming.
    """
    first = (await signals.record("email", {"n": 1}, "msg-1")).signal
    second = (await signals.record("email", {"n": 2}, "msg-2")).signal
    third = (await signals.record("email", {"n": 3}, "msg-3")).signal

    # A racer has already claimed ``second`` before this claimer looks.
    await db.execute(
        "UPDATE cold_lake_signals SET sync_status = 'processing' WHERE id = ?",
        (second.id,),
    )

    claimed = await signals.claim_unprocessed(limit=10)

    assert {s.id for s in claimed} == {first.id, third.id}
    assert all(s.sync_status == "processing" for s in claimed)
    statuses = await db.fetch_all("SELECT id, sync_status FROM cold_lake_signals")
    assert {str(row["id"]): row["sync_status"] for row in statuses} == {
        first.id: "processing",
        second.id: "processing",
        third.id: "processing",
    }


async def test_claim_takes_the_oldest_first(signals: SignalRepository) -> None:
    ordered = [(await signals.record("email", {"n": i}, f"msg-{i}")).signal for i in range(3)]

    claimed = await signals.claim_unprocessed(limit=3)

    assert [s.id for s in claimed] == [s.id for s in ordered]


async def test_mark_processed(signals: SignalRepository) -> None:
    signal = (await signals.record("email", {"n": 1}, "msg-1")).signal
    await signals.claim_unprocessed(limit=1)

    assert await signals.mark_processed(signal.id) is True

    fetched = await signals.get(signal.id)
    assert fetched is not None
    assert fetched.sync_status == "processed"
    assert fetched.processed_at is not None


async def test_mark_malformed_keeps_the_payload_and_the_reason(
    signals: SignalRepository,
) -> None:
    """A malformed signal is exactly the input a future parser fix needs."""
    signal = (await signals.record("email", {"n": 1}, "msg-1")).signal

    assert await signals.mark_malformed(signal.id, "no subject field") is True

    fetched = await signals.get(signal.id)
    assert fetched is not None
    assert fetched.sync_status == "malformed"
    assert fetched.error_detail == "no subject field"
    assert await signals.payload_json(fetched) == {"n": 1}


async def test_release_returns_a_claim_to_the_pool(signals: SignalRepository) -> None:
    signal = (await signals.record("email", {"n": 1}, "msg-1")).signal
    await signals.claim_unprocessed(limit=1)

    assert await signals.release(signal.id) is True
    assert [s.id for s in await signals.claim_unprocessed(limit=1)] == [signal.id]


async def test_status_transitions_on_a_missing_signal_report_no_change(
    signals: SignalRepository,
) -> None:
    assert await signals.mark_processed("nonexistent") is False
    assert await signals.mark_malformed("nonexistent", "boom") is False


async def test_iter_by_channel_filters_and_orders(signals: SignalRepository) -> None:
    for i in range(3):
        await signals.record("email", {"n": i}, f"email-{i}")
    await signals.record("slack", {"n": 99}, "slack-0")
    await signals.mark_processed((await signals.get_by_external_id("email", "email-0")).id)  # type: ignore[union-attr]

    everything = [s async for s in signals.iter_by_channel("email")]
    processed = [s async for s in signals.iter_by_channel("email", status="processed")]
    oldest_first = [s async for s in signals.iter_by_channel("email", newest_first=False)]

    assert len(everything) == 3
    assert all(s.channel == "email" for s in everything)
    assert [s.external_id for s in processed] == ["email-0"]
    assert [s.id for s in oldest_first] == [s.id for s in reversed(everything)]


# ---------------------------------------------------------------------------
# Signals — the session column and the session-scoped window (#107)
# ---------------------------------------------------------------------------


async def test_record_persists_the_session_id_column(signals: SignalRepository) -> None:
    """The explicit kwarg wins over the payload, and lands in the row."""
    signal = (await signals.record(
        "chat.turn", {"session_id": "from-payload", "text": "hi"}, "chat-1",
        session_id="from-kwarg",
    )).signal

    assert signal.session_id == "from-kwarg"
    fetched = await signals.get(signal.id)

    assert fetched is not None
    assert fetched.session_id == "from-kwarg"


async def test_record_derives_the_session_from_a_mapping_payload(
    signals: SignalRepository,
) -> None:
    """The payload's own session id stamps the column (ADR-0058) — every
    writer through the door gets the session-filtered reads for free."""
    derived = (await signals.record(
        "chat.turn", {"session_id": "s-1", "text": "hi"}, "chat-2"
    )).signal

    assert derived.session_id == "s-1"
    fetched = await signals.get(derived.id)

    assert fetched is not None
    assert fetched.session_id == "s-1"


async def test_payloads_that_name_no_session_leave_the_column_null(
    signals: SignalRepository,
) -> None:
    """A verbatim string payload is foreign JSON; an empty or absent
    session key is not a session. NULL is the honest value for both."""
    as_text = (await signals.record("webhook", '{"session_id": "s-1"}')).signal

    assert as_text.session_id is None

    absent = (await signals.record("chat.turn", {"text": "hi"}, "chat-3")).signal
    empty = (
        await signals.record("chat.turn", {"session_id": "", "text": "hi"}, "chat-4")
    ).signal
    not_a_str = (
        await signals.record("chat.turn", {"session_id": 7, "text": "hi"}, "chat-5")
    ).signal

    assert absent.session_id is None
    assert empty.session_id is None
    assert not_a_str.session_id is None


async def test_recent_by_session_returns_the_sessions_newest_rows(
    signals: SignalRepository,
) -> None:
    """One session's rows, newest first, cut at k — nothing else's."""
    for i in range(4):
        await signals.record(
            "chat.turn", {"session_id": "a", "n": i}, f"a-{i}"
        )
    for i in range(4):
        await signals.record(
            "chat.turn", {"session_id": "b", "n": i}, f"b-{i}"
        )
    await signals.record("webhook", {"session_id": "a", "n": 99}, "w-1")
    unattributed = (await signals.record("chat.turn", {"text": "anon"})).signal

    window = await signals.recent_by_session("chat.turn", "a", limit=3)

    # The k newest of session a only: b's rows, the other channel and the
    # unattributed row are never in it.
    assert [s.external_id for s in window] == ["a-3", "a-2", "a-1"]
    assert all(s.session_id == "a" for s in window)
    assert unattributed.id not in {s.id for s in window}


async def test_recent_by_session_cuts_ties_reproducibly(
    signals: SignalRepository, db: Database,
) -> None:
    """Same-instant rows order by the unique id, so the cut is stable."""
    for i in range(12):
        await signals.record("chat.turn", {"session_id": "a", "n": i}, f"a-{i}")
    await db.execute(
        "UPDATE cold_lake_signals SET received_at = ? WHERE channel = ?",
        ("2026-01-01T00:00:00+00:00", "chat.turn"),
    )

    first = await signals.recent_by_session("chat.turn", "a", limit=6)
    second = await signals.recent_by_session("chat.turn", "a", limit=6)

    assert len(first) == 6
    assert [s.id for s in first] == [s.id for s in second]
    rows = await db.fetch_all(
        "SELECT id FROM cold_lake_signals WHERE channel = ? AND session_id = ? "
        "ORDER BY received_at DESC, id DESC",
        ("chat.turn", "a"),
    )
    assert [s.id for s in first] == [row["id"] for row in rows[:6]]


async def test_recent_by_session_refuses_a_negative_limit(
    signals: SignalRepository,
) -> None:
    with pytest.raises(ValueError, match="negative"):
        await signals.recent_by_session("chat.turn", "a", limit=-1)


async def test_recent_by_session_uses_the_session_window_index(
    db: Database, signals: SignalRepository,
) -> None:
    """The read seeks the composite index rather than scanning the channel.

    The index must also carry the whole total order — the ``id DESC``
    tiebreak included — or the plan grows a temp b-tree for the last
    ORDER BY term and the engine reads the session's whole slice into
    that sorter (a table-row fetch per examined row) whenever instants
    tie, which is the #107 scaling the window exists to prevent, one
    layer down inside the engine. Reversal-sensitive: dropping ``id DESC``
    from the index key brings ``USE TEMP B-TREE FOR LAST TERM OF ORDER BY``
    back into the plan and this assertion back into the failure list.
    """
    await signals.record("chat.turn", {"session_id": "a", "text": "hi"}, "a-0")

    plan = await db.fetch_all(
        "EXPLAIN QUERY PLAN SELECT id, received_at FROM cold_lake_signals "
        "WHERE channel = ? AND session_id = ? "
        "ORDER BY received_at DESC, id DESC LIMIT ?",
        ("chat.turn", "a", 6),
    )
    detail = " ".join(str(row["detail"]) for row in plan)

    assert "idx_cold_signals_session" in detail
    assert "SCAN" not in detail.upper()
    assert "TEMP B-TREE" not in detail.upper(), (
        "the session window index no longer carries the full total order; "
        f"plan: {detail}"
    )


async def test_count_by_status(signals: SignalRepository) -> None:
    for i in range(3):
        await signals.record("email", {"n": i}, f"msg-{i}")
    await signals.claim_unprocessed(limit=1)

    counts = await signals.count_by_status()

    assert counts == {"processing": 1, "unprocessed": 2}


# ---------------------------------------------------------------------------
# Artifacts
# ---------------------------------------------------------------------------


@pytest.fixture
def host_file(tmp_path: Path) -> Path:
    """A file on disk. write_bytes, never write_text — see the module docstring."""
    path = tmp_path / "workspace" / "config.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"threshold: 0.85\nmode: SUPERVISED\n")
    return path


async def test_archive_records_content_and_location(
    artifacts: ArtifactArchive, host_file: Path
) -> None:
    artifact = await artifacts.archive(host_file, correlation_id="corr-1")

    expected = hashlib.sha256(host_file.read_bytes()).hexdigest()
    assert artifact.sha256_checksum == expected
    assert artifact.size_bytes == len(host_file.read_bytes())
    assert artifact.absolute_host_path == str(host_file.resolve())
    assert artifact.correlation_id == "corr-1"
    assert artifact.blob_uri == f"cas://{expected}"
    assert artifact.virtual_uri.startswith("paa://artifacts/")


async def test_retrieve_returns_the_original_bytes(
    artifacts: ArtifactArchive, host_file: Path
) -> None:
    artifact = await artifacts.archive(host_file)

    assert await artifacts.retrieve(artifact.id) == host_file.read_bytes()


async def test_lookup_by_virtual_uri_and_checksum(
    artifacts: ArtifactArchive, host_file: Path
) -> None:
    artifact = await artifacts.archive(host_file)

    by_uri = await artifacts.get_by_uri(artifact.virtual_uri)
    by_checksum = await artifacts.get_by_checksum(artifact.sha256_checksum)

    assert by_uri is not None
    assert by_uri.id == artifact.id
    assert [a.id for a in by_checksum] == [artifact.id]
    assert await artifacts.get_by_uri("paa://artifacts/nope/x") is None
    assert await artifacts.get_by_checksum("0" * 64) == []


async def test_archiving_the_same_file_twice_is_idempotent(
    artifacts: ArtifactArchive, host_file: Path, db: Database
) -> None:
    """Same bytes, same name, same virtual URI — one archival act, not two rows."""
    first = await artifacts.archive(host_file)
    second = await artifacts.archive(host_file)

    assert second.id == first.id
    assert await db.fetch_value("SELECT COUNT(*) FROM cold_lake_artifacts_archive") == 1


async def test_one_blob_can_back_many_archival_acts(
    artifacts: ArtifactArchive, cas: ContentAddressedStore, tmp_path: Path
) -> None:
    """Identical content archived from two paths dedupes in the CAS, not in the table."""
    content = b"the same attachment, twice"
    first_path = tmp_path / "a.bin"
    second_path = tmp_path / "b.bin"
    first_path.write_bytes(content)
    second_path.write_bytes(content)

    first = await artifacts.archive(first_path)
    second = await artifacts.archive(second_path)

    assert first.id != second.id
    assert first.sha256_checksum == second.sha256_checksum
    assert len(blob_files(cas)) == 1
    assert len(await artifacts.get_by_checksum(first.sha256_checksum)) == 2


async def test_conflicting_content_under_one_virtual_uri_is_refused(
    artifacts: ArtifactArchive, tmp_path: Path
) -> None:
    """Two different files cannot claim one name without one of them being lost."""
    first = tmp_path / "one.bin"
    second = tmp_path / "two.bin"
    first.write_bytes(b"original content")
    second.write_bytes(b"entirely different content")

    await artifacts.archive(first, virtual_uri="paa://artifacts/pinned/report.pdf")

    with pytest.raises(StorageError, match="different content"):
        await artifacts.archive(second, virtual_uri="paa://artifacts/pinned/report.pdf")


async def test_verify_accepts_an_intact_artifact(
    artifacts: ArtifactArchive, host_file: Path
) -> None:
    artifact = await artifacts.archive(host_file)

    assert await artifacts.verify(artifact.id) is True


async def test_verify_detects_tampering(
    artifacts: ArtifactArchive, cas: ContentAddressedStore, host_file: Path
) -> None:
    """The health check that makes the archive trustworthy rather than merely durable."""
    artifact = await artifacts.archive(host_file)
    corrupt_in_place(blob_files(cas)[0])

    assert await artifacts.verify(artifact.id) is False


async def test_verify_reports_a_missing_blob_without_raising(
    artifacts: ArtifactArchive, cas: ContentAddressedStore, host_file: Path
) -> None:
    """A sweep over many artifacts needs a report, not a stack trace on the first bad one."""
    artifact = await artifacts.archive(host_file)
    cas.delete(artifact.sha256_checksum)

    assert await artifacts.verify(artifact.id) is False


async def test_verify_reports_a_damaged_blob_uri_without_raising(
    artifacts: ArtifactArchive, db: Database, host_file: Path
) -> None:
    """A pointer written by a foreign writer is archive damage, not a crash.

    ``verify()`` is a sweep over many artifacts and promises ``False`` rather
    than raising on the first bad row — but the address resolution ran before
    the streaming loop's try, so a row whose ``blob_uri`` was damaged or
    written by something with a different idea of where blobs live escaped
    as ``MalformedRequest`` and aborted the sweep. The row written without a
    ``blob_uri`` at all is explicitly tolerated; this one is damage like any
    other.
    """
    artifact = await artifacts.archive(host_file)
    await db.execute(
        "UPDATE cold_lake_artifacts_archive SET blob_uri = 's3://bucket/whatever' "
        "WHERE id = ?",
        (artifact.id,),
    )

    damaged = await artifacts.get(artifact.id)
    assert damaged is not None
    assert damaged.blob_uri == "s3://bucket/whatever"
    assert await artifacts.verify(damaged.id) is False


async def test_archive_offloads_the_blocking_cas_copy_to_a_worker_thread(
    artifacts: ArtifactArchive, host_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The blocking CAS copy inside the ``archive`` coroutine runs off the loop.

    The BlobStore contract is deliberately synchronous and tells event-loop
    callers to wrap it in ``asyncio.to_thread`` — and ``ArtifactArchive`` is
    exactly that caller. Inline, archiving a large artifact stalled the whole
    loop (every heartbeat and timeout with it) for the duration of the copy.
    """
    import paa.storage.coldlake.artifacts as artifacts_module

    real_copy = artifacts_module.copy_file_into
    loop_thread = threading.current_thread()

    def probing_copy(cas: object, source: Path, **kwargs: object) -> object:
        assert threading.current_thread() is not loop_thread, (
            "copy_file_into ran on the event loop thread"
        )
        return real_copy(cas, source, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(artifacts_module, "copy_file_into", probing_copy)

    archived = await artifacts.archive(host_file)

    assert archived.sha256_checksum == hashlib.sha256(host_file.read_bytes()).hexdigest()


async def test_retrieve_offloads_the_blocking_cas_read_to_a_worker_thread(
    artifacts: ArtifactArchive, cas: ContentAddressedStore, host_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The blocking CAS read inside the ``retrieve`` coroutine runs off the loop.

    ``BlobStore.get`` is unbounded in the artifact's size and synchronous by
    contract; on the S3 backend it is blocking network I/O. The read goes to
    a worker thread here, where the repository knows it runs on the shared
    server loop, rather than being left to every caller to remember.
    """
    real_get = cas.get
    loop_thread = threading.current_thread()

    def probing_get(digest: str) -> bytes:
        assert threading.current_thread() is not loop_thread, (
            "cas.get ran on the event loop thread"
        )
        return real_get(digest)

    monkeypatch.setattr(cas, "get", probing_get)
    artifact = await artifacts.archive(host_file)

    assert await artifacts.retrieve(artifact.id) == host_file.read_bytes()


async def test_restore_writes_the_file_back(
    artifacts: ArtifactArchive, host_file: Path, tmp_path: Path
) -> None:
    artifact = await artifacts.archive(host_file)
    destination = tmp_path / "restored" / "config.yaml"

    written = await artifacts.restore(artifact.id, destination)

    assert written == destination
    assert destination.read_bytes() == host_file.read_bytes()


async def test_retrieve_stream_chunks_a_large_artifact(
    artifacts: ArtifactArchive, tmp_path: Path
) -> None:
    payload = b"".join(bytes([i % 256]) * CHUNK for i in range(6))
    big = tmp_path / "big.bin"
    big.write_bytes(payload)
    artifact = await artifacts.archive(big)

    chunks = list(await artifacts.retrieve_stream(artifact.id))

    assert len(chunks) > 1
    assert b"".join(chunks) == payload


async def test_archiving_a_missing_file_is_refused(
    artifacts: ArtifactArchive, tmp_path: Path
) -> None:
    with pytest.raises(StorageError, match="not a readable file"):
        await artifacts.archive(tmp_path / "does-not-exist.txt")
    with pytest.raises(StorageError, match="not a readable file"):
        await artifacts.archive(tmp_path)  # a directory is not a file


async def test_operations_on_an_unknown_artifact_raise(artifacts: ArtifactArchive) -> None:
    assert await artifacts.get("nonexistent") is None
    with pytest.raises(StorageError, match="not found"):
        await artifacts.retrieve("nonexistent")
    with pytest.raises(StorageError, match="not found"):
        await artifacts.verify("nonexistent")


async def test_artifacts_link_to_signals_and_correlations(
    artifacts: ArtifactArchive, signals: SignalRepository, host_file: Path
) -> None:
    """The forensic join: this file came in on that signal, during that task."""
    signal = (await signals.record("email", {"subject": "invoice"}, "msg-1")).signal
    artifact = await artifacts.archive(
        host_file, signal_id=signal.id, correlation_id="corr-7"
    )

    for_correlation = await artifacts.list_for_correlation("corr-7")

    assert [a.id for a in for_correlation] == [artifact.id]
    assert for_correlation[0].signal_id == signal.id

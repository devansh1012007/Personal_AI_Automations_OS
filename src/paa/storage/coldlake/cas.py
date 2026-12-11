"""Content-addressed blob store — the cold lake's object substrate.

SPEC DEVIATION (docs/adr/0004): RFC §1.2 specifies MinIO for the immutable
archive. MinIO is an S3 server: a container, a process, a port, credentials, and
several hundred MB of resident memory, to serve a single-user runtime on a
machine with ~3.5 GB free and no Docker. This module provides the same logical
contract — immutable, addressable, compressed object storage — as a directory.

Content addressing
------------------
A blob's name *is* the SHA-256 of its raw bytes, so:

* **Deduplication is free and automatic.** Two signals carrying the same
  attachment, or a file archived on every run of a task, converge on one blob
  with no reference counting and no comparison pass. :meth:`put` notices the
  path already exists and does no work at all.
* **Corruption is detectable.** The name is a checksum, so every read can verify
  what it got. This is not paranoia: the cold lake is *the* immutable history —
  the ledger's hash chain proves what the runtime believed, and these blobs are
  what it believed it about. Silent bit-rot in an archive nobody reads until
  they urgently need it is the worst failure mode this layer has, so a mismatch
  raises :class:`~paa.storage.coldlake.errors.Corrupt` rather than returning
  plausible-looking bytes.

Fan-out
-------
Blobs live at ``blobs/<hash[:2]>/<hash[2:4]>/<hash>.zst``. Two levels of 256
gives 65,536 leaf directories, which keeps any single directory small enough for
Windows' NTFS enumeration to stay fast as the archive grows.

Memory
------
:meth:`put_stream` and :meth:`get_stream` move data in fixed-size chunks and
never hold a whole payload. That is the RFC §11.2 mitigation made real: this
runtime targets a machine where a single 500 MB archived artifact read into a
``bytes`` would matter.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final

import structlog
import zstandard
from pydantic import BaseModel, ConfigDict, Field, computed_field

from paa.storage.coldlake.errors import (
    BlobFailure,
    Corrupt,
    MalformedRequest,
    NotFound,
    raise_blob_error,
    translate_blob_error,
)

if TYPE_CHECKING:
    # Imported for the type only: ``base`` imports this module for ``BlobRef``,
    # so a runtime import here would close the cycle. The annotations are lazy
    # (``from __future__ import annotations``), so nothing is imported at run
    # time.
    from paa.storage.coldlake.base import BlobStore

__all__ = ["CAS_URI_SCHEME", "BlobRef", "ContentAddressedStore"]

log = structlog.get_logger(__name__)

_SUBSTRATE: Final = "cas"

CAS_URI_SCHEME: Final = "cas"

#: zstandard's sentinel for "content size not known in advance"
#: (``ZSTD_CONTENTSIZE_UNKNOWN``). The C extension requires an int here, so
#: ``None`` cannot be forwarded.
_ZSTD_SIZE_UNKNOWN: Final = -1

#: 1 MiB. Large enough that syscall overhead is negligible, small enough that a
#: dozen concurrent streams cost megabytes rather than gigabytes.
DEFAULT_CHUNK_SIZE: Final = 1024 * 1024

#: Age (seconds) a staging ``.part`` file must reach before
#: :meth:`ContentAddressedStore.clear_staging` will remove it. The sweep's
#: contract is "partial writes abandoned by a crash", and an in-flight
#: ``put_stream`` also has a ``.part`` open right now: on POSIX the unlink
#: would succeed under the open handle and the writer's subsequent ``stat``
#: of the scratch file would fail, turning a healthy write into
#: ``NotFound("blob not found")``; on Windows the unlink itself would raise a
#: sharing violation. An hour is far beyond any real streaming write and far
#: below any operator's idea of "abandoned".
STAGING_GRACE_SECONDS: Final = 3600

_HASH_LENGTH: Final = 64
_COMPRESSED_SUFFIX: Final = ".zst"
_RAW_SUFFIX: Final = ".bin"

#: How much of a rejected value is echoed back in the error.
#:
#: The digest is caller-supplied, and a caller-supplied value has no business
#: being an unbounded string in a ledger payload — the error's details are
#: merged verbatim into one. 128 characters is enough to recognise the value
#: that was rejected and short enough that a megabyte of garbage cannot make
#: the ledger grow by a megabyte.
_ECHOED_VALUE_LIMIT: Final = 128


class BlobRef(BaseModel):
    """Handle to a stored blob.

    ``size_bytes`` is the raw payload; ``compressed_bytes`` is what the disk
    actually gave up. Both are recorded because the ratio is the only way to
    tell whether zstd is earning its CPU on a given channel's payloads.
    """

    model_config = ConfigDict(frozen=True)

    sha256: str = Field(min_length=_HASH_LENGTH, max_length=_HASH_LENGTH)
    size_bytes: int = Field(ge=0)
    compressed_bytes: int = Field(ge=0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def uri(self) -> str:
        """Stable reference stored in ``blob_uri`` columns: ``cas://<hash>``."""
        return f"{CAS_URI_SCHEME}://{self.sha256}"

    @property
    def compression_ratio(self) -> float:
        return self.compressed_bytes / self.size_bytes if self.size_bytes else 1.0

    @staticmethod
    def parse_uri(uri: str) -> str:
        """Extract the hash from a ``cas://`` URI.

        Rejects anything else loudly. A ``blob_uri`` that is not a CAS URI means
        a row was written by something with a different idea of where blobs live,
        and quietly treating the tail as a hash would turn that into a confusing
        "blob not found" much later.
        """
        prefix = f"{CAS_URI_SCHEME}://"
        if not uri.startswith(prefix):
            raise MalformedRequest(
                f"not a CAS uri: {uri!r}", substrate=_SUBSTRATE, uri=uri
            )
        digest = uri[len(prefix) :]
        if len(digest) != _HASH_LENGTH:
            raise MalformedRequest(
                f"malformed CAS uri: {uri!r}", substrate=_SUBSTRATE, uri=uri
            )
        return digest


class ContentAddressedStore:
    """Immutable, compressed, deduplicating blob storage on the local filesystem.

    Synchronous by design. Every operation is a bounded file read or write, and
    wrapping them in coroutines would buy nothing but the illusion that they
    yield. Callers on the event loop that expect large payloads should use
    :func:`asyncio.to_thread`, exactly as the kuzu backend does.
    """

    def __init__(
        self,
        root: Path | str,
        *,
        zstd_level: int = 3,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> None:
        self._root = Path(root)
        self._blobs = self._root / "blobs"
        self._staging = self._root / "staging"
        self._zstd_level = zstd_level
        self._chunk_size = chunk_size
        try:
            self._blobs.mkdir(parents=True, exist_ok=True)
            self._staging.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            # Constructing the store is a boundary too: a root that cannot be
            # created is a substrate failure, and it used to escape as a raw
            # ``OSError`` out of the constructor.
            raise_blob_error(
                exc, substrate=_SUBSTRATE, path=str(self._root), op="create"
            )

    # -- paths -------------------------------------------------------------

    @property
    def root(self) -> Path:
        return self._root

    def _leaf(self, digest: str, *, compressed: bool) -> Path:
        suffix = _COMPRESSED_SUFFIX if compressed else _RAW_SUFFIX
        return self._blobs / digest[:2] / digest[2:4] / f"{digest}{suffix}"

    def _locate(self, digest: str) -> Path | None:
        """Find a stored blob whichever way it was written.

        The lookup is the **boundary**, not the five call sites that reach
        it: ``Path.exists()`` swallows the errnos that mean "not there" and
        re-raises every other one, so an unreadable archive used to leak a
        raw ``PermissionError`` out of ``exists``, ``stat``, ``delete``,
        ``get`` and ``put`` alike. Translating here means every method that
        reaches the lookup inherits the classification, and the two
        substrates fail the same way for the same reason.
        """
        _validate_digest(digest)
        for compressed in (True, False):
            candidate = self._leaf(digest, compressed=compressed)
            try:
                present = candidate.exists()
            except OSError as exc:
                raise_blob_error(
                    exc, substrate=_SUBSTRATE, path=str(candidate), op="lookup"
                )
            if present:
                return candidate
        return None

    def _stored_size(self, path: Path, digest: str) -> int:
        """The size on disk of a blob that is there.

        Guarded because the blob can vanish between the lookup and the
        stat — the archive is being swept under us — and a raw
        ``FileNotFoundError`` from that race used to escape ``put``.
        """
        try:
            return path.stat().st_size
        except OSError as exc:
            raise_blob_error(
                exc, substrate=_SUBSTRATE, path=str(path), sha256=digest, op="stat"
            )

    # -- writes ------------------------------------------------------------

    def put(self, data: bytes, *, compress: bool = True) -> BlobRef:
        """Store ``data`` and return its reference.

        The hash is taken over the *raw* bytes, never the compressed frame, so
        the address of a payload does not depend on the zstd level in effect
        when it happened to be written. Re-compressing the archive at a
        different level would otherwise rename every blob in it.
        """
        digest = hashlib.sha256(data).hexdigest()
        target = self._leaf(digest, compressed=compress)

        existing = self._locate(digest)
        if existing is not None:
            # Dedup: identical content is already here, by definition of the
            # address. Rewriting it would be pure I/O for an identical result.
            return BlobRef(
                sha256=digest,
                size_bytes=len(data),
                compressed_bytes=self._stored_size(existing, digest),
            )

        payload = (
            _compress(data, level=self._zstd_level, substrate=_SUBSTRATE)
            if compress
            else data
        )
        self._commit(target, payload)
        log.debug("cas.put", sha256=digest, size=len(data), stored=len(payload))
        return BlobRef(sha256=digest, size_bytes=len(data), compressed_bytes=len(payload))

    def put_stream(
        self,
        source: IO[bytes],
        *,
        compress: bool = True,
        size: int | None = None,
    ) -> BlobRef:
        """Store a payload read in chunks, never materialising it in memory.

        Content addressing forces a two-phase write: the destination path is not
        known until the last byte has been hashed. So the payload is compressed
        into ``staging/`` under a random name and atomically renamed into place
        once its address is known. A crash mid-write therefore leaves a stray
        staging file — recoverable, and never a corrupt blob at a valid address.

        ``size`` is an optional hint. When supplied it is written into the zstd
        frame header, which lets :meth:`stat` report the raw size later without
        decompressing the blob to count.
        """
        scratch = self._staging / f"{uuid.uuid4().hex}.part"
        hasher = hashlib.sha256()
        raw_bytes = 0

        # zstandard signals "content size unknown" with -1, not None: passing
        # None raises TypeError from the C extension.
        declared_size = _ZSTD_SIZE_UNKNOWN if size is None else size

        try:
            with scratch.open("wb") as sink:
                if compress:
                    compressor = zstandard.ZstdCompressor(level=self._zstd_level)
                    # closefd=False: the writer must flush its frame epilogue
                    # without closing the file we still need to fsync below.
                    try:
                        with compressor.stream_writer(
                            sink, size=declared_size, closefd=False
                        ) as encoder:
                            for chunk in _source_chunks(source, self._chunk_size):
                                hasher.update(chunk)
                                raw_bytes += len(chunk)
                                encoder.write(chunk)
                    except zstandard.ZstdError as exc:
                        # A declared size that disagrees with the stream is
                        # caught by zstd *during* the write, before the
                        # explicit check below can run. But the hint only
                        # makes the failure the caller's mistake when the
                        # bytes actually read disagree with it: with a hint
                        # supplied, any *other* codec failure (an allocation
                        # failure inside the codec, say) is the substrate
                        # failing, and reporting it as a malformed request
                        # would point the caller at their own ``size`` for
                        # something that is not theirs and does not fail
                        # identically on a retry.
                        if size is not None and raw_bytes != size:
                            raise MalformedRequest(
                                "declared size does not match the bytes read",
                                substrate=_SUBSTRATE,
                                declared=size,
                                actual=raw_bytes,
                            ) from exc
                        raise BlobFailure(
                            "the payload could not be compressed",
                            substrate=_SUBSTRATE,
                            driver_error="ZstdError",
                        ) from exc
                else:
                    for chunk in _source_chunks(source, self._chunk_size):
                        hasher.update(chunk)
                        raw_bytes += len(chunk)
                        sink.write(chunk)

                # The data blocks must reach the disk before the rename below:
                # without the fsync a crash can make the rename durable while
                # the renamed file's contents are not yet flushed, leaving a
                # truncated or empty file at a *valid* content address — the
                # one state the staging discipline promises cannot happen.
                sink.flush()
                os.fsync(sink.fileno())

            # Still needed: an under-run (fewer bytes than declared) leaves zstd
            # content to flush and may not trip the frame check, and the
            # uncompressed path has no frame check at all.
            if size is not None and size != raw_bytes:
                raise MalformedRequest(
                    "declared size does not match the bytes read",
                    substrate=_SUBSTRATE,
                    declared=size,
                    actual=raw_bytes,
                )

            digest = hasher.hexdigest()
            compressed_bytes = scratch.stat().st_size

            existing = self._locate(digest)
            if existing is not None:
                return BlobRef(
                    sha256=digest,
                    size_bytes=raw_bytes,
                    compressed_bytes=self._stored_size(existing, digest),
                )

            target = self._leaf(digest, compressed=compress)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(scratch, target)
            log.debug("cas.put_stream", sha256=digest, size=raw_bytes, stored=compressed_bytes)
            return BlobRef(
                sha256=digest, size_bytes=raw_bytes, compressed_bytes=compressed_bytes
            )
        except OSError as exc:
            # The staging write or the rename: the substrate failing to take
            # the payload. (The caller's *source* stream is read through
            # :func:`_source_chunks`, which attributes its own failures to
            # the payload read — an ENOENT from the source must not surface
            # here as NotFound("blob not found") with the staging path
            # blamed.)
            raise_blob_error(exc, substrate=_SUBSTRATE, path=str(scratch), op="write")
        finally:
            # The cleanup must not replace the failure that brought us here:
            # a staging file left behind is recoverable, and the failure that
            # is being reported is not.
            with contextlib.suppress(OSError):
                scratch.unlink(missing_ok=True)

    def _commit(self, target: Path, payload: bytes) -> None:
        """Write via a staging file and rename, so a blob is never half-there.

        ``os.replace`` is atomic on both POSIX and Windows for same-volume
        renames, and staging lives under the same root precisely so it is the
        same volume. The staging file is fsynced before the rename: without
        that, a crash can make the rename durable while the file's data blocks
        are not, leaving a zero-length or truncated file at a *valid* content
        address — the one outcome the immutable archive must not be able to
        produce. (The same discipline ``paa/validation/patch.py`` applies.)
        """
        target.parent.mkdir(parents=True, exist_ok=True)
        scratch = self._staging / f"{uuid.uuid4().hex}.part"
        try:
            with scratch.open("wb") as sink:
                sink.write(payload)
                sink.flush()
                os.fsync(sink.fileno())
            os.replace(scratch, target)
        except OSError as exc:
            raise_blob_error(exc, substrate=_SUBSTRATE, path=str(target), op="write")
        finally:
            # The cleanup must not replace the failure that brought us here.
            with contextlib.suppress(OSError):
                scratch.unlink(missing_ok=True)

    # -- reads -------------------------------------------------------------

    def get(self, digest: str) -> bytes:
        """Return the raw payload, verifying its hash first.

        Verification happens before returning, so a caller of :meth:`get` can
        never act on corrupted bytes.
        """
        path = self._require(digest)
        raw = self._read_all(path, digest)
        actual = hashlib.sha256(raw).hexdigest()
        if actual != digest:
            raise Corrupt(
                "blob failed hash verification; the archive is corrupt",
                substrate=_SUBSTRATE,
                expected=digest,
                actual=actual,
                path=str(path),
            )
        return raw

    def get_stream(self, digest: str) -> Iterator[bytes]:
        """Yield the payload in chunks, verifying the hash as it goes.

        The mismatch can only be raised *after* the final chunk — a hash over
        partial data means nothing — so a consumer that writes chunks straight
        to disk must treat its output as unverified until the iterator is
        exhausted. That is the unavoidable price of not buffering the whole
        payload; :meth:`get` is the verified-before-use alternative for anything
        that fits in memory comfortably.
        """
        path = self._require(digest)
        hasher = hashlib.sha256()
        try:
            handle = path.open("rb")
        except OSError as exc:
            # The open is outside the ``with`` on purpose: a file that cannot
            # be opened is a substrate failure, and it used to escape this
            # generator as a raw ``OSError``.
            raise_blob_error(
                exc, substrate=_SUBSTRATE, path=str(path), sha256=digest, op="open"
            )
        with handle:
            source: IO[bytes]
            if path.suffix == _COMPRESSED_SUFFIX:
                source = zstandard.ZstdDecompressor().stream_reader(handle)
            else:
                source = handle
            chunks = _translated_chunks(
                _iter_chunks(source, self._chunk_size),
                translate=lambda exc: translate_blob_error(
                    exc,
                    substrate=_SUBSTRATE,
                    path=str(path),
                    sha256=digest,
                    op="read",
                ),
            )
            for chunk in chunks:
                hasher.update(chunk)
                yield chunk
        actual = hasher.hexdigest()
        if actual != digest:
            raise Corrupt(
                "blob failed hash verification; the archive is corrupt",
                substrate=_SUBSTRATE,
                expected=digest,
                actual=actual,
                path=str(path),
            )

    def _read_all(self, path: Path, digest: str) -> bytes:
        try:
            with path.open("rb") as handle:
                if path.suffix != _COMPRESSED_SUFFIX:
                    return handle.read()
                # stream_reader rather than one-shot decompress(): a frame
                # written by put_stream without a size hint carries no declared
                # content size, and the one-shot API refuses those outright.
                return zstandard.ZstdDecompressor().stream_reader(handle).read()
        except OSError as exc:
            raise_blob_error(
                exc, substrate=_SUBSTRATE, path=str(path), sha256=digest, op="read"
            )
        except zstandard.ZstdError as exc:
            # A truncated or scrambled frame is corruption too; report it the
            # same way rather than leaking a codec-specific exception.
            raise Corrupt(
                "blob is not a readable zstd frame",
                substrate=_SUBSTRATE,
                path=str(path),
                sha256=digest,
            ) from exc

    # -- metadata ----------------------------------------------------------

    def exists(self, digest: str) -> bool:
        return self._locate(digest) is not None

    def stat(self, digest: str) -> BlobRef | None:
        """Describe a blob without reading it, or ``None`` if absent.

        The raw size comes from the zstd frame header when it is declared
        (everything :meth:`put` writes, and any :meth:`put_stream` given a size
        hint). Otherwise it has to be counted by streaming the blob through the
        decompressor — correct, but O(size), which is why the hint exists.

        A frame that is not a frame is reported as :class:`Corrupt` here
        exactly as :meth:`get` reports it: the same file, the same damage,
        two different answers would be the divergence this vocabulary exists
        to remove.
        """
        path = self._locate(digest)
        if path is None:
            return None
        compressed_bytes = self._stored_size(path, digest)
        if path.suffix != _COMPRESSED_SUFFIX:
            return BlobRef(
                sha256=digest, size_bytes=compressed_bytes, compressed_bytes=compressed_bytes
            )
        return BlobRef(
            sha256=digest,
            size_bytes=self._raw_size(path, digest),
            compressed_bytes=compressed_bytes,
        )

    def _raw_size(self, path: Path, digest: str) -> int:
        """The raw (uncompressed) size of a stored blob, from its frame.

        A frame that is not a frame is corruption, and it is reported as
        :class:`Corrupt` — the same class and the same message the read
        path raises for the same file. The codec's own exception used to
        escape here, which made the metadata path and the read path answer
        differently about the same damaged blob.
        """
        try:
            with path.open("rb") as handle:
                header = handle.read(18)  # a zstd frame header is at most 18 bytes
                declared = zstandard.frame_content_size(header)
                if declared >= 0:
                    return declared
                handle.seek(0)
                reader = zstandard.ZstdDecompressor().stream_reader(handle)
                return sum(len(chunk) for chunk in _iter_chunks(reader, self._chunk_size))
        except OSError as exc:
            raise_blob_error(
                exc, substrate=_SUBSTRATE, path=str(path), sha256=digest, op="stat"
            )
        except zstandard.ZstdError as exc:
            raise Corrupt(
                "blob is not a readable zstd frame",
                substrate=_SUBSTRATE,
                path=str(path),
                sha256=digest,
            ) from exc

    def iter_blobs(self) -> Iterator[BlobRef]:
        """Walk the archive. Sorted, so two runs enumerate in the same order."""
        for path in sorted(self._blobs.rglob(f"*{_COMPRESSED_SUFFIX}")) + sorted(
            self._blobs.rglob(f"*{_RAW_SUFFIX}")
        ):
            digest = path.stem
            if len(digest) != _HASH_LENGTH:
                log.warning("cas.foreign_file", path=str(path))
                continue
            ref = self.stat(digest)
            if ref is not None:
                yield ref

    def total_bytes(self) -> int:
        """Bytes the archive occupies on disk, i.e. *compressed* size.

        Deliberately the on-disk figure rather than the sum of raw sizes: this
        answers "how much disk is the cold lake using", which is the question
        with an operational consequence. It is also exact and cheap, where the
        raw total would mean decompressing blobs whose frames declare no size.
        """
        total = 0
        for path in self._blobs.rglob("*"):
            if not path.is_file():
                continue
            try:
                total += path.stat().st_size
            except FileNotFoundError:
                # A file that vanished between the listing and the stat: the
                # archive is being swept under us, and the number we report
                # is then approximate rather than exact. The sweep wins —
                # the sibling enumerator ``iter_blobs`` tolerates the very
                # same race, and a caller walking the archive for a report
                # must not crash on a normal concurrent GC pass.
                continue
            except OSError as exc:
                raise_blob_error(exc, substrate=_SUBSTRATE, path=str(path), op="stat")
        return total

    # -- deletion ----------------------------------------------------------

    def delete(self, digest: str) -> bool:
        """Remove a blob. Returns whether anything was there.

        Deleting from an immutable archive is a deliberate act — retention
        policy, or a GC sweep after nothing references the blob. Nothing here
        counts references; the caller must know.
        """
        path = self._locate(digest)
        if path is None:
            return False
        try:
            path.unlink()
        except FileNotFoundError:
            # Benign already-deleted race: a concurrent delete() or GC sweep
            # removed the blob between the lookup and the unlink. The
            # contract — "a blob that is not there is not an error; the
            # answer is False" — makes that a False, not the
            # NotFound("blob not found") the OSError translation would raise
            # for an unlink that, in effect, succeeded (someone else did it).
            return False
        except OSError as exc:
            raise_blob_error(
                exc, substrate=_SUBSTRATE, path=str(path), sha256=digest, op="delete"
            )
        log.info("cas.deleted", sha256=digest)
        return True

    def clear_staging(self) -> int:
        """Sweep partial writes abandoned by a crash. Returns how many were removed.

        Only ``.part`` files older than :data:`STAGING_GRACE_SECONDS` are
        removed: the contract is "abandoned by a crash", and a ``.part``
        younger than the grace period may belong to a ``put_stream`` running
        right now — deleting it under the writer breaks that write rather
        than cleaning up after a crash (see the constant's rationale). A file
        that vanishes between the listing and the unlink — another sweep, or
        the writer's own finally-block — is a benign race, not an error.
        """
        removed = 0
        cutoff = time.time() - STAGING_GRACE_SECONDS
        for leftover in self._staging.glob("*.part"):
            try:
                if leftover.stat().st_mtime > cutoff:
                    continue
                leftover.unlink(missing_ok=True)
            except FileNotFoundError:
                # Vanished between the glob and here: someone else swept it
                # (or the writer finished and cleaned up). Nothing to do.
                continue
            except OSError as exc:
                raise_blob_error(
                    exc, substrate=_SUBSTRATE, path=str(leftover), op="delete"
                )
            removed += 1
        return removed

    def _require(self, digest: str) -> Path:
        path = self._locate(digest)
        if path is None:
            raise NotFound("blob not found", substrate=_SUBSTRATE, sha256=digest)
        return path

    def __repr__(self) -> str:
        return f"ContentAddressedStore(root={str(self._root)!r}, level={self._zstd_level})"


# ---------------------------------------------------------------------------


def _validate_digest(digest: str) -> None:
    """Reject anything that is not a SHA-256 hex digest.

    This is a path-traversal guard as much as a typo check: a digest becomes
    directory components, so a value containing separators or ``..`` must never
    reach :meth:`_leaf`.

    The rejected value is echoed, but only up to a bound: the digest is
    caller-supplied and a caller-supplied value has no business being an
    unbounded string in a ledger payload.
    """
    if len(digest) != _HASH_LENGTH or not all(c in "0123456789abcdef" for c in digest):
        raise MalformedRequest(
            f"not a sha256 hex digest: {digest[:_ECHOED_VALUE_LIMIT]!r}",
            substrate=_SUBSTRATE,
            value=digest[:_ECHOED_VALUE_LIMIT],
        )


def _compress(data: bytes, *, level: int, substrate: str) -> bytes:
    """The compressed payload, with the codec's own failure translated.

    A codec exception escaping the store would break the one invariant the
    error vocabulary exists to keep — that a caller never has to know which
    library compressed the blob — so it is translated here, where both
    implementations can share the same answer.
    """
    try:
        return zstandard.ZstdCompressor(level=level).compress(data)
    except zstandard.ZstdError as exc:
        raise BlobFailure(
            "the payload could not be compressed",
            substrate=substrate,
            driver_error="ZstdError",
        ) from exc


def _translated_chunks(
    reader: Iterator[bytes],
    *,
    translate: Callable[[BaseException], Exception],
) -> Iterator[bytes]:
    """The reader's chunks, with the substrate's failures translated.

    The translation is around the *read* and not around the caller's loop.
    A consumer that closes the generator early raises ``GeneratorExit`` at the
    yield point, and a consumer that throws into the generator raises its own
    exception there; both are the consumer's business, and neither is a
    substrate failure. So the yield stays outside the translated region, and
    only the read is inside it.
    """
    while True:
        try:
            chunk = next(reader)
        except StopIteration:
            return
        except Exception as exc:
            translated = translate(exc)
            if translated is exc:
                raise
            raise translated from exc
        yield chunk


def _iter_chunks(source: IO[bytes], chunk_size: int) -> Iterator[bytes]:
    """Read a stream in fixed-size pieces until it is exhausted."""
    while True:
        chunk = source.read(chunk_size)
        if not chunk:
            return
        yield chunk


def _source_chunks(source: IO[bytes], chunk_size: int) -> Iterator[bytes]:
    """The caller's stream in fixed-size pieces, with its failures attributed.

    An ``OSError`` raised by the *caller's* stream during :meth:`put_stream`
    (an ENOENT on the host file, a closed pipe) used to fall into
    ``put_stream``'s staging-write handler and be reported as the blob
    substrate failing to *write*, with the staging ``.part`` path blamed —
    and, via ``_translate_os_error``, an ENOENT from the source became
    ``NotFound("blob not found")``, the vocabulary's judgement that the
    *archive* is missing a blob. Reading through this generator keeps
    ``put_stream``'s handler for the staging write and the rename only, and
    reports a source-read failure as the payload-read failure it is — the
    same classification :func:`copy_file_into` gives the missing-host-file
    case.
    """
    while True:
        try:
            chunk = source.read(chunk_size)
        except OSError as exc:
            raise BlobFailure(
                "the payload source could not be read",
                substrate=_SUBSTRATE,
                op="read",
            ) from exc
        if not chunk:
            return
        yield chunk


def copy_file_into(store: BlobStore, path: Path, *, compress: bool = True) -> BlobRef:
    """Archive a host file without loading it.

    Lives here rather than in :mod:`paa.storage.coldlake.artifacts` so that
    anything needing to intern a file — an artifact, a large signal payload, a
    workspace snapshot — shares one implementation of "stream a file in".

    Takes the :class:`~paa.storage.coldlake.base.BlobStore` contract rather
    than this class: the file is streamed in and the size hint is passed on,
    and every implementation of the contract does both. Narrowing the
    annotation to the filesystem store would have been a lie about what the
    artifact layer actually holds.
    """
    try:
        with path.open("rb") as handle:
            return store.put_stream(handle, compress=compress, size=path.stat().st_size)
    except FileNotFoundError as exc:
        # The *host* file is missing, not a blob: named separately so the
        # message says which of the two things is not there.
        raise NotFound("host file not found", substrate=_SUBSTRATE, path=str(path)) from exc
    except OSError as exc:
        raise_blob_error(exc, substrate=_SUBSTRATE, path=str(path), op="read")


def export_to_file(store: BlobStore, digest: str, destination: Path) -> Path:
    """Materialise a blob onto the filesystem in chunks.

    Written to a sibling temp file and renamed, so a verification failure
    part-way through never leaves a plausible-looking truncated file at the
    destination path.
    """
    scratch = destination.with_suffix(destination.suffix + f".{uuid.uuid4().hex[:8]}.part")
    try:
        # Inside the boundary like every other filesystem operation here: a
        # destination whose parent cannot be created is a substrate failure
        # like any other, and a raw ``PermissionError`` from the mkdir would
        # reach callers such as ``ArtifactArchive.restore`` outside the error
        # vocabulary the rest of this layer guarantees.
        destination.parent.mkdir(parents=True, exist_ok=True)
        with scratch.open("wb") as sink:
            for chunk in store.get_stream(digest):
                sink.write(chunk)
        os.replace(scratch, destination)
        return destination
    except OSError as exc:
        raise_blob_error(
            exc, substrate=_SUBSTRATE, path=str(destination), op="write"
        )
    finally:
        with contextlib.suppress(OSError):
            scratch.unlink(missing_ok=True)


def purge(store: ContentAddressedStore) -> None:
    """Delete the entire archive. Tests and explicit operator intent only."""
    shutil.rmtree(store.root, ignore_errors=True)

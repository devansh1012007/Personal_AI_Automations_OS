"""The scoped text-file read behind ``fs/read_text_file`` (ACP v1).

One helper, used by **both** ACP fronts, because both answer the same
question — "may this file be read?" — and two implementations of a security
answer drift:

* the server front answers an ``fs/read_text_file`` *request* from the
  session's own working directory (ADR-0053 records the direction note: in
  ACP proper this is an agent→client method, and PAA's v1 server serves it
  from the workspace it was given rather than asking a client that did not
  offer the capability);
* the client front answers an external agent's ``fs/read_text_file`` request
  from the workspace the agent was spawned into — the agent is contained,
  and the file answer is the client-side half of that containment.

The rules are the coder fs tools' own (:mod:`paa.coder.fs_read_tools`,
ADR-0045), reused rather than restated: **jail, then protect, in that frozen
order** — :func:`paa.coder.workspace.assert_inside_workspace` resolves the
path against the workspace root (collapsing ``..`` and following symlinks),
and only then :func:`paa.coder.workspace.is_protected` judges the *canonical*
path (top-level ``.git``, any-depth ``.env*``, ``PAA_HOME``). A read is
capped at :data:`paa.coder.fs_read_tools.MAX_READ_BYTES` with truncation
*marked* in the return value (the ACP result object has no truncation field,
so the marker is the caller's to surface), and binary content is refused,
never decoded with replacement characters. The cap is per *call*, not per
file: an ``offset`` moves the read window forward from byte 0, and every
truncated window returns a continuation cursor — the byte offset the next
call passes back — so a caller pages past the cap and its ``line``/``limit``
windows still work on files far larger than 64 KB (issue #285).
"""

from __future__ import annotations

import codecs
import errno
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paa.acp.protocol import INVALID_PARAMS, RESOURCE_NOT_FOUND, AcpError
from paa.coder.fs_read_tools import MAX_READ_BYTES
from paa.coder.workspace import Workspace, assert_inside_workspace, is_protected

__all__ = ["ScopedFileRead", "read_scoped_text_file"]


@dataclass(frozen=True, slots=True)
class ScopedFileRead:
    """One served file: the (possibly line-sliced) text, and its bounds."""

    content: str
    truncated: bool
    """The 64 KB read cap was hit; ``content`` is a prefix, not the file."""
    next_offset: int | None = None
    """The continuation cursor for a truncated window: the byte offset the
    next call should pass as ``offset`` to read on past the cap. Always
    character-aligned (a cap that would split a multi-byte character steps
    back over it), so the next window decodes whole characters from its
    first byte; ``None`` whenever ``truncated`` is false — there is nothing
    left to continue into.
    """


def read_scoped_text_file(
    root: Path,
    raw_path: Any,
    *,
    line: Any = None,
    limit: Any = None,
    offset: Any = None,
) -> ScopedFileRead:
    """Read one text file inside ``root``, jailed and protected.

    ``raw_path`` must be an absolute path (ACP's argument requirement);
    relative paths are refused rather than resolved against this process's
    cwd, which would silently re-scope the read. ``line`` is 1-based and
    ``limit`` bounds the number of lines served; both are validated, never
    trusted, and both count the lines of the content *this call serves*.

    ``offset`` pages past the read cap (issue #285): the call serves the
    file's bytes ``[offset, offset + MAX_READ_BYTES)`` (or to EOF) instead
    of the prefix from byte 0, and a truncated window carries the
    continuation cursor :attr:`ScopedFileRead.next_offset` — the byte
    offset to pass as the next call's ``offset``. The cursor is
    character-aligned (it steps back over a multi-byte character the cap
    would otherwise split), so walking the windows reassembles the file
    exactly; a hand-made offset that splits a character is refused like
    any other non-UTF-8 content, and one at or past EOF serves empty,
    untruncated content — paging simply ends.

    :raises AcpError: ``-32602`` for a malformed path, an escape from the
        workspace, a protected path, a directory, or binary/non-UTF-8
        content; ``-32002`` when the file does not exist. Refusals name the
        reason, never the file's content.
    """
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise AcpError(INVALID_PARAMS, "fs/read_text_file requires a non-empty 'path'")
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        raise AcpError(
            INVALID_PARAMS,
            "fs/read_text_file paths must be absolute (ACP argument requirement)",
        )
    start_line = _positive_int(line, "line", minimum=1) if line is not None else None
    max_lines = _positive_int(limit, "limit", minimum=1) if limit is not None else None
    byte_offset = _positive_int(offset, "offset", minimum=0) if offset is not None else 0

    # Jail first, protection second — the ADR-0045 frozen order. An escape
    # attempt that also names a protected subtree must report the escape.
    ws = Workspace(root=root)
    try:
        resolved = assert_inside_workspace(ws, candidate)
    except Exception as exc:
        raise AcpError(
            INVALID_PARAMS,
            f"path is outside the session workspace: {exc}",
        ) from exc
    reason = is_protected(ws, resolved)
    if reason is not None:
        raise AcpError(INVALID_PARAMS, f"refused: {reason}")

    if resolved.is_dir():
        raise AcpError(INVALID_PARAMS, "path is a directory, not a file")
    if not resolved.is_file():
        raise AcpError(RESOURCE_NOT_FOUND, "file not found", path=raw_path)

    # Open the checked path without following a link at its final component,
    # then confirm the descriptor is a regular file before reading it. The
    # checks above run first, so a file swapped for a symlink in between
    # (issue #273) is refused here (ELOOP) instead of serving the link's
    # target. The residual windows are narrowed, not closed: on platforms
    # without O_NOFOLLOW the is_symlink pre-check leaves the final-component
    # window open to a swap between the check and os.open, and the directory
    # components were resolved at jail time only, so a parent swapped for a
    # symlink after assert_inside_workspace can still serve its outside
    # target — O_NOFOLLOW guards the final component alone. Closing both is
    # the issue's openat-walk alternative (open the workspace root as a
    # directory fd and walk with openat, refusing links at every component);
    # a follow-up, not this fix.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        if resolved.is_symlink():
            raise OSError(errno.ELOOP, "symbolic link")
        fd = os.open(resolved, flags)
        # fstat the raw descriptor before os.fdopen takes ownership of it: a
        # final component swapped for a directory after the is_file check
        # opens fine, and os.fdopen would then raise EISDIR before the
        # with-statement could own — and close — the descriptor, leaking one
        # fd per refusal. Refusing here surfaces the intended "not a regular
        # file" message instead, with the descriptor closed.
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise AcpError(INVALID_PARAMS, "path is not a regular file")
        try:
            handle = os.fdopen(fd, "rb")
        except OSError:
            # fdopen failed before taking ownership: the descriptor is still
            # ours to close, not leaked for the GC to find.
            os.close(fd)
            raise
        with handle:
            if byte_offset:
                handle.seek(byte_offset)
            chunk = handle.read(MAX_READ_BYTES + 1)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise AcpError(
                INVALID_PARAMS,
                "refused: the path is a symbolic link",
            ) from exc
        raise AcpError(
            INVALID_PARAMS,
            f"cannot read file: {exc.strerror or type(exc).__name__}",
        ) from exc
    truncated = len(chunk) > MAX_READ_BYTES
    raw_bytes = chunk[:MAX_READ_BYTES]
    if b"\x00" in raw_bytes:
        raise AcpError(INVALID_PARAMS, "binary content refused: file contains NUL bytes")
    try:
        content = _decode_capped_slice(raw_bytes, truncated=truncated)
    except UnicodeDecodeError as exc:
        raise AcpError(INVALID_PARAMS, "binary content refused: file is not valid UTF-8") from exc

    if start_line is not None or max_lines is not None:
        content = _slice_lines(content, start_line, max_lines)

    # The continuation cursor (issue #285): a capped window tells the caller
    # where the next one continues — the first byte this call did not serve,
    # stepped back over an incomplete trailing character so the next window
    # decodes it whole instead of starting mid-character (which a fresh
    # decoder must refuse as invalid UTF-8).
    next_offset = (
        byte_offset + MAX_READ_BYTES - _incomplete_utf8_tail(raw_bytes)
        if truncated
        else None
    )
    return ScopedFileRead(
        content=content, truncated=truncated, next_offset=next_offset
    )


def _decode_capped_slice(raw: bytes, *, truncated: bool) -> str:
    """Decode a capped read slice as UTF-8, or mark it is not UTF-8.

    The incremental decoder is the point — the same rule as the coder fs
    tools' own (:func:`paa.coder.fs_read_tools._decode_utf8`, ADR-0045):
    an incomplete multi-byte sequence at the very end of a *truncated*
    slice is buffered during the feed and only rejected at the final
    flush, while a genuinely invalid byte raises during the feed. A
    whole-slice ``decode`` cannot make that distinction: a valid UTF-8
    file whose cap boundary lands inside a multi-byte character would be
    refused as binary. The flush failure is therefore a refusal only when
    the slice is the whole file (``truncated=False``); on a capped slice
    the content decoded so far is the complete, valid prefix — the
    partial character sits past the cap, in the truncated-away remainder.
    """
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    content = decoder.decode(raw, False)
    try:
        decoder.decode(b"", True)
    except UnicodeDecodeError:
        if not truncated:
            raise
        # Incomplete tail char at the cap boundary: the content decoded so
        # far is the complete, valid prefix — the partial character sits
        # past the cap, in the truncated-away remainder.
    return content


def _incomplete_utf8_tail(raw: bytes) -> int:
    """Length of an incomplete UTF-8 sequence ending a capped slice.

    The continuation cursor a capped read hands back must land on a
    character boundary: a window that ends inside a multi-byte character
    would make the *next* window begin with that character's trailing
    bytes, which a fresh decoder must refuse as invalid UTF-8 — paging
    would break on exactly the files that need it. Probing the last 1-3
    bytes with a fresh incremental decoder is the same machinery
    :func:`_decode_capped_slice` already trusts: a suffix that decodes to
    nothing without raising is buffered as an incomplete sequence, so the
    cursor steps back over it and the next window re-reads those bytes,
    decoding the straddled character whole. Plain ``utf-8`` (not the
    ``-sig`` variant), so a complete BOM-shaped suffix decodes to a
    character rather than being silently stripped and mistaken for an
    incomplete one.
    """
    for width in (1, 2, 3):
        if len(raw) < width:
            return 0
        decoder = codecs.getincrementaldecoder("utf-8")()
        try:
            if decoder.decode(raw[-width:], False) == "":
                return width
        except UnicodeDecodeError:
            continue
    return 0


def _positive_int(value: Any, name: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AcpError(INVALID_PARAMS, f"{name} must be an integer")
    if value < minimum:
        raise AcpError(INVALID_PARAMS, f"{name} must be >= {minimum}")
    return value


def _slice_lines(content: str, start_line: int | None, max_lines: int | None) -> str:
    """Apply the 1-based ``line``/``limit`` window to decoded content.

    Line semantics follow ACP's (1-based, ``limit`` caps the count served).
    Splitting on ``\\n`` only: the read already refused non-UTF-8 and NUL
    content, and re-interpreting ``\\r\\n`` here would edit the file's bytes
    under the reader.
    """
    lines = content.split("\n")
    start = (start_line - 1) if start_line is not None else 0
    if start >= len(lines):
        return ""
    selected = lines[start:]
    if max_lines is not None:
        selected = selected[:max_lines]
    return "\n".join(selected)

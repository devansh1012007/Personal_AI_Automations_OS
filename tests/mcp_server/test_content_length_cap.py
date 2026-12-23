"""The server refuses over-limit ``Content-Length`` frames before buffering (#105).

Every test runs ``read_frame`` under a timeout: a reader that waits for a body
that will never arrive is the failure mode this issue exists to prevent, so a
hang must show up as a test failure, not a stuck run.
"""

from __future__ import annotations

import asyncio

import pytest

from paa.mcp.protocol import MAX_CONTENT_LENGTH, read_frame
from paa.skills.adapters import mcp as client_adapter


async def _read(data: bytes | list[bytes], *, eof: bool = True) -> str | None:
    reader = asyncio.StreamReader()
    chunks = [data] if isinstance(data, bytes) else data
    for chunk in chunks:
        reader.feed_data(chunk)
    if eof:
        reader.feed_eof()
    return await asyncio.wait_for(read_frame(reader), timeout=2.0)


def test_client_and_server_share_one_cap() -> None:
    assert client_adapter._MAX_CONTENT_LENGTH == MAX_CONTENT_LENGTH == 4 * 1024 * 1024


@pytest.mark.asyncio
async def test_body_at_the_cap_is_accepted() -> None:
    body = b"x" * MAX_CONTENT_LENGTH
    frame = f"Content-Length: {MAX_CONTENT_LENGTH}\r\n\r\n".encode() + body
    got = await _read(frame)
    assert got is not None and len(got) == MAX_CONTENT_LENGTH


@pytest.mark.asyncio
async def test_oversized_header_closes_without_waiting_for_the_body() -> None:
    # Header only, no body, no EOF: a reader that tried readexactly would hang
    # until the timeout. The refusal must return None promptly instead.
    header = f"Content-Length: {MAX_CONTENT_LENGTH + 1}\r\n\r\n".encode()
    assert await _read(header, eof=False) is None


@pytest.mark.asyncio
async def test_huge_declared_length_never_reads_a_byte_of_body() -> None:
    header = b"Content-Length: 99999999999999\r\n\r\n"
    assert await _read(header, eof=False) is None


@pytest.mark.asyncio
async def test_negative_length_skips_the_block_and_keeps_the_session() -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(b'Content-Length: -5\r\n\r\n{"jsonrpc":"2.0","id":1}\n')
    reader.feed_eof()
    # The negative block yields an empty frame (the skip), then the session
    # carries on and the next line is read as a normal NDJSON frame.
    assert await asyncio.wait_for(read_frame(reader), timeout=2.0) == ""
    assert await asyncio.wait_for(read_frame(reader), timeout=2.0) == '{"jsonrpc":"2.0","id":1}'


@pytest.mark.asyncio
async def test_malformed_length_is_skipped_not_fatal() -> None:
    frame = b'Content-Length: abc\r\n\r\n{"jsonrpc":"2.0","id":2}\n'
    assert await _read(frame) == ""  # the malformed block yields an empty frame


@pytest.mark.asyncio
async def test_truncated_body_is_end_of_stream() -> None:
    assert await _read(b"Content-Length: 10\r\n\r\nabc") is None


@pytest.mark.asyncio
async def test_frame_split_across_chunks_reassembles() -> None:
    chunks = [b"Content-Le", b"ngth: 5\r\n", b"\r\nhel", b"lo"]
    assert await _read(chunks) == "hello"


@pytest.mark.asyncio
async def test_oversized_frame_followed_by_nothing_leaves_no_wedged_state() -> None:
    # After a refusal the reader is simply at EOF for the caller: a second
    # read on the same closed session returns None rather than blocking.
    reader = asyncio.StreamReader()
    reader.feed_data(f"Content-Length: {MAX_CONTENT_LENGTH + 1}\r\n\r\n".encode())
    assert await asyncio.wait_for(read_frame(reader), timeout=2.0) is None
    reader.feed_eof()
    assert await asyncio.wait_for(read_frame(reader), timeout=2.0) is None

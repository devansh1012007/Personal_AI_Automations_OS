"""Regression tests for paa_pipeline.client.serve malformed JSON frame handling (#352)."""

from __future__ import annotations

import io
import json

import pytest

from paa_pipeline.client import PipelineCtx, serve


@pytest.mark.asyncio
async def test_serve_skips_oversized_int_literal_value_error_frame() -> None:
    """A JSON frame with >4300 digits raises ValueError in json.loads; serve must skip it."""
    oversized = '{"id": 1, "method": "pipeline.ping", "params": {"n": ' + ("9" * 5000) + "}}\n"
    unknown_method = json.dumps({"id": 2, "method": "pipeline.unknown", "params": {}}) + "\n"
    stdin = io.StringIO(oversized + unknown_method)
    stdout = io.StringIO()

    async def _run(ctx: PipelineCtx) -> dict[str, str]:
        return {"ok": "yes"}

    await serve(_run, name="test-pipe", version="1.0.0", stdin=stdin, stdout=stdout)

    lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1
    assert lines[0]["id"] == 2
    assert "error" in lines[0]

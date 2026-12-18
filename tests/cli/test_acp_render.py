"""The ``paa acp client`` streamed-update rendering, pinned at the seams.

``_render_update`` is the operator's live view of an agent's ``session/update``
stream. Both defects the LOW sweep recorded lived here:

* a chunk ending in ``\\n`` got rich's own trailing newline *and* the explicit
  flush — every prose chunk rendered double-spaced;
* agent-controlled ``title``/``status``/``kind`` were interpolated into markup
  unescaped, so a bracket-shaped title was silently swallowed and a
  ``[/...]``-shaped one crashed the row into a MarkupError the update sink
  rendered as silence.

The agent's bytes are data, not markup — these pins keep them literal.
"""

from __future__ import annotations

import io
from typing import Any

from rich.console import Console

from paa.cli.acp import _render_update


def _render(update: dict[str, Any]) -> str:
    """One update through the renderer, captured as plain text."""
    buffer = io.StringIO()
    _render_update(Console(file=buffer, width=200), update)
    return buffer.getvalue()


class TestMessageChunkSpacing:
    """A streamed chunk's own line breaks are the only line breaks."""

    def test_a_chunk_ending_in_a_newline_is_not_double_spaced(self) -> None:
        update = {
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "hello\n"},
            }
        }
        assert _render(update) == "hello\n"

    def test_a_chunk_ending_in_a_space_still_flushes_the_line(self) -> None:
        update = {
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "hello "},
            }
        }
        assert _render(update) == "hello \n"

    def test_a_prose_chunk_renders_inline_without_markup_parsing(self) -> None:
        update = {
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": "see [this] note"},
            }
        }
        assert _render(update) == "see [this] note"


class TestAgentControlledTextIsLiteral:
    """title/status/kind are agent bytes: escaped, never markup."""

    def test_a_bracket_shaped_title_and_status_render_verbatim(self) -> None:
        update = {
            "update": {
                "sessionUpdate": "tool_call",
                "toolCallId": "call:1",
                "title": "fs[/red]",
                "status": "in [dim]flight",
            }
        }
        assert _render(update) == "tool: fs[/red] (in [dim]flight)\n"

    def test_a_bracket_shaped_unknown_kind_renders_verbatim(self) -> None:
        update = {"update": {"sessionUpdate": "note[/x]"}}
        assert _render(update) == "note[/x]\n"

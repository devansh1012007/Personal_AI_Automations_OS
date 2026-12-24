# #122: [Chat] Plain rail truncates by codepoints, TUI by display cells — CJK overflow; parity claim is false

Labels: bug, priority: low, area: chat

**Bug (low).** `plain.py::_print_rail` truncates statements by codepoints (`len(statement) > 34`, lines 443-445) while the TUI rail truncates by display cells (`widgets.py:77-83,646-653`). CJK/wide-glyph statements overflow the plain terminal column, and the comment claiming "both surfaces abbreviate the same fact the same way" is false. `_show_memory`'s `statement[:60]` has the same issue.
**Fix:** share one cell-aware truncate helper in `render.py` (textual-free) and use it on both surfaces. Also: plain readline history is not persisted across runs and there is no slash tab-completion — cheap wins while in there.


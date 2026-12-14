"""The bracket linter's core check."""

from __future__ import annotations

_PAIRS = {")": "(", "]": "[", "}": "{"}


def check(text: str) -> int:
    """The number of unbalanced brackets in ``text``.

    Every unmatched closer is unbalanced, and so is every opener left
    open at the end; a closer of the wrong kind counts as one
    unbalanced bracket (the mismatched opener it would have closed is
    left on the stack and counted at the end, if it stays open).
    """
    stack: list[str] = []
    unbalanced = 0
    for char in text:
        if char in "([{":
            stack.append(char)
        elif char in _PAIRS:
            if stack and stack[-1] == _PAIRS[char]:
                stack.pop()
            else:
                unbalanced += 1
    return unbalanced + len(stack)

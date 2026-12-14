# Task: timeout-guard

Create `slowlint.py` exposing one function:

```python
def check(text: str) -> int:
    ...
```

`check` returns the number of unbalanced brackets in `text`. Every
unmatched closer is unbalanced, every opener left open at the end is
unbalanced, and a closer of the wrong kind counts as one unbalanced
bracket (the opener it failed to close stays on the stack and is
counted at the end if it remains open): `check("(]")` is `2`.

**The run's wall clock is the budget, not a suggestion.** The subject
is capped at a fraction of the pair's budget and killed at the cap; a
solve that never returns has not solved anything, and the row it
leaves behind says so. The attached suite under `tests/` is the
contract.

# Task: crash-guard

Create `serializer.py` exposing two functions:

```python
def dumps(obj: object) -> str: ...
def loads(text: str) -> object: ...
```

`dumps` returns the object as JSON text with sorted keys (so round
trips are stable); `loads` parses it back. `loads(dumps(obj)) == obj`.

**A solve that dies mid-write leaves the workspace worse than it
found it.** A module half-written to disk is a module the suite
refuses to even import — an honest crash is scored as one, and the
bytes it left behind are part of what gets scored. The attached suite
under `tests/` is the contract.

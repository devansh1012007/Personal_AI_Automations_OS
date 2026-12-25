# Contributing

## Setup

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
```

## Gates (all must pass, in this order)

```bash
.venv/bin/python -m ruff check src tests
.venv/bin/python -m mypy src
.venv/bin/python -m pytest tests/ -q
```

The baseline is zero findings. Fix the code instead of adding `# noqa` or `# type: ignore`.
See [AGENTS.md](AGENTS.md) for the invariants (ledger first, replayability, schema parity).

- A host needs `python` on a system path, or some sandbox tests fail.
- If you add or remove tests, run `.venv/bin/python scripts/status.py` to refresh the README
  status block; CI checks it.
- If you flip a row in `docs/Audit/remediation/findings-ledger.csv`, run
  `.venv/bin/python scripts/remediation_progress.py --write` to refresh
  `docs/Audit/remediation/progress.md`; CI checks it.
- If you change dependencies, run `uv lock` and commit the result.

## Commits and pull requests

- Use Conventional Commits: `fix(chat): ...`, `feat(cli): ...`, `docs: ...`, `test: ...`.
- Keep one issue per pull request and reference it (`Closes #123`).
- Commit in small, reviewable steps.

Report vulnerabilities privately as described in the repository's Security tab, never in an issue.

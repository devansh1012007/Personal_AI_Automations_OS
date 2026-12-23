---
name: paa-quality-gate
description: Use when verifying any change in this repository before calling it done, before committing, or when ruff, mypy, or pytest fails. Covers the gate order, pytest markers, service containers, and the zero-findings policy.
---

# PAA quality gate

## The gate, in order

Run from the repo root with the project venv:

1. `.venv/bin/python -m ruff check src tests`
2. `.venv/bin/python -m mypy src`
3. `.venv/bin/python -m pytest tests/ -q`

Setup is `uv venv --python 3.12` then `uv pip install -e ".[dev]"`. The `dev` extra
resolves `paa[api]`, `paa[s3]`, `paa[attest]` and `paa[tui]`, so the documented install can
run every suite instead of silently skipping them.

Focused runs while iterating: `pytest tests/ledger -q`,
`pytest tests/ledger/test_replay.py::test_x -q`, `pytest -m "not slow"`, `pytest -m chaos`,
`pytest -m requires_graph`, `pytest -m requires_postgres` (needs `PAA_TEST_POSTGRES_DSN`).

## The baseline is zero

`ruff` and `mypy` report zero findings across `src/` and `tests/`. The rule is not "do not
expand the count" but "do not make it non-zero". Break it the usual ways and you have
broken it: an `# noqa` over a real finding, a `cast` where a check could be written, a
`# type: ignore` for a narrowing mypy cannot see, a type widened to `Any` so the check
stops mattering. Delete a stale directive; never silence a live finding.

The `S608`/`S105` ignores in `pyproject.toml` are per-file allow-lists for known-safe
patterns. Do not add a file to them. A single legitimate SQL-interpolation line takes a
per-line `# noqa: S608`, the convention in `memory/facts.py` and `skills/registry.py`.

A type error is a symptom, and the symptom is sometimes a lie about the code. Fix the
code, not the checker.

## pytest facts that change how you run it

- `asyncio_mode = "auto"`; fixtures are function-scoped and write into `tmp_path`.
- `filterwarnings = ["error::DeprecationWarning:paa.*"]` - a DeprecationWarning raised
  from `paa` fails the test. Fix the code, do not silence it.
- `--strict-markers` is on. Extras-gated tests carry a `requires_*` marker **and** a
  `skipif`/`importorskip` guard.
- Server-backed suites need a server, not just a driver: PostgreSQL via
  `PAA_TEST_POSTGRES_DSN` (the DSN names a server; the test creates and drops its own
  database), S3 via `PAA_TEST_S3_ENDPOINT`/`_ACCESS_KEY`/`_SECRET_KEY` (a second server
  uses the labelled spelling, e.g. `PAA_TEST_S3_SEAWEEDFS_ENDPOINT`).
- `PAA_TEST_VERBOSE=1` un-silences structlog.
- Some assertions depend on the host: the sandbox child `PATH` is
  `/usr/local/bin:/usr/bin:/bin`, so a host with no `python` in a system directory fails
  six tests. That is the host's fix (`python-is-python3`), never a reason to widen the
  sandbox `PATH`.

## Human-centred product verification (required for feature changes)

Read [docs/development/testing-and-quality.md](../../../docs/development/testing-and-quality.md) for the product-level testing contract. For any user-visible feature, integration, persistence, policy, recovery, or interface change:

- Identify the affected user journey and exercise it through the real public entry point (CLI, TUI, API, MCP, ACP, or other supported adapter).
- Test at least one realistic failure and the user's recovery path, not only the happy path.
- Inspect user-visible feedback and state transitions; verify the ledger, persisted state, effect journal, or evidence artifact agrees with what PAA reports.
- Test authorization/denial and secret handling when the operation crosses a trust boundary.
- Use real service/backend contract tests where the claim concerns that backend. A fake or skipped optional suite is not proof of production behavior.
- For TUI work, inspect actual terminal rendering, keyboard navigation, resize, narrow dimensions, and empty/loading/error/success states.
- Separate shipped behavior from roadmap claims. Record anything blocked, skipped, platform-specific, or not tested.
- Add a regression test that would fail if the defect were reintroduced.

A green ruff/mypy/pytest run is necessary, but never call a user-facing workflow complete without the scenario evidence appropriate to the change.

## Before you claim green

- Quote the actual command and its result. Never claim a test passed without running it.
- If a suite skipped, say so and why - a skip is the quietest way to not test something.
- README's status counts are approximate; the single status block is regenerated with
  `scripts/status.py --write`. Do not hand-edit it.
- There is no Makefile and no pre-commit hook here; CI is the enforcer. Run the gate
  yourself.

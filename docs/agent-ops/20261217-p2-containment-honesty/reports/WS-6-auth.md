# WS-6 — API authentication (P2-5, D2) — DONE

commit `5908e2e` · files: `api/app.py`, `config.py`, `cli/main.py`, `pyproject.toml`, `tests/api/test_auth.py` (new) + 5 fixture sites + the citation sweep

## What changed
1. **Token resolution (`resolve_api_token`)**: `PAA_API_TOKEN` env verbatim when set (nothing written); else `PAA_HOME/api-token` — read if present, generated (`token_urlsafe(32)`) and written **mode 0600 from the first byte** (`os.open` with `O_EXCL`, never create-then-chmod) if absent; an empty file is a named startup refusal.
2. **Enforcement**: one FastAPI dependency (`Authorization: Bearer <token>`, `hmac.compare_digest`, 401 naming where the token lives) on every mutating route — `POST /tasks`, `/tasks/{cid}/gate`, `/tasks/{cid}/correction`, `/signals`, `/memory/drain`. Read-only routes stay open. Rationale (plan D2): the loopback bind constrains the *network* path, not the *principal* — any local user could otherwise approve a gate.
3. **Settings**: `api_token` field (env `PAA_API_TOKEN`) + `_enforce_api_auth` model validator: `PAA_ALLOW_NON_LOOPBACK=1` refuses to start without `PAA_API_TOKEN` — the plan's literal rule. `paa serve` announces the token location at boot.
4. **Test plumbing**: the 5 `TestClient(create_app(...))` sites carry the app's resolved token; the escape-hatch serve test now sets the token the new contract requires.

## Acceptance mapping
"Approving a gate without the token fails; with it succeeds" — `test_a_gate_approval_without_the_token_is_refused` (401) + `..._with_the_token_reaches_the_runtime` (non-401). "With PAA_ALLOW_NON_LOOPBACK=1, refuse to start without PAA_API_TOKEN" — the validator pair.

## Evidence
- **Fail-first (stash-verified):** `ImportError: cannot import name 'API_TOKEN_FILENAME'` at BASE.
- 14 new auth tests; `tests/api/ tests/cli/ tests/deployment/ tests/test_config_settings.py tests/conventions/ tests/integration/` → **673 passed**; ruff + mypy clean.
- **The citation sweep this commit owed:** ~80 re-anchors (the P1 campaign's "re-point the citations your commits shifted" discipline), including the continuation shorthands, the `PINNED_ANCHORS` re-pin, and the config-guide rows for the three new env knobs.

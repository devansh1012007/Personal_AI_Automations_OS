# W0-62 Investigation: configurable session naming (model-generated or user-provided)

**Issue:** #62 — session names can be model-generated (auto title) or user-provided (manual set/rename at creation or later); a setting controls the mode and allows override.
**Repo:** `/home/z/my-project/work/PAA` (Python 3.12, src-layout). Read-only investigation; no files modified.

---

## 1. Summary verdict

Chat sessions have **no table of their own and no name/title anywhere today**. A session *is* a ledger lineage: its id is the `correlation_id` (lineage key) of `CHAT_SESSION_STARTED` events, and everything about it is *folded* from those events (`src/paa/chat/session.py:1-27`, `fold_session` at `src/paa/chat/session.py:218`). There is no `name`/`title` column in either relational schema; the only `session_name` column in the repo lives on `hot_serving_sessions` (`src/paa/storage/relational/schema_sqlite.sql:411-425`), which is the **dormant legacy task-session table from the RFC** — used only by backup tooling (`src/paa/backup/manifest.py:143`, `importer.py:315`, `exporter.py:233`), never by chat.

**Verdict: no relational schema change is needed.** The repo's own doctrine (`session.py:6-10`: "no private session index … a second place for session state would be a second truth") points to the *ledger-first* design: a new `CHAT_SESSION_NAMED` event on the session's own lineage carrying a bounded name, folded like every other session field. This satisfies all three acceptance criteria with **zero migration risk** — the ledger's `payload` column is a JSON text column, so new event types need no DDL. The migration machinery (v10/ADR-0063) is documented below anyway, because it is the convention the implementer must follow *if* the team rejects the event-sourced design and insists on a column, and because it is the reference pattern for "how this repo does schema changes".

The changes are confined to: `core/types.py` (one enum member), `ledger/replay.py` + `ledger/recovery.py` (two frozensets), `chat/session.py` (journal method + fold field), `chat/service.py` (rename/auto-title API), `config.py` (one `Literal` setting), `cli/chat.py` (`--name` flag), `tui/chat/app.py` + `screens.py` + `widgets.py` + `plain.py` (`/rename` command + rendering), plus tests.

---

## 2. Current session model (file:line)

### 2.1 Identity and persistence

- **Session = ledger lineage.** `src/paa/chat/session.py:1-27` (module docstring): "the ledger is the truth, so a chat session has no table of its own. One session IS one correlation lineage — the session id *is* the lineage key".
- **Identifier today:** `uuid.uuid4()` minted in `ChatService.create_session` (`src/paa/chat/service.py:189`); the lineage key is the event `correlation_id` (`src/paa/chat/session.py:331-337`).
- **Record:** `ChatSessionRecord` (`src/paa/chat/session.py:191-215`) — fields: `session_id, created_at, scope, mandate_ref, status, stopped_reason, model, cross_session_episodic, turns_proposed/completed/failed/cancelled, tokens_consumed, state_version`. **No name field.** Every field is derived; nothing is written anywhere (`session.py:193-199`).
- **Storage substrate:** SQLite (WAL) by default, PostgreSQL via dialect seam (ADR-0001/0025); the ledger table is `system_state_ledger` (`src/paa/storage/relational/schema_sqlite.sql:36`); chat events' free text is deliberately *not* stored verbatim — payloads carry SHA-256/length/shape preview only (`src/paa/core/types.py:282-292`); verbatim message text lives in `cold_lake_signals` channel `chat.turn` (`session.py:62`, schema `schema_sqlite.sql:130-183` with the v10 `session_id` column at line 162).
- **Schema files:** `src/paa/storage/relational/schema_sqlite.sql` and `schema_postgres.sql` — table-for-table / column-for-column identical, enforced by `tests/storage/test_schema_parity.py:78-111` (types may differ; any table/column drift fails the build).
- **The unused `hot_serving_sessions` table** (`schema_sqlite.sql:411-425`, `session_name TEXT NOT NULL` at :413; `schema_postgres.sql:368`): referenced only by backup manifest/import/export (`src/paa/backup/manifest.py:143`, `importer.py:315,1014`, `exporter.py:233`) and by migration v3's JSONB-column list (`migrations.py:828`). **No runtime code writes or reads it for chat.** Do not "use the existing column" — it belongs to the unimplemented RFC task-session model and is out of play.

### 2.2 Lifecycle surfaces today

- **Service:** `ChatService` (`src/paa/chat/service.py:91`): `create_session(scope, mandate_ref)` at `service.py:185-203` (appends `CHAT_SESSION_STARTED` with payload `{v, session_id, scope, mandate_ref, model, cross_session_episodic}` — `session.py:357-365`); `resume_session` (fold, raises `SessionNotFoundError` at `service.py:205-219`, exception class `session.py:610`); `require_session` (O(1) existence probe, `service.py:221-242`); `list_sessions` (`service.py:244-246` → `session.py:568-600`, scan of `CHAT_SESSION_STARTED` via `LedgerStore.events_since`, newest first); `end_session` (`service.py:248-262`); `send` (`service.py:266-328`).
- **Journal:** `ChatSessionJournal` (`src/paa/chat/session.py:299`) — appends the event vocabulary with ADR-0008 idempotency keys (attempt 0 + discriminator; `session.py:326-338`). Bounded free text precedent: `scope`/`mandate_ref` pass `_bound_reason` (200-char cap, `session.py:82,170-173`) — **a session name fits exactly this discipline**.
- **CLI:** `paa chat` sub-app (`src/paa/cli/chat.py:125-129`): flags `--session/--resume` (id only, `chat.py:330-336`), `--model` (`chat.py:337-342`), `--plain`, `--console`, `--theme`. **No name flag, no non-TUI session-list command** — the "ids" the refusal message points to are the TUI `/sessions` screen's (`chat.py:147-150`).
- **TUI:** `src/paa/tui/chat/app.py:182-289` — the single-source `_COMMANDS` table (issue #124) from which both the slash set (`SLASH_COMMANDS`, `app.py:293-295`) and the Ctrl+P palette derive; existing argument-taking command precedent: `/model <name>` → `model_command` (`app.py:259-265`, handler `app.py:1396-1435`; opt-in persistence `/model save` → `set_env_key`, `app.py:1437-1469`). Sessions screen: `SessionsScreen` (`src/paa/tui/chat/screens.py:355-403`) — bindings `enter:switch, a:archive, r:refresh` (`screens.py:360-365`). Session card render shows only `str(record.session_id)[:12]…` (`src/paa/tui/chat/widgets.py:981-1012`, body at :1000-1006). Header: `ChatApp._refresh_header` (`app.py:852-862`).
- **Plain loop:** `PLAIN_SLASH_COMMANDS` (`src/paa/tui/chat/plain.py:84-92`, dispatched at `plain.py:566`); `/sessions` handler at `plain.py:575,609-610`.
- **MCP door:** `create_session(scope=_MCP_SCOPE)` at `src/paa/mcp/server.py:1087` — shares `require_session` (per commit f72ad44a). Out of scope for v1 naming unless required.

---

## 3. Migration / schema convention (the reference example)

**No migration is required for the recommended plan.** This section records the exact convention for the contingency where a column is mandated (and for the next schema change in this repo generally), studied from the most recent prior change.

### 3.1 The machinery

- `src/paa/storage/relational/migrations.py` — `MIGRATIONS: tuple[Migration, ...]` (`migrations.py:2570-2705`); `SCHEMA_VERSION = MIGRATIONS[-1].version` (`migrations.py:2708`), currently **10**. `MigrationStep`/`EngineStep`/`GuardedStatement` at `migrations.py:449,476`. Every step is **guarded**: the guard SQL returns a row iff work is still needed; statements run only then; re-running is a no-op (module docstring, `migrations.py:1-40`).
- Both `.sql` files are create-from-scratch (`CREATE ... IF NOT EXISTS`) — they describe a *fresh* database; the migration list carries an *existing* one forward (`migrations.py:4-16`).
- SQLite vs PostgreSQL halves are separate per step (`sqlite=EngineStep(...)`, `postgres=EngineStep(...)`); PostgreSQL guards use the `SCHEMA_PLACEHOLDER` (`$schema$`) with `schema_scoped=True` (`migrations.py:245-265`).
- `tests/storage/test_migrations.py` enforces the shape: versions contiguous (`:660`), every step guarded (`:686`), a **migrated database has the same shape as a fresh one** (`:937`), reversal tests, and v10-specific tests (`:1342-1487`).
- `tests/storage/test_postgres_migrations.py` re-tests migrations against a live server, gated behind `requires_postgres` (`:83-84`; marker declared `pyproject.toml:138`; skipped without the psycopg extra + `PAA_POSTGRES_*` env).

### 3.2 Concrete prior example: v10, the signal `session_id` column (ADR-0063, issue #107)

Commits, in order:
1. `f72ad44a` **feat(storage): session column, window index, and bounded session reads (#107)** — touched exactly: `src/paa/storage/relational/schema_postgres.sql` (+21), `schema_sqlite.sql` (+21), `migrations.py` (+248: three step builders `_signal_session_column_step` at `:1954-2001`, `_signal_session_index_step` at `:2004-2059`, `_signal_session_backfill_step` at `:2062-2100`), `coldlake/signals.py`, `chat/loop.py`, `chat/service.py`, `mcp/server.py`.
2. `60844aba` **docs(adr): ADR-0063** + `docs/adr/README.md` index row + live-postgres migration test + **README status block regen**.
3. `bb04696d` follow-up: index carries the full total order (id DESC joins the key).

Exact steps, if a column were needed (mirror these for a `chat session names` table):
1. Add the column **last** in both `.sql` files (ALTER TABLE appends; fresh and migrated column orders must agree — `schema_sqlite.sql:159-161` comment + the shape test).
2. Add `Migration(version=11, description=..., steps=(...))` to `MIGRATIONS` (`migrations.py:2693-2704` is the v10 entry to copy); one step per concern (column / index / backfill), each with guarded SQLite **and** PostgreSQL halves.
3. Column guard: SQLite `pragma_table_info` / PostgreSQL `information_schema.columns` (`migrations.py:1967-1999`); index guard: `sqlite_master` / `pg_class`+`pg_namespace` (`migrations.py:2020-2057`); Python backfill guard asks the finished effect and the action is a Python loop (`migrations.py:2073-2100`).
4. Write the ADR (`docs/adr/0063-signal-session-column.md` is the template; next free number is **0064**) + index row in `docs/adr/README.md`.
5. Tests: extend `tests/storage/test_migrations.py` (reversal, backfill, re-run no-op, fresh-vs-migrated shape) and `tests/storage/test_postgres_migrations.py`; parity is already locked by `test_schema_parity.py` (no edit needed if both files change together).
6. Regenerate README status block (`python scripts/status.py --write`, `scripts/status.py:5-7`) since file counts change.

---

## 4. Recommended plan (ledger-first; no schema change)

### 4.1 Core: names as ledger events

**`src/paa/core/types.py`** — add enum member after `CHAT_SESSION_STARTED/ENDED` (`types.py:293-294`):
```python
CHAT_SESSION_NAMED = "CHAT_SESSION_NAMED"   # {v, session_id, name, source}
```
Payload discipline (matches `scope`/`mandate_ref`, not message text): bounded free text, `source: "user" | "model"`.

**`src/paa/ledger/replay.py`** — add to `_NO_PHASE_CHANGE` (`replay.py:510-549`; chat siblings at :529-536) or the projection treats it as a phase mover. **Non-optional.**

**`src/paa/ledger/recovery.py`** — add to `_CHAT_EVENT_TYPES` (`recovery.py:489-497`). **Non-optional**: `_is_chat_only_lineage` (`recovery.py:888-897`) classifies lineages via that frozenset; a naming event missing from it would make a chat lineage look like resumable *work* to the boot sweep.

**`src/paa/chat/session.py`**:
- `CHAT_EVENT_TYPES` frozenset gains the new member (`session.py:98-109`).
- New bound: `_MAX_NAME_CHARS: Final = 80` (name is display text; 200 is the generic reason cap — a tighter dedicated cap reads better and keeps payloads small).
- `ChatSessionJournal.session_named(*, name: str, source: str)` — appends `CHAT_SESSION_NAMED` with payload `{v, session_id, name: name[:_MAX_NAME_CHARS], source}`, discriminator `f"session-named:{text_sha256(name)[:12]}"` (the recall precedent embeds a content hash in the discriminator, `session.py:526`) so re-setting the same name dedupes (ADR-0008) while different names are distinct rows.
- `ChatSessionRecord` gains `name: str | None = None` and `name_source: str | None = None` (`session.py:191-215`; frozen+slots dataclass — appending fields is compatible).
- `fold_session` (`session.py:218-296`): on `CHAT_SESSION_NAMED`, `name = _safe_str(payload.get("name"))` and `name_source = _safe_str(payload.get("source"))` — last event wins (the record is a view, `session.py:196-199`). Fold stays total (unknown/missing payloads fold to the previous name).

### 4.2 Storage/service API

**`src/paa/chat/service.py`**:
- `create_session(*, scope, mandate_ref, name: str | None = None)` (`service.py:185-203`): when `name` is given, append `session_named(name=..., source="user")` right after `session_started`.
- `rename_session(session_id, name: str, *, source: str = "user") -> ChatSessionRecord`: `require_session` probe (`service.py:221-242`) then `ChatSessionJournal(...).session_named(...)`; returns the re-folded record. (Renaming an unknown id raises `SessionNotFoundError`, mirroring `resume_session` at `service.py:205-219`.)
- **Auto-title path** (mode `"auto"`): after `result = await ChatLoop(journal).run(task, facade)` in `send` (`service.py:327`) returns `completed`: if `self._settings.session_naming == "auto"` and the session is not yet named **and not already attempted in-process** (memoize a `self._named_attempts: set[uuid.UUID]` so steady-state turns pay nothing — the fold must not return to the per-turn hot path, which issue #107 removed at `service.py:223-235`), fold once (`session_record`, `session.py:560-565`); if `record.name is None`, build one small prompt from the turn's user text (`send` has it at `service.py:267-281`) — e.g. `"Name this conversation in at most 6 words. Reply with the name only.\n\n" + text[:500]` — call the **chat model seam** `self._model.reply(prompt, on_delta=None)` (`ChatModel` protocol, `src/paa/chat/loop.py:205-217`; held at `service.py:119`), truncate to `_MAX_NAME_CHARS`, append `session_named(name=..., source="model")`. Any model failure degrades silently (log + skip) — the turn already succeeded; a name must never cost a turn.
- **Override semantics:** manual rename always wins over auto: auto only fires when `record.name is None` (`source="user"` names therefore suppress auto forever; a later `/rename` re-sets `source="user"`). This implements "allow overriding" from the issue.

### 4.3 Model-generated names — which seam to reuse

The codebase has exactly two cheap-model patterns; reuse **the chat seam** for v1:
1. **`ChatModel.reply(prompt, on_delta=None) -> ChatReply`** (`src/paa/chat/loop.py:205-217`) — already in the service's hand, `echo` default keeps tests/offline deterministic (`ChatSettings.model` docs, `src/paa/config.py:1336-1347`). This is the recommended path.
2. `ModelLike.complete_structured(prompt, schema)` over the escalation router (`src/paa/agents/reasoning.py:47-53`; runtime adapter `src/paa/runtime.py:180-231`) — the pattern `LLMFactExtractor` uses (`src/paa/memory/creator.py:958-1037`, prompt at :1023-1031), wired from `settings.memory.extraction_model` with degrade-never-raise (`runtime.py:1834-1876`, `creator.py:964-967`). Choose this only if a *separate cheaper* naming model is wanted (see Open questions).

### 4.4 Config setting

**`src/paa/config.py`**, in `ChatSettings` (`config.py:1333-1384`):
```python
#: Session naming mode: "auto" names a session via one model call after its
#: first completed turn (manual rename always wins); "manual" (default)
#: names only when the operator does. Env: PAA_CHAT__SESSION_NAMING.
session_naming: Literal["auto", "manual"] = "manual"
```
Typing follows the repo's enum convention (`backend_relational: Literal["sqlite","postgres"]` at `config.py:89`; `cold_lake_gc` at `config.py:1058`). Default `"manual"` matches the opt-in posture of `cross_session_episodic=False` (`config.py:1363-1370`) and `save_model_choice=False` (`config.py:1353`) — auto naming spends a model call, so it is the operator's word, not a default. Nested env delimiter is `__` (`config.py:1393-1395`), so the env var is `PAA_CHAT__SESSION_NAMING=auto`. mypy strict: `Literal` needs no extra typing.

### 4.5 CLI / TUI surfaces

- **CLI flag at creation:** `src/paa/cli/chat.py` — add `--name` option to the `chat` callback (`chat.py:322-357`), thread through `_run_tui` (`chat.py:250-282`) / `run_plain_session` (`chat.py:400-403`) into the first `create_session` call. Refuse empty string (the `_parse_session_id` early-refusal pattern, `chat.py:132-151`).
- **TUI rename command:** add one `_CommandSpec(name="/rename", help_text="name this session (/rename <name>)", display="rename — name this session", slash=lambda chat, argument: chat.rename_command(argument), palette=...)` to `_COMMANDS` (`src/paa/tui/chat/app.py:182-289`) — both the slash set and the palette derive from the table, so one row lights both (`app.py:178-180,293-295`). Handler `ChatApp.rename_command(argument)` modeled on `model_command` (`app.py:1396-1435`): bare `/rename` shows the current name; `/rename <text>` calls `service.rename_session` and refreshes. Update `SessionCard` (`src/paa/tui/chat/widgets.py:981-1012`) to render `record.name` as the first line when present (fallback unchanged); header via `_refresh_header` (`app.py:852-862`). Optional: binding `n: rename` on `SessionsScreen` (`screens.py:360-365`) for the highlighted card.
- **Plain loop:** add `"/rename"` to `PLAIN_SLASH_COMMANDS` (`src/paa/tui/chat/plain.py:84-92`) + dispatch arm at `plain.py:566`; render names in the plain `/sessions` listing (`plain.py:609-610`).

### 4.6 Tests to create / touch

New:
- `tests/chat/test_session_names.py` — fold semantics (last name wins; malformed/oversized payloads fold defensively; `name_source`), journal idempotency (same name redelivery dedupes via the discriminator; different names are distinct rows), service `create_session(name=...)` / `rename_session` (unknown id raises `SessionNotFoundError`), auto-title with a deterministic `ChatModel` double (one call, bounded prompt/truncation, `source="model"`, failure degrades without failing the turn), auto suppressed after a user name, `list_sessions` carries names. Model the fixture on `tests/chat/test_sessions.py:68-107`.
- `tests/cli/test_chat_name_flag.py` (or extend `tests/cli/test_chat_startup_refusals.py`) — `--name` reaches `create_session`; empty name refused before boot (`chat.py:132-151` pattern).

Touch (vocabulary pins — the new EventType must join every list):
- `tests/chat/test_sessions.py:54-63` (`CHAT_EVENT_TYPES` tuple) and the hypothesis replay test (`:387-427` — any ordering projects cleanly and folds to its multiset counts).
- `tests/chat/test_chat_events.py`, `tests/chat/test_replay_chaos.py` (chat event vocabulary/replay pins).
- `tests/tui/test_chat_app.py` (slash dispatch + `/rename` handler), `tests/tui/test_plain.py` (plain `/rename`), `tests/tui/test_screens.py` (SessionsScreen render; note the existing guard at `:189` — a screen must not advertise actions it lacks).
- No `tests/storage/` changes under the recommended plan.

### 4.7 Docs / housekeeping

- `docs/user_guide.md` (chat surface docs) + `docs/modules/cli.md` if it lists chat flags.
- Optional but recommended: a short ADR-0064 ("session names are ledger events, not a table") documenting why the columnless design was chosen — the repo writes ADRs for exactly this class of decision (ADR-0063 was the last; index in `docs/adr/README.md`). If written: index row + `tests/conventions/test_docs_references.py` will check any `path:line` refs.
- **README status block regeneration is mandatory** when src/tests file counts change: `python scripts/status.py --write` (`scripts/status.py:5-7`); `--check` gates it.

---

## 5. Risks & conventions

- **Schema parity lock (contingency only):** if any column/table is added, BOTH `schema_sqlite.sql` and `schema_postgres.sql` must change identically — `tests/storage/test_schema_parity.py:78-111` fails on table or column drift; a migration in `MIGRATIONS` (v11) with guarded per-engine steps; fresh-vs-migrated column order must agree (add columns last — `schema_sqlite.sql:159-161`); live-postgres test in `tests/storage/test_postgres_migrations.py` (marker `requires_postgres`, `pyproject.toml:138`; skipped locally without driver/server — parity is what protects the default suite).
- **Event-vocabulary blast radius (real risk in the recommended plan):** the new `EventType` must land in **four** frozensets or systems silently misbehave — `chat/session.py:98` (`CHAT_EVENT_TYPES`), `ledger/replay.py:510` (`_NO_PHASE_CHANGE`), `ledger/recovery.py:489` (`_CHAT_EVENT_TYPES`), and the test tuples (`tests/chat/test_sessions.py:54-63`). Missing the recovery one reclassifies chat lineages as resumable work; missing the replay one makes a naming event a phase mover.
- **Hot-path discipline:** do not fold the lineage per turn to check "named yet" — issue #107 removed exactly that cost (`service.py:223-235`); memoize the auto-title attempt per process.
- **Payload discipline:** message text never enters payloads (`core/types.py:282-292`) — a session *name* is operator/model display metadata like `scope`/`mandate_ref` (bounded, `session.py:357-365`), not turn text; keep it bounded and never derive it from raw transcripts beyond the small bounded prompt excerpt.
- **Tooling:** `ruff check src tests` and `mypy src` (AGENTS.md:25-26); ruff line-length 100 + bandit `S` on (`pyproject.toml:147,152`); mypy `strict = true` (`pyproject.toml:209`); pytest `--strict-markers --strict-config` (`pyproject.toml:130`). The baseline is **zero findings / zero errors** and no new `# noqa` / `# type: ignore` may be added (AGENTS.md:39-46). **No new dependencies.** No new SQL is built in the recommended plan, so no `S608` exposure.
- **Conventions tests:** `tests/conventions/test_docs_references.py` (path:line refs must resolve), `test_import_conventions.py` (one-way import graph — keep config→service→tui direction as-is), `test_tui_collection_guard.py`, `test_ruff_selector_floor.py`.
- **ADR numbering:** next free ADR is 0064 (`docs/adr/README.md` index; 0063 is the last entry, accepted 2026-12-24).

---

## 6. Scope boundary

In scope: the event type + journal + fold + record field; service rename/create-name/auto-title; the `session_naming` setting; `/rename` in TUI and plain loop; `--name` CLI flag; rendering in SessionCard/plain listing; tests; docs; README status regen.

Out of scope (explicitly):
- Any change to `hot_serving_sessions` (dormant RFC table, used by backup tooling only).
- MCP server naming surface (`src/paa/mcp/server.py:1087`) unless the PR wants it — flag it as follow-up.
- A dedicated `naming_model` setting (beyond `session_naming`) — see Open questions.
- Fork/branch (issue #62 says nothing about forking; `/fork` is a notice stub at `app.py:243-249`).
- Postgres-specific work beyond what parity already guarantees (no DDL in the recommended plan).

---

## 7. Open questions

1. **Default mode** — `"manual"` (recommended, opt-in posture) vs `"auto"`: with the default `echo` model, auto titles would be deterministic-but-echo-shaped (the echo provider replays input, `config.py:1336-1347`); recommend `"manual"` default and document that `"auto"` with `echo` yields echo-derived names, or skip auto when `model == "echo"` (decision needed before implementation).
2. **Separate cheap naming model?** Reuse the turn model (`ChatModel`, recommended v1) or add `ChatSettings.naming_model` mirroring `MemorySettings.extraction_model` (`config.py:356`) + `LLMFactExtractor`-style wiring (`runtime.py:1834-1876`)? Deferred; keep the seam single until asked.
3. **Auto-title trigger** — after first completed turn only (recommended; one call, bounded) vs after N turns / on session end. The issue text ("auto-summarized title from the conversation/task") is satisfied by the first-turn trigger.
4. **Rename idempotency vs history** — the discriminator design keeps *every distinct* name as a row (history preserved in the lineage); re-setting the same name dedupes. Confirm this is desired vs "replace" semantics (a delete/compact is anti-ledger; recommended: append-only).
5. **ADR-0064 now or later** — recommended now (cheap, matches repo culture); blocking? No.
6. **MCP/API rename surface** — needed for acceptance? Acceptance criteria as written are CLI/TUI-only.

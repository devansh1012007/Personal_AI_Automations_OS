# Module: Skills (`src/paa/skills/`)

## Module identity

- **Name:** Skills (Unified Skill Adapter)
- **Path:** `src/paa/skills/`
- **Main responsibility:** Discover, authorize, invoke, and validate skills via a single dispatch state machine; secret broker; Claw-Hub / Marketplace / MCP / native adapters.
- **Architectural layer:** Integration
- **Entrypoints:** `UnifiedSkillAdapter.dispatch()`, `SkillRegistry.register()/search()`
- **Public interfaces:** `SkillContract`, `SkillInvocation`, `SkillResult` (`contracts.py`); `SkillRegistry` (`registry.py`); `UnifiedSkillAdapter` (`usa.py`); `SecretBroker`, `SecretValue` (`secrets.py`); `SkillAdapter`, `SecretProvider` (`adapters/base.py`); `ClawHubAdapter`, `MarketplaceAdapter`, `MCPClient`/`McpServerAdapter`, `NativeAdapter` (`adapters/`)
- **Other modules that depend on it:** None outside `src/paa/skills/` — skills is self-contained and not yet wired into the orchestrator's main task path (`__init__.py` consumers note)

## Purpose and responsibilities

RFC §8: a skill contract is the only thing trusted about a skill before
execution. The Unified Skill Adapter (`usa.py`) dispatch pipeline:
1. Discover/resolve contract.
2. Compile intent (input_schema validation).
3. Authorize: `required_permissions ⊆` mode grants, **before** sandbox boots.
3.5. Always-gate risk threshold: the *effective* risk (declared value raised by the permission/provider floors of `risk_gate.py` — metadata cannot lower it) is compared against `always_gate_risk_profile`; at or above it dispatch pauses for the bound approval callback or refuses, still before sandbox boots.
4. Sandbox-mount + invoke via adapter.
5. Bound secret proxy (skill never receives the secret).
6. Validate output against `output_schema`.
7. Reliability adjustment (EWMA, 2:1 down:up ratio).

## Internal implementation

### `contracts.py` — SkillContract
Frozen pydantic v2 (corrected from RFC's v1 `regex=`/`@validator`, `skills/contracts.py:439`):
`skill_name` (pattern), `provider` (claw_hub/mcp_server/native/marketplace),
`version` (semver), `description`, `input_schema`/`output_schema`,
`risk_profile` [0,1], `required_permissions`, `reliability_weight`, `invocation`,
`source_uri`, `source_checksum`, `signature`. `key = f"{name}@{version}"`
(`skills/contracts.py:634`). `parse()` wraps Pydantic errors into `SkillContractError` without
echoing input data (`skills/contracts.py:695-717`).

### `skills/registry.py` — SkillRegistry
CRUD over `hot_serving_skill_registry`; idempotent on `(skill_name, version)` +
content (UNIQUE on `skill_name`; same version + unchanged content = no-op,
changed content or new version = in-place rewrite).
`search()`: semantic if vector store supplied, else trigram/`LIKE` + bounded
Jaccard re-rank; corrupt rows tolerated (logged, returned None) (`skills/registry.py:290`,
`:456`).

### `usa.py` — UnifiedSkillAdapter
`dispatch(skill_name, arguments, mode, sandbox, secret_broker, ...)` →
`SkillResult`. Raises `SkillContractError` (unknown/inactive skill, no adapter)
or `PermissionDeniedError` before execution (`:168`) — now for missing
permissions *and* the deterministic risk gate: an effective risk at or above
`always_gate_risk_profile` (floors from `risk_gate.py`) is refused unless the
optional `gate_callback` approves.
`_BoundSecretProxy` delegates to broker with bound grants — adapter cannot
widen permissions (`:70`). `_finalise()` validates output via `SchemaValidator`
and nudges reliability (`:239`).

### `secrets.py` — SecretBroker
Host-side secret broker. Skills emit `get_secret` system call; host resolves
after `PERM_SECRET_READ` check (`skills/secrets.py:495`). Plaintext only in host process one
call; `SecretValue.__str__`/`__repr__`/`__format__` return `"***"` (`skills/secrets.py:129`).
Encryption: Fernet (AES-128-CBC + HMAC-SHA256, PBKDF2 200k) if `cryptography`
installed, else XOR dev fallback loudly warned (`skills/secrets.py:268`/`skills/secrets.py:305`). `lease()`
invalidates handle on exit (`skills/secrets.py:522`). Audit log of accesses/denials (`skills/secrets.py:580`).

### `skills/adapters/`
- `base.py`: `SkillAdapter` ABC (`discover`/`invoke`), `SecretProvider` protocol,
  adapter `SkillResult`.
- `native.py`: in-process callables (sync offloaded to thread; `get_secret`
  injected if signature declares it).
- `mcp.py`: embedded MCP client, JSON-RPC 2.0 over stdio; autodetects framing;
  spawns the server through a `SandboxSession` (env allowlist, workspace jail,
  memory ceiling, tree kill — refuses to run unsandboxed, the claw_hub rule);
  `McpServerAdapter` runs start→initialize→work→close per operation and gates
  every tool on `manifest ∩ mandate ∩ policy`, journalling refusals as
  `TOOL_CALL_DENIED` ledger rows when a ledger is bound.
- `marketplace.py`: installed packages under `PAA_HOME/skills/installed/<name>/<version>/`; selects the highest SemVer per skill, stamps marketplace provenance, and delegates the contained invocation to `ClawHubAdapter`.
- `claw_hub.py`: OpenClaw skill directories (`SKILL.md` + Python scripts);
  runs entrypoints under sandbox with skill dir mounted read-only; args via
  JSON file in argv (`--paa-args`), never env (`skills/adapters/claw_hub.py:77`).

## Inputs and outputs

| Operation | Input | Output | Side effects |
|---|---|---|---|
| `USA.dispatch(skill, args, mode, ...)` | skill name + args + mode | `SkillResult` | may run sandboxed skill; updates reliability |
| `SkillRegistry.register(contract)` | `SkillContract` | `SkillContract` | upserts `hot_serving_skill_registry` |
| `SkillRegistry.search(intent)` | intent string | list of contracts | read only |
| `SecretBroker.get_secret(name, granted, ...)` | name + grants | `SecretValue` | audit log entry |

## Dependencies and connections

| Component | Relationship | Why | Source |
|---|---|---|---|
| `USA` → `SkillRegistry` | `discover()` | Find contract | `usa.py:193` |
| `USA` → adapter | `invoke()` | Run skill | `usa.py:203` |
| `USA` → `SecretBroker` | bound proxy | Skills never get secrets | `usa.py:168` |
| `USA` → `SchemaValidator` | `validate_tool_output()` | Validate skill output | `src/paa/skills/usa.py:239` |
| `ClawHubAdapter` → `Sandbox` | `run(spec)` | Contained skill entrypoint | `claw_hub.py:434` |
| `MCPClient` → `SandboxSession` | stdio JSON-RPC over the duplex session | contained MCP server session | `mcp.py` |

## Runtime behavior

- `cryptography` imported lazily (never at module scope) — XOR fallback keeps
  minimal install importable (`secrets.py:205`).
- Adapter `invoke` returns adapter `SkillResult`; USA wraps into runtime
  `SkillResult` with `output_valid`/`schema_errors` (`src/paa/skills/usa.py:239`).

## Failure behavior

- Unknown/inactive skill or no adapter → `SkillContractError` (`usa.py:168`).
- Missing permissions → `PermissionDeniedError` (`usa.py:168`).
- Corrupt registry row → logged, returned as None (`skills/registry.py:456`).
- Adapter invoke exceptions → `ok=False` in `SkillResult` (samples for
  optimiser, `usa.py` docstring).

## Modification impact

- Adding an adapter: implement `SkillAdapter`, register its factory with
  `adapters.registry.register_adapter`, and wire provider-specific construction
  at the owning dispatch surface (for chat, `ChatExtensionSurface._usa_for`).
- Changing `required_permissions` enforcement affects all skill invocations.
- Tests: `tests/skills/` (51 tests per README).

## Known gaps

- Skills is self-contained; no external consumers in `src/` beyond the package
  itself — not wired into the orchestrator's main task path.
- No marketplace UI or user/payment model; publishing is the signed CLI door (`paa pipeline publish`) onto an operator-hosted hub (`README.md:267`).

## Related documents

- [`modules/storage.md`](storage.md) — `hot_serving_skill_registry`.
- [`modules/sandbox.md`](sandbox.md) — Claw-Hub containment.
- [`modules/validation.md`](validation.md) — `SchemaValidator` for output.
- [`architecture/component-interactions.md`](../architecture/component-interactions.md) — skills not yet in main path.
- [`README.md` marketplace gaps](../../README.md)

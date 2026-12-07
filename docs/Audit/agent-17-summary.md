# Agent 17 Audit Summary — CLI, FastAPI, ACP, docssite & Daemon UX

**Full report:** `agents/agent-17-cli-api-acp.md` (36,051 bytes) · **Skill:** `skills/agent-17-cli-api-acp/SKILL.md`

## Scope
Audit every non-chat user surface for correctness and UX: command consistency, error messages, exit codes, machine-readable output, API envelopes, daemon lifecycle, and first-run experience.

## Assigned primary scope
- src/paa/cli/
- src/paa/api/
- src/paa/acp/
- src/paa/docssite/
- tests/cli/
- tests/api/
- tests/acp/
- tests/daemon/
- tests/docssite/

## Files reviewed (report lists ~49 referenced entries; exact list in full report)

## Findings summary
**Total: 19** — Low: 9, Medium: 3, Nit: 3, High: 2, Improvement: 2

## Key findings
- **F-17-01** — API keys placed only in `.env` are ignored by the Anthropic/Gemini providers while doctor, docs and registry promise the `.env` workflow
- **F-17-02** — `paa acp client` leaks the spawned agent process tree on any error path (timeout, broken pipe, refusal)
- **F-17-03** — Invalid configuration crashes most commands with a traceback; the named refusal exists only on `serve` and `init`
- **F-17-04** — `paa submit` / `paa run` / `paa pipeline run builtin.plan-execute-critique` exit 0 when the task fails — contradicting the rest of the surface and the "exit codes are truthful" invariant
- **F-17-05** — `paa serve`/Daemon has no single-instance guard: no pidfile, no lock; double-start silently double-drives the queue
- **F-17-06** — GET /health can never report anything but "ok" — background-loop death is invisible to the health surface
- **F-17-07** — `--env` reserved-key refusal exists in `paa observe` but not `paa record run`
- **F-17-08** — Exit-code 1-vs-2 semantics are a patchwork across the command surface
- **F-17-09** — `paa submit --modality bogus` dies with a raw ValueError traceback instead of a named refusal
- **F-17-10** — `paa pipeline` group help omits half its verbs
- **F-17-11** — README quick-start command `paa memory facts` fails without its required argument
- **F-17-12** — Doctor's mandate-basis counts silently truncate at 100k events, keeping the *oldest* rows

## Tests inspected
- **tests/cli/**: `test_cli.py` (769) — version/help, mode, doctor backend naming, submit→status→ledger happy path, hex-spelling coercion, unusable/unknown-id uniformity (exit 1), serve bind refusal/escape-hatch/loopback matrix (:399–492). `test_doctor.py` (204) — chat-model/mcp-token/tui rows, key-by-name-only, unknown-model survival; drives the real command over a real Runtime. `test_init.py` (457) — writer unit tests (quoting, header, no-leading-blank), checklist order, degradation statement, environment-beats-.env, write-refusal and invalid-config refusals, exit-2 usage, first-run-through-the-door. `test_rollback_cli.py` (307) — pins the 0/1/2 contract. `test_pipeline_*_cli.py`, `test_skills_cli.py`, `test_improve_cli.py`, `test_memory.py`, `test_theme_door.py`, `test_redaction_p001.py...

## Conclusions
The command surface is unusually well-engineered for a project this size: commands are one-shot and always close their runtime (the `try/finally` discipline holds across main/pipeline/thread/observe/improve/skills/eval), error text is redacted (`redact()` at the drain/acp/observe boundaries), hostile-input handling in `attest`/`record verify`/`acp fs` is genuinely total, exit-code contracts that exist are pinned by tests, and the ACP v1 implementation matches ADR-0053's stated subset precisely (framing imported not reimplemented, fail-closed mediation, real-subprocess tests). The two High findings are both **workflow** breaks rather than logic errors: the `.env` key resolution lie (doctor + docs + registry promise it; anthropic/gemini don't honor it) and the acp-client orphan (containment is real but its teardown is skipped exactly when it matters). The daemon/API layer lacks the operational hygiene its own docstrings advertise (single-instance guard, health degradation, essential-vs-shed admission). The docs site is a clean view layer with mechanical gates and no content drift risk; its external source links point at the repo's actual origin remote.

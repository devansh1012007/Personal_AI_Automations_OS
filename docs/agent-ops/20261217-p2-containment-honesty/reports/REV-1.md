# REV-1 — the independent review (T-REV-1) — DISPOSITIONED

Verdict **APPROVE-WITH-CHANGES** (1 BLOCKER / 2 MAJOR / 7 MINOR / 4 NIT; A–E verifications all CONFIRMED). Full text in COMMS; the disposition:

| Finding | Sev | Disposition | Landed in |
|---|---|---|---|
| docker-compose boots with PAA_ALLOW_NON_LOOPBACK=1 and no token — the validator bricks the deployment | BLOCKER | FIXED | `598f408`: `PAA_API_TOKEN: ${PAA_API_TOKEN:?…}` in compose + the env-table test row + `.env.example` + docker.md posture |
| live_server_pass.py sends no Authorization header | MAJOR | FIXED | `598f408`: `_resolve_token()` mirrors the app's resolution; the real fetcher carries `Authorization: Bearer` |
| empty PAA_API_TOKEN accepted as a real token | MAJOR | FIXED | `598f408`: named startup refusal in `resolve_api_token` + test |
| recursion docstrings imply the operator knob can raise past 4 | MINOR | FIXED | `598f408`: the min-rule stated precisely |
| dryrun parity under a lowered ceiling | MINOR | DOCUMENTED | the default-4 caveat comment (REV-1 M-5's second option) |
| other unattended doors (mcp/acp/eval/observe/thread) not covered | MINOR | DISCLOSED | the plan scoped the refusal to `serve` + `record --unattended`; recorded here as future work |
| hostile child can rewrite its own depth env | MINOR | DOCUMENTED | the honest-boundary sentence in both docstrings (confused-chain guard, PROCESS threat model) |
| serve banner lies when PAA_API_TOKEN set | MINOR | FIXED | conditional banner |
| §6.2 report lacks the advisory class | MINOR | FIXED | item 5 renders "advisory containment" from `real_containment` (recorder notes the fact) + 2 tests |
| env-coupled unattended tests | MINOR | FIXED | healthchecks pinned hermetic in both test files |
| quota counter increments before execution | NIT | FIXED | increment after `execute_tool` returns |
| 401 body discloses the token location | NIT | KEPT | loopback posture: the location is the operator's own machine; a generic body buys nothing there |
| Scope.tool_call_limit has no production grant path | NIT | KEPT | vocabulary + proxy consumer; the API grant path is the P3 real-run seam decision, disclosed |
| TimeoutError leg untested | NIT | NOTED | the refusal shares the raise with the tested generic leg |

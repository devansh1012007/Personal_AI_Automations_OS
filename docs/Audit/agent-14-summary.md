# Agent 14 Audit Summary — Skills, Registries, MCP, Marketplace & Package Trust

**Full report:** `agents/agent-14-skills-mcp.md` (45,984 bytes) · **Skill:** `skills/agent-14-skills-mcp/SKILL.md`

## Scope
Audit the extension ecosystem: skill contracts, permissions, loading, versioning, MCP integration, marketplace trust chain, and isolation of third-party code from trusted core paths.

## Assigned primary scope
- src/paa/skills/ (incl. adapters/)
- src/paa/mcp/
- src/paa/marketplace/
- tests/skills/
- tests/marketplace/
- tests/mcp_server/

## Files reviewed (report lists ~42 referenced entries; exact list in full report)

## Findings summary
**Total: 17** — Medium: 6, Low: 6, Nit: 3, High: 1, Improvement: 1

## Key findings
- **F-14-01** — The documented risk-based human gate for skills does not exist: `always_gate_risk_profile` is never consulted on any skill path
- **F-14-02** — `env_allowlist` is self-declared and unenforced: the secret broker honors any name the mode permits
- **F-14-03** — Skill registry `register()` accepts silent version downgrade and treats same-version re-registration as a no-op without comparing content
- **F-14-04** — ASK-mode MCP-server tools run without any human gate; the policy-ceiling seam is LOCKDOWN-only
- **F-14-05** — `MCPClient` read buffer and message size are unbounded — a hostile server can exhaust host memory
- **F-14-06** — An output-schema-invalid skill result is still handed to the model as a success on the chat path
- **F-14-07** — Secrets module's guarantee ("never written to the sandbox's environment") is false on the MCP-server path
- **F-14-08** — Claw-Hub `env_allowlist` is accepted by discovery and silently ignored at invocation
- **F-14-09** — Zip member-name guard misses Windows drive-absolute paths (zip-slip variant on Windows hosts)
- **F-14-10** — `LocalDirectoryRegistry.fetch` version pinning is a suffix match and "latest" is a lexicographic pick
- **F-14-11** — MCP server: a frame larger than the StreamReader limit kills the session; `Content-Length` bodies are unbounded
- **F-14-12** — Native skill timeouts do not stop sync skills; the offloaded thread keeps running

## Tests inspected
| File | LOC | What it covers | Gaps (feed findings) |
|---|---|---|---|
| tests/skills/test_contracts.py | 783 | boolean schemas, malformed keywords, shape check, parse error hygiene, `false` at depth | none material |
| tests/skills/test_registry.py | 323 | register idempotency/upgrade/reactivation, inactive filtering, trigram/LITERAL intent search, reliability clamp | no downgrade test (F-14-03), no same-version content mismatch |
| tests/skills/test_usa.py | 252 | full dispatch state machine on native; input validation pre-exec; LOCKDOWN permission refusals; secret redaction in logs/exceptions | no ASK-mode behaviour test; no env_allowlist scoping test (F-14-02); no risk-profile gate test (F-14-01) |
| tests/skills/test_mcp.py | 952 | handshake, framing autodetect, crash/malformed/unkn...

## Conclusions
1. **The extension ecosystem's core claims are substantially real.** Contract validation is aggressive and fails closed (`extra="forbid"`, closed permission vocabulary, object-schema shape checks with malformed-keyword refusal — contracts.py:106-147, 439–505). The USA's ordering (validate → authorize → sandbox → output gate → reliability) is implemented as documented and tested end-to-end with real registry/broker fixtures. Secret brokering redacts by construction and the value genuinely does not cross to a claw_hub/native child except through an explicit, greppable `reveal()` (verified call sites: src/paa/skills/adapters/mcp.py:762 and native.py:152 only).
2. **But the permission posture the modes advertise is not the posture the skills/MCP surfaces enforce.** ASK grants everything but `SCHEMA_MIGRATE` (core/types.py:788-790); the documented risk-profile gate is unwired (F-14-01); `requires_human_gate_for_mutations` is dead code. Under the default mode, every skill and every MCP-server tool runs with no human gate — the containment (sandbox, journaling, output gate) is real, the *mode* semantics are largely nominal for these surfaces. This is the audit's most important conclusion.
3. **"Skills cannot exceed declared permissions" holds where enforcement lives, but the manifest leg is self-declared and two declared bounds are unenforced:** `env_allowlist` at the broker (F-14-02) and `risk_profile` everywhere (F-14-01). The invoke-time re-checks (src/paa/skills/adapters/mcp.py:1264, usa.py:209) do verify the...

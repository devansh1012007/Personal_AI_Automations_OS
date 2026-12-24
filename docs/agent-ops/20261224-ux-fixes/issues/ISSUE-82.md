# #82: Worker context boundary is documented as enforced, but WorkerContextBuilder is unreachable

Labels: security, priority: medium, area: agents

**Where:** `src/paa/agents/context_agents.py`, around line 428 (audit ledger MEDIUM, marked WONTFIX-DOCUMENTED)

**Problem:** `WorkerContextBuilder` is wired in but never reached at runtime, so the boundary meant to limit what a worker can see is not enforced. The wontfix note is honest, but the docs still describe the boundary as a security property.

**Suggested fix**
- [ ] Either wire the builder into the worker path, with a test showing a worker cannot read out-of-scope context, or reword the security docs so they don't claim the boundary exists.
- [ ] Reopen the ledger row until one of these is done.


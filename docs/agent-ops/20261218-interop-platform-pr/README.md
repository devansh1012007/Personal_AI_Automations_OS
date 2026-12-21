# Interoperability foundation tranche

> **Status (2026-12-21):** this README describes the PR #49 tranche (merged
> 2026-12-19). The platform workstreams it lists as remaining were completed
> and merged as PR #70 (35783ab6, 2026-12-21) — see the master spec's §5.1–§5.7
> completion links (docs/plans/2026-12-19-paa-master-completion-spec.md) for
> evidence and residual debt. The "Important boundaries" below are historical;
> the live remainder is the 20261221-completion run's C-list + operator-gated
> items.

This PR connects three existing foundations to production entrypoints. It is a
first integration tranche, not a claim that all six platform workstreams are
finished.

## Implemented

- Internal `ChiefOrchestrator` delegation now selects through
  `SubagentRegistry` and the deterministic dispatcher. The host pins the
  manifest for a name-addressed internal target, journals assignment/refusal
  before the child runs, and releases concurrency reservations on all exits.
- A Python agent registered without an explicit manifest receives a
  conservative internal manifest with no write scope. A custom implementation
  that needs workspace write authority must be registered with an explicit,
  reviewed internal manifest.
- Thread creation and execution reject unverified harness rows. Harnesses with
  a declared version range are probed in a disposable sandbox before the
  segment-start event is written; an installed binary outside that range is
  refused.
- `paa acp opencode` resolves OpenCode's native ACP server, checks the
  installed version against the verified OpenCode row, and drives it through
  the existing ACP client. It is separate from the existing one-shot
  `opencode run` thread binding.
- The ACP CLI can forward selected provider credentials, but only by explicit
  `--pass-env` names from a fixed allowlist. It does not inherit the ambient
  operator environment.

## Important boundaries and remaining work

- The OpenCode ACP adapter has offline resolver tests and reuses the general
  ACP lifecycle/policy client. A credential-backed live OpenCode ACP session
  has not been run by CI in this PR. It requires an installed, version-matching
  OpenCode CLI and an operator-selected provider credential. The generic ACP
  fake-agent suite remains the deterministic proof for permission decisions,
  scoped reads, streaming, cancellation, teardown and ledger evidence.
- Manifest dispatch is wired for in-process Python agents. External CLI
  manifests still execute through the thread/ACP paths; they are not yet
  invoked as external subagents from `ChiefOrchestrator.mediate_delegation`.
- The dispatcher currently adapts write scope from the active policy profile.
  The persisted mandate scope does not yet expose a first-class delegated
  write-domain set, so mandate-domain enforcement must be completed before
  claiming per-manifest write domains are fully bounded by every mandate.
- Pipeline RPC already serves model calls, skills, memory, sub-runs and
  commits. `call_agent`, `gate` and `policy.check` still have transport
  parameter-shape refusals, and installed packages are not universally wired
  to a complete token-bearing facade. The general pipeline capability bridge
  is therefore still incomplete.
- Specialist manifests can govern in-process implementations, but there is
  not yet a signed specialist-package loader that installs implementation
  code from a package and runs a specialist evaluation gate.
- Model providers remain statically registered. Dynamic provider discovery,
  capability negotiation and typed multimodal message payloads are separate
  work and are not implemented here.
- This adds focused integration tests, not yet the full cross-harness
  conformance corpus. A general suite still needs vendor-version matrices,
  lifecycle/permission/effect assertions, usage and spend checks, resume
  semantics and evidence-tier verification for each supported harness.

## Verification contract

The GitHub PR workflow is authoritative. Completion requires the repository's
full `gate (all)`, `gate (dev)`, `gate (minimal)`, dependency audit and
status checks to pass on the final PR head. A skipped vendor/live-provider
check is not equivalent to a live integration pass.

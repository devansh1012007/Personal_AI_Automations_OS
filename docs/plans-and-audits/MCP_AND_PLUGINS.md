# MCP_AND_PLUGINS.md — removed duplicate

This path used to hold a **stale pre-Wave-5 snapshot** of the MCP and plugins
design document. It drifted from the maintained copy at
[docs/MCP_AND_PLUGINS.md](../MCP_AND_PLUGINS.md) — the snapshot still claimed
the `paa` daemon itself runs under `runtime: runsc` and that `DockerSandbox`
implements the duplex session path, contradicting the sandbox module doc and
ADR-0006's direction (see the [ADR index](../adr/README.md)) and the issue #52
rework — so it was removed as a duplicate (issue #99) and replaced by this
redirect note.

The maintained, canonical document is
[docs/MCP_AND_PLUGINS.md](../MCP_AND_PLUGINS.md). Do not restore a copy here.

The folder itself was renamed from `docs/plans and audits/` to
`docs/plans-and-audits/` (no spaces) in the same change.

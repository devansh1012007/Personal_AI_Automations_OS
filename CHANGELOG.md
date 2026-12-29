# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/). Add user-visible changes under
"Unreleased".

## Unreleased

### Security

- The gVisor runtime for sandbox workers (`runsc`) no longer sets `--host-uds=all`. If you copied
  `deploy/docker/daemon.json`, remove that argument from `/etc/docker/daemon.json` and restart
  Docker. A `paa` daemon run under gVisor should use the new `runsc-uds` runtime (#84).

- `paa tui`: command errors are shown in the error colour without literal `[red]` tags, and a failed
  `drive` now shows its error (#118).

### Changed

- The composition manager runs its independent delegations concurrently instead of one after
  another: `builtin.manager` launches every delegation as its own task, in the operator's order,
  under `MAX_DELEGATION_CONCURRENCY` (4) in-flight slots, so a fan-out of slow workers no longer
  serialises into the sum of their latencies. Each child's halved budget, seq and journal rows are
  exactly the sequential loop's (the composer's guards and halving run synchronously before its
  first `await`), a refused delegation drains its in-flight siblings to their journalled outcomes
  and then propagates its control error to the root, and the aggregate reports children in
  delegation order whatever order they finish in (#405).
- Docs deduplication: `docs/plans and audits/` is renamed to `docs/plans-and-audits/` (no spaces);
  the stale `MCP_AND_PLUGINS.md` snapshot in it is replaced by a redirect note to the maintained
  `docs/MCP_AND_PLUGINS.md`; `docs/plans/archive/w6-w7-w9-legacy-copy.md` is deleted in favour of
  `docs/plans/archive/w6-w7-w9.md`; the frozen `audit/consolidated.csv` snapshot is deleted in
  favour of the live `docs/Audit/remediation/findings-ledger.csv` (#99).
- The redirect note left at `docs/plans-and-audits/MCP_AND_PLUGINS.md` by the #99 dedup is trimmed
  to a short pointer to the canonical `docs/MCP_AND_PLUGINS.md` (#289).

### Fixed

- The six agent-ops scripts (`acp_live_smoke`, `harness_conformance_report`, `routing_corpus_eval`,
  `routing_eval`, `routing_corpus_gen`, `record_demo`) derive the repository root from their own
  location instead of a hardcoded developer checkout, so they run from any clone.
  `scripts/record_demo.py` writes its `paa-record-demo/` artifact under `<repo>/download/` — a
  git-ignored directory, since the artifact is regenerable — or under the parent directory
  `--out DIR` names (#355).

- `paa record run` looks a bare harness name up on your `PATH` when the sandbox cannot find it
  (process-isolation backend only), and a command missing from the sandbox `PATH` now says so
  instead of only "failed to start sandboxed session process" (#133).

### Removed

- The working tree no longer carries the design-exploration assets (`docs/design-exploration/`,
  ~10 MB of screenshots and exploration notes, 90 files) or the generated audit-plan binaries
  (`docs/Audit/remediation/PAA_Audit_Remediation_Plan.docx` / `.pdf`); the markdown sources in
  `docs/Audit/remediation/` remain the source of record. All removed paths are `.gitignore`-guarded
  so they cannot be recommitted. Git history is unchanged (no rewrite), so existing clones stay
  large until re-cloned; fresh checkouts of `main` get the smaller tree (#100).

## 4.2.0

First version tagged as a release (`v4.2.0`). See the git history for earlier changes.

The `audit-baseline-1` tag marks an audit snapshot and is not a release.

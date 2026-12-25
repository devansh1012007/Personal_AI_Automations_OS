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

- Docs deduplication: `docs/plans and audits/` is renamed to `docs/plans-and-audits/` (no spaces);
  the stale `MCP_AND_PLUGINS.md` snapshot in it is replaced by a redirect note to the maintained
  `docs/MCP_AND_PLUGINS.md`; `docs/plans/archive/w6-w7-w9-legacy-copy.md` is deleted in favour of
  `docs/plans/archive/w6-w7-w9.md`; the frozen `audit/consolidated.csv` snapshot is deleted in
  favour of the live `docs/Audit/remediation/findings-ledger.csv` (#99).

### Fixed

- `paa record run` looks a bare harness name up on your `PATH` when the sandbox cannot find it
  (process-isolation backend only), and a command missing from the sandbox `PATH` now says so
  instead of only "failed to start sandboxed session process" (#133).

## 4.2.0

First version tagged as a release (`v4.2.0`). See the git history for earlier changes.

The `audit-baseline-1` tag marks an audit snapshot and is not a release.

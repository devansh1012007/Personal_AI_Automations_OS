---
name: paa-agent-ops
description: Use when running a multi-step or multi-agent campaign in this repository - dispatching subagents, keeping the coordination board, writing wave reports, or deciding when work is green.
---

# Running a campaign in this repo

## The workflow the repo actually enforces

1. **Context before any change.** Investigate the relevant code and its surroundings first (read AGENTS.md, ADRs, tests, trace the flow). Do not modify code until you can name the affected files, risks, expected behavior, and required tests.
2. **Atomic phases.** Small, independently verifiable changes that preserve existing contracts unless a change is explicitly required.
3. **Independent review after every phase**, in a fresh subagent that inspects the diff, the requirements, and the tests - and is allowed to say the tests pass while the change is still wrong.
4. **Final review** over the whole diff before completion or commit.
5. **Git discipline.** Focused commits; never commit known critical issues or claim unexecuted tests.

If subagents or verification are unavailable, stop and report the blocker instead of
pretending the workflow ran.

## The coordination board

`docs/agent-ops/BOARD.md` carries the live campaign table (moved out of `AGENTS.md`
on 2026-12-15; AGENTS.md is rules-only and points at it from a stub at its former
heading). Update your row in place when you start and again when you finish. A row
that says "verified" names its evidence: command plus result. Keep prose out - it is
a register, not a report. Move finished rows to the archive section. Run artifacts
stay in `docs/agent-ops/<run-id>/`.

## Run artifacts

Each campaign writes to `docs/agent-ops/<run-id>/`:

- `00-mission.md` - the ask and its scope.
- `01-work-ledger.md` - tasks, owners, status, open items with reproductions.
- `COMMS.md` - short, append-only coordination notes.
- `SUMMARY.md` - the close-out.
- `briefs/`, `reports/`, `templates/`, `ownership/` - per-task briefs, deep reports,
  standing orders, and the write-set table.

Subagents get disjoint write-sets; verify the ownership table before dispatching two
at once. `docs/agent-ops/` is excluded from the docs citation lock on purpose.

## Dispatching

- Give a subagent everything it needs: it starts with fresh context. State the goal,
  the files it owns, the gate commands, and what evidence it must return.
- Tag evidence as observed vs inferred. Never accept "tests pass" without the command
  and result.
- Subagent runs can be cut off by tool deadlines. The checkpoint-restart pattern
  survives that: commit every green unit to its branch immediately, then restart from
  the last green commit.
- Push every green branch the moment it is green. Branches have been lost to a
  sandbox recycle; pushed work survives.
- At most ~3 parallel jobs on a 2-core host.

## Closing a wave

Regenerate the README status block (`scripts/status.py --write`), run the full gate
(`paa-quality-gate`), update the board with the run id and counts, and push. A green CI
run is the authority for server-backed suites this host cannot run.

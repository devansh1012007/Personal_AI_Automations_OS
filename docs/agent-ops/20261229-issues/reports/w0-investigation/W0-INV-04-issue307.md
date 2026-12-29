# W0-INV-04 — Investigation: is #307 (open-work listing surface) fully implemented on `main`?

<!-- ORCH-DIGEST:START -->
agent: W0-INV-04 | role: INV | task: verify #307 criterion by criterion on main | issue: #307
status: IN-PROGRESS (see final digest below when complete)
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-04-issue307.md)
tests: added 0, changed 0; scoped run: NOT-RUN-YET
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (investigator; counts finalised in body)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 0 (count finalised in body)
least_confident_about: n/a yet
confidence: n/a yet
<!-- ORCH-DIGEST:END -->

> This file is appended to as the investigation proceeds. Sections below carry their own evidence
> tags. Scratch files, if any, are listed in the last section; all live under `/tmp/inv-307/`.

## 0. Environment pins

- `[RAN git -C <repo> rev-parse --abbrev-ref HEAD -> main]`, `[RAN git rev-parse HEAD ->
  8eeaf8978aba16b82bf1e946db237e22d61aaf46]` (matches the brief's `main @ 8eeaf897`).
- `[RAN git status --short | head -> empty]` — the main clone is clean; nothing was modified by this
  agent.
- Repo root (all `path:line` below are relative to it): `/home/z/projects/PAA/Personal_AI_Automations_OS`.

## 1. Question and scope

Question: is issue #307 — "No listing surface for open work: the API has no GET /tasks or GET /gates,
and gate_history has no caller" — FULLY implemented on `main`? If yes, what minimal PR legitimately
closes it; if no, what exactly remains.

Scope is the brief's items (a)–(h). Missing inputs and handling: none — the issue text, the three
named commits, and every listed key file were available locally. The issue was authored "in review of
the agent hierarchy at commit dfd358f8" `[VERIFIED issues/307.md:9]`; that commit was not checked out
(read-only rule) — staleness is judged against `main @ 8eeaf897` only.

(Sections 2–11 follow, appended as evidence is gathered.)

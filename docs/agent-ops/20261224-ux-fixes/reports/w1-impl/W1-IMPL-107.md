# W1-IMPL-107 — Implementation report · issue #107

Agent: W1-IMPL-107 (4-h) · wave 1 · run 20261224-ux-fixes · branch fix/107-chat-replay-scaling (from main @ 91283a9d).

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-107 | task: T-107 | status: IN_PROGRESS
code_commits: (pending) | pr: (pending)
files_changed: (pending) | tests: added (pending), changed (pending) | scoped_run: partial
contracts_changed: cold_lake_signals schema (+session_id column +idx_cold_signals_session, BOTH schema files, migration v9), SignalRepository.record (+session_id kwarg + payload-derive), SignalRepository.recent_by_session (new), Signal model (+session_id) | status_block_regen: yes
ownership_violations: none | deferred_dependencies: none
confidence: high
<!-- ORCH-DIGEST:END -->

(Appended as work progresses — see sections below.)

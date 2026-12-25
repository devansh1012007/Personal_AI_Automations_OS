# W5 — Merge phase: the 9 green PRs (user directive, 2026-12-25)

## Directive
"merge the 9 green PRs" — the run-close state: #235-#243, each CI-green on its final head, review-approved.

## Branch protection reality
`main`: strict (up-to-date required) + 9 required checks + enforce_admins (initially on). Merging PR k invalidates the rest (out-of-date + conflicts from the citation re-pin overlaps), so every subsequent PR needed: merge `origin/main` into its branch (authorized exception), honest conflict resolution, README status regen via `scripts/status.py --write` on the merged tree, push (fast-forward only), full pull_request CI green, then merge — a merge commit, matching repo convention.

## What actually happened (UTC)
- 06:18 #235(208) merged by orchestrator (87f1bf48).
- 06:29-06:50 a parallel actor (the owner account) took over: bypass merges (enforce_admins turned off) of #236(211, with our f597bff7... at that point our pushed 4b2a6a80 head), #237(206, their own merge ce049761), #238(82, b214273f), #242(122, 3cb5e0b8); later #239(107, on top of our f597ff7 + their re-pin c9b49059) and #240(205, 352d0b9e). Their merges sometimes preceded full CI.
- Orchestrator honest rounds (all checks green before merge): #241(104) on bb8445cc — merged 07:58 (b74903be); #243(125) on dfa420de — merged 08:23 (f06d8a7f).
- Final: 9/9 MERGED, 13/13 wave issues CLOSED, zero open PRs. Main CI green on b74903be before the last merge; final tip f06d8a7f verified green after.

## Citation re-pins done by the orchestrator (honesty ledger)
- 107 round (f597ff7): FINDINGS_REGISTER `action_quit` 1671-1674 -> 1672-1675; agent-18 kept post-107 narrative.
- 104 (bb8445cc): agent-17 doctor narrative kept HEAD (guarded doctor — true in all trees; main's doc text was stale); `_settings_or_refuse` 1298-1317 -> 1415-1434; agent-20/27 kept MAIN post-107 narratives; skills.py:75 -> :76 (2x).
- 125 (dfa420de, two rounds): agent-18 re-pinned to the merged tree (sink 965-1010, _flush_stream 996-1010, handle_input/send_turn 866-910, service send 266-328, switch_session 809-831, new_session 770-807, _drive_turn 913-963, show_context 1258-1323, _recent_turns 1325-1335); agent-20 chat.py:265 -> 265-266 (kept MAIN); union import `TerminalSanitizer, truncate_cells`; test_widgets union = 125's 9 tests + 122's async rail test (10 total; stale `_truncate_cells` assertion dropped — API moved to render.truncate_cells by #122).
- 205/104/125 rounds all re-validated with the conventions suite locally before push (87-781 tests per branch).

## Flakes found (not in scope to fix)
- `tests/sandbox/test_subprocess_backend.py::TestKillTreeReachesOrphansPastTheRootsExit::test_kill_tree_kills_the_group_even_when_the_root_has_exited` — the wait loop checks `pid_file.exists()` but the grandchild writes the pid after creating the file, so a fast read sees `''` -> `int('')` ValueError. Hit once on CI (run 51743035403, attempt 1); passes 3/3 locally; same code green on main. Latent race in the test itself — recommend a follow-up PR that waits for non-empty content.

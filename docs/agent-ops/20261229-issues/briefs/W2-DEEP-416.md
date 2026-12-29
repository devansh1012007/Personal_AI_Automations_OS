# Brief — W2-DEEP-416 (deep-dive implementer, design record first) · issue #416 (follow-up PR)
Read W1-COMMON.md (mechanics) and templates/STANDING-ORDERS.md first. Mission: PR #550 put `session/load` in the ACP client
and was merged, but issue #416 is still open — `paa thread run` cannot yet CONTINUE a prior agent session. Finish it: store the
vendor session id on the thread segment replayably and resume it on the next stint of the same harness.
Worktree/branch: /home/z/projects/PAA/wt/fix-416-session-load · fix/416-acp-session-resume (from main 69f76506; run `git merge --ff-only origin/main` first).
Required reading: W0-INV-06 report §0-§4, §6-8, §10 (UNVERIFIED items!), §13 (change list), §14 (test plan); W0-INV-08 §5 (what is
persisted per turn, where a vendor session id can live) and §8 (invariants). AGENTS.md in full.
## Step 1 — design record BEFORE code (≤ 50 lines in your report)
Unified design (binding for #303 too): ONE field `Segment.vendor_session_id: str | None = None`; ONE additive journal key
`vendor_session_id` on `THREAD_SEGMENT_ENDED` (present only when known, length-bounded, validated str); `resume_vendor_session_id`
as an additive STARTED key when a prior id is being resumed. Options to weigh: JSONL/stdout parse per binding (claude `-r`,
codex `exec resume`, opencode `-s`) — verify each flag against the pinned binaries' installed help recorded in harness.py
(INV-06 §10 says the stdout JSON shapes were NOT verified: read what the harness/manifest already records, and if you cannot
verify a shape, refuse closed for that binding and say so — never guess a parser).
## Step 2 — implement (INV-06 §13 items 1-5 + 6)
record.py field (old JSON files still load; extra=forbid still rejects unknown keys) · journal.py additive key · close_segment
param · harness.py per-binding `session_id_of(stdout)` + `BindingContext.resume_session_id` + argv factories emit the resume flag
only when non-empty AND the manifest says `resume == "vendor-session"` · engine.py::run_segment: set resume id from the last CLOSED
segment of the same harness before prepare; after execute, parse stdout ONLY when `not result.truncated_output`; pass the id to
segment_ended + close_segment; journal the resumed id on STARTED before spawn · `paa thread show` renders it · CHANGELOG under
`### Added` · ADR note in the thread control-plane ADR (find it; one owner per section; index row if new).
Out of scope (rides #303): ACP-kind segments driven through AcpClient storing their session id in the same field.
## Tests (INV-06 §14) — each must fail without the change; record the failures
record round-trip/old-file/forbid · ENDED golden byte-identical without id · argv with/without resume per binding · refuse resume
when manifest says otherwise · parser: truncated stdout, missing id, hostile JSON (wrong types, huge fields), JSONL id on a later
line · engine: fresh run no flag; second run resumes (flag in argv + STARTED row); harness swap no resume; truncated → no id;
crash (open segment) → no id · 100 sequential stints keep one id chain · oversize/non-str id refused.
## Gate before DONE
ruff + mypy on touched files; `pytest tests/thread tests/acp tests/conventions -q -p no:cacheprovider`; `scripts/status.py --write` with
the test commit; README STATUS; CHANGELOG. Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w2-impl/W2-DEEP-416.md (ORCH-DIGEST
first; design record; Implementation template + long-run test; what remains unverified). Final message ≤ 10 lines.

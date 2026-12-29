# Brief — W1-IMPR-304-B (improver) · wave 1 · issue #304 · the selector bug + journal attestation
Read W1-COMMON.md + templates/STANDING-ORDERS.md. Worktree/branch: /home/z/projects/PAA/wt/fix-304-acp-residual · fix/304-acp-write-terminal-residual @ 03a15e08 (W1-IMPR-304-A just landed the real-wire-shape fix; read its report first).
Operator D4 binding (no live opencode run; opencode row stays "unverified").
Mission: close the remaining review findings so #304 can honestly close — above all the CONFIRMED MAJOR R-304-001: `_select_permission_option`
(src/paa/acp/client.py ~:974-982) takes the FIRST allow-kind option in the agent's list order, so an agent listing `allow_always` first (or alone) turns a
per-call ALLOW into a standing grant (reproduced by two reviewers). Failure = a PR whose tests pass on the buggy selector.
Inputs: reports/w1-review/W1-REV-304.md (R-304-001..012) and W1-TREV-304.md (R-304-T001.. + the P1 ordering sketches), reports/w1-improve/W1-IMPR-304-A.md (§8 carries the deferred items).
## Must address
- R-304-001 (MAJOR): prefer `*_once` REGARDLESS of agent order; fail closed (refuse by name, journal a DENIED row naming the reason) when ONLY `always` is offered or
  a `once` option has no usable optionId next to a valid `always`; keep a deliberate "standing" grant only if an explicit operator decision already exists in the
  policy vocabulary (check; do not invent one). Journal the selected kind (R-304-009 / T005): this needs a journal payload-version bump — make it ADDITIVE
  (v2 readers accept v1; new key present only when known) and list every consumer of the payload version you touched; if the bump needs files outside the
  write-set, ESCALATE with the exact list instead of stopgapping. Correct the "never … always" docstring and the CHANGELOG claim (R-304-009).
- Tests (fail on today's selector — record it): `always` before `once` → `once`; only `always` → cancelled/DENIED naming it; `once` without optionId next to a valid
  `always` → never `always`; one id under two kinds; empty option list; non-dict/malformed options; truthy non-string optionId (MU4); reject-first ordering; journal row
  carries option_kind/option_id on COMPLETED and DENIED. Fix the over-granting assertion in `test_an_allow_verdict_prefers_the_allow_option` (~:277-284).
- Deferred by A (WRITE-SET EXTENDED): docs/adr/0053-acp-v1-minimal.md :107, :158-159 still cite `toolCall.name` → amend to the kind vocabulary (W1-IMPR-304-A §8 has
  the text; one owner per section; re-run tests/conventions); src/paa/cli/acp.py ~:246-248 `--allow` help lacks the kind vocabulary (R-304-008 if that is it).
- Disposition every other R-304-0xx / R-304-Tnnn (FIXED / REJECTED with evidence / DEFERRED with reason); the TREV's P2 cases that are cheap.
## Gate before DONE
ruff + mypy on touched files; `pytest tests/acp tests/thread tests/conventions -q -p no:cacheprovider`; `scripts/status.py --write` with the test commit, then `--check`.
## Commit
Write the message to a temp file; `git commit -F <file> -- <paths>`; trailers per W1-COMMON; `Refs #304`.
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-improve/W1-IMPR-304-B.md (disposition table; per-file changes; commands+results; residual risks).

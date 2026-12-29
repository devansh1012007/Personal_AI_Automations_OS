# W-OPT-COMMON — optimisation / simplification pass (one agent per issue, in that issue's worktree)
Read W1-COMMON.md + templates/STANDING-ORDERS.md. Inputs: the REV + TREV + DREV reports' optimisation tables (DO NOW / DO LATER / NOT WORTH IT) and the
improvement reports' "declined" items. Apply ONLY optimisations with real, evidenced benefit and low risk, as ONE focused commit
(`perf(<scope>): …` / `refactor(<scope>): …`, trailers per W1-COMMON, `Refs #<issue>`); keep behaviour identical; do not touch files outside the issue's
ownership; no new abstractions "for later"; no premature micro-optimisations. Record every item you DECLINED with its verdict and reason.
For each applied item: before/after evidence (a measured timing, a complexity argument with the hot path, or a line-count/duPLICATION reduction) and the
tests that prove behaviour is unchanged. Run the scoped suites + `tests/conventions`; `scripts/status.py --write` in the same commit if tests change.
Report: reports/w1-improve/W1-OPT-<issue>.md — ORCH-DIGEST first; applied vs declined table; commands+results; residual risks. Final message ≤ 10 lines.

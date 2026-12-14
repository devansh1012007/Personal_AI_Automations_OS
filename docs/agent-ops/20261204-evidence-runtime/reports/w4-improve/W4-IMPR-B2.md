<!-- ORCH-DIGEST:START -->
agent: W4-IMPR-B2 | task: T-011 | scope: micro-lane closing R-W4D-001 (the ownerless CI-side half of R-W4-003 filed by W4-REV-02-delta) | status: COMPLETE
finding_disposition: R-W4D-001 FIXED (root cause, single choke point — not the delta's scattered `except (Refusal, ValueError)` catch; delta's recommended revert test landed as the mirror it asked for)
commits: fcbdd54 (fix(ci): surrogate report values hit the named Refusal choke point — binding_check.py + test), report_commit: docs-only, names fcbdd54
files_changed: 2 + this report (.github/actions/paa-verify/binding_check.py, tests/ci/test_binding_check.py — one new class TestTheLoneSurrogateValue, one test, additive)
fail_before: [RAN] pre-fix, `_plain_text` raised a bare `ValueError("a report value is not UTF-8 encodable")` (binding_check.py:148) that no `except Refusal` gate (:221/:455/:525) caught — `binding.main` raised the raw traceback out of `check` (new test FAILED: `ValueError: a report value is not UTF-8 encodable`) and out of `summary`'s render (reproduced: `PRE-FIX summary door: ValueError - a report value is not UTF-8 encodable`); green after the fix
mechanism: a lone surrogate arrives as a JSON `\ud800` ESCAPE, so the report file stays valid UTF-8 — `read_text` and `json.loads` succeed, every shape check passes, and the value only dies at the render boundary; fix routes that boundary through the script's one refusal vocabulary (`Refusal`, the deliberate commented divergence from canonical escape.py's `ValueError` — the CI-side mirror of the review-side `ReviewRefused` fix): binding door exits 1 named, summary door falls back to its established named-note rendering (exit 0, verdict untouched)
verify_verbatim: `.venv/bin/python -m pytest tests/ci` → `101 passed in 1.34s`; `.venv/bin/python -m ruff check tests/ci` → `All checks passed!` (also clean on binding_check.py itself); src scope: `git diff HEAD --name-only -- src/` → EMPTY, and fcbdd54's files are the two write-set paths only — note `git diff --name-only origin/main...HEAD -- src/` is 8 files of PRE-EXISTING sibling-lane history on this branch (IMPR-B's own baseline recorded 6 before it; f9e34fe/27aed5d added 2), my delta adds none
ownership_violations: none (explicit-path adds; sibling untracked W4-REV reports and COMMS.md left untouched)
<!-- ORCH-DIGEST:END -->

# Improvement report — W4-IMPR-B2 (T-011, wave 4a, campaign 20261204-evidence-runtime)

Micro-lane assigned by ORCH to close **R-W4D-001** (W4-REV-02-delta §5,
MINOR): the CI-side half of R-W4-003 — `binding_check.py` caught only
`Refusal` (:221, :455, :525), so a signed report value carrying a lone
surrogate escaped `cmd_check`/`cmd_summary` as a raw `ValueError` traceback.
Branch `evrt/w4-review-ci` verified (`git branch --show-current`); nothing
pushed.

## 1. The mechanism, confirmed by experiment

A lone surrogate reaches the script through a JSON **escape**, not a raw
byte: the report file is valid UTF-8, `read_text(encoding="utf-8")` succeeds
(:216), `json.loads` happily decodes `"\ud800"` into a lone surrogate in
memory, and every shape check passes. The value therefore survives the whole
loader and dies only at the first render/escape boundary — `_plain_text`'s
encode check — whose pre-fix failure was a bare `ValueError` no `except
Refusal` gate caught.

FAIL BEFORE [RAN, quoted honestly]:
- binding door — the new test (below) run against the pre-fix file: `FAILED
  tests/ci/test_binding_check.py::TestTheLoneSurrogateValue::test_a_surrogate_carrying_value_refuses_by_name_not_by_traceback`,
  ending `ValueError: a report value is not UTF-8 encodable` at
  `.github/actions/paa-verify/binding_check.py:148` — the raw traceback
  escaping `main` is exactly the delta's claim.
- summary door — same payload through `summary`: `PRE-FIX summary door:
  ValueError - a report value is not UTF-8 encodable` (one-liner repro; the
  render sits outside `cmd_summary`'s load-time try/except).

## 2. The fix (fcbdd54)

Root cause, not scattered catches — ONE choke point plus the summary's
established fallback:

1. **`_plain_text` raises `Refusal`, not `ValueError`.** This helper is the
   encode/escape boundary for EVERY report-sourced string: the binding regex
   input (`cmd_check`), the §6.2 identity fields (`_item2_identity`), and
   every summary value (via `_md_scalar`/`_bounded`). Raising the script's
   one refusal vocabulary there makes all three `except Refusal` gates
   (:221/:455/:525) handle it by name with zero new catches. The divergence
   from the canonical `src/paa/report/escape.py` body (which raises
   `ValueError` for the engine's own gate to wrap) is commented at the site
   as deliberate — the CI-side mirror of the review-side `ReviewRefused`
   fix — so a future drift-guard reader does not "restore" it. Reason text:
   `a report value is not UTF-8 encodable (a lone surrogate, likely from a
   \udXXX JSON escape, cannot be rendered)`.
2. **`cmd_summary` render-time fallback.** A shape-valid report whose value
   cannot render is hostile like any other refused report: the render call
   now catches `Refusal` and re-renders the established named-note form
   (`_summary_lines(None, refusal, …)`) — exit 0, verdict untouched, the
   informational contract the module docstring and `tests/ci/test_summary.py`
   already pin. The `--note` line is dropped in the fallback so a note that
   itself refused cannot re-refuse the render.
3. **Module docstring** names the class in the hostile-input list.

Failure direction unchanged and fail-closed either way: the binding door
exits 1 with `check refused: …` printed; the summary never crashes. Audit
note: every refusal reason interpolating report strings is already
repr-escaped (ASCII-safe) or choke-passed, so the final stdout/print and
`GITHUB_STEP_SUMMARY` write boundaries receive surrogate-free text after the
choke; no additional catches added anywhere.

## 3. The test (one, additive)

`tests/ci/test_binding_check.py::TestTheLoneSurrogateValue`
(`test_a_surrogate_carrying_value_refuses_by_name_not_by_traceback`) — the
mirror of IMPR-A's review-side surrogate test the delta asked for. Feeds a
report whose item-2 value is `ws · head <matching-head> · 2 commits · \ud800`
(written by the existing `_report` fixture via `json.dumps`, so the file
carries the `\ud800` ESCAPE and would BIND but for the surrogate):
- binding door: exit 1, `check refused` + `not UTF-8 encodable` in stdout,
  no `Traceback`;
- summary door (surrogate in item 7): exit 0, the named refusal + `named
  refusal upstream` rendered as the note, no `Traceback`.

FAIL BEFORE for this test stated in its class docstring per house style
(the file's existing docstring notes new-file tests cannot literally run
against a prior implementation — here the prior implementation existed, so
the red run above is literal).

## 4. Verification (verbatim)

```
$ .venv/bin/python -m pytest tests/ci
101 passed in 1.34s

$ .venv/bin/python -m ruff check tests/ci
All checks passed!

$ .venv/bin/python -m ruff check .github/actions/paa-verify/binding_check.py
All checks passed!

$ git diff HEAD --name-only -- src/
<empty>          (my working tree adds nothing under src/)

$ git show --name-only --format="" fcbdd54
.github/actions/paa-verify/binding_check.py
tests/ci/test_binding_check.py   (write-set exactly)
```

Honest note on the brief's `git diff --name-only origin/main...HEAD -- src/`
check: on this branch that diff is **8 files of pre-existing sibling-lane
history** (T-010's review stage and T-012's evals work, committed before this
lane started; IMPR-B's own report baseline recorded 6 of them before its
work, and 27aed5d/f9e34fe added the rest). My delta adds none of them — the
scoped equivalents above are the check that matters: working-tree src/ empty,
commit file-list = the two write-set paths.

## 5. Residual

None for this finding. The `\udXXX`-escape class now refuses by name on both
doors; the raw-byte class already refused at `read_text` (named, pre-existing
:217). The delta's live-runner UNKNOWN is outside this lane's scope.

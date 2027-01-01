# Mission — 20270102-tui-ux-polish

- **Repo**: `https://github.com/devansh1012007/personal_AI_Automations_OS`
- **Branch**: `ops/20270102-tui-ux-polish`
- **BASE_SHA**: `a24b20a9cfb8e8b35b8398130424fb7625578d61`
- **Author / Signer**: `devansh1012007 <devansh1012007@users.noreply.github.com>`
- **Objective**: Exhaustively audit and polish the OpenTUI SolidJS TUI (`tui/`) against all 23 sections of the UX Engineering Handbook for a Premium AI Coding TUI, fixing every real defect, UX gap, interaction flaw, focus trap, rendering edge case, accessibility gap, and performance bottleneck with root-cause fixes and regression tests.

## Baseline (captured 2027-01-01 on BASE_SHA a24b20a9)
- `bun --version`: `1.5.0`
- `cd tui && bunx tsc --noEmit`: PASS (0 errors)
- `cd tui && bun test`: PASS (`165 pass, 0 fail, 1264 expect() calls across 17 files, 6.76s`)

## Verification Commands
- Typecheck: `cd tui && bunx tsc --noEmit`
- Full TUI tests: `cd tui && bun test`
- Scoped TUI test: `cd tui && bun test test/<file>.test.tsx`

## Hotspots & Repository Invariants (DO NOT VIOLATE)
- Do NOT touch `tui/package.json` or `tui/bun.lock`.
- Do NOT shift doc-pinned lines in `src/paa/ledger/store.py`, `src/paa/api/app.py`, `src/paa/config.py`, `src/paa/cli/chat.py`, or `src/paa/cli/main.py`.
- Single-writer hotspots in `tui/`: `tui/src/App.tsx`, `tui/src/state/store.ts`, `tui/src/keymap/bindings.ts`, `tui/src/commands/registry.ts`, `tui/src/theme/palette.ts`.
- Never commit secrets, PATs, or tokens.

## Open Blockers
- **PAT Authentication**: Provided PAT returned `HTTP 401: Bad credentials` on `gh auth login`. Local work, commits, and docs proceed on `ops/20270102-tui-ux-polish`; pushing to GitHub and creating PR requires a valid PAT from user.

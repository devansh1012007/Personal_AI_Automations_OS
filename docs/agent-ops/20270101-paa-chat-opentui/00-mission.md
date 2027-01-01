# Mission: PAA Chat OpenTUI Control Plane

- **Mission ID**: `20270101-paa-chat-opentui`
- **Owner**: `devansh1012007`
- **Spec**: `docs/specs/paa-chat-opentui.md`
- **Reconciler**: `@opentui/solid` (`@opentui/core@0.9.19`, `@opentui/solid@0.9.19`, `solid-js@1.9.12`, `@opentui/keymap@0.9.19`)
- **Default Engine**: OpenTUI default for `paa chat`, with `--textual` (legacy Textual) and `--plain` (zero-dependency fallback) preserved.
- **PR Strategy**: 1 PR per wave (5 waves total), each enabled for auto-merge (`gh pr merge --auto --squash`), never bypassing branch protection or force-merging.

## Wave Breakdown
1. **Wave 1 (`feat/wave1-control-plane-bridge`)**: Python Control-Plane Bridge, Ledger Event Bus, Inbox Goal Fix, Settings Introspection & Atomic `.env` Persistence, Provider CRUD & Live Model Discovery, Chat REST + `WS /ws/control-plane`, CLI Dispatch, Workspace Files & Skills Catalog.
2. **Wave 2 (`feat/wave2-opentui-shell`)**: OpenTUI `@opentui/solid` Workspace (`tui/`), Python Bridge Client, 15 UI Chrome Elements, Multi-Pane Layout, `@opentui/keymap`, Mouse Selection & Scrollback, `paa chat` Default Supervisor + CLI/TUI tests + CI Bun job.
3. **Wave 3 (`feat/wave3-composer-palette-cli`)**: Full Multiline Composer (all 11 input features), all 8 special triggers (`/`, `@`, `!`, `$`, `#`, `Ctrl+K`, `Shift+Enter`, `Tab`), `Ctrl+K` Command Palette, full `paa --help` Quick-Command parity.
4. **Wave 4 (`feat/wave4-control-plane-views`)**: Four-Tier Hierarchy — Tier 0 News AI, Tier 2 `/<task_name>` Planner View (minimal 1-line collapsed sub-agent summaries), Tier 3 `/sub_agent` Picker & Direct Chat, Tier 1 `/dashboard` Multi-Task Matrix & Inline Question/Gate Resolver.
5. **Wave 5 (`feat/wave5-model-settings-studios`)**: `/model` Provider CRUD & Filtered Model Picker Modal + `/settings` All-Variables Studio (14 topics / 130+ variables, live validation, diff preview) + Final Whole-Branch Integration Review.

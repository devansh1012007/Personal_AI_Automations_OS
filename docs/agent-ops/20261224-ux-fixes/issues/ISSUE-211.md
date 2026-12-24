# #211: [P2] TUI dashboard appends a full table on every refresh instead of redrawing in place

Labels: enhancement, priority: medium, area: tui, ux

_Found by a black-box terminal campaign on paa 4.2.0 (2026-12-23), from the user side. No repository test suite was used as evidence._

## Summary
Every refresh in `paa tui` appends a complete new dashboard (task table, memory counts, autonomy state, agent monitor) below the previous one instead of clearing and redrawing in place. After ten refreshes in ten minutes the terminal is ten tables long and the prompt is buried.

## Repro
```
paa tui          # in a PTY (e.g. python pty or script), wait for the dashboard
refresh          # press Enter
refresh          # again
```

## Observed
The PTY capture contains three full `paa — command dashboard` renders after two refreshes (initial render + one per refresh): `dashboard renders: 3`. Each render repeats every panel.

## Expected
One dashboard on screen: the previous render is cleared (or redrawn in place, e.g. a live/alt-screen display) and only the newest snapshot is visible. The prompt and recent command output stay reachable.

## Impact
The dashboard is a pull surface by design ("use refresh to poll the runtime again"), so the intended usage is exactly what fills the screen with stale copies. Reading the current state means scrolling past old ones, and the useful history (commands you typed) becomes indistinguishable from stale tables.

## Environment
paa 4.2.0, Linux, xterm-256color PTY, isolated PAA_HOME.


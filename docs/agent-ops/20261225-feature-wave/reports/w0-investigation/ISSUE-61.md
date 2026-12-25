# W0-61 Investigation: chat TUI typed input is invisible (bug) + more themes / TUI niceties (enhancement)

**Issue:** #61 — in `paa chat`, typed input is NOT visible while typing; also asks for more built-in themes, easy theme selection, and TUI niceties (visible placeholder/caret, status indicators, history scrolling, copy affordances, model/session indicator, error styling).
**Repo:** `/home/z/my-project/work/PAA` (Python 3.12, src-layout, branch `main`, HEAD `f06d8a7f` = merge of PR #243). Read-only investigation: no repo files were modified. All render claims below were reproduced headlessly against the repo's own code with the pinned Textual **8.2.8** (wheel extracted to `/tmp/textual-pkg`, loaded on `PYTHONPATH`; `uv.lock:3359-3360` pins `textual == 8.2.8`, `pyproject.toml:67` declares `tui = ["textual>=8.0"]`).

---

## 1. Summary verdict

The invisible input is **three stacked defects, one of them fatal on every terminal and theme**:

1. **FATAL (primary root cause): the `Footer` is drawn over the `Composer`.** Both dock to the bottom edge: `#prompt` via `dock: bottom` (`src/paa/tui/chat/app.py:394-395`) and the `Footer` via its own Textual DEFAULT_CSS (`src/paa/tui/chat/screens.py:177`). In Textual 8.2.8, `_arrange_dock_widgets` places **every** bottom-docked widget at the *same* bottom row (`textual/_arrange.py:152-176` — `dock_region = Region(0, height - widget_height, ...)` with no stacking of same-edge docks); the later-mounted Footer paints an opaque row on top of the composer. Reproduced with the repo's exact CSS/theme/Composer: `composer.region == footer.region == Region(x=0, y=23, height=1)`; the composer's own `render_line(0)` contains the typed `'hello'`, but the final screen strip for row 23 contains **only footer segments** — the typed text, the placeholder, and the caret are all covered. Distilled to pure Textual: two bottom-docked Statics overlap at the same row (`/home/z/issue61-tmp/repro4-dock2.py`). This alone makes typed input invisible on **every** terminal and every theme, and it is invisible *in the user's own screenshot* (pixel-verified: the bottom rows of the attached 1920×573 PNG contain only terminal background + scrollbar).
2. **The caret is invisible** (would remain after fixing 1): the chat theme never sets `input-cursor-*` variables, so Textual derives them from `foreground.hex`/`background.hex` (`textual/design.py:470-475`) — and the paa theme sets **both** to `"ansi_default"` (`src/paa/tui/chat/theme.py:136-137`) — a caret cell rendered default-on-default, no reverse, no colour (verified: caret cell = `' '` with `bg=#0b0b0b`, identical to the row wash).
3. **The focused prompt paints an opaque near-black under `ansi_default` text** — `#prompt:focus { background: $surface; }` (`src/paa/tui/chat/app.py:398`) composites the 6%-alpha wash (`chat.surface = #c8c8c80f`, `src/paa/tui/theme.py:237`) over the assumed-black `ansi_default` base into an **opaque** `#0b0b0b`. For the `light` builtin this is literally `#000000` text on `#000000` background (verified — fully invisible), and for F2 `high-contrast` it is `#000000` on `#090909` (verified — invisible). The module's own docstring says the design rule is "never a forced background" (`src/paa/tui/chat/theme.py:41-44`) — the `:focus` wash violates it.

**Fix priority: 1 and 2 first (one CSS line + a few theme variables), 3 next (drop or harden the `:focus` wash), themes/selection second, niceties last and only where cheap.** All three input defects are testable headlessly with the repo's existing Pilot conventions; no test today asserts the *rendered* prompt row (all pins are on `chat.prompt.value` state — the exact reason this shipped).

---

## 2. Root cause of invisible input (file:line, exact CSS rule, theme colour, why)

### 2.1 The CSS and the widgets involved

- The chat input is **not a Textual `Input`** — it is `Composer`, a `TextArea` subclass (`src/paa/tui/chat/composer.py:15-46`; `super().__init__(show_line_numbers=False, soft_wrap=True, **kwargs)` at `:25`; Enter submits, Ctrl+J/Shift+Enter/Alt+Enter insert newlines at `:12,36-46`).
- Mount order in `ChatScreen.compose` (`src/paa/tui/chat/screens.py:171-177`): `ChatHeader` (docked top) → `Horizontal(#chat-body)` with `MessageStream(#msg-stream)` + `MemoryRail(#rail)` → `Composer(id="prompt", placeholder="message — or / for commands (Ctrl+J: new line)")` (`:176`) → `Footer(show_command_palette=True)` (`:177`).
- The app CSS (`src/paa/tui/chat/app.py:389-417`) styles the prompt:

```css
#prompt {                                            /* app.py:394-397 */
    dock: bottom; height: auto; min-height: 1; max-height: 8; border: none; padding: 0 1;
    background: transparent; color: $foreground;
}
#prompt:focus { background: $surface; }               /* app.py:398 */
```

- Theme registration (mirrored exactly in the repro): `ChatApp.__init__` registers `chat_theme(data_theme)` + `chat_theme_hc(f2_target)` and sets `self.theme = CHAT_THEME_NAME` (`src/paa/tui/chat/app.py:445-461`).

### 2.2 Primary root cause — same-edge dock overlap (Footer covers Composer)

**Mechanism (Textual 8.2.8, `textual/_arrange.py:127-201`):**

```python
for dock_widget in dock_widgets:            # _arrange.py:152
    ...
    if edge == "bottom":                    # _arrange.py:162
        dock_region = Region(0, height - widget_height, widget_width, widget_height)
        bottom = max(bottom, widget_height)  # only feeds layout spacing, not stacking
```

Every bottom-docked widget is placed at the bottom row of the *original* region — **`dock` does not stack same-edge widgets in this version**; DOM order decides who paints last (wins). Reproductions, all against the repo's own modules with textual 8.2.8:

| Repro | Result |
|---|---|
| Full ChatScreen surface (header + body + Composer + Footer, exact `#prompt` CSS + chat theme; typed `hello`) — `/home/z/issue61-tmp/repro2.py` | `composer.region = Region(x=0, y=23, height=1)` and `footer.region = Region(x=0, y=23, height=1)` — **identical**. `composer.render_line(0)` = `[('hello', color=Color('default'), bg=#0b0b0b)]` (the text IS rendered by the widget), but the final screen's row 23 contains **only** the footer's `'▏','^p',' palette'` segments (opaque bg `#0c0c0c`). Rows 0-22 never show the composer. |
| Distilled: `Static#one { dock: bottom }` + `Footer` — `/home/z/issue61-tmp/repro3-dock.py` | `one.region == footer.region == y=7`; row 7 renders only footer content. |
| Distilled: two Statics both `dock: bottom` — `/home/z/issue61-tmp/repro4-dock2.py` | `a1.region == a2.region == y=7`; row 7 renders only `'BBB'` (the later widget). |

**Why the existing tests missed it:** every chat-TUI test asserts *state*, never the rendered prompt row — e.g. `assert chat.prompt.value == "hello pre setup"` (`tests/tui/test_chat_app.py:691`, also `:875`, `:904`, `:1768`, `:1850`, `:1875`, `:1898`); the only render-layer pins are on the *stream's* strips (`_last_system_strips`, `tests/tui/test_chat_app.py:1385-1391`) and on rail layout styles (`chat.rail.styles.display`/`width`, `tests/tui/test_chat_app.py:914-926`). No test asks "is the typed text on screen?".

**The user's screenshot corroborates it.** Downloaded the PNG attached to the issue (1920×573) and pixel-analysed it: header row, `user: hi`, assistant reply, rail, system line all render (the reply even renders on a black slab — the wash down-converted to ANSI black on that terminal); the **bottom rows contain zero non-background pixels** — no placeholder, no caret, no wash, no footer — exactly "you type and nothing appears". (The transcript shows the turn succeeded: `user: hi` + reply — typing works, only the render is covered.)

### 2.3 Secondary root cause — the caret renders default-on-default

- TextArea's dark-mode caret rule (Textual): `&:dark .text-area--cursor { color: $input-cursor-foreground; background: $input-cursor-background; }` (`textual/widgets/_text_area.py:175-179`).
- Textual derives the defaults in `_generate()`: `input-cursor-background = get("input-cursor-background", foreground.hex)` and `input-cursor-foreground = get("input-cursor-foreground", background.hex)` (`textual/design.py:470-475`).
- The paa chat theme passes `foreground="ansi_default"`, `background="ansi_default"` (`src/paa/tui/chat/theme.py:131-137`) and **does not set any `input-cursor-*` variable** (`variables={memory, trust, denial, session, surface, muted, footer-key-foreground}` at `:139-147`); `Color.parse("ansi_default").hex == "ansi_default"` (`textual/color.py:555-556`, `:344-351`), so both cursor colours are `ansi_default` → the caret cell renders with the same fg/bg as the row (verified: caret cell `' '` `color=None bg=#0b0b0b` — identical to the surrounding wash). Compare Textual's own `nord`/`flexoki` builtins, which explicitly set `input-cursor-background`/`input-cursor-foreground` (`textual/theme.py:110-112`, `:224-226`).

### 2.4 Tertiary root cause — the `:focus` wash is composited to opaque near-black under `ansi_default` text

- `$surface` resolves through the theme's `variables["surface"]` override (`textual/app.py:1419-1437` merges `theme.to_color_system().generate()` then `theme.variables`), i.e. the `chat.surface` token: `#c8c8c80f` default (`src/paa/tui/theme.py:237`), `#7f7f7f14` high-contrast (`:281`), `#0000000f` light (`:327`).
- The compositor **pre-composites** translucent widget backgrounds to opaque colours over the ansi-default base (`textual/dom.py:1185-1201`, `Color.__add__`/`blend` in `textual/color.py:490-470`): 6% white over `Color(0,0,0,ansi=-1)` → opaque `#0b0b0b` (default), `#090909` (HC), `#000000` (light). Verified in the composited strips of every repro.
- Because the app's theme has `ansi=False` (the default), Textual's `ANSIToTruecolor` filter is **enabled** (`textual/app.py:610-612`) and converts every "default" colour through the app's `ansi_theme`: MONOKAI fg `#d9d9d9` when `dark=True`, **ALABASTER fg `#000000`** when `dark=False` (`textual/app.py:606-608`, `textual/_ansi_theme.py:47-60`, `textual/filter.py:244-255`). Consequences, all verified:
  - default theme: typed text `#d9d9d9` on `#0b0b0b` — visible **only** because MONOKAI's fg is light; the app is effectively hard-coding a dark look (the docstring's "degrades cleanly on a light terminal" does not hold through this path);
  - **`--theme light`: typed text and placeholder render `#000000` on `#000000` — completely invisible** (`/home/z/issue61-tmp/repro.py`, light run);
  - **F2 (high-contrast): `#000000` on `#090909` — invisible** (`/home/z/issue61-tmp/repro6-hc.py`) — the accessibility toggle itself blanks the input;
  - the placeholder (`.text-area--placeholder { color: $text 40%; }`, `textual/widgets/_text_area.py:155-157`, `$text` = `ansi_default` per `textual/design.py:362-369`) is dim grey on default (`#d9d9d9`-ish) and black-on-black on light/HC.

### 2.5 What is *not* the cause

- The earlier plain-`Input` widgets in modals (`#ledger-filter`, `#fork-name`, `#install-source` — `src/paa/tui/chat/screens.py:538,864,909,1029`) do not dock bottom; they are not part of this bug.
- The `paa chat --plain` loop is rich-only (`src/paa/tui/chat/plain.py`) and unaffected.
- Recent merges did not introduce it: `dock: bottom` + `Footer` predates PR #243 (HEAD), which touched `app.py:56` lines for #125 stream deltas (`git show f06d8a7f --stat`).

---

## 3. What exists today (themes, selection, input widget, placeholder/caret state)

### 3.1 The theme system (data → Textual theme)

- **Token inventory** (closed, colour-only): `TOKEN_KINDS` maps 32 semantic tokens — 7 `chat.*` + 25 `dashboard.*` — each validated as `text` (rich style, hide-capable attributes refused) or `surface` (Textual background, alpha allowed) (`src/paa/tui/theme.py:110-152`, forbidden-attribute list `:366-391`, surface grammar `:393-410`).
- **Theme model:** frozen dataclass `Theme(name, source, colours)` — exactly three fields; complete-by-construction against the inventory (`src/paa/tui/theme.py:166-218`).
- **Three builtins:** `DEFAULT_THEME` (`:227-262`; chat row: `#31d0e0/#e0a458/#e05252/#b08ce8/#5ec46a/#8b8b94/#c8c8c80f` at `:231-237`), `HIGH_CONTRAST_THEME` (`:271-300`), `LIGHT_THEME` (`:317-345`); registered in `BUILTIN_THEMES` (`:361-368`) and ordered in `BUILTIN_THEME_NAMES` (`:371-375`).
- **User themes:** TOML under `PAA_HOME/themes/<name>.toml` (`THEMES_DIR_NAME`, `:152`), loaded by `load_theme` (`:518-584`, partial sets default to DEFAULT_THEME's values), advertised by `theme_names` (`:591-607`), resolved by `resolve_theme` with user-file-over-builtin precedence (`:616-660`).
- **The Textual seam:** `paa/tui/chat/theme.py` — `_textual_theme` (`:108-148`) maps the data theme onto a Textual `Theme`: `primary=memory`, `warning=trust`, `accent=session`, `background/foreground="ansi_default"`, `dark = name not in _NOT_DARK_NAMES` (`:84`: `{"high-contrast", "light"}`), plus `variables={memory, trust, denial, session, surface, muted, footer-key-foreground}` (`:139-147`). `chat_theme`/`chat_theme_hc` build the two registered themes (`:151-166`). Every chat token is re-parsed with Textual's exact grammar before the app is built (`_variable`, `:87-105`).
- **Selection:** CLI `paa chat --theme <name>` (`src/paa/cli/chat.py:350-354`; help text lists "default, high-contrast, light"), resolved before the runtime is built via `resolve_theme_option` (`:218-246`) and handed to `ChatApp(theme=selected_theme)` (`:417-444`); **runtime** selection is only F2 ⇄ high-contrast (`app.py:431` binding; `action_toggle_theme`, `app.py:1692-1696`). There is **no in-app theme picker** and no `/theme` command; Textual's own `ThemeProvider` pattern (Ctrl+P entries that set `app.theme`, `textual/theme.py:516-545`) is not used.

### 3.2 The input widget, placeholder, caret state

- `Composer(TextArea)` (`src/paa/tui/chat/composer.py:15-46`) with `placeholder=` passed through (`src/paa/tui/chat/screens.py:176`); the placeholder renders only while empty (`textual/widgets/_text_area.py:1346-1362`) via `.text-area--placeholder { color: $text 40%; }` (`:155-157`).
- The caret is a block cursor styled by `.text-area--cursor` with `text-style: $input-cursor-text-style` (`text-area` base CSS `:125-127`) and `:dark` colours from `$input-cursor-foreground/background` (`:175-179`) — both of which the paa theme leaves at the derived `ansi_default` default (see §2.3).
- Draft persistence (#126) and readline history exist on the plain loop (`965606af`, "persist plain readline history and complete the slash set on Tab") — the TUI composer has no history recall.
- Other surfaces named in the issue that exist today: status/system line (`MessageStream.system_line`, widgets role `ROLE_SYSTEM`), model/session indicator = the header bar (`ChatHeader.set_session`, `src/paa/tui/chat/widgets.py:149-189`), error microcopy (`src/paa/tui/chat/errors.py` + inline system lines), memory rail + budget gauge (`widgets.py:889+`), the F12 log drawer (`app.py:430`), Ctrl+P command palette over every action (`app.py:339-378`).

### 3.3 Recent TUI merges the implementer builds on (branch `main`, HEAD `f06d8a7f`)

| Merge | What it touched |
|---|---|
| PR #243 (`f06d8a7f`, issue #125) | `app.py` (+56: O(delta) sanitize, 30 ms flush, tail-only wrap, O(1) live-block lookup), `screens.py`, `widgets.py` (+233), `tests/tui/test_chat_app.py` (+244), `test_screens.py` (+250), `test_widgets.py` (+188) — the stream/rerender layer the prompt fix must not disturb. |
| PR #242 (`2206d038`/`f71f41a6`, issue #122) | CJK display-cell truncation parity in rail/modal (`widgets.py`, `render.py` — `truncate_cells`). |
| PR #239 (`dbe53016`, issue #107) | chat replay scaling: session column/window index + bounded session reads (`f72ad44a`, `bb04696d`). |
| PR #236 (`fff7d8a0`/`989d2949`, issue #211) | dashboard in-place redraw — `runner.py` only (not the chat app). |
| PR #228/#229 (`284c05db`/`a4eaab15`) | earlier chat-TUI work: safe transcript export (#123), explicit skill consent (#117). |

`git log --oneline -30 -- src/paa/tui` confirms the above ordering; no merge touched the `#prompt` dock rule.

---

## 4. Recommended plan

### 4.1 Step 1 — the bug: make typed input visible (fix FIRST, smallest possible diff)

**Fix 1a (one line, the fatal one): undock the prompt.** In `src/paa/tui/chat/app.py:394-397`, remove `dock: bottom;` from the `#prompt` rule (keep `height: auto; min-height: 1; max-height: 8; border: none; padding: 0 1;`). The prompt then flows in `ChatScreen`'s vertical layout above the bottom-docked `Footer` (`screens.py:171-177` compose order already matches). **Verified fix**: with only this change, the composer lands at row 22 and the final strips show `('hello', color=#d9d9d9, bg=#0b0b0b)` with the footer on row 23 (`/home/z/issue61-tmp/repro5-fix.py`). Check the narrow-terminal rail-collapse tests (`tests/tui/test_chat_app.py:914-926`) still pass — the rail logic is independent of the prompt's docking.

**Fix 1b (caret): set cursor variables in the seam.** In `src/paa/tui/chat/theme.py:139-147`, add to the `variables` dict (this is *rendering* code, which the module's own boundary explicitly reserves for itself, `:26-39`):

```python
"input-cursor-background": memory,       # the cognition accent as the block cursor
"input-cursor-foreground": <readable dark colour>,   # e.g. the same value the theme already uses for the wash composite or a fixed near-black
"input-cursor-text-style": "none",
```

(chosen values are a rendering decision — mirror Textual's nord/flexoki precedent, `textual/theme.py:110-112`). Update the exact pin in `tests/tui/test_theme_seam.py:107-116` (`theme.variables == {...}`) accordingly, and `test_default_argument_is_the_default_theme`/`test_hc_textual_theme_is_the_old_f2_variant` (`:131-136`) if HC values change.

**Fix 1c (contrast under the text): stop painting an opaque wash behind `ansi_default` text.** Delete `#prompt:focus { background: $surface; }` (`app.py:398`) — focus indication then rests on the (now visible) caret, consistent with the module's stated rule "bg = terminal default … never a forced black" (`src/paa/tui/chat/theme.py:41-44`). If a focus wash is wanted, it must come with an explicit readable `color` for the prompt text (not `$foreground`=ansi_default). At minimum, **the `light` and `high-contrast` builtins must not composite their wash under ansi_default text** — today they render `#000000` on `#000000`/`#090909` (§2.4); adjusting `chat.surface` for those two themes (`src/paa/tui/theme.py:281,327`) is the data-side half of that fix, and the regression pin in `tests/tui/test_theme.py:47-64` only holds `DEFAULT_THEME`, so HC/light values are free to move (their own pins are in `test_theme_seam.py:131-136`).

**Fix 1d (placeholder, cheap): leave `color: $text 40%` alone once 1c lands** — with a transparent prompt background the placeholder is dim-default, which is the intended affordance; if it needs more contrast, the placeholder colour is a `--placeholder`-style rule in the app CSS, not a theme token.

**Tests to add (follow the repo's exact conventions — `tests/tui/test_chat_app.py` style):**

```python
# tests/tui/test_chat_app.py — new section "input visibility (#61)"
async def test_typed_text_is_visible_in_the_prompt_row(paa_home, db, ledger, tmp_path):
    wiring = ChatWiring.from_parts(...)          # the :71-79 EchoChatModel pattern
    app = ChatApp(wiring)
    async with app.run_test(size=(80, 24)) as pilot:
        chat = await _wait_for_setup(app)         # :153-159 helper
        chat.prompt.focus()
        await pilot.press(*"hello")
        await pilot.pause()
        # (a) the prompt and the footer do not overlap:
        footer = app.screen.query_one(Footer)
        assert chat.prompt.region.y < footer.region.y   # undocked, above the footer
        # (b) the typed text reaches the composited screen:
        row = app.screen._compositor.render_strips()[chat.prompt.region.y]
        assert "hello" in row.text                 # the ground-truth strip
```

Plus a caret-visibility pin: the strip segment covering the caret cell (`chat.prompt.region` offset by the cursor column) must have a background that differs from the row's background (or `app.screen._compositor.get_style_at(x, y)` `textual/_compositor.py:866`). And one placeholder pin: with an empty composer, the prompt row's strip text contains "message — or / for commands". A seam-level unit test in `tests/tui/test_theme_seam.py` asserting `chat_theme().variables` carries non-`ansi_default` `input-cursor-*` values for all three builtins.

### 4.2 Step 2 — themes (the enhancement ask)

- **2-4 new builtins** are pure data: add `_theme("name", {...complete TOKEN_KINDS table...})` entries in `src/paa/tui/theme.py` beside `DEFAULT_THEME/HIGH_CONTRAST_THEME/LIGHT_THEME` (`:227-345`), register in `BUILTIN_THEMES` (`:361-368`) and `BUILTIN_THEME_NAMES` (`:371-375`), extend `_NOT_DARK_NAMES` in `src/paa/tui/chat/theme.py:84` for any light-reading name, and update the `--theme` help text (`src/paa/cli/chat.py:354`). Good candidates that fit the semantic palette: a warm/sepia dark, a solarized-style dark, a "paper" light, and a colour-blind-safe set that keeps the hue-families but raises separation (the docs' own rule: colour never carries meaning alone, `src/paa/tui/chat/theme.py:5-10`).
- **Easy selection:** smallest useful surface is (a) Ctrl+P palette entries per builtin (extend `_palette_actions` in `src/paa/tui/chat/app.py:339-352` — the pattern already appends F2; each entry registers `chat_theme(theme)` and sets `self.theme`, following `action_toggle_theme` at `:1692-1696`), and (b) a `/theme <name>` slash row in the `_COMMANDS` table (`app.py:182-289`, the #124 single-source table both surfaces derive from — the plain loop gets the flag/CLI door, the TUI gets the command). Keep `--theme` (`cli/chat.py:350-354`) as the boot-time door. A theme file example under `docs/` (e.g. `docs/operations/configuration-and-environment.md` or the chat module doc) documents the TOML shape (`load_theme`, `src/paa/tui/theme.py:518-584`).
- **Tests:** the completeness pin in `tests/tui/test_theme.py` iterates `BUILTIN_THEMES` (every builtin sets exactly the closed inventory — new ones pass for free if complete); add one seam test per new builtin (pattern: `test_a_data_theme_builds_its_own_textual_theme`, `tests/tui/test_theme_seam.py:138-145`) plus an input-visibility variant per dark/light flag (§4.1's row assertions). Loader tests (`tests/tui/test_theme_loader.py`) don't change unless the vocabulary changes — it should not.

### 4.3 Step 3 — niceties (only where cheap and testable)

Already-requested items that are nearly free *after* step 1: visible placeholder/caret (fixed in 1b/1d); model/session indicator (exists — `ChatHeader`, `widgets.py:149-189`; could gain `/model`-driven refresh); status/step indicators exist as system lines; message-history scrolling exists (virtualized `MessageStream`, `widgets.py:237-247`). Cheap adds if time allows: composer history recall (Up/Down — the plain loop already has readline history, `965606af`; a bounded list in `Composer`), and a copy affordance via the existing safe transcript export (#123, PR #229) surfaced as a `/export` row. Anything larger (mouse selection, full theme preview screen) should be cut.

---

## 5. Risks & conventions

- **No new dependencies.** `textual>=8.0` is the pinned TUI extra (`pyproject.toml:67`; `uv.lock:3359-3360` = 8.2.8) and must stay the only Textual import; the fix uses only CSS + theme variables already in 8.2.8. Any fix must be re-validated against 8.2.8 exactly (the `dock` non-stacking is version behaviour — re-check if the pin ever moves).
- **Lint/type gates:** ruff line-length 100, `select = [E,F,I,UP,B,SIM,RUF,ASYNC,S]` (`pyproject.toml:146-166`); mypy strict + `warn_unreachable` (`:207-214`). The CSS lives in a Python string — no lint risk there, but any new helper must be fully annotated.
- **README status block:** regenerated by `python scripts/status.py --write` (`scripts/status.py:274,318`); it pins `321 src/**/*.py files … 10,303 tests collected` — regenerate if any `src/**` or `tests/**` file is added/removed (new theme code = new files? prefer extending existing modules to avoid the regen, or just run the script).
- **Conventions tests:** `tests/conventions/test_tui_collection_guard.py` holds `tests/tui/conftest.py:_TEXTUAL_FREE = {"test_dashboard.py"}` — new test modules under `tests/tui/` are Textual-importing and collect only with the `tui` extra (the per-module skip guard, `tests/tui/conftest.py:40-66`); don't add a textual-free file there without updating the guard. `tests/conventions/test_docs_references.py`/`test_markdown_links.py` pin doc links if docs are edited.
- **Pinned behaviour that the fix touches:** `tests/tui/test_theme_seam.py:101-116` (exact `theme.variables` dict — must be updated in lockstep with `input-cursor-*`), `:131-136` (HC pin), `test_theme.py` regression pin (`:47-64`, DEFAULT_THEME only — untouched if only the seam changes); `tests/tui/test_chat_startup.py:227-249` (startup focus lands on the prompt — docking change must not affect focus; it does not).
- **Behaviour risk of undocking:** on very short viewports the flow competes with `#chat-body`'s `1fr`; `min-height: 1` on `#prompt` keeps it alive, and the existing narrow-terminal tests (`test_chat_app.py:914-926`) cover the rail collapse on the same screens. Verify F2 (theme toggle) and the escape binding (priority, `app.py:432`) still behave — neither touches layout.
- **The wash/ansi-default composite model** (§2.4) is a *known-limitation* area: on `dark=False` themes the light-ansi mapping (`textual/app.py:606-608`, ALABASTER) makes any `ansi_default` text render as `#000000` under the truecolor filter. If the team keeps the `:focus` wash, the fix must give the prompt an explicit readable foreground; if it drops the wash, note the rail keeps its wash (`MemoryRail { background: $surface; }`, `src/paa/tui/chat/widgets.py:890`) — on `--theme light` that paints an opaque near-black slab on a white terminal (visible in the user's screenshot class of terminals); fixing the rail wash is a candidate follow-up, not part of the minimal fix.

## 6. Scope boundary

- Do **not** rewrite the chat TUI layout, do not replace `Composer` with another widget class, do not introduce a `.tcss` file scheme (all styling today is inline `CSS`/`DEFAULT_CSS` — keep it), do not change the token inventory or the theme loader's validation surface, and do not add snapshot/SVG testing infrastructure (the repo pins behaviour via Pilot + strip assertions; follow that).
- The bug fix is `app.py:394-398` + `chat/theme.py` variables + tests. The theme ask is data tables + one palette action + help text + tests. Niceties: only the two cheap ones (§4.3), each with its own test; cut the rest with an honest "not in this PR".
- `paa chat --plain`, the dashboard (`paa tui`), and the modal screens' `Input` widgets are out of scope (not affected by the dock overlap).

## 7. Open questions

1. **Was the dock overlap always broken, or introduced by a Textual bump?** `dock: bottom` on `#prompt` + `yield Footer` predates the current merge chain (not touched by #243/#242/#236); whether textual 8.0→8.2.8 changed same-edge dock stacking is untested here (no 8.0 wheel checked). The fix is correct either way — undocking is version-independent.
2. **Keep or drop the focus wash (§4.1c)?** Dropping is the minimal, doctrine-consistent fix; keeping it requires an explicit prompt foreground (a rendering decision in `_textual_theme`) and per-theme surface values that survive the composite — slightly bigger diff, slightly nicer focus affordance. Recommend dropping in PR 1 and revisiting with the theme work.
3. **The user's screenshot shows the footer itself absent in the bottom rows** (only terminal background + a black scrollbar track there). The scrollbar track painting pure black is real (`scrollbar-background` derives from the ansi_default composite — `textual/design.py:434-436`), but the footer's absence suggests the app's last frame didn't repaint the bottom rows on that terminal (Docker exec/TERM quirks). Not needed for the fix; worth one sentence in the PR description, not a code change.
4. **Does the reporter's terminal run without truecolor?** The screenshot's transcript colours are ANSI palette colours (green/cyan/magenta), which makes every `$surface` wash composite down to solid ANSI black — the "translucent rail/prompt wash" promise (`src/paa/tui/theme.py:234` comment) does not hold on 16/256-colour terminals. A theme-level answer (e.g. `ansi=True`-style transparent surfaces for a future "ansi" builtin) is a follow-up decision, not part of this fix.

---

### Appendix: reproduction scripts (outside the repo, kept for the implementer)

`/home/z/issue61-tmp/repro.py` (theme-only Composer + exact CSS; default vs light), `repro2.py` (full ChatScreen surface; overlap + covered 'hello'), `repro3-dock.py`/`repro4-dock2.py` (pure-Textual dock overlap), `repro5-fix.py` (the undock fix, verified visible), `repro6-placeholder.py`/`repro6-hc.py` (placeholder/caret/wash colours per theme). Textual 8.2.8 source for citation: `/tmp/textual-pkg/textual-src/textual/` (`_arrange.py:152-176`, `design.py:470-475`, `app.py:1419-1437`, `filter.py:219-288`, `theme.py`, `color.py:555-556`).

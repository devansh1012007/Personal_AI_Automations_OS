// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — ⌘K command palette
// Fuzzy-ish substring search over sections, all five runs, and key actions.
// Arrow keys navigate, Enter executes, Escape closes. The only concept with a
// left rail also gets the palette — "watch, pin, decide" at 03:00 speed.
// ─────────────────────────────────────────────────────────────────────────────
import { useEffect, useMemo, useRef, useState } from 'react'
import { Icon, type IconName } from './ui'

export interface Cmd {
  id: string
  group: 'Section' | 'Run' | 'Action'
  label: string
  hint?: string
  icon?: IconName
  kbd?: string
  act: () => void
}

/** all query characters must appear, in order, somewhere in the haystack */
function fuzzy(q: string, hay: string): boolean {
  const qq = q.toLowerCase().replace(/\s+/g, '')
  if (!qq) return true
  const h = hay.toLowerCase()
  let i = 0
  for (const c of h) {
    if (c === qq[i]) i++
    if (i >= qq.length) return true
  }
  return false
}

export function Palette({ cmds, onClose }: { cmds: Cmd[]; onClose: () => void }) {
  const [q, setQ] = useState('')
  const [sel, setSel] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLDivElement>(null)

  const results = useMemo(() => {
    const hay = (c: Cmd) => `${c.label} ${c.group} ${c.hint ?? ''}`
    return cmds.filter((c) => fuzzy(q, hay(c)))
  }, [cmds, q])

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  useEffect(() => {
    setSel(0)
  }, [q])

  // keep the selected row in view
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>('[data-sel="true"]')?.scrollIntoView({ block: 'nearest' })
  }, [sel])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const run = (c: Cmd) => {
    onClose()
    // let the overlay unmount before the action mutates the console beneath it
    window.setTimeout(() => c.act(), 0)
  }

  const onInputKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown' || (e.key === 'n' && e.ctrlKey)) {
      e.preventDefault()
      setSel((s) => Math.min(results.length - 1, s + 1))
    } else if (e.key === 'ArrowUp' || (e.key === 'p' && e.ctrlKey)) {
      e.preventDefault()
      setSel((s) => Math.max(0, s - 1))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const c = results[sel]
      if (c) run(c)
    } else if (e.key === 'Tab') {
      e.preventDefault()
    }
  }

  let lastGroup = ''

  return (
    <div className="ck-palette-backdrop" onMouseDown={onClose} role="presentation">
      <div
        className="ck-palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="ck-palette-in">
          <Icon n="search" size={15} />
          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls="ck-palette-list"
            aria-autocomplete="list"
            aria-activedescendant={results.length ? `ck-opt-${sel}` : undefined}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={onInputKey}
            placeholder="Jump to a run, a section, or an action…"
            aria-label="Search commands"
            spellCheck={false}
          />
          <kbd className="ck-kbd">esc</kbd>
        </div>

        <div className="ck-palette-list" id="ck-palette-list" ref={listRef} role="listbox" aria-label="Commands">
          {results.length === 0 ? (
            <p className="ck-palette-empty">No command matches “{q}”.</p>
          ) : (
            results.map((c, i) => {
              const header = c.group !== lastGroup ? c.group : null
              lastGroup = c.group
              return (
                <div key={c.id}>
                  {header ? <div className="ck-palette-group">{header}</div> : null}
                  <button
                    type="button"
                    role="option"
                    id={`ck-opt-${i}`}
                    aria-selected={i === sel}
                    data-sel={i === sel}
                    className={`ck-palette-item${i === sel ? ' is-sel' : ''}`}
                    onMouseEnter={() => setSel(i)}
                    onClick={() => run(c)}
                    tabIndex={-1}
                  >
                    <span className="ck-palette-ic">{c.icon ? <Icon n={c.icon} size={14} /> : null}</span>
                    <span className="ck-palette-lb">{c.label}</span>
                    {c.hint ? <span className="ck-palette-hint ck-mono">{c.hint}</span> : null}
                    {c.kbd ? <kbd className="ck-kbd">{c.kbd}</kbd> : null}
                  </button>
                </div>
              )
            })
          )}
        </div>
        <div className="ck-palette-foot ck-mono">
          <span><kbd className="ck-kbd">↑</kbd><kbd className="ck-kbd">↓</kbd> navigate</span>
          <span><kbd className="ck-kbd">↵</kbd> run</span>
          <span><kbd className="ck-kbd">esc</kbd> close</span>
          <span className="ck-palette-foot-r">⌘K / Ctrl-K anywhere</span>
        </div>
      </div>
    </div>
  )
}

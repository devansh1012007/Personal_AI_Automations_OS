// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism (Stille) — the ⌘K command palette
//
// The real navigation. A quiet white sheet: search runs, sections and actions;
// arrows move, Enter runs, Esc closes. Combobox pattern with real focus.
// ─────────────────────────────────────────────────────────────────────────────
import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'

import { RUNS } from '../../data/scenario'
import { AREAS, useMn } from './ui'

interface Cmd {
  id: string
  group: 'Runs' | 'Sections' | 'Actions'
  label: string
  hint: string
  keys: string
  run: () => void
}

export function Palette({ onClose }: { onClose: () => void }) {
  const sys = useMn()
  const [q, setQ] = useState('')
  const [active, setActive] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  const cmds: Cmd[] = useMemo(() => {
    const list: Cmd[] = []
    for (const r of RUNS) {
      list.push({
        id: `open-${r.id}`,
        group: 'Runs',
        label: `Open ${r.id}`,
        hint: r.label,
        keys: `${r.id} ${r.label} ${r.task.goal} ${r.status}`,
        run: () => sys.openRun(r.id, 'runs'),
      })
    }
    for (const a of AREAS) {
      list.push({
        id: `go-${a.id}`,
        group: 'Sections',
        label: `Go to ${a.label}`,
        hint: 'section',
        keys: `${a.id} ${a.label} section`,
        run: () => sys.goArea(a.id),
      })
    }
    list.push({
      id: 'act-verify',
      group: 'Actions',
      label: 'Re-run verification (mock)',
      hint: 'evidence · selected run',
      keys: 'verify verification re-run attest checks evidence',
      run: () => {
        sys.goArea('evidence')
        sys.requestVerify()
      },
    })
    list.push({
      id: 'act-chain',
      group: 'Actions',
      label: 'Copy chain root',
      hint: 'evidence bundle · selected run',
      keys: 'copy chain root digest bundle evidence',
      run: () => {
        const r = RUNS.find((x) => x.id === sys.runId)
        if (r?.bundle) sys.copy(r.bundle.chain_root)
        else sys.announce(`${sys.runId} has no attested bundle — nothing to copy`)
      },
    })
    return list
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sys.runId, sys.goArea, sys.openRun, sys.copy, sys.announce, sys.requestVerify])

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return cmds
    return cmds.filter((c) => `${c.label} ${c.hint} ${c.keys}`.toLowerCase().includes(needle))
  }, [q, cmds])

  useEffect(() => {
    setActive(0)
  }, [q])

  // On mount: remember where the user came from, focus the input, still the page.
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    inputRef.current?.focus()
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = ''
      if (prev && prev.isConnected) prev.focus()
    }
  }, [])

  // Keep the active option in view.
  useEffect(() => {
    document.getElementById(`mn-cmd-${active}`)?.scrollIntoView({ block: 'nearest' })
  }, [active])

  const onKey = (e: ReactKeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Home' || e.key === 'End') {
      e.preventDefault()
      if (!filtered.length) return
      let next = active
      if (e.key === 'ArrowDown') next = (active + 1) % filtered.length
      else if (e.key === 'ArrowUp') next = (active - 1 + filtered.length) % filtered.length
      else if (e.key === 'Home') next = 0
      else next = filtered.length - 1
      setActive(next)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const cmd = filtered[active]
      if (cmd) {
        onClose()
        cmd.run()
      }
    } else if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
    } else if (e.key === 'Tab') {
      e.preventDefault()
    }
  }

  type Row =
    | { kind: 'group'; label: string }
    | { kind: 'cmd'; cmd: Cmd; idx: number }

  const rows: Row[] = []
  let lastGroup = ''
  filtered.forEach((cmd, idx) => {
    if (cmd.group !== lastGroup) {
      rows.push({ kind: 'group', label: cmd.group })
      lastGroup = cmd.group
    }
    rows.push({ kind: 'cmd', cmd, idx })
  })

  return (
    <div
      className="mn-scrim mn-scrim--top"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="mn-palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <input
          ref={inputRef}
          className="mn-palette-input"
          role="combobox"
          aria-expanded="true"
          aria-controls="mn-cmd-list"
          aria-autocomplete="list"
          aria-activedescendant={filtered.length ? `mn-cmd-${active}` : undefined}
          aria-label="Search runs, sections and actions"
          placeholder="Search runs, sections, actions…"
          autoComplete="off"
          spellCheck={false}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={onKey}
        />
        <ul className="mn-palette-list" id="mn-cmd-list" role="listbox" aria-label="Commands">
          {rows.length === 0 && (
            <li className="mn-palette-empty" role="presentation">Nothing matches.</li>
          )}
          {rows.map((row) =>
            row.kind === 'group' ? (
              <li key={`g-${row.label}`} className="mn-palette-group" role="presentation">
                {row.label}
              </li>
            ) : (
              <li
                key={row.cmd.id}
                id={`mn-cmd-${row.idx}`}
                role="option"
                aria-selected={row.idx === active}
                className={`mn-palette-option${row.idx === active ? ' is-active' : ''}`}
                onMouseDown={(e) => {
                  e.preventDefault()
                  onClose()
                  row.cmd.run()
                }}
                onMouseMove={() => setActive(row.idx)}
              >
                <span className="mn-palette-label">{row.cmd.label}</span>
                <span className="mn-palette-hint">{row.cmd.hint}</span>
              </li>
            ),
          )}
        </ul>
        <p className="mn-palette-keys">↑ ↓ move · Enter run · Esc close</p>
      </div>
    </div>
  )
}

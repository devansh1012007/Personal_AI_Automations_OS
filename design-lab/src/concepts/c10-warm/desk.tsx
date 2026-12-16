// ─────────────────────────────────────────────────────────────────────────────
// Warm Workspace · Desk — the overview
// Pinned notes under washi tape, the current-work card stack (searchable),
// the workspaces card, and a quiet "about this desk" card.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import { ATTENTION, DESIGN_LAB, PRODUCT, RUNS, WORKSPACES, getRun } from '../../data/scenario'
import type { AttentionItem } from '../../data/types'
import {
  Badge, Card, Dot, GlyphArrow, GlyphPin, HonestyLine, Label, Quote,
  cx, fmtDay, fmtTime, runTone, severityTone, spaceForRun, useWw, verificationLabel,
} from './ui'

const STATUS_FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'committed', label: 'Committed' },
  { id: 'blocked', label: 'Blocked' },
  { id: 'recovered', label: 'Recovered' },
  { id: 'incomplete', label: 'Incomplete' },
  { id: 'unknown', label: 'Unknown' },
] as const

type StatusFilter = (typeof STATUS_FILTERS)[number]['id']

// ── Pinned notes ─────────────────────────────────────────────────────────────

function NotePaper({
  item, pinned, onOpen, onUnpin, onRestore, onMove, canUp, canDown, index,
}: {
  item: AttentionItem
  pinned: boolean
  onOpen: () => void
  onUnpin?: () => void
  onRestore?: () => void
  onMove?: (dir: -1 | 1) => void
  canUp?: boolean
  canDown?: boolean
  index: number
}) {
  const tone = severityTone(item.severity)
  const rot = ['ww-note-a', 'ww-note-b', 'ww-note-c', 'ww-note-d'][index % 4]
  return (
    <article className={cx('ww-note', rot, !pinned && 'ww-note-archived')}>
      <span className="ww-note-tape" aria-hidden="true" />
      <div className="ww-note-body">
        <button type="button" className="ww-note-main" onClick={onOpen}>
          <span className="ww-note-title">{item.title}</span>
          <span className="ww-note-detail">{item.detail}</span>
        </button>
        <p className="ww-note-meta">
          <Dot tone={tone} />
          <span className={`ww-tone-${tone}`}>{item.severity}</span>
          <span className="ww-note-sep" aria-hidden="true">·</span>
          <span className="ww-note-run">{item.run_id}</span>
          <span className="ww-note-sep" aria-hidden="true">·</span>
          <span>{fmtDay(item.at)} {fmtTime(item.at)}</span>
        </p>
      </div>
      <div className="ww-note-tools">
        {pinned ? (
          <>
            <button
              type="button" className="ww-note-tool" onClick={() => onMove?.(-1)}
              disabled={!canUp} aria-label={`Move note "${item.title}" up`}
            >
              <GlyphArrow className="ww-tool-up" />
            </button>
            <button
              type="button" className="ww-note-tool" onClick={() => onMove?.(1)}
              disabled={!canDown} aria-label={`Move note "${item.title}" down`}
            >
              <GlyphArrow />
            </button>
            <button
              type="button" className="ww-note-tool ww-tool-pin is-pinned"
              onClick={onUnpin} aria-label={`Unpin note "${item.title}" (moves it to the archive row)`}
            >
              <GlyphPin />
            </button>
          </>
        ) : (
          <button
            type="button" className="ww-note-tool ww-tool-pin"
            onClick={onRestore} aria-label={`Restore note "${item.title}" to the pinboard`}
          >
            <GlyphPin />
            <span>Restore</span>
          </button>
        )}
      </div>
    </article>
  )
}

// ── Run sheet (the current-work stack) ───────────────────────────────────────

function RunSheet({ runId, index }: { runId: string; index: number }) {
  const sys = useWw()
  const run = getRun(runId)!
  const selected = sys.runId === run.id
  const tone = runTone(run)
  const v = verificationLabel(run)
  const rot = ['ww-rot-a', 'ww-rot-b', 'ww-rot-c', undefined, 'ww-rot-b'][index % 5]
  return (
    <li className={cx('ww-sheet', rot, selected && 'is-selected')}>
      <button
        type="button" className="ww-sheet-main"
        aria-pressed={selected}
        onClick={() => { sys.selectRun(run.id); sys.announce(`Selected ${run.id} — ${run.label} (${run.status})`) }}
      >
        <span className="ww-sheet-top">
          <span className="ww-sheet-id">{run.id}</span>
          <span className="ww-sheet-badges">
            <Badge tone={tone}><Dot tone={tone} />{run.status}</Badge>
            <Badge tone={v.tone} outline={v.tone === 'neutral'}>{v.text}</Badge>
          </span>
        </span>
        <span className="ww-sheet-goal">{run.task.goal}</span>
        <span className="ww-sheet-sub">
          {run.mandate.id} · {run.mandate.basis} basis · {run.mandate.policy.profile}
        </span>
      </button>
      <button
        type="button" className="ww-sheet-open"
        onClick={() => { sys.selectRun(run.id, 'runs'); sys.announce(`Opened the run workbook for ${run.id}`) }}
        aria-label={`Open workbook for ${run.id}`}
      >
        Open <GlyphArrow />
      </button>
    </li>
  )
}

// ── Desk ─────────────────────────────────────────────────────────────────────

export function DeskSpace({
  pinned, archived, onUnpin, onRestore, onMove,
}: {
  pinned: string[]
  archived: string[]
  onUnpin: (id: string) => void
  onRestore: (id: string) => void
  onMove: (id: string, dir: -1 | 1) => void
}) {
  const sys = useWw()
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<StatusFilter>('all')

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return RUNS.filter((r) => {
      if (status !== 'all' && r.status !== status) return false
      if (!q) return true
      return (
        r.id.includes(q) ||
        r.label.toLowerCase().includes(q) ||
        r.task.goal.toLowerCase().includes(q)
      )
    })
  }, [query, status])

  const pinnedItems = pinned
    .map((id) => ATTENTION.find((a) => a.id === id))
    .filter((a): a is AttentionItem => Boolean(a))
  const archivedItems = archived
    .map((id) => ATTENTION.find((a) => a.id === id))
    .filter((a): a is AttentionItem => Boolean(a))

  return (
    <div className="ww-space ww-stagger" key="desk">
      {/* Pinboard */}
      <section className="ww-pinboard" aria-labelledby="ww-desk-notes-h">
        <div className="ww-pin-head">
          <h2 className="ww-card-title" id="ww-desk-notes-h">Pinned notes</h2>
          <p className="ww-card-meta">{pinnedItems.length} pinned · {archivedItems.length} archived — washi tape holds what needs an eye</p>
        </div>
        {pinnedItems.length > 0 && (
          <ul className="ww-pin-row ww-stagger">
            {pinnedItems.map((a, i) => (
              <li key={a.id}>
                <NotePaper
                  item={a} pinned index={i}
                  onOpen={() => {
                    const run = getRun(a.run_id ?? '')
                    if (run) {
                      sys.selectRun(run.id, spaceForRun(run))
                      sys.announce(`Opened ${spaceForRun(run)} for ${run.id} — ${a.title}`)
                    } else {
                      sys.announce(`No run linked to note "${a.title}"`)
                    }
                  }}
                  onUnpin={() => onUnpin(a.id)}
                  onMove={(dir) => onMove(a.id, dir)}
                  canUp={i > 0}
                  canDown={i < pinnedItems.length - 1}
                />
              </li>
            ))}
          </ul>
        )}
        {pinnedItems.length === 0 && (
          <p className="ww-pin-empty">The pinboard is clear. Archived notes wait below.</p>
        )}
        {archivedItems.length > 0 && (
          <div className="ww-pin-archive">
            <Label>Archived on this desk (unpinned)</Label>
            <ul className="ww-pin-row ww-pin-row-archive">
              {archivedItems.map((a, i) => (
                <li key={a.id}>
                  <NotePaper
                    item={a} pinned={false} index={i}
                    onOpen={() => {
                      const run = getRun(a.run_id ?? '')
                      if (run) sys.selectRun(run.id, spaceForRun(run))
                    }}
                    onRestore={() => onRestore(a.id)}
                  />
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {/* Main desk grid: 7/5 */}
      <div className="ww-desk-grid ww-stagger">
        <Card
          title="Current work" rot="b" lift
          meta={<>{RUNS.length} sheets on the stack — the selected run sits on top</>}
        >
          <div className="ww-stack-controls">
            <input
              type="search" className="ww-search" value={query}
              aria-label="Search runs by id, label, or goal"
              placeholder="Search runs — id, label, goal…"
              onChange={(e) => setQuery(e.target.value)}
            />
            <div className="ww-chips" role="group" aria-label="Filter runs by status">
              {STATUS_FILTERS.map((f) => (
                <button
                  key={f.id} type="button"
                  className={cx('ww-chip', status === f.id && 'is-on')}
                  role="checkbox" aria-checked={status === f.id}
                  aria-label={`Filter: ${f.label.toLowerCase()} runs`}
                  onClick={() => { setStatus(f.id); sys.announce(`Runs filtered: ${f.label.toLowerCase()}`) }}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>
          {filtered.length > 0 ? (
            <ul className="ww-stack">
              {filtered.map((r, i) => <RunSheet key={r.id} runId={r.id} index={i} />)}
            </ul>
          ) : (
            <p className="ww-pin-empty">No sheets match — the stack is empty for this search.</p>
          )}
        </Card>

        <div className="ww-desk-side ww-stagger">
          <Card title="Workspaces" meta="Local-first paths, always" rot="a">
            <ul className="ww-ws-list">
              {WORKSPACES.map((w) => (
                <li key={w.path} className="ww-ws-row">
                  <div>
                    <p className="ww-ws-label">{w.label}</p>
                    <p className="ww-ws-path">{w.path}</p>
                  </div>
                  <div className="ww-ws-facts">
                    <p><span className="ww-num">{w.runs}</span> {w.runs === 1 ? 'run' : 'runs'}</p>
                    <p className={w.open_attention > 0 ? 'ww-tone-clay' : 'ww-tone-sage'}>
                      <Dot tone={w.open_attention > 0 ? 'clay' : 'sage'} />
                      <span className="ww-num">{w.open_attention}</span> attention
                    </p>
                    <p className="ww-ws-last">last {fmtDay(w.last_activity)}</p>
                  </div>
                </li>
              ))}
            </ul>
          </Card>

          <Card title="About this desk" rot="c" meta="Concept 10 · Møbel & Mål">
            <p className="ww-about-name">{PRODUCT.name} <span className="ww-about-ver">v{PRODUCT.version}</span></p>
            <p className="ww-about-full">{PRODUCT.full}</p>
            <Quote className="ww-about-tag">“{PRODUCT.tagline}”</Quote>
            <p className="ww-about-principle">{PRODUCT.principle}</p>
            <HonestyLine>{DESIGN_LAB.note}</HonestyLine>
          </Card>
        </div>
      </div>
    </div>
  )
}

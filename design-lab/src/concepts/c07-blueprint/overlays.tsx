// ─────────────────────────────────────────────────────────────────────────────
// Concept 07 · Blueprint Engineering World — overlay sheets
//
// The events ledger (bottom sheet), the diff sheet (typeset unified diff with
// deep links), the index of sheets, the legend, and the TEXT VIEW — the
// textual alternative to the canvas. The drawing is never the only path.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useRef, useState } from 'react'

import type { LedgerEvent, Run } from '../../data/types'
import { ATTENTION, RUNS } from '../../data/scenario'
import { eventClass, fmtClock, fmtDur, stateTone, verifyStateOf, type Sheet } from './layout'
import { nodeAria } from './graph'

const cx = (...xs: Array<string | false | undefined | null>) => xs.filter(Boolean).join(' ')

// ── Events ledger (bottom sheet) ─────────────────────────────────────────────

type LedgerFilter = 'ALL' | 'LIFECYCLE' | 'TOOL' | 'POLICY'
const FILTERS: LedgerFilter[] = ['ALL', 'LIFECYCLE', 'TOOL', 'POLICY']

export function EventsLedger({ run, onClose }: { run: Run; onClose: () => void }) {
  const [filter, setFilter] = useState<LedgerFilter>('ALL')
  const [sortKey, setSortKey] = useState<'seq' | 'time'>('seq')
  const [asc, setAsc] = useState(true)
  const [open, setOpen] = useState<Set<string>>(new Set())

  const rows = useMemo(() => {
    let list = run.events.filter((e) => filter === 'ALL' || eventClass(e.event_type) === filter)
    list = [...list].sort((a, b) => {
      const av = sortKey === 'seq' ? a.seq : Date.parse(a.recorded_at)
      const bv = sortKey === 'seq' ? b.seq : Date.parse(b.recorded_at)
      return asc ? av - bv : bv - av
    })
    return list
  }, [run, filter, sortKey, asc])

  const toggle = (id: string) => {
    setOpen((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <section className="bp-ledger" aria-label="Events ledger">
      <header className="bp-ledger-head">
        <div>
          <p className="bp-panel-kick">BOTTOM SHEET · LEDGER</p>
          <h3 className="bp-panel-title">EVENTS — {run.id} · {run.events.length} ROWS · HASH-CHAINED</h3>
        </div>
        <div className="bp-ledger-ctl">
          <div className="bp-seg" role="group" aria-label="Filter events">
            {FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                className={cx('bp-seg-btn', filter === f && 'is-on')}
                aria-pressed={filter === f}
                onClick={() => setFilter(f)}
              >
                {f}
              </button>
            ))}
          </div>
          <div className="bp-seg" role="group" aria-label="Sort events">
            <button
              type="button"
              className={cx('bp-seg-btn', sortKey === 'seq' && 'is-on')}
              onClick={() => setSortKey('seq')}
            >
              SEQ
            </button>
            <button
              type="button"
              className={cx('bp-seg-btn', sortKey === 'time' && 'is-on')}
              onClick={() => setSortKey('time')}
            >
              TIME
            </button>
            <button
              type="button"
              className="bp-seg-btn"
              onClick={() => setAsc((a) => !a)}
              aria-label={`Sort ${asc ? 'descending' : 'ascending'}`}
            >
              {asc ? '▲' : '▼'}
            </button>
          </div>
          <button type="button" className="bp-panel-close" onClick={onClose} aria-label="Close events ledger">
            ESC ✕
          </button>
        </div>
      </header>
      <div className="bp-ledger-rows">
        {rows.map((e) => (
          <LedgerRow key={e.event_id + e.seq} e={e} open={open.has(e.event_id)} onToggle={() => toggle(e.event_id)} />
        ))}
        {rows.length === 0 && <p className="bp-ledger-empty">No events under this filter.</p>}
      </div>
    </section>
  )
}

function LedgerRow({ e, open, onToggle }: { e: LedgerEvent; open: boolean; onToggle: () => void }) {
  const cls = eventClass(e.event_type)
  return (
    <div className={cx('bp-lrow', `bp-lrow--${cls.toLowerCase()}`, open && 'is-open')}>
      <button type="button" className="bp-lrow-main" onClick={onToggle} aria-expanded={open}>
        <span className="bp-lrow-seq">{String(e.seq).padStart(2, '0')}</span>
        <span className="bp-lrow-time">{fmtClock(e.recorded_at)}</span>
        <span className={cx('bp-lrow-class', `is-${cls.toLowerCase()}`)}>{cls}</span>
        <span className="bp-lrow-type">{e.event_type}</span>
        <span className="bp-lrow-sum">{e.summary}</span>
        <span className="bp-lrow-caret" aria-hidden="true">{open ? '▾' : '▸'}</span>
      </button>
      {open && (
        <div className="bp-lrow-detail">
          {e.detail && <p className="bp-lrow-note">{e.detail}</p>}
          <dl className="bp-lrow-dl">
            <div><dt>event_id</dt><dd>{e.event_id}</dd></div>
            <div><dt>correlation</dt><dd>{e.correlation_id}</dd></div>
            {e.agent_role && <div><dt>agent</dt><dd>{e.agent_role}</dd></div>}
            {e.phase_after && <div><dt>phase after</dt><dd>{e.phase_after}</dd></div>}
            <div><dt>prev_hash</dt><dd>{e.prev_hash.slice(0, 16)}…</dd></div>
            <div><dt>event_hash</dt><dd>{e.event_hash.slice(0, 16)}…</dd></div>
          </dl>
          {e.payload && (
            <div className="bp-lrow-payload">
              {Object.entries(e.payload).map(([k, v]) => (
                <span key={k} className="bp-lrow-pl">
                  <b>{k}</b> {String(v)}
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── The diff sheet (typeset unified diff) ────────────────────────────────────

type DiffLineKind = 'meta' | 'old' | 'new' | 'hunk' | 'add' | 'del' | 'ctx'
interface DiffFileBlock {
  path: string
  lines: { kind: DiffLineKind; text: string }[]
  hunks: { header: string; adds: number; dels: number; lineIndex: number }[]
  additions: number
  deletions: number
}

export function parseDiff(diff: string): DiffFileBlock[] {
  const files: DiffFileBlock[] = []
  let cur: DiffFileBlock | null = null
  let hunk: DiffFileBlock['hunks'][number] | null = null
  for (const raw of diff.split('\n')) {
    if (raw.startsWith('diff --git ')) {
      const m = raw.match(/^diff --git a\/(.+) b\/(.+)$/)
      cur = { path: m?.[1] ?? raw, lines: [], hunks: [], additions: 0, deletions: 0 }
      files.push(cur)
      cur.lines.push({ kind: 'meta', text: raw })
      hunk = null
      continue
    }
    if (!cur) continue
    if (raw.startsWith('@@')) {
      hunk = { header: raw, adds: 0, dels: 0, lineIndex: cur.lines.length }
      cur.hunks.push(hunk)
      cur.lines.push({ kind: 'hunk', text: raw })
    } else if (raw.startsWith('+++') || raw.startsWith('---')) {
      cur.lines.push({ kind: raw.startsWith('+++') ? 'new' : 'old', text: raw })
    } else if (raw.startsWith('+')) {
      cur.additions++
      if (hunk) hunk.adds++
      cur.lines.push({ kind: 'add', text: raw })
    } else if (raw.startsWith('-')) {
      cur.deletions++
      if (hunk) hunk.dels++
      cur.lines.push({ kind: 'del', text: raw })
    } else if (raw.startsWith('index ')) {
      cur.lines.push({ kind: 'meta', text: raw })
    } else {
      cur.lines.push({ kind: 'ctx', text: raw })
    }
  }
  return files
}

export function DiffSheet({ run, focusPath, onClose }: { run: Run; focusPath: string | null; onClose: () => void }) {
  const files = useMemo(() => parseDiff(run.workspace.diff), [run])
  const bodyRef = useRef<HTMLDivElement>(null)
  const fileRefs = useRef<Record<string, HTMLDivElement | null>>({})

  useEffect(() => {
    if (!focusPath) return
    const el = fileRefs.current[focusPath]
    if (el && bodyRef.current) {
      const top = el.offsetTop - 12
      bodyRef.current.scrollTo({ top, behavior: 'smooth' })
    }
  }, [focusPath, files])

  return (
    <div className="bp-diffwrap" role="dialog" aria-label="Diff sheet" onClick={onClose}>
      <section
        className="bp-diff"
        onClick={(e) => e.stopPropagation()}
        aria-label={`Unified diff — ${run.id}`}
      >
        <header className="bp-diff-head">
          <div>
            <p className="bp-panel-kick">DETAIL SHEET · EVIDENCE</p>
            <h3 className="bp-panel-title">UNIFIED DIFF — {run.id}</h3>
            <p className="bp-panel-sub">
              {files.length} files · {run.workspace.files.reduce((a, f) => a + f.additions, 0)} additions ·{' '}
              {run.workspace.files.reduce((a, f) => a + f.deletions, 0)} deletions · worktree{' '}
              {run.workspace.git.dirty ? 'DIRTY' : 'clean'} · head unchanged
            </p>
          </div>
          <button type="button" className="bp-panel-close" onClick={onClose} aria-label="Close diff sheet">
            ESC ✕
          </button>
        </header>
        <div className="bp-diff-nav">
          {run.workspace.files.map((f) => (
            <button
              key={f.path}
              type="button"
              className={cx('bp-diff-navbtn', f.path === focusPath && 'is-on')}
              onClick={() => {
                const el = fileRefs.current[f.path]
                if (el && bodyRef.current) bodyRef.current.scrollTo({ top: el.offsetTop - 12, behavior: 'smooth' })
              }}
            >
              {f.path}
            </button>
          ))}
        </div>
        <div className="bp-diff-body" ref={bodyRef}>
          {files.map((f) => (
            <div key={f.path} ref={(el) => { fileRefs.current[f.path] = el }} className="bp-diff-file">
              <header className="bp-diff-filehead">
                <span className="bp-diff-path">{f.path}</span>
                <span className="bp-diff-dims">
                  <span className="is-ok">+{f.additions}</span> <span className="is-deny">−{f.deletions}</span>
                  <span className="bp-diff-dim">│ hunk dims below</span>
                </span>
              </header>
              <pre className="bp-diff-pre">
                {f.lines.map((ln, i) => {
                  const hunkStart = f.hunks.find((h) => h.lineIndex === i)
                  return (
                    <span key={i}>
                      {hunkStart && (
                        <span className="bp-hunk-dim">
                          <span className="bp-hunk-bracket" aria-hidden="true">┌─</span>
                          {` ${hunkStart.header} `}
                          <span className="bp-hunk-bracket" aria-hidden="true">──┤</span>
                          {` [+${hunkStart.adds} −${hunkStart.dels}] `}
                          <span className="bp-hunk-bracket" aria-hidden="true">├──</span>
                        </span>
                      )}
                      <span className={cx('bp-dl', `bp-dl--${ln.kind}`)}>{ln.text || ' '}</span>
                    </span>
                  )
                })}
              </pre>
            </div>
          ))}
          {files.length === 0 && <p className="bp-ledger-empty">No diff — the lineage was blocked before any mutation.</p>}
        </div>
      </section>
    </div>
  )
}

// ── Index of sheets ──────────────────────────────────────────────────────────

export function IndexPanel({
  currentRunId,
  onPick,
  onClose,
}: {
  currentRunId: string
  onPick: (runId: string) => void
  onClose: () => void
}) {
  return (
    <section className="bp-panel bp-panel--index" aria-label="Index of sheets">
      <header className="bp-panel-head">
        <div>
          <p className="bp-panel-kick">DRAWING SET</p>
          <h3 className="bp-panel-title">INDEX OF SHEETS</h3>
        </div>
        <button type="button" className="bp-panel-close" onClick={onClose} aria-label="Close index">
          ESC ✕
        </button>
      </header>
      <div className="bp-index-list">
        {RUNS.map((r, i) => {
          const state = verifyStateOf(r)
          const attention = ATTENTION.filter((a) => a.run_id === r.id).length
          return (
            <button
              key={r.id}
              type="button"
              className={cx('bp-index-row', r.id === currentRunId && 'is-current')}
              aria-current={r.id === currentRunId ? 'true' : undefined}
              onClick={() => onPick(r.id)}
            >
              <span className="bp-index-n">SHEET {i + 1}</span>
              <span className="bp-index-id">{r.id}</span>
              <span className="bp-index-label">{r.label}</span>
              <span className={cx('bp-index-status', `is-${stateTone(state)}`)}>{r.status}</span>
              <span className={cx('bp-index-verify', `is-${stateTone(state)}`)}>{state ?? '—'}</span>
              <span className={cx('bp-index-att', attention > 0 && 'is-warn')}>
                {attention > 0 ? `${attention} ATTN` : '—'}
              </span>
            </button>
          )
        })}
      </div>
      <p className="bp-panel-note">
        Five runs, five drawings. ATTENTION flags are pinned on the sheet whose run raised them.
      </p>
    </section>
  )
}

// ── Legend ───────────────────────────────────────────────────────────────────

const LEGEND_ITEMS: { draw: React.ReactNode; label: string; desc: string }[] = [
  {
    label: 'MANDATE',
    desc: 'title-block node — who asked, on what basis',
    draw: <rect x={0} y={2} width={30} height={16} rx={1} className="bp-lg-fill" />,
  },
  {
    label: 'POLICY GATE',
    desc: 'valve — deterministic decisions, no model',
    draw: <polygon points="8,1 15,8 8,15 1,8" className="bp-lg-fill" />,
  },
  {
    label: 'STAGE',
    desc: 'rounded phase node — event count badge',
    draw: <rect x={0} y={2} width={30} height={13} rx={6} className="bp-lg-fill" />,
  },
  {
    label: 'TOOL CALL',
    desc: 'small square — Mediated (T2) inside the boundary',
    draw: <rect x={4} y={2} width={14} height={14} rx={2} className="bp-lg-fill" />,
  },
  {
    label: 'OBSERVE SWEEP',
    desc: 'wide node outside the boundary — Observed (T1)',
    draw: <rect x={0} y={3} width={30} height={11} rx={2} className="bp-lg-line" />,
  },
  {
    label: 'EVIDENCE',
    desc: 'double-ruled node — DIFF / TESTS / BUNDLE',
    draw: (
      <g>
        <rect x={0} y={2} width={30} height={14} rx={1} className="bp-lg-line" />
        <rect x={2.5} y={4.5} width={25} height={9} rx={1} className="bp-lg-inner" />
      </g>
    ),
  },
  {
    label: 'VERIFICATION',
    desc: 'hexagonal seal — state stamped inside',
    draw: <polygon points="4,1 12,1 16,8 12,15 4,15 0,8" className="bp-lg-fill" />,
  },
  {
    label: 'DENIED / CRASH',
    desc: 'redline terminals — jagged crash symbol',
    draw: <polygon points="1,4 8,1 15,5 12,9 15,14 3,12 6,8" className="bp-lg-deny" />,
  },
  {
    label: 'CHECKPOINT / UNKNOWN',
    desc: 'amber diamonds and stamps — warnings',
    draw: <polygon points="8,1 15,8 8,15 1,8" className="bp-lg-warn" />,
  },
  {
    label: 'CAUSAL EDGE',
    desc: 'white 1.5px with arrowhead — pulse = signal',
    draw: <line x1={0} y1={8} x2={30} y2={8} className="bp-lg-edge" />,
  },
  {
    label: 'ACTIVE TRACE',
    desc: '3px bright line — the direct cause you follow',
    draw: <line x1={0} y1={8} x2={30} y2={8} className="bp-lg-edge is-on" />,
  },
  {
    label: 'REDLINE / AMBER',
    desc: 'denials · deletions · crash paths / unknowns',
    draw: (
      <g>
        <line x1={0} y1={4} x2={30} y2={4} className="bp-lg-edge is-deny" />
        <line x1={0} y1={12} x2={30} y2={12} className="bp-lg-edge is-warn" />
      </g>
    ),
  },
  {
    label: 'BOUNDARY',
    desc: 'dashed enclosure — what it contains is inside it',
    draw: <rect x={0} y={1} width={30} height={15} rx={4} className="bp-lg-bound" />,
  },
  {
    label: 'HANDWRITING',
    desc: 'Caveat margin notes — the reviewer\u2019s voice',
    draw: <text x={0} y={12} className="bp-lg-hand">note!</text>,
  },
]

export function LegendPanel({ onClose }: { onClose: () => void }) {
  return (
    <section className="bp-panel bp-panel--legend" aria-label="Legend">
      <header className="bp-panel-head">
        <div>
          <p className="bp-panel-kick">READING THE DRAWING</p>
          <h3 className="bp-panel-title">LEGEND</h3>
        </div>
        <button type="button" className="bp-panel-close" onClick={onClose} aria-label="Close legend">
          ESC ✕
        </button>
      </header>
      <div className="bp-legend-grid">
        {LEGEND_ITEMS.map((it) => (
          <div key={it.label} className="bp-legend-item">
            <svg width={32} height={17} viewBox="0 0 32 17" aria-hidden="true" className="bp-legend-glyph">
              {it.draw}
            </svg>
            <div>
              <p className="bp-legend-label">{it.label}</p>
              <p className="bp-legend-desc">{it.desc}</p>
            </div>
          </div>
        ))}
      </div>
      <p className="bp-panel-note">
        Two inks: white linework plus one accent per semantic state. Green is spent sparingly — VERIFIED only.
      </p>
    </section>
  )
}

// ── TEXT VIEW — the drawing as an outline ────────────────────────────────────

export function TextView({
  run,
  sheet,
  onClose,
  onSelectNode,
}: {
  run: Run
  sheet: Sheet
  onClose: () => void
  onSelectNode: (id: string) => void
}) {
  const outs = useMemo(() => {
    const byId = new Map(sheet.nodes.map((n) => [n.id, n]))
    return sheet.nodes.map((n) => ({
      node: n,
      aria: nodeAria(n, run),
      outs: sheet.edges.filter((e) => e.from === n.id).map((e) => byId.get(e.to)),
    }))
  }, [sheet, run])

  return (
    <section className="bp-panel bp-panel--text" aria-label="Text view — graph outline">
      <header className="bp-panel-head">
        <div>
          <p className="bp-panel-kick">TEXTUAL ALTERNATIVE</p>
          <h3 className="bp-panel-title">TEXT VIEW — GRAPH OUTLINE</h3>
        </div>
        <button type="button" className="bp-panel-close" onClick={onClose} aria-label="Close text view">
          ESC ✕
        </button>
      </header>
      <div className="bp-text-body">
        <p className="bp-text-line is-head">
          SHEET {run.id} — {run.label}
        </p>
        <p className="bp-text-line">
          status {run.status} · verification {verifyStateOf(run) ?? '— no bundle'} · {run.events.length} ledger events ·{' '}
          {fmtDur(run.duration_ms)}
        </p>
        <p className="bp-text-line">{run.summary}</p>
        <p className="bp-text-line is-dim">{run.caveat}</p>
        <h4 className="bp-text-h">NODES &amp; CONNECTIONS ({sheet.nodes.length})</h4>
        <ul className="bp-text-list">
          {outs.map(({ node, aria, outs: edges }) => (
            <li key={node.id} className="bp-text-item">
              <button type="button" className="bp-text-node" onClick={() => onSelectNode(node.id)}>
                [{node.kind.toUpperCase()}] {node.label}
              </button>
              <span className="bp-text-aria">{aria}</span>
              {edges.length > 0 && (
                <ul className="bp-text-outs">
                  {edges.map((t) =>
                    t ? (
                      <li key={t.id} className="bp-text-out">
                        → [{t.kind.toUpperCase()}] {t.label}
                      </li>
                    ) : null,
                  )}
                </ul>
              )}
            </li>
          ))}
        </ul>
        <h4 className="bp-text-h">ANNOTATIONS</h4>
        <ul className="bp-text-list">
          {sheet.annotations.map((a) => (
            <li key={a.id} className="bp-text-out">
              “{a.text}”
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}
// ─────────────────────────────────────────────────────────────────────────────
// Concept 20 · Area 2 — BATTLE LOG (executions)
// The selected run's execution as a classic scrolling battle log: tool calls
// with tier tags, policy events as battle events ("A WILD PROPOSAL APPEARED"
// → "THE RULE TABLE SAID NO" → exact rule text), phases as a world stage rail,
// sandbox as the arena spec. Search + tier filters over every line.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import { RUNS, getRun } from '../../data/scenario'
import type { PolicyDecisionRecord, Run, ToolCall } from '../../data/types'
import {
  HashChip,
  PixelAlert,
  Scroll,
  TierTag,
  Typewriter,
  fmtClock,
  fmtDur,
  fmtTime,
  levelOf,
  questStateOf,
  usePc,
} from './ui'

type BattleLine =
  | { kind: 'tool'; at: string; tc: ToolCall }
  | { kind: 'policy'; at: string; pd: PolicyDecisionRecord }

type LineFilter = 'all' | 'T2' | 'T1' | 'policy' | 'denied'

const FILTERS: { id: LineFilter; label: string }[] = [
  { id: 'all', label: 'ALL' },
  { id: 'T2', label: 'T2' },
  { id: 'T1', label: 'T1' },
  { id: 'policy', label: 'POLICY' },
  { id: 'denied', label: 'DENIED' },
]

const TOOL_WORD: Record<string, string> = {
  read_file: 'READ_FILE',
  write_file: 'WRITE_FILE',
  edit: 'EDIT',
  bash: 'BASH',
  observe: 'OBSERVE_SWEEP',
}

function linesOf(run: Run): BattleLine[] {
  const lines: BattleLine[] = [
    ...run.toolCalls.map((tc) => ({ kind: 'tool' as const, at: tc.at, tc })),
    ...run.policy.map((pd) => ({ kind: 'policy' as const, at: pd.at, pd })),
  ]
  return lines.sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0))
}

function lineMatches(line: BattleLine, filter: LineFilter, q: string): boolean {
  const hay =
    line.kind === 'tool'
      ? `${line.tc.tool} ${line.tc.label} ${line.tc.argv_or_target} ${line.tc.summary} ${line.tc.tier} ${line.tc.mediation} ${line.tc.outcome}`
      : `${line.pd.permission} ${line.pd.decision} ${line.pd.reason} ${line.pd.proposed} ${line.pd.risk_score}`
  if (q && !hay.toLowerCase().includes(q)) return false
  switch (filter) {
    case 'T2':
      return line.kind === 'tool' && line.tc.tier === 'T2'
    case 'T1':
      return line.kind === 'tool' && line.tc.tier === 'T1'
    case 'policy':
      return line.kind === 'policy'
    case 'denied':
      return (
        (line.kind === 'policy' && line.pd.decision === 'STATUS_BLOCKED') ||
        (line.kind === 'tool' && line.tc.outcome === 'deny')
      )
    default:
      return true
  }
}

function ToolLine({
  tc,
  open,
  onToggle,
}: {
  tc: ToolCall
  open: boolean
  onToggle: () => void
}) {
  const agent = tc.tool === 'observe' ? 'observer' : 'coder'
  const word = TOOL_WORD[tc.tool] ?? tc.tool.toUpperCase()
  return (
    <div className={`pc-bline ${tc.tier === 'T1' ? 'pc-bline--tool-t1' : 'pc-bline--tool'}`}>
      <button
        type="button"
        className="pc-bline-head"
        aria-expanded={open}
        onClick={onToggle}
      >
        <span className="pc-bline-caret" aria-hidden="true">
          {open ? '▾' : '▸'}
        </span>
        <span className="pc-bline-text">
          &gt; {agent} used {word} on {tc.argv_or_target}
          {tc.outcome === 'deny' ? ' — DENIED before execution, the effect never happened' : ''}
          {tc.outcome === 'ask' ? ' — interrupted, no completion row' : ''}
        </span>
        <span className="pc-bline-meta">
          <TierTag kind={tc.tier === 'T2' ? 'T2' : 'T1'} />
          {tc.duration_ms != null && (
            <span className="pc-data pc-faint-t">{fmtDur(tc.duration_ms)}</span>
          )}
          <span className="pc-data pc-faint-t">{fmtClock(tc.at)}</span>
        </span>
      </button>
      {open && (
        <div className="pc-bline-detail">
          <p className="pc-data pc-dim-t">{tc.summary}</p>
          <p className="pc-data pc-faint-t">
            {tc.id} · recorded {fmtTime(tc.at)} · tier {tc.tier} · mediation{' '}
            {tc.mediation} · outcome {tc.outcome}
          </p>
          {(tc.pre_sha256 || tc.post_sha256) && (
            <p className="pc-runmeta">
              {tc.pre_sha256 && (
                <>
                  <span className="pc-data pc-faint-t">pre</span>
                  <HashChip hash={tc.pre_sha256} label={`${tc.id} pre-execution digest`} />
                </>
              )}
              {tc.post_sha256 && (
                <>
                  <span className="pc-data pc-faint-t">post</span>
                  <HashChip hash={tc.post_sha256} label={`${tc.id} post-execution digest`} />
                </>
              )}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function PolicyLine({
  pd,
  open,
  onToggle,
}: {
  pd: PolicyDecisionRecord
  open: boolean
  onToggle: () => void
}) {
  const denied = pd.decision === 'STATUS_BLOCKED'
  return (
    <div
      className={`pc-bline ${denied ? 'pc-bline--policy-denied' : 'pc-bline--policy'}`}
    >
      <button
        type="button"
        className="pc-bline-head"
        aria-expanded={open}
        onClick={onToggle}
      >
        <span className="pc-bline-caret" aria-hidden="true">
          {open ? '▾' : '▸'}
        </span>
        <span className="pc-bline-text">
          {denied ? (
            <>
              A WILD PROPOSAL APPEARED — <span className="pc-gold-t">{pd.proposed}</span>
            </>
          ) : (
            <>
              Rule table cleared the plan — <span className="pc-green-t">{pd.proposed}</span>
            </>
          )}
        </span>
        <span className="pc-bline-meta">
          {denied ? (
            <span className="pc-plate pc-plate--refused">THE RULE TABLE SAID NO</span>
          ) : (
            <span className="pc-plate pc-plate--cleared">RULE TABLE: APPROVED</span>
          )}
          <span className="pc-data pc-faint-t">risk {pd.risk_score.toFixed(2)}</span>
          <span className="pc-data pc-faint-t">{fmtClock(pd.at)}</span>
        </span>
      </button>
      {open && (
        <div className="pc-bline-detail">
          {denied && (
            <p className="pc-battlefanfare pc-battlefanfare--no">THE RULE TABLE SAID NO!</p>
          )}
          <blockquote className={`pc-quote ${denied ? '' : 'pc-quote--ok'}`}>
            {pd.reason}
          </blockquote>
          <p className="pc-data pc-faint-t">
            {pd.permission} · risk {pd.risk_score.toFixed(2)} — journaled before decision
            — no model consulted{pd.requires_human_gate ? ' · human gate required' : ''}
            . A model can be argued into yes; this table cannot.
          </p>
        </div>
      )}
    </div>
  )
}

export function BattleLogChapter({
  runId,
  onSelectRun,
}: {
  runId: string
  onSelectRun: (id: string) => void
}) {
  const { openRun } = usePc()
  const run = getRun(runId) ?? RUNS[0]
  const [filter, setFilter] = useState<LineFilter>('all')
  const [q, setQ] = useState('')
  const [openIds, setOpenIds] = useState<Set<string>>(new Set())

  const lines = useMemo(() => linesOf(run), [run])
  const shown = lines.filter((l) => lineMatches(l, filter, q.trim().toLowerCase()))
  const deniedCount = lines.filter(
    (l) =>
      (l.kind === 'policy' && l.pd.decision === 'STATUS_BLOCKED') ||
      (l.kind === 'tool' && l.tc.outcome === 'deny'),
  ).length

  const toggle = (id: string) =>
    setOpenIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  // Stage rail: phases in order, terminal tile last, bad states flagged.
  const seen = new Set<string>()
  const stages = run.phases.filter((p) => {
    if (seen.has(p.phase)) return false
    seen.add(p.phase)
    return true
  })
  const terminal = run.phases[run.phases.length - 1]?.phase
  const badPhase = (p: string) => p === 'FAILED' || p === 'BLOCKED' || p === 'ROLLED_BACK'

  return (
    <section className="pc-chapter" aria-label="Battle log — executions">
      <header className="pc-chapterhead">
        <p className="pc-kicker">
          <b>AREA 02</b> · EXECUTIONS — TOOL CALLS AS BATTLE EVENTS
        </p>
        <h1 className="pc-h1">BATTLE LOG</h1>
      </header>

      {/* Level chips — the run selector */}
      <div className="pc-searchrow" role="group" aria-label="Level select — choose a run">
        {RUNS.map((r) => (
          <button
            key={r.id}
            type="button"
            className="pc-chip"
            aria-pressed={r.id === run.id}
            onClick={() => {
              onSelectRun(r.id)
              setOpenIds(new Set())
            }}
            title={`${r.id} — ${r.label}`}
          >
            {levelOf(r.id)} {r.id}
          </button>
        ))}
      </div>

      <div className="pc-dlg">
        <p className="pc-dlg-title">▸ MISSION — LV {levelOf(run.id)} · {run.id}</p>
        <Typewriter key={run.id} text={run.summary} />
        <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
          Mandate {run.mandate.id} · harness {run.task.harness} {run.task.harness_version}{' '}
          · modality {run.task.modality}. {run.caveat}
        </p>
      </div>

      {/* Stage rail — phases as world 1-x stages */}
      <div className="pc-panel">
        <div className="pc-panel-head">
          <h2 className="pc-h2">STAGE RAIL</h2>
          <p className="pc-kicker">
            {stages.length} STAGES · TERMINAL {terminal ?? '—'}
          </p>
        </div>
        <Scroll label="Phase stage rail" className="pc-stagerail">
          {stages.map((p, i) => (
            <div key={p.phase} style={{ display: 'flex', gap: 8, alignItems: 'stretch', flex: 'none' }}>
              <div
                className={`pc-stage pc-stage--reached${p.phase === terminal ? ' pc-stage--terminal' : ''}${
                  badPhase(p.phase) ? ' pc-stage--bad' : ''
                }`}
                title={p.note ?? fmtTime(p.at)}
              >
                <p className="pc-stage-name">{p.phase}</p>
                <p className="pc-stage-at">{fmtClock(p.at)}</p>
                {p.note && <p className="pc-stage-at" style={{ color: 'var(--pc-gold)' }}>{p.note}</p>}
              </div>
              {i < stages.length - 1 && (
                <span className="pc-stage-arrow" aria-hidden="true">
                  ▶
                </span>
              )}
            </div>
          ))}
        </Scroll>
      </div>

      <div className="pc-grid2">
        {/* Arena — the sandbox spec */}
        <div className="pc-panel">
          <div className="pc-panel-head">
            <h2 className="pc-h2">ARENA (SANDBOX)</h2>
            <p className="pc-kicker">{run.sandbox.isolation}</p>
          </div>
          <ul className="pc-party">
            <li className="pc-member">
              <p className="pc-member-desc">
                backend <span className="pc-gold-t">{run.sandbox.backend}</span> ·
                isolation <span className="pc-gold-t">{run.sandbox.isolation}</span> ·{' '}
                {run.sandbox.memory_mb} MB · {run.sandbox.cpu_cores} cores · timeout{' '}
                {run.sandbox.timeout_seconds}s
              </p>
            </li>
            <li className="pc-member">
              <p className="pc-member-desc">
                network <span className="pc-gold-t">{String(run.sandbox.network)}</span> ·
                jail <span className="pc-gold-t">{run.sandbox.workspace_jail}</span>
              </p>
            </li>
          </ul>
          <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
            Every effect crosses a PAA-controlled boundary (T2) or is discovered from
            outside the harness (T1).
          </p>
        </div>

        {/* Search + filters */}
        <div className="pc-panel">
          <div className="pc-panel-head">
            <h2 className="pc-h2">SEARCH THE LOG</h2>
            <p className="pc-kicker">
              {shown.length}/{lines.length} LINES{deniedCount > 0 ? ` · ${deniedCount} DENIED` : ''}
            </p>
          </div>
          <div className="pc-searchrow">
            <input
              type="search"
              className="pc-search"
              placeholder="Search tools, targets, rules…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              aria-label="Search the battle log"
            />
          </div>
          <div className="pc-searchrow" style={{ marginTop: 8 }} role="group" aria-label="Filter battle log lines">
            {FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                className="pc-chip"
                aria-pressed={filter === f.id}
                onClick={() => setFilter(f.id)}
              >
                {f.label}
              </button>
            ))}
          </div>
          <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
            Tier tags are exact: Mediated (T2), Observed (T1), Asserted.
          </p>
        </div>
      </div>

      {/* The battle log itself */}
      <Scroll label={`Battle log — ${run.id}`} className="pc-battlelog">
        {shown.length === 0 && (
          <p className="pc-empty">No lines match this filter — the log never invents rows.</p>
        )}
        {shown.map((l) =>
          l.kind === 'tool' ? (
            <ToolLine
              key={l.tc.id}
              tc={l.tc}
              open={openIds.has(l.tc.id)}
              onToggle={() => toggle(l.tc.id)}
            />
          ) : (
            <PolicyLine
              key={l.pd.id}
              pd={l.pd}
              open={openIds.has(l.pd.id)}
              onToggle={() => toggle(l.pd.id)}
            />
          ),
        )}
      </Scroll>

      <div className="pc-runmeta">
        <button
          type="button"
          className="pc-btn"
          onClick={() => openRun(run.id, 'inventory')}
        >
          OPEN INVENTORY (EVIDENCE)
        </button>
        {questStateOf(run) === 'refused' && (
          <span className="pc-runmeta" style={{ color: 'var(--pc-paper)' }}>
            <PixelAlert size={12} />
            <span className="pc-data">
              Denials quote the exact rule text — expand the denied lines above.
            </span>
          </span>
        )}
      </div>
    </section>
  )
}

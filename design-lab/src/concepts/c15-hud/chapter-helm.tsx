// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Station 01 — HELM (executions)
// The flight deck: flight log (tool calls with tiers), phase rail, containment
// field (sandbox spec). The situation table itself lives in the table column.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import type { Run, TaskPhase } from '../../data/types'
import {
  ClipButton,
  Fact,
  Panel,
  Scroll,
  TierChip,
  fmtClock,
  fmtDur,
  fmtInt,
  fmtTime,
  useBridge,
} from './ui'

const TERMINAL_AMBER: TaskPhase[] = ['BLOCKED', 'FAILED', 'ABANDONED']

export function HelmStation({ run }: { run: Run }) {
  return (
    <>
      <header className="hb-station-head">
        <p className="hb-station-kicker">Station 01 · Executions</p>
        <h1 className="hb-h1">Helm — flight deck</h1>
        <p className="hb-station-lead">
          The flight record of the targeted lineage. Every tool call crossed the record
          proxy or was observed from outside it — tiers are stamped on every row, never
          inferred.
        </p>
      </header>

      <FlightLog run={run} />
      <PhaseRail run={run} />
      <ContainmentField run={run} />
    </>
  )
}

// ── Flight log — tool calls with an honest scan/filter ──────────────────────

type TierFilter = 'all' | 'T2' | 'T1'

function FlightLog({ run }: { run: Run }) {
  const { announce } = useBridge()
  const [query, setQuery] = useState('')
  const [tier, setTier] = useState<TierFilter>('all')

  const calls = useMemo(() => {
    const q = query.trim().toLowerCase()
    return run.toolCalls.filter((c) => {
      const matchesTier = tier === 'all' || c.tier === tier
      const matchesQuery =
        q === '' ||
        `${c.tool} ${c.argv_or_target} ${c.summary} ${c.label}`.toLowerCase().includes(q)
      return matchesTier && matchesQuery
    })
  }, [run, query, tier])

  const announceCount = (n: number) =>
    announce(`Flight log filtered — ${n} of ${run.toolCalls.length} tool calls shown`)

  return (
    <Panel
      title="Flight log"
      kicker="Tool calls · tiers stamped per row"
      right={`${calls.length}/${run.toolCalls.length} ROWS`}
    >
      <div className="hb-log-tools">
        <div className="hb-search">
          <label className="hb-search-label" htmlFor="hb-flight-scan">
            Scan
          </label>
          <input
            id="hb-flight-scan"
            type="search"
            value={query}
            placeholder="tool / target / note"
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        {(['all', 'T2', 'T1'] as TierFilter[]).map((t) => (
          <button
            key={t}
            type="button"
            className={`hb-filter${tier === t ? ' is-on' : ''}`}
            aria-pressed={tier === t}
            onClick={() => {
              setTier(t)
              const n = run.toolCalls.filter(
                (c) => (t === 'all' || c.tier === t) &&
                  (query.trim() === '' ||
                    `${c.tool} ${c.argv_or_target} ${c.summary}`.toLowerCase().includes(query.trim().toLowerCase())),
              ).length
              announceCount(n)
            }}
          >
            {t === 'all' ? 'All tiers' : t === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
          </button>
        ))}
        <ClipButton
          onClick={() => {
            setQuery('')
            setTier('all')
            announceCount(run.toolCalls.length)
          }}
        >
          Reset
        </ClipButton>
      </div>

      {calls.length === 0 ? (
        <p className="hb-empty">No tool calls match the scan — the log itself is never edited.</p>
      ) : (
        <Scroll label={`Flight log — tool calls for ${run.id}, horizontally scrollable`}>
          <table className="hb-datatable hb-datatable--wide">
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Tool</th>
                <th scope="col">Target · argv — summary</th>
                <th scope="col">Tier</th>
                <th scope="col">Duration</th>
                <th scope="col">Outcome</th>
              </tr>
            </thead>
            <tbody>
              {calls.map((c) => (
                <tr key={c.id}>
                  <td className="hb-mono-c hb-nowrap">{fmtClock(c.at)}</td>
                  <td className="hb-mono-c hb-nowrap hb-ion-c">{c.tool}</td>
                  <td className="hb-mono-c">
                    {c.argv_or_target}
                    <span className="hb-cell-sub">{c.summary}</span>
                  </td>
                  <td className="hb-nowrap">
                    <TierChip tier={c.tier} />
                  </td>
                  <td className="hb-mono-c hb-nowrap">{c.duration_ms != null ? fmtDur(c.duration_ms) : '—'}</td>
                  <td className="hb-nowrap">
                    <span
                      className={`hb-word ${
                        c.outcome === 'deny'
                          ? 'hb-word--amber'
                          : c.outcome === 'allow'
                            ? 'hb-word--ion'
                            : 'hb-word--dim'
                      }`}
                    >
                      {c.outcome}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      )}
      {run.toolCalls.length === 0 && (
        <p className="hb-empty">This lineage recorded no tool calls.</p>
      )}
    </Panel>
  )
}

// ── Phase rail — segmented lifecycle with timestamps ────────────────────────

function PhaseRail({ run }: { run: Run }) {
  const terminal = run.phases.length > 0 ? run.phases[run.phases.length - 1] : undefined
  return (
    <Panel
      title="Phase rail"
      kicker="Lifecycle · timestamps from the ledger"
      right={`${run.phases.length} SEGMENTS`}
    >
      <ol className="hb-phase" aria-label={`Phases of ${run.id}`}>
        {run.phases.map((p, i) => {
          const isTerminal = terminal != null && i === run.phases.length - 1 && p.phase === terminal.phase
          const amber = TERMINAL_AMBER.includes(p.phase)
          return (
            <li
              key={`${p.phase}-${p.at}-${i}`}
              className={`hb-phase-seg${isTerminal ? ' is-terminal' : ''}${amber ? ' is-amber' : ''}`}
            >
              <span className="hb-phase-name" aria-label={p.phase} title={p.phase}>
                {/* zero-width spaces after underscores: phase names wrap at word
                    boundaries (POLICY_/REVIEW) instead of fragmenting mid-word */}
                {p.phase.replace(/_/g, '_\u200B')}
              </span>
              <span className="hb-phase-at">{fmtClock(p.at)}</span>
              {p.note != null && <span className="hb-phase-note">{p.note}</span>}
            </li>
          )
        })}
      </ol>
    </Panel>
  )
}

// ── Containment field — sandbox spec + flight plan ──────────────────────────

function ContainmentField({ run }: { run: Run }) {
  const s = run.sandbox
  return (
    <Panel
      title="Containment field"
      kicker="Sandbox specification · read-only"
      right={`${s.backend.toUpperCase()}/${s.isolation}`}
    >
      <dl className="hb-facts">
        <Fact k="Backend · isolation" tone="ion">{s.backend} / {s.isolation}</Fact>
        <Fact k="Network" tone="amber">DENIED — egress refused</Fact>
        <Fact k="Filesystem">WORKSPACE-ONLY · {s.workspace_jail}</Fact>
        <Fact k="Memory">{fmtInt(s.memory_mb)} MiB</Fact>
        <Fact k="CPU">{s.cpu_cores} core{s.cpu_cores === 1 ? '' : 's'}</Fact>
        <Fact k="Timeout">{fmtInt(s.timeout_seconds)} s</Fact>
      </dl>

      <h3 className="hb-h3" style={{ marginTop: 18 }}>Flight plan</h3>
      <dl className="hb-facts">
        <Fact k="Goal">{run.task.goal}</Fact>
        <Fact k="Harness">{run.task.harness} · {run.task.harness_version}</Fact>
        <Fact k="Modality">{run.task.modality}</Fact>
        <Fact k="Started">{fmtTime(run.started_at)}</Fact>
        <Fact k="Ended">{run.ended_at ? fmtTime(run.ended_at) : '— no end recorded'}</Fact>
        <Fact k="Duration">{fmtDur(run.duration_ms)}</Fact>
      </dl>
    </Panel>
  )
}

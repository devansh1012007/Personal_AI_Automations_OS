// ─────────────────────────────────────────────────────────────────────────────
// Chapter 01 · Overview — the ruled run index, attention, workspaces
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useRef, useState } from 'react'
import type { Run, RunScenarioStatus } from '../../data/types'
import { ATTENTION, RUNS, WORKSPACES } from '../../data/scenario'
import {
  ChapterHead,
  Dot,
  Scroll,
  SectionTitle,
  Token,
  fmtDur,
  fmtTime,
  statusDotTone,
  useSw,
  verificationOf,
} from './ui'

type SortKey = 'seq' | 'run' | 'status' | 'verification' | 't1' | 't2' | 'started' | 'duration'

interface IndexRow {
  seq: number
  run: Run
  vstate: string
  t1: number
  t2: number
}

interface SortThProps {
  col: SortKey
  label: string
  num?: boolean
  sort: { key: SortKey; dir: 1 | -1 }
  onSort: (key: SortKey) => void
}

function SortTh({ col, label, num, sort, onSort }: SortThProps) {
  const active = sort.key === col
  return (
    <th
      scope="col"
      className={num ? 'sw-num' : undefined}
      aria-sort={active ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}
    >
      <button
        type="button"
        className="sw-thbtn"
        onClick={() => onSort(col)}
        aria-label={`Sort by ${label}`}
      >
        {label}
        {active && (
          <span className="sw-sortdir" aria-hidden="true">
            {sort.dir === 1 ? '↑' : '↓'}
          </span>
        )}
      </button>
    </th>
  )
}

const STATUS_CHIPS: { key: 'all' | RunScenarioStatus; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'committed', label: 'Committed' },
  { key: 'blocked', label: 'Blocked' },
  { key: 'recovered', label: 'Recovered' },
  { key: 'incomplete', label: 'Incomplete' },
  { key: 'unknown', label: 'Unknown' },
]

const buildRows = (): IndexRow[] =>
  RUNS.map((run, i) => ({
    seq: i + 1,
    run,
    vstate: verificationOf(run),
    t1: run.toolCalls.filter((c) => c.tier === 'T1').length,
    t2: run.toolCalls.filter((c) => c.tier === 'T2').length,
  }))

export function OverviewChapter() {
  const { openRun, announce } = useSw()
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: 'seq', dir: 1 })
  const [status, setStatus] = useState<'all' | RunScenarioStatus>('all')
  const [query, setQuery] = useState('')
  const mounted = useRef(false)

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    let list = buildRows().filter((r) => {
      if (status !== 'all' && r.run.status !== status) return false
      if (q) {
        const hay = [
          r.run.id,
          r.run.label,
          r.run.task.goal,
          r.run.summary,
          r.run.status,
          r.vstate,
        ]
          .join(' ')
          .toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
    const dir = sort.dir
    list = [...list].sort((a, b) => {
      switch (sort.key) {
        case 'seq':
          return (a.seq - b.seq) * dir
        case 'run':
          return a.run.id.localeCompare(b.run.id) * dir
        case 'status':
          return a.run.status.localeCompare(b.run.status) * dir || (a.seq - b.seq) * dir
        case 'verification':
          return a.vstate.localeCompare(b.vstate) * dir || (a.seq - b.seq) * dir
        case 't1':
          return (a.t1 - b.t1) * dir || (a.seq - b.seq) * dir
        case 't2':
          return (a.t2 - b.t2) * dir || (a.seq - b.seq) * dir
        case 'started':
          return a.run.started_at.localeCompare(b.run.started_at) * dir
        case 'duration':
          return (a.run.duration_ms - b.run.duration_ms) * dir
      }
    })
    return list
  }, [sort, status, query])

  // Announce filter changes politely (skip the initial mount).
  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true
      return
    }
    announce(`Index updated — ${rows.length} of ${RUNS.length} runs shown`)
  }, [rows.length, announce])

  const onSort = (key: SortKey) => {
    setSort((prev) =>
      prev.key === key ? { key, dir: prev.dir === 1 ? -1 : 1 } : { key, dir: 1 },
    )
  }

  const sortState = sort

  const unknownCount = RUNS.filter((r) => r.status === 'unknown').length
  const criticalCount = ATTENTION.filter((a) => a.severity === 'critical').length

  const openRow = (runId: string) => {
    openRun(runId, 'executions')
  }

  return (
    <div>
      <ChapterHead
        num="01"
        kicker="The run index"
        title="Overview"
        lead={
          <>
            Every lineage in the ledger, ruled into one index: status, verification
            state, evidence tiers and wall-clock cost. The index is the product —
            no summaries, no scores, only what was journalled. Drill into a row to
            read the execution dossier.
          </>
        }
        keyFact={
          unknownCount === 1
            ? '1 unknown outcome parked for a human — unknown is not failure'
            : `${unknownCount} unknown outcomes parked for a human`
        }
      />

      <div className="sw-grid">
        {/* ── 1.1 Run index ─────────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec sw-sec--ink" aria-labelledby="sw-sec-11">
          <SectionTitle
            id="sw-sec-11"
            num="1.1"
            title="Run index"
            right={<span>{RUNS.length} lineages · ledger is truth</span>}
          />
          <div className="sw-controls">
            <input
              className="sw-input"
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search runs — id, goal…"
              aria-label="Search runs by text"
            />
            <div className="sw-chips" role="group" aria-label="Filter by status">
              {STATUS_CHIPS.map((c) => {
                const on = status === c.key
                return (
                  <button
                    key={c.key}
                    type="button"
                    className={`sw-chip${on ? ' is-on' : ''}`}
                    aria-pressed={on}
                    onClick={() => setStatus(c.key)}
                  >
                    {c.label}
                  </button>
                )
              })}
            </div>
            <p className="sw-count">
              {rows.length} of {RUNS.length} runs
            </p>
          </div>

          <Scroll label="Run index table">
            <table className="sw-table">
              <thead>
                <tr>
                  <SortTh col="seq" label="Nº" num sort={sortState} onSort={onSort} />
                  <SortTh col="run" label="Run" sort={sortState} onSort={onSort} />
                  <SortTh col="status" label="Status" sort={sortState} onSort={onSort} />
                  <SortTh col="verification" label="Verification" sort={sortState} onSort={onSort} />
                  <SortTh col="t1" label="T1" num sort={sortState} onSort={onSort} />
                  <SortTh col="t2" label="T2" num sort={sortState} onSort={onSort} />
                  <SortTh col="started" label="Started" sort={sortState} onSort={onSort} />
                  <SortTh col="duration" label="Duration" num sort={sortState} onSort={onSort} />
                </tr>
              </thead>
              <tbody>
                {rows.map(({ seq, run, vstate, t1, t2 }) => (
                  <tr
                    key={run.id}
                    className="sw-rowlink"
                    tabIndex={0}
                    onClick={() => openRow(run.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        openRow(run.id)
                      }
                    }}
                    title={`Open the dossier for ${run.id}`}
                  >
                    <td className="sw-num sw-td-dim">{seq}</td>
                    <td>
                      <button
                        type="button"
                        className="sw-linkish"
                        onClick={(e) => {
                          e.stopPropagation()
                          openRow(run.id)
                        }}
                      >
                        {run.id}
                      </button>
                      <span className="sw-cellsub">{run.label}</span>
                    </td>
                    <td>
                      <Dot tone={statusDotTone(run.status)} />
                      <Token tone={run.status === 'blocked' ? 'red' : 'ink'}>
                        {run.status}
                      </Token>
                    </td>
                    <td>
                      <Token
                        tone={
                          vstate === 'BLOCKED' || vstate === 'UNKNOWN_OUTCOME'
                            ? 'red'
                            : vstate === '—'
                              ? 'dim'
                              : 'ink'
                        }
                      >
                        {vstate}
                      </Token>
                    </td>
                    <td className="sw-num">{t1}</td>
                    <td className="sw-num">{t2}</td>
                    <td className="sw-td-time">{fmtTime(run.started_at)}</td>
                    <td className="sw-num">{fmtDur(run.duration_ms)}</td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={8} className="sw-td-dim">
                      No runs match the current search and filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            Verification states are the output of <strong>offline verification</strong>,
            never a bundle field. “—” marks runs that produced no attested bundle.
            T1 = observed, T2 = mediated.
          </p>
        </section>

        {/* ── 1.2 Attention ─────────────────────────────────────────────── */}
        <section className="sw-col-6 sw-sec" aria-labelledby="sw-sec-12">
          <SectionTitle
            id="sw-sec-12"
            num="1.2"
            title="Attention"
            right={
              <span>
                {criticalCount === 1 ? '1 critical' : `${criticalCount} critical`} ·{' '}
                {ATTENTION.length} open
              </span>
            }
          />
          <ul className="sw-att">
            {ATTENTION.map((a) => (
              <li key={a.id}>
                <span className="sw-att-mark">
                  <Dot
                    tone={
                      a.severity === 'critical'
                        ? 'red'
                        : a.severity === 'warning'
                          ? 'amber'
                          : 'grey'
                    }
                  />
                </span>
                <div>
                  <p className="sw-att-title">{a.title}</p>
                  <p className="sw-att-detail">{a.detail}</p>
                  <p className="sw-att-meta">
                    {fmtTime(a.at)}
                    {a.run_id && (
                      <>
                        {' · '}
                        <button
                          type="button"
                          className="sw-linkish"
                          onClick={() => openRun(a.run_id as string, 'executions')}
                        >
                          open {a.run_id}
                        </button>
                      </>
                    )}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        {/* ── 1.3 Workspaces ────────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec" aria-labelledby="sw-sec-13">
          <SectionTitle id="sw-sec-13" num="1.3" title="Workspaces" right={<span>local-first</span>} />
          <Scroll label="Workspaces table">
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Workspace</th>
                  <th scope="col">Path</th>
                  <th scope="col" className="sw-num">Runs</th>
                  <th scope="col" className="sw-num">Open attention</th>
                  <th scope="col">Last activity</th>
                </tr>
              </thead>
              <tbody>
                {WORKSPACES.map((w) => (
                  <tr key={w.path}>
                    <td className="sw-td-strong">{w.label}</td>
                    <td className="sw-td-dim">{w.path}</td>
                    <td className="sw-num">{w.runs}</td>
                    <td className="sw-num">{w.open_attention}</td>
                    <td className="sw-td-time">{fmtTime(w.last_activity)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            Workspaces are derived state, rebuilt by replay — the ledger is truth.
          </p>
        </section>
      </div>
    </div>
  )
}

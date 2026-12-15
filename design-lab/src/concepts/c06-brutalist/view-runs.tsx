// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 · RUNS — THE RUN DETAIL + THE RUNS LEDGER
//
// An oversized status header, the mandate plate, the sandbox boundary, the
// lifecycle as numbered big steps, the T1/T2 tool-call table, deterministic
// policy decisions as blocks, the event ledger with expandable rows, and the
// full runs table with toggle-block status filters, text search and sorting.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import type { Run, RunScenarioStatus } from '../../data/types'
import { RUNS } from '../../data/scenario'
import {
  STATUS_CHIP_COLORS, eventTone, fmtDate, fmtDur, fmtNum, fmtTime, statusColor, statusWord,
  testCounts, verificationColor, verificationLabel,
} from './derive'
import {
  BigButton, Fact, HashChip, Live, RiskBar, SectionTitle, Stamp, Sticker, TableScroll, Tag, cx, fill,
} from './ui'

const STATUS_LABELS: Record<RunScenarioStatus, string> = {
  committed: 'COMMITTED',
  blocked: 'BLOCKED',
  recovered: 'ROLLED_BACK',
  incomplete: 'INCOMPLETE',
  unknown: 'UNKNOWN',
}

// ── mandate plate ─────────────────────────────────────────────────────────────

function MandatePlate({ run }: { run: Run }) {
  const m = run.mandate
  return (
    <section className="nb-s6 nb-plate" aria-labelledby="nb-mandate-h">
      <h3 className="nb-plate__title" id="nb-mandate-h">MANDATE {m.id}</h3>
      <div className="nb-plate__stickers">
        {m.basis === 'explicit' && <Sticker tone="acid">EXPLICIT</Sticker>}
        {m.basis === 'inferred' && (
          <>
            <Sticker outlineVariant tone="black">INFERRED</Sticker>
            <span className="nb-plate__honesty">no authority was recorded</span>
          </>
        )}
        {m.basis === 'implicit' && (
          <>
            <Sticker outlineVariant tone="black">IMPLICIT</Sticker>
            <span className="nb-plate__honesty">no authority was recorded</span>
          </>
        )}
        <Sticker tone="black">IDENTITY ASSERTED</Sticker>
        <span className="nb-plate__honesty">asserted ≠ authenticated</span>
      </div>
      <div className="nb-plate__facts">
        <Fact k="REQUESTER" v={`${m.requester_asserted.kind} · ${m.requester_asserted.id}`} />
        <Fact k="PROFILE" v={m.policy.label} />
        <Fact k="WORKSPACE" v={m.scope.workspace} mono />
        <Fact k="MODE" v={m.scope.permission_mode} />
        <Fact k="BUDGET" v={`${fmtNum(m.scope.budget.tokens)} TOKENS · ${m.scope.budget.wall_clock_minutes} MIN`} />
      </div>
      <div className="nb-plate__sha">
        <HashChip label="POLICY SHA256" sha={m.policy.sha256} />
      </div>
    </section>
  )
}

// ── sandbox block ─────────────────────────────────────────────────────────────

function SandboxBlock({ run }: { run: Run }) {
  const s = run.sandbox
  return (
    <section className="nb-s6 nb-plate" aria-labelledby="nb-sandbox-h">
      <h3 className="nb-plate__title" id="nb-sandbox-h">SANDBOX — THE BOUNDARY</h3>
      <div className="nb-sandbox__big">
        <span className="nb-sandbox__iso">{s.isolation}</span>
        <Stamp word="NETWORK DENIED" tone="red" />
      </div>
      <div className="nb-plate__facts">
        <Fact k="BACKEND" v={s.backend} />
        <Fact k="ISOLATION" v={s.isolation} />
        <Fact k="MEMORY" v={`${fmtNum(s.memory_mb)} MB`} />
        <Fact k="CPU" v={`${s.cpu_cores} CORES`} />
        <Fact k="TIMEOUT" v={`${fmtNum(s.timeout_seconds)} S`} />
        <Fact k="WORKSPACE JAIL" v={s.workspace_jail} mono />
      </div>
      <p className="nb-plate__note">
        Every managed effect crossed this boundary or never happened. Denied calls are journaled
        proposals — the effect did not occur.
      </p>
    </section>
  )
}

// ── lifecycle as numbered big steps ──────────────────────────────────────────

function Lifecycle({ run }: { run: Run }) {
  return (
    <section className="nb-s12">
      <SectionTitle n="04">LIFECYCLE — REPLAYED FROM THE LEDGER</SectionTitle>
      <ol className="nb-steps">
        {run.phases.map((p, i) => {
          const terminal = i === run.phases.length - 1
          return (
            <li
              key={`${p.phase}-${p.at}-${i}`}
              className={cx('nb-step', terminal && 'nb-step--terminal', terminal && fill(statusColor(run)))}
            >
              <span className="nb-step__n" aria-hidden="true">{String(i + 1).padStart(2, '0')}</span>
              <span className="nb-step__phase">{p.phase}</span>
              <span className="nb-step__time">{fmtTime(p.at)}</span>
              {p.note && <span className="nb-step__note">{p.note}</span>}
              {terminal && <span className="nb-step__term">TERMINAL</span>}
            </li>
          )
        })}
      </ol>
    </section>
  )
}

// ── tool calls table ─────────────────────────────────────────────────────────

function ToolCallsTable({ run }: { run: Run }) {
  return (
    <section className="nb-s12">
      <SectionTitle n="05" note="The T1/T2 surface — every managed call, its tier and its outcome.">
        TOOL CALLS ({run.toolCalls.length})
      </SectionTitle>
      <TableScroll label="Tool calls table">
        <table className="nb-table">
          <thead>
            <tr>
              <th scope="col">TIME</th>
              <th scope="col">TOOL</th>
              <th scope="col">TARGET / ARGV</th>
              <th scope="col">TIER</th>
              <th scope="col">OUTCOME</th>
              <th scope="col">SUMMARY</th>
            </tr>
          </thead>
          <tbody>
            {run.toolCalls.map((tc) => (
              <tr key={tc.id}>
                <td className="nb-td-mono nb-td-nowrap">{fmtTime(tc.at)}</td>
                <td className="nb-td-mono">{tc.tool}</td>
                <td className="nb-td-mono">{tc.argv_or_target}</td>
                <td>
                  {tc.tier === 'T2'
                    ? <Tag tone="cobalt" title="Mediated (T2)">T2 MEDIATED</Tag>
                    : <Tag outlineVariant tone="black" title="Observed (T1)">T1 OBSERVED</Tag>}
                </td>
                <td>
                  {tc.outcome === 'allow' && <Tag tone="acid">ALLOW</Tag>}
                  {tc.outcome === 'deny' && <Tag tone="red">DENY</Tag>}
                  {tc.outcome === 'ask' && <Tag outlineVariant tone="pink">ASK</Tag>}
                </td>
                <td>
                  {tc.summary}
                  {(tc.pre_sha256 || tc.post_sha256) && (
                    <span className="nb-td-chips">
                      {tc.pre_sha256 && <HashChip label="PRE" sha={tc.pre_sha256} />}
                      {tc.post_sha256 && <HashChip label="POST" sha={tc.post_sha256} />}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <div className="nb-legend">
        <p><strong>T2 MEDIATED</strong> — Mediated (T2): the call crossed a PAA-controlled boundary; pre/post digests journaled.</p>
        <p><strong>T1 OBSERVED</strong> — Observed (T1): discovered from outside the harness; a file delta is never upgraded to a tool call.</p>
        <p><strong>DENY</strong> — refused before execution; the proposal is in the ledger, the effect never happened.</p>
      </div>
    </section>
  )
}

// ── policy decisions ─────────────────────────────────────────────────────────

function PolicyDecisions({ run }: { run: Run }) {
  return (
    <section className="nb-s12">
      <SectionTitle n="06" note="Deterministic, model-free. A model can be argued into yes; this table cannot.">
        POLICY DECISIONS ({run.policy.length})
      </SectionTitle>
      <div className="nb-poldec-grid">
        {run.policy.map((d) => {
          const blocked = d.decision === 'STATUS_BLOCKED'
          return (
            <article key={d.id} className={cx('nb-poldec', blocked ? 'nb-b-red' : 'nb-b-acid')}>
              <div className="nb-poldec__head">
                <Stamp word={d.decision} tone={blocked ? 'black' : 'bone'} />
                <code className="nb-poldec__perm">{d.permission}</code>
                <Sticker tone="black">JOURNALED BEFORE DECISION</Sticker>
              </div>
              <code className="nb-poldec__proposed">{d.proposed}</code>
              <RiskBar value={d.risk_score} tone={blocked ? 'red' : 'black'} />
              <p className="nb-poldec__reason">{d.reason}</p>
              <div className="nb-poldec__facts">
                {d.anti_goal_match && <Fact k="ANTI-GOAL MATCH" v={d.anti_goal_match} />}
                <Fact k="HUMAN GATE" v={d.requires_human_gate ? 'REQUIRED' : 'NOT REQUIRED'} />
                <Fact k="AT" v={fmtTime(d.at)} />
              </div>
            </article>
          )
        })}
      </div>
    </section>
  )
}

// ── event ledger with expandable rows ────────────────────────────────────────

function EventLedger({ run }: { run: Run }) {
  const [openId, setOpenId] = useState<string | null>(null)
  return (
    <section className="nb-s12">
      <SectionTitle n="07" note="Hash-chained, append-only. Expand a row for detail, payload and digests.">
        EVENT LEDGER ({run.events.length})
      </SectionTitle>
      <ol className="nb-ledger">
        {run.events.map((ev) => {
          const open = openId === ev.event_id
          const panelId = `nb-ev-${ev.event_id}`
          return (
            <li key={ev.event_id} className={cx('nb-ledger__row', open && 'nb-ledger__row--open')}>
              <div className="nb-ledger__line">
                <span className="nb-ledger__seq" aria-hidden="true">{String(ev.seq).padStart(3, '0')}</span>
                <span className="nb-ledger__time nb-mono">{fmtTime(ev.recorded_at)}</span>
                <Tag tone={eventTone(ev.event_type) === 'bone' ? 'bone' : eventTone(ev.event_type)}>
                  {ev.event_type}
                </Tag>
                <span className="nb-ledger__summary">{ev.summary}</span>
                <button
                  type="button"
                  className="nb-ledger__toggle"
                  aria-expanded={open}
                  aria-controls={panelId}
                  onClick={() => setOpenId(open ? null : ev.event_id)}
                >
                  {open ? '− LESS' : '+ MORE'}
                </button>
              </div>
              {open && (
                <div className="nb-ledger__detail" id={panelId}>
                  <div className="nb-ledger__detailmain">
                    <div>
                      <p className="nb-ledger__detaillabel">EVENT_ID</p>
                      <code className="nb-mono">{ev.event_id}</code>
                    </div>
                    {ev.detail && (
                      <div>
                        <p className="nb-ledger__detaillabel">DETAIL</p>
                        <p>{ev.detail}</p>
                      </div>
                    )}
                    {ev.agent_role && (
                      <div>
                        <p className="nb-ledger__detaillabel">AGENT ROLE</p>
                        <p>{ev.agent_role}</p>
                      </div>
                    )}
                    {ev.phase_after && (
                      <div>
                        <p className="nb-ledger__detaillabel">PHASE AFTER</p>
                        <p>{ev.phase_after}</p>
                      </div>
                    )}
                    {ev.payload && (
                      <div>
                        <p className="nb-ledger__detaillabel">PAYLOAD</p>
                        <dl className="nb-ledger__payload">
                          {Object.entries(ev.payload).map(([k, v]) => (
                            <div key={k}>
                              <dt>{k}</dt>
                              <dd>{String(v)}</dd>
                            </div>
                          ))}
                        </dl>
                      </div>
                    )}
                    <div className="nb-ledger__hashes">
                      <HashChip label="PREV HASH" sha={ev.prev_hash} />
                      <HashChip label="EVENT HASH" sha={ev.event_hash} />
                    </div>
                  </div>
                </div>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}

// ── the runs ledger table (filter + search + sort) ───────────────────────────

type SortKey = 'run' | 'status' | 'started' | 'duration' | 't2' | 'tests'

const SORTERS: Record<SortKey, (r: Run) => string | number> = {
  run: (r) => r.id,
  status: (r) => statusWord(r),
  started: (r) => r.started_at,
  duration: (r) => r.duration_ms,
  t2: (r) => r.toolCalls.filter((t) => t.tier === 'T2').length,
  tests: (r) => {
    const c = testCounts(r)
    return c.observed + c.asserted
  },
}

function RunsTable({
  selectedRunId, onSelectRun,
}: {
  selectedRunId: string
  onSelectRun: (id: string) => void
}) {
  const [mask, setMask] = useState<Record<RunScenarioStatus, boolean>>({
    committed: true, blocked: true, recovered: true, incomplete: true, unknown: true,
  })
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<{ key: SortKey; dir: 'asc' | 'desc' }>({ key: 'started', dir: 'desc' })

  const counts = useMemo(() => {
    const c = {} as Record<RunScenarioStatus, number>
    for (const r of RUNS) c[r.status] = (c[r.status] ?? 0) + 1
    return c
  }, [])

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    const filtered = RUNS.filter((r) => mask[r.status]).filter((r) => {
      if (!q) return true
      return (
        r.id.toLowerCase().includes(q) ||
        r.label.toLowerCase().includes(q) ||
        r.task.goal.toLowerCase().includes(q)
      )
    })
    const dir = sort.dir === 'asc' ? 1 : -1
    return [...filtered].sort((a, b) => {
      const va = SORTERS[sort.key](a)
      const vb = SORTERS[sort.key](b)
      if (va < vb) return -1 * dir
      if (va > vb) return 1 * dir
      return 0
    })
  }, [mask, query, sort])

  const toggleSort = (key: SortKey) => {
    setSort((s) => (s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' }))
  }

  const anyOff = !mask.committed || !mask.blocked || !mask.recovered || !mask.incomplete || !mask.unknown

  return (
    <section className="nb-s12">
      <SectionTitle n="08" note="Status chips toggle blocks · text search covers id, label and goal · column headers sort.">
        ALL RUNS ({RUNS.length})
      </SectionTitle>

      <div className="nb-runtools">
        <div className="nb-chips" role="group" aria-label="Filter runs by status">
          {(Object.keys(STATUS_LABELS) as RunScenarioStatus[]).map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={mask[s]}
              className={cx('nb-chip', mask[s] ? fill(STATUS_CHIP_COLORS[s]) : 'nb-o-black')}
              onClick={() => setMask((m) => ({ ...m, [s]: !m[s] }))}
            >
              {STATUS_LABELS[s]} ({counts[s] ?? 0})
            </button>
          ))}
        </div>
        <input
          type="search"
          className="nb-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="SEARCH — ID · LABEL · GOAL"
          aria-label="Search runs by id, label or goal"
        />
      </div>
      <Live>{`${rows.length} OF ${RUNS.length} RUNS SHOWN`}</Live>

      <TableScroll label="All runs table — sortable">
        <table className="nb-table nb-table--hover">
          <thead>
            <tr>
              {([
                ['run', 'RUN'],
                ['status', 'STATUS'],
                ['started', 'STARTED'],
                ['duration', 'DURATION'],
                ['t2', 'MEDIATED (T2) CALLS'],
                ['tests', 'TESTS (OBS/ASSERT)'],
              ] as [SortKey, string][]).map(([key, label]) => (
                <th key={key} scope="col" aria-sort={sort.key === key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button type="button" className="nb-thbtn" onClick={() => toggleSort(key)}>
                    {label}
                    <span className="nb-thbtn__dir" aria-hidden="true">
                      {sort.key === key ? (sort.dir === 'asc' ? '↑' : '↓') : '↕'}
                    </span>
                  </button>
                </th>
              ))}
              <th scope="col">VERIFICATION</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((run) => {
              const tests = testCounts(run)
              return (
                <tr
                  key={run.id}
                  className={cx('nb-rowlink', run.id === selectedRunId && 'nb-rowlink--active')}
                  onClick={() => onSelectRun(run.id)}
                >
                  <td>
                    <button
                      type="button"
                      className="nb-rowbtn"
                      onClick={() => onSelectRun(run.id)}
                      aria-label={`Open run ${run.id} — ${run.label}`}
                    >
                      {run.id}
                    </button>
                    <span className="nb-rowlabel">{run.label}</span>
                  </td>
                  <td><Stamp word={statusWord(run)} tone={statusColor(run)} /></td>
                  <td className="nb-td-mono nb-td-nowrap">{fmtDate(run.started_at)} {fmtTime(run.started_at)}</td>
                  <td className="nb-td-mono">{fmtDur(run.duration_ms)}</td>
                  <td className="nb-td-mono">{run.toolCalls.filter((t) => t.tier === 'T2').length}</td>
                  <td className="nb-td-mono">
                    {run.tests.length === 0 && run.bundle == null ? '—' : `${tests.observed + tests.asserted} (${tests.observed}/${tests.asserted})`}
                  </td>
                  <td><Tag tone={verificationColor(run)}>{verificationLabel(run)}</Tag></td>
                </tr>
              )
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={7}>
                  <div className="nb-empty">
                    <strong>NO RUNS MATCH.</strong> The filter is louder than the ledger.
                    <BigButton
                      tone="black"
                      className="nb-empty__btn"
                      onClick={() => {
                        setQuery('')
                        setMask({ committed: true, blocked: true, recovered: true, incomplete: true, unknown: true })
                      }}
                    >
                      CLEAR FILTERS
                    </BigButton>
                  </div>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </TableScroll>
      {anyOff && <p className="nb-filternote">STATUS FILTER ACTIVE — some runs are hidden by your own choice.</p>}
    </section>
  )
}

// ── the view ─────────────────────────────────────────────────────────────────

export function ViewRuns({
  selectedRunId, onSelectRun,
}: {
  selectedRunId: string
  onSelectRun: (id: string) => void
}) {
  const run = RUNS.find((r) => r.id === selectedRunId) ?? RUNS[0]

  // Selecting from the table scrolls back to the detail it changes.
  const selectFromTable = (id: string) => {
    onSelectRun(id)
    document.getElementById('nb-main')?.scrollIntoView({ block: 'start' })
  }

  return (
    <div className="nb-grid">
      {/* oversized status header */}
      <header className={cx('nb-s12', 'nb-runhead', fill(statusColor(run)))} aria-labelledby="nb-runhead-h">
        <div className="nb-runhead__main">
          <p className="nb-runhead__kicker">RUN — TERMINAL CONDITION</p>
          <h2 className="nb-runhead__word" id="nb-runhead-h">{statusWord(run)}</h2>
          <code className="nb-runhead__id">{run.id}</code>
          <p className="nb-runhead__label">{run.label}</p>
          <p className="nb-runhead__goal">{run.task.goal}</p>
        </div>
        <div className="nb-runhead__facts">
          <Fact k="STARTED" v={`${fmtDate(run.started_at)} ${fmtTime(run.started_at)}`} mono />
          <Fact k="ENDED" v={run.ended_at ? `${fmtDate(run.ended_at)} ${fmtTime(run.ended_at)}` : '— NOT ENDED'} mono />
          <Fact k="DURATION" v={fmtDur(run.duration_ms)} />
          <Fact k="HARNESS" v={`${run.task.harness} ${run.task.harness_version}`} />
          <Fact k="MODALITY" v={run.task.modality} />
          <Fact k="VERIFICATION" v={verificationLabel(run)} />
        </div>
        <div className="nb-runhead__caveat">
          <Sticker tone="black">CAVEAT</Sticker>
          <p>{run.caveat}</p>
        </div>
      </header>

      <MandatePlate run={run} />
      <SandboxBlock run={run} />
      <Lifecycle run={run} />
      <ToolCallsTable run={run} />
      <PolicyDecisions run={run} />
      <EventLedger run={run} />
      <RunsTable selectedRunId={selectedRunId} onSelectRun={selectFromTable} />
    </div>
  )
}

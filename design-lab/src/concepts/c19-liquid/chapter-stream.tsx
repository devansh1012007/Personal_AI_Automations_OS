// ─────────────────────────────────────────────────────────────────────────────
// Concept 19 · Liquid States — Area 2: THE STREAM (executions)
//
// The selected run's ledger as flowing mercury: every event a bead on a
// central flow line; proposed/completed pairs nest; policy events are gate
// beads; the denied run's stream ends at a hard gate facet — the shard. Beside
// the stream, the flight data plate: phases, sandbox, policy decisions with
// exact reasons, and search over events and tool calls.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useRef, useState } from 'react'
import type { LedgerEvent, Run } from '../../data/types'
import { RUNS } from '../../data/scenario'
import {
  AreaHead,
  DigestButton,
  Fact,
  Kicker,
  SectionTitle,
  Scroll,
  TierChip,
  fmtClock,
  fmtDur,
  fmtTime,
  materialStateOf,
  useLq,
} from './ui'

// ── Event classification ────────────────────────────────────────────────────

type BeadKind = 'flow' | 'gate' | 'denied' | 'terminal'

const GATE_TYPES = new Set([
  'POLICY_CLEARED',
  'POLICY_BLOCKED',
  'TOOL_CALL_DENIED',
  'SECURITY_VIOLATION',
])

const beadKindOf = (e: LedgerEvent): BeadKind => {
  if (e.event_type === 'TOOL_CALL_DENIED') return 'denied'
  if (GATE_TYPES.has(e.event_type)) return 'gate'
  return 'flow'
}

const riskOf = (e: LedgerEvent): number | null => {
  const r = e.payload?.risk_score
  return typeof r === 'number' ? r : null
}

const tierOf = (e: LedgerEvent): 'T1' | 'T2' | null => {
  const t = e.payload?.tier
  return t === 'T1' || t === 'T2' ? t : null
}

interface EvUnit {
  key: string
  proposed?: LedgerEvent
  completed?: LedgerEvent
  single?: LedgerEvent
}

/** Nest proposed/completed pairs; everything else is a single bead. */
function pairEvents(events: LedgerEvent[]): EvUnit[] {
  const units: EvUnit[] = []
  for (let i = 0; i < events.length; i++) {
    const e = events[i]
    const next = events[i + 1]
    if (e.event_type === 'TOOL_CALL_PROPOSED' && next && next.event_type === 'TOOL_CALL_COMPLETED') {
      units.push({ key: `${e.seq}-${next.seq}`, proposed: e, completed: next })
      i++
    } else {
      units.push({ key: `${e.seq}`, single: e })
    }
  }
  return units
}

const eventMatches = (e: LedgerEvent, q: string): boolean => {
  if (!q) return true
  const hay = [e.event_type, e.summary, e.detail ?? '', e.agent_role ?? '', e.event_id]
    .join(' ')
    .toLowerCase()
  return hay.includes(q)
}

// ── The bead detail popover — digests inspectable ───────────────────────────

function BeadPopover({ event, onClose }: { event: LedgerEvent; onClose: () => void }) {
  const popRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    popRef.current?.focus({ preventScroll: true })
  }, [event.seq])
  return (
    <div
      ref={popRef}
      className="lq-plate lq-popover"
      role="dialog"
      aria-label={`Event detail — ${event.event_type} seq ${event.seq}`}
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onClose()
      }}
    >
      <div className="lq-popover-head">
        <p className="lq-kicker">Bead detail</p>
        <button type="button" className="lq-lensclose" onClick={onClose} aria-label="Close event detail (Esc)">
          close ✕
        </button>
      </div>
      <p className="lq-popover-type lq-mono">
        seq {event.seq} · {event.event_type}
      </p>
      <p className="lq-popover-time lq-mono">{fmtTime(event.recorded_at)}</p>
      <p className="lq-popover-summary">{event.summary}</p>
      {event.detail != null && <p className="lq-popover-detail">{event.detail}</p>}
      <div className="lq-popover-facts">
        <Fact k="event_id" mono>
          {event.event_id}
        </Fact>
        <Fact k="correlation" mono>
          {event.correlation_id}
        </Fact>
        {event.agent_role != null && (
          <Fact k="agent_role">{event.agent_role}</Fact>
        )}
        {event.phase_after != null && <Fact k="phase_after">{event.phase_after}</Fact>}
        <Fact k="prev_hash">
          <DigestButton hash={event.prev_hash} label={`prev_hash — ${event.event_type} seq ${event.seq}`} />
        </Fact>
        <Fact k="event_hash">
          <DigestButton hash={event.event_hash} label={`event_hash — ${event.event_type} seq ${event.seq}`} />
        </Fact>
      </div>
      {event.payload != null && (
        <div className="lq-popover-payload">
          <Kicker>Payload</Kicker>
          <ul className="lq-payload lq-mono">
            {Object.entries(event.payload).map(([k, v]) => (
              <li key={k}>
                <span className="lq-payload-k">{k}</span>
                <span className="lq-payload-v">{String(v)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

// ── One bead (button) on the flow line ──────────────────────────────────────

function Bead({
  event,
  kind,
  open,
  onToggle,
}: {
  event: LedgerEvent
  kind: BeadKind
  open: boolean
  onToggle: (e: LedgerEvent, el: HTMLButtonElement) => void
}) {
  const risk = riskOf(event)
  return (
    <button
      type="button"
      className={`lq-bead lq-bead--${kind}${open ? ' is-open' : ''}`}
      aria-expanded={open}
      aria-label={`Event ${event.seq}, ${event.event_type}, at ${fmtClock(event.recorded_at)}${
        risk != null ? `, risk ${risk.toFixed(2)}` : ''
      }. Open bead detail.`}
      onClick={(e) => onToggle(event, e.currentTarget)}
    >
      <span className="lq-beadcore" aria-hidden="true" />
      <span className="lq-beadseq lq-mono" aria-hidden="true">
        {event.seq}
      </span>
    </button>
  )
}

// ── The terminal state cap — the stream ends in a physical state ────────────

function TerminalCap({ run }: { run: Run }) {
  const m = materialStateOf(run)
  return (
    <div className={`lq-termcap lq-termcap--${run.scenario}`}>
      <span className={`lq-termcap-shape lq-termcap-shape--${run.scenario}`} aria-hidden="true" />
      <div>
        <p className={`lq-termcap-word${run.scenario === 'unknown' ? ' lq-copper-text' : ''}`}>
          {m.material}
        </p>
        <p className="lq-termcap-sub">{run.phases[run.phases.length - 1]?.phase ?? ''}</p>
      </div>
    </div>
  )
}

// ── The chapter ──────────────────────────────────────────────────────────────

export function StreamChapter() {
  const { selectedRunId, announce, openRun } = useLq()
  const run = RUNS.find((r) => r.id === selectedRunId) ?? RUNS[0]
  const [query, setQuery] = useState('')
  const [openSeq, setOpenSeq] = useState<number | null>(null)
  const lastBead = useRef<HTMLButtonElement | null>(null)

  const q = query.trim().toLowerCase()
  const units = useMemo(() => {
    const all = pairEvents(run.events)
    if (!q) return all
    return all.filter(
      (u) =>
        (u.single != null && eventMatches(u.single, q)) ||
        (u.proposed != null && eventMatches(u.proposed, q)) ||
        (u.completed != null && eventMatches(u.completed, q)),
    )
  }, [run.events, q])

  const toolCalls = useMemo(() => {
    if (!q) return run.toolCalls
    return run.toolCalls.filter((c) =>
      [c.tool, c.label, c.argv_or_target, c.summary, c.id].join(' ').toLowerCase().includes(q),
    )
  }, [run.toolCalls, q])

  const toggle = (e: LedgerEvent, el: HTMLButtonElement) => {
    lastBead.current = el
    if (openSeq === e.seq) {
      setOpenSeq(null)
      el.focus()
    } else {
      setOpenSeq(e.seq)
      announce(`Bead ${e.seq} — ${e.event_type} — detail open`)
    }
  }

  const closePopover = () => {
    setOpenSeq(null)
    lastBead.current?.focus()
    announce('Bead detail closed')
  }

  return (
    <div className="lq-area">
      <AreaHead
        num="02"
        title="THE STREAM"
        lead={
          <>
            The ledger is a stream of mercury: every event a bead on one flow line, journalled in
            order. Proposals and completions nest; policy verdicts are gate beads; a denial is a
            hard facet the stream cannot pass. Select a bead to read its digests.
          </>
        }
        stateWord={`pouring ${run.id} · ${run.events.length} beads · ${run.toolCalls.length} tool calls`}
      />

      {/* run selector chips */}
      <div className="lq-plate lq-runselect" role="group" aria-label="Select a run to pour into the stream">
        <Kicker>Runs</Kicker>
        <ul className="lq-runlist">
          {RUNS.map((r) => {
            const on = r.id === run.id
            const m = materialStateOf(r)
            return (
              <li key={r.id}>
                <button
                  type="button"
                  className={`lq-chip${on ? ' is-on' : ''}`}
                  aria-pressed={on}
                  onClick={() => {
                    openRun(r.id)
                    setOpenSeq(null)
                  }}
                >
                  <span className={`lq-chipdot lq-chipdot--${r.scenario}`} aria-hidden="true" />
                  <span className="lq-mono">{r.id}</span>
                  <span className="lq-chipsub">{m.material.toLowerCase()}</span>
                </button>
              </li>
            )
          })}
        </ul>
      </div>

      <div className="lq-streamgrid">
        {/* ── the stream ──────────────────────────────────────────────── */}
        <section className="lq-plate lq-streamplate" aria-labelledby="lq-stream-t">
          <SectionTitle
            id="lq-stream-t"
            num="2.1"
            title="The stream"
            right={
              <span className="lq-mono lq-dim">
                {units.length} of {pairEvents(run.events).length} beads
              </span>
            }
          />
          <div className="lq-streamsearch">
            <input
              className="lq-input"
              type="search"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setOpenSeq(null)
              }}
              placeholder="Search events and tool calls — type, summary, tool, target…"
              aria-label="Search events and tool calls"
            />
            {q && (
              <button type="button" className="lq-btn" onClick={() => setQuery('')}>
                Clear
              </button>
            )}
          </div>

          <div className="lq-stream">
            <p className="lq-streamsource lq-mono">
              source · {run.id} · lineage pours from the ledger
            </p>
            {units.map((u) => {
              const events = u.single != null ? [u.single] : [u.proposed as LedgerEvent, u.completed as LedgerEvent]
              return (
                <div key={u.key} className="lq-evunit">
                  {events.map((e) => {
                    const kind = beadKindOf(e)
                    const risk = riskOf(e)
                    const tier = tierOf(e)
                    const open = openSeq === e.seq
                    const isNested = e.event_type === 'TOOL_CALL_COMPLETED'
                    return (
                      <div key={e.seq} className={`lq-evrow${isNested ? ' lq-evrow--nested' : ''}`}>
                        <div className="lq-evlinecell">
                          <Bead
                            event={e}
                            kind={kind}
                            open={open}
                            onToggle={(ev, el) => {
                              lastBead.current = el
                              toggle(ev, el)
                            }}
                          />
                        </div>
                        <div className="lq-evbody">
                          <p className="lq-evtype lq-mono">
                            {e.event_type}
                            {risk != null && (
                              <span className={`lq-evrisk${kind === 'denied' ? ' lq-copper-text' : ''}`}>
                                {' '}
                                · risk {risk.toFixed(2)}
                              </span>
                            )}
                          </p>
                          <p className="lq-evsummary">{e.summary}</p>
                          <p className="lq-evmeta lq-mono">
                            seq {e.seq} · {fmtClock(e.recorded_at)}
                            {tier != null && (
                              <>
                                {' '}
                                · <TierChip tier={tier} />
                              </>
                            )}
                          </p>
                          {open && <BeadPopover event={e} onClose={closePopover} />}
                        </div>
                      </div>
                    )
                  })}
                </div>
              )
            })}
            {units.length === 0 && (
              <p className="lq-streamempty">No beads match “{query}” in this lineage.</p>
            )}

            {/* the denied run's stream ends at a hard gate facet — the shard */}
            {run.scenario === 'denied' && (
              <div className="lq-hardgate">
                <div className="lq-hardgate-shape" aria-hidden="true" />
                <div className="lq-hardgate-plates">
                  <p className="lq-hardgate-title">THE STREAM ENDS HERE — HARD GATE</p>
                  {run.policy
                    .filter((p) => p.decision === 'STATUS_BLOCKED')
                    .map((p) => (
                      <div key={p.id} className="lq-hardgate-rule">
                        <p className="lq-hardgate-head lq-mono">
                          DENIED BY RULE · {p.permission} · risk {p.risk_score.toFixed(2)}
                        </p>
                        <p className="lq-hardgate-reason">“{p.reason}”</p>
                        <p className="lq-hardgate-meta">
                          proposed: <span className="lq-mono">{p.proposed}</span> · journaled before
                          decision — no model consulted
                        </p>
                      </div>
                    ))}
                </div>
              </div>
            )}

            <TerminalCap run={run} />
          </div>
        </section>

        {/* ── flight data plate ───────────────────────────────────────── */}
        <div className="lq-flight">
          <section className="lq-plate" aria-labelledby="lq-phases-t">
            <SectionTitle id="lq-phases-t" num="2.2" title="Phases rail" />
            <ol className="lq-phases">
              {run.phases.map((p, i) => (
                <li key={`${p.phase}-${i}`} className="lq-phases-item">
                  <span className="lq-phases-dot" aria-hidden="true" />
                  <div>
                    <p className="lq-phases-name">{p.phase}</p>
                    <p className="lq-phases-at lq-mono">{fmtTime(p.at)}</p>
                    {p.note != null && <p className="lq-phases-note">{p.note}</p>}
                  </div>
                </li>
              ))}
            </ol>
          </section>

          <section className="lq-plate" aria-labelledby="lq-sandbox-t">
            <SectionTitle id="lq-sandbox-t" num="2.3" title="Sandbox spec" />
            <Fact k="backend" mono>
              {run.sandbox.backend}
            </Fact>
            <Fact k="isolation" mono>
              {run.sandbox.isolation}
            </Fact>
            <Fact k="memory" mono>
              {run.sandbox.memory_mb} MB
            </Fact>
            <Fact k="cpu" mono>
              {run.sandbox.cpu_cores} cores
            </Fact>
            <Fact k="timeout" mono>
              {run.sandbox.timeout_seconds}s
            </Fact>
            <Fact k="network" mono>
              {run.sandbox.network === false ? 'denied (false)' : String(run.sandbox.network)}
            </Fact>
            <Fact k="workspace jail" mono>
              {run.sandbox.workspace_jail}
            </Fact>
          </section>

          <section className="lq-plate" aria-labelledby="lq-policy-t">
            <SectionTitle
              id="lq-policy-t"
              num="2.4"
              title="Policy decisions"
              right={<span>{run.policy.length} gates</span>}
            />
            {run.policy.map((p) => (
              <div key={p.id} className={`lq-poldet${p.decision === 'STATUS_BLOCKED' ? ' lq-poldet--blocked' : ''}`}>
                <p className="lq-poldet-head lq-mono">
                  {p.permission} · {p.decision === 'STATUS_APPROVED' ? 'APPROVED' : 'BLOCKED'} · risk{' '}
                  {p.risk_score.toFixed(2)}
                  {p.requires_human_gate ? ' · human gate required' : ''}
                </p>
                <p className="lq-poldet-reason">“{p.reason}”</p>
                <p className="lq-poldet-meta">
                  proposed: <span className="lq-mono">{p.proposed}</span>
                </p>
                <p className="lq-poldet-journaled">journaled before decision — no model consulted</p>
              </div>
            ))}
          </section>

          <section className="lq-plate" aria-labelledby="lq-tools-t">
            <SectionTitle
              id="lq-tools-t"
              num="2.5"
              title="Tool calls"
              right={
                <span className="lq-mono lq-dim">
                  {toolCalls.length} of {run.toolCalls.length}
                </span>
              }
            />
            <Scroll label="Tool calls table">
              <table className="lq-table">
                <thead>
                  <tr>
                    <th scope="col">Tool</th>
                    <th scope="col">Target</th>
                    <th scope="col">Tier</th>
                    <th scope="col">Outcome</th>
                    <th scope="col" className="lq-num">Time</th>
                  </tr>
                </thead>
                <tbody>
                  {toolCalls.map((c) => (
                    <tr key={c.id}>
                      <td className="lq-td-strong lq-mono">{c.tool}</td>
                      <td className="lq-td-target lq-mono">{c.argv_or_target}</td>
                      <td>
                        <TierChip tier={c.tier} />
                      </td>
                      <td>
                        <span className={`lq-outcome lq-outcome--${c.outcome}`}>{c.outcome}</span>
                      </td>
                      <td className="lq-num lq-mono">{fmtClock(c.at)}</td>
                    </tr>
                  ))}
                  {toolCalls.length === 0 && (
                    <tr>
                      <td colSpan={5} className="lq-td-dim">
                        No tool calls match the search.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </Scroll>
            <p className="lq-sec-note">
              Every proposal crossed the record proxy before its decision — the ledger saw it first.
              Slowest call {fmtDur(Math.max(...run.toolCalls.map((c) => c.duration_ms ?? 0)))} · total
              wall time in calls {fmtDur(run.toolCalls.reduce((s, c) => s + (c.duration_ms ?? 0), 0))}.
            </p>
          </section>
        </div>
      </div>
    </div>
  )
}

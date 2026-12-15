// ─────────────────────────────────────────────────────────────────────────────
// Chapter 02 · Executions — the run dossier
// Mandate · harness & sandbox · lifecycle strip · ledger events ·
// deterministic decisions · T1/T2 tool calls.
// ─────────────────────────────────────────────────────────────────────────────

import { Fragment, useCallback, useState, type ReactNode } from 'react'
import type { LedgerEvent, Run, TaskPhase, ToolCall } from '../../data/types'
import { RUNS, getRun, primaryRun } from '../../data/scenario'
import {
  Bar,
  ChapterHead,
  Dot,
  HashButton,
  PhaseStrip,
  Scroll,
  SectionTitle,
  Token,
  fmtDur,
  fmtInt,
  fmtTime,
  prefersReducedMotion,
  useSw,
} from './ui'

// ── Facts block ─────────────────────────────────────────────────────────────

function Fact({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="sw-fact">
      <dt>{k}</dt>
      <dd>{children}</dd>
    </div>
  )
}

function MandateBlock({ run }: { run: Run }) {
  const m = run.mandate
  return (
    <dl className="sw-facts">
      <Fact k="Mandate">
        {m.id} <Token tone="dim">v0 honesty</Token>
      </Fact>
      <Fact k="Basis">
        <Token tone={m.basis === 'inferred' ? 'red' : 'ink'}>{m.basis}</Token>
      </Fact>
      <Fact k="Requester (asserted)">
        {m.requester_asserted.kind} · {m.requester_asserted.id}
      </Fact>
      <Fact k="Identity assurance">Asserted</Fact>
      <Fact k="Policy profile">
        {m.policy.label}{' '}
        <HashButton hash={m.policy.sha256} label={`Policy sha256 — ${m.id}`} />
      </Fact>
      <Fact k="Permission mode">{m.scope.permission_mode}</Fact>
      <Fact k="Budget">
        {fmtInt(m.scope.budget.tokens)} tokens · {m.scope.budget.wall_clock_minutes} min
        wall clock
      </Fact>
      <Fact k="Workspace">{m.scope.workspace}</Fact>
    </dl>
  )
}

function HarnessBlock({ run }: { run: Run }) {
  const s = run.sandbox
  return (
    <dl className="sw-facts">
      <Fact k="Goal">{run.task.goal}</Fact>
      <Fact k="Harness">
        {run.task.harness} · {run.task.harness_version}
      </Fact>
      <Fact k="Modality">
        <Token tone="dim">{run.task.modality}</Token>
      </Fact>
      <Fact k="Sandbox backend">{s.backend}</Fact>
      <Fact k="Isolation">
        <Token tone="ink">{s.isolation}</Token>
      </Fact>
      <Fact k="Network">
        {String(s.network)} — egress denied
      </Fact>
      <Fact k="Memory / CPU">
        {fmtInt(s.memory_mb)} MiB · {s.cpu_cores} core{s.cpu_cores === 1 ? '' : 's'}
      </Fact>
      <Fact k="Timeout">{fmtInt(s.timeout_seconds)} s</Fact>
      <Fact k="Workspace jail">{s.workspace_jail}</Fact>
      <Fact k="Started / ended">
        {fmtTime(run.started_at)}
        {run.ended_at ? ` · ${fmtTime(run.ended_at)}` : ' · — (no end recorded)'}
      </Fact>
      <Fact k="Duration">{fmtDur(run.duration_ms)}</Fact>
    </dl>
  )
}

// ── Tool call tier badge ────────────────────────────────────────────────────

function TierBadge({ call }: { call: ToolCall }) {
  return (
    <Token tone="ink">
      {call.tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
    </Token>
  )
}

function OutcomeToken({ outcome }: { outcome: ToolCall['outcome'] }) {
  return (
    <Token tone={outcome === 'deny' ? 'red' : outcome === 'ask' ? 'dim' : 'ink'}>
      {outcome}
    </Token>
  )
}

// ── Chapter ─────────────────────────────────────────────────────────────────

export function ExecutionsChapter({ runId }: { runId: string }) {
  const { openRun, announce } = useSw()
  const run = getRun(runId) ?? primaryRun
  const [openEvents, setOpenEvents] = useState<Set<number>>(new Set())
  const [selEvent, setSelEvent] = useState<number | null>(null)

  const toggleEvent = useCallback((seq: number) => {
    setOpenEvents((prev) => {
      const next = new Set(prev)
      if (next.has(seq)) next.delete(seq)
      else next.add(seq)
      return next
    })
  }, [])

  const jumpToPhase = (phase: TaskPhase) => {
    // Primary: the event that folded this phase in during replay.
    // Fallback: an event whose payload records the phase (e.g. ROLLED_BACK
    // arrives as payload.outcome on the replay-completed event).
    const ev =
      run.events.find((e) => e.phase_after === phase) ??
      run.events.find(
        (e) =>
          e.phase_after == null &&
          Object.values(e.payload ?? {}).some((v) => String(v) === phase),
      )
    if (!ev) {
      announce(`No journalled event marks ${phase} in this lineage`)
      return
    }
    setSelEvent(ev.seq)
    setOpenEvents((prev) => new Set(prev).add(ev.seq))
    announce(`Event ${ev.seq} — ${ev.event_type} — ${phase}`)
    window.requestAnimationFrame(() => {
      const el = document.getElementById(`ev-${run.id}-${ev.seq}`)
      el?.scrollIntoView({
        block: 'center',
        behavior: prefersReducedMotion() ? 'auto' : 'smooth',
      })
    })
  }

  const terminalPhase =
    run.phases.length > 0 ? run.phases[run.phases.length - 1].phase : '—'
  const phaseNotes = run.phases.filter((p) => p.note != null)
  const maxCallDur = Math.max(1, ...run.toolCalls.map((c) => c.duration_ms ?? 0))

  const eventRow = (e: LedgerEvent) => {
    const open = openEvents.has(e.seq)
    return (
      <Fragment key={e.seq}>
        <tr
          id={`ev-${run.id}-${e.seq}`}
          className={`sw-evrow${open ? ' is-open' : ''}${selEvent === e.seq ? ' is-sel' : ''}`}
          tabIndex={0}
          aria-expanded={open}
          onClick={() => toggleEvent(e.seq)}
          onKeyDown={(ev) => {
            if (ev.key === 'Enter' || ev.key === ' ') {
              ev.preventDefault()
              toggleEvent(e.seq)
            }
          }}
          title="Expand event detail"
        >
          <td className="sw-num sw-td-dim">{e.seq}</td>
          <td className="sw-td-time">{fmtTime(e.recorded_at)}</td>
          <td className="sw-evtype">{e.event_type}</td>
          <td>
            {e.summary}
            {e.phase_after && (
              <span className="sw-phasebadge">→ {e.phase_after}</span>
            )}
          </td>
        </tr>
        {open && (
          <tr className="sw-evdetail-row">
            <td colSpan={4}>
              <div className="sw-evdetail">
                <div>
                  <p className="sw-kicker">Event detail</p>
                  {e.detail ? (
                    <p>{e.detail}</p>
                  ) : (
                    <p className="sw-td-dim">{e.summary}</p>
                  )}
                  <p className="sw-kicker" style={{ marginTop: 12 }}>
                    Payload hint
                  </p>
                  {e.payload ? (
                    <dl className="sw-payload">
                      {Object.entries(e.payload).map(([k, v]) => (
                        <div key={k}>
                          <dt>{k}</dt>
                          <dd>{String(v)}</dd>
                        </div>
                      ))}
                    </dl>
                  ) : (
                    <p className="sw-td-dim">No payload recorded.</p>
                  )}
                </div>
                <div>
                  <p className="sw-kicker">Hash chain</p>
                  <p className="sw-hashline">
                    <span>prev </span>
                    <HashButton
                      hash={e.prev_hash}
                      label={`prev_hash — event ${e.seq} — ${run.id}`}
                    />
                    <span>event </span>
                    <HashButton
                      hash={e.event_hash}
                      label={`event_hash — event ${e.seq} — ${run.id}`}
                    />
                  </p>
                  <p className="sw-hashline" style={{ marginTop: 8 }}>
                    event_id {e.event_id} · correlation {e.correlation_id}
                    {e.agent_role ? ` · agent ${e.agent_role}` : ''}
                  </p>
                </div>
              </div>
            </td>
          </tr>
        )}
      </Fragment>
    )
  }

  return (
    <div>
      <ChapterHead
        num="02"
        kicker="Run dossier"
        title="Executions"
        lead={
          <>
            One lineage, set in full: the mandate it ran under, the sandbox that
            contained it, every journalled event in order, the deterministic
            decisions that gated it, and each tool call with its mediation tier.
            The ledger is truth — this chapter only replays it.
          </>
        }
        keyFact={`Terminal phase: ${terminalPhase}`}
      />

      <div className="sw-controls">
        <label className="sw-selectwrap">
          Run dossier
          <select
            className="sw-select"
            value={run.id}
            onChange={(e) => openRun(e.target.value)}
          >
            {RUNS.map((r) => (
              <option key={r.id} value={r.id}>
                {r.id} — {r.label}
              </option>
            ))}
          </select>
        </label>
        <p className="sw-count">
          {run.status} · {run.events.length} events · {run.toolCalls.length} tool calls
        </p>
      </div>

      <div className="sw-grid">
        {/* ── 2.1 Mandate ───────────────────────────────────────────────── */}
        <section className="sw-col-6 sw-sec sw-sec--ink">
          <SectionTitle num="2.1" title="Mandate" right={<span>authority trail</span>} />
          <MandateBlock run={run} />
          <p className="sw-sec-note">
            Requester identity is <strong>asserted</strong>, never authenticated —
            v0 honesty. An inferred basis would be recorded as evidence that no
            authority was explicitly granted.
          </p>
        </section>

        {/* ── 2.2 Harness & sandbox ─────────────────────────────────────── */}
        <section className="sw-col-6 sw-sec sw-sec--ink">
          <SectionTitle num="2.2" title="Harness &amp; sandbox" right={<span>containment</span>} />
          <HarnessBlock run={run} />
        </section>

        {/* ── 2.3 Lifecycle ─────────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="2.3"
            title="Lifecycle"
            right={<span>activate a segment to jump to its event</span>}
          />
          <PhaseStrip phases={run.phases} onJump={jumpToPhase} />
          {phaseNotes.length > 0 && (
            <ul className="sw-phasenotes">
              {phaseNotes.map((p, i) => (
                <li key={`${p.phase}-${p.at}-${i}`}>
                  <span className="sw-phasenote-phase">{p.phase}</span>
                  {fmtTime(p.at)} — {p.note}
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* ── 2.4 Ledger events ─────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="2.4"
            title="Lifecycle events"
            right={<span>{run.events.length} rows · hash-chained</span>}
          />
          <Scroll label={`Ledger events — ${run.id}`}>
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col" className="sw-num">Nº</th>
                  <th scope="col">Recorded</th>
                  <th scope="col">Type</th>
                  <th scope="col">Summary</th>
                </tr>
              </thead>
              <tbody>{run.events.map((e) => eventRow(e))}</tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            Rows expand to the payload hint and the prev_hash / event_hash pair.
            Sequence restarts per lineage, as in the real ledger.
          </p>
        </section>

        {/* ── 2.5 Deterministic decisions ───────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="2.5"
            title="Deterministic decisions"
            right={<span>rule table — no model consulted</span>}
          />
          <Scroll label={`Policy decisions — ${run.id}`}>
            <table className="sw-table">
              <caption>
                Every proposal is journaled before decision — the ledger sees
                proposals first.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Recorded</th>
                  <th scope="col">Permission</th>
                  <th scope="col">Decision</th>
                  <th scope="col" className="sw-num">Risk</th>
                  <th scope="col">Human gate</th>
                  <th scope="col">Proposed</th>
                  <th scope="col">Reason</th>
                </tr>
              </thead>
              <tbody>
                {run.policy.map((d) => (
                  <tr key={d.id}>
                    <td className="sw-td-time">{fmtTime(d.at)}</td>
                    <td className="sw-cmd">{d.permission}</td>
                    <td>
                      <Token tone={d.decision === 'STATUS_BLOCKED' ? 'red' : 'ink'}>
                        {d.decision}
                      </Token>
                    </td>
                    <td className="sw-num">{d.risk_score.toFixed(2)}</td>
                    <td>{d.requires_human_gate ? 'Yes' : 'No'}</td>
                    <td className="sw-cmd sw-td-dim">{d.proposed}</td>
                    <td className="sw-td-dim">
                      {d.reason}
                      {d.anti_goal_match && (
                        <span className="sw-cellsub">
                          anti-goal match: {d.anti_goal_match}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
                {run.policy.length === 0 && (
                  <tr>
                    <td colSpan={7} className="sw-td-dim">
                      No policy decisions journalled for this lineage.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </Scroll>
        </section>

        {/* ── 2.6 Tool calls — T1/T2 ────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="2.6"
            title="Tool calls"
            right={
              <span>
                {run.toolCalls.filter((c) => c.tier === 'T2').length} mediated (T2) ·{' '}
                {run.toolCalls.filter((c) => c.tier === 'T1').length} observed (T1)
              </span>
            }
          />
          <Scroll label={`Tool calls — ${run.id}`}>
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Recorded</th>
                  <th scope="col">Tool</th>
                  <th scope="col">Target / argv</th>
                  <th scope="col">Tier</th>
                  <th scope="col">Outcome</th>
                  <th scope="col" className="sw-num">Duration</th>
                  <th scope="col">Summary</th>
                </tr>
              </thead>
              <tbody>
                {run.toolCalls.map((c) => (
                  <tr key={c.id}>
                    <td className="sw-td-time">{fmtTime(c.at)}</td>
                    <td className="sw-td-strong">
                      {c.tool}
                      <span className="sw-cellsub">{c.label}</span>
                    </td>
                    <td className="sw-cmd">
                      <span className="sw-cellmain">{c.argv_or_target}</span>
                      {(c.pre_sha256 || c.post_sha256) && (
                        <span className="sw-cellsub">
                          {c.pre_sha256 && (
                            <>
                              pre{' '}
                              <HashButton
                                hash={c.pre_sha256}
                                label={`pre_sha256 — ${c.id} — ${run.id}`}
                              />{' '}
                            </>
                          )}
                          {c.post_sha256 && (
                            <>
                              post{' '}
                              <HashButton
                                hash={c.post_sha256}
                                label={`post_sha256 — ${c.id} — ${run.id}`}
                              />
                            </>
                          )}
                        </span>
                      )}
                    </td>
                    <td>
                      <TierBadge call={c} />
                      {c.mediation === 'mediated' ? null : (
                        <span className="sw-cellsub">outside the harness</span>
                      )}
                    </td>
                    <td>
                      <OutcomeToken outcome={c.outcome} />
                    </td>
                    <td className="sw-num">
                      {c.duration_ms != null ? (
                        <>
                          {fmtDur(c.duration_ms)}
                          <Bar value={c.duration_ms} max={maxCallDur} />
                        </>
                      ) : (
                        <>—</>
                      )}
                    </td>
                    <td className="sw-td-dim">{c.summary}</td>
                  </tr>
                ))}
                {run.toolCalls.length === 0 && (
                  <tr>
                    <td colSpan={7} className="sw-td-dim">
                      No tool calls journalled for this lineage.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            A file delta is never upgraded to a tool call: <strong>Observed (T1)</strong>{' '}
            rows were discovered from outside the harness; <strong>Mediated (T2)</strong>{' '}
            rows crossed a PAA-controlled boundary. Proxy bypass cannot be ruled out —
            bypassed calls would be invisible, not T2.
          </p>
        </section>

        {/* ── Run caveat ────────────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <p className="sw-notefence">
            <Dot tone={run.status === 'blocked' ? 'red' : 'grey'} />
            {run.caveat}
          </p>
        </section>
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism (Stille) — Runs (execution detail)
//
// The selected run as a quiet document: a fact sheet, a phase line, a numbered
// ledger of tool calls, the policy decisions, and the event ledger.
// ─────────────────────────────────────────────────────────────────────────────
import { useMemo, useState } from 'react'

import type { LedgerEvent, PolicyDecisionRecord, Run, TaskPhase } from '../../data/types'
import {
  Bar,
  Dot,
  FactSheet,
  Hash,
  RunSwitcher,
  Section,
  ViewHead,
  fmtDur,
  fmtTime,
  prefersReduced,
  stagger,
  tierText,
} from './ui'

// ── Phase helpers ────────────────────────────────────────────────────────────

interface PhaseEntry {
  phase: TaskPhase
  at: string
  note?: string
}

/** The lifecycle, deduplicated to first occurrence, in order. */
function lifecycle(run: Run): PhaseEntry[] {
  const seen = new Set<TaskPhase>()
  const out: PhaseEntry[] = []
  for (const p of run.phases) {
    if (seen.has(p.phase)) continue
    seen.add(p.phase)
    out.push(p)
  }
  return out
}

interface EvGroup {
  key: string
  phase: TaskPhase
  note?: string
  events: LedgerEvent[]
}

/** Events grouped by the phase in effect when they were recorded. */
function buildGroups(run: Run): EvGroup[] {
  const groups: EvGroup[] = []
  for (const ev of run.events) {
    let seg = run.phases[0]
    for (const p of run.phases) {
      if (p.at <= ev.recorded_at) seg = p
      else break
    }
    const last = groups[groups.length - 1]
    if (last && last.phase === seg.phase) {
      last.events.push(ev)
    } else {
      groups.push({ key: `${seg.phase}-${groups.length}`, phase: seg.phase, note: seg.note, events: [ev] })
    }
  }
  return groups
}

// ── Phase line ───────────────────────────────────────────────────────────────

function PhaseLine({
  phases, current, onTick,
}: { phases: PhaseEntry[]; current: PhaseEntry; onTick: (p: TaskPhase) => void }) {
  return (
    <div
      className="mn-phaseline"
      tabIndex={0}
      role="region"
      aria-label="Lifecycle phase line — tick marks jump to the matching events"
    >
      <ol className="mn-phases">
        {phases.map((p) => (
          <li key={p.phase} className={`mn-phase${p.phase === current.phase ? ' is-current' : ''}`}>
            <button type="button" className="mn-phase-btn" onClick={() => onTick(p.phase)}>
              <span className="mn-phase-tick" aria-hidden="true" />
              <span className="mn-phase-label">{p.phase}</span>
            </button>
          </li>
        ))}
      </ol>
    </div>
  )
}

// ── Tool calls ───────────────────────────────────────────────────────────────

function ToolCalls({ run }: { run: Run }) {
  const [open, setOpen] = useState<string | null>(null)
  if (!run.toolCalls.length) {
    return <p className="mn-empty">No tool calls recorded.</p>
  }
  const maxDur = Math.max(...run.toolCalls.map((t) => t.duration_ms ?? 0), 1)
  return (
    <ol className="mn-rows mn-ledger" aria-label="Tool calls">
      {run.toolCalls.map((t, i) => {
        const isOpen = open === t.id
        return (
          <li key={t.id} className="mn-rise" style={stagger(i)}>
            <button
              type="button"
              className="mn-tcrow"
              aria-expanded={isOpen}
              aria-controls={`mn-tc-${t.id}`}
              onClick={() => setOpen(isOpen ? null : t.id)}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && isOpen) {
                  e.preventDefault()
                  setOpen(null)
                }
              }}
            >
              <span className="mn-num" aria-hidden="true">{String(i + 1).padStart(2, '0')}</span>
              <span className="mn-tcrow-main">
                <span className="mn-tcrow-label">{t.label}</span>
                <span className="mn-tcrow-target">{t.argv_or_target}</span>
              </span>
              <span className="mn-tcrow-meta">
                <span className="mn-tcrow-tier">{tierText(t.mediation)}</span>
                <span className="mn-tcrow-dur">
                  {t.duration_ms != null ? (
                    <>
                      <Bar pct={(t.duration_ms / maxDur) * 100} /> {fmtDur(t.duration_ms)}
                    </>
                  ) : (
                    '—'
                  )}
                </span>
                <span className="mn-tcrow-outcome">
                  <Dot tone={t.outcome === 'allow' ? 'green' : t.outcome === 'deny' ? 'red' : 'amber'} />
                  {t.outcome}
                </span>
              </span>
            </button>
            <div id={`mn-tc-${t.id}`} className={`mn-expand${isOpen ? ' is-open' : ''}`}>
              <div className="mn-expand-in mn-tcdetail">
                <p className="mn-body">{t.summary}</p>
                <p className="mn-small mn-grey">
                  {t.tool} · {fmtTime(t.at)} UTC ·{' '}
                  {t.mediation === 'mediated'
                    ? 'crossed the PAA-controlled boundary — Mediated (T2)'
                    : 'discovered from outside the harness — Observed (T1)'}
                </p>
                {t.pre_sha256 && (
                  <p className="mn-hashline">pre <Hash value={t.pre_sha256} label="pre-digest" /></p>
                )}
                {t.post_sha256 && (
                  <p className="mn-hashline">post <Hash value={t.post_sha256} label="post-digest" /></p>
                )}
              </div>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

// ── Policy ───────────────────────────────────────────────────────────────────

export function PolicyItem({ p, meta }: { p: PolicyDecisionRecord; meta?: string }) {
  const blocked = p.decision === 'STATUS_BLOCKED'
  return (
    <li className="mn-policy">
      <p className="mn-policy-head">
        <span className="mn-policy-verdict">
          <Dot tone={blocked ? 'red' : 'green'} />
          {blocked ? 'Blocked' : 'Approved'}
        </span>
        <span className="mn-policy-perm">{p.permission}</span>
        <span className="mn-policy-risk">
          risk {p.risk_score.toFixed(2)} <Bar pct={p.risk_score * 100} />
        </span>
      </p>
      <p className="mn-policy-proposed">{p.proposed}</p>
      {p.anti_goal_match && <p className="mn-small mn-grey">Anti-goal match — {p.anti_goal_match}</p>}
      <p className="mn-policy-reason">{p.reason}</p>
      <p className="mn-small mn-grey">
        Journaled before decision{p.requires_human_gate ? ' · human gate required' : ''}
        {meta ? ` · ${meta}` : ''}
      </p>
    </li>
  )
}

// ── Events ───────────────────────────────────────────────────────────────────

function EventRow({ ev }: { ev: LedgerEvent }) {
  const [open, setOpen] = useState(false)
  return (
    <li>
      <button
        type="button"
        className="mn-evrow"
        aria-expanded={open}
        aria-controls={`mn-ev-${ev.event_id}`}
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => {
          if (e.key === 'Escape' && open) {
            e.preventDefault()
            setOpen(false)
          }
        }}
      >
        <span className="mn-ev-time">{fmtTime(ev.recorded_at)}</span>
        <span className="mn-ev-main">
          <span className="mn-ev-type">{ev.event_type}</span>
          <span className="mn-ev-summary">{ev.summary}</span>
        </span>
      </button>
      <div id={`mn-ev-${ev.event_id}`} className={`mn-expand${open ? ' is-open' : ''}`}>
        <div className="mn-expand-in mn-evdetail">
          {ev.detail && <p className="mn-body">{ev.detail}</p>}
          <dl className="mn-dl mn-dl--tight">
            <div className="mn-dl-row">
              <dt>Event</dt>
              <dd>seq {ev.seq} · {ev.event_id} · correlation {ev.correlation_id}</dd>
            </div>
            {ev.agent_role && (
              <div className="mn-dl-row">
                <dt>Agent</dt>
                <dd>{ev.agent_role}</dd>
              </div>
            )}
            {ev.phase_after && (
              <div className="mn-dl-row">
                <dt>Phase after</dt>
                <dd>{ev.phase_after}</dd>
              </div>
            )}
            {ev.payload &&
              Object.entries(ev.payload).map(([k, v]) => (
                <div className="mn-dl-row" key={k}>
                  <dt>{k}</dt>
                  <dd>{v === null ? 'null' : String(v)}</dd>
                </div>
              ))}
          </dl>
          <p className="mn-hashline">
            event <Hash value={ev.event_hash} label="event hash" />
            <span className="mn-sep" aria-hidden="true">·</span>
            prev <Hash value={ev.prev_hash} label="previous hash" />
          </p>
        </div>
      </div>
    </li>
  )
}

// ── The view ─────────────────────────────────────────────────────────────────

export function RunsView({ run }: { run: Run }) {
  const groups = useMemo(() => buildGroups(run), [run])
  const phases = useMemo(() => lifecycle(run), [run])
  const [openGroups, setOpenGroups] = useState<ReadonlySet<string>>(new Set())
  const [newest, setNewest] = useState(false)

  const current = run.phases[run.phases.length - 1]

  const toggleGroup = (key: string) =>
    setOpenGroups((prev) => {
      const n = new Set(prev)
      if (n.has(key)) n.delete(key)
      else n.add(key)
      return n
    })

  const jumpToPhase = (phase: TaskPhase) => {
    const g = groups.find((x) => x.phase === phase)
    if (!g) return
    setOpenGroups((prev) => new Set(prev).add(g.key))
    window.setTimeout(() => {
      const li = document.getElementById(`mn-evgroup-${g.key}`)
      li?.scrollIntoView({ behavior: prefersReduced() ? 'auto' : 'smooth', block: 'start' })
      ;(document.getElementById(`mn-evgroup-btn-${g.key}`) as HTMLButtonElement | null)?.focus({
        preventScroll: true,
      })
    }, 200)
  }

  const display = useMemo(
    () =>
      newest
        ? [...groups].reverse().map((g) => ({ ...g, events: [...g.events].reverse() }))
        : groups,
    [groups, newest],
  )

  return (
    <div className="mn-view">
      <ViewHead title="Runs" lead={run.task.goal} note={run.caveat} />
      <p className="mn-small mn-grey mn-switchline mn-noprint">
        Viewing <span className="mn-tab">{run.id}</span> · <RunSwitcher run={run} /> · or press ⌘K
      </p>

      <Section id="mn-facts" title="Facts">
        <FactSheet run={run} />
      </Section>

      <Section id="mn-lifecycle" title="Lifecycle">
        <PhaseLine phases={phases} current={current} onTick={jumpToPhase} />
        {current.note && (
          <p className="mn-small mn-grey">
            Current phase — {current.phase}: {current.note}
          </p>
        )}
      </Section>

      <Section id="mn-tools" title="Tool calls">
        <ToolCalls run={run} />
      </Section>

      <Section id="mn-policy" title="Policy">
        {run.policy.length === 0 ? (
          <p className="mn-empty">No policy decisions recorded.</p>
        ) : (
          <ul className="mn-rows" aria-label="Policy decisions">
            {run.policy.map((p) => (
              <PolicyItem key={p.id} p={p} meta={`${fmtTime(p.at)} UTC`} />
            ))}
          </ul>
        )}
      </Section>

      <Section
        id="mn-events"
        title="Events"
        aside={
          <span className="mn-toggle" role="group" aria-label="Sort events">
            <button type="button" className={newest ? 'is-active' : ''} aria-pressed={newest} onClick={() => setNewest(true)}>
              Newest first
            </button>
            <span className="mn-sep" aria-hidden="true">·</span>
            <button type="button" className={!newest ? 'is-active' : ''} aria-pressed={!newest} onClick={() => setNewest(false)}>
              Oldest first
            </button>
          </span>
        }
      >
        <ul className="mn-rows" aria-label="Event ledger, grouped by phase">
          {display.map((g, i) => {
            const isOpen = openGroups.has(g.key)
            const times = g.events.map((e) => e.recorded_at).sort()
            return (
              <li key={g.key} id={`mn-evgroup-${g.key}`} className="mn-rise" style={stagger(i)}>
                <button
                  type="button"
                  id={`mn-evgroup-btn-${g.key}`}
                  className="mn-evgroup"
                  aria-expanded={isOpen}
                  aria-controls={`mn-evgroup-panel-${g.key}`}
                  onClick={() => toggleGroup(g.key)}
                  onKeyDown={(e) => {
                    if (e.key === 'Escape' && isOpen) {
                      e.preventDefault()
                      toggleGroup(g.key)
                    }
                  }}
                >
                  <span className="mn-arrow" aria-hidden="true">{isOpen ? '↓' : '→'}</span>
                  <span className="mn-evgroup-name">{g.phase}</span>
                  {g.note && <span className="mn-evgroup-note">{g.note}</span>}
                  <span className="mn-evgroup-count">
                    {g.events.length} {g.events.length === 1 ? 'event' : 'events'}
                  </span>
                  <span className="mn-evgroup-time">
                    {fmtTime(times[0])} – {fmtTime(times[times.length - 1])}
                  </span>
                </button>
                <div id={`mn-evgroup-panel-${g.key}`} className={`mn-expand${isOpen ? ' is-open' : ''}`}>
                  <div className="mn-expand-in">
                    <ul className="mn-evlist">
                      {g.events.map((ev) => (
                        <EventRow key={ev.event_id} ev={ev} />
                      ))}
                    </ul>
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      </Section>
    </div>
  )
}

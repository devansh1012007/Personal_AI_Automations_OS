// ─────────────────────────────────────────────────────────────────────────────
// Area 02 · Flight Recorder — the per-run execution console
// Run selector as raised toggle pills; the flight record lives in one long
// inset well: phases on a raised rail, tool calls as pressed rows (expandable
// to digests), the sandbox as a capabilities plate, policy as engraved plaques.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useRef, useState } from 'react'
import type { Run, ToolCall } from '../../data/types'
import { RUNS, primaryRun } from '../../data/scenario'
import {
  ChapterHead,
  DecisionChip,
  DigestButton,
  OutcomeChip,
  PitToggle,
  RunPills,
  Scroll,
  SectionHead,
  StateChip,
  TierChip,
  fmtDur,
  fmtTime,
  prefersReducedMotion,
  stateAccent,
  usePl,
} from './ui'

type TierFilter = 'all' | 'T2' | 'T1' | 'denied'

const TIER_FILTERS: { key: TierFilter; label: string }[] = [
  { key: 'all', label: 'All calls' },
  { key: 'T2', label: 'Mediated (T2)' },
  { key: 'T1', label: 'Observed (T1)' },
  { key: 'denied', label: 'Denied' },
]

export function RecorderChapter({
  runId,
  onSelectRun,
  nonce,
}: {
  runId: string
  onSelectRun: (id: string) => void
  nonce: number
}) {
  const { announce } = usePl()
  const run: Run = RUNS.find((r) => r.id === runId) ?? primaryRun
  const [query, setQuery] = useState('')
  const [tier, setTier] = useState<TierFilter>('all')
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set())
  const wellRef = useRef<HTMLDivElement>(null)
  const seenNonce = useRef(nonce)

  // A dial press (or an attention item) sends the console well into view.
  useEffect(() => {
    if (nonce !== seenNonce.current) {
      seenNonce.current = nonce
      wellRef.current?.scrollIntoView({
        behavior: prefersReducedMotion() ? 'auto' : 'smooth',
        block: 'start',
      })
    }
  }, [nonce])

  const calls = useMemo(() => {
    const q = query.trim().toLowerCase()
    return run.toolCalls.filter((c) => {
      if (tier === 'T2' && c.tier !== 'T2') return false
      if (tier === 'T1' && c.tier !== 'T1') return false
      if (tier === 'denied' && c.outcome !== 'deny') return false
      if (!q) return true
      return [c.tool, c.argv_or_target, c.label, c.summary]
        .join(' ')
        .toLowerCase()
        .includes(q)
    })
  }, [run, query, tier])

  const toggle = (id: string) => {
    setOpen((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const onFilter = (key: TierFilter) => {
    setTier(key)
    const label = TIER_FILTERS.find((f) => f.key === key)?.label ?? key
    announce(
      `Tool call filter: ${label} — ${countOf(run, key)} of ${run.toolCalls.length} rows shown`,
    )
  }

  return (
    <div className="pl-recorder">
      <ChapterHead
        area="Area 02 · Flight Recorder"
        title="The console, per run"
        lead={
          <>
            One inset well holds the whole flight record: phases on a raised
            rail, tool calls as pressed rows, the sandbox as a capabilities
            plate, policy decisions as engraved plaques.
          </>
        }
      />

      {/* ── Run selector — raised toggle pills ─────────────────────────── */}
      <RunPills runId={run.id} onSelect={onSelectRun} label="Flight recorder — run selector" />

      {/* ── The well ──────────────────────────────────────────────────── */}
      <div ref={wellRef} className="pl-well" tabIndex={-1}>
        {/* Console head — flat, inside the well */}
        <div className="pl-console-head">
          <div className="pl-console-title">
            <StateChip status={run.status} />
            <h2 className="pl-console-h2">
              <span className="pl-mono">{run.id}</span> — {run.label}
            </h2>
          </div>
          <p className="pl-console-goal">{run.task.goal}</p>
          <div className="pl-statrow">
            <span className="pl-stat">
              <span className="pl-stat-label">mandate</span>
              <span className="pl-stat-value">
                {run.mandate.id} · {run.mandate.basis}
              </span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">harness</span>
              <span className="pl-stat-value">
                {run.task.harness} {run.task.harness_version}
              </span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">modality</span>
              <span className="pl-stat-value">{run.task.modality}</span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">started</span>
              <span className="pl-stat-value">{fmtTime(run.started_at)}</span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">ended</span>
              <span className="pl-stat-value">
                {run.ended_at ? fmtTime(run.ended_at) : '— not ended —'}
              </span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">duration</span>
              <span className="pl-stat-value">{fmtDur(run.duration_ms)}</span>
            </span>
          </div>
          <p className="pl-console-caveat">{run.caveat}</p>
        </div>

        {/* ── Phases — a raised rail with engraved markers ─────────────── */}
        <section className="pl-well-sec" aria-labelledby="pl-h-phases">
          <SectionHead
            id="pl-h-phases"
            num="A"
            title="Phases"
            note="raised rail · engraved markers · ledger order"
          />
          <Scroll label="Phase rail — lifecycle phases in ledger order" className="pl-phase-scroll">
            <div className="pl-phases">
              {run.phases.map((p, i) => {
                const terminal = i === run.phases.length - 1
                return (
                  <div
                    key={`${p.phase}-${p.at}`}
                    className={`pl-phase${terminal ? ' is-terminal' : ''}`}
                    title={p.note ? `${p.phase} — ${p.note}` : p.phase}
                  >
                    <span
                      className={`pl-phase-mark pl-phase-mark--${terminal ? stateAccent(run.status) : 'rest'}`}
                      aria-hidden="true"
                    />
                    <span className="pl-phase-name">{p.phase}</span>
                    <span className="pl-phase-at">{fmtTime(p.at)}</span>
                    {p.note && <span className="pl-phase-note">{p.note}</span>}
                  </div>
                )
              })}
            </div>
          </Scroll>
        </section>

        {/* ── Tool calls — pressed rows, expandable to digests ─────────── */}
        <section className="pl-well-sec" aria-labelledby="pl-h-calls">
          <SectionHead
            id="pl-h-calls"
            num="B"
            title="Tool calls"
            note={`${run.toolCalls.length} recorded · press a row to unfold digests`}
          />
          <div className="pl-filterbar">
            <input
              type="search"
              className="pl-input"
              placeholder="Filter calls — tool, target, summary…"
              aria-label="Filter tool calls by text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <div className="pl-pills pl-pills--sm" role="group" aria-label="Filter by tier or outcome">
              {TIER_FILTERS.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  className={`pl-pill pl-pill--sm${tier === f.key ? ' is-on' : ''}`}
                  aria-pressed={tier === f.key}
                  onClick={() => onFilter(f.key)}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>

          {calls.length === 0 ? (
            <p className="pl-empty">No tool calls match this filter.</p>
          ) : (
            <ul className="pl-tcs">
              {calls.map((c) => (
                <ToolRow
                  key={c.id}
                  call={c}
                  open={open.has(c.id)}
                  onToggle={() => toggle(c.id)}
                />
              ))}
            </ul>
          )}
          <p className="pl-fine">
            Every call is journaled as a proposal before the policy verdict —
            denied rows never executed.
          </p>
        </section>

        {/* ── Sandbox — capabilities plate, read-only pits ─────────────── */}
        <section className="pl-well-sec" aria-labelledby="pl-h-sandbox">
          <SectionHead
            id="pl-h-sandbox"
            num="C"
            title="Sandbox"
            note="capabilities plate · recorded state, read-only"
          />
          <div className="pl-pits">
            <PitToggle name="backend" on word={run.sandbox.backend} note="recorded backend" />
            <PitToggle name="isolation" on word={run.sandbox.isolation} note="recorded isolation level" />
            <PitToggle name="memory cap" on word={`${run.sandbox.memory_mb.toLocaleString('en-US')} MB`} note="watchdog limit" />
            <PitToggle name="cpu cores" on word={`${run.sandbox.cpu_cores} cores`} note="recorded allocation" />
            <PitToggle name="timeout" on word={`${run.sandbox.timeout_seconds.toLocaleString('en-US')} s`} note="recorded ceiling" />
            <PitToggle name="network egress" on={false} word="denied" note="network: false — no egress granted" />
            <PitToggle name="workspace jail" on word={run.sandbox.workspace_jail} note="confined to the mandate workspace" />
          </div>
          <p className="pl-fine">
            Recorded state — the pits replay what the sandbox recorded. They are
            not controls; nothing here can be re-granted.
          </p>
        </section>

        {/* ── Policy — engraved plaques ────────────────────────────────── */}
        <section className="pl-well-sec" aria-labelledby="pl-h-policy">
          <SectionHead
            id="pl-h-policy"
            num="D"
            title="Policy decisions"
            note="engraved plaques · exact reason text · deterministic"
          />
          <div className="pl-plaques">
            {run.policy.map((pol) => (
              <article key={pol.id} className="pl-plaque">
                <header className="pl-plaque-head">
                  <span className="pl-mono pl-plaque-perm">{pol.permission}</span>
                  <DecisionChip decision={pol.decision} />
                  <span className="pl-mono pl-plaque-risk">
                    risk {pol.risk_score.toFixed(2)}
                  </span>
                  {pol.requires_human_gate && (
                    <span className="pl-chip pl-chip--amber">human gate required</span>
                  )}
                  <span className="pl-mono pl-plaque-at">{fmtTime(pol.at)}</span>
                </header>
                <p className="pl-plaque-reason">“{pol.reason}”</p>
                {pol.anti_goal_match && (
                  <p className="pl-plaque-anti">
                    anti-goal match — <span className="pl-word-coral">{pol.anti_goal_match}</span>
                  </p>
                )}
                <p className="pl-plaque-proposed">
                  proposed: <span className="pl-mono">{pol.proposed}</span>
                </p>
                <p className="pl-plaque-badge">
                  <span className="pl-chip pl-chip--ink">journaled before decision</span>
                  <span className="pl-plaque-badge-note">
                    the ledger saw the proposal first
                  </span>
                </p>
              </article>
            ))}
          </div>
          <p className="pl-fine">
            Verdicts come from the rule table. No model is consulted — a model
            can be argued into yes; this table cannot.
          </p>
        </section>
      </div>
    </div>
  )
}

function countOf(run: Run, key: TierFilter): number {
  if (key === 'all') return run.toolCalls.length
  if (key === 'denied') return run.toolCalls.filter((c) => c.outcome === 'deny').length
  return run.toolCalls.filter((c) => c.tier === key).length
}

function ToolRow({
  call,
  open,
  onToggle,
}: {
  call: ToolCall
  open: boolean
  onToggle: () => void
}) {
  return (
    <li className={`pl-tc${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="pl-tc-row"
        aria-expanded={open}
        onClick={onToggle}
        title={open ? 'Fold this call' : 'Unfold digests for this call'}
      >
        <span className="pl-tc-tool">{call.tool}</span>
        <span className="pl-tc-argv">{call.argv_or_target}</span>
        <TierChip tier={call.tier} />
        <OutcomeChip outcome={call.outcome} />
        <span className="pl-tc-dur">
          {call.duration_ms != null ? fmtDur(call.duration_ms) : '— no completion row —'}
        </span>
        <span className="pl-tc-caret" aria-hidden="true">
          {open ? 'fold' : 'unfold'}
        </span>
      </button>
      {open && (
        <div className="pl-tc-detail">
          <p className="pl-tc-summary">{call.summary}</p>
          <div className="pl-tc-digests">
            <p className="pl-tc-when">
              <span className="pl-stat-label">recorded</span>{' '}
              <span className="pl-mono">{fmtTime(call.at)}</span>
            </p>
            {call.pre_sha256 && (
              <p className="pl-tc-dg">
                <span className="pl-stat-label">pre</span>{' '}
                <DigestButton hash={call.pre_sha256} label={`pre_sha256 — ${call.id}`} />
              </p>
            )}
            {call.post_sha256 && (
              <p className="pl-tc-dg">
                <span className="pl-stat-label">post</span>{' '}
                <DigestButton hash={call.post_sha256} label={`post_sha256 — ${call.id}`} />
              </p>
            )}
            {!call.pre_sha256 && !call.post_sha256 && (
              <p className="pl-tc-dg">
                <span className="pl-stat-label">digests</span> none recorded for
                this call
              </p>
            )}
          </div>
        </div>
      )}
    </li>
  )
}

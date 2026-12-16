// ─────────────────────────────────────────────────────────────────────────────
// Concept 18 · Agent Metropolis — District 2: AUTOMATION QUARTER
// The executions detail: a signage run selector, then the selected run's
// construction log — phase rail, searchable tool calls, sandbox plate and
// policy plaques quoting the exact rule text.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import { RUNS } from '../../data/scenario'
import {
  ChapterHead,
  PhaseRail,
  PolicyPlaques,
  Plate,
  SandboxPlate,
  Scroll,
  SecHead,
  StatusChip,
  TierChip,
  ToolCallsTable,
  fmtClock,
  fmtDur,
  statusWord,
  useMt,
  verifyStateOf,
} from './ui'

export function QuarterChapter({ runId }: { runId: string }) {
  const { openNotice, openRun } = useMt()
  const [query, setQuery] = useState('')
  const run = RUNS.find((r) => r.id === runId) ?? RUNS[0]

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return run.toolCalls
    return run.toolCalls.filter((c) =>
      [c.id, c.tool, c.label, c.argv_or_target, c.tier, c.mediation, c.outcome]
        .join(' ')
        .toLowerCase()
        .includes(q),
    )
  }, [run, query])

  const m = run.mandate

  return (
    <div className="mt-chapter">
      <ChapterHead
        code="D2"
        title="Automation Quarter"
        lead={
          <>
            One construction log per run. Tool calls carry their tiers in words — Mediated (T2) crossed a PAA-controlled
            boundary, Observed (T1) was seen from outside the harness. Policy plaques quote the rule table exactly.
          </>
        }
      />

      {/* run selector — signage tabs */}
      <div className="mt-scroll mt-runtabs-scroll" tabIndex={0} role="region" aria-label="Run selector">
        <div className="mt-runtabs" role="tablist" aria-label="Runs">
          {RUNS.map((r) => {
            const active = r.id === run.id
            return (
              <button
                key={r.id}
                type="button"
                role="tab"
                aria-selected={active}
                className={`mt-runtab${active ? ' is-active' : ''}`}
                onClick={() => {
                  setQuery('')
                  openRun(r.id)
                }}
              >
                <span className="mt-mono mt-runtab-id">{r.id}</span>
                <span className="mt-runtab-label">{r.label}</span>
                <span className={`mt-runtab-status mt-runtab-status--${r.status}`}>{statusWord(r)}</span>
              </button>
            )
          })}
        </div>
      </div>
      <p className="mt-runswitch-note">
        Selecting a tab above follows the shared run state — every run is reachable from every district.
      </p>

      <div className="mt-quarter-grid">
        <div className="mt-quarter-main">
          <Plate
            title={`Construction log — ${run.id}`}
            right={
              <span className="mt-plate-chips">
                <StatusChip run={run} /> <span className="mt-chip mt-chip--auto">{verifyStateOf(run)}</span>
              </span>
            }
          >
            <p className="mt-goal">{run.task.goal}</p>
            <p className="mt-summary">{run.summary}</p>
            <dl className="mt-spec mt-spec--row4">
              <div className="mt-spec-row">
                <dt>harness</dt>
                <dd className="mt-mono">
                  {run.task.harness} {run.task.harness_version}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>modality</dt>
                <dd className="mt-mono">{run.task.modality}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>window</dt>
                <dd className="mt-mono">
                  {fmtClock(run.started_at)}Z{run.ended_at ? ` → ${fmtClock(run.ended_at)}Z` : ' → open'}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>duration</dt>
                <dd className="mt-mono">{fmtDur(run.duration_ms)}</dd>
              </div>
            </dl>
          </Plate>

          <SecHead num="Q·1" title="Phase rail" />
          <div className="mt-scroll mt-phase-scroll" tabIndex={0} role="region" aria-label="Phase rail">
            <PhaseRail phases={run.phases} />
          </div>

          <SecHead
            num="Q·2"
            title="Tool calls"
            right={
              <label className="mt-search">
                <span className="mt-search-label">Search tool calls</span>
                <input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="tool, target, tier…"
                  aria-label="Search tool calls by tool, target, tier or outcome"
                />
              </label>
            }
          />
          {filtered.length === 0 ? (
            <p className="mt-dim mt-empty">No tool calls match “{query}”.</p>
          ) : (
            <ToolCallsTable calls={filtered} />
          )}
          {query.trim() !== '' && (
            <p className="mt-search-note mt-mono">
              {filtered.length} / {run.toolCalls.length} rows match
            </p>
          )}

          <SecHead num="Q·3" title="Sandbox plate — containment" />
          <Plate title="Sandbox spec">
            <SandboxPlate run={run} />
            <p className="mt-dim mt-sandbox-note">
              The dashed fence on the map is this spec: every mediated call ran inside the jail, and the network was
              denied — not merely discouraged.
            </p>
          </Plate>

          <SecHead num="Q·4" title="Policy plaques — exact reasons" />
          <PolicyPlaques run={run} />
          {run.id === 'run-91bd0e' && (
            <p className="mt-notice-ref">
              The excavator on the map carries this refusal as a pinned zoning notice.{' '}
              <button type="button" className="mt-linklike" onClick={openNotice}>
                Read the violation notice (risk 0.92)
              </button>
              .
            </p>
          )}
        </div>

        <aside className="mt-quarter-side">
          <Plate title="Mandate stub" tone="teal">
            <dl className="mt-spec">
              <div className="mt-spec-row">
                <dt>permit no.</dt>
                <dd className="mt-mono">{m.id}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>requester</dt>
                <dd className="mt-mono">{m.requester_asserted.id}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>basis</dt>
                <dd>{m.basis}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>identity assurance</dt>
                <dd>{m.identity_assurance}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>profile</dt>
                <dd className="mt-mono">{m.policy.profile}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>budget</dt>
                <dd className="mt-mono">
                  {m.scope.budget.tokens.toLocaleString('en-US')} tok · {m.scope.budget.wall_clock_minutes} min
                </dd>
              </div>
            </dl>
          </Plate>

          <Plate title="Tier ledger of this site">
            <ul className="mt-tierlist">
              {run.toolCalls.map((c) => (
                <li key={c.id} className="mt-tierrow">
                  <span className="mt-mono mt-tierrow-id">{c.id}</span>
                  <TierChip tier={c.tier} />
                  <span className={`mt-outcome mt-outcome--${c.outcome}`}>{c.outcome}</span>
                </li>
              ))}
              {run.toolCalls.length === 0 && <li className="mt-dim">No tool calls recorded.</li>}
            </ul>
          </Plate>

          <Plate title="Caveat" tone="orange">
            <p className="mt-caveat">{run.caveat}</p>
          </Plate>
        </aside>
      </div>
    </div>
  )
}

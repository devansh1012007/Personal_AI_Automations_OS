// ─────────────────────────────────────────────────────────────────────────────
// Concept 14 · Classifieds — the authority page
// Area 5 of 5 (Authority): policy rules and mandates as classified ads set in
// agate — the deterministic notice, the mandates that granted the edition's
// runs, the sandbox's capabilities, the rules that said no, and the trust
// notes filed as letters to the editor.
// ─────────────────────────────────────────────────────────────────────────────

import { ATTENTION, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import type { ReactNode } from 'react'
import { fmtTime } from './ui'

// ── Ad shells ───────────────────────────────────────────────────────────────

function Ad({
  head,
  children,
  variant,
}: {
  head: string
  children: ReactNode
  variant?: 'notice' | 'rule'
}) {
  return (
    <section className={`bs-ad${variant ? ` bs-ad--${variant}` : ''}`}>
      <h3 className="bs-ad-h">{head}</h3>
      <div className="bs-ad-body">{children}</div>
    </section>
  )
}

// ── The page ────────────────────────────────────────────────────────────────

export function ClassifiedsSection() {
  const denied = RUNS.find((r) => r.scenario === 'denied')
  const profiles = RUNS.reduce<Record<string, number>>((acc, r) => {
    const p = r.mandate.policy.profile
    acc[p] = (acc[p] ?? 0) + 1
    return acc
  }, {})
  const approval = primaryRun.bundle?.approvals[0]
  const critical = ATTENTION.filter((a) => a.severity === 'critical').length
  const warnings = ATTENTION.filter((a) => a.severity === 'warning').length
  const infos = ATTENTION.filter((a) => a.severity === 'info').length

  return (
    <div className="bs-sheet">
      <header className="bs-sechead">
        <p className="bs-runhead">
          <span className="bs-runhead-l">The Ledger Gazette</span>
          <span className="bs-runhead-c">Classifieds</span>
          <span className="bs-runhead-r">Page 5 · Seeded Edition</span>
        </p>
        <h1 className="bs-h1">Classifieds</h1>
        <p className="bs-sechead-deck">
          The authority page, set in agate: who may act, under which rule, with what
          budget — and the notices the deterministic table publishes when it refuses.
          Rates: one mandate per line.
        </p>
      </header>

      <div className="bs-class-grid">
        {/* The standing notice */}
        <Ad head="Notice — Deterministic Policy" variant="notice">
          <p className="bs-ad-lede">
            A model can be argued into yes; the table cannot.
          </p>
          <p>
            Rule-table verdicts on permissions and risk. No model is ever consulted.
            Every proposal is journalled before its decision — the ledger sees
            proposals first, verdicts second.
          </p>
        </Ad>

        {/* The mandates */}
        {RUNS.map((r) => (
          <Ad key={r.mandate.id} head={`Mandate ${r.mandate.id} — granted`}>
            <p>
              basis <strong>{r.mandate.basis}</strong> · requester{' '}
              {r.mandate.requester_asserted.kind} {r.mandate.requester_asserted.id} ·
              identity assurance: {r.mandate.identity_assurance}
            </p>
            <p>
              profile {r.mandate.policy.label} · budget{' '}
              {r.mandate.scope.budget.tokens.toLocaleString('en-US')} tokens /{' '}
              {r.mandate.scope.budget.wall_clock_minutes} min · mode{' '}
              {r.mandate.scope.permission_mode}
            </p>
            <p>
              for {r.id} — {r.label}
            </p>
            {r.mandate.basis === 'inferred' && (
              <p className="bs-ad-flag">
                Inferred basis is recorded as evidence that authority was NOT
                explicitly granted.
              </p>
            )}
          </Ad>
        ))}

        {/* Sandbox capabilities */}
        <Ad head="Sandbox — Capabilities, Honestly Stated">
          <p>
            backend {primaryRun.sandbox.backend} · {primaryRun.sandbox.isolation}{' '}
            isolation · {primaryRun.sandbox.memory_mb.toLocaleString('en-US')} MB
            memory · {primaryRun.sandbox.cpu_cores} cores · timeout{' '}
            {primaryRun.sandbox.timeout_seconds.toLocaleString('en-US')}s
          </p>
          <p>
            network: <strong>denied</strong> — no egress, ever · jailed to{' '}
            {primaryRun.sandbox.workspace_jail}
          </p>
          <p className="bs-ad-flag">
            The jail is the offer. Everything outside it is a denial waiting to
            happen.
          </p>
        </Ad>

        {/* The rules that said no */}
        {denied?.policy.map((p) => (
          <Ad key={p.id} head={`Rule — ${p.permission}`} variant="rule">
            <p>
              “{p.reason}”
            </p>
            <p>
              anti-goal: {p.anti_goal_match} · risk {p.risk_score} · decision{' '}
              <strong>{p.decision}</strong> · journalled before decision
            </p>
          </Ad>
        ))}

        {/* Policy profiles */}
        <Ad head="Policy Profiles — In Force This Edition">
          <p>read_only · workspace_write · ask_on_sensitive · ci_verify_only</p>
          <p>
            {Object.entries(profiles)
              .map(([p, n]) => `${p} (${n} run${n === 1 ? '' : 's'})`)
              .join(' · ')}
          </p>
          <p className="bs-ad-flag">
            The profile is pinned by sha256 — a model cannot negotiate it mid-run.
          </p>
        </Ad>

        {/* Approvals notice */}
        {approval && (
          <Ad head="Notice of Approval — As Asserted">
            <p>
              decision <strong>{approval.decision}</strong> · approver{' '}
              {approval.approver_asserted.kind} {approval.approver_asserted.id} ·
              recorded {fmtTime(approval.recorded_at)}
            </p>
            <p>“{approval.note}”</p>
            <p className="bs-ad-flag">
              The approver is asserted, not authenticated — the record says so.
            </p>
          </Ad>
        )}

        {/* Positions vacant — the agents */}
        <Ad head="The Desks — Positions & Remits">
          <p>
            <strong>orchestrator</strong> (model) — composes the plan and routes
            steps; proposes, never decides.
          </p>
          <p>
            <strong>policy</strong> (deterministic) — rule-table verdicts on
            permissions and risk; no model is ever consulted.
          </p>
          <p>
            <strong>coder specialist</strong> (model) — executes coding steps through
            the record proxy (the Mediated (T2) surface).
          </p>
          <p>
            <strong>observer</strong> (observer) — runs any CLI and records
            manifest/git deltas from outside the harness; does not claim the harness
            behaved. The Observed (T1) desk.
          </p>
        </Ad>

        {/* Attention, as the paper's own wire */}
        <Ad head="The Wire — Open Items">
          <p>
            {ATTENTION.length} open items across the edition: {critical} critical (the
            parked unknown outcome), {warnings} warnings (the incomplete bundle, the
            blocked lineage), {infos} for the record (the completed recovery sweep).
          </p>
          <p className="bs-ad-flag">
            The wire is derived state, rebuilt by replay — the ledger is truth.
          </p>
        </Ad>
      </div>

      {/* ── Letters to the editor — the trust notes ─────────────────────── */}
      <section className="bs-letters" aria-labelledby="bs-letters-h">
        <h2 id="bs-letters-h" className="bs-sec-h">
          Letters to the Editor
        </h2>
        <p className="bs-sec-note">
          The paper's standing distinctions between what is proven, what is asserted
          and what is unknown — filed by the trust desk, printed in full.
        </p>
        <div className="bs-letters-grid">
          {TRUST_NOTES.map((n) => (
            <article key={n.id} className="bs-letter">
              <h3 className="bs-letter-h">{n.headline}</h3>
              <p className="bs-letter-body">
                To the Editor: {n.body}
              </p>
              <p className="bs-letter-ref">Ref. {n.id} · trust desk</p>
            </article>
          ))}
        </div>
      </section>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Concept 12 · Ambient Agent — THE HOUSE RULES (authority)
//
// Policy as placards on a wall: the deterministic table (models propose, the
// table decides), mandate M-0421, the sandbox, and what the table refused —
// with the trust notes as quiet margin annotations, small and perfectly
// readable.
// ─────────────────────────────────────────────────────────────────────────────

import { AGENTS, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import type { ReactNode } from 'react'
import {
  Field,
  Fields,
  HashBtn,
  RoomHead,
  Scroll,
  fmtInt,
  fmtStamp,
} from './ui'

// ── Placard shell ───────────────────────────────────────────────────────────

function Placard({
  num,
  title,
  sub,
  children,
}: {
  num: string
  title: string
  sub?: string
  children: ReactNode
}) {
  return (
    <section className="am-placard">
      <header className="am-placard-head">
        <span className="am-placard-num am-mono">{num}</span>
        <div>
          <h2 className="am-placard-title">{title}</h2>
          {sub && <p className="am-placard-sub">{sub}</p>}
        </div>
      </header>
      {children}
    </section>
  )
}

// ── Placard i — the deterministic table ─────────────────────────────────────

function TablePlacard() {
  // every policy decision in the scenario, verbatim verdicts
  const rows = RUNS.flatMap((r) =>
    r.policy.map((p) => ({
      run: r.id,
      permission: p.permission,
      blocked: p.decision === 'STATUS_BLOCKED',
      risk: p.risk_score,
      gate: p.requires_human_gate,
    })),
  )

  return (
    <Placard
      num="i"
      title="the deterministic table"
      sub="Models propose; deterministic policy decides."
    >
      <blockquote className="am-quote">
        No model is ever consulted — a model can be argued into yes; the table
        cannot.
      </blockquote>
      <ul className="am-agents">
        {AGENTS.map((a) => (
          <li key={a.role} className={`am-agent am-agent--${a.kind}`}>
            <span className="am-agent-role">{a.role}</span>
            <span className="am-agent-kind">{a.kind}</span>
            <span className="am-agent-desc">{a.description}</span>
          </li>
        ))}
      </ul>
      <h3 className="am-placard-h3">the table's record this scenario</h3>
      <Scroll label="Policy decisions across all runs — scrollable table">
        <table className="am-readtable">
          <thead>
            <tr>
              <th scope="col">run</th>
              <th scope="col">permission</th>
              <th scope="col">verdict</th>
              <th scope="col">risk</th>
              <th scope="col">human gate</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.run}-${r.permission}`}>
                <td className="am-mono">{r.run}</td>
                <td className="am-mono">{r.permission}</td>
                <td>
                  <span className={r.blocked ? 'am-verdict am-verdict--blocked' : 'am-verdict'}>
                    {r.blocked ? 'blocked' : 'approved'}
                  </span>
                </td>
                <td className="am-mono">{r.risk.toFixed(2)}</td>
                <td>{r.gate ? 'required' : 'not required'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Scroll>
    </Placard>
  )
}

// ── Placard ii — mandate M-0421 ─────────────────────────────────────────────

function MandatePlacard() {
  const m = primaryRun.mandate
  const others = RUNS.filter((r) => r.mandate.id !== m.id)
  const approval = primaryRun.bundle?.approvals[0]

  return (
    <Placard
      num="ii"
      title="the mandate — M-0421"
      sub="Authority is scoped, budgeted, and recorded — including when it was never explicitly granted."
    >
      <Fields>
        <Field k="requester">
          {m.requester_asserted.id} <span className="am-td-dim">({m.requester_asserted.kind})</span>
        </Field>
        <Field k="basis">{m.basis} — asked for, not inferred</Field>
        <Field k="identity assurance">
          {m.identity_assurance} — v0 honesty: requester identity is asserted, never authenticated
        </Field>
        <Field k="policy profile">
          {m.policy.label} · <HashBtn hash={m.policy.sha256} label="policy sha256 — M-0421" />
        </Field>
        <Field k="scope">
          <span className="am-mono">{m.scope.workspace}</span> · {m.scope.permission_mode}
        </Field>
        <Field k="budget">
          {fmtInt(m.scope.budget.tokens)} tokens · {m.scope.budget.wall_clock_minutes} min wall
          clock
        </Field>
      </Fields>

      <h3 className="am-placard-h3">the other mandates in this scenario</h3>
      <ul className="am-mandates">
        {others.map((r) => (
          <li key={r.mandate.id} className="am-mandate">
            <span className="am-mono am-mandate-id">{r.mandate.id}</span>
            <span>
              basis {r.mandate.basis}
              {r.mandate.basis === 'inferred'
                ? ' — recorded as evidence that authority was NOT explicitly granted'
                : ''}{' '}
              · {r.mandate.policy.label}
            </span>
          </li>
        ))}
      </ul>

      {approval && (
        <p className="am-placard-foot">
          One approval recorded: {approval.approver_asserted.id} (asserted
          approver) — {approval.decision} at {fmtStamp(approval.recorded_at)}. “{approval.note}”
        </p>
      )}
    </Placard>
  )
}

// ── Placard iii — the sandbox ───────────────────────────────────────────────

function SandboxPlacard() {
  const sb = primaryRun.sandbox
  const limits = RUNS.map((r) => ({
    id: r.id,
    mem: r.sandbox.memory_mb,
    cores: r.sandbox.cpu_cores,
    timeout: r.sandbox.timeout_seconds,
  }))

  return (
    <Placard
      num="iii"
      title="the sandbox"
      sub="The boundary of the world: effects resolve inside the jail, or they do not happen."
    >
      <ul className="am-caps">
        <li className="am-cap">
          <span className="am-cap-k">backend</span>
          <span className="am-mono">{sb.backend}</span>
        </li>
        <li className="am-cap">
          <span className="am-cap-k">isolation</span>
          <span className="am-mono">{sb.isolation}</span>
        </li>
        <li className="am-cap">
          <span className="am-cap-k">network</span>
          <span>{sb.network ? 'allowed' : 'denied — egress was refused at the table (see run-91bd0e)'}</span>
        </li>
        <li className="am-cap">
          <span className="am-cap-k">workspace jail</span>
          <span className="am-mono">{sb.workspace_jail}</span>
        </li>
        <li className="am-cap">
          <span className="am-cap-k">per-run limits</span>
          <span className="am-cap-list">
            {limits.map((l) => (
              <span key={l.id} className="am-mono">
                {l.id}: {fmtInt(l.mem)} MB · {l.cores} {l.cores === 1 ? 'core' : 'cores'} ·{' '}
                {fmtInt(l.timeout)}s
              </span>
            ))}
          </span>
        </li>
      </ul>
      <p className="am-placard-foot">
        Proposals are journalled before decisions — every permission in this
        scenario was evaluated by the table, in the open.
      </p>
    </Placard>
  )
}

// ── Placard iv — what the table refused ─────────────────────────────────────

function RefusalsPlacard() {
  const denied = RUNS.find((r) => r.scenario === 'denied')!
  return (
    <Placard
      num="iv"
      title="what the table refused"
      sub="Both refusals quote the exact rule text and the risk score. Neither effect occurred."
    >
      {denied.policy.map((p) => (
        <article key={p.id} className="am-refusal">
          <p className="am-refusal-meta am-mono">
            {p.permission} · risk {p.risk_score.toFixed(2)} ·{' '}
            {p.requires_human_gate ? 'human gate required' : 'no human gate'}
          </p>
          <p className="am-refusal-proposed">
            proposed: <span className="am-mono">{p.proposed}</span>
          </p>
          {p.anti_goal_match != null && (
            <p className="am-refusal-antigoal">anti-goal match: {p.anti_goal_match}</p>
          )}
          <blockquote className="am-quote am-quote--rule">“{p.reason}”</blockquote>
          <p className="am-refusal-journal">
            journalled before the decision — the ledger saw the proposal first,
            always
          </p>
        </article>
      ))}
      <p className="am-placard-foot">
        A denial proves the proxy said no. It does not prove what the harness
        would have done outside the proxy — {denied.caveat.toLowerCase()}
      </p>
    </Placard>
  )
}

// ── THE HOUSE RULES ─────────────────────────────────────────────────────────

export function RoomRules() {
  return (
    <div className="am-rulesroom">
      <RoomHead
        kicker="the house rules · authority"
        title="The table decides"
        lead="Mandates, deterministic rules, and the sandbox — posted as placards. The notes in the margin are this product's honesty floor."
      />

      <div className="am-rulescols">
        <div className="am-placards">
          <TablePlacard />
          <MandatePlacard />
          <SandboxPlacard />
          <RefusalsPlacard />
        </div>

        <aside className="am-margin" aria-label="Trust notes — margin annotations">
          <h2 className="am-margin-title">notes in the margin</h2>
          {TRUST_NOTES.map((t) => (
            <div key={t.id} className="am-note">
              <h3 className="am-note-head">{t.headline}</h3>
              <p className="am-note-body">{t.body}</p>
            </div>
          ))}
          <p className="am-margin-foot">
            Seven distinctions, small on purpose — the way margins are. They
            are readable, and they are load-bearing.
          </p>
        </aside>
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Station 02 — TACTICAL (policy)
// The deflector console: policy decisions for the targeted lineage as event
// cards. A denial is the flagship — an amber deflector event that quotes the
// exact proposed action, the exact rule and the risk score. Plus the doctrine
// panel (deterministic vs model, from the agent roster) and risk readouts.
// ─────────────────────────────────────────────────────────────────────────────

import type { PolicyDecisionRecord, Run } from '../../data/types'
import { AGENTS } from '../../data/scenario'
import { Fact, Panel, RiskMeter, fmtTime, useBridge } from './ui'

export function TacticalStation({ run }: { run: Run }) {
  const blocked = run.policy.filter((p) => p.decision === 'STATUS_BLOCKED')
  const cleared = run.policy.filter((p) => p.decision === 'STATUS_APPROVED')

  return (
    <>
      <header className="hb-station-head">
        <p className="hb-station-kicker">Station 02 · Policy</p>
        <h1 className="hb-h1">Tactical — deflector console</h1>
        <p className="hb-station-lead">
          Deterministic verdicts on every proposal. A deflection is not a failure of the
          ship — it is the shield doing its work: proposals are journalled before the
          decision, and no model is ever consulted.
        </p>
      </header>

      <Panel
        title="Deflector events"
        kicker={`Policy decisions — ${run.id}`}
        right={`${blocked.length} DEFLECTED · ${cleared.length} CLEARED`}
        tone={blocked.length > 0 ? 'amber' : undefined}
      >
        {run.policy.length === 0 && (
          <p className="hb-empty">No policy decisions recorded on this lineage.</p>
        )}
        <div className="hb-defl-stack">
          {[...blocked, ...cleared].map((p) => (
            <DeflectorCard key={p.id} rec={p} />
          ))}
        </div>
      </Panel>

      <RiskReadouts run={run} />
      <Doctrine />
    </>
  )
}

// ── One deflector event card ────────────────────────────────────────────────

function DeflectorCard({ rec }: { rec: PolicyDecisionRecord }) {
  const denied = rec.decision === 'STATUS_BLOCKED'
  return (
    <article className={`hb-defl${denied ? ' hb-defl--blocked' : ''}`}>
      <div className="hb-defl-in">
        <div className="hb-defl-top">
          <h3 className="hb-defl-title">
            {denied ? 'Deflector event' : 'Clearance record'}
          </h3>
          <span className="hb-defl-perm">{rec.permission} · {fmtTime(rec.at)}</span>
        </div>

        <RiskMeter risk={rec.risk_score} />

        <blockquote className="hb-defl-quote">
          <span className="hb-defl-quote-k">Proposed action</span>
          {rec.proposed}
        </blockquote>

        <p className="hb-defl-reason">
          <b>Rule — </b>
          {rec.reason}
        </p>

        {rec.anti_goal_match != null && (
          <blockquote className="hb-defl-quote">
            <span className="hb-defl-quote-k">Anti-goal match</span>
            {rec.anti_goal_match}
          </blockquote>
        )}

        <div className="hb-badge-row">
          <span className={`hb-badge${denied ? ' hb-badge--amber' : ''}`}>
            JOURNALLED BEFORE DECISION — NO MODEL CONSULTED
          </span>
          {rec.requires_human_gate && (
            <span className="hb-badge hb-badge--amber">HUMAN GATE REQUIRED</span>
          )}
          <span className={`hb-word ${denied ? 'hb-word--amber' : 'hb-word--ion'}`}>
            {denied ? 'DENIED BY RULE' : 'CLEARED'}
          </span>
        </div>
      </div>
    </article>
  )
}

// ── Risk readouts for the lineage ───────────────────────────────────────────

function RiskReadouts({ run }: { run: Run }) {
  const max = run.policy.reduce((m, p) => Math.max(m, p.risk_score), 0)
  const gates = run.policy.filter((p) => p.requires_human_gate).length
  return (
    <Panel title="Risk readouts" kicker="Deterministic scoring · no model input">
      <RiskMeter risk={max} label="highest risk recorded on this lineage" />
      <dl className="hb-facts" style={{ marginTop: 12 }}>
        <Fact k="Decisions" tone="ion">{run.policy.length}</Fact>
        <Fact k="Deflected">{run.policy.filter((p) => p.decision === 'STATUS_BLOCKED').length}</Fact>
        <Fact k="Cleared">{run.policy.filter((p) => p.decision === 'STATUS_APPROVED').length}</Fact>
        <Fact k="Human gates required">{gates}</Fact>
      </dl>
      <p className="hb-station-lead" style={{ marginTop: 12 }}>
        Risk scores come from the rule table, not from a model. A model can be argued
        into yes; this table cannot.
      </p>
    </Panel>
  )
}

// ── Doctrine — who decides, who proposes, who watches ───────────────────────

function Doctrine() {
  const { targetRun } = useBridge()
  const deterministic = AGENTS.filter((a) => a.kind === 'deterministic')
  const models = AGENTS.filter((a) => a.kind === 'model')
  const observers = AGENTS.filter((a) => a.kind === 'observer')

  return (
    <Panel
      title="Doctrine"
      kicker="Deterministic vs model — the chain of command"
      right={`${AGENTS.length} ROLES`}
    >
      <p className="hb-station-lead" style={{ marginTop: 0, marginBottom: 12 }}>
        Models propose; deterministic policy decides; observers watch from outside. No
        role can promote itself across that line.
      </p>
      <div className="hb-doctrine">
        {deterministic.map((a) => (
          <article className="hb-agent" key={a.role}>
            <p className="hb-agent-role">{a.role}</p>
            <span className="hb-agent-kind">{a.kind}</span>
            <p className="hb-agent-desc">{a.description}</p>
          </article>
        ))}
        {models.map((a) => (
          <article className="hb-agent" key={a.role}>
            <p className="hb-agent-role">{a.role}</p>
            <span className="hb-agent-kind hb-agent-kind--model">{a.kind} — proposes, never decides</span>
            <p className="hb-agent-desc">{a.description}</p>
          </article>
        ))}
        {observers.map((a) => (
          <article className="hb-agent" key={a.role}>
            <p className="hb-agent-role">{a.role}</p>
            <span className="hb-agent-kind">{a.kind}</span>
            <p className="hb-agent-desc">{a.description}</p>
          </article>
        ))}
      </div>
      <p className="hb-station-lead" style={{ marginTop: 12 }}>
        The doctrine holds on every lineage —{' '}
        <button
          type="button"
          className="hb-hash"
          onClick={() => targetRun('run-91bd0e')}
        >
          see the denied run for the shield in action
        </button>
        .
      </p>
    </Panel>
  )
}

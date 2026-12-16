// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Station 05 — OPS (authority)
// Command authority: the mandate card, budget as subsystem bars, capability
// states (read-only, honestly labeled), standing orders (the trust notes), the
// captain's attention queue and the fleet registry of workspaces.
// ─────────────────────────────────────────────────────────────────────────────

import type { Run } from '../../data/types'
import { ATTENTION, TRUST_NOTES, WORKSPACES } from '../../data/scenario'
import {
  ClipButton,
  Fact,
  HashButton,
  Panel,
  fmtDur,
  fmtInt,
  fmtTime,
  useBridge,
} from './ui'

export function OpsStation({ run }: { run: Run }) {
  return (
    <>
      <header className="hb-station-head">
        <p className="hb-station-kicker">Station 05 · Authority</p>
        <h1 className="hb-h1">Ops — command authority</h1>
        <p className="hb-station-lead">
          Who commanded this run, with what budget, under which standing orders — and
          what is waiting for a human right now. Authority is displayed here; it is not
          granted here.
        </p>
      </header>

      <MandateCard run={run} />
      <BudgetBars run={run} />
      <CapabilityStates run={run} />
      <AttentionQueue />
      <StandingOrders />
      <FleetRegistry />
    </>
  )
}

// ── Mandate card ────────────────────────────────────────────────────────────

function MandateCard({ run }: { run: Run }) {
  const m = run.mandate
  return (
    <Panel title="Mandate card" kicker="Command authority for the targeted run" right={m.id}>
      <dl className="hb-facts">
        <Fact k="Mandate" tone="ion">{m.id}</Fact>
        <Fact k="Basis" tone={m.basis === 'inferred' ? 'amber' : undefined}>{m.basis}</Fact>
        <Fact k="Requester (asserted)">{m.requester_asserted.kind} · {m.requester_asserted.id}</Fact>
        <Fact k="Identity assurance">{m.identity_assurance} — never authenticated</Fact>
        <Fact k="Policy profile">{m.policy.label}</Fact>
        <Fact k="Profile sha256">
          <HashButton hash={m.policy.sha256} label={`Policy sha256 — ${m.id}`} />
        </Fact>
        <Fact k="Permission mode">{m.scope.permission_mode}</Fact>
        <Fact k="Workspace">{m.scope.workspace}</Fact>
      </dl>
      {m.basis === 'inferred' && (
        <blockquote className="hb-insp-quote hb-insp-quote--amber" style={{ marginTop: 12 }}>
          <span className="hb-insp-qk">Inferred basis — honesty note</span>
          An inferred basis is recorded as evidence that authority was NOT explicitly
          granted. It is a fact about the mandate, not a permission.
        </blockquote>
      )}
    </Panel>
  )
}

// ── Budget — subsystem bars with consumed markers ───────────────────────────

function BudgetBars({ run }: { run: Run }) {
  const { tokens, wall_clock_minutes } = run.mandate.scope.budget
  const wallPct = Math.min(100, (run.duration_ms / (wall_clock_minutes * 60_000)) * 100)
  return (
    <Panel title="Budget subsystems" kicker="Authorized envelope · targeted run">
      <div className="hb-sub">
        <div className="hb-sub-head">
          <span>Tokens</span>
          <span className="hb-sub-val">{fmtInt(tokens)} AUTHORIZED</span>
        </div>
        <div className="hb-sub-track">
          <div className="hb-sub-fill hb-sub-fill--dim" style={{ width: '100%' }} />
        </div>
        <p className="hb-sub-note">
          CONSUMPTION MARKER: not recorded in the mock data — capacity shown, spent
          unknown.
        </p>
      </div>

      <div className="hb-sub">
        <div className="hb-sub-head">
          <span>Wall clock</span>
          <span className="hb-sub-val">
            {fmtDur(run.duration_ms)} OF {wall_clock_minutes}m
          </span>
        </div>
        <div className="hb-sub-track">
          <div className="hb-sub-fill" style={{ width: `${Math.max(wallPct, 1)}%` }} />
          <span className="hb-sub-marker" style={{ left: `${wallPct}%` }} aria-hidden="true" />
        </div>
        <p className="hb-sub-note">
          CONSUMED MARKER AT {wallPct.toFixed(0)}% — flight time vs authorized wall clock.
        </p>
      </div>
    </Panel>
  )
}

// ── Capability states — read-only system states, honestly labeled ───────────

function CapabilityStates({ run }: { run: Run }) {
  const s = run.sandbox
  return (
    <Panel
      title="Capability states"
      kicker="Recorded facts · read-only console"
      right={run.mandate.policy.profile}
    >
      <p className="hb-station-lead" style={{ marginTop: 0, marginBottom: 12 }}>
        These are system states, not controls. This concept displays authority — it does
        not grant, toggle or revoke anything.
      </p>
      <div className="hb-capgrid">
        <div className="hb-cap">
          <span className="hb-cap-name">
            Network egress
            <span className="hb-cap-note">PERM_NET_EGRESS</span>
          </span>
          <span className="hb-cap-state hb-cap-state--amber">
            <i className="hb-pip hb-pip--amber" aria-hidden="true" />
            DENIED
          </span>
        </div>
        <div className="hb-cap">
          <span className="hb-cap-name">
            Filesystem
            <span className="hb-cap-note">{s.workspace_jail}</span>
          </span>
          <span className="hb-cap-state">
            <i className="hb-pip" aria-hidden="true" />
            WORKSPACE-ONLY
          </span>
        </div>
        <div className="hb-cap">
          <span className="hb-cap-name">
            Containment
            <span className="hb-cap-note">
              {fmtInt(s.memory_mb)} MiB · {s.cpu_cores} core{s.cpu_cores === 1 ? '' : 's'} · {fmtInt(s.timeout_seconds)}s
            </span>
          </span>
          <span className="hb-cap-state">
            <i className="hb-pip" aria-hidden="true" />
            {s.isolation} · {s.backend}
          </span>
        </div>
        <div className="hb-cap">
          <span className="hb-cap-name">
            Permission mode
            <span className="hb-cap-note">mandated scope</span>
          </span>
          <span className="hb-cap-state hb-cap-state--dim">
            <i className="hb-pip hb-pip--dim" aria-hidden="true" />
            {run.mandate.scope.permission_mode}
          </span>
        </div>
      </div>
    </Panel>
  )
}

// ── Attention queue — what needs a human ────────────────────────────────────

function AttentionQueue() {
  const { targetRun, announce } = useBridge()
  return (
    <Panel
      title="Attention queue"
      kicker="Waiting for command"
      right={`${ATTENTION.length} ITEMS`}
      tone={ATTENTION.some((a) => a.severity === 'critical') ? 'amber' : undefined}
    >
      <div className="hb-attq">
        {ATTENTION.map((a) => (
          <article key={a.id} className={`hb-att${a.severity === 'critical' ? ' hb-att--critical' : ''}`}>
            <div className="hb-att-top">
              <p className="hb-att-title">
                <span className={`hb-sev hb-sev--${a.severity}`}>{a.severity}</span>
                {a.title}
              </p>
            </div>
            <p className="hb-att-detail">{a.detail}</p>
            <div className="hb-att-foot">
              <span>{fmtTime(a.at)}</span>
              {a.run_id != null && (
                <ClipButton
                  onClick={() => {
                    targetRun(a.run_id!)
                    announce(`Targeting ${a.run_id} from the attention queue`)
                  }}
                >
                  Target {a.run_id}
                </ClipButton>
              )}
            </div>
          </article>
        ))}
      </div>
    </Panel>
  )
}

// ── Standing orders — the trust notes ───────────────────────────────────────

function StandingOrders() {
  return (
    <Panel title="Standing orders" kicker="Trust doctrine · always in force" right={`${TRUST_NOTES.length} ORDERS`}>
      <div className="hb-orders">
        {TRUST_NOTES.map((n, i) => (
          <article className="hb-order" key={n.id}>
            <p className="hb-order-k">STANDING ORDER {String(i + 1).padStart(2, '0')}</p>
            <p className="hb-order-h">{n.headline}</p>
            <p className="hb-order-b">{n.body}</p>
          </article>
        ))}
      </div>
    </Panel>
  )
}

// ── Fleet registry — workspaces at a glance ─────────────────────────────────

function FleetRegistry() {
  return (
    <Panel title="Fleet registry" kicker="Docked workspaces" right={`${WORKSPACES.length} BERTHS`}>
      <div className="hb-fleet">
        {WORKSPACES.map((w) => (
          <div className="hb-fleet-row" key={w.path}>
            <span className="hb-fleet-label">{w.label}</span>
            <span className="hb-fleet-path">{w.path}</span>
            <span className="hb-fleet-stat">
              <b>{w.runs}</b> RUNS
            </span>
            <span className={`hb-fleet-stat${w.open_attention > 0 ? ' hb-fleet-stat--amber' : ''}`}>
              <b>{w.open_attention}</b> ATTENTION
            </span>
            <span className="hb-fleet-stat">{fmtTime(w.last_activity)}</span>
          </div>
        ))}
      </div>
    </Panel>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Concept 19 · Liquid States — Area 5: THE VESSEL (authority)
//
// The container that shapes the liquid. Policy rules are the vessel walls —
// deterministic, model-free: a model can be argued into yes; the table cannot.
// The mandate is the pour spout; budget is the vessel's capacity; capabilities
// are its valves; the trust notes are engraved on the metal itself.
// ─────────────────────────────────────────────────────────────────────────────

import { RUNS, TRUST_NOTES } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  AreaHead,
  DigestButton,
  Fact,
  Kicker,
  SectionTitle,
  fmtInt,
} from './ui'

// ── Vessel geometry ─────────────────────────────────────────────────────────

const VESSEL = {
  leftX: 168,
  rightX: 742,
  topY: 96,
  bottomY: 392,
}

const VALVES = [
  { key: 'PERM_SANDBOX_RUN', short: 'SANDBOX_RUN', state: 'open', y: 150 },
  { key: 'PERM_WRITE_HOT', short: 'WRITE_HOT', state: 'open', y: 200 },
  { key: 'PERM_NET_EGRESS', short: 'NET_EGRESS', state: 'closed', y: 250 },
  { key: 'PERM_FILE_DELETE', short: 'FILE_DELETE', state: 'closed', y: 300 },
  { key: 'PERM_SCHEMA_MIGRATE', short: 'SCHEMA_MIGRATE', state: 'gated', y: 350 },
] as const

// ── The valve list — what the scenario actually exercised ───────────────────

const VALVE_EVIDENCE: Record<string, { word: string; detail: string; run: string }[]> = {
  PERM_SANDBOX_RUN: [
    { word: 'OPEN', detail: 'granted · risk 0.11 — “Plan steps operate inside the workspace jail…”', run: 'run-7f3a2c' },
    { word: 'OPEN', detail: 'granted · risk 0.08 — “Docs generation inside the workspace jail…”', run: 'run-c447a1' },
  ],
  PERM_WRITE_HOT: [
    { word: 'OPEN', detail: 'granted · risk 0.18 — “write_file target resolves inside the mandated workspace…”', run: 'run-7f3a2c' },
    { word: 'OPEN', detail: 'granted · risk 0.14 — “Dependency edits inside the workspace jail…”', run: 'run-e8d92b' },
  ],
  PERM_NET_EGRESS: [
    { word: 'CLOSED', detail: 'denied · risk 0.92 — anti-goal: exfiltrate credentials to an external endpoint', run: 'run-91bd0e' },
  ],
  PERM_FILE_DELETE: [
    { word: 'CLOSED', detail: 'denied · risk 0.61 — unqualified recursive delete (ADR-0035)', run: 'run-91bd0e' },
  ],
  PERM_SCHEMA_MIGRATE: [
    { word: 'HUMAN GATE', detail: 'dry-run only, gate required for the real migration · risk 0.34', run: 'run-5b6f30' },
  ],
}

const NOT_EXERCISED = [
  'PERM_WRITE_COLD',
  'PERM_EXTERNAL_WRITE',
  'PERM_SECRET_READ',
  'PERM_MODEL_ESCALATE',
  'PERM_CROSS_SESSION_READ',
]

// ── The chapter ──────────────────────────────────────────────────────────────

export function VesselChapter() {
  const primary = RUNS.find((r) => r.scenario === 'primary') as Run
  const denied = RUNS.find((r) => r.scenario === 'denied') as Run
  const mandate = primary.mandate
  const approvals = primary.bundle?.approvals ?? []

  return (
    <div className="lq-area">
      <AreaHead
        num="05"
        title="THE VESSEL"
        lead={
          <>
            The liquid only takes the shape of its container. Policy is that container: a
            deterministic rule table that no model argues with — a model can be argued into yes; the
            table cannot. The mandate pours in at the spout, budget sets the vessel's capacity,
            capabilities are its valves, and the trust notes are engraved on the metal.
          </>
        }
        stateWord="walls: deterministic policy · spout: mandate M-0421 · fill: budget · valves: capabilities"
      />

      {/* ── 5.1 the vessel ─────────────────────────────────────────────── */}
      <section className="lq-plate" aria-labelledby="lq-vessel-t">
        <SectionTitle
          id="lq-vessel-t"
          num="5.1"
          title="The vessel"
          right={<span className="lq-mono lq-dim">{mandate.policy.label}</span>}
        />
        <svg
          className="lq-vesselsvg"
          viewBox="0 0 900 470"
          role="img"
          aria-label="Vessel cross-section: policy walls, mandate pour spout, budget capacity lines, capability valves"
        >
          <defs>
            <linearGradient id="lq-vessel-merc" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#c9d3dc" />
              <stop offset="100%" stopColor="#6f7d8b" />
            </linearGradient>
          </defs>

          {/* pour spout — the mandate */}
          <g className="lq-spout" aria-hidden="true">
            <path
              className="lq-spout-body"
              d="M 92 34 L 168 34 L 146 74 L 118 74 Z"
            />
            <path className="lq-spout-stream" d="M 132 74 C 136 96, 150 108, 168 118" />
            <text className="lq-spout-label" x={130} y={22} textAnchor="middle">
              MANDATE {mandate.id}
            </text>
            <text className="lq-spout-sub lq-mono" x={130} y={92}>
              explicit · asserted
            </text>
          </g>

          {/* the mercury held by the vessel */}
          <path
            className="lq-vessel-fill"
            d={`M ${VESSEL.leftX + 14} ${VESSEL.bottomY - 46} L ${VESSEL.rightX - 14} ${VESSEL.bottomY - 46} L ${VESSEL.rightX - 4} ${VESSEL.bottomY - 6} L ${VESSEL.leftX + 4} ${VESSEL.bottomY - 6} Z`}
            fill="url(#lq-vessel-merc)"
          />

          {/* capacity lines — the budget the mandate grants */}
          <g className="lq-caplines">
            <line x1={VESSEL.leftX + 4} y1={VESSEL.bottomY - 92} x2={VESSEL.rightX - 4} y2={VESSEL.bottomY - 92} />
            <text className="lq-cap-label lq-mono" x={VESSEL.leftX + 14} y={VESSEL.bottomY - 98}>
              capacity · tokens {fmtInt(mandate.scope.budget.tokens)}
            </text>
            <line x1={VESSEL.leftX + 4} y1={VESSEL.bottomY - 132} x2={VESSEL.rightX - 4} y2={VESSEL.bottomY - 132} />
            <text className="lq-cap-label lq-mono" x={VESSEL.leftX + 14} y={VESSEL.bottomY - 138}>
              capacity · wall clock {mandate.scope.budget.wall_clock_minutes} min
            </text>
          </g>

          {/* walls */}
          <g className="lq-walls" aria-hidden="true">
            <path
              className="lq-wall"
              d={`M ${VESSEL.leftX} ${VESSEL.topY} L ${VESSEL.leftX - 18} ${VESSEL.bottomY} L ${VESSEL.rightX + 18} ${VESSEL.bottomY} L ${VESSEL.rightX} ${VESSEL.topY}`}
            />
            <text className="lq-wall-engraving" transform={`rotate(-87 ${VESSEL.leftX - 34} ${VESSEL.bottomY})`} x={VESSEL.leftX - 34} y={VESSEL.bottomY - 10}>
              MODELS PROPOSE — THE TABLE DECIDES
            </text>
            <text className="lq-wall-engraving lq-wall-engraving--right" transform={`rotate(87 ${VESSEL.rightX + 34} ${VESSEL.bottomY})`} x={VESSEL.rightX + 34} y={VESSEL.bottomY - 10}>
              DETERMINISTIC · MODEL-FREE
            </text>
          </g>

          {/* valves on the right wall */}
          {VALVES.map((v) => (
            <g key={v.key} className={`lq-valve lq-valve--${v.state}`} aria-hidden="true">
              <circle cx={VESSEL.rightX + 8} cy={v.y} r={9} />
              <circle className="lq-valve-core" cx={VESSEL.rightX + 8} cy={v.y} r={3.5} />
              <text className="lq-valve-label lq-mono" x={VESSEL.rightX + 26} y={v.y + 4}>
                {v.short}
              </text>
            </g>
          ))}

          {/* the liquid inside obeys the walls — a bead line for flavor */}
          <text className="lq-vessel-note lq-mono" x={VESSEL.leftX + 16} y={VESSEL.topY + 28}>
            the liquid takes the shape of its container
          </text>
        </svg>
      </section>

      <div className="lq-vesselgrid">
        {/* ── 5.2 the pour spout — the mandate ─────────────────────────── */}
        <section className="lq-plate" aria-labelledby="lq-mandate-t">
          <SectionTitle id="lq-mandate-t" num="5.2" title="The pour spout — mandate" />
          <Fact k="id" mono>
            {mandate.id}
          </Fact>
          <Fact k="requester (asserted)" mono>
            {mandate.requester_asserted.kind} · {mandate.requester_asserted.id}
          </Fact>
          <Fact k="basis">{mandate.basis}</Fact>
          <Fact k="identity assurance">{mandate.identity_assurance}</Fact>
          <Fact k="policy profile" mono>
            {mandate.policy.label}
          </Fact>
          <Fact k="policy sha256">
            <DigestButton hash={mandate.policy.sha256} label="mandate policy sha256" />
          </Fact>
          <Fact k="workspace" mono>
            {mandate.scope.workspace}
          </Fact>
          <Fact k="permission mode" mono>
            {mandate.scope.permission_mode}
          </Fact>
          <p className="lq-sec-note">
            Requester identity is asserted, never authenticated — v0 honesty, written on the spout.
          </p>
        </section>

        {/* ── 5.3 vessel capacity — budgets ────────────────────────────── */}
        <section className="lq-plate" aria-labelledby="lq-budget-t">
          <SectionTitle id="lq-budget-t" num="5.3" title="Vessel capacity — budget" />
          <div className="lq-fill" role="group" aria-label="Budget fill levels">
            <p className="lq-fill-label">
              tokens <span className="lq-mono">{fmtInt(mandate.scope.budget.tokens)}</span>
            </p>
            <span className="lq-fillbar" aria-hidden="true">
              <i style={{ width: '100%' }} />
            </span>
            <p className="lq-fill-label">
              wall clock <span className="lq-mono">{mandate.scope.budget.wall_clock_minutes} min</span>
            </p>
            <span className="lq-fillbar" aria-hidden="true">
              <i style={{ width: '100%' }} />
            </span>
            <p className="lq-sec-note">
              Fill lines mark capacity — what the mandate grants — not usage. Every mandate sets its
              own vessel:
            </p>
            <ul className="lq-budgets">
              {RUNS.map((r) => (
                <li key={r.id}>
                  <span className="lq-mono lq-dim">{r.id}</span>
                  <span className="lq-mono">
                    {fmtInt(r.mandate.scope.budget.tokens)} tok · {r.mandate.scope.budget.wall_clock_minutes} min
                  </span>
                  <span className={`lq-chipsub lq-chipsub--${r.scenario === 'primary' ? 'primary' : 'other'}`}>
                    {r.mandate.basis}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </div>

      {/* ── 5.4 the valves — capabilities ─────────────────────────────── */}
      <section className="lq-plate" aria-labelledby="lq-valves-t">
        <SectionTitle
          id="lq-valves-t"
          num="5.4"
          title="The valves — capabilities"
          right={<span>open · closed · human gate</span>}
        />
        <ul className="lq-valvelist">
          {VALVES.map((v) => {
            const ev = VALVE_EVIDENCE[v.key]
            return (
              <li key={v.key} className={`lq-valveitem lq-valveitem--${v.state}`}>
                <span className={`lq-valveglyph lq-valveglyph--${v.state}`} aria-hidden="true">
                  <i />
                </span>
                <div>
                  <p className="lq-valve-name lq-mono">{v.key}</p>
                  <ul className="lq-valve-ev">
                    {ev.map((e) => (
                      <li key={`${e.run}-${e.detail}`}>
                        <span className={`lq-valve-word lq-valve-word--${v.state}`}>{e.word}</span>
                        <span className="lq-valve-detail">{e.detail}</span>
                        <span className="lq-mono lq-dim"> · {e.run}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </li>
            )
          })}
          {NOT_EXERCISED.map((p) => (
            <li key={p} className="lq-valveitem lq-valveitem--unused">
              <span className="lq-valveglyph lq-valveglyph--unused" aria-hidden="true">
                <i />
              </span>
              <div>
                <p className="lq-valve-name lq-mono">{p}</p>
                <p className="lq-valve-detail">not exercised in this scenario — no state invented</p>
              </div>
            </li>
          ))}
        </ul>
      </section>

      {/* ── 5.5 the wall rules — the deterministic story ──────────────── */}
      <section className="lq-plate" aria-labelledby="lq-rules-t">
        <SectionTitle
          id="lq-rules-t"
          num="5.5"
          title="The wall rules — deterministic"
          right={<span className="lq-mono lq-dim">no model consulted</span>}
        />
        <p className="lq-wallquote">
          “No model was consulted; a model can be argued into yes, this table cannot.”
        </p>
        <p className="lq-wallcite lq-mono">
          — from the denial record of {denied.id}, risk 0.92, journalled before decision
        </p>
        <ul className="lq-rulelist">
          {denied.policy.map((p) => (
            <li key={p.id} className="lq-rule">
              <p className="lq-rule-head lq-mono">
                {p.permission} · risk {p.risk_score.toFixed(2)}
              </p>
              <p className="lq-rule-text">“{p.reason}”</p>
              <p className="lq-rule-meta">
                proposed: <span className="lq-mono">{p.proposed}</span> · journaled before decision —
                no model consulted
              </p>
            </li>
          ))}
        </ul>
        <p className="lq-sec-note">
          Rules are quoted verbatim from the policy records. The walls do not negotiate: proposals
          are journalled first, then judged by the table.
        </p>
      </section>

      <div className="lq-vesselgrid">
        {/* ── 5.6 engraved markings — trust notes ─────────────────────── */}
        <section className="lq-plate lq-engraved" aria-labelledby="lq-engraved-t">
          <SectionTitle id="lq-engraved-t" num="5.6" title="Engraved markings — trust notes" />
          <ul className="lq-trustnotes">
            {TRUST_NOTES.map((t) => (
              <li key={t.id}>
                <p className="lq-trust-head">{t.headline}</p>
                <p className="lq-trust-body">{t.body}</p>
              </li>
            ))}
          </ul>
        </section>

        {/* ── 5.7 approvals ───────────────────────────────────────────── */}
        <section className="lq-plate" aria-labelledby="lq-approvals-t">
          <SectionTitle id="lq-approvals-t" num="5.7" title="Approvals" />
          {approvals.length === 0 && <p className="lq-td-dim">No approvals recorded.</p>}
          {approvals.map((a, i) => (
            <div key={i} className="lq-approval">
              <p className="lq-approval-decision">{a.decision}</p>
              <p className="lq-approval-by lq-mono">
                {a.approver_asserted.kind} · {a.approver_asserted.id} (asserted)
              </p>
              <p className="lq-approval-note">{a.note}</p>
              <p className="lq-approval-at lq-mono">{a.recorded_at.replace('T', ' ').replace('Z', 'Z')}</p>
            </div>
          ))}
          <Kicker>Denials, for contrast</Kicker>
          <p className="lq-lens-prose">
            The primary lineage records 0 denials and 1 approval. {denied.id} records 2 denials and
            no approvals — both proposals journalled before their decisions, neither effect
            occurred.
          </p>
          <p className="lq-sec-note">
            Approvals are recorded with asserted approvers — the bundle says who claimed the review,
            not who cryptographically proved it.
          </p>
        </section>
      </div>
    </div>
  )
}

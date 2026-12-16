// ─────────────────────────────────────────────────────────────────────────────
// Concept 16 · Trellis — the authority area
// Policy is the lattice everything grows on: deterministic rules no model can
// argue with, mandates as seed packets with real label art, sandbox
// capabilities as the fence around every bed, and the trust notes as plant
// care cards pinned inside the shed.
// ─────────────────────────────────────────────────────────────────────────────

import type { AgentInfo, PolicyDecisionRecord, Run } from '../../data/types'
import { AGENTS, RUNS, TRUST_NOTES } from '../../data/scenario'
import { DigestButton, Tag, fmtInt, useGh } from './ui'

// ── the deterministic story ─────────────────────────────────────────────────

function StoryPanel() {
  const roles: AgentInfo[] = AGENTS
  return (
    <section className="gh-trellis-story" aria-labelledby="gh-story-h">
      <p className="gh-kicker">the lattice everything grows on</p>
      <h2 className="gh-h2" id="gh-story-h" style={{ marginBottom: 'var(--gh-s3)' }}>
        A model can be argued into yes; the table cannot.
      </h2>
      <p>
        Models propose — the orchestrator composes plans, the coder specialist works the
        bed. The deterministic policy table decides: rule-table verdicts on permissions and
        risk, with no model ever consulted. Every proposal is journalled before its
        decision, so the ledger sees what was asked even when the answer is no. Pruning is
        not failure — it is the trellis doing its job.
      </p>
      <ul className="gh-gardeners" style={{ marginTop: 'var(--gh-s4)' }}>
        {roles.map((a) => (
          <li key={a.role} className="gh-gardener">
            <span className="gh-gardener-role">{a.role}</span>
            <span className={`gh-chip gh-chip--${a.kind === 'model' ? 'model' : a.kind === 'deterministic' ? 'det' : 'obs'}`}>
              {a.kind}
            </span>
            <p>{a.description}</p>
          </li>
        ))}
      </ul>
    </section>
  )
}

// ── gates — every policy decision across the garden ─────────────────────────

function GateCard({ d, index }: { d: PolicyDecisionRecord; index: string }) {
  const blocked = d.decision === 'STATUS_BLOCKED'
  return (
    <article className={`gh-gate${blocked ? ' gh-gate--held' : ''}`}>
      <div className="gh-gate-head">
        <Tag tone={blocked ? 'clay' : 'green'}>gate {index}</Tag>
        <span className="gh-gate-perm">{d.permission}</span>
        <span className={`gh-chip gh-chip--${blocked ? 'deny' : 'allow'}`}>
          {blocked ? 'blocked' : 'approved'}
        </span>
        <span className="gh-gate-meta">risk {d.risk_score.toFixed(2)}</span>
        {d.requires_human_gate && <span className="gh-chip gh-chip--amber">human gate required</span>}
      </div>
      <blockquote className="gh-quote">
        “{d.reason}”
        <cite>
          {d.at.slice(0, 16).replace('T', ' ')}Z · journalled before the decision — the
          ledger saw the proposal first
        </cite>
      </blockquote>
      {d.anti_goal_match && <p className="gh-gate-proposed">anti-goal match: {d.anti_goal_match}</p>}
      <p className="gh-gate-proposed">proposed: {d.proposed}</p>
    </article>
  )
}

function GatesSection() {
  const held: { d: PolicyDecisionRecord; run: Run }[] = []
  const opened: { d: PolicyDecisionRecord; run: Run }[] = []
  for (const run of RUNS) {
    for (const d of run.policy) {
      ;(d.decision === 'STATUS_BLOCKED' ? held : opened).push({ d, run })
    }
  }
  return (
    <div className="gh-trellis-grid">
      <section className="gh-panel" aria-labelledby="gh-held-h">
        <div className="gh-panel-head">
          <h2 className="gh-h2" id="gh-held-h">
            Gates that held
          </h2>
          <p className="gh-panel-sub">{held.length} proposals pruned, zero executed</p>
        </div>
        <div className="gh-gates">
          {held.map(({ d, run }) => (
            <div key={d.id}>
              <p className="gh-note" style={{ margin: '0 0 var(--gh-s2)' }}>
                {run.id} · {run.label}
              </p>
              <GateCard d={d} index={`H${held.findIndex((h) => h.d.id === d.id) + 1}`} />
            </div>
          ))}
        </div>
        <p className="gh-note">
          A denial proves the proxy said no. It does not prove what the harness would have
          done outside the proxy.
        </p>
      </section>

      <section className="gh-panel" aria-labelledby="gh-open-h">
        <div className="gh-panel-head">
          <h2 className="gh-h2" id="gh-open-h">
            Gates that opened
          </h2>
          <p className="gh-panel-sub">{opened.length} approvals, each inside the jail</p>
        </div>
        <div className="gh-gates">
          {opened.map(({ d, run }) => (
            <div key={d.id}>
              <p className="gh-note" style={{ margin: '0 0 var(--gh-s2)' }}>
                {run.id} · {run.label}
              </p>
              <GateCard d={d} index={`O${opened.findIndex((o) => o.d.id === d.id) + 1}`} />
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}

// ── the seed packet — mandate label art ─────────────────────────────────────

function GrowthRings({ tokens, minutes }: { tokens: number; minutes: number }) {
  return (
    <svg viewBox="0 0 84 84" width="84" height="84" role="img" aria-label={`Growth rings — the budget this seed may grow on: ${fmtInt(tokens)} tokens, ${minutes} minutes of wall clock.`}>
      <circle cx="42" cy="42" r="38" fill="none" stroke="var(--gh-loam-3)" strokeWidth="1.6" strokeDasharray="3 4" />
      <circle cx="42" cy="42" r="29" fill="none" stroke="var(--gh-sprout)" strokeWidth="2" />
      <circle cx="42" cy="42" r="20" fill="none" stroke="var(--gh-sprout)" strokeOpacity="0.7" strokeWidth="2" />
      <circle cx="42" cy="42" r="11" fill="none" stroke="var(--gh-sprout)" strokeOpacity="0.5" strokeWidth="2" />
      <circle cx="42" cy="42" r="2.6" fill="var(--gh-clay-deep)" />
    </svg>
  )
}

function SeedPacket({ run }: { run: Run }) {
  const m = run.mandate
  return (
    <div className="gh-seedpacket">
      <p className="gh-kicker" style={{ color: 'var(--gh-soil-ink)' }}>
        seed packet · mandate
      </p>
      <div className="gh-sp-window">
        <svg viewBox="0 0 120 84" width="150" aria-hidden="true" focusable="false">
          <ellipse cx="34" cy="42" rx="9" ry="14" fill="#8a5a2c" transform="rotate(-16 34 42)" />
          <ellipse cx="60" cy="46" rx="9" ry="14" fill="#8a5a2c" transform="rotate(8 60 46)" />
          <ellipse cx="86" cy="40" rx="9" ry="14" fill="#8a5a2c" transform="rotate(-6 86 40)" />
          <path d="M34,30 L34,54 M60,33 L60,59 M86,27 L86,53" stroke="var(--gh-kraft)" strokeWidth="1.1" />
        </svg>
      </div>
      <p className="gh-sp-name">{m.id}</p>
      <p className="gh-sp-kind">
        {m.basis} basis · {m.policy.profile}
      </p>
      <ul className="gh-sp-rows">
        <li>
          <span className="k">requester</span>
          <span className="v v--mono">
            {m.requester_asserted.kind} · {m.requester_asserted.id}
          </span>
        </li>
        <li>
          <span className="k">identity</span>
          <span className="v v--mono">{m.identity_assurance} — never authenticated</span>
        </li>
        <li>
          <span className="k">policy</span>
          <span className="v v--mono">{m.policy.label}</span>
        </li>
        <li>
          <span className="k">profile digest</span>
          <span className="v">
            <DigestButton hash={m.policy.sha256} label={`${m.id} policy sha256`} />
          </span>
        </li>
        <li>
          <span className="k">scope</span>
          <span className="v v--mono">
            {m.scope.workspace} · {m.scope.permission_mode}
          </span>
        </li>
      </ul>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 'var(--gh-s3)', alignItems: 'center', marginTop: 'var(--gh-s3)' }}>
        <GrowthRings tokens={m.scope.budget.tokens} minutes={m.scope.budget.wall_clock_minutes} />
        <ul className="gh-sp-rows" style={{ flex: '1 1 180px' }}>
          <li>
            <span className="k">token budget</span>
            <span className="v v--mono">{fmtInt(m.scope.budget.tokens)}</span>
          </li>
          <li>
            <span className="k">wall clock</span>
            <span className="v v--mono">{m.scope.budget.wall_clock_minutes} min</span>
          </li>
          <li>
            <span className="k">modality</span>
            <span className="v v--mono">{run.task.modality}</span>
          </li>
        </ul>
      </div>
    </div>
  )
}

function MandatesSection() {
  const { openRun } = useGh()
  const primary = RUNS.find((r) => r.scenario === 'primary') as Run
  const others = RUNS.filter((r) => r.scenario !== 'primary')
  return (
    <section className="gh-panel" aria-labelledby="gh-seeds-h">
      <div className="gh-panel-head">
        <h2 className="gh-h2" id="gh-seeds-h">
          Seed packets — the mandates
        </h2>
        <p className="gh-panel-sub">no seed, no plant: authority is explicit, inferred, or implicit</p>
      </div>
      <div className="gh-trellis-grid">
        <SeedPacket run={primary} />
        <div>
          <p style={{ marginTop: 0, fontSize: 'var(--gh-t-13)', color: 'var(--gh-loam-2)' }}>
            Every planting in the garden grows from a recorded mandate. The featured packet
            is the primary run; the others hang beside it on the shed wall. An inferred
            basis is recorded as evidence that authority was NOT explicitly granted.
          </p>
          <div className="gh-sp-row-mini">
            {others.map((r) => (
              <button
                key={r.id}
                type="button"
                className="gh-sp-mini"
                style={{ cursor: 'pointer', textAlign: 'left' }}
                onClick={() => openRun(r.id, 'beds')}
                title={`Walk to the bed for ${r.id}`}
              >
                {r.mandate.id} · {r.mandate.basis}
              </button>
            ))}
          </div>
          <p className="gh-note">
            Approvals this season: one recorded — reviewer@workstation (asserted approver,
            approved) over run-7f3a2c&rsquo;s diff. run-e8d92b records none.
          </p>
        </div>
      </div>
    </section>
  )
}

// ── the fence — sandbox capabilities ────────────────────────────────────────

const PICKETS: { lines: string[]; solid?: boolean }[] = [
  { lines: ['network', 'denied'], solid: true },
  { lines: ['isolation', 'PROCESS'] },
  { lines: ['memory', '2048 MB'] },
  { lines: ['cpu', '2 cores'] },
  { lines: ['timeout', '2700 s'] },
  { lines: ['jail ~/work/', 'ledger-service'] },
]

function FenceSection() {
  return (
    <section className="gh-panel" aria-labelledby="gh-fence-h">
      <div className="gh-panel-head">
        <h2 className="gh-h2" id="gh-fence-h">
          The fence — sandbox capabilities
        </h2>
        <p className="gh-panel-sub">
          subprocess backend · every picket is a limit the roots cannot grow past
        </p>
      </div>
      <div className="gh-fence" tabIndex={0} role="region" aria-label="The sandbox fence — six pickets: network denied, isolation PROCESS, memory 2048 MB, cpu 2 cores, timeout 2700 seconds, workspace jail ledger-service.">
        <svg viewBox="0 0 720 190" className="gh-fence-svg" role="img" aria-label="A picket fence with six labelled pickets representing the sandbox specification.">
          {/* rails */}
          <rect x="8" y="58" width="704" height="12" rx="6" fill="var(--gh-clay)" />
          <rect x="8" y="108" width="704" height="12" rx="6" fill="var(--gh-clay)" />
          {PICKETS.map((p, i) => {
            const x = 20 + i * 114
            const fill = p.solid ? 'var(--gh-clay-deep)' : 'var(--gh-paper)'
            const stroke = p.solid ? 'var(--gh-clay-deep)' : 'var(--gh-clay)'
            return (
              <g key={p.lines.join('-')}>
                <path
                  d={`M${x},26 L${x + 84},26 L${x + 84},150 L${x},150 Z`}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth="2.5"
                />
                <path
                  d={`M${x},26 Q${x + 42},2 ${x + 84},26`}
                  fill="none"
                  stroke={stroke}
                  strokeWidth="2.5"
                  strokeLinecap="round"
                />
                {p.solid && <path d={`M${x + 34},40 L${x + 50},70 M${x + 50},40 L${x + 34},70`} stroke="var(--gh-kraft)" strokeWidth="3.4" strokeLinecap="round" />}
                <text x={x + 42} y="172" textAnchor="middle" fontSize="11.5" fontWeight="500" fill="var(--gh-loam)" style={{ fontFamily: 'var(--gh-font-mono)' }}>
                  {p.lines[0]}
                </text>
                <text x={x + 42} y="186" textAnchor="middle" fontSize="11.5" fill="var(--gh-loam-2)" style={{ fontFamily: 'var(--gh-font-mono)' }}>
                  {p.lines[1]}
                </text>
              </g>
            )
          })}
        </svg>
      </div>
      <p className="gh-note">
        The network picket is solid — there is no gap in this fence, and the jail is the
        garden wall. Tool calls that cross a PAA-controlled boundary are mediated (T2);
        the observe sweep checks the bed from outside (T1).
      </p>
    </section>
  )
}

// ── plant care cards — the trust notes ──────────────────────────────────────

function CareCards() {
  return (
    <section className="gh-panel" aria-labelledby="gh-care-h">
      <div className="gh-panel-head">
        <h2 className="gh-h2" id="gh-care-h">
          Plant care cards — the trust notes
        </h2>
        <p className="gh-panel-sub">pinned inside the potting shed</p>
      </div>
      <ul className="gh-carecards">
        {TRUST_NOTES.map((n) => (
          <li key={n.id} className="gh-carecard">
            <h3>{n.headline}</h3>
            <p>{n.body}</p>
          </li>
        ))}
      </ul>
    </section>
  )
}

// ── the trellis area ────────────────────────────────────────────────────────

export function TrellisArea() {
  return (
    <div>
      <header style={{ marginBottom: 'var(--gh-s4)' }}>
        <p className="gh-kicker">Bed 05 · the structure everything grows on</p>
        <h1 className="gh-h1">The Trellis</h1>
        <p className="gh-lead">
          Authority is not a mood — it is lattice work. The rules are deterministic, the
          mandates are seed packets with the requester&rsquo;s name on the label, the fence
          is the sandbox, and the care cards say exactly what the garden can and cannot
          promise.
        </p>
      </header>

      <StoryPanel />
      <div style={{ height: 'var(--gh-s4)' }} />
      <GatesSection />
      <div style={{ height: 'var(--gh-s4)' }} />
      <MandatesSection />
      <div style={{ height: 'var(--gh-s4)' }} />
      <FenceSection />
      <div style={{ height: 'var(--gh-s4)' }} />
      <CareCards />
    </div>
  )
}

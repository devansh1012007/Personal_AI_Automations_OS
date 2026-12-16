// ─────────────────────────────────────────────────────────────────────────────
// Concept 18 · Agent Metropolis — District 5: PERMIT DESK
// Authority as paperwork done honestly: mandate M-0421 as a filed permit
// form, the budget as utility meters, the capability list from the actual
// policy records, and the trust notes posted as public notices.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo } from 'react'
import { RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import type { Permission, PolicyDecisionRecord } from '../../data/types'
import { ChapterHead, HashBtn, Plate, SecHead, fmtInt, fmtTime, useMt, verifyStateOf } from './ui'

interface CapRow {
  permission: Permission
  decisions: { rec: PolicyDecisionRecord; runId: string }[]
}

function Meter({ value, unit, label }: { value: number; unit: string; label: string }) {
  // a granted-budget dial: the needle sits at the granted amount
  const angle = 180
  const rad = (angle * Math.PI) / 180
  const cx = 100
  const cy = 96
  const nx = cx + 66 * Math.cos(rad)
  const ny = cy - 66 * Math.sin(rad)
  return (
    <figure className="mt-meter">
      <svg viewBox="0 0 200 118" role="img" aria-label={`${label}: ${fmtInt(value)} ${unit} granted`}>
        <path className="mt-meter-arc" d="M 24 96 A 76 76 0 0 1 176 96" />
        {[0, 45, 90, 135, 180].map((a) => {
          const r = (a * Math.PI) / 180
          const x1 = cx + 62 * Math.cos(r)
          const y1 = cy - 62 * Math.sin(r)
          const x2 = cx + 74 * Math.cos(r)
          const y2 = cy - 74 * Math.sin(r)
          return <line key={a} className="mt-meter-tick" x1={x1} y1={y1} x2={x2} y2={y2} />
        })}
        <line className="mt-meter-needle" x1={cx} y1={cy} x2={nx} y2={ny} />
        <circle className="mt-meter-hub" cx={cx} cy={cy} r={5} />
        <text className="mt-meter-num" x={100} y={78} textAnchor="middle">
          {fmtInt(value)}
        </text>
        <text className="mt-meter-unit" x={100} y={94} textAnchor="middle">
          {unit}
        </text>
      </svg>
      <figcaption className="mt-meter-cap">{label}</figcaption>
    </figure>
  )
}

export function PermitChapter() {
  const { openPermit } = useMt()
  const run = primaryRun
  const m = run.mandate
  const granted = run.events.find((e) => e.event_type === 'MANDATE_GRANTED')

  const caps = useMemo<CapRow[]>(() => {
    const map = new Map<string, CapRow>()
    for (const r of RUNS) {
      for (const p of r.policy) {
        const row = map.get(p.permission) ?? { permission: p.permission, decisions: [] }
        row.decisions.push({ rec: p, runId: r.id })
        map.set(p.permission, row)
      }
    }
    return [...map.values()]
  }, [])

  const approval = run.bundle?.approvals[0]

  return (
    <div className="mt-chapter">
      <ChapterHead
        code="D5"
        title="Permit Desk"
        lead={
          <>
            Authority is filed, not vibes: the mandate is a permit form with an asserted (never authenticated) requester,
            the budget is metered, and every capability below was decided by the deterministic table — the same table
            that said no at risk 0.92.
          </>
        }
      />

      <div className="mt-permit-grid">
        <div className="mt-permit-main">
          <SecHead num="P·1" title="Filed permit form — mandate M-0421" />
          <div className="mt-form">
            <div className="mt-form-head">
              <p className="mt-form-title">MANDATE · {m.id}</p>
              <p className="mt-form-stamp mt-mono">GRANTED{granted ? ` · ${fmtTime(granted.recorded_at)}` : ''}</p>
            </div>
            <dl className="mt-form-rows">
              <div className="mt-form-row">
                <dt>Requester (asserted)</dt>
                <dd>
                  <span className="mt-mono">
                    {m.requester_asserted.kind} — {m.requester_asserted.id}
                  </span>
                </dd>
              </div>
              <div className="mt-form-row">
                <dt>Basis</dt>
                <dd>{m.basis}</dd>
              </div>
              <div className="mt-form-row">
                <dt>Identity assurance</dt>
                <dd>{m.identity_assurance} — never authenticated</dd>
              </div>
              <div className="mt-form-row">
                <dt>Policy profile</dt>
                <dd>
                  {m.policy.label}
                  <span className="mt-form-hash">
                    {' '}
                    sha256 <HashBtn hash={m.policy.sha256} label={`${m.id} policy profile sha256`} chars={12} />
                  </span>
                </dd>
              </div>
              <div className="mt-form-row">
                <dt>Workspace</dt>
                <dd className="mt-mono">{m.scope.workspace}</dd>
              </div>
              <div className="mt-form-row">
                <dt>Permission mode</dt>
                <dd className="mt-mono">{m.scope.permission_mode}</dd>
              </div>
              <div className="mt-form-row">
                <dt>Budget</dt>
                <dd className="mt-mono">
                  {fmtInt(m.scope.budget.tokens)} tokens · {m.scope.budget.wall_clock_minutes} min wall clock
                </dd>
              </div>
            </dl>
            <p className="mt-form-foot">
              A model can be argued into yes; the table cannot. This permit was granted by rule, not by persuasion.
            </p>
          </div>

          <SecHead num="P·2" title="Utility meters — granted budget" />
          <div className="mt-meters">
            <Meter value={m.scope.budget.tokens} unit="tokens" label="token budget granted" />
            <Meter value={m.scope.budget.wall_clock_minutes} unit="min" label="wall clock granted" />
          </div>
          <p className="mt-dim mt-meters-note">
            The dials show what the mandate granted. Consumption is not recorded in this scenario — an honest meter
            never invents a reading.
          </p>

          <SecHead num="P·3" title="Capability list — decided by the table" />
          <div className="mt-scroll mt-caps-scroll" tabIndex={0} role="region" aria-label="Capability list">
            <table className="mt-caps">
              <thead>
                <tr>
                  <th scope="col">Permission</th>
                  <th scope="col">Decision</th>
                  <th scope="col">Risk</th>
                  <th scope="col">Lineage</th>
                  <th scope="col">Proposed action</th>
                </tr>
              </thead>
              <tbody>
                {caps.map((cap) =>
                  cap.decisions.map((d, i) => (
                    <tr key={`${cap.permission}-${i}`} className={d.rec.decision === 'STATUS_BLOCKED' ? 'is-deny' : undefined}>
                      <td className="mt-mono">{i === 0 ? cap.permission : ''}</td>
                      <td>
                        <span className={`mt-chip mt-chip--${d.rec.decision === 'STATUS_BLOCKED' ? 'orange' : 'teal'}`}>
                          {d.rec.decision === 'STATUS_BLOCKED' ? 'BLOCKED' : 'APPROVED'}
                        </span>
                        {d.rec.requires_human_gate && <span className="mt-chip mt-chip--dim">human gate</span>}
                      </td>
                      <td className="mt-mono">{d.rec.risk_score.toFixed(2)}</td>
                      <td>
                        <button type="button" className="mt-linklike mt-mono" onClick={() => openPermit(d.runId)}>
                          {d.runId}
                        </button>
                      </td>
                      <td className="mt-mono mt-caps-proposed">{d.rec.proposed}</td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
          </div>

          <SecHead num="P·4" title="Approval on file" />
          {approval ? (
            <Plate title="Approvals — asserted approver" tone="teal">
              <dl className="mt-spec">
                <div className="mt-spec-row">
                  <dt>approver (asserted)</dt>
                  <dd className="mt-mono">
                    {approval.approver_asserted.kind} — {approval.approver_asserted.id}
                  </dd>
                </div>
                <div className="mt-spec-row">
                  <dt>decision</dt>
                  <dd>{approval.decision}</dd>
                </div>
                <div className="mt-spec-row">
                  <dt>recorded</dt>
                  <dd className="mt-mono">{fmtTime(approval.recorded_at)}</dd>
                </div>
              </dl>
              <p className="mt-approval-note">“{approval.note}”</p>
            </Plate>
          ) : (
            <p className="mt-dim">No approvals on file for this run.</p>
          )}
        </div>

        <aside className="mt-permit-side">
          <SecHead num="P·5" title="Mandate stubs rack" />
          <div className="mt-stubs">
            {RUNS.map((r) => (
              <button key={r.id} type="button" className={`mt-stub${r.id === run.id ? ' is-active' : ''}`} onClick={() => openPermit(r.id)}>
                <span className="mt-mono mt-stub-id">{r.mandate.id}</span>
                <span className="mt-stub-basis">{r.mandate.basis}</span>
                <span className="mt-mono mt-stub-profile">{r.mandate.policy.profile}</span>
                <span className={`mt-chip mt-chip--${r.status === 'committed' || r.status === 'recovered' ? 'teal' : 'orange'}`}>
                  {verifyStateOf(r)}
                </span>
              </button>
            ))}
          </div>

          <SecHead num="P·6" title="Posted notices — trust notes" />
          <div className="mt-notices">
            {TRUST_NOTES.map((n) => (
              <article key={n.id} className="mt-noticecard">
                <span className="mt-noticecard-pin" aria-hidden="true" />
                <h3 className="mt-noticecard-h">{n.headline}</h3>
                <p>{n.body}</p>
              </article>
            ))}
          </div>

          <Plate title="Who decides in this city" tone="teal">
            <p className="mt-decide">MODELS PROPOSE; DETERMINISTIC POLICY DECIDES.</p>
            <p className="mt-dim">
              The orchestrator and the coder specialist propose through the record proxy. The observer (T1) watches from
              outside the harness. City Hall — the rule table — issues every verdict you saw on this desk, and it cannot
              be argued into yes.
            </p>
          </Plate>
        </aside>
      </div>
    </div>
  )
}

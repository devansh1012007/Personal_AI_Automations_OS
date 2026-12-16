// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Authority
// Mandates (basis explicit/inferred — inferred means no authority was
// recorded), the grants surface of the rule table, denied proposals for
// run-91bd0e (journaled before decision), and a bundle approval module.
// ─────────────────────────────────────────────────────────────────────────────
import { useState } from 'react'
import { RUNS, primaryRun } from '../../data/scenario'
import type { ApprovalRow, ApprovalDecision } from '../../data/types'
import {
  Chip, Icon, KV, Led, Panel, RiskBar, ShaChip,
  fmtDayTime, useCk,
} from './ui'

export function Authority() {
  return (
    <>
      {/* ── Mandates ───────────────────────────────────────────────────────── */}
      <Panel
        label="Mandates"
        span={7}
        right={<span className="ck-panel-right ck-mono">{RUNS.length} lineages · identity always asserted</span>}
      >
        <div className="ck-mandates">
          {RUNS.map((r) => (
            <div key={r.id} className={`ck-mandate-row${r.mandate.basis === 'inferred' ? ' is-inferred' : ''}`}>
              <span className="ck-mandate-id ck-mono">{r.mandate.id}</span>
              <span className="ck-mono ck-dim">{r.id}</span>
              <Chip tone={r.mandate.basis === 'explicit' ? 'cyan' : 'amber'}>{r.mandate.basis}</Chip>
              <span className="ck-mandate-req ck-mono">{r.mandate.requester_asserted.kind} · {r.mandate.requester_asserted.id}</span>
              <span className="ck-mandate-prof ck-mono">{r.mandate.policy.profile}</span>
            </div>
          ))}
        </div>
        <p className="ck-note">
          Basis <b>inferred</b> is recorded as evidence that no authority was explicitly granted — it is a
          fact about the absence of authority, not a grant. Requester identity is asserted, never
          authenticated.
        </p>
      </Panel>

      {/* ── Grants — the rule table surface ────────────────────────────────── */}
      <Panel label="Grants — workspace_write @ 5f2e9c1" span={5}>
        <p className="ck-grants-sub ck-mono">decided by the rule table · no model is consulted</p>
        <ul className="ck-grants">
          {GRANTS.granted.map((g) => (
            <li key={g.perm}>
              <span className="ck-grant-led"><Led tone="green" pulse={false} size={7} /></span>
              <span className="ck-grant-perm ck-mono">{g.perm}</span>
              <span className="ck-grant-where ck-mono">{g.where}</span>
            </li>
          ))}
        </ul>
        <p className="ck-grants-h">withheld</p>
        <ul className="ck-grants">
          {GRANTS.withheld.map((g) => (
            <li key={g.perm}>
              <span className="ck-grant-led"><Led tone="red" pulse={false} size={7} /></span>
              <span className="ck-grant-perm ck-mono">{g.perm}</span>
              <span className="ck-grant-where ck-mono">{g.where}</span>
            </li>
          ))}
        </ul>
        <p className="ck-note">
          Grants come from the policy profile. Anything not granted must be proposed — and every
          proposal is journalled in the ledger before its decision.
        </p>
      </Panel>

      {/* ── Denied proposals — run-91bd0e ──────────────────────────────────── */}
      <Panel
        label="Denied proposals — run-91bd0e"
        span={7}
        right={<span className="ck-panel-right"><Chip tone="red">STATUS_BLOCKED × 2</Chip></span>}
      >
        <ul className="ck-denied">
          {DENIED_RUN.policy.map((p) => (
            <li key={p.id} className="ck-denied-row">
              <div className="ck-denied-top">
                <span className="ck-denied-perm ck-mono">{p.permission}</span>
                <RiskBar value={p.risk_score} w={56} />
                <Chip tone="amber">journaled before decision</Chip>
              </div>
              <code className="ck-denied-cmd ck-mono">{p.proposed}</code>
              {p.anti_goal_match ? (
                <p className="ck-denied-ag">anti-goal match: <span className="ck-mono">{p.anti_goal_match}</span></p>
              ) : null}
              <p className="ck-policy-reason">{p.reason}</p>
              <p className="ck-denied-at ck-mono">{fmtDayTime(p.at)} · effect never happened</p>
            </li>
          ))}
        </ul>
        <p className="ck-note">{DENIED_RUN.caveat}</p>
      </Panel>

      {/* ── Approvals — primary bundle ───────────────────────────────────────── */}
      <ApprovalPanel />
    </>
  )
}

// ── Approval module (local state) ────────────────────────────────────────────

function ApprovalPanel() {
  const ck = useCk()
  const bundle = primaryRun.bundle!
  const [rows, setRows] = useState<ApprovalRow[]>(bundle.approvals)
  const [note, setNote] = useState('')

  const record = (decision: ApprovalDecision) => {
    const row: ApprovalRow = {
      approver_asserted: { kind: 'human:operator', id: 'you@workstation' },
      decision,
      note: note.trim() || '(no note supplied)',
      recorded_at: new Date().toISOString(),
    }
    setRows((r) => [...r, row])
    setNote('')
    const word = decision === 'approved' ? 'Approve' : 'Request changes'
    ck.announce(`${word} recorded for ${bundle.bundle_id} (mock, local state): “${row.note}”.`)
    ck.toast(`${word} recorded (mock) — appended to the approvals list`)
  }

  return (
    <Panel
      label="Approvals — bundle-2e91ab7c"
      span={5}
      right={<span className="ck-panel-right ck-mono">{rows.length} recorded</span>}
    >
      <div className="ck-approvals">
        {rows.map((a, i) => (
          <div key={i} className={`ck-appr${i >= bundle.approvals.length ? ' is-new' : ''}`}>
            <span className={`ck-appr-dec ck-appr-dec--${a.decision}`}>
              <Led tone={a.decision === 'approved' ? 'green' : 'amber'} pulse={false} size={6} />
              {a.decision === 'approved' ? 'approved' : 'changes_requested'}
            </span>
            <span className="ck-appr-by ck-mono">{a.approver_asserted.id}</span>
            <span className="ck-appr-note">“{a.note}”</span>
            <span className="ck-appr-at ck-mono ck-dim">{fmtDayTime(a.recorded_at)}</span>
          </div>
        ))}
      </div>

      <div className="ck-appr-form">
        <label className="ck-appr-l" htmlFor="ck-appr-note">note</label>
        <textarea
          id="ck-appr-note"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          rows={2}
          placeholder="Why this approval — recorded with the bundle…"
          spellCheck={false}
        />
        <div className="ck-appr-actions">
          <button type="button" className="ck-btn ck-btn--primary" onClick={() => record('approved')}>
            <Icon n="check" size={13} /> Approve
          </button>
          <button type="button" className="ck-btn" onClick={() => record('changes_requested')}>
            <Icon n="alert" size={13} /> Request changes
          </button>
        </div>
        <p className="ck-note">Approver identity is asserted, not authenticated. This appends locally — mock state.</p>
      </div>

      <div className="ck-appr-sig">
        <KV k="signed by">{bundle.signature.algorithm} · {bundle.signature.key_id}</KV>
        <KV k="key trust">self-asserted (no pin)</KV>
        <span className="ck-kv"><span className="ck-kv-k">chain_root</span><span className="ck-kv-v"><ShaChip sha={bundle.chain_root} toast={ck.toast} /></span></span>
      </div>
    </Panel>
  )
}

// ── data grounding for the grants surface (from the shared scenario) ─────────

const DENIED_RUN = RUNS.find((r) => r.id === 'run-91bd0e')!

const GRANTS = {
  granted: [
    { perm: 'PERM_SANDBOX_RUN', where: 'M-0421 · M-0423 · M-0424 approved' },
    { perm: 'PERM_WRITE_HOT', where: 'M-0421 · M-0424 approved' },
    { perm: 'PERM_SCHEMA_MIGRATE', where: 'M-0425 dry-run only · human gate' },
  ],
  withheld: [
    { perm: 'PERM_NET_EGRESS', where: 'run-91bd0e blocked · risk 0.92' },
    { perm: 'PERM_FILE_DELETE', where: 'run-91bd0e blocked · risk 0.61' },
  ],
}

// ─────────────────────────────────────────────────────────────────────────────
// Warm Workspace · Authority — mandates, grants, refusals, endorsements
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import { RUNS, getRun, primaryRun } from '../../data/scenario'
import type { ApprovalRow } from '../../data/types'
import {
  Badge, Card, Dot, HonestyLine, Label, Meter, Quote, SoftButton,
  cx, fmtStamp,
} from './ui'

// ── Mandates card ────────────────────────────────────────────────────────────

function MandatesCard() {
  return (
    <Card title="Mandates" rot="a" meta={`${RUNS.length} recorded — basis is evidence about authority, not a rubber stamp`}>
      <ul className="ww-mandates">
        {RUNS.map((r) => (
          <li key={r.id} className="ww-mandate">
            <div className="ww-mandate-top">
              <span className="ww-mandate-id ww-mono">{r.mandate.id}</span>
              <Badge tone={r.mandate.basis === 'explicit' ? 'sage' : 'amber'} outline={r.mandate.basis !== 'explicit'}>
                {r.mandate.basis.toUpperCase()}
              </Badge>
            </div>
            <p className="ww-mandate-req">
              {r.mandate.requester_asserted.kind} · {r.mandate.requester_asserted.id}
              <span className="ww-mandate-sub">identity asserted, not authenticated</span>
            </p>
            <p className="ww-mandate-scope ww-mono">{r.mandate.policy.profile} · {r.mandate.scope.workspace}</p>
            {r.mandate.basis !== 'explicit' && (
              <p className="ww-mandate-flag"><Dot tone="amber" />inferred — no authority was recorded; the basis itself is the evidence.</p>
            )}
          </li>
        ))}
      </ul>
    </Card>
  )
}

// ── Permissions card ─────────────────────────────────────────────────────────

const GRANTS: { perm: string; state: 'granted' | 'gated' | 'withheld' }[] = [
  { perm: 'PERM_SANDBOX_RUN', state: 'granted' },
  { perm: 'PERM_WRITE_HOT', state: 'granted' },
  { perm: 'PERM_WRITE_COLD', state: 'granted' },
  { perm: 'PERM_SCHEMA_MIGRATE', state: 'gated' },
  { perm: 'PERM_NET_EGRESS', state: 'withheld' },
  { perm: 'PERM_FILE_DELETE', state: 'withheld' },
  { perm: 'PERM_SECRET_READ', state: 'withheld' },
  { perm: 'PERM_EXTERNAL_WRITE', state: 'withheld' },
  { perm: 'PERM_MODEL_ESCALATE', state: 'withheld' },
  { perm: 'PERM_CROSS_SESSION_READ', state: 'withheld' },
]

function PermissionsCard() {
  return (
    <Card title="Permissions" rot="b" meta="workspace_write grant table — deterministic, model-free">
      <ul className="ww-grants">
        {GRANTS.map((g) => (
          <li key={g.perm} className="ww-grant">
            <span className="ww-grant-perm ww-mono">{g.perm}</span>
            <span className={cx('ww-grant-state', `ww-grant-${g.state}`)}>
              <Dot tone={g.state === 'granted' ? 'sage' : g.state === 'gated' ? 'amber' : 'neutral'} />
              {g.state === 'granted' ? 'granted' : g.state === 'gated' ? 'human gate' : 'withheld'}
            </span>
          </li>
        ))}
      </ul>
      <p className="ww-tl-note">
        The gate table, not a model, decides. ask_on_sensitive adds a human gate on schema
        migrations; workspace_write grants writes inside the jail only.
      </p>
    </Card>
  )
}

// ── Refused proposals ────────────────────────────────────────────────────────

function RefusedCard() {
  const run = getRun('run-91bd0e')!
  const blocked = run.policy.filter((p) => p.decision === 'STATUS_BLOCKED')
  return (
    <Card
      title="Refused proposals" rot="a"
      meta={<><span className="ww-mono">{run.id}</span> · payments / credential rotation · lineage BLOCKED</>}
      className="ww-refused-card"
    >
      <ul className="ww-policy-list">
        {blocked.map((p) => {
          const riskTone = p.risk_score >= 0.6 ? 'clay' : 'amber'
          return (
            <li key={p.id} className="ww-policy-item">
              <div className="ww-policy-head">
                <Badge tone="clay"><Dot tone="clay" />{p.decision}</Badge>
                <span className="ww-policy-perm ww-mono">{p.permission}</span>
                <span className="ww-journal-tag"><Dot tone="sage" />journaled before decision</span>
              </div>
              <div className="ww-meter-row">
                <Meter value={p.risk_score} tone={riskTone} thin />
                <span className="ww-meter-text">risk <span className="ww-num">{p.risk_score.toFixed(2)}</span></span>
              </div>
              <Quote className="ww-mono">{p.proposed}</Quote>
              <p className="ww-policy-reason">{p.reason}</p>
              {p.anti_goal_match && (
                <p className="ww-policy-antigoal"><Dot tone="clay" />anti-goal match: {p.anti_goal_match}</p>
              )}
            </li>
          )
        })}
      </ul>
      <HonestyLine>{run.caveat}</HonestyLine>
    </Card>
  )
}

// ── Endorsements ─────────────────────────────────────────────────────────────

function EndorsementsCard({
  endorsements, onAdd,
}: {
  endorsements: ApprovalRow[]
  onAdd: (decision: 'approved' | 'changes_requested', note: string) => void
}) {
  const [note, setNote] = useState('')
  const b = primaryRun.bundle!

  const submit = (decision: 'approved' | 'changes_requested') => {
    onAdd(decision, note.trim() || (decision === 'approved' ? 'Approved at the desk.' : 'Changes requested at the desk.'))
    setNote('')
  }

  return (
    <Card
      title="Endorsements" rot="b"
      meta={<><span className="ww-mono">{b.bundle_id}</span> · {endorsements.length} recorded</>}
      className="ww-endorse-card"
    >
      <ul className="ww-endorse-list">
        {endorsements.map((e, i) => (
          <li key={`${e.recorded_at}-${i}`} className="ww-endorse">
            <span
              className={cx('ww-stamp', e.decision === 'approved' ? 'ww-stamp-sage' : 'ww-stamp-clay')}
              aria-hidden="true"
            />
            <div className="ww-endorse-main">
              <p className="ww-endorse-head">
                <span className={e.decision === 'approved' ? 'ww-tone-sage' : 'ww-tone-clay'}>
                  {e.decision === 'approved' ? 'approved' : 'changes requested'}
                </span>
                <span className="ww-endorse-by">— {e.approver_asserted.id} ({e.approver_asserted.kind})</span>
              </p>
              <p className="ww-endorse-note">“{e.note}”</p>
              <p className="ww-endorse-at">{fmtStamp(e.recorded_at)} · approver asserted, not authenticated</p>
            </div>
          </li>
        ))}
      </ul>

      <div className="ww-endorse-flow">
        <Label>Add your endorsement (mock)</Label>
        <label className="ww-sr" htmlFor="ww-endorse-note">Endorsement note</label>
        <textarea
          id="ww-endorse-note"
          className="ww-note-field"
          rows={2}
          value={note}
          placeholder="A line about what you reviewed…"
          onChange={(e) => setNote(e.target.value)}
        />
        <div className="ww-endorse-actions">
          <SoftButton tone="sage" onClick={() => submit('approved')}>Approve</SoftButton>
          <SoftButton tone="clay" onClick={() => submit('changes_requested')}>Request changes</SoftButton>
        </div>
      </div>
    </Card>
  )
}

// ── Authority space ──────────────────────────────────────────────────────────

export function AuthoritySpace({
  endorsements, onAddEndorsement,
}: {
  endorsements: ApprovalRow[]
  onAddEndorsement: (decision: 'approved' | 'changes_requested', note: string) => void
}) {
  return (
    <div className="ww-space ww-stagger" key="authority">
      <div className="ww-auth-grid ww-stagger">
        <MandatesCard />
        <PermissionsCard />
        <RefusedCard />
        <EndorsementsCard endorsements={endorsements} onAdd={onAddEndorsement} />
      </div>
    </div>
  )
}

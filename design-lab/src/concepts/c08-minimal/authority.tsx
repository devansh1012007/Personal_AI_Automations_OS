// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism (Stille) — Authority
//
// Who asked, what was granted, what was refused, who reviewed. Deterministic
// policy is the hero: a model can be argued into yes; the table cannot.
// ─────────────────────────────────────────────────────────────────────────────
import { useState } from 'react'

import { RUNS, primaryRun } from '../../data/scenario'
import type { ApprovalRow, Run } from '../../data/types'
import { PolicyItem } from './executions'
import {
  Section,
  ViewHead,
  fmtDate,
  fmtDateTime,
  stagger,
  useMn,
} from './ui'

// ── Mandates ─────────────────────────────────────────────────────────────────

function Mandates() {
  return (
    <ul className="mn-rows" aria-label="Mandates">
      {RUNS.map((r, i) => (
        <li key={r.id} className="mn-mandate mn-rise" style={stagger(i)}>
          <p className="mn-mandate-l1">
            <span className="mn-tab">{r.id}</span>
            <span className="mn-small mn-grey"> · {r.mandate.id}</span>
            <span className="mn-mandate-date mn-small mn-grey">{fmtDate(r.started_at)}</span>
          </p>
          <p className="mn-mandate-l2">
            <span className="mn-scaps">{r.mandate.basis}</span>
            {r.mandate.basis === 'inferred' && (
              <span className="mn-grey"> — no authority was recorded</span>
            )}
            {' · '}
            {r.mandate.requester_asserted.id} ({r.mandate.requester_asserted.kind}, asserted)
            {' · '}
            {r.mandate.policy.label}
          </p>
        </li>
      ))}
    </ul>
  )
}

// ── Permissions ──────────────────────────────────────────────────────────────

const GRANTED = ['PERM_SANDBOX_RUN', 'PERM_WRITE_HOT', 'PERM_WRITE_COLD']

const WITHHELD: { name: string; note?: string }[] = [
  { name: 'PERM_NET_EGRESS' },
  { name: 'PERM_EXTERNAL_WRITE' },
  { name: 'PERM_FILE_DELETE' },
  { name: 'PERM_SECRET_READ' },
  { name: 'PERM_SCHEMA_MIGRATE', note: 'human gate under ask_on_sensitive' },
  { name: 'PERM_MODEL_ESCALATE' },
  { name: 'PERM_CROSS_SESSION_READ' },
]

function Permissions() {
  return (
    <div>
      <p className="mn-small mn-grey">
        Profile workspace-write @ 5f2e9c1 — the grants in force for ~/work/ledger-service.
      </p>
      <div className="mn-perms">
        <div>
          <h3 className="mn-h3">Granted</h3>
          <ul className="mn-permlist">
            {GRANTED.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
        <div>
          <h3 className="mn-h3">Withheld</h3>
          <ul className="mn-permlist">
            {WITHHELD.map((p) => (
              <li key={p.name}>
                {p.name}
                {p.note && <span className="mn-grey"> — {p.note}</span>}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  )
}

// ── Denied proposals ─────────────────────────────────────────────────────────

function DeniedProposals() {
  const denied = RUNS.find((r) => r.scenario === 'denied') ?? primaryRun
  return (
    <div>
      <p className="mn-small mn-grey">
        {denied.id} — {denied.label}. Both proposals are in the ledger; neither effect occurred.
      </p>
      <ul className="mn-rows" aria-label="Denied proposals">
        {denied.policy
          .filter((p) => p.decision === 'STATUS_BLOCKED')
          .map((p) => (
            <PolicyItem key={p.id} p={p} meta={`${denied.id} · ${fmtDateTime(p.at)}`} />
          ))}
      </ul>
    </div>
  )
}

// ── Approvals + endorsement flow ─────────────────────────────────────────────

const DECISION_LABEL: Record<ApprovalRow['decision'], string> = {
  approved: 'Approved',
  rejected: 'Rejected',
  changes_requested: 'Changes requested',
}

function Approvals({ run }: { run: Run }) {
  const { announce } = useMn()
  const [extra, setExtra] = useState<Record<string, ApprovalRow[]>>({})
  const [flow, setFlow] = useState<'approved' | 'changes_requested' | null>(null)
  const [note, setNote] = useState('')

  const bundle = run.bundle
  const rows: ApprovalRow[] = bundle
    ? [...bundle.approvals, ...(extra[run.id] ?? [])]
    : extra[run.id] ?? []

  const record = () => {
    if (!flow) return
    const row: ApprovalRow = {
      approver_asserted: { kind: 'human:reviewer', id: 'you@workstation' },
      decision: flow,
      note: note.trim(),
      recorded_at: new Date().toISOString(),
    }
    setExtra((e) => ({ ...e, [run.id]: [...(e[run.id] ?? []), row] }))
    setFlow(null)
    setNote('')
    announce(
      flow === 'approved'
        ? `Approval recorded (mock): approved — ${run.id}`
        : `Decision recorded (mock): changes requested — ${run.id}`,
    )
  }

  return (
    <div>
      {!bundle && (
        <p className="mn-small mn-grey">
          {run.id} has no attested bundle — nothing to endorse.
        </p>
      )}
      {rows.length === 0 && bundle && (
        <p className="mn-small mn-grey">No approvals recorded for {run.id}.</p>
      )}
      {rows.length > 0 && (
        <ul className="mn-rows" aria-label="Approvals">
          {rows.map((a, i) => (
            <li key={`${a.recorded_at}-${i}`} className="mn-approval">
              <p className="mn-approval-l1">
                <span className="mn-scaps">{DECISION_LABEL[a.decision]}</span>
                <span className="mn-grey"> · {a.approver_asserted.id} ({a.approver_asserted.kind}, asserted)</span>
              </p>
              <p className="mn-approval-l2">
                {a.note || 'No note recorded.'} <span className="mn-small mn-grey">— {fmtDateTime(a.recorded_at)}</span>
              </p>
            </li>
          ))}
        </ul>
      )}

      {bundle && (
        <div className="mn-endorse mn-noprint">
          {flow === null ? (
            <p className="mn-actions">
              <button type="button" className="mn-linkbtn" onClick={() => setFlow('approved')}>
                Approve
              </button>
              <span className="mn-sep" aria-hidden="true">·</span>
              <button type="button" className="mn-linkbtn" onClick={() => setFlow('changes_requested')}>
                Request changes
              </button>
              <span className="mn-small mn-grey"> — endorse {run.id} (mock)</span>
            </p>
          ) : (
            <div className="mn-endorse-form">
              <label className="mn-small mn-grey" htmlFor="mn-endorse-note">
                {flow === 'approved' ? 'Approval' : 'Change request'} note for {run.id}
              </label>
              <textarea
                id="mn-endorse-note"
                className="mn-input"
                rows={2}
                placeholder="Note (optional)"
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
              <p className="mn-actions">
                <button type="button" className="mn-linkbtn" onClick={record}>
                  Record {flow === 'approved' ? 'approval' : 'change request'}
                </button>
                <span className="mn-sep" aria-hidden="true">·</span>
                <button
                  type="button"
                  className="mn-linkbtn"
                  onClick={() => {
                    setFlow(null)
                    setNote('')
                  }}
                >
                  Cancel
                </button>
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ── The view ─────────────────────────────────────────────────────────────────

export function AuthorityView({ run }: { run: Run }) {
  return (
    <div className="mn-view">
      <ViewHead
        title="Authority"
        lead="Who asked for the work, what was granted, what was refused — and who reviewed the result."
        note="A model can be argued into yes; the table cannot."
      />
      <Section id="mn-mandates" title="Mandates">
        <Mandates />
      </Section>
      <Section id="mn-perms" title="Permissions">
        <Permissions />
      </Section>
      <Section id="mn-denied" title="Denied proposals">
        <DeniedProposals />
      </Section>
      <Section id="mn-approvals" title="Approvals">
        <Approvals run={run} />
      </Section>
    </div>
  )
}

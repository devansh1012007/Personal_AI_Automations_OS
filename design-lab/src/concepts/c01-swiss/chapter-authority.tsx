// ─────────────────────────────────────────────────────────────────────────────
// Chapter 05 · Authority — mandates, deterministic policy, approvals, and the
// honesty notes. "A model can be argued into yes; this table cannot."
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { ApprovalRow } from '../../data/types'
import { RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import {
  ChapterHead,
  HashButton,
  Scroll,
  SectionTitle,
  Token,
  fmtInt,
  fmtTime,
  useSw,
} from './ui'

export function AuthorityChapter() {
  const { announce } = useSw()
  const [note, setNote] = useState('')
  const [localApprovals, setLocalApprovals] = useState<ApprovalRow[]>([])

  const grants = RUNS.flatMap((run) =>
    run.policy
      .filter((d) => d.decision === 'STATUS_APPROVED')
      .map((d) => ({ run, d })),
  )

  const denied = RUNS.flatMap((run) =>
    run.policy
      .filter((d) => d.decision === 'STATUS_BLOCKED')
      .map((d) => ({ run, d })),
  )

  const bundle = primaryRun.bundle
  const approvals: ApprovalRow[] = bundle
    ? [...bundle.approvals, ...localApprovals]
    : localApprovals

  const recordApproval = (decision: 'approved' | 'changes_requested') => {
    const row: ApprovalRow = {
      approver_asserted: { kind: 'human:reviewer', id: 'you@workstation' },
      decision,
      note: note.trim() || 'No note supplied.',
      recorded_at: new Date().toISOString(),
    }
    setLocalApprovals((prev) => [...prev, row])
    setNote('')
    announce(
      `Approval recorded (mock): ${decision === 'approved' ? 'approved' : 'changes requested'}`,
    )
  }

  return (
    <div>
      <ChapterHead
        num="05"
        kicker="Mandates &amp; deterministic policy"
        title="Authority"
        lead={
          <>
            Authority is granted before execution, in writing, with a scope and a
            budget. Policy is a rule table: it reads the proposal, weighs the risk,
            and returns a verdict that cannot be argued with.
          </>
        }
        keyFact="No model was ever consulted"
      />

      <div className="sw-grid">
        {/* ── 5.1 Mandates ──────────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec sw-sec--ink">
          <SectionTitle
            num="5.1"
            title="Mandates"
            right={<span>{RUNS.length} lineages · identity asserted</span>}
          />
          <Scroll label="Mandates across runs">
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Mandate</th>
                  <th scope="col">Run</th>
                  <th scope="col">Requester (asserted)</th>
                  <th scope="col">Basis</th>
                  <th scope="col">Identity</th>
                  <th scope="col">Policy profile</th>
                  <th scope="col" className="sw-num">Budget</th>
                </tr>
              </thead>
              <tbody>
                {RUNS.map((run) => {
                  const m = run.mandate
                  return (
                    <tr key={m.id}>
                      <td className="sw-td-strong">{m.id}</td>
                      <td className="sw-cmd">{run.id}</td>
                      <td>
                        {m.requester_asserted.kind}
                        <span className="sw-cellsub">{m.requester_asserted.id}</span>
                      </td>
                      <td>
                        <Token tone={m.basis === 'inferred' ? 'red' : 'ink'}>
                          {m.basis}
                        </Token>
                      </td>
                      <td>Asserted</td>
                      <td>
                        {m.policy.label}{' '}
                        <HashButton
                          hash={m.policy.sha256}
                          label={`Policy sha256 — ${m.id}`}
                        />
                      </td>
                      <td className="sw-num">
                        {fmtInt(m.scope.budget.tokens)} tok
                        <span className="sw-cellsub">
                          {m.scope.budget.wall_clock_minutes} min wall
                        </span>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            <strong>Honesty note.</strong> An <span className="sw-red">inferred</span>{' '}
            basis is recorded as evidence that <strong>no authority was explicitly
            granted</strong> — it is a fact about the absence of authority, not
            authority itself. Requester identity is always asserted, never
            authenticated.
          </p>
        </section>

        {/* ── 5.2 Permission grants ─────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="5.2"
            title="Permission grants"
            right={<span>{grants.length} approved verdicts</span>}
          />
          <Scroll label="Permission grants">
            <table className="sw-table">
              <caption>
                Every proposal is journaled before decision — grants included.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Recorded</th>
                  <th scope="col">Run</th>
                  <th scope="col">Permission</th>
                  <th scope="col">Decision</th>
                  <th scope="col" className="sw-num">Risk</th>
                  <th scope="col">Human gate</th>
                  <th scope="col">Proposed</th>
                </tr>
              </thead>
              <tbody>
                {grants.map(({ run, d }) => (
                  <tr key={d.id}>
                    <td className="sw-td-time">{fmtTime(d.at)}</td>
                    <td className="sw-cmd">{run.id}</td>
                    <td className="sw-cmd">{d.permission}</td>
                    <td>
                      <Token tone="ink">{d.decision}</Token>
                    </td>
                    <td className="sw-num">{d.risk_score.toFixed(2)}</td>
                    <td>{d.requires_human_gate ? 'Yes' : 'No'}</td>
                    <td className="sw-td-dim sw-cmd">{d.proposed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        </section>

        {/* ── 5.3 Denied proposals — ruled exhibit ──────────────────────── */}
        <section className="sw-col-12 sw-sec sw-sec--ink">
          <SectionTitle
            num="5.3"
            title="Denied proposals"
            right={<span>exhibit — run-91bd0e</span>}
          />
          <Scroll label="Denied proposals exhibit">
            <table className="sw-table">
              <caption>
                Both proposals were journaled before decision — the ledger saw
                them first; neither effect occurred.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Nº</th>
                  <th scope="col">Proposed command</th>
                  <th scope="col">Permission</th>
                  <th scope="col">Decision</th>
                  <th scope="col" className="sw-num">Risk</th>
                  <th scope="col">Reason</th>
                </tr>
              </thead>
              <tbody>
                {denied.map(({ d }, i) => (
                  <tr key={d.id}>
                    <td className="sw-num sw-td-dim">{i + 1}</td>
                    <td className="sw-cmd sw-td-strong">
                      {d.proposed}
                      {d.anti_goal_match && (
                        <span className="sw-cellsub">anti-goal: {d.anti_goal_match}</span>
                      )}
                    </td>
                    <td className="sw-cmd">{d.permission}</td>
                    <td>
                      <Token tone="red">{d.decision}</Token>
                    </td>
                    <td className="sw-num">{d.risk_score.toFixed(2)}</td>
                    <td className="sw-td-dim">{d.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            Rejected by rule, not by model — a denial is a verdict from a table
            that cannot be argued into yes. A denial proves the proxy said no; it
            does not prove what the harness would have done outside the proxy.
          </p>
        </section>

        {/* ── 5.4 Approvals ─────────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="5.4"
            title="Approvals"
            right={<span>on bundle {bundle?.bundle_id ?? '—'} · mock recorder</span>}
          />
          <div className="sw-grid">
            <div className="sw-col-4">
              <form
                className="sw-form"
                onSubmit={(e) => {
                  e.preventDefault()
                }}
              >
                <div className="sw-field">
                  <label htmlFor="sw-approval-note">Note (recorded with the decision)</label>
                  <input
                    id="sw-approval-note"
                    className="sw-input"
                    type="text"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="e.g. diff matches the mandate intent"
                  />
                </div>
                <div className="sw-btnrow">
                  <button
                    type="button"
                    className="sw-btn sw-btn--solid"
                    onClick={() => recordApproval('approved')}
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className="sw-btn"
                    onClick={() => recordApproval('changes_requested')}
                  >
                    Request changes
                  </button>
                </div>
              </form>
              <p className="sw-sec-note">
                The approver identity is <strong>asserted</strong> — this recorder is a
                mock; nothing leaves this page.
              </p>
            </div>
            <div className="sw-col-8">
              <Scroll label="Approvals list">
                <table className="sw-table">
                  <thead>
                    <tr>
                      <th scope="col">Approver (asserted)</th>
                      <th scope="col">Decision</th>
                      <th scope="col">Note</th>
                      <th scope="col">Recorded</th>
                    </tr>
                  </thead>
                  <tbody>
                    {approvals.map((a, i) => {
                      const isLocal = i >= (bundle?.approvals.length ?? 0)
                      return (
                        <tr key={`${a.recorded_at}-${i}`}>
                          <td>
                            {a.approver_asserted.kind}
                            <span className="sw-cellsub">{a.approver_asserted.id}</span>
                          </td>
                          <td>
                            <Token tone="ink">{a.decision}</Token>
                            {isLocal && <span className="sw-cellsub">recorded just now · mock</span>}
                          </td>
                          <td className="sw-td-dim">{a.note}</td>
                          <td className="sw-td-time">{fmtTime(a.recorded_at)}</td>
                        </tr>
                      )
                    })}
                    {approvals.length === 0 && (
                      <tr>
                        <td colSpan={4} className="sw-td-dim">
                          No approvals recorded.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </Scroll>
            </div>
          </div>
        </section>

        {/* ── 5.5 Reading the evidence ──────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="5.5"
            title="Reading the evidence"
            right={<span>{TRUST_NOTES.length} reference notes</span>}
          />
          <ol className="sw-notes">
            {TRUST_NOTES.map((n) => (
              <li key={n.id}>
                <p className="sw-notes-head">{n.headline}</p>
                <p className="sw-notes-body">{n.body}</p>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </div>
  )
}

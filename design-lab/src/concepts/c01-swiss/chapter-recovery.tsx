// ─────────────────────────────────────────────────────────────────────────────
// Chapter 04 · Recovery — interruption, drift, reconciliation, human decisions
// run-c447a1 (ROLLED_BACK) and run-5b6f30 (PARKED_HUMAN).
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import { getRun } from '../../data/scenario'
import {
  ChapterHead,
  Dot,
  HashButton,
  Scroll,
  SectionTitle,
  Token,
  fmtTime,
  useSw,
} from './ui'

const DECISION_ACTIONS = ['Inspect workspace', 'Discard workspace', 'Escalate'] as const

interface MockDecision {
  at: string
  action: string
}

export function RecoveryChapter() {
  const { announce } = useSw()
  const interrupted = getRun('run-c447a1')
  const unknown = getRun('run-5b6f30')
  const [decisions, setDecisions] = useState<MockDecision[]>([])

  const recordDecision = (action: string) => {
    const at = new Date().toISOString()
    setDecisions((prev) => [...prev, { at, action }])
    announce(`Decision recorded (mock): ${action}`)
  }

  if (!interrupted || !unknown) return null

  const rec = interrupted.recovery
  const unk = unknown.recovery
  if (!rec || !unk) return null

  return (
    <div>
      <ChapterHead
        num="04"
        kicker="Interruption · drift · reconciliation"
        title="Recovery"
        lead={
          <>
            When a run dies mid-flight, nothing is guessed: the sweep replays the
            ledger, compares the workspace against its checkpoints, classifies the
            interrupted effect honestly, and either reconciles or parks the decision
            with a human. Rollback is not undo — history is never edited.
          </>
        }
        keyFact="Compensation is a new, separately authorized action — never an undo"
      />

      <div className="sw-grid">
        {/* ── 4.1 Recovery dossier — run-c447a1 ─────────────────────────── */}
        <section className="sw-col-12 sw-sec sw-sec--ink">
          <SectionTitle
            num="4.1"
            title={`Recovery dossier — ${interrupted.id}`}
            right={<span>{interrupted.label}</span>}
          />
          <dl className="sw-facts">
            <div className="sw-fact">
              <dt>Crash state</dt>
              <dd>
                <Token tone="red">{rec.crash.state}</Token>
                {rec.crash.killed_reason ? ` — ${rec.crash.killed_reason}` : ''}
                {rec.crash.signal ? ` — ${rec.crash.signal}` : ''}
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Crash at</dt>
              <dd>{fmtTime(rec.crash.at)}</dd>
            </div>
            <div className="sw-fact">
              <dt>Interrupted effect</dt>
              <dd>
                <Token tone="red">{rec.interruption}</Token>
                <span className="sw-cellsub">
                  the journal holds the proposal and pre-digest only
                </span>
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Outcome</dt>
              <dd>
                <Token tone="ink">{rec.outcome}</Token>
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Crash note</dt>
              <dd>{rec.crash.note}</dd>
            </div>
          </dl>
          <p className="sw-sec-note">{rec.decision_note}</p>
        </section>

        {/* ── 4.2 Checkpoints ───────────────────────────────────────────── */}
        <section className="sw-col-6 sw-sec">
          <SectionTitle num="4.2" title="Checkpoints" right={<span>manifest hashes</span>} />
          <Scroll label="Checkpoints — run-c447a1">
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Checkpoint</th>
                  <th scope="col">At</th>
                  <th scope="col">Manifest</th>
                  <th scope="col" className="sw-num">Files</th>
                  <th scope="col">Note</th>
                </tr>
              </thead>
              <tbody>
                {rec.checkpoints.map((c) => (
                  <tr key={c.id}>
                    <td className="sw-td-strong">{c.id}</td>
                    <td className="sw-td-time">{fmtTime(c.at)}</td>
                    <td>
                      <HashButton
                        hash={c.manifest_hash}
                        label={`checkpoint manifest — ${c.id} — ${interrupted.id}`}
                      />
                    </td>
                    <td className="sw-num">{c.files}</td>
                    <td className="sw-td-dim">{c.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        </section>

        {/* ── 4.3 Workspace drift ───────────────────────────────────────── */}
        <section className="sw-col-6 sw-sec">
          <SectionTitle
            num="4.3"
            title="Workspace drift"
            right={<span>{rec.workspace_drift.length} paths</span>}
          />
          <ul className="sw-drift">
            {rec.workspace_drift.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
          <p className="sw-sec-note">
            Drift is measured against the newest checkpoint manifest — a missing file
            is named, never blanked.
          </p>
        </section>

        {/* ── 4.4 Reconciliation ────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="4.4"
            title="Reconciliation"
            right={<span>replay from the lineage head</span>}
          />
          <ol className="sw-ol">
            {rec.reconciliation.map((step, i) => (
              <li key={i}>
                <span className="sw-ol-value">{step}</span>
              </li>
            ))}
          </ol>
        </section>

        {/* ── 4.5 Compensation ──────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="4.5"
            title="Compensation"
            right={<span>a new lineage, separately authorized</span>}
          />
          <Scroll label="Compensation — run-c447a1">
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Nº</th>
                  <th scope="col">Action</th>
                  <th scope="col">Status</th>
                </tr>
              </thead>
              <tbody>
                {rec.compensation?.actions.map((action, i) => {
                  const status = rec.compensation?.statuses[i] ?? '—'
                  return (
                    <tr key={i}>
                      <td className="sw-num sw-td-dim">{i + 1}</td>
                      <td className="sw-cmd">{action}</td>
                      <td>
                        <Dot
                          tone={
                            status === 'compensated' || status === 'already_compensated'
                              ? 'green'
                              : status === 'failed'
                                ? 'red'
                                : 'amber'
                          }
                        />
                        <Token tone={status === 'failed' ? 'red' : 'ink'}>{status}</Token>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">{interrupted.caveat}</p>
        </section>

        {/* ── 4.6 Awaiting human — run-5b6f30 ───────────────────────────── */}
        <section className="sw-col-12 sw-sec sw-sec--ink">
          <SectionTitle
            num="4.6"
            title={`Awaiting human attestation — ${unknown.id}`}
            right={<span>{unknown.label}</span>}
          />
          <dl className="sw-facts">
            <div className="sw-fact">
              <dt>Crash state</dt>
              <dd>
                <Token tone="red">{unk.crash.state}</Token>
                {unk.crash.signal ? ` — ${unk.crash.signal}` : ''}
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Interrupted effect</dt>
              <dd>
                <Token tone="red">{unk.interruption}</Token>
                <span className="sw-cellsub">no completion row exists</span>
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Outcome</dt>
              <dd>
                <Token tone="ink">{unk.outcome}</Token>
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Crash note</dt>
              <dd>{unk.crash.note}</dd>
            </div>
          </dl>
          <ul className="sw-drift" style={{ marginTop: 16 }}>
            {unk.workspace_drift.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
          <p className="sw-notefence" style={{ marginTop: 16 }}>
            Unknown is not failure. Nothing re-runs, and AWAITING_HUMAN is never
            auto-resumed — a crash must not silently become consent.
          </p>
        </section>

        {/* ── 4.7 Decision panel ────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec sw-decision">
          <SectionTitle
            num="4.7"
            title="Human decision required"
            right={<span>mock — records locally only</span>}
          />
          <p className="sw-decision-note">{unk.decision_note}</p>
          <div className="sw-btnrow">
            {DECISION_ACTIONS.map((action) => (
              <button
                key={action}
                type="button"
                className={`sw-btn${action === 'Escalate' ? '' : ' sw-btn--solid'}`}
                onClick={() => recordDecision(action)}
              >
                {action}
              </button>
            ))}
          </div>
          <ul className="sw-decisions" aria-label="Recorded decisions (mock)">
            {decisions.length === 0 && (
              <li className="sw-td-dim">No decision recorded yet — the workspace waits.</li>
            )}
            {decisions.map((d, i) => (
              <li key={i}>
                <span className="sw-td-strong">Decision recorded (mock):</span> {d.action}
                <span className="sw-decision-at">{fmtTime(d.at)}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  )
}

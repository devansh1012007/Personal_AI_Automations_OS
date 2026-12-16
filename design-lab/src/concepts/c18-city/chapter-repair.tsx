// ─────────────────────────────────────────────────────────────────────────────
// Concept 18 · Agent Metropolis — District 4: REPAIR WORKS
// The recovery workshop. The interrupted run is an incident report and an
// inspection checklist; compensation is documented as numbered repair
// invoices (a NEW lineage, never an undo); checkpoints are spare-parts bins.
// The parked job waits with its three options — mock decisions only.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import { RUNS } from '../../data/scenario'
import {
  ChapterHead,
  HashBtn,
  Plate,
  SecHead,
  fmtClock,
  fmtTime,
  useMt,
} from './ui'

const interrupted = RUNS.find((r) => r.id === 'run-c447a1')
const parked = RUNS.find((r) => r.id === 'run-5b6f30')

type Option = 'Inspect workspace' | 'Discard workspace' | 'Escalate'

const OPTION_NOTES: Record<Option, string> = {
  'Inspect workspace':
    'A human attests the staging DB change is a benign dry-run side-effect. Only then may anything be authored — nothing re-runs by itself.',
  'Discard workspace':
    'The workspace is discarded against the checkpoint manifest. The unknown outcome stays recorded as unknown; history is never edited.',
  Escalate:
    'The decision moves to a second human with more authority. The job stays parked — parking is not failure, and it is not consent.',
}

export function RepairChapter() {
  const { announce, openPermit } = useMt()
  const [decision, setDecision] = useState<Option | null>(null)

  if (!interrupted || !interrupted.recovery || !parked || !parked.recovery) return null
  const rec = interrupted.recovery
  const parkedRec = parked.recovery

  const decide = (option: Option) => {
    setDecision(option)
    announce(
      `Mock decision recorded for ${parked.id}: ${option}. The run remains PARKED_HUMAN — no runtime is connected, nothing was executed.`,
    )
  }

  return (
    <div className="mt-chapter">
      <ChapterHead
        code="D4"
        title="Repair Works"
        lead={
          <>
            Nothing re-runs without a human. The sweep reconciled the interrupted lineage against its checkpoints and
            rolled it back by authoring compensation — a new, separately authorized action. Cancelling execution never
            undoes effects.
          </>
        }
      />

      <section className="mt-motto" aria-label="Workshop motto">
        <p className="mt-motto-line">NOTHING RE-RUNS WITHOUT A HUMAN</p>
        <p className="mt-motto-note">{rec.decision_note}</p>
      </section>

      <div className="mt-repair-grid">
        <div className="mt-repair-main">
          <SecHead num="W·1" title="Incident report" right={<span className="mt-mono mt-dim">{interrupted.id}</span>} />
          <Plate title={`Crash — ${rec.crash.state}`} tone="orange">
            <dl className="mt-spec">
              <div className="mt-spec-row">
                <dt>state</dt>
                <dd className="mt-mono">
                  {rec.crash.state}
                  {rec.crash.killed_reason ? ` (${rec.crash.killed_reason})` : ''}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>at</dt>
                <dd className="mt-mono">{fmtTime(rec.crash.at)}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>in-flight effect</dt>
                <dd>
                  {rec.interruption} — the journal holds the proposal and pre-digest only
                </dd>
              </div>
            </dl>
            <p className="mt-incident-note">{rec.crash.note}</p>
            <p className="mt-field-k">Workspace drift</p>
            <ul className="mt-drift">
              {rec.workspace_drift.map((d) => (
                <li key={d} className="mt-mono">
                  {d}
                </li>
              ))}
            </ul>
          </Plate>

          <SecHead num="W·2" title="Inspection checklist — reconciliation" />
          <ol className="mt-checklist">
            {rec.reconciliation.map((step, i) => (
              <li key={step} className="mt-checkitem">
                <span className="mt-checkmark" aria-hidden="true">
                  <svg viewBox="0 0 14 14" width={14} height={14}>
                    <path d="M2.5 7.5 L5.5 10.5 L11.5 3.5" fill="none" strokeWidth={2.2} className="mt-checkmark-path" />
                  </svg>
                </span>
                <span className="mt-checknum mt-mono">{String(i + 1).padStart(2, '0')}</span>
                <span className="mt-checktext">{step}</span>
                <span className="mt-checkstate">inspected</span>
              </li>
            ))}
          </ol>

          <SecHead
            num="W·3"
            title="Repair invoices — compensation"
            right={<span className="mt-chip mt-chip--teal">NEW lineage</span>}
          />
          <p className="mt-invoice-note">
            Compensation is a new, separately authorized action — never an undo. These invoices were authored as a new
            lineage; the old history was not edited.
          </p>
          <div className="mt-invoices">
            {(rec.compensation?.actions ?? []).map((action, i) => (
              <article key={action} className="mt-invoice">
                <header className="mt-invoice-head">
                  <span className="mt-mono mt-invoice-no">INVOICE {String(i + 1).padStart(2, '0')}</span>
                  <span className={`mt-chip mt-chip--teal`}>{rec.compensation?.statuses[i]}</span>
                </header>
                <p className="mt-mono mt-invoice-action">{action}</p>
                <p className="mt-invoice-foot">authorized as a NEW lineage · billed to the recovery sweep</p>
              </article>
            ))}
          </div>

          <SecHead num="W·4" title="Spare parts bins — checkpoints" />
          <div className="mt-bins">
            {rec.checkpoints.map((c) => (
              <article key={c.id} className="mt-bin">
                <div className="mt-bin-lid" aria-hidden="true" />
                <header className="mt-bin-head">
                  <span className="mt-mono mt-bin-id">{c.id}</span>
                  <span className="mt-mono mt-bin-files">{c.files} files</span>
                </header>
                <p className="mt-bin-note">{c.note}</p>
                <p className="mt-mono mt-bin-time">{fmtClock(c.at)}Z</p>
                <p className="mt-bin-hash">
                  manifest <HashBtn hash={c.manifest_hash} label={`${c.id} manifest hash`} chars={10} />
                </p>
              </article>
            ))}
          </div>
        </div>

        <aside className="mt-repair-side">
          <SecHead num="W·5" title="The parked job" right={<span className="mt-mono mt-dim">{parked.id}</span>} />
          <Plate title="Awaiting a human" tone="orange">
            <p className="mt-goal">{parked.task.goal}</p>
            <dl className="mt-spec">
              <div className="mt-spec-row">
                <dt>crash</dt>
                <dd className="mt-mono">
                  {parkedRec.crash.state}
                  {parkedRec.crash.signal ? ` — ${parkedRec.crash.signal}` : ''}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>at</dt>
                <dd className="mt-mono">{fmtTime(parkedRec.crash.at)}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>outcome</dt>
                <dd className="mt-mono">{parkedRec.outcome}</dd>
              </div>
            </dl>
            <p className="mt-incident-note">{parkedRec.crash.note}</p>
            <p className="mt-field-k">Workspace drift</p>
            <ul className="mt-drift">
              {parkedRec.workspace_drift.map((d) => (
                <li key={d} className="mt-mono">
                  {d}
                </li>
              ))}
            </ul>
          </Plate>

          <div className="mt-bay">
            <p className="mt-bay-title">DECISION BAY — three options</p>
            <p className="mt-bay-note">{parkedRec.decision_note}</p>
            <div className="mt-bay-btns">
              {(['Inspect workspace', 'Discard workspace', 'Escalate'] as Option[]).map((o) => (
                <button key={o} type="button" className={`mt-btn mt-btn--bay${decision === o ? ' is-chosen' : ''}`} onClick={() => decide(o)}>
                  {o}
                </button>
              ))}
            </div>
            <div className="mt-bay-result" aria-live="polite">
              {decision ? (
                <>
                  <p className="mt-bay-stamp mt-mono">
                    MOCK DECISION · {decision.toUpperCase()} · STILL PARKED_HUMAN
                  </p>
                  <p className="mt-bay-detail">{OPTION_NOTES[decision]}</p>
                  <p className="mt-dim">
                    This is a design concept — no runtime is connected, so nothing was inspected, discarded or escalated.
                  </p>
                </>
              ) : (
                <p className="mt-dim">No decision recorded yet. A crash must not silently become consent.</p>
              )}
            </div>
            {decision && (
              <button
                type="button"
                className="mt-btn mt-btn--ghost"
                onClick={() => {
                  setDecision(null)
                  announce('Mock decision cleared — the parked job remains awaiting a human.')
                }}
              >
                Clear the mock decision
              </button>
            )}
            <button type="button" className="mt-btn" onClick={() => openPermit(parked.id)}>
              Open the permit file
            </button>
          </div>

          <Plate title="Why nothing auto-resumes" tone="teal">
            <ul className="mt-sweep">
              {parkedRec.reconciliation.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </Plate>
        </aside>
      </div>
    </div>
  )
}

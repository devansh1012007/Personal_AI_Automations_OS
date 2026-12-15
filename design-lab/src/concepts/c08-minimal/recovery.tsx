// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism (Stille) — Recovery
//
// Two stories told as quiet documents: a rollback authored as new work, and an
// unknown outcome parked for a human. Cancelling never undoes external effects.
// ─────────────────────────────────────────────────────────────────────────────
import { useState } from 'react'

import { RUNS, primaryRun } from '../../data/scenario'
import type { RecoveryRecord } from '../../data/types'
import {
  Dot,
  Hash,
  Section,
  ViewHead,
  fmtDateTime,
  fmtTime,
  stagger,
  useMn,
  type Tone,
} from './ui'

function compTone(status: string): Tone {
  if (status === 'failed') return 'red'
  if (status === 'irreversible') return 'amber'
  return 'green'
}

/** Story one — the interruption, reconciled and rolled back. */
function RollbackStory({ rec, label }: { rec: RecoveryRecord; label: string }) {
  return (
    <Section id="mn-rec1" title="run-c447a1 — interrupted, rolled back">
      <p className="mn-small mn-grey">
        {label} · outcome <span className="mn-caps">ROLLED_BACK</span> · crash {fmtTime(rec.crash.at)} UTC
      </p>
      <p className="mn-note">Cancelling execution does not undo external effects.</p>
      <p className="mn-body">
        Docs regeneration was memory-killed mid-write. The boot sweep reconciled the workspace
        against the checkpoint manifest, classified the in-flight call as unknown, and rolled the
        lineage back via authored compensation — a new lineage, not history editing.
      </p>

      <h3 className="mn-h3">Crash</h3>
      <dl className="mn-dl mn-dl--tight">
        <div className="mn-dl-row">
          <dt>Classification</dt>
          <dd>{rec.crash.state}{rec.crash.killed_reason ? ` — ${rec.crash.killed_reason}` : ''}</dd>
        </div>
        <div className="mn-dl-row">
          <dt>At</dt>
          <dd>{fmtDateTime(rec.crash.at)}</dd>
        </div>
        <div className="mn-dl-row">
          <dt>Note</dt>
          <dd>{rec.crash.note}</dd>
        </div>
        <div className="mn-dl-row">
          <dt>In-flight effect</dt>
          <dd>{rec.interruption} — the journal holds the proposal and the pre-digest, but no completion row</dd>
        </div>
      </dl>

      <h3 className="mn-h3">Workspace drift</h3>
      <ul className="mn-prose">
        {rec.workspace_drift.map((d) => (
          <li key={d}>{d}</li>
        ))}
      </ul>

      <h3 className="mn-h3">Checkpoints</h3>
      <ul className="mn-rows" aria-label="Checkpoints">
        {rec.checkpoints.map((cp, i) => (
          <li key={cp.id} className="mn-ckpt mn-rise" style={stagger(i)}>
            <p className="mn-ckpt-l1">
              <span className="mn-tab">{cp.id}</span>
              <span className="mn-small mn-grey"> · {fmtDateTime(cp.at)} · {cp.files} files</span>
            </p>
            <p className="mn-small mn-grey">
              {cp.note} · manifest <Hash value={cp.manifest_hash} label="checkpoint manifest" />
            </p>
          </li>
        ))}
      </ul>

      <h3 className="mn-h3">Reconciliation</h3>
      <ol className="mn-prose">
        {rec.reconciliation.map((step, i) => (
          <li key={step}>
            <span className="mn-num" aria-hidden="true">{String(i + 1).padStart(2, '0')}</span>
            {step}
          </li>
        ))}
      </ol>

      <h3 className="mn-h3">Compensation</h3>
      <ul className="mn-rows" aria-label="Compensation actions">
        {rec.compensation?.actions.map((a, i) => (
          <li key={a} className="mn-comp">
            <p className="mn-comp-l1">
              <span className="mn-scaps">
                <Dot tone={compTone(rec.compensation!.statuses[i] ?? 'compensated')} />
                {rec.compensation!.statuses[i] ?? 'compensated'}
              </span>
              <span className="mn-comp-action">{a}</span>
            </p>
          </li>
        ))}
      </ul>
      <p className="mn-body">{rec.decision_note}</p>
    </Section>
  )
}

/** Story two — the unknown outcome, parked for a human. */
function UnknownStory({ rec, label }: { rec: RecoveryRecord; label: string }) {
  const { announce } = useMn()
  const [log, setLog] = useState<{ action: string; at: string }[]>([])
  const [current, setCurrent] = useState<{ action: string; at: string } | null>(null)

  const record = (action: string) => {
    const at = new Date().toISOString()
    setLog((l) => [...l, { action, at }])
    setCurrent({ action, at })
    announce(`Decision recorded (mock): ${action}`)
  }

  return (
    <Section id="mn-rec2" title="run-5b6f30 — unknown outcome, parked">
      <p className="mn-small mn-grey">
        {label} · outcome <span className="mn-caps">PARKED_HUMAN</span> · crash {fmtTime(rec.crash.at)} UTC
      </p>
      <p className="mn-vhead">
        <Dot tone="amber" /> <span className="mn-caps">UNKNOWN_OUTCOME</span>
      </p>
      <p className="mn-note">Unknown is not failure.</p>
      <p className="mn-body">
        The observe child was SIGKILLed mid-run and the staging ledger database changed after the
        last checkpoint. Whether the dry-run mutated state is unknown; the lineage is parked for a
        human decision — an unknown outcome is recorded as unknown, never silently graded.
      </p>

      <h3 className="mn-h3">Crash</h3>
      <dl className="mn-dl mn-dl--tight">
        <div className="mn-dl-row">
          <dt>Classification</dt>
          <dd>{rec.crash.state}{rec.crash.signal ? ` — ${rec.crash.signal}` : ''}</dd>
        </div>
        <div className="mn-dl-row">
          <dt>At</dt>
          <dd>{fmtDateTime(rec.crash.at)}</dd>
        </div>
        <div className="mn-dl-row">
          <dt>Note</dt>
          <dd>{rec.crash.note}</dd>
        </div>
      </dl>

      <h3 className="mn-h3">Workspace drift</h3>
      <ul className="mn-prose">
        {rec.workspace_drift.map((d) => (
          <li key={d}>{d}</li>
        ))}
      </ul>

      <h3 className="mn-h3">Reconciliation</h3>
      <ol className="mn-prose">
        {rec.reconciliation.map((step, i) => (
          <li key={step}>
            <span className="mn-num" aria-hidden="true">{String(i + 1).padStart(2, '0')}</span>
            {step}
          </li>
        ))}
      </ol>
      <p className="mn-body">{rec.decision_note}</p>

      <h3 className="mn-h3">Decision</h3>
      <div className="mn-decision">
        <p className="mn-actions mn-noprint">
          <button type="button" className="mn-linkbtn" onClick={() => record('Inspect workspace')}>
            Inspect workspace
          </button>
          <span className="mn-sep" aria-hidden="true">·</span>
          <button type="button" className="mn-linkbtn" onClick={() => record('Discard workspace')}>
            Discard workspace
          </button>
          <span className="mn-sep" aria-hidden="true">·</span>
          <button type="button" className="mn-linkbtn" onClick={() => record('Escalate')}>
            Escalate
          </button>
        </p>
        {current ? (
          <p className="mn-body">
            Current decision — {current.action} (recorded {fmtDateTime(current.at)}).{' '}
            <button type="button" className="mn-linkbtn" onClick={() => setCurrent(null)}>
              Revise
            </button>
          </p>
        ) : (
          <p className="mn-small mn-grey">No decision recorded yet — nothing re-runs until a human chooses.</p>
        )}
        {log.length > 0 && (
          <ul className="mn-decisionlog" aria-label="Decision log">
            {log.map((d, i) => (
              <li key={`${d.at}-${i}`} className="mn-small">
                Decision recorded (mock): {d.action} — {fmtDateTime(d.at)}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Section>
  )
}

export function RecoveryView() {
  const interrupted = RUNS.find((r) => r.scenario === 'interrupted') ?? primaryRun
  const unknown = RUNS.find((r) => r.scenario === 'unknown') ?? primaryRun

  return (
    <div className="mn-view">
      <ViewHead
        title="Recovery"
        lead="Two interruptions, two honest endings — a rollback authored as new work, and an outcome parked for a human."
      />
      {interrupted.recovery && <RollbackStory rec={interrupted.recovery} label={interrupted.label} />}
      {unknown.recovery && <UnknownStory rec={unknown.recovery} label={unknown.label} />}
    </div>
  )
}

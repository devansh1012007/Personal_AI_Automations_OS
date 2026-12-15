// ─────────────────────────────────────────────────────────────────────────────
// Warm Workspace · Recovery — the case files
// Two case cards: the interrupted regeneration (rolled back via compensation)
// and the unknown outcome (amber, parked for a human, decision flow).
// ─────────────────────────────────────────────────────────────────────────────

import { getRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  Badge, Card, Dot, HashChip, HonestyLine, Label, Meter, Quote, SoftButton,
  cx, fmtTime,
} from './ui'

export type UnknownChoice = 'inspect' | 'discard' | 'escalate'

const CHOICE_LABEL: Record<UnknownChoice, string> = {
  inspect: 'Inspect workspace',
  discard: 'Discard workspace',
  escalate: 'Escalate',
}

// ── Case 1: the interrupted regeneration ─────────────────────────────────────

function InterruptedCase({ run }: { run: Run }) {
  const rec = run.recovery!
  return (
    <Card
      title="The interrupted regeneration" rot="a"
      meta={<><span className="ww-mono">{run.id}</span> · docs / site regeneration</>}
      className="ww-case-card"
    >
      <div className="ww-case-head">
        <Badge tone="sage"><Dot tone="sage" />{rec.outcome}</Badge>
        <span className="ww-case-crash">
          <Dot tone="amber" />
          <span className="ww-tone-amber">crash: {rec.crash.state} · {rec.crash.killed_reason ?? rec.crash.signal ?? ''}</span>
          <span className="ww-case-crash-at">{fmtTime(rec.crash.at)}</span>
        </span>
      </div>
      <p className="ww-case-note">{rec.crash.note}</p>

      <Label>Workspace drift — what the sweep found</Label>
      <ul className="ww-drift">
        {rec.workspace_drift.map((d, i) => (
          <li key={i}><Dot tone="clay" className="ww-drift-dot" />{d}</li>
        ))}
      </ul>

      <Label>Checkpoints</Label>
      <ul className="ww-ckpts">
        {rec.checkpoints.map((c) => (
          <li key={c.id} className="ww-ckpt">
            <span className="ww-ckpt-id ww-mono">{c.id}</span>
            <span className="ww-ckpt-note">{c.note} · <span className="ww-num">{c.files}</span> files · {fmtTime(c.at)}</span>
            <HashChip value={c.manifest_hash} label="manifest" head={8} />
          </li>
        ))}
      </ul>

      <Label>Reconciliation — the sweep, step by step</Label>
      <ol className="ww-steps">
        {rec.reconciliation.map((s, i) => (
          <li key={i} className="ww-step">
            <span className="ww-step-n ww-num" aria-hidden="true">{i + 1}</span>
            <span className="ww-step-text">{s}</span>
          </li>
        ))}
      </ol>

      <Label>Compensation — a new, separately authorized lineage</Label>
      <ul className="ww-comp">
        {rec.compensation!.actions.map((a, i) => (
          <li key={i} className="ww-comp-row">
            <span className="ww-comp-action">{a}</span>
            <Badge tone="sage" className="ww-comp-badge">{rec.compensation!.statuses[i]}</Badge>
          </li>
        ))}
      </ul>

      <HonestyLine>cancelling does not undo external effects — {rec.decision_note.toLowerCase()}</HonestyLine>
    </Card>
  )
}

// ── Case 2: the unknown outcome ──────────────────────────────────────────────

function UnknownCase({
  run, decision, decisionStamp, onDecide, onRevise,
}: {
  run: Run
  decision: UnknownChoice | null
  decisionStamp: string
  onDecide: (c: UnknownChoice) => void
  onRevise: () => void
}) {
  const rec = run.recovery!
  const decided = decision !== null
  return (
    <Card
      title="The unknown outcome" rot="b"
      meta={<><span className="ww-mono">{run.id}</span> · migrations / dry-run 003</>}
      className={cx('ww-case-card', 'ww-case-unknown')}
    >
      <div className="ww-case-head">
        <Badge tone="amber"><Dot tone="amber" />UNKNOWN_OUTCOME</Badge>
        <span className="ww-case-crash">
          <Dot tone="amber" />
          <span className="ww-tone-amber">crash: {rec.crash.state} · {rec.crash.signal ?? ''}</span>
          <span className="ww-case-crash-at">{fmtTime(rec.crash.at)}</span>
        </span>
      </div>

      <p className="ww-unknown-line">unknown is not failure</p>
      <p className="ww-case-note">{rec.crash.note}</p>

      <Label>Drift after the last checkpoint</Label>
      <ul className="ww-drift">
        {rec.workspace_drift.map((d, i) => (
          <li key={i}><Dot tone="amber" className="ww-drift-dot" />{d}</li>
        ))}
      </ul>

      <Quote className="ww-unknown-note">{rec.decision_note}</Quote>
      <p className="ww-case-note">
        The sweep replayed {run.events.length} events and parked the lineage. AWAITING_HUMAN tasks are
        never auto-resumed — a crash must not silently become consent.
      </p>

      {!decided ? (
        <div className="ww-unknown-actions" role="group" aria-label="Record a decision for the unknown outcome (mock)">
          <SoftButton tone="sage" onClick={() => onDecide('inspect')}>Inspect workspace</SoftButton>
          <SoftButton tone="clay" onClick={() => onDecide('discard')}>Discard workspace</SoftButton>
          <SoftButton tone="amber" onClick={() => onDecide('escalate')}>Escalate</SoftButton>
        </div>
      ) : (
        <div className="ww-decision" role="status">
          <p className="ww-decision-head">
            <Dot tone="sage" />
            Decision recorded (mock)
          </p>
          <p className="ww-decision-choice">{CHOICE_LABEL[decision]} — recorded {decisionStamp}</p>
          <p className="ww-case-note">
            {decision === 'inspect' && 'Inspecting first: the workspace is kept until a human reads the drift. Nothing is graded yet.'}
            {decision === 'discard' && 'Discard (mock): the workspace would be quarantined and the lineage closed as ABANDONED — a new action, not an undo.'}
            {decision === 'escalate' && 'Escalated (mock): the case moves to a human attestation queue with the full ledger attached.'}
          </p>
          <SoftButton tone="walnut" onClick={onRevise}>Revise decision</SoftButton>
        </div>
      )}

      <div className="ww-case-meter">
        <Label>What is known</Label>
        <div className="ww-meter-row">
          <Meter value={0.5} tone="amber" thin />
          <span className="ww-meter-text">the migration edit is understood; the staging DB change is not</span>
        </div>
      </div>
      <HonestyLine>{run.caveat}</HonestyLine>
    </Card>
  )
}

// ── Recovery space ───────────────────────────────────────────────────────────

export function RecoverySpace({
  unknownDecision, decisionStamp, onDecide, onRevise,
}: {
  unknownDecision: UnknownChoice | null
  decisionStamp: string
  onDecide: (c: UnknownChoice) => void
  onRevise: () => void
}) {
  const interrupted = getRun('run-c447a1')!
  const unknown = getRun('run-5b6f30')!
  return (
    <div className="ww-space ww-stagger" key="recovery">
      <div className="ww-recovery-grid ww-stagger">
        <InterruptedCase run={interrupted} />
        <UnknownCase
          run={unknown}
          decision={unknownDecision}
          decisionStamp={decisionStamp}
          onDecide={onDecide}
          onRevise={onRevise}
        />
      </div>
    </div>
  )
}

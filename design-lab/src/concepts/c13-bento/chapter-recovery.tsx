// ─────────────────────────────────────────────────────────────────────────────
// Concept 13 · Bento Grid OS — Area 4 “Recovery Bay” (Recovery)
// The interrupted-run story: what killed it, how the sweep reconciled, the
// compensation work order as a NEW lineage, the checkpoints it leaned on —
// and the one decision that only a human is allowed to make.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { ReactNode } from 'react'
import { getRun } from '../../data/scenario'
import type { RecoveryRecord, Run } from '../../data/types'
import {
  AreaHead,
  Row,
  StatusWord,
  Tile,
  fmtClock,
  fmtTime,
  trunc,
  useBt,
} from './ui'

const DECISION_ACTIONS = ['Inspect workspace', 'Discard workspace', 'Escalate'] as const

const interrupted = getRun('run-c447a1')!
const parked = getRun('run-5b6f30')!

export function RecoveryArea() {
  return (
    <div>
      <AreaHead
        num="04"
        kicker="Recovery"
        title="Recovery Bay"
        lead={
          <>
            Two interruptions, two honest endings. The docs run was rolled back
            by authored compensation; the migration dry-run is parked for a
            human — unknown is not failure, and nothing re-runs without one of us.
          </>
        }
      />
      <div className="bt-grid">
        <CrashTile run={interrupted} rec={interrupted.recovery!} />
        <ReconciliationTile rec={interrupted.recovery!} runId={interrupted.id} />
        <CompensationTile run={interrupted} rec={interrupted.recovery!} />
        <CheckpointsTile run={interrupted} rec={interrupted.recovery!} />
        <DriftTile rec={interrupted.recovery!} runId={interrupted.id} />
        <NothingRerunsTile run={interrupted} />
        <ParkedTile run={parked} rec={parked.recovery!} />
        <DecisionTile run={parked} rec={parked.recovery!} />
      </div>
    </div>
  )
}

// ── Crash — state and signals ───────────────────────────────────────────────

function CrashTile({ run, rec }: { run: Run; rec: RecoveryRecord }) {
  const { openSheet } = useBt()
  return (
    <Tile
      label={`Crash — ${run.id}`}
      span={2}
      rows={2}
      onMore={() =>
        openSheet({
          kicker: 'Crash record',
          title: run.id,
          blocks: [
            {
              kind: 'kv',
              rows: [
                ['Crash state', rec.crash.state],
                ...(rec.crash.signal != null ? ([['Signal', rec.crash.signal]] as [string, string][]) : []),
                ...(rec.crash.killed_reason != null ? ([['Killed reason', rec.crash.killed_reason]] as [string, string][]) : []),
                ['At', fmtTime(rec.crash.at)],
                ['Interruption state', rec.interruption],
                ['Outcome', rec.outcome],
                ['Note', rec.crash.note],
              ],
            },
            { kind: 'note', text: 'The observe child recorded the classification — the ledger kept the last word.' },
          ],
          foot: 'Mock data — no runtime connected.',
        })
      }
    >
      <div className="bt-kvs">
        <Row k="state">
          <StatusWord word={rec.crash.state === 'resource_killed' ? 'fail' : 'unknown'} /> {rec.crash.state}
        </Row>
        {rec.crash.killed_reason != null && (
          <Row k="reason" mono>
            {rec.crash.killed_reason}
          </Row>
        )}
        {rec.crash.signal != null && (
          <Row k="signal" mono>
            {rec.crash.signal}
          </Row>
        )}
        <Row k="at" mono>
          {fmtClock(rec.crash.at)}
        </Row>
        <Row k="effect">{rec.interruption}</Row>
      </div>
      <p className="bt-tile-note">{rec.crash.note}</p>
    </Tile>
  )
}

// ── Reconciliation — the sweep's steps ──────────────────────────────────────

function ReconciliationTile({ rec, runId }: { rec: RecoveryRecord; runId: string }) {
  const { openSheet } = useBt()
  return (
    <Tile
      label="Reconciliation sweep"
      span={4}
      onMore={() =>
        openSheet({
          kicker: 'Reconciliation — replay from the lineage head',
          title: runId,
          blocks: [
            {
              kind: 'list',
              title: `${rec.reconciliation.length} steps`,
              items: rec.reconciliation.map((s, i) => (
                <span key={i} className="bt-mono">
                  {i + 1}. {s}
                </span>
              )),
            },
            { kind: 'note', text: rec.decision_note },
          ],
          foot: 'Mock data — no runtime connected.',
        })
      }
    >
      <ol className="bt-steps">
        {rec.reconciliation.map((s, i) => (
          <li key={i} className="bt-step">
            <span className="bt-step-num bt-mono">{i + 1}</span>
            <span className="bt-step-text">{s}</span>
          </li>
        ))}
      </ol>
    </Tile>
  )
}

// ── Compensation — a numbered work order in a NEW lineage ───────────────────

function CompensationTile({ run, rec }: { run: Run; rec: RecoveryRecord }) {
  const { openSheet } = useBt()
  const anchor = run.events.find((e) => e.event_type === 'RECOVERY_REPLAY_COMPLETED')
  const comp = rec.compensation
  return (
    <Tile
      label="Compensation — work order"
      span={4}
      onMore={() =>
        openSheet({
          kicker: 'Compensation work order — a new lineage',
          title: run.id,
          blocks: [
            {
              kind: 'kv',
              rows: [
                ['Lineage', 'new — separately authorized, not an undo of ' + run.id],
                ...(anchor != null
                  ? ([
                      ['Anchored at event', <span className="bt-mono" key="a">{anchor.event_id}</span>],
                      ['Anchor seq / time', <span className="bt-mono" key="s">{anchor.seq} · {fmtTime(anchor.recorded_at)}</span>],
                    ] as [string, ReactNode][])
                  : []),
                ['Outcome', rec.outcome],
              ],
            },
            ...(comp != null
              ? [
                  {
                    kind: 'list' as const,
                    title: `${comp.actions.length} actions`,
                    items: comp.actions.map((a, i) => (
                      <span key={i} className="bt-mono">
                        {i + 1}. {a} — {comp.statuses[i] ?? '—'}
                      </span>
                    )),
                  },
                ]
              : []),
            { kind: 'note', text: 'Rollback is not undo: cancelling execution never undoes external effects — here none were mediated.' },
          ],
          foot: 'Mock data — no runtime connected.',
        })
      }
    >
      <div className="bt-wo-banner">
        <span className="bt-wo-new">NEW lineage</span>
        <span className="bt-wo-anchor bt-mono">
          {anchor != null ? `anchored at ${anchor.event_id} · seq ${anchor.seq}` : 'authored by the recovery sweep'}
        </span>
      </div>
      {comp != null && (
        <ol className="bt-wo">
          {comp.actions.map((a, i) => (
            <li key={i} className="bt-wo-row">
              <span className="bt-wo-num bt-mono">{i + 1}</span>
              <span className="bt-wo-action bt-mono">{a}</span>
              <StatusWord word={comp.statuses[i] ?? ''} />
            </li>
          ))}
        </ol>
      )}
      <p className="bt-tile-note">separately authorized — never an undo, never history editing</p>
    </Tile>
  )
}

// ── Checkpoints ─────────────────────────────────────────────────────────────

function CheckpointsTile({ run, rec }: { run: Run; rec: RecoveryRecord }) {
  const { openSheet } = useBt()
  return (
    <Tile
      label="Checkpoints"
      span={2}
      onMore={() =>
        openSheet({
          kicker: 'Checkpoints — manifest snapshots',
          title: run.id,
          blocks: [
            {
              kind: 'list',
              title: `${rec.checkpoints.length} checkpoints`,
              items: rec.checkpoints.map((c) => (
                <span key={c.id} className="bt-mono">
                  {c.id} · {fmtTime(c.at)} · {c.files} files · {c.note} · manifest {trunc(c.manifest_hash, 12)}
                </span>
              )),
            },
            { kind: 'note', text: 'Drift is measured against the newest checkpoint manifest — a missing file is named, never blanked.' },
          ],
          foot: 'Mock data — no runtime connected.',
        })
      }
    >
      <ul className="bt-rows">
        {rec.checkpoints.map((c) => (
          <li key={c.id} className="bt-rows-li">
            <span className="bt-rows-main">
              <span className="bt-mono">{c.id}</span> · {c.note}
            </span>
            <span className="bt-rows-dim bt-mono">{c.files} files</span>
          </li>
        ))}
      </ul>
    </Tile>
  )
}

// ── Workspace drift ─────────────────────────────────────────────────────────

function DriftTile({ rec, runId }: { rec: RecoveryRecord; runId: string }) {
  const { openSheet } = useBt()
  return (
    <Tile
      label="Workspace drift"
      span={2}
      onMore={() =>
        openSheet({
          kicker: 'Workspace drift vs checkpoint manifest',
          title: runId,
          blocks: [
            {
              kind: 'list',
              title: `${rec.workspace_drift.length} paths`,
              items: rec.workspace_drift.map((d, i) => <span key={i} className="bt-mono">{d}</span>),
            },
          ],
          foot: 'Mock data — no runtime connected.',
        })
      }
    >
      <ul className="bt-drift">
        {rec.workspace_drift.map((d, i) => (
          <li key={i} className="bt-drift-li">
            {d}
          </li>
        ))}
      </ul>
    </Tile>
  )
}

// ── “The sweep resumed nothing” ─────────────────────────────────────────────

function NothingRerunsTile({ run }: { run: Run }) {
  const rec = run.recovery!
  return (
    <Tile label="Nothing re-runs" span={2} className="bt-tile--blue">
      <p className="bt-principle">A crash must not silently become consent.</p>
      <p className="bt-tile-note">{rec.decision_note}</p>
    </Tile>
  )
}

// ── Parked for a human — run-5b6f30 ────────────────────────────────────────

function ParkedTile({ run, rec }: { run: Run; rec: RecoveryRecord }) {
  const { openSheet } = useBt()
  return (
    <Tile
      label={`Parked — ${run.id}`}
      span={2}
      rows={2}
      className="bt-tile--amber"
      onMore={() =>
        openSheet({
          kicker: 'Unknown outcome — parked for a human',
          title: run.id,
          blocks: [
            {
              kind: 'kv',
              rows: [
                ['Crash state', rec.crash.state],
                ['Signal', rec.crash.signal ?? '—'],
                ['At', fmtTime(rec.crash.at)],
                ['Interruption state', rec.interruption],
                ['Outcome', rec.outcome],
                ['Crash note', rec.crash.note],
              ],
            },
            {
              kind: 'list',
              title: 'Reconciliation',
              items: rec.reconciliation.map((s, i) => <span key={i} className="bt-mono">{i + 1}. {s}</span>),
            },
            {
              kind: 'list',
              title: 'Workspace drift',
              items: rec.workspace_drift.map((d, i) => <span key={i} className="bt-mono">{d}</span>),
            },
            { kind: 'note', text: run.caveat },
          ],
          foot: 'Mock data — no runtime connected.',
        })
      }
    >
      <div className="bt-kvs">
        <Row k="crash" mono>
          {rec.crash.state} · {rec.crash.signal}
        </Row>
        <Row k="effect">{rec.interruption}</Row>
        <Row k="outcome">
          <StatusWord word={rec.outcome} />
        </Row>
      </div>
      <p className="bt-tile-note">
        The staging ledger DB changed after the last checkpoint — whether the
        dry-run mutated state is UNKNOWN.
      </p>
    </Tile>
  )
}

// ── The human decision — three options, mock-decided, aria-live ─────────────

function DecisionTile({ run, rec }: { run: Run; rec: RecoveryRecord }) {
  const { announce } = useBt()
  const [decision, setDecision] = useState<string | null>(null)

  const decide = (action: string) => {
    setDecision(action)
    announce(
      `Decision recorded (mock): ${action} — for ${run.id}. No runtime is connected; nothing will execute.`,
    )
  }

  return (
    <Tile label="Awaiting a human" span={4} rows={2} className="bt-tile--amber">
      <div className="bt-decision">
        <p className="bt-decision-note">{rec.decision_note}</p>
        <div className="bt-decision-drift">
          <span className="bt-k">the fact that matters</span>
          <span className="bt-v bt-mono">{rec.workspace_drift[0]}</span>
        </div>
        <div className="bt-decision-actions" role="group" aria-label={`Decision options for ${run.id}`}>
          {DECISION_ACTIONS.map((a) => (
            <button
              key={a}
              type="button"
              className={`bt-btn${decision === a ? ' bt-btn--solid' : ' bt-btn--quiet'}`}
              aria-pressed={decision === a}
              onClick={() => decide(a)}
            >
              {a}
            </button>
          ))}
        </div>
        <p className="bt-decision-out" role="status" aria-live="polite">
          {decision == null
            ? 'No decision recorded yet. Unknown is not failure — the human decides.'
            : `Decision recorded (mock): ${decision}. No runtime is connected — nothing will execute.`}
        </p>
        <p className="bt-tile-note">
          AWAITING_HUMAN is deliberately not resumable: options come from the
          parked record, {fmtClock(rec.crash.at)}.
        </p>
      </div>
    </Tile>
  )
}

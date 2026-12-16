// ─────────────────────────────────────────────────────────────────────────────
// Area 04 · Service Hatch — the repair console
// Crash report plate, reconciliation as a numbered inset channel, compensation
// as work-order plaques (a NEW lineage — emphasized), checkpoints as sealed
// plugs, the motto plate, and the parked run's three physical decision buttons.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { RecoveryRecord, Run } from '../../data/types'
import { RUNS, getRun } from '../../data/scenario'
import {
  ChapterHead,
  RunPills,
  SectionHead,
  fmtInt,
  fmtTime,
  usePl,
} from './ui'

export function HatchChapter() {
  // The hatch keeps its own selection — the repair console opens on the
  // interrupted run; every run stays reachable through the pills.
  const [hatchRunId, setHatchRunId] = useState('run-c447a1')
  const run: Run = getRun(hatchRunId) ?? RUNS[2]

  return (
    <div className="pl-hatch">
      <ChapterHead
        area="Area 04 · Service Hatch"
        title="Nothing re-runs without a human"
        lead={
          <>
            When a run dies mid-flight the hatch opens: the crash is reported,
            the workspace reconciled against checkpoints, and repair authored as
            compensation — a new lineage, never an undo. The parked run waits
            below for a human hand.
          </>
        }
      />

      <RunPills runId={run.id} onSelect={setHatchRunId} label="Service hatch — run selector" />

      {run.recovery ? <RepairConsole run={run} recovery={run.recovery} /> : <NoRepairPlate run={run} />}

      {/* The parked run's decision is always reachable from the hatch. */}
      <DecisionConsole run={getRun('run-5b6f30') ?? run} />
    </div>
  )
}

// ── No recovery record — an honest flat plate ────────────────────────────────

function NoRepairPlate({ run }: { run: Run }) {
  return (
    <section className="pl-flatplate" aria-labelledby="pl-h-norepair">
      <SectionHead
        id="pl-h-norepair"
        num="A"
        title="No recovery record"
        note="flat plate — this lineage never crashed"
      />
      <p className="pl-empty-title">
        <span className="pl-mono">{run.id}</span> has no recovery record.
      </p>
      <p className="pl-empty-body">
        The lineage reached its terminal state on its own — nothing was
        interrupted, so the sweep never opened this hatch for it.
      </p>
    </section>
  )
}

// ── The per-run repair console ───────────────────────────────────────────────

function RepairConsole({ run, recovery }: { run: Run; recovery: RecoveryRecord }) {
  const { inspectDigest } = usePl()
  const crashed = !!recovery.crash.signal || !!recovery.crash.killed_reason
  return (
    <>
      {/* ── Crash report plate ────────────────────────────────────────── */}
      <section className="pl-plate" aria-labelledby="pl-h-crash">
        <SectionHead
          id="pl-h-crash"
          num="A"
          title="Crash report"
          note="raised plate · what killed the run, in words"
        />
        <div className="pl-statrow">
          <span className="pl-stat">
            <span className="pl-stat-label">crash state</span>
            <span className="pl-stat-value pl-word-coral">{recovery.crash.state}</span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">cause</span>
            <span className="pl-stat-value">
              {recovery.crash.killed_reason ?? recovery.crash.signal ?? '—'}
            </span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">at</span>
            <span className="pl-stat-value">{fmtTime(recovery.crash.at)}</span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">interruption</span>
            <span className="pl-stat-value">{recovery.interruption}</span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">outcome</span>
            <span className="pl-stat-value pl-word-amber">{recovery.outcome}</span>
          </span>
        </div>
        <p className="pl-crash-note">{recovery.crash.note}</p>
        {crashed && (
          <p className="pl-fine">
            The observe child recorded the classification — the runtime never
            grades a crash as success or failure on its own.
          </p>
        )}
      </section>

      {/* ── Workspace drift — inset rows ──────────────────────────────── */}
      <section aria-labelledby="pl-h-drift">
        <SectionHead
          id="pl-h-drift"
          num="B"
          title="Workspace drift"
          note="inset rows · what differed from the checkpoint manifest"
        />
        <ul className="pl-drift">
          {recovery.workspace_drift.map((d) => (
            <li key={d} className="pl-drift-row">
              <span className="pl-drift-mark" aria-hidden="true" />
              <span className="pl-mono">{d}</span>
            </li>
          ))}
        </ul>
      </section>

      {/* ── Reconciliation — a numbered inset channel ─────────────────── */}
      <section aria-labelledby="pl-h-recon">
        <SectionHead
          id="pl-h-recon"
          num="C"
          title="Reconciliation channel"
          note="numbered inset channel · the sweep, step by step"
        />
        <ol className="pl-channel">
          {recovery.reconciliation.map((step, i) => (
            <li key={step} className="pl-channel-step">
              <span className="pl-channel-n">{String(i + 1).padStart(2, '0')}</span>
              <span className="pl-channel-t">{step}</span>
            </li>
          ))}
        </ol>
      </section>

      {/* ── Compensation — work-order plaques, NEW lineage emphasized ─── */}
      {recovery.compensation && (
        <section aria-labelledby="pl-h-comp">
          <SectionHead
            id="pl-h-comp"
            num="D"
            title="Compensation work orders"
            note="raised plaques · a NEW lineage, separately authorized"
          />
          <p className="pl-comp-law">
            Rollback is not undo — each order below is a new, separately
            authorized action, journaled as its own lineage.
          </p>
          <ul className="pl-orders">
            {recovery.compensation.actions.map((action, i) => {
              const status = recovery.compensation!.statuses[i] ?? 'recorded'
              const accent = status.includes('compensated')
                ? 'lav'
                : status === 'failed'
                  ? 'coral'
                  : 'ink'
              return (
                <li key={action} className="pl-order">
                  <span className="pl-order-new">NEW lineage</span>
                  <span className="pl-mono pl-order-action">{action}</span>
                  <span className={`pl-chip pl-chip--${accent}`}>{status}</span>
                </li>
              )
            })}
          </ul>
        </section>
      )}

      {/* ── Checkpoints — sealed plugs ────────────────────────────────── */}
      <section aria-labelledby="pl-h-ckpt">
        <SectionHead
          id="pl-h-ckpt"
          num="E"
          title="Sealed checkpoints"
          note="sealed plugs · press the face to read the manifest digest"
        />
        <ul className="pl-plugs">
          {recovery.checkpoints.map((cp) => (
            <li key={cp.id}>
              <div className="pl-plug">
                <button
                  type="button"
                  className="pl-plug-face"
                  title={`Sealed checkpoint ${cp.id} — ${cp.note}`}
                  aria-label={`Sealed checkpoint ${cp.id} at ${fmtTime(cp.at)} — ${cp.note}. Press to inspect the sealed manifest digest.`}
                  onClick={() =>
                    inspectDigest(
                      cp.manifest_hash,
                      `checkpoint manifest — ${cp.id}`,
                    )
                  }
                >
                  <span className="pl-plug-seal">sealed</span>
                  <span className="pl-mono pl-plug-id">{cp.id}</span>
                </button>
                <div className="pl-plug-meta">
                  <span className="pl-mono">{fmtTime(cp.at)}</span>
                  <span className="pl-mono">{fmtInt(cp.files)} files</span>
                  <span className="pl-plug-note">{cp.note}</span>
                </div>
              </div>
            </li>
          ))}
        </ul>
      </section>

      {/* ── Motto plate ───────────────────────────────────────────────── */}
      <section className="pl-motto" aria-labelledby="pl-h-motto">
        <SectionHead
          id="pl-h-motto"
          num="F"
          title="Motto plate"
          note="engraved — the rule the sweep obeys"
        />
        <p className="pl-motto-line">nothing re-runs without a human</p>
        <p className="pl-motto-quote">“{recovery.decision_note}”</p>
      </section>
    </>
  )
}

// ── The parked run's decision console — physical buttons, mock recording ─────

const OPTIONS = [
  { key: 'inspect', label: 'Inspect workspace' },
  { key: 'discard', label: 'Discard workspace' },
  { key: 'escalate', label: 'Escalate' },
]

function DecisionConsole({ run }: { run: Run }) {
  const { announce } = usePl()
  const [choice, setChoice] = useState<string | null>(null)

  const press = (key: string, label: string) => {
    setChoice(key)
    announce(
      `Mock decision recorded for ${run.id}: ${label} — no runtime is connected, nothing was executed.`,
    )
  }

  return (
    <section className="pl-plate" aria-labelledby="pl-h-decide">
      <SectionHead
        id="pl-h-decide"
        num="G"
        title="Human decision — parked run"
        note="physical buttons · they press, they record, they change nothing"
      />
      <div className="pl-decide-head">
        <p className="pl-decide-id">
          <span className="pl-mono">{run.id}</span> — outcome{' '}
          <strong>UNKNOWN_OUTCOME</strong>, parked for a human. The staging
          ledger DB changed after the last checkpoint; whether the dry-run
          mutated state is unknown.
        </p>
      </div>
      <div className="pl-decide-buttons" role="group" aria-label={`Decision options for ${run.id}`}>
        {OPTIONS.map((o) => {
          const chosen = choice === o.key
          return (
            <button
              key={o.key}
              type="button"
              className={`pl-bigbtn${chosen ? ' is-latched' : ''}`}
              disabled={choice != null && !chosen}
              aria-pressed={chosen}
              onClick={() => press(o.key, o.label)}
            >
              <span className="pl-bigbtn-label">{o.label}</span>
              <span className="pl-bigbtn-hint">
                {chosen ? 'recorded (mock)' : 'press to record (mock)'}
              </span>
            </button>
          )
        })}
      </div>
      <p className="pl-decide-live" aria-live="polite">
        {choice == null
          ? 'No decision recorded yet. This console is a design concept — no runtime is connected.'
          : `Recorded (mock): ${OPTIONS.find((o) => o.key === choice)?.label} — awaiting a runtime that is not connected. Nothing was executed.`}
      </p>
      {choice != null && (
        <button
          type="button"
          className="pl-pill pl-pill--sm"
          onClick={() => {
            setChoice(null)
            announce('Mock decision cleared — the console is armed again.')
          }}
        >
          clear the mock decision
        </button>
      )}
      <p className="pl-fine">
        Unknown is not failure. The human decides: inspect the workspace, or
        discard it — nothing re-runs on its own.
      </p>
    </section>
  )
}

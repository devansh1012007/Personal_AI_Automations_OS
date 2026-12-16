// ─────────────────────────────────────────────────────────────────────────────
// Concept 20 · Area 4 — CONTINUE (recovery)
// The interrupted run as an arcade continue screen: INSERT CHECKPOINT to
// resume (a mock — nothing re-runs without a human), the crash as GAME PAUSED,
// reconciliation as REPAIRING SAVE FILE, compensation as a numbered work order
// on a NEW lineage, and the parked quest's dialogue choices.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState } from 'react'
import { RUNS, getRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  CursorHand,
  HashChip,
  PixelAlert,
  PixelCoin,
  Typewriter,
  fmtTime,
  levelOf,
  questStateOf,
  usePc,
} from './ui'

const RECOVERY_RUNS = RUNS.filter((r) => r.recovery != null)

const PARKED_CHOICES = [
  { id: 'INSPECT', label: 'INSPECT WORKSPACE', note: 'Confirm the staging DB change is benign (dry-run side-effect).' },
  { id: 'DISCARD', label: 'DISCARD WORKSPACE', note: 'Throw the drifted workspace away and start clean.' },
  { id: 'ESCALATE', label: 'ESCALATE', note: 'Hand the decision to a human with more authority.' },
] as const

type Picked = (typeof PARKED_CHOICES)[number]['id'] | null

function ContinuePlate({ run }: { run: Run }) {
  const rec = run.recovery
  if (!rec) return null
  const isParked = run.status === 'unknown'
  return (
    <div className="pc-continueplate">
      <p className="pc-continuetitle">
        {isParked ? (
          <>NO CONTINUE — PARKED FOR A HUMAN</>
        ) : (
          <>
            INSERT CHECKPOINT <span className="pc-blinker">c447a1-03</span> TO RESUME
          </>
        )}
      </p>
      <p className="pc-continuesub">
        {isParked
          ? 'AWAITING_HUMAN is deliberately not resumable — a crash must not silently become consent.'
          : 'The continue screen is a mock: resuming is a human decision, recorded locally in this concept only.'}
      </p>
      {isParked && (
        <p className="pc-plate pc-plate--glitched" style={{ marginTop: 16 }}>
          UNKNOWN_OUTCOME — not failure, parked for a human
        </p>
      )}
    </div>
  )
}

export function ContinueChapter({
  runId,
  onSelectRun,
}: {
  runId: string
  onSelectRun: (id: string) => void
}) {
  const { announce, flash } = usePc()
  const hasRecovery = (id: string) => RECOVERY_RUNS.some((r) => r.id === id)
  const effectiveId = hasRecovery(runId) ? runId : RECOVERY_RUNS[0].id
  const run = getRun(effectiveId) ?? RECOVERY_RUNS[0]
  const rec = run.recovery
  const [picked, setPicked] = useState<Picked>(null)

  useEffect(() => {
    setPicked(null)
  }, [run.id])

  if (!rec) return null

  const insertCheckpoint = (id: string) => {
    flash()
    announce(
      `MOCK: checkpoint ${id} inserted for ${run.id}. Nothing re-runs without a human — recorded locally in this concept only.`,
    )
  }

  const decide = (choice: (typeof PARKED_CHOICES)[number]) => {
    setPicked(choice.id)
    flash()
    announce(
      `Decision recorded: ${choice.label} — recorded locally in this concept only. Nothing re-runs without a human.`,
    )
  }

  return (
    <section className="pc-chapter" aria-label="Continue — recovery">
      <header className="pc-chapterhead">
        <p className="pc-kicker">
          <b>AREA 04</b> · RECOVERY — THE CONTINUE SCREEN
        </p>
        <h1 className="pc-h1">CONTINUE</h1>
      </header>

      <div className="pc-searchrow" role="group" aria-label="Recovery stories — choose a run">
        {RECOVERY_RUNS.map((r) => (
          <button
            key={r.id}
            type="button"
            className="pc-chip"
            aria-pressed={r.id === run.id}
            onClick={() => onSelectRun(r.id)}
            title={`${r.id} — ${r.label}`}
          >
            {levelOf(r.id)} {r.id}
          </button>
        ))}
        <span className="pc-kicker" style={{ marginLeft: 'auto' }}>
          QUEST STATE: {questStateOf(run) === 'glitched' ? 'GLITCHED' : 'PAUSED'}
        </span>
      </div>

      <ContinuePlate run={run} />

      {/* Coin slots — the checkpoints */}
      <div className="pc-panel">
        <div className="pc-panel-head">
          <h2 className="pc-h2">CHECKPOINT SLOTS</h2>
          <p className="pc-kicker">{rec.checkpoints.length} SAVES ON FILE</p>
        </div>
        <div className="pc-coins">
          {rec.checkpoints.map((c) => (
            <button key={c.id} type="button" className="pc-coin" onClick={() => insertCheckpoint(c.id)}>
              <span style={{ color: 'var(--pc-gold)', display: 'inline-flex', flex: 'none' }}>
                <PixelCoin size={20} />
              </span>
              <span style={{ minWidth: 0 }}>
                <p className="pc-coin-id">{c.id}</p>
                <p className="pc-coin-note">
                  {c.note} · {c.files} files · {fmtTime(c.at)}
                </p>
                <p className="pc-coin-note" style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                  manifest <HashChip hash={c.manifest_hash} label={`${c.id} manifest hash`} />
                </p>
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="pc-grid2">
        {/* GAME PAUSED — the crash story */}
        <div className="pc-dlg">
          <p className="pc-dlg-title">▸ GAME PAUSED</p>
          <Typewriter key={run.id} text={rec.crash.note} />
          <ul className="pc-tests" style={{ marginTop: 16 }}>
            <li className="pc-test">
              <p className="pc-test-name">crash state</p>
              <span className="pc-plate pc-plate--refused">{rec.crash.state}</span>
              {rec.crash.killed_reason && (
                <span className="pc-data pc-faint-t">killed: {rec.crash.killed_reason}</span>
              )}
              {rec.crash.signal && (
                <span className="pc-data pc-faint-t">signal: {rec.crash.signal}</span>
              )}
            </li>
            <li className="pc-test">
              <p className="pc-test-name">did the effect land?</p>
              <span className="pc-plate pc-plate--glitched">interruption: {rec.interruption}</span>
            </li>
            <li className="pc-test">
              <p className="pc-test-name">crashed at</p>
              <span className="pc-data pc-faint-t">{fmtTime(rec.crash.at)}</span>
            </li>
          </ul>
          <h3 className="pc-h3" style={{ marginTop: 16 }}>
            SIGNALS — WORKSPACE DRIFT
          </h3>
          <ul className="pc-gaps">
            {rec.workspace_drift.map((d) => (
              <li key={d} className="pc-gap pc-gap--signal">
                {d}
              </li>
            ))}
          </ul>
        </div>

        {/* REPAIRING SAVE FILE — reconciliation */}
        <div className="pc-panel pc-panel--fill">
          <div className="pc-panel-head">
            <h2 className="pc-h2">REPAIRING SAVE FILE…</h2>
            <p className="pc-kicker">RECONCILIATION</p>
          </div>
          <ol className="pc-steps">
            {rec.reconciliation.map((step, i) => (
              <li key={i} className="pc-step">
                <p className="pc-data pc-dim-t" style={{ margin: 0 }}>
                  {step}
                </p>
              </li>
            ))}
          </ol>
          <p className="pc-data pc-faint-t" style={{ marginTop: 16 }}>
            Outcome: <span className="pc-gold-t">{rec.outcome}</span>. {rec.decision_note}
          </p>
        </div>
      </div>

      {/* Work order — compensation as a NEW lineage */}
      {rec.compensation && (
        <div className="pc-panel">
          <div className="pc-panel-head">
            <h2 className="pc-h2">WORK ORDER — COMPENSATION</h2>
            <p className="pc-kicker">A NEW QUEST, NOT AN UNDO</p>
          </div>
          <ol className="pc-workorder">
            {rec.compensation.actions.map((a, i) => (
              <li key={i} className="pc-wo">
                <span className="pc-wo-n" aria-hidden="true" />
                <div>
                  <p className="pc-wo-action">{a}</p>
                  <div className="pc-runmeta">
                    <span className="pc-plate pc-plate--cleared">
                      {rec.compensation?.statuses[i]}
                    </span>
                    <span className="pc-plate pc-plate--paused">NEW LINEAGE</span>
                  </div>
                </div>
              </li>
            ))}
          </ol>
          <p className="pc-data pc-dim-t" style={{ marginTop: 16 }}>
            Compensation is a new, separately authorized action — never an undo, never
            history editing. {run.caveat}
          </p>
        </div>
      )}

      {/* The parked quest — dialogue choices */}
      <div className="pc-dlg" id="pc-parked">
        <p className="pc-dlg-title">▸ PARKED QUEST — run-5b6f30</p>
        <p className="pc-body pc-dim-t">
          The staging ledger database changed after the last checkpoint, and the
          migration dry-run was SIGKILLed mid-run. Awaiting human attestation:
        </p>
        <div className="pc-choices" role="group" aria-label="Parked quest decisions for run-5b6f30">
          {PARKED_CHOICES.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`pc-choice${picked === c.id ? ' pc-choice--picked' : ''}`}
              onClick={() => decide(c)}
            >
              <span className="pc-choice-hand" aria-hidden="true">
                <CursorHand size={12} />
              </span>
              {c.label}
            </button>
          ))}
        </div>
        <p className="pc-data pc-faint-t" style={{ marginTop: 16 }}>
          {PARKED_CHOICES.map((c) => `${c.label}: ${c.note}`).join(' ')}
        </p>
        {picked && (
          <p className="pc-plate pc-plate--cleared" style={{ marginTop: 8 }}>
            RECORDED: {PARKED_CHOICES.find((c) => c.id === picked)?.label} — locally in
            this concept only
          </p>
        )}
        <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
          <span style={{ display: 'inline-flex', verticalAlign: '-2px', color: 'var(--pc-amber)' }}>
            <PixelAlert size={12} />
          </span>{' '}
          Mock decision surface — nothing is sent anywhere; no runtime is connected.
        </p>
      </div>

      <div className="pc-motto">
        <p className="pc-motto-text">NOTHING RE-RUNS WITHOUT A HUMAN</p>
      </div>
    </section>
  )
}

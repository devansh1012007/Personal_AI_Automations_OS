// ─────────────────────────────────────────────────────────────────────────────
// Concept 14 · Corrections — the recovery page
// Area 4 of 5 (Recovery): the interrupted run told in full — the crash, the
// reconciliation, the compensation authored as a NEW lineage (the repair
// ledger), the checkpoints as edition points, and the standing notice that
// nothing re-runs without a human. The editor's reply coupons decide.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import { RUNS } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  HashButton,
  RecordCard,
  SeeRecord,
  fmtClock,
  useBs,
} from './ui'

const interruptedRun = RUNS.find((r) => r.scenario === 'interrupted') as Run
const unknownRun = RUNS.find((r) => r.scenario === 'unknown') as Run

// ── Reply coupon — a printed decision, stamped locally ──────────────────────

function Coupon({
  word,
  chosen,
  n,
  onDecide,
}: {
  word: string
  chosen: boolean
  n: number
  onDecide: () => void
}) {
  return (
    <button
      type="button"
      className={`bs-coupon${chosen ? ' is-stamped' : ''}`}
      onClick={onDecide}
      aria-label={`${word} — record a mock decision locally in this concept only`}
    >
      <span className="bs-coupon-cut">
        <span key={n} className="bs-coupon-ring">
          <span className="bs-coupon-word">{word}</span>
          <span className="bs-coupon-sub">
            {chosen ? 'Recorded — local only' : 'clip & reply'}
          </span>
        </span>
      </span>
    </button>
  )
}

export function CorrectionsSection() {
  const { announce } = useBs()
  const [decision, setDecision] = useState<{ word: string; n: number } | null>(null)
  const rec = interruptedRun.recovery
  if (!rec) return null
  const unk = unknownRun.recovery

  const decide = (word: string) => {
    setDecision((prev) => ({ word, n: (prev?.n ?? 0) + 1 }))
    announce(`${word} — recorded locally in this concept only`)
  }

  const COUPONS: { word: string }[] = [
    { word: 'Inspect workspace' },
    { word: 'Discard workspace' },
    { word: 'Escalate' },
  ]

  return (
    <div className="bs-sheet">
      <header className="bs-sechead">
        <p className="bs-runhead">
          <span className="bs-runhead-l">The Ledger Gazette</span>
          <span className="bs-runhead-c">Corrections</span>
          <span className="bs-runhead-r">Page 4 · Seeded Edition</span>
        </p>
        <h1 className="bs-h1">Corrections</h1>
        <p className="bs-sechead-deck">
          The recovery page. When a run stops, the record does not: the crash, the
          reconciliation, the compensation authored as a new lineage, and the standing
          notice the paper will never retract.
        </p>
      </header>

      <article className="bs-story" aria-labelledby="bs-cor-h">
        <div className="bs-story-grid">
          <div>
            <p className="bs-kicker">
              The recovery page · <span className="bs-kicker-id">{interruptedRun.id}</span>
            </p>
            <h2 id="bs-cor-h" className="bs-hl2">
              The Night the Power Dipped
            </h2>
            <p className="bs-deck">
              A memory cap, not a blackout — the sandbox child was killed mid-write at
              08:06:41, and the boot sweep filed every receipt.
            </p>
            <p className="bs-byline">
              By <strong>The Recovery Desk</strong> — the boot sweep, not a model
            </p>

            <div className="bs-body bs-cols-2">
              <p className="bs-dropcap">
                <span className="bs-dateline">Ledger-Service, Dec. 12 —</span> the task
                was quiet work: regenerate the docs site with the new pipeline
                reference, under mandate {interruptedRun.mandate.id}, cleared by policy
                at risk {interruptedRun.policy[0].risk_score}. The first write completed
                cleanly — docs/pipelines.md, two sections, digests recorded. The second
                write, to docs/reference/runtime.md, never finished.
              </p>
              <p>
                At 08:06:41 the sandbox child peaked past its 512 MB memory cap and the
                watchdog killed it. “{rec.crash.note}” The observe child recorded the
                classification — {rec.crash.state}, reason {rec.crash.killed_reason} —
                and the journal holds the proposal and the pre-digest of the
                interrupted write, but no completion row. The interruption state is
                unknown, and the paper prints it as unknown.
              </p>
              <p>
                The boot recovery sweep began at 08:20:02 and worked like an editor
                checking copy against the plate: it replayed the lineage, compared the
                workspace against the checkpoint manifest, and found one partial file
                and one unexpected path. Nothing was resumed; nothing was guessed.
              </p>
              <p>
                The one test row from the night is printed without embarrassment:{' '}
                {interruptedRun.tests[0].name} — killed at 71 per cent,{' '}
                {interruptedRun.tests[0].note?.toLowerCase()}.
              </p>
            </div>

            {/* ── The repair ledger ─────────────────────────────────────── */}
            <section className="bs-repair" aria-labelledby="bs-repair-h">
              <h3 id="bs-repair-h" className="bs-sub-h">
                The Repair Ledger
              </h3>
              <p className="bs-sec-note">
                Compensation is a new, separately authorized action — never an undo,
                never history editing. Each entry below was authored as a new lineage;
                the lineage id sits outside this seeded record.
              </p>
              <ol className="bs-repair-list">
                {rec.compensation?.actions.map((action, i) => {
                  const target =
                    action.startsWith('restore') ? 'docs/reference/runtime.md' : '.tmp-render-cache/'
                  return (
                    <li key={action}>
                      <span className="bs-repair-n">{i + 1}</span>
                      <div>
                        <p className="bs-repair-action">{action}</p>
                        <p className="bs-repair-meta">
                          target: {target} · status:{' '}
                          <strong>{rec.compensation?.statuses[i]}</strong> · authorized
                          as a new lineage (separately from {interruptedRun.id})
                        </p>
                      </div>
                    </li>
                  )
                })}
              </ol>
              <p className="bs-sec-note">
                Cancelling execution never undoes external effects — here, none were
                mediated. Irreversible effects are reported, not “fixed”.
              </p>
            </section>

            {/* ── Edition points (checkpoints) ─────────────────────────── */}
            <section className="bs-repair" aria-labelledby="bs-ckpt-h">
              <h3 id="bs-ckpt-h" className="bs-sub-h">
                Edition Points — the checkpoints
              </h3>
              <ul className="bs-ckpt-list">
                {rec.checkpoints.map((c) => (
                  <li key={c.id}>
                    <span className="bs-ckpt-id">{c.id}</span>
                    <span className="bs-ckpt-at">{fmtClock(c.at)}</span>
                    <span className="bs-ckpt-note">
                      {c.note} · {c.files} files · manifest{' '}
                      <HashButton hash={c.manifest_hash} label={`${c.id} manifest hash`} />
                    </span>
                  </li>
                ))}
              </ul>
              <p className="bs-sec-note">
                The sweep reconciled against ckpt-3, the last complete edition:
                workspace drift — {rec.workspace_drift.join(' · ')}.
              </p>
            </section>

            {/* ── The standing notice ──────────────────────────────────── */}
            <blockquote className="bs-standing">
              <p className="bs-standing-line">Nothing re-runs without a human.</p>
              <p className="bs-standing-note">“{rec.decision_note}”</p>
            </blockquote>

            <p className="bs-body-note">
              <em>
                Editor's caveat — {interruptedRun.caveat}
              </em>
            </p>
            <SeeRecord run={interruptedRun} />
          </div>
          <RecordCard run={interruptedRun} />
        </div>
      </article>

      {/* ── The editor's desk — reply coupons ───────────────────────────── */}
      <section className="bs-decide" aria-labelledby="bs-decide-h">
        <h2 id="bs-decide-h" className="bs-sec-h">
          The Editor's Desk — Reply Coupons
        </h2>
        <p className="bs-sec-note">
          One lineage remains parked: {unknownRun.id}, outcome{' '}
          <strong>{unk?.outcome}</strong> — unknown is not failure. The desk's note,
          verbatim: “{unk?.decision_note}”
        </p>
        {unk && (
          <div className="bs-plate-typo bs-plate-typo--doc bs-decide-evidence">
            <p>workspace drift, as the editor will see it:</p>
            {unk.workspace_drift.map((d) => (
              <p key={d}>— {d}</p>
            ))}
            <p>
              checkpoint {unk.checkpoints[0].id} · {fmtClock(unk.checkpoints[0].at)} ·{' '}
              {unk.checkpoints[0].files} files · note: {unk.checkpoints[0].note}
            </p>
            <p>
              reconciliation: {unk.reconciliation[0].toLowerCase()} ·{' '}
              {unk.reconciliation[2].toLowerCase()}
            </p>
          </div>
        )}
        <div className="bs-coupons" role="group" aria-label="Reply coupons — mock decisions">
          {COUPONS.map((c) => (
            <Coupon
              key={c.word}
              word={c.word}
              chosen={decision?.word === c.word}
              n={decision?.word === c.word ? decision.n : 0}
              onDecide={() => decide(c.word)}
            />
          ))}
        </div>
        <p className="bs-decision-live" role="status">
          {decision
            ? `${decision.word}: recorded locally in this concept only.`
            : 'No decision recorded yet — the coupons are mock.'}
        </p>
        <p className="bs-decision-note">
          These coupons stamp a mock decision inside this design concept only — no
          PAA runtime, ledger or workspace is connected, and nothing here inspects,
          discards or escalates anything.
        </p>
      </section>
    </div>
  )
}

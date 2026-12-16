// ─────────────────────────────────────────────────────────────────────────────
// Concept 12 · Ambient Agent — THE BENCH (recovery)
//
// The interrupted run laid out as a repair job: crash state, reconciliation
// steps, compensation as a numbered work order (a new lineage, never an
// undo), checkpoints — and the parked job beside it, awaiting a human
// decision. Nothing re-runs without a human.
// ─────────────────────────────────────────────────────────────────────────────

import { RUNS } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  Field,
  Fields,
  HashBtn,
  NOW_ISO,
  RoomHead,
  fmtClock,
  fmtStamp,
  statusWord,
  useAm,
} from './ui'

export type BenchChoice = 'inspect' | 'discard' | 'escalate'

const CHOICE_LABEL: Record<BenchChoice, string> = {
  inspect: 'Inspect workspace',
  discard: 'Discard workspace',
  escalate: 'Escalate',
}

// ── Parse a compensation action into its work-order fields ──────────────────

function parseAction(action: string): { verb: string; target: string; rest: string } {
  const m = action.match(/^(\S+)\s+(\S+)\s*(.*)$/)
  return m ? { verb: m[1], target: m[2], rest: m[3] } : { verb: action, target: '', rest: '' }
}

// ── Job 1 — the completed repair ────────────────────────────────────────────

function JobRepaired({ run }: { run: Run }) {
  const rec = run.recovery!
  return (
    <article className="am-job" aria-label={`Repair job — ${run.id}`}>
      <p className="am-kicker">
        completed job · <span className="am-mono">{run.id}</span>
      </p>
      <h2 className="am-job-title">{run.label}</h2>
      <p className="am-job-words">
        <span className="am-word">{statusWord(run)}</span>
        <span className="am-word-sep">·</span>
        <span className="am-word">outcome {rec.outcome}</span>
      </p>
      <p className="am-job-summary">{run.summary}</p>

      <section className="am-benchsec">
        <h3 className="am-sec-title">crash state</h3>
        <Fields>
          <Field k="state">
            <span className="am-mono">{rec.crash.state}</span>
            {rec.crash.killed_reason ? ` — ${rec.crash.killed_reason}` : ''}
            {rec.crash.signal ? ` · ${rec.crash.signal}` : ''}
          </Field>
          <Field k="at">{fmtStamp(rec.crash.at)}</Field>
          <Field k="in-flight effect">{rec.interruption} — applied, not applied, or unknown; here unknown</Field>
        </Fields>
        <p className="am-benchnote">{rec.crash.note}</p>
      </section>

      <section className="am-benchsec">
        <h3 className="am-sec-title">reconciliation — what the sweep did</h3>
        <ol className="am-recon">
          {rec.reconciliation.map((step, i) => (
            <li key={i} className="am-recon-step">
              <span className="am-recon-n am-mono">{i + 1}</span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
      </section>

      <section className="am-benchsec">
        <h3 className="am-sec-title">
          work order — compensation
          <span className="am-sec-sub">a new lineage, separately authorized · never an undo</span>
        </h3>
        <ol className="am-wo-list">
          {rec.compensation?.actions.map((action, i) => {
            const p = parseAction(action)
            const status = rec.compensation?.statuses[i] ?? '—'
            return (
              <li key={i} className="am-wo">
                <span className="am-wo-n am-mono">{i + 1}</span>
                <div className="am-wo-body">
                  <p className="am-wo-action">
                    <span className="am-wo-verb">{p.verb}</span>{' '}
                    <span className="am-mono">{p.target}</span>{' '}
                    {p.rest && <span className="am-wo-rest">{p.rest}</span>}
                  </p>
                  <dl className="am-wo-meta">
                    <div>
                      <dt>lineage</dt>
                      <dd>new — id not recorded in this seeded view</dd>
                    </div>
                    <div>
                      <dt>status</dt>
                      <dd>{status}</dd>
                    </div>
                  </dl>
                </div>
              </li>
            )
          })}
        </ol>
        <p className="am-benchnote">
          Cancelling execution does not undo external effects. Compensation is
          authored, authorized, and journaled as its own work.
        </p>
      </section>

      <section className="am-benchsec">
        <h3 className="am-sec-title">checkpoints</h3>
        <ul className="am-ckpts">
          {rec.checkpoints.map((c) => (
            <li key={c.id} className="am-ckpt">
              <span className="am-mono am-ckpt-id">{c.id}</span>
              <span className="am-mono am-ckpt-at">{fmtClock(c.at)}</span>
              <span>
                {c.files} files · {c.note}
              </span>
              <span className="am-ckpt-hash">
                manifest <HashBtn hash={c.manifest_hash} label={`checkpoint manifest — ${c.id}`} chars={8} />
              </span>
            </li>
          ))}
        </ul>
      </section>

      <p className="am-job-motto">{rec.decision_note}</p>
    </article>
  )
}

// ── Job 2 — the parked job, awaiting a human ────────────────────────────────

function JobParked({
  run,
  decision,
  onDecide,
  onClear,
}: {
  run: Run
  decision: { choice: BenchChoice; at: string } | null
  onDecide: (choice: BenchChoice) => void
  onClear: () => void
}) {
  const sys = useAm()
  const rec = run.recovery!

  const decide = (choice: BenchChoice) => {
    onDecide(choice)
    sys.announce(
      `Decision recorded (mock): ${CHOICE_LABEL[choice]} — for ${run.id}. No runtime is connected; nothing was executed.`,
    )
  }

  return (
    <article className="am-job am-job--parked" aria-label={`Parked job — ${run.id}`}>
      <p className="am-kicker am-kicker--await">
        awaiting your decision · <span className="am-mono">{run.id}</span>
      </p>
      <h2 className="am-job-title">{run.label}</h2>
      <p className="am-job-words">
        <span className="am-word am-word--await">{statusWord(run)}</span>
        <span className="am-word-sep">·</span>
        <span className="am-word">outcome {rec.outcome}</span>
      </p>
      <p className="am-job-summary">{run.summary}</p>

      <section className="am-benchsec">
        <h3 className="am-sec-title">crash state</h3>
        <Fields>
          <Field k="state">
            <span className="am-mono">{rec.crash.state}</span>
            {rec.crash.signal ? ` · ${rec.crash.signal}` : ''}
          </Field>
          <Field k="at">{fmtStamp(rec.crash.at)}</Field>
          <Field k="in-flight effect">{rec.interruption}</Field>
        </Fields>
        <p className="am-benchnote">{rec.crash.note}</p>
      </section>

      <section className="am-benchsec">
        <h3 className="am-sec-title">workspace drift — what changed after the last checkpoint</h3>
        <ul className="am-drift">
          {rec.workspace_drift.map((d, i) => (
            <li key={i} className="am-drift-item">
              <span className="am-mono">{d.split(' — ')[0]}</span>
              {d.includes(' — ') ? ` — ${d.split(' — ').slice(1).join(' — ')}` : ''}
            </li>
          ))}
        </ul>
        <p className="am-benchnote">
          Replayed {run.events.length} events — the projection reached{' '}
          {run.phases[run.phases.length - 1].phase}. It is deliberately not
          resumable: a crash must not silently become consent.
        </p>
      </section>

      <section className="am-benchsec">
        <h3 className="am-sec-title">your decision</h3>
        <p className="am-decision-note">{rec.decision_note}</p>
        {decision == null ? (
          <div className="am-decide" role="group" aria-label="Decide the parked run">
            {(Object.keys(CHOICE_LABEL) as BenchChoice[]).map((key) => (
              <button
                key={key}
                type="button"
                className="am-decide-btn"
                onClick={() => decide(key)}
              >
                {CHOICE_LABEL[key]}
              </button>
            ))}
          </div>
        ) : (
          <p className="am-decision-made" role="status">
            Decision recorded (mock): <strong>{CHOICE_LABEL[decision.choice]}</strong> — at{' '}
            {fmtClock(decision.at)} on the paused clock. This is a local,
            clearly-mock decision: no runtime is connected, nothing was
            executed, the ledger is untouched.{' '}
            <button type="button" className="am-quietbtn" onClick={onClear}>
              clear decision
            </button>
          </p>
        )}
      </section>
    </article>
  )
}

// ── THE BENCH ───────────────────────────────────────────────────────────────

export function RoomBench({
  decision,
  onDecide,
  onClear,
}: {
  decision: { choice: BenchChoice; at: string } | null
  onDecide: (choice: BenchChoice) => void
  onClear: () => void
}) {
  const interrupted = RUNS.find((r) => r.scenario === 'interrupted')!
  const parked = RUNS.find((r) => r.scenario === 'unknown')!

  return (
    <div className="am-benchroom">
      <RoomHead
        kicker="the bench · recovery"
        title="The interrupted job, laid out for repair"
        lead="Two jobs on the bench: one reconciled and rolled back by compensation, one parked for a human. The motto on the wall above it reads —"
      />
      <p className="am-bench-motto" aria-label="Nothing re-runs without a human">
        nothing re-runs without a human
      </p>

      <div className="am-benchboard">
        <JobRepaired run={interrupted} />
        <div className="am-bench-split" aria-hidden="true" />
        <JobParked run={parked} decision={decision} onDecide={onDecide} onClear={onClear} />
      </div>

      <p className="am-bench-foot">
        Rollback is not undo. AWAITING_HUMAN tasks are never auto-resumed, and
        the recovery sweep resumed nothing — it reconciled, compensated, and
        stopped. Paused clock at {fmtClock(NOW_ISO)} · seeded scenario · mock
        data, no runtime connected.
      </p>
    </div>
  )
}

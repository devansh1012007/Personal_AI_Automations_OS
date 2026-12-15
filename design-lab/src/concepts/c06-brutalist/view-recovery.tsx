// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 · RECOVERY — THE CRASH AND THE UNKNOWN
//
// run-c447a1 as THE CRASH: an oversized RESOURCE_KILLED amber block, drift as
// hazard blocks, the checkpoints table, reconciliation as numbered steps,
// compensation blocks with COMPENSATED stamps.
// run-5b6f30 as THE UNKNOWN: a giant pink block (its OWN state — never the red
// of denials), the UNKNOWN ≠ FAILURE sticker, and three BIG decision buttons
// that record mock decisions into a visible log.
// ─────────────────────────────────────────────────────────────────────────────

import { getRun } from '../../data/scenario'
import { fmtDate, fmtNum, fmtTime } from './derive'
import { Fact, Live, SectionTitle, Stamp, Sticker, TableScroll, Tag, cx } from './ui'
import type { DecisionEntry } from './types'

const DECIDE_ACTIONS: { key: string; label: string; tone: 'cobalt' | 'red' | 'black'; outline?: boolean }[] = [
  { key: 'INSPECT WORKSPACE', label: 'INSPECT WORKSPACE', tone: 'cobalt' },
  { key: 'DISCARD WORKSPACE', label: 'DISCARD WORKSPACE', tone: 'red' },
  { key: 'ESCALATE', label: 'ESCALATE', tone: 'black', outline: true },
]

// ── THE CRASH ────────────────────────────────────────────────────────────────

function TheCrash() {
  const run = getRun('run-c447a1')!
  const rec = run.recovery!
  return (
    <>
      <section className="nb-s12 nb-crashhead nb-b-amber" aria-labelledby="nb-crash-h">
        <div className="nb-crashhead__main">
          <p className="nb-crashhead__kicker">THE CRASH — {run.id} · {run.label}</p>
          <h2 className="nb-crashhead__word" id="nb-crash-h">RESOURCE_KILLED</h2>
          <p className="nb-crashhead__sub">
            The sandbox child peaked past the {fmtNum(run.sandbox.memory_mb)} MB cap and was
            killed by the watchdog. The observe child recorded the classification.
          </p>
          <p className="nb-crashhead__note">{rec.crash.note}</p>
        </div>
        <div className="nb-crashhead__side">
          <Stamp word={rec.outcome} tone="black" size="lg" />
          <div className="nb-crashhead__sidefacts">
            <Fact k="KILLED REASON" v={rec.crash.killed_reason?.toUpperCase() ?? '—'} />
            <Fact k="AT" v={`${fmtDate(rec.crash.at)} ${fmtTime(rec.crash.at)}`} mono />
            <Fact k="INTERRUPTION" v={rec.interruption.toUpperCase()} />
          </div>
          <Tag tone="pink" title="Unknown — its own state, never the red of failure">
            INTERRUPTION: UNKNOWN
          </Tag>
          <p className="nb-crashhead__decision">{rec.decision_note}</p>
        </div>
      </section>

      <section className="nb-s12">
        <SectionTitle n="01" note="Workspace drift vs the checkpoint manifest — hazards you can see, not silent repairs.">
          DRIFT — HAZARD BLOCKS ({rec.workspace_drift.length})
        </SectionTitle>
        <div className="nb-driftgrid">
          {rec.workspace_drift.map((d, i) => (
            <div key={i} className={cx('nb-driftblock', 'nb-o-pink', i % 2 === 1 && 'nb-off-1')}>
              <Sticker tone="pink">DRIFT</Sticker>
              <p className="nb-driftblock__text">{d}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="nb-s12">
        <SectionTitle n="02" note="The manifest the sweep reconciled against.">
          CHECKPOINTS ({rec.checkpoints.length})
        </SectionTitle>
        <TableScroll label="Checkpoints table">
          <table className="nb-table">
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">AT</th>
                <th scope="col">FILES</th>
                <th scope="col">MANIFEST</th>
                <th scope="col">NOTE</th>
              </tr>
            </thead>
            <tbody>
              {rec.checkpoints.map((c) => (
                <tr key={c.id}>
                  <td className="nb-td-mono">{c.id}</td>
                  <td className="nb-td-mono nb-td-nowrap">{fmtDate(c.at)} {fmtTime(c.at)}</td>
                  <td className="nb-td-mono">{c.files}</td>
                  <td className="nb-td-mono">{c.manifest_hash.slice(0, 12)}…</td>
                  <td>{c.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      </section>

      <section className="nb-s12">
        <SectionTitle n="03" note="Replay is total: the projection is rebuilt from the ledger, never patched.">
          RECONCILIATION — {rec.reconciliation.length} STEPS
        </SectionTitle>
        <ol className="nb-steps">
          {rec.reconciliation.map((step, i) => {
            const terminal = i === rec.reconciliation.length - 1
            return (
              <li key={i} className={cx('nb-step', terminal && 'nb-step--terminal', terminal && 'nb-b-black')}>
                <span className="nb-step__n" aria-hidden="true">{String(i + 1).padStart(2, '0')}</span>
                <span className="nb-step__text">{step}</span>
              </li>
            )
          })}
        </ol>
      </section>

      {rec.compensation && (
        <section className="nb-s12">
          <SectionTitle n="04" note="Compensation is a new, separately authorized action — never an undo, never history editing.">
            COMPENSATION ({rec.compensation.actions.length})
          </SectionTitle>
          <div className="nb-compgrid">
            {rec.compensation.actions.map((action, i) => (
              <div key={i} className="nb-compblock">
                <div className="nb-compblock__head">
                  <Sticker tone="acid" rot={-3}>{rec.compensation!.statuses[i].toUpperCase()}</Sticker>
                  <code className="nb-compblock__new">NEW LINEAGE · SEPARATELY AUTHORIZED</code>
                </div>
                <code className="nb-compblock__action">{action}</code>
                <p className="nb-compblock__note">
                  Cancelling execution never undoes external effects — here none were mediated.
                </p>
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  )
}

// ── THE UNKNOWN ──────────────────────────────────────────────────────────────

function TheUnknown({
  decided, log, onDecide,
}: {
  decided: Record<string, boolean>
  log: DecisionEntry[]
  onDecide: (key: string) => void
}) {
  const run = getRun('run-5b6f30')!
  const rec = run.recovery!
  return (
    <>
      <section className="nb-s12 nb-unknownhead nb-b-pink" aria-labelledby="nb-unknown-h">
        <div className="nb-unknownhead__main">
          <p className="nb-unknownhead__kicker">THE UNKNOWN — {run.id} · {run.label}</p>
          <h2 className="nb-unknownhead__word" id="nb-unknown-h">UNKNOWN</h2>
          <div className="nb-unknownhead__stickerrow">
            <Sticker tone="black" rot={-2}>UNKNOWN ≠ FAILURE</Sticker>
            <span className="nb-unknownhead__stickernote">
              Pink is its own state — never the red of denials or fails.
            </span>
          </div>
          <p className="nb-unknownhead__body">{run.summary}</p>
        </div>
        <div className="nb-unknownhead__side">
          <div className="nb-unknownhead__crash nb-b-amber">
            <p className="nb-unknownhead__crashword">SIGNALLED — SIGKILL</p>
            <p className="nb-unknownhead__crashnote">{rec.crash.note}</p>
            <p className="nb-unknownhead__crashat nb-mono">{fmtDate(rec.crash.at)} {fmtTime(rec.crash.at)}</p>
          </div>
          <div className="nb-unknownhead__drift">
            <p className="nb-unknownhead__drifthead">DRIFT ({rec.workspace_drift.length})</p>
            <ul>
              {rec.workspace_drift.map((d, i) => (
                <li key={i} className="nb-o-pink">{d}</li>
              ))}
            </ul>
          </div>
          <Tag tone="pink">{rec.outcome}</Tag>
        </div>
      </section>

      <section className="nb-s12">
        <SectionTitle n="05" note="The sweep resumed nothing. AWAITING_HUMAN tasks are never auto-resumed — a crash must not silently become consent.">
          THE DECISION NOTE
        </SectionTitle>
        <div className="nb-decisionnote nb-b-black">
          <p className="nb-decisionnote__text">{rec.decision_note}</p>
          <p className="nb-decisionnote__sub">
            The human decides: inspect the workspace, discard it, or escalate. Nothing re-runs.
            Unknown is recorded as unknown — never silently graded.
          </p>
        </div>
      </section>

      <section className="nb-s12">
        <SectionTitle n="06" note="Each button records a mock decision into the log below. In the real runtime these are human-only actions.">
          THE DECISION — YOURS, NOT THE RUNTIME'S
        </SectionTitle>
        <div className="nb-decide">
          {DECIDE_ACTIONS.map((a) => (
            decided[a.key] ? (
              <div
                key={a.key}
                className={cx('nb-decide__done', 'nb-b-acid', 'nb-reveal')}
                style={{ '--nb-rot': '0deg' } as React.CSSProperties}
              >
                <strong>DECIDED (MOCK)</strong>
                <span>{a.label}</span>
              </div>
            ) : (
              <button
                key={a.key}
                type="button"
                className={cx('nb-btn', a.outline ? `nb-btn--outline nb-o-${a.tone}` : `nb-btn--fill nb-b-${a.tone}`)}
                onClick={() => onDecide(a.key)}
              >
                {a.label}
              </button>
            )
          ))}
        </div>
        <Live>
          {log.length > 0
            ? `DECISION RECORDED (MOCK): ${log[0].action} — ${log[0].at}`
            : 'NO DECISION RECORDED YET — the workspace waits.'}
        </Live>
        {log.length > 0 && (
          <div className="nb-decidelog">
            <p className="nb-decidelog__head">DECISION LOG ({log.length})</p>
            <ol className="nb-decidelog__list">
              {log.map((e) => (
                <li key={e.id}>
                  <code className="nb-mono">{e.at}</code>
                  <span className="nb-decidelog__action">{e.action}</span>
                  <code className="nb-mono">{e.runId}</code>
                  <Tag outlineVariant tone="black">MOCK</Tag>
                </li>
              ))}
            </ol>
            <p className="nb-decidelog__note">
              MOCK — recorded in this page only. No PAA runtime is connected.
            </p>
          </div>
        )}
      </section>
    </>
  )
}

// ── the view ─────────────────────────────────────────────────────────────────

export function ViewRecovery({
  decided, log, onDecide,
}: {
  decided: Record<string, boolean>
  log: DecisionEntry[]
  onDecide: (key: string) => void
}) {
  return (
    <div className="nb-grid">
      <TheCrash />
      <TheUnknown decided={decided} log={log} onDecide={onDecide} />
    </div>
  )
}

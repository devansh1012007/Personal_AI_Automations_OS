// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 · OVERVIEW — THE STATUS WALL
//
// One giant hazard, five oversized run blocks on a broken grid, a workspaces
// strip, the event ticker, and the agents as labelled machines. Every block
// is a door: run blocks deep-link into RUNS, the hazard opens RECOVERY.
// ─────────────────────────────────────────────────────────────────────────────

import { AGENTS, ATTENTION, RUNS, WORKSPACES, primaryRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  fileChurn, fmtDate, fmtDur, recentEvents, statusColor, statusWord,
  testCounts, verificationColor, verificationLabel,
} from './derive'
import { BigButton, Fact, Marquee, Numeral, Stamp, Tag, cx } from './ui'

/** Compact key fact for the non-primary wall blocks. */
function RunKeyFact({ run }: { run: Run }) {
  switch (run.scenario) {
    case 'denied':
      return <Numeral tone="red" value="0" label="EFFECTS EXECUTED" sub="2 proposals denied at the proxy" />
    case 'interrupted':
      return <Numeral tone="black" value="2" label="COMPENSATIONS" sub="a new lineage, never an undo" />
    case 'incomplete': {
      const failed = run.bundle?.verification.checks.filter((c) => !c.ok).length ?? 0
      return <Numeral tone="amber" value={failed} label="CHECKS FAILED" sub="code committed; proof incomplete" />
    }
    case 'unknown':
      return <Numeral tone="pink" value="2" label="DRIFT PATHS" sub="staging ledger DB changed" />
    default:
      return null
  }
}

export function ViewOverview({
  onOpenRun, onOpenRecovery,
}: {
  onOpenRun: (id: string) => void
  onOpenRecovery: () => void
}) {
  const critical = ATTENTION.find((a) => a.severity === 'critical')
  const criticalRunId = critical?.run_id
  const others = ATTENTION.filter((a) => a.severity !== 'critical')

  return (
    <div className="nb-grid">
      {/* ── THE HAZARD — oversized, pink, impossible to unsee ── */}
      <section className="nb-s12 nb-att nb-b-pink" aria-labelledby="nb-att-title">
        <div className="nb-att__main">
          <p className="nb-att__kicker">ATTENTION — A HUMAN DECIDES</p>
          <h2 className="nb-att__hero" id="nb-att-title">
            <span className="nb-att__num" aria-hidden="true">1</span>
            <span className="nb-att__words">
              UNKNOWN<br />OUTCOME
            </span>
          </h2>
          <p className="nb-att__body">
            {critical?.title}. {critical?.detail} Unknown is not failure — nothing re-runs,
            nothing is silently graded, and the workspace waits for your decision.
          </p>
          <div className="nb-att__actions">
            <BigButton tone="black" onClick={onOpenRecovery}>OPEN RECOVERY →</BigButton>
            {criticalRunId && (
              <BigButton tone="bone" outlineVariant onClick={() => onOpenRun(criticalRunId)}>
                OPEN THE RUN
              </BigButton>
            )}
          </div>
        </div>
        <aside className="nb-att__side" aria-label="Other open attention items">
          <p className="nb-att__sidehead">{ATTENTION.length} OPEN ATTENTION ITEMS</p>
          <ul className="nb-att__list">
            {others.map((a) => (
              <li key={a.id} className="nb-att__item">
                <button
                  type="button"
                  className="nb-att__itembtn"
                  onClick={() => a.run_id && onOpenRun(a.run_id)}
                >
                  <span className={cx('nb-att__sev', `nb-att__sev--${a.severity}`)}>
                    {a.severity.toUpperCase()}
                  </span>
                  <span className="nb-att__itemtxt">
                    <strong>{a.title}</strong>
                    <span>{a.detail}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </aside>
      </section>

      {/* ── THE STATUS WALL — five oversized run blocks, broken grid ── */}
      <section className="nb-s12 nb-wallhead" aria-labelledby="nb-wall-title">
        <h2 className="nb-sect__title" id="nb-wall-title">
          <span className="nb-sect__n" aria-hidden="true">01</span>
          THE STATUS WALL — {RUNS.length} RUNS
        </h2>
        <p className="nb-sect__note">Every run, one oversized block. Click a block to open the run.</p>
      </section>

      {RUNS.map((run) => {
        const isPrimary = run.id === primaryRun.id
        const churn = fileChurn(run.workspace.files)
        const t2 = run.toolCalls.filter((t) => t.tier === 'T2').length
        const t1 = run.toolCalls.filter((t) => t.tier === 'T1').length
        const span =
          run.scenario === 'primary' ? 'nb-s7' :
          run.scenario === 'unknown' ? 'nb-s5' : 'nb-s4'
        const offset =
          run.scenario === 'unknown' ? 'nb-off-1' :
          run.scenario === 'interrupted' ? 'nb-off-2' : ''
        return (
          <button
            key={run.id}
            type="button"
            className={cx('nb-runblock', 'nb-panel--hover', span, offset)}
            onClick={() => onOpenRun(run.id)}
            aria-label={`Open ${run.id} — ${statusWord(run)}`}
          >
            <span className="nb-runblock__top">
              <Stamp word={statusWord(run)} tone={statusColor(run)} size="lg" />
              <code className="nb-runblock__id">{run.id}</code>
            </span>
            <span className="nb-runblock__label">{run.label}</span>
            <span className="nb-runblock__goal">{run.task.goal}</span>
            <span className="nb-runblock__fact">
              {isPrimary ? (
                <Numeral
                  tone="acid"
                  value={testCounts(run).observed + testCounts(run).asserted}
                  label="TESTS PASSED"
                  sub={`${testCounts(run).observed} observed · ${testCounts(run).asserted} asserted`}
                />
              ) : (
                <RunKeyFact run={run} />
              )}
            </span>
            <span className="nb-runblock__chips">
              <Tag tone={verificationColor(run)}>{verificationLabel(run)}</Tag>
              {t2 > 0 && <Tag tone="cobalt">{t2} Mediated (T2)</Tag>}
              {t1 > 0 && <Tag outlineVariant tone="cobalt">{t1} Observed (T1)</Tag>}
              {run.workspace.files.length > 0 && <Tag tone="green">+{churn.additions}</Tag>}
              {churn.deletions > 0 && <Tag tone="red">−{churn.deletions}</Tag>}
            </span>
            <span className="nb-runblock__meta">
              <Fact k="STARTED" v={fmtDate(run.started_at)} />
              <Fact k="DURATION" v={fmtDur(run.duration_ms)} />
              <Fact k="EVENTS" v={run.events.length} />
            </span>
          </button>
        )
      })}

      {/* ── EVENT TICKER — the ledger as a scrolling strip ── */}
      <div className="nb-s12">
        <Marquee items={recentEvents(14)} />
      </div>

      {/* ── WORKSPACES ── */}
      <section className="nb-s12 nb-wallhead" aria-labelledby="nb-ws-title">
        <h2 className="nb-sect__title" id="nb-ws-title">
          <span className="nb-sect__n" aria-hidden="true">02</span>
          WORKSPACES
        </h2>
      </section>
      {WORKSPACES.map((ws) => (
        <div
          key={ws.path}
          className={cx('nb-wsblock', ws.runs > 2 ? 'nb-s6' : 'nb-s3', ws.runs > 2 ? '' : 'nb-off-1')}
        >
          <div className="nb-wsblock__head">
            <span className="nb-wsblock__label">{ws.label}</span>
            {ws.open_attention > 0 ? (
              <Tag tone="pink">{ws.open_attention} OPEN ATTENTION</Tag>
            ) : (
              <Tag outlineVariant tone="black">CLEAR</Tag>
            )}
          </div>
          <code className="nb-wsblock__path">{ws.path}</code>
          <div className="nb-wsblock__facts">
            <Fact k="RUNS" v={ws.runs} />
            <Fact k="LAST ACTIVITY" v={fmtDate(ws.last_activity)} />
          </div>
        </div>
      ))}

      {/* ── AGENTS — labelled machines ── */}
      <section className="nb-s12 nb-wallhead" aria-labelledby="nb-ag-title">
        <h2 className="nb-sect__title" id="nb-ag-title">
          <span className="nb-sect__n" aria-hidden="true">03</span>
          AGENTS — WHO PROPOSES, WHO DECIDES
        </h2>
        <p className="nb-sect__note">
          Models propose. The deterministic policy table decides — no model is ever consulted on a
          permission.
        </p>
      </section>
      {AGENTS.map((agent, i) => {
        const span =
          agent.kind === 'deterministic' ? 'nb-s6' :
          i === AGENTS.length - 1 ? 'nb-s12' : 'nb-s3'
        return (
          <div
            key={agent.role}
            className={cx('nb-agentblock', span, agent.kind === 'deterministic' && 'nb-b-black')}
          >
            <div className="nb-agentblock__head">
              <code className="nb-agentblock__idx">AGENT-{String(i + 1).padStart(2, '0')}</code>
              {agent.kind === 'deterministic' && <Tag tone="acid">DETERMINISTIC — THE DECIDER</Tag>}
              {agent.kind === 'model' && <Tag outlineVariant tone="black">MODEL — PROPOSES, NEVER DECIDES</Tag>}
              {agent.kind === 'observer' && <Tag tone="cobalt">OBSERVER · Observed (T1)</Tag>}
            </div>
            <p className="nb-agentblock__role">{agent.role}</p>
            <p className="nb-agentblock__desc">{agent.description}</p>
          </div>
        )
      })}
    </div>
  )
}

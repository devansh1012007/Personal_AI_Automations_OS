// ─────────────────────────────────────────────────────────────────────────────
// F2 · RUN — execution detail for the selected run: header readout with the
// phase bracket chain and mediation coverage, mandate + sandbox, tool calls,
// policy decisions, and the typewriter EVENT LOG streaming the lineage.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent as RKEvent } from 'react'
import { fmtDur, fmtMs, fmtNum, fmtT, STATUS_WORD, tierLabel, useRt } from './shared'
import { Big, Coverage, cx, Empty, KbdRows, Pane, PhaseChain, Risk, ShaChip, Spark, StatusGlyph, Tag, useKbdList } from './ui'
import { InspectorPane } from './inspector'
import type { LedgerEvent } from '../../data/types'

export function SectionRun() {
  const sys = useRt()
  const run = sys.run
  const m = run.mandate

  const toolNav = useKbdList('ru-tools', run.toolCalls, (tc) =>
    sys.inspect({ t: 'tool', runId: run.id, callId: tc.id }),
  )
  const polNav = useKbdList('ru-pol', run.policy, (pd) =>
    sys.inspect({ t: 'policy', runId: run.id, polId: pd.id }),
  )

  return (
    <>
      <Pane
        id="ru-head"
        area="head"
        title={`RUN · ${run.id.toUpperCase()}`}
        meta={`${run.task.modality} · ${run.task.harness}`}
      >
        <div className="rt-headgrid">
          <div className="rt-min0">
            <Big tone={run.status === 'blocked' ? 'red' : undefined}>
              <StatusGlyph status={run.status} /> {STATUS_WORD[run.status]}
            </Big>
            <div className="rt-dim">GOAL · {run.task.goal}</div>
          </div>
          <div className="rt-right">
            <Big>T+{fmtDur(run.duration_ms)}</Big>
            <div className="rt-dim">{run.started_at.replace('T', ' ')}</div>
          </div>
        </div>
        <div className="rt-subsec">PHASES</div>
        <PhaseChain run={run} />
        <div className="rt-subsec">MEDIATION COVERAGE</div>
        <Coverage run={run} />
        <p className="rt-note rt-dim">CAVEAT · {run.caveat}</p>
      </Pane>

      <Pane id="ru-mandate" area="mandate" title="MANDATE">
        <Big>
          {m.id} · {m.basis.toUpperCase()} · IDENTITY: ASSERTED
        </Big>
        <p className="rt-flagline">NOTE: ASSERTED ≠ AUTHENTICATED</p>
        <div className="rt-kv">
          <span className="rt-k">REQUESTER (ASSERTED)</span>
          <span className="rt-v">
            {m.requester_asserted.kind} · {m.requester_asserted.id}
          </span>
          <span className="rt-k">POLICY PROFILE</span>
          <span className="rt-v">
            {m.policy.label} <ShaChip sha={m.policy.sha256} k="policy sha" />
          </span>
          <span className="rt-k">SCOPE</span>
          <span className="rt-v">
            {m.scope.workspace} · {m.scope.permission_mode}
          </span>
          <span className="rt-k">BUDGET</span>
          <span className="rt-v">
            {fmtNum(m.scope.budget.tokens)} TOKENS · {m.scope.budget.wall_clock_minutes} MIN
          </span>
        </div>
        <div className="rt-subsec">SANDBOX</div>
        <div className="rt-kv">
          <span className="rt-k">BACKEND / ISOLATION</span>
          <span className="rt-v">
            {run.sandbox.backend.toUpperCase()} / {run.sandbox.isolation}
          </span>
          <span className="rt-k">NETWORK</span>
          <span className="rt-v rt-red">DENIED</span>
          <span className="rt-k">LIMITS</span>
          <span className="rt-v">
            {run.sandbox.memory_mb} MB · {run.sandbox.cpu_cores} CORES · TIMEOUT {run.sandbox.timeout_seconds}S
          </span>
          <span className="rt-k">JAIL</span>
          <span className="rt-v">{run.sandbox.workspace_jail}</span>
        </div>
      </Pane>

      <Pane
        id="ru-tools"
        area="tools"
        title="TOOL CALLS"
        meta={<Spark vals={run.toolCalls.map((c) => c.duration_ms ?? 0)} label="Durations" />}
        onKey={toolNav.onPaneKey}
      >
        {run.toolCalls.length === 0 ? (
          <Empty>NO TOOL CALLS RECORDED.</Empty>
        ) : (
          <KbdRows
            paneId="ru-tools"
            items={run.toolCalls}
            label="Tool calls"
            keyOf={(c) => c.id}
            onOpen={(tc) => sys.inspect({ t: 'tool', runId: run.id, callId: tc.id })}
            render={(tc) => (
              <div className="rt-row-c rt-row--tool">
                <span className="rt-dim">{fmtT(tc.at)}</span>
                <span className="rt-bright">{tc.tool}</span>
                <span className="rt-ellip">{tc.argv_or_target}</span>
                <span>{tierLabel(tc)}</span>
                <span className={tc.outcome === 'deny' ? 'rt-red' : tc.outcome === 'ask' ? 'rt-dim' : undefined}>
                  {tc.outcome.toUpperCase()}
                </span>
                <span className="rt-dim rt-right">{tc.duration_ms != null ? fmtMs(tc.duration_ms) : '—'}</span>
              </div>
            )}
          />
        )}
      </Pane>

      <Pane
        id="ru-pol"
        area="policy"
        title="POLICY DECISIONS"
        meta={`${run.policy.length} RECORDS · DETERMINISTIC`}
        onKey={polNav.onPaneKey}
      >
        {run.policy.length === 0 ? (
          <Empty>NO POLICY RECORDS.</Empty>
        ) : (
          <KbdRows
            paneId="ru-pol"
            items={run.policy}
            label="Policy decisions"
            keyOf={(p) => p.id}
            onOpen={(pd) => sys.inspect({ t: 'policy', runId: run.id, polId: pd.id })}
            render={(pd) => (
              <div className="rt-row-c rt-row--pol">
                <div>
                  <span className={pd.decision === 'STATUS_APPROVED' ? 'rt-green' : 'rt-red'}>{pd.decision}</span>{' '}
                  <span className="rt-bright">{pd.permission}</span> <Tag>JOURNALED BEFORE DECISION</Tag>
                </div>
                <div>
                  <Risk v={pd.risk_score} /> <span className="rt-dim">{pd.reason}</span>
                </div>
              </div>
            )}
          />
        )}
      </Pane>

      <EventLogPane />

      <InspectorPane />
    </>
  )
}

// ── EVENT LOG — typewriter stream, pause-on-hover/scroll-up, -- MORE -- ──────

function EventLogPane() {
  const sys = useRt()
  const run = sys.run
  const { logVisible, setLogVisible, logCleared, setLogCleared, reduced } = sys
  const events: LedgerEvent[] = run.events
  const total = events.length
  const visible = logCleared ? 0 : logVisible
  const shown = events.slice(0, visible)

  const [hover, setHover] = useState(false)
  const [scrollUp, setScrollUp] = useState(false)
  const paused = hover || scrollUp
  const bodyRef = useRef<HTMLDivElement>(null)

  const logNav = useKbdList('ru-log', shown, (ev) =>
    sys.inspect({ t: 'event', runId: run.id, seq: ev.seq }),
  )

  // stream lines in, 60ms apart (reduced motion: everything at once)
  useEffect(() => {
    if (logCleared || reduced) return
    if (paused || visible >= total) return
    const t = window.setTimeout(() => setLogVisible(visible + 1), 60)
    return () => window.clearTimeout(t)
  }, [visible, paused, total, logCleared, reduced, setLogVisible])

  useEffect(() => {
    if (reduced && !logCleared && visible < total) setLogVisible(total)
  }, [reduced, logCleared, visible, total, setLogVisible])

  // follow the stream unless the operator paused it
  useEffect(() => {
    const el = bodyRef.current
    if (el && !paused) el.scrollTop = el.scrollHeight
  }, [visible, paused, logCleared])

  const resume = () => {
    setScrollUp(false)
    setHover(false)
    const el = bodyRef.current
    if (el) el.scrollTop = el.scrollHeight
  }

  const onKey = (e: RKEvent<HTMLElement>) => {
    if (e.key === 'g' || e.key === 'G') {
      e.preventDefault()
      if (logCleared) {
        setLogCleared(false)
        setLogVisible(reduced ? total : 0)
      }
      resume()
      return
    }
    logNav.onPaneKey(e)
  }

  const onScroll = () => {
    const el = bodyRef.current
    if (!el) return
    setScrollUp(el.scrollHeight - el.scrollTop - el.clientHeight > 48)
  }

  return (
    <Pane
      id="ru-log"
      area="log"
      title="EVENT LOG"
      className="rt-pane--log"
      meta={`${visible}/${total} EVENTS`}
      onKey={onKey}
      bodyClassName="rt-pane-b--log"
    >
      <div
        ref={bodyRef}
        className="rt-logbody"
        role="log"
        aria-live="off"
        aria-label={`Ledger event log — ${run.id}`}
        onScroll={onScroll}
        onPointerEnter={() => setHover(true)}
        onPointerLeave={() => setHover(false)}
      >
        {logCleared ? (
          <p className="rt-empty">
            LOG CLEARED — {total} EVENTS REMAIN IN THE HASH-CHAINED LEDGER. CLICK BELOW OR PRESS G TO REPLAY.
          </p>
        ) : (
          <>
            <div className="rt-rows" role="listbox" aria-label="Ledger events">
              {shown.map((ev, i) => (
                <div
                  key={ev.seq}
                  role="option"
                  aria-selected={i === logNav.idx}
                  className={cx('rt-row rt-row--log', i === logNav.idx && 'rt-row--sel')}
                  onClick={() => {
                    sys.setSelOf('ru-log', i)
                    sys.inspect({ t: 'event', runId: run.id, seq: ev.seq })
                  }}
                >
                  <span className="rt-dim">{fmtT(ev.recorded_at)}</span>
                  <span className="rt-min0">
                    <span className="rt-bright">{ev.event_type}</span>{' '}
                    <span>{ev.summary}</span>
                  </span>
                </div>
              ))}
            </div>
            <div className="rt-logcur" aria-hidden>
              ▌
            </div>
          </>
        )}
        {(logCleared || (paused && visible < total)) && (
          <button
            type="button"
            className="rt-more"
            onClick={() => {
              if (logCleared) {
                setLogCleared(false)
                setLogVisible(reduced ? total : 0)
              }
              resume()
            }}
          >
            {logCleared
              ? `-- REPLAY ${total} EVENTS · CLICK OR PRESS G --`
              : `-- MORE -- · ${total - visible} BUFFERED · CLICK OR PRESS G TO RESUME --`}
          </button>
        )}
      </div>
    </Pane>
  )
}

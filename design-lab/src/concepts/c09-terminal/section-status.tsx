// ─────────────────────────────────────────────────────────────────────────────
// F1 · STATUS — the fleet status board: big readouts, the run list with
// status glyphs (always paired with words), attention queue, workspaces
// and the agent roster. Selecting a run here carries across all sections.
// ─────────────────────────────────────────────────────────────────────────────

import { AGENTS, ATTENTION, RUNS, WORKSPACES } from '../../data/scenario'
import type { AttentionItem } from '../../data/types'
import { fmtDur, fmtT, STATUS_WORD, useRt, verifState } from './shared'
import { cx, KbdRows, Pane, Readout, Spark, StatusGlyph, Tag, useKbdList } from './ui'
import { InspectorPane } from './inspector'

const sevMarks = (s: AttentionItem['severity']): string =>
  s === 'critical' ? '!!!' : s === 'warning' ? '!!' : '!'

export function SectionStatus() {
  const sys = useRt()

  const runNav = useKbdList('st-runs', RUNS, (r) => {
    sys.setRunId(r.id)
    sys.inspect({ t: 'run', runId: r.id })
  })
  const attNav = useKbdList('st-att', ATTENTION, (a) => sys.inspect({ t: 'attention', id: a.id }))
  const wsNav = useKbdList('st-ws', WORKSPACES, (w) => sys.inspect({ t: 'workspace', path: w.path }))
  const agNav = useKbdList('st-ag', AGENTS, (a) => sys.inspect({ t: 'agent', role: a.role }))

  const verified = RUNS.filter((r) => r.bundle?.verification.state === 'VERIFIED').length
  const incomplete = RUNS.filter((r) => r.bundle?.verification.state === 'INCOMPLETE').length
  const totalEvents = RUNS.reduce((n, r) => n + r.events.length, 0)

  return (
    <>
      <Pane
        id="st-runs"
        area="board"
        title="STATUS BOARD · FLEET"
        meta={`${RUNS.length} RUNS · ${totalEvents} EVENTS`}
        onKey={runNav.onPaneKey}
      >
        <div className="rt-readouts">
          <Readout n={String(RUNS.length).padStart(2, '0')} label="RUNS" />
          <Readout n={String(verified).padStart(2, '0')} label="VERIFIED" tone="green" />
          <Readout n={String(incomplete).padStart(2, '0')} label="INCOMPLETE" />
          <Readout n={String(ATTENTION.length).padStart(2, '0')} label="ATTENTION" />
        </div>
        <KbdRows
          paneId="st-runs"
          items={RUNS}
          label="Runs"
          keyOf={(r) => r.id}
          onOpen={(r) => {
            sys.setRunId(r.id)
            sys.inspect({ t: 'run', runId: r.id })
          }}
          render={(r) => (
            <div className="rt-row-c rt-row--run">
              <span className={cx(r.status === 'blocked' && 'rt-red')}>
                <StatusGlyph status={r.status} /> {STATUS_WORD[r.status]}
              </span>
              <span className="rt-idlabel">
                <b className="rt-bright">{r.id}</b>
                <span className="rt-ellip">· {r.label}</span>
              </span>
              <span
                className={cx(
                  r.bundle?.verification.state === 'VERIFIED' && 'rt-green',
                  r.bundle?.verification.state === 'INCOMPLETE' && 'rt-bright',
                )}
              >
                {verifState(r)}
              </span>
              <span className="rt-dim rt-right">{fmtDur(r.duration_ms)}</span>
            </div>
          )}
        />
        <p className="rt-foot">
          <Spark vals={RUNS.map((r) => r.duration_ms)} label="Run durations" /> DURATIONS · GLYPHS: ◆ COMMITTED · ⊘
          BLOCKED · ↺ RECOVERED · △ INCOMPLETE · ? UNKNOWN · SELECTING A RUN CARRIES TO F2–F5
        </p>
      </Pane>

      <Pane id="st-att" area="attention" title="ATTENTION QUEUE" meta={`${ATTENTION.length} OPEN`} onKey={attNav.onPaneKey}>
        <KbdRows
          paneId="st-att"
          items={ATTENTION}
          label="Attention items"
          keyOf={(a) => a.id}
          onOpen={(a) => sys.inspect({ t: 'attention', id: a.id })}
          render={(a) => (
            <div className="rt-row-c rt-row--att">
              <span className="rt-bright" title={a.severity.toUpperCase()}>
                {sevMarks(a.severity)}
              </span>
              <div className="rt-min0">
                <div className="rt-ellip">{a.title}</div>
                <div className="rt-dim rt-sub rt-ellip">
                  {fmtT(a.at)} · {a.detail}
                </div>
              </div>
            </div>
          )}
        />
      </Pane>

      <Pane id="st-ws" area="workspaces" title="WORKSPACES" meta={`${WORKSPACES.length} MOUNTED`} onKey={wsNav.onPaneKey}>
        <KbdRows
          paneId="st-ws"
          items={WORKSPACES}
          label="Workspaces"
          keyOf={(w) => w.path}
          onOpen={(w) => sys.inspect({ t: 'workspace', path: w.path })}
          render={(w) => (
            <div className="rt-row-c rt-row--ws">
              <span className="rt-bright rt-ellip">{w.label}</span>
              <span className="rt-dim rt-ellip">{w.path}</span>
              <span>{w.runs} {w.runs === 1 ? 'RUN' : 'RUNS'}</span>
              <span className={w.open_attention > 0 ? 'rt-bright' : 'rt-dim'}>ATT {w.open_attention}</span>
            </div>
          )}
        />
      </Pane>

      <Pane id="st-ag" area="agents" title="SYSTEM · AGENTS" meta={`${AGENTS.length} ROLES`} onKey={agNav.onPaneKey}>
        <KbdRows
          paneId="st-ag"
          items={AGENTS}
          label="Agents"
          keyOf={(a) => a.role}
          onOpen={(a) => sys.inspect({ t: 'agent', role: a.role })}
          render={(a) => (
            <div className="rt-row-c rt-row--ag">
              <Tag tone={a.kind === 'deterministic' ? 'bright' : undefined}>{a.kind.toUpperCase()}</Tag>
              <div className="rt-min0">
                <div>{a.role}</div>
                <div className="rt-dim rt-sub rt-ellip">{a.description}</div>
              </div>
            </div>
          )}
        />
      </Pane>

      <InspectorPane />
    </>
  )
}

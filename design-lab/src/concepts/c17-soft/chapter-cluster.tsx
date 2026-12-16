// ─────────────────────────────────────────────────────────────────────────────
// Area 01 · Instrument Cluster — the overview console
// Five embossed run dials (one needle per run), a raised budget gauge,
// an inset attention groove, and flat engraved plates for workspaces/agents.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo } from 'react'
import type { AttentionItem } from '../../data/types'
import { AGENTS, ATTENTION, RUNS, WORKSPACES } from '../../data/scenario'
import {
  ChapterHead,
  GaugeTrack,
  RunDialSvg,
  SectionHead,
  SeverityChip,
  StateChip,
  fmtClock,
  fmtInt,
  fmtTime,
  severityAccent,
  usePl,
  verificationOf,
} from './ui'

const SEV_ORDER: Record<AttentionItem['severity'], number> = {
  critical: 0,
  warning: 1,
  info: 2,
}

/** Top attention items: severity first, then most recent. */
const topAttention = (n: number): AttentionItem[] =>
  [...ATTENTION]
    .sort(
      (a, b) =>
        SEV_ORDER[a.severity] - SEV_ORDER[b.severity] ||
        b.at.localeCompare(a.at),
    )
    .slice(0, n)

export function ClusterChapter() {
  const { openRun, runId } = usePl()

  const selected = RUNS.find((r) => r.id === runId) ?? RUNS[0]
  const maxTokens = Math.max(...RUNS.map((r) => r.mandate.scope.budget.tokens))
  const maxWall = Math.max(
    ...RUNS.map((r) => r.mandate.scope.budget.wall_clock_minutes),
  )
  const attention = useMemo(() => topAttention(3), [])

  return (
    <div className="pl-cluster">
      <ChapterHead
        area="Area 01 · Instrument Cluster"
        title="Every run, one needle each"
        lead={
          <>
            Five dials on one matte field — the needle names the state in words:
            committed, blocked, recovered, incomplete, unknown. Press a dial to
            open that run&rsquo;s flight recorder.
          </>
        }
      />

      {/* ── The five run dials ─────────────────────────────────────────── */}
      <section className="pl-block" aria-labelledby="pl-h-dials">
        <SectionHead
          id="pl-h-dials"
          num="A"
          title="Run dials"
          note="embossed · one needle per run · press to open the console"
        />
        <ul className="pl-dials">
          {RUNS.map((run) => (
            <li key={run.id} className="pl-dial-item">
              <button
                type="button"
                className={`pl-dial${run.id === runId ? ' is-on' : ''}`}
                aria-pressed={run.id === runId}
                onClick={() => openRun(run.id, 'recorder')}
                title={`Open the flight recorder — ${run.id} (${run.status})`}
              >
                <RunDialSvg run={run} />
              </button>
              <div className="pl-dial-cap">
                <StateChip status={run.status} />
                <p className="pl-dial-label">{run.label}</p>
                <p className="pl-dial-vword">{verificationOf(run)}</p>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <div className="pl-duo">
        {/* ── Budget gauge — raised block, inset tracks ─────────────────── */}
        <section className="pl-plate" aria-labelledby="pl-h-budget">
          <SectionHead
            id="pl-h-budget"
            num="B"
            title="Budget gauge"
            note="raised block · inset tracks · raised thumbs"
          />
          <p className="pl-gauge-mandate">
            Mandate <span className="pl-mono">{selected.mandate.id}</span> —
            granted ceilings for{' '}
            <span className="pl-mono">{selected.id}</span>. The scale spans all
            five mandates; the mock data records no draw-down.
          </p>
          <GaugeTrack
            label="tokens"
            value={selected.mandate.scope.budget.tokens}
            max={maxTokens}
            readout={`${fmtInt(selected.mandate.scope.budget.tokens)} tokens`}
            accent="lav"
          />
          <GaugeTrack
            label="wall clock"
            value={selected.mandate.scope.budget.wall_clock_minutes}
            max={maxWall}
            readout={`${selected.mandate.scope.budget.wall_clock_minutes} min`}
          />
        </section>

        {/* ── Attention slot — a pressed groove ────────────────────────── */}
        <section className="pl-groove" aria-labelledby="pl-h-attention">
          <SectionHead
            id="pl-h-attention"
            num="C"
            title="Attention slot"
            note="pressed groove · top 3 items needing a human"
          />
          <ul className="pl-attention">
            {attention.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className="pl-attention-row"
                  onClick={() =>
                    item.run_id ? openRun(item.run_id, 'recorder') : undefined
                  }
                  title={item.run_id ? `Open ${item.run_id}` : undefined}
                >
                  <span
                    className={`pl-attention-mark pl-attention-mark--${severityAccent(item.severity)}`}
                    aria-hidden="true"
                  />
                  <span className="pl-attention-body">
                    <span className="pl-attention-top">
                      <SeverityChip sev={item.severity} />
                      {item.run_id && (
                        <span className="pl-attention-run">{item.run_id}</span>
                      )}
                      <span className="pl-attention-at">
                        {fmtClock(item.at)} · {item.at.slice(0, 10)}
                      </span>
                    </span>
                    <span className="pl-attention-title">{item.title}</span>
                    <span className="pl-attention-detail">{item.detail}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <p className="pl-fine">
            {ATTENTION.length} attention items recorded; the groove shows the
            three that rank first.
          </p>
        </section>
      </div>

      {/* ── Flat engraved plates — workspaces + agents ─────────────────── */}
      <div className="pl-duo">
        <section className="pl-flatplate" aria-labelledby="pl-h-ws">
          <SectionHead
            id="pl-h-ws"
            num="D"
            title="Workspaces"
            note="flat engraved plate · 3 rows"
          />
          <ul className="pl-ws-list">
            {WORKSPACES.map((ws) => (
              <li key={ws.path} className="pl-ws-row">
                <span className="pl-ws-label">{ws.label}</span>
                <span className="pl-mono pl-ws-path">{ws.path}</span>
                <span className="pl-ws-meta">
                  <span className="pl-mono">{ws.runs} runs</span>
                  <span className="pl-ws-att">
                    {ws.open_attention} open attention
                  </span>
                </span>
                <span className="pl-mono pl-ws-last">
                  last {fmtTime(ws.last_activity)}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section className="pl-flatplate" aria-labelledby="pl-h-agents">
          <SectionHead
            id="pl-h-agents"
            num="E"
            title="Agents"
            note="flat engraved plate · 4 rows"
          />
          <ul className="pl-agent-list">
            {AGENTS.map((ag) => (
              <li key={ag.role} className="pl-agent-row">
                <span className="pl-agent-role">{ag.role}</span>
                <span
                  className={`pl-agent-kind pl-agent-kind--${ag.kind}`}
                >
                  {ag.kind}
                </span>
                <span className="pl-agent-desc">{ag.description}</span>
              </li>
            ))}
          </ul>
          <p className="pl-fine">
            One deterministic agent, two model agents, one observer — the models
            propose; only the table decides.
          </p>
        </section>
      </div>
    </div>
  )
}

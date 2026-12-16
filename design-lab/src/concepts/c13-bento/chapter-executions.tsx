// ─────────────────────────────────────────────────────────────────────────────
// Concept 13 · Bento Grid OS — Area 2 “Run Trays” (Executions)
// Pick a run from the chip rail, get its bento of facts: task, mandate,
// phases, tool calls (T2/T1), sandbox, policy decisions — one per tile.
// ─────────────────────────────────────────────────────────────────────────────

import type { Mandate, PolicyDecisionRecord, Run, ToolCall } from '../../data/types'
import { RUNS } from '../../data/scenario'
import type { ReactNode } from 'react'
import {
  AreaHead,
  Chip,
  Row,
  Scroll,
  StatusWord,
  TierChip,
  Tile,
  fmtClock,
  fmtDur,
  fmtInt,
  fmtTime,
  runSheet,
  useBt,
} from './ui'
import type { SheetPayload } from './ui'

export function ExecutionsArea({ runId }: { runId: string }) {
  const { openSheet, openRun, announce } = useBt()
  const run = RUNS.find((r) => r.id === runId) ?? RUNS[0]
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length

  const switchRun = (id: string) => {
    openRun(id)
    announce(`Run tray — ${id} (${RUNS.find((r) => r.id === id)?.status ?? ''})`)
  }

  return (
    <div>
      <AreaHead
        num="02"
        kicker="Executions"
        title="Run Trays"
        lead={
          <>
            One tray per lineage. Pick a run chip; the tray refills with that
            run&apos;s facts — mandate, phases, calls through the proxy, the
            sandbox it lived in, and every rule verdict it met.
          </>
        }
        meta={
          <div className="bt-controls">
            <div className="bt-chips" role="group" aria-label="Pick a run">
              {RUNS.map((r) => (
                <Chip key={r.id} on={r.id === run.id} onClick={() => switchRun(r.id)} label={`Show run ${r.id}`}>
                  <span className="bt-mono">{r.id}</span>
                  <span className={`bt-chip-word bt-chip-word--${r.status}`}>{r.status}</span>
                </Chip>
              ))}
            </div>
          </div>
        }
      />

      <div className="bt-grid">
        {/* ── Task ─────────────────────────────────────────────────────── */}
        <Tile
          label={`Task — ${run.label}`}
          span={6}
          onMore={() => openSheet(runSheet(run))}
        >
          <div className="bt-task">
            <p className="bt-task-goal">{run.task.goal}</p>
            <p className="bt-task-summary">{run.summary}</p>
            <div className="bt-task-meta">
              <StatusWord word={run.status} />
              <span className="bt-mono">
                {run.task.harness} {run.task.harness_version} · {run.task.modality}
              </span>
            </div>
            <p className="bt-task-caveat">{run.caveat}</p>
          </div>
        </Tile>

        {/* ── Mandate ──────────────────────────────────────────────────── */}
        <Tile
          label="Mandate"
          span={2}
          rows={2}
          onMore={() => openSheet(mandateSheet(run))}
        >
          <div className="bt-kvs">
            <Row k="id" mono>
              {run.mandate.id}
            </Row>
            <Row k="requester">{run.mandate.requester_asserted.id}</Row>
            <Row k="basis">{run.mandate.basis}</Row>
            <Row k="identity">{run.mandate.identity_assurance}</Row>
            <Row k="profile">{run.mandate.policy.profile}</Row>
            <Row k="workspace" mono>
              {run.mandate.scope.workspace}
            </Row>
            <Row k="budget" mono>
              {fmtInt(run.mandate.scope.budget.tokens)} tok · {run.mandate.scope.budget.wall_clock_minutes}m
            </Row>
          </div>
        </Tile>

        {/* ── Phases ───────────────────────────────────────────────────── */}
        <Tile
          label="Phases"
          span={4}
          onMore={() =>
            openSheet({
              kicker: 'Lifecycle phases',
              title: run.id,
              blocks: [
                {
                  kind: 'list',
                  title: `${run.phases.length} entries (repeats kept)`,
                  items: run.phases.map((p, i) => (
                    <span key={i} className="bt-mono">
                      {p.phase} — {fmtClock(p.at)}
                      {p.note != null ? ` · ${p.note}` : ''}
                    </span>
                  )),
                },
                { kind: 'note', text: 'Repeats are honest: a validation failure sent this run back through EXECUTING.' },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <PhaseBar run={run} />
        </Tile>

        {/* ── Tool calls ───────────────────────────────────────────────── */}
        <Tile
          label={`Tool calls — ${run.toolCalls.length}`}
          span={4}
          rows={2}
          onMore={() =>
            openSheet({
              kicker: 'Tool calls',
              title: run.id,
              blocks: [
                {
                  kind: 'list',
                  title: `All ${run.toolCalls.length} calls`,
                  items: run.toolCalls.map((c) => (
                    <span key={c.id} className="bt-mono">
                      {fmtClock(c.at)} · {c.tool} · {c.argv_or_target} · {c.tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'} · {c.outcome}
                    </span>
                  )),
                },
                { kind: 'note', text: 'Proposals are journalled before decisions — the ledger sees the ask first.' },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <Scroll label={`Tool calls — ${run.id}`} className="bt-scroll--tile">
            <ul className="bt-calls">
              {run.toolCalls.map((c) => (
                <li key={c.id}>
                  <button type="button" className="bt-call" onClick={() => openSheet(callSheet(c))}>
                    <span className="bt-call-line">
                      <span className="bt-call-time bt-mono">{fmtClock(c.at)}</span>
                      <span className="bt-call-label">{c.label}</span>
                      <TierChip tier={c.tier} />
                      <StatusWord word={c.outcome} />
                    </span>
                    <span className="bt-call-argv bt-mono">{c.tool} · {c.argv_or_target}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Scroll>
        </Tile>

        {/* ── Sandbox ──────────────────────────────────────────────────── */}
        <Tile label="Sandbox" span={2} onMore={() => openSheet(sandboxSheet(run))}>
          <div className="bt-kvs">
            <Row k="backend">{run.sandbox.backend}</Row>
            <Row k="isolation">{run.sandbox.isolation}</Row>
            <Row k="memory" mono>
              {run.sandbox.memory_mb} MB
            </Row>
            <Row k="cpu" mono>
              {run.sandbox.cpu_cores} cores
            </Row>
            <Row k="timeout" mono>
              {run.sandbox.timeout_seconds}s
            </Row>
            <Row k="network">
              <StatusWord word="blocked" /> denied
            </Row>
            <Row k="jail" mono>
              {run.sandbox.workspace_jail}
            </Row>
          </div>
        </Tile>

        {/* ── Policy decisions ─────────────────────────────────────────── */}
        <Tile
          label={`Policy decisions — ${run.policy.length}`}
          span={4}
          rows={2}
          onMore={() =>
            openSheet({
              kicker: 'Deterministic policy',
              title: run.id,
              blocks: run.policy.map((d) => ({
                kind: 'kv' as const,
                title: `${d.id} · ${d.permission}`,
                rows: [
                  ['Decision', <StatusWord key={d.id} word={d.decision === 'STATUS_APPROVED' ? 'approved' : 'blocked'} />],
                  ['Risk score', <span className="bt-mono" key={`r-${d.id}`}>{d.risk_score.toFixed(2)}</span>],
                  ['At', fmtTime(d.at)],
                  ['Proposed', <span className="bt-mono" key={`p-${d.id}`}>{d.proposed}</span>],
                  ['Journalled before decision', d.journalled_before_decision ? 'yes — the ledger saw the proposal first' : 'no'],
                  ['Reason', d.reason],
                  ...(d.anti_goal_match != null ? ([['Anti-goal match', d.anti_goal_match]] as [string, string][]) : []),
                ],
              })),
              foot: 'Mock data — no runtime connected. No model is consulted on a permission.',
            })
          }
        >
          <Scroll label={`Policy decisions — ${run.id}`} className="bt-scroll--tile">
            <ul className="bt-pols">
              {run.policy.map((d) => (
                <li key={d.id} className="bt-pol">
                  <button type="button" className="bt-pol-btn" onClick={() => openSheet(decisionSheet(d))}>
                    <span className="bt-pol-head">
                      <span className="bt-pol-perm bt-mono">{d.permission}</span>
                      <StatusWord word={d.decision === 'STATUS_APPROVED' ? 'approved' : 'blocked'} />
                      <span className="bt-pol-risk bt-mono">risk {d.risk_score.toFixed(2)}</span>
                    </span>
                    <span className="bt-pol-reason">{d.reason}</span>
                    <span className="bt-journalled">journalled before decision</span>
                  </button>
                </li>
              ))}
            </ul>
          </Scroll>
        </Tile>

        {/* ── Runtime facts ────────────────────────────────────────────── */}
        <Tile label="Runtime" span={2}>
          <div className="bt-kvs">
            <Row k="started" mono>
              {fmtClock(run.started_at)}
            </Row>
            <Row k="ended" mono>
              {run.ended_at != null ? fmtClock(run.ended_at) : '—'}
            </Row>
            <Row k="duration">{fmtDur(run.duration_ms)}</Row>
            <Row k="events" mono>
              {run.events.length}
            </Row>
            <Row k="tiers" mono>
              T2 {t2} · T1 {t1}
            </Row>
          </div>
        </Tile>
      </div>
    </div>
  )
}

// ── Phase bar — horizontal segmented bar, one segment per unique phase ──────

function PhaseBar({ run }: { run: Run }) {
  const seen = new Set<string>()
  const segs = run.phases.filter((p) => {
    if (seen.has(p.phase)) return false
    seen.add(p.phase)
    return true
  })
  return (
    <div className="bt-phasebar" role="img" aria-label={`Phase timeline — ${segs.map((s) => s.phase).join(', ')}`}>
      <div className="bt-phasebar-segs">
        {segs.map((p) => (
          <span
            key={p.phase}
            className={`bt-seg bt-seg--${segTone(p.phase)}`}
            title={`${p.phase} at ${fmtClock(p.at)}${p.note != null ? ` — ${p.note}` : ''}`}
          >
            {p.phase}
          </span>
        ))}
      </div>
      <div className="bt-phasebar-times">
        <span className="bt-mono">{fmtClock(run.phases[0].at)}</span>
        <span className="bt-phasebar-note">
          {run.phases.length} entries · repeats kept
        </span>
        <span className="bt-mono">{fmtClock(run.phases[run.phases.length - 1].at)}</span>
      </div>
    </div>
  )
}

function segTone(phase: string): string {
  if (phase === 'COMMITTED') return 'green'
  if (phase === 'FAILED' || phase === 'BLOCKED') return 'red'
  if (phase === 'AWAITING_HUMAN') return 'amber'
  if (phase === 'ROLLED_BACK') return 'blue'
  if (phase === 'EXECUTING' || phase === 'VALIDATING') return 'ink'
  return 'soft'
}

// ── Sheets ──────────────────────────────────────────────────────────────────

function callSheet(c: ToolCall): SheetPayload {
  return {
    kicker: 'Tool call — full record',
    title: c.id,
    blocks: [
      {
        kind: 'kv',
        rows: [
          ['Tool', c.tool],
          ['At', fmtTime(c.at)],
          ['Label', c.label],
          ['Target / argv', <span className="bt-mono">{c.argv_or_target}</span>],
          ['Tier', c.tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'],
          ['Mediation', c.mediation],
          ['Outcome', c.outcome],
          ['Duration', c.duration_ms != null ? fmtDur(c.duration_ms) : '—'],
          ...(c.pre_sha256 != null ? ([['pre_sha256', <span className="bt-mono" key="pre">{c.pre_sha256}</span>]] as [string, ReactNode][]) : []),
          ...(c.post_sha256 != null ? ([['post_sha256', <span className="bt-mono" key="post">{c.post_sha256}</span>]] as [string, ReactNode][]) : []),
          ['Summary', c.summary],
        ],
      },
    ],
    foot: 'Mock data — no runtime connected.',
  }
}

function decisionSheet(d: PolicyDecisionRecord): SheetPayload {
  return {
    kicker: 'Policy decision — deterministic',
    title: d.id,
    blocks: [
      {
        kind: 'kv',
        rows: [
          ['Permission', <span className="bt-mono">{d.permission}</span>],
          ['Decision', <StatusWord word={d.decision === 'STATUS_APPROVED' ? 'approved' : 'blocked'} />],
          ['Risk score', <span className="bt-mono">{d.risk_score.toFixed(2)}</span>],
          ['Requires human gate', d.requires_human_gate ? 'yes' : 'no'],
          ['Anti-goal match', d.anti_goal_match ?? '— none'],
          ['At', fmtTime(d.at)],
          ['Proposed', <span className="bt-mono">{d.proposed}</span>],
          ['Journalled before decision', d.journalled_before_decision ? 'yes — the ledger saw the proposal first' : 'no'],
        ],
      },
      { kind: 'note', text: d.reason },
    ],
    foot: 'Mock data — no runtime connected. No model was consulted.',
  }
}

function mandateSheet(run: Run): SheetPayload {
  const m: Mandate = run.mandate
  return {
    kicker: 'Mandate — full record',
    title: m.id,
    blocks: [
      {
        kind: 'kv',
        rows: [
          ['Requester (asserted)', `${m.requester_asserted.kind} · ${m.requester_asserted.id}`],
          ['Basis', m.basis],
          ['Identity assurance', m.identity_assurance],
          ['Policy profile', m.policy.profile],
          ['Policy label', m.policy.label],
          ['Policy sha256', <span className="bt-mono">{m.policy.sha256}</span>],
          ['Workspace', <span className="bt-mono">{m.scope.workspace}</span>],
          ['Permission mode', m.scope.permission_mode],
          ['Budget — tokens', <span className="bt-mono">{fmtInt(m.scope.budget.tokens)}</span>],
          ['Budget — wall clock', <span className="bt-mono">{m.scope.budget.wall_clock_minutes} min</span>],
        ],
      },
      { kind: 'note', text: 'An asserted requester is recorded as asserted — never shown as authenticated.' },
    ],
    foot: 'Mock data — no runtime connected.',
  }
}

function sandboxSheet(run: Run): SheetPayload {
  return {
    kicker: 'Sandbox spec',
    title: run.id,
    blocks: [
      {
        kind: 'kv',
        rows: [
          ['Backend', run.sandbox.backend],
          ['Isolation', run.sandbox.isolation],
          ['Memory', <span className="bt-mono">{run.sandbox.memory_mb} MB</span>],
          ['CPU cores', <span className="bt-mono">{run.sandbox.cpu_cores}</span>],
          ['Timeout', <span className="bt-mono">{run.sandbox.timeout_seconds}s</span>],
          ['Network', run.sandbox.network ? 'allowed' : 'denied'],
          ['Workspace jail', <span className="bt-mono">{run.sandbox.workspace_jail}</span>],
        ],
      },
      { kind: 'note', text: 'Runs execute inside a jail; every proposal crosses the record proxy before it can become an effect.' },
    ],
    foot: 'Mock data — no runtime connected.',
  }
}

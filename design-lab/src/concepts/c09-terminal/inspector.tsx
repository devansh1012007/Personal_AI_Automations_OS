// ─────────────────────────────────────────────────────────────────────────────
// Concept 09 · Retro-Futurist Terminal — the INSPECTOR pane.
// Renders full detail for whatever the operator selected: runs, ledger events
// (with both hashes), tool calls, policy decisions, files, tests, bundle
// sections, checks, report items, attention, workspaces, agents, mandates,
// approvals and FIND results.
// ─────────────────────────────────────────────────────────────────────────────

import type { ReactNode } from 'react'
import { AGENTS, ATTENTION, RUNS, WORKSPACES, getRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import { fmtBytes, fmtDur, fmtMs, fmtNum, fmtT, STATUS_WORD, tierExact, useRt, verifState } from './shared'
import type { ApprovalView, InspectTarget } from './shared'
import { Big, Empty, KV, Note, Pane, Risk, ShaChip, StatusGlyph, Tag } from './ui'

function lookupRun(id: string): Run | undefined {
  return getRun(id)
}

export function InspectorPane() {
  const sys = useRt()
  const target = sys.inspectTarget
  const body = renderBody(target, sys)
  return (
    <Pane id="inspector" area="inspect" title="INSPECTOR" meta={metaFor(target)}>
      {body}
    </Pane>
  )
}

function metaFor(t: InspectTarget): string {
  if (t.t === 'none') return '—'
  if (t.t === 'find') return 'FIND'
  return t.t.toUpperCase()
}

function renderBody(t: InspectTarget, sys: ReturnType<typeof useRt>): ReactNode {
  switch (t.t) {
    case 'none': {
      return (
        <div>
          <Empty>NOTHING SELECTED — CLICK A ROW, OR J/K + ENTER INSIDE A FOCUSED PANE.</Empty>
          <Note>
            CLICK ANY SHA-256 CHIP TO COPY IT. THE INSPECTOR FOLLOWS YOUR SELECTION IN EVERY SECTION.
          </Note>
        </div>
      )
    }

    case 'run': {
      const run = lookupRun(t.runId)
      if (!run) return <Empty>RUN NOT FOUND.</Empty>
      const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
      const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
      return (
        <RunDetail run={run}>
          <div className="rt-kv">
            <KV k="VERIFICATION" v={verifState(run)} tone={run.bundle?.verification.state === 'VERIFIED' ? 'green' : undefined} />
            <KV k="GOAL" v={run.task.goal} />
            <KV k="HARNESS" v={`${run.task.harness} ${run.task.harness_version}`} />
            <KV k="MODALITY" v={run.task.modality} />
            <KV k="STARTED / ENDED" v={run.ended_at ? `${fmtT(run.started_at)} → ${fmtT(run.ended_at)}` : `${fmtT(run.started_at)} → — (PARKED)`} />
            <KV k="DURATION" v={`T+${fmtDur(run.duration_ms)}`} />
            <KV k="MANDATE" v={`${run.mandate.id} · ${run.mandate.basis.toUpperCase()}`} />
            <KV k="LEDGER" v={`${run.events.length} EVENTS`} />
            <KV k="TOOL CALLS" v={`${t2} MEDIATED (T2) · ${t1} OBSERVED (T1)`} />
            <KV k="TESTS" v={run.tests.length ? `${run.tests.filter((x) => x.state === 'pass').length} PASS / ${run.tests.filter((x) => x.state === 'fail').length} FAIL` : '—'} />
          </div>
          <Note>{run.summary}</Note>
          <Note>{run.caveat}</Note>
          <RunNavButtons runId={run.id} hasBundle={!!run.bundle} />
        </RunDetail>
      )
    }

    case 'event': {
      const run = lookupRun(t.runId)
      const ev = run?.events.find((e) => e.seq === t.seq)
      if (!run || !ev) return <Empty>EVENT NOT FOUND.</Empty>
      return (
        <div>
          <Big>
            #{ev.seq} · {ev.event_type}
          </Big>
          <div className="rt-kv">
            <KV k="RECORDED" v={ev.recorded_at.replace('T', ' ')} />
            <KV k="EVENT ID" v={ev.event_id} />
            <KV k="CORRELATION" v={ev.correlation_id} />
            {ev.agent_role && <KV k="AGENT ROLE" v={ev.agent_role} />}
            {ev.phase_after && <KV k="PHASE AFTER" v={ev.phase_after} />}
            {ev.payload &&
              Object.entries(ev.payload).map(([k, v]) => (
                <KV key={k} k={`PAYLOAD · ${k}`} v={v === null ? '—' : String(v)} />
              ))}
          </div>
          <p>{ev.summary}</p>
          {ev.detail && <Note>{ev.detail}</Note>}
          <div className="rt-subsec">HASH CHAIN</div>
          <div className="rt-kv">
            <KV k="PREV HASH" v={<ShaChip sha={ev.prev_hash} k="prev hash" />} />
            <KV k="EVENT HASH" v={<ShaChip sha={ev.event_hash} k="event hash" />} />
          </div>
        </div>
      )
    }

    case 'tool': {
      const run = lookupRun(t.runId)
      const tc = run?.toolCalls.find((c) => c.id === t.callId)
      if (!run || !tc) return <Empty>TOOL CALL NOT FOUND.</Empty>
      return (
        <div>
          <Big>{tc.tool}</Big>
          <div className="rt-kv">
            <KV k="LABEL" v={tc.label} />
            <KV k="AT" v={tc.at.replace('T', ' ')} />
            <KV k="TIER" v={`${tierLabelFor(tc)} · ${tierExact(tc)}`} />
            <KV k="OUTCOME" v={tc.outcome.toUpperCase()} tone={tc.outcome === 'deny' ? 'red' : undefined} />
            <KV k="DURATION" v={tc.duration_ms != null ? fmtMs(tc.duration_ms) : '—'} />
          </div>
          <div className="rt-subsec">TARGET</div>
          <div className="rt-quote">▸ {tc.argv_or_target}</div>
          {(tc.pre_sha256 || tc.post_sha256) && (
            <>
              <div className="rt-subsec">DIGESTS</div>
              <div className="rt-kv">
                {tc.pre_sha256 && <KV k="PRE SHA-256" v={<ShaChip sha={tc.pre_sha256} k="pre sha" />} />}
                {tc.post_sha256 && <KV k="POST SHA-256" v={<ShaChip sha={tc.post_sha256} k="post sha" />} />}
              </div>
            </>
          )}
          <Note>{tc.summary}</Note>
        </div>
      )
    }

    case 'policy': {
      const run = lookupRun(t.runId)
      const pd = run?.policy.find((p) => p.id === t.polId)
      if (!run || !pd) return <Empty>POLICY RECORD NOT FOUND.</Empty>
      return (
        <div>
          <Big tone={pd.decision === 'STATUS_APPROVED' ? 'green' : 'red'}>{pd.decision}</Big>
          <div className="rt-kv">
            <KV k="PERMISSION" v={pd.permission} />
            <KV k="RISK" v={<Risk v={pd.risk_score} />} />
            <KV k="HUMAN GATE" v={pd.requires_human_gate ? 'REQUIRED' : 'NOT REQUIRED'} />
            {pd.anti_goal_match && <KV k="ANTI-GOAL MATCH" v={pd.anti_goal_match.toUpperCase()} tone="red" />}
            <KV k="AT" v={pd.at.replace('T', ' ')} />
            <KV k="LEDGER" v={<Tag tone="bright">JOURNALED BEFORE DECISION</Tag>} />
          </div>
          <div className="rt-subsec">PROPOSED</div>
          <div className="rt-quote">▸ {pd.proposed}</div>
          <div className="rt-subsec">REASON</div>
          <p>{pd.reason}</p>
        </div>
      )
    }

    case 'file': {
      const run = lookupRun(t.runId)
      const f = run?.workspace.files.find((x) => x.path === t.path)
      if (!run || !f) return <Empty>FILE NOT FOUND.</Empty>
      return (
        <div>
          <Big>{f.status.toUpperCase()}</Big>
          <div className="rt-kv">
            <KV k="PATH" v={f.path} />
            <KV k="CHANGES" v={`+${f.additions} ADDITIONS · −${f.deletions} DELETIONS`} />
            <KV k="SIZE" v={fmtBytes(f.size_bytes)} />
            <KV k="SHA-256" v={<ShaChip sha={f.sha256} k="file sha" />} />
          </div>
          <Note>DISCOVERED BY THE T1 OBSERVE SWEEP — A FILE DELTA IS NEVER UPGRADED TO A TOOL CALL.</Note>
        </div>
      )
    }

    case 'test': {
      const run = lookupRun(t.runId)
      const test = run?.tests.find((x) => x.name === t.name)
      if (!run || !test) return <Empty>TEST ROW NOT FOUND.</Empty>
      return (
        <div>
          <Big tone={test.state === 'pass' ? 'green' : 'red'}>{test.state.toUpperCase()}</Big>
          <div className="rt-kv">
            <KV k="NAME" v={test.name} />
            <KV k="DURATION" v={fmtMs(test.duration_ms)} />
            <KV k="SOURCE" v={test.source.toUpperCase()} tone={test.source === 'asserted' ? 'bright' : undefined} />
            <KV k="TIER" v={test.tier ?? '— NONE CLAIMED (ASSERTED)'} />
          </div>
          {test.note && <Note>{test.note}</Note>}
          {test.source === 'asserted' && <Note>* OPERATOR-ASSERTED, NOT WITNESSED.</Note>}
        </div>
      )
    }

    case 'bsec': {
      const run = lookupRun(t.runId)
      const sec = run?.bundle?.sections.find((s) => s.name === t.name)
      if (!run || !sec) return <Empty>BUNDLE SECTION NOT FOUND.</Empty>
      return (
        <div>
          <Big>{sec.name.toUpperCase()}</Big>
          <div className="rt-kv">
            <KV k="SHA-256" v={<ShaChip sha={sec.sha256} k="section sha" />} />
            <KV k="BYTES" v={fmtBytes(sec.bytes)} />
            <KV k="ROWS" v={String(sec.rows)} />
          </div>
          <Note>{sec.summary}</Note>
        </div>
      )
    }

    case 'check': {
      const run = lookupRun(t.runId)
      const chk = run?.bundle?.verification.checks.find((c) => c.name === t.name)
      if (!run || !chk) return <Empty>CHECK NOT FOUND.</Empty>
      return (
        <div>
          <Big tone={chk.ok ? 'green' : 'red'}>{chk.ok ? 'PASS' : 'FAIL'}</Big>
          <div className="rt-kv">
            <KV k="CHECK" v={chk.name.toUpperCase()} />
            <KV k="DETAIL" v={chk.detail} />
          </div>
        </div>
      )
    }

    case 'report': {
      const run = lookupRun(t.runId)
      const item = run?.bundle?.report.find((r) => r.n === t.n)
      if (!run || !item) return <Empty>REPORT ITEM NOT FOUND.</Empty>
      return (
        <div>
          <Big>ITEM {String(item.n).padStart(2, '0')}</Big>
          <div className="rt-kv">
            <KV k="LABEL" v={item.label} />
            <KV k="VALUE" v={item.value} />
            <KV k="PROVENANCE" v={item.provenance.toUpperCase()} />
            <KV k="PRESENT" v={item.present ? 'YES' : `NO — ${item.absence_reason ?? ''}`} />
          </div>
        </div>
      )
    }

    case 'attention': {
      const a = ATTENTION.find((x) => x.id === t.id)
      if (!a) return <Empty>ATTENTION ITEM NOT FOUND.</Empty>
      const sev = a.severity === 'critical' ? '!!! CRITICAL' : a.severity === 'warning' ? '!! WARNING' : '! INFO'
      return (
        <div>
          <Big>{sev}</Big>
          <p>{a.title}</p>
          <Note>{a.detail}</Note>
          <div className="rt-kv">
            <KV k="AT" v={a.at.replace('T', ' ')} />
            {a.run_id && <KV k="RUN" v={a.run_id} />}
          </div>
        </div>
      )
    }

    case 'workspace': {
      const w = WORKSPACES.find((x) => x.path === t.path)
      if (!w) return <Empty>WORKSPACE NOT FOUND.</Empty>
      return (
        <div>
          <Big>{w.label.toUpperCase()}</Big>
          <div className="rt-kv">
            <KV k="PATH" v={w.path} />
            <KV k="RUNS" v={`${w.runs}`} />
            <KV k="OPEN ATTENTION" v={String(w.open_attention)} tone={w.open_attention > 0 ? 'bright' : undefined} />
            <KV k="LAST ACTIVITY" v={w.last_activity.replace('T', ' ')} />
          </div>
        </div>
      )
    }

    case 'agent': {
      const a = AGENTS.find((x) => x.role === t.role)
      if (!a) return <Empty>AGENT NOT FOUND.</Empty>
      return (
        <div>
          <Big>{a.role.toUpperCase()}</Big>
          <div className="rt-kv">
            <KV k="KIND" v={<Tag tone="bright">{a.kind.toUpperCase()}</Tag>} />
          </div>
          <p>{a.description}</p>
        </div>
      )
    }

    case 'mandate': {
      const run = lookupRun(t.runId)
      if (!run) return <Empty>MANDATE NOT FOUND.</Empty>
      const m = run.mandate
      return (
        <div>
          <Big>{m.id}</Big>
          <div className="rt-kv">
            <KV k="BASIS" v={m.basis.toUpperCase()} tone={m.basis === 'inferred' ? 'bright' : undefined} />
            <KV k="IDENTITY ASSURANCE" v="ASSERTED" />
            <KV k="REQUESTER" v={`${m.requester_asserted.kind} · ${m.requester_asserted.id}`} />
            <KV k="POLICY" v={`${m.policy.label}`} />
            <KV k="POLICY SHA-256" v={<ShaChip sha={m.policy.sha256} k="policy sha" />} />
            <KV k="SCOPE" v={`${m.scope.workspace} · ${m.scope.permission_mode}`} />
            <KV k="BUDGET" v={`${fmtNum(m.scope.budget.tokens)} TOKENS · ${m.scope.budget.wall_clock_minutes} MIN`} />
          </div>
          <p className="rt-flagline">NOTE: ASSERTED ≠ AUTHENTICATED</p>
          {m.basis === 'inferred' && <Note>BASIS: INFERRED — NO AUTHORITY WAS RECORDED.</Note>}
        </div>
      )
    }

    case 'approval': {
      const a: ApprovalView = t.entry
      const word =
        a.decision === 'approved' ? 'APPROVED' : a.decision === 'changes_requested' ? 'CHANGES REQUESTED' : 'REJECTED'
      return (
        <div>
          <Big tone={a.decision === 'approved' ? 'green' : undefined}>{word}</Big>
          <div className="rt-kv">
            <KV k="APPROVER" v={`${a.approver} (ASSERTED)`} />
            <KV k="AT" v={a.at.replace('T', ' ')} />
            <KV k="RUN" v={a.runId} />
            <KV k="KIND" v={a.session ? <Tag tone="bright">SESSION · MOCK</Tag> : 'BUNDLE ROW'} />
          </div>
          <p>{a.note}</p>
          <Note>APPROVER IDENTITY IS ASSERTED, NEVER AUTHENTICATED.</Note>
        </div>
      )
    }

    case 'find': {
      return <FindBody q={t.q} />
    }
  }
}

// ── helpers ────────────────────────────────────────────────────────────────

function tierLabelFor(tc: { tier: string }): string {
  return tc.tier === 'T2' ? 'T2·MEDIATED' : 'T1·OBSERVED'
}

function RunDetail({ run, children }: { run: Run; children: ReactNode }) {
  return (
    <div>
      <Big>
        <StatusGlyph status={run.status} /> {STATUS_WORD[run.status]} · {run.id.toUpperCase()}
      </Big>
      <div className="rt-dim rt-sub">{run.label}</div>
      {children}
    </div>
  )
}

function RunNavButtons({ runId, hasBundle }: { runId: string; hasBundle: boolean }) {
  const sys = useRt()
  return (
    <div className="rt-btnrow">
      <button
        type="button"
        className="rt-btn"
        onClick={() => {
          sys.setRunId(runId)
          sys.goSection('run')
          sys.inspect({ t: 'run', runId })
        }}
      >
        VIEW EXECUTION (F2)
      </button>
      {hasBundle && (
        <button
          type="button"
          className="rt-btn"
          onClick={() => {
            sys.setRunId(runId)
            sys.goSection('evidence')
            sys.inspect({ t: 'run', runId })
          }}
        >
          VIEW EVIDENCE (F3)
        </button>
      )}
    </div>
  )
}

function FindBody({ q }: { q: string }) {
  const sys = useRt()
  const needle = q.toLowerCase()
  const runHits = RUNS.filter((r) => `${r.id} ${r.label} ${r.task.goal} ${r.summary}`.toLowerCase().includes(needle))
  const evHits: { run: Run; seq: number; type: string; summary: string; at: string }[] = []
  for (const r of RUNS) {
    for (const ev of r.events) {
      if (evHits.length >= 24) break
      if (`${ev.event_type} ${ev.summary}`.toLowerCase().includes(needle)) {
        evHits.push({ run: r, seq: ev.seq, type: ev.event_type, summary: ev.summary, at: ev.recorded_at })
      }
    }
  }
  return (
    <div>
      <div className="rt-dim">QUERY · "{q}"</div>
      <div className="rt-subsec">RUNS · {runHits.length}</div>
      <div className="rt-rows">
        {runHits.map((r) => (
          <button
            key={r.id}
            type="button"
            className="rt-row rt-row--find"
            onClick={() => {
              sys.setRunId(r.id)
              sys.inspect({ t: 'run', runId: r.id })
            }}
          >
            <span>
              <StatusGlyph status={r.status} />
            </span>
            <span className="rt-bright">{r.id}</span>
            <span className="rt-ellip">{r.label}</span>
          </button>
        ))}
        {runHits.length === 0 && <p className="rt-empty">NO RUN MATCHES.</p>}
      </div>
      <div className="rt-subsec">EVENTS · {evHits.length}{evHits.length >= 24 ? ' (CAPPED AT 24)' : ''}</div>
      <div className="rt-rows">
        {evHits.map((h) => (
          <button
            key={`${h.run.id}-${h.seq}`}
            type="button"
            className="rt-row rt-row--find"
            onClick={() => {
              sys.setRunId(h.run.id)
              sys.inspect({ t: 'event', runId: h.run.id, seq: h.seq })
            }}
          >
            <span className="rt-dim">{fmtT(h.at)}</span>
            <span className="rt-bright">{h.run.id}</span>
            <span className="rt-dim rt-ellip">
              {h.type} — {h.summary}
            </span>
          </button>
        ))}
        {evHits.length === 0 && <p className="rt-empty">NO EVENT MATCHES.</p>}
      </div>
    </div>
  )
}

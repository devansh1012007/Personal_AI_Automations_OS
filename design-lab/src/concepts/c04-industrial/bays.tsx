// ─────────────────────────────────────────────────────────────────────────────
// c04-industrial — the five panel bays (stations)
// OVERVIEW · EXECUTION · EVIDENCE · RECOVERY · AUTHORITY
// All data from the shared seeded scenario; every estimate marked MOCK.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useRef, useState } from 'react'
import type { EvidenceBundle, Run, RunScenarioStatus } from '../../data/types'
import { AGENTS, ATTENTION, WORKSPACES, primaryRun } from '../../data/scenario'
import {
  MOCK_PEAK_RSS_MB, MOCK_TOKENS_USED, NO_BUNDLE_NOTE, VERIFY_TONE, WORKSPACE_WRITE_MATRIX,
  eventClass, fmtBytes, fmtDur, fmtInt, fmtStamp, fmtTime, groupTests, isAlarmEvent, parseDiff,
  prefersReducedMotion, runWallTiles, shortHash, terminalPhase,
  type BayId, type DecisionEntry, type MockApproval, type Tone,
} from './derive'
import {
  BreakerColumn, ChainDiagram, Counter, Gauge, GuardedSwitch, HeavyBtn, Honesty, Led, Note, Panel,
  PhaseSequencer, PushBtn, RiskMeter, ScrollX, ShaChip, SpecRow, StripChart, Tile, Toggle, ToolRow,
} from './parts'

// ═══════════════════════════════════ OVERVIEW ═══════════════════════════════

const FILTER_LABEL: Record<RunScenarioStatus, string> = {
  committed: 'COMMITTED',
  blocked: 'BLOCKED',
  recovered: 'RECOVERED',
  incomplete: 'INCOMPLETE',
  unknown: 'UNKNOWN',
}

const SEV_TILE: Record<string, { label: string; tone: Tone }> = {
  critical: { label: 'CRITICAL', tone: 'red' },
  warning: { label: 'WARNING', tone: 'amber' },
  info: { label: 'INFO', tone: 'lime' },
}

const SEV_ORDER: Record<string, number> = { critical: 0, warning: 1, info: 2 }

const RUN_BAY: Record<string, BayId> = {
  'run-5b6f30': 'RECOVERY',
  'run-e8d92b': 'EVIDENCE',
  'run-c447a1': 'RECOVERY',
  'run-91bd0e': 'AUTHORITY',
}

const KIND_TONE: Record<string, Tone> = { deterministic: 'lime', model: 'amber', observer: 'white' }

export function OverviewBay({
  runs, selectedId, onSelect, onOpen, statusMask, onMask,
}: {
  runs: Run[]
  selectedId: string
  onSelect: (id: string) => void
  onOpen: (id: string, bay: BayId) => void
  statusMask: Record<RunScenarioStatus, boolean>
  onMask: (s: RunScenarioStatus, v: boolean) => void
}) {
  const visible = runs.filter((r) => statusMask[r.status])
  const attention = [...ATTENTION].sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity])

  return (
    <div className="in-bay">
      <Panel code="A1" title="Annunciator Wall" note="ALL LINEAGES · STATUS / VERIFY / POLICY" span={8}>
        <div className="in-filterrack" role="group" aria-label="Status filter toggles">
          {(Object.keys(FILTER_LABEL) as RunScenarioStatus[]).map((s) => (
            <Toggle
              key={s}
              on={statusMask[s]}
              onToggle={(v) => onMask(s, v)}
              label={FILTER_LABEL[s]}
              hint={`SHOW ${FILTER_LABEL[s]} LINEAGES`}
            />
          ))}
        </div>
        <div className="in-annwall">
          {visible.map((r) => {
            const t = runWallTiles(r)
            return (
              <button
                key={r.id}
                type="button"
                className="in-anngrp"
                data-selected={r.id === selectedId || undefined}
                onClick={() => onOpen(r.id, 'EXECUTION')}
                aria-label={`Open ${r.id} — ${r.label} — in the Execution bay. Status ${t.status.label}, verification ${t.verify.label}, policy ${t.policy.label}.`}
              >
                <span className="in-anngrp__head">
                  <span className="in-anngrp__id">{r.id}</span>
                  <span className="in-anngrp__n">{r.events.length} EV</span>
                </span>
                <span className="in-anngrp__tiles">
                  <Tile small label={t.status.label} tone={t.status.tone} sub="STATUS" />
                  <Tile small label={t.verify.label} tone={t.verify.tone} sub="VERIFY" />
                  <Tile small label={t.policy.label} tone={t.policy.tone} sub="POLICY" />
                </span>
                <span className="in-anngrp__cap">{r.label}</span>
              </button>
            )
          })}
          {!visible.length && (
            <div className="in-screen in-empty">ALL LINEAGES MASKED — ENABLE AT LEAST ONE STATUS FILTER</div>
          )}
        </div>
        <Note>CLICK A GROUP TO OPEN THAT LINEAGE IN THE EXECUTION BAY</Note>
      </Panel>

      <Panel code="A2" title="Run Select" note="BREAKER COLUMN · ONE ENGAGED" span={4}>
        <BreakerColumn runs={visible} selectedId={selectedId} onSelect={onSelect} />
        <Note>ARROW UP / DOWN MOVES THE ENGAGED BREAKER</Note>
      </Panel>

      <Panel code="A3" title="Attention Queue" note="OPEN ITEMS · SEVERITY FIRST" span={4}>
        <div className="in-attlist">
          {attention.map((a) => {
            const sev = SEV_TILE[a.severity]
            const bay = a.run_id ? RUN_BAY[a.run_id] ?? 'EXECUTION' : 'EXECUTION'
            const body = (
              <>
                <span className="in-attrow__head">
                  <Tile small label={sev.label} tone={sev.tone} />
                  <span className="in-attrow__meta">{fmtStamp(a.at)}{a.run_id ? ` · ${a.run_id}` : ''}</span>
                </span>
                <span className="in-attrow__title">{a.title}</span>
                <span className="in-attrow__detail">{a.detail}</span>
                <span className="in-attrow__goto">OPEN IN {bay} BAY →</span>
              </>
            )
            return a.run_id ? (
              <button key={a.id} type="button" className="in-attrow" onClick={() => onOpen(a.run_id!, bay)}>
                {body}
              </button>
            ) : (
              <div key={a.id} className="in-attrow">{body}</div>
            )
          })}
        </div>
      </Panel>

      <Panel code="A4" title="Workspace Registry" note="JAILS UNDER MANAGEMENT" span={4}>
        <div className="in-wslist">
          {WORKSPACES.map((w) => (
            <div className="in-wsrow" key={w.path}>
              <span className="in-wsrow__led"><Led tone={w.open_attention > 0 ? 'amber' : 'off'} size="sm" /></span>
              <span className="in-wsrow__main">
                <span className="in-wsrow__lab">{w.label}</span>
                <span className="in-wsrow__path">{w.path}</span>
              </span>
              <span className="in-wsrow__meta">
                {w.runs} RUNS · ATTN {w.open_attention}
                <br />
                LAST {fmtStamp(w.last_activity)}
              </span>
            </div>
          ))}
        </div>
        <Note>AMBER LAMP — OPEN ATTENTION ITEMS AGAINST THE JAIL</Note>
      </Panel>

      <Panel code="A5" title="System Line" note="AGENT MODULES" span={4}>
        <div className="in-modlist">
          {AGENTS.map((a) => (
            <div className="in-mod" key={a.role}>
              <span className="in-mod__led">
                <Led tone={KIND_TONE[a.kind] ?? 'off'} size="sm" />
                <span className="in-mod__kind">{a.kind.toUpperCase()}</span>
              </span>
              <span className="in-mod__body">
                <span className="in-mod__role">{a.role}</span>
                <span className="in-mod__desc">{a.description}</span>
              </span>
            </div>
          ))}
        </div>
        <Note>MODEL MODULES PROPOSE — DETERMINISTIC POLICY DECIDES</Note>
      </Panel>

      <Panel code="A6" title="Budget &amp; Pressure" note="PRIMARY LINEAGE · MOCK ESTIMATES — NOT RUNTIME TELEMETRY" span={12}>
        <div className="in-gaugerow">
          <Gauge
            label="TOKEN BUDGET" unit="TOK"
            value={MOCK_TOKENS_USED[primaryRun.id] ?? 0}
            max={primaryRun.mandate.scope.budget.tokens}
            mock
          />
          <Gauge
            label="WALL CLOCK" unit="MIN"
            value={primaryRun.duration_ms / 60_000}
            max={primaryRun.mandate.scope.budget.wall_clock_minutes}
            mock
          />
          <Gauge
            label="SANDBOX RSS PEAK" unit="MB"
            value={MOCK_PEAK_RSS_MB[primaryRun.id] ?? 0}
            max={primaryRun.sandbox.memory_mb}
            mock
          />
          <div className="in-gaugeside">
            <Counter k="BUDGET (MANDATE)" v={`${fmtInt(primaryRun.mandate.scope.budget.tokens)} TOK · ${primaryRun.mandate.scope.budget.wall_clock_minutes} MIN`} />
            <Counter k="MEM CAP (SPAWN)" v={`${fmtInt(primaryRun.sandbox.memory_mb)} MB · ${primaryRun.sandbox.cpu_cores} CORES`} />
            <Counter k="TOKENS USED (MOCK)" v={fmtInt(MOCK_TOKENS_USED[primaryRun.id] ?? 0)} tone="amber" />
            <Counter k="LEDGER EVENTS" v={fmtInt(primaryRun.events.length)} />
            <Note>USED VALUES ARE DERIVED PLAUSIBLY FROM THE SEEDED LEDGER — THE RUNTIME IS NOT CONNECTED</Note>
          </div>
        </div>
      </Panel>
    </div>
  )
}

// ═══════════════════════════════════ EXECUTION ══════════════════════════════

type LogFilter = 'ALL' | 'LIFECYCLE' | 'TOOL' | 'POLICY'

function useEventReplay(runId: string, total: number) {
  const [revealed, setRevealed] = useState(0)
  const [running, setRunning] = useState(true)
  useEffect(() => {
    setRevealed(0)
    setRunning(true)
  }, [runId])
  useEffect(() => {
    if (!running || revealed >= total) return
    const t = window.setTimeout(() => setRevealed((r) => r + 1), 240)
    return () => window.clearTimeout(t)
  }, [running, revealed, total])
  return { revealed, running, setRunning }
}

function EventLogScreen({ run }: { run: Run }) {
  const [filter, setFilter] = useState<LogFilter>('ALL')
  const { revealed, running, setRunning } = useEventReplay(run.id, run.events.length)
  const boxRef = useRef<HTMLDivElement>(null)

  const events = useMemo(
    () => run.events.filter((e) => filter === 'ALL' || eventClass(e) === filter),
    [run, filter],
  )
  const shown = events.filter((e) => e.seq <= revealed)

  useEffect(() => {
    if (running && boxRef.current) boxRef.current.scrollTop = boxRef.current.scrollHeight
  }, [revealed, running])

  const total = run.events.length
  const live: { label: string; tone: Tone; blink?: boolean } =
    revealed >= total
      ? { label: 'END OF LEDGER', tone: 'lime' }
      : running
        ? { label: 'REPLAY', tone: 'lime', blink: true }
        : { label: 'FROZEN', tone: 'amber' }

  return (
    <div className="in-evlog">
      <div className="in-evlog__ctl">
        <div className="in-pbtnrow" role="group" aria-label="Event log filter">
          {(['ALL', 'LIFECYCLE', 'TOOL', 'POLICY'] as LogFilter[]).map((f) => (
            <PushBtn key={f} pressed={filter === f} onClick={() => setFilter(f)} ariaLabel={`Show ${f.toLowerCase()} events`}>
              {f}
            </PushBtn>
          ))}
        </div>
        <Toggle on={running} onToggle={setRunning} label="STREAM" hint="SWITCH OFF TO FREEZE THE REPLAY" />
      </div>
      <div className="in-evlog__status">
        <Tile small label={live.label} tone={live.tone} blink={live.blink} />
        <span className="in-evlog__count">REVEALED {Math.min(revealed, total)} / {total} · JOURNALED HASH-CHAINED</span>
      </div>
      <div className="in-screen in-logscreen" ref={boxRef}>
        {shown.map((e) => (
          <div className="in-evrow" data-alarm={isAlarmEvent(e) || undefined} key={e.event_id}>
            <span className="in-evrow__seq">#{String(e.seq).padStart(2, '0')}</span>
            <span className="in-evrow__time">{fmtTime(e.recorded_at)}</span>
            <span className="in-evrow__type">{e.event_type}</span>
            <span className="in-evrow__summary" title={e.detail ?? e.summary}>{e.summary}</span>
          </div>
        ))}
        {!shown.length && <div className="in-empty">NO EVENTS UNDER THIS FILTER YET — REPLAY {running ? 'RUNNING' : 'FROZEN'}</div>}
      </div>
      <Note>LEDGER REPLAY (MOCK) — THE LEDGER IS TRUTH · QUEUES AND PROJECTIONS ARE DERIVED STATE</Note>
    </div>
  )
}

export function ExecutionBay({ run }: { run: Run }) {
  const final = terminalPhase(run)
  const maxDur = Math.max(...run.toolCalls.map((c) => c.duration_ms ?? 0), 1)
  const peak = MOCK_PEAK_RSS_MB[run.id] ?? 0
  const lastPhaseNote = run.phases[run.phases.length - 1].note

  return (
    <div className="in-bay">
      <Panel code="B1" title="Mandate Plate" note={`ENGRAVED SPEC · ${run.mandate.id}`} span={4}>
        <div className="in-mandatehead">
          <span className="in-mandatehead__id">{run.mandate.id}</span>
          <Tile
            small
            label={run.mandate.basis.toUpperCase()}
            tone={run.mandate.basis === 'explicit' ? 'lime' : 'amber'}
            sub="BASIS"
          />
        </div>
        {run.mandate.basis !== 'explicit' && <Honesty>no authority was recorded</Honesty>}
        <SpecRow k="REQUESTER (ASSERTED)" v={`${run.mandate.requester_asserted.id} · ${run.mandate.requester_asserted.kind}`} />
        <SpecRow k="IDENTITY ASSURANCE" v="Asserted" />
        <SpecRow k="POLICY PROFILE" v={run.mandate.policy.label} />
        <SpecRow k="POLICY SHA-256" v={shortHash(run.mandate.policy.sha256)} />
        <SpecRow k="WORKSPACE" v={run.mandate.scope.workspace} />
        <SpecRow k="PERMISSION MODE" v={run.mandate.scope.permission_mode} />
        <SpecRow k="BUDGET" v={`${fmtInt(run.mandate.scope.budget.tokens)} TOK · ${run.mandate.scope.budget.wall_clock_minutes} MIN`} />
        <div className="in-screen in-goal">{run.task.goal}</div>
        <Note>HARNESS {run.task.harness} {run.task.harness_version} · MODALITY {run.task.modality}</Note>
      </Panel>

      <Panel code="B2" title="Sandbox Confinement" note="ENFORCED AT SPAWN" span={4}>
        <div className="in-conf">
          <Tile small label="SUBPROCESS" tone="lime" sub="BACKEND" />
          <Tile small label={run.sandbox.isolation} tone="lime" sub="ISOLATION" />
          <Tile small label="NETWORK DENIED" tone="lime" sub="LOCKED" />
        </div>
        <SpecRow k="MEMORY CAP" v={`${fmtInt(run.sandbox.memory_mb)} MB`} />
        <SpecRow k="CPU" v={`${run.sandbox.cpu_cores} CORES`} />
        <SpecRow k="TIMEOUT" v={`${fmtInt(run.sandbox.timeout_seconds)} S`} />
        <SpecRow k="WORKSPACE JAIL" v={run.sandbox.workspace_jail} />
        <Gauge label="PEAK RSS" unit="MB" value={peak} max={run.sandbox.memory_mb} mock />
      </Panel>

      <Panel code="B3" title="Phase Sequencer" note="LIFECYCLE LAMPS" span={4}>
        <PhaseSequencer run={run} />
        <div className="in-seqfoot">
          <Tile key={run.id} small label={final.phase} tone={final.tone} sub="TERMINAL STATE" flash />
          <span className="in-seqfoot__dur">DURATION {fmtDur(run.duration_ms)}</span>
        </div>
        {lastPhaseNote && <Honesty>{lastPhaseNote}</Honesty>}
      </Panel>

      <Panel code="B4" title="Tool Call Readout" note="LEDGER JOURNAL" span={6}>
        <Note>T2 = Mediated (T2) · T1 = Observed (T1) · OUTCOMES: ALLOW / DENY / ASK</Note>
        <div className="in-tcol">
          {run.toolCalls.map((c) => (
            <ToolRow key={c.id} call={c} maxDur={maxDur} />
          ))}
        </div>
        <Note>THERMOMETER SCALE 0–{fmtDur(maxDur)} · PRE/POST DIGESTS RECORDED FOR MUTATIONS</Note>
      </Panel>

      <Panel code="B5" title="Policy Decisions" note="DETERMINISTIC · MODEL-FREE" span={6}>
        {run.policy.map((p) => {
          const denied = p.decision === 'STATUS_BLOCKED'
          return (
            <div className="in-decision" key={p.id}>
              <div className="in-decision__head">
                <Tile small label={denied ? `DENIED · ${p.permission}` : `CLEARED · ${p.permission}`} tone={denied ? 'red' : 'lime'} />
                {p.requires_human_gate && <Tile small label="HUMAN GATE REQ" tone="amber" />}
                <span className="in-decision__at">{fmtStamp(p.at)} · {p.id}</span>
              </div>
              <RiskMeter value={p.risk_score} />
              <div className="in-screen in-decision__proposed">PROPOSED — {p.proposed}</div>
              {p.anti_goal_match && <div className="in-antigoal">ANTI-GOAL MATCH — {p.anti_goal_match}</div>}
              <div className="in-screen in-decision__reason">{p.reason}</div>
              <span className="in-tag">JOURNALED BEFORE DECISION</span>
            </div>
          )
        })}
        <Honesty>A denial proves the proxy said no. It does not prove what the harness would have done outside the proxy.</Honesty>
      </Panel>

      <Panel code="B6" title="Event Log" note="SCROLLING SCREEN · NEWEST VISIBLE" span={7}>
        <EventLogScreen run={run} />
      </Panel>

      <Panel code="B7" title="Event Density" note="STRIP CHART" span={5}>
        <ScrollX label="Event density strip chart">
          <StripChart run={run} />
        </ScrollX>
      </Panel>
    </div>
  )
}

// ═══════════════════════════════════ EVIDENCE ═══════════════════════════════

function VerifyConsole({ bundle }: { bundle: EvidenceBundle }) {
  const checks = bundle.verification.checks
  const [lit, setLit] = useState(0)
  const [running, setRunning] = useState(false)
  const done = !running && lit >= checks.length && lit > 0

  useEffect(() => {
    if (!running) return
    if (lit >= checks.length) {
      setRunning(false)
      return
    }
    const t = window.setTimeout(() => setLit((l) => l + 1), 180)
    return () => window.clearTimeout(t)
  }, [running, lit, checks.length])

  const status = running
    ? `CHECK ${Math.min(lit + 1, checks.length)}/${checks.length} — ${checks[Math.min(lit, checks.length - 1)].name.toUpperCase()}`
    : done
      ? `STATE ${bundle.verification.state} · EXIT ${bundle.verification.exit_code} · ${bundle.verification.verified_at}`
      : 'CONSOLE IDLE — PRESS RUN VERIFY (MOCK)'

  return (
    <div className="in-vconsole">
      <div className="in-vconsole__tiles">
        {checks.map((c, i) => {
          const on = i < lit
          return (
            <Tile
              key={c.name}
              small
              label={c.name.toUpperCase()}
              tone={on ? (c.ok ? 'lime' : 'red') : 'off'}
              sub={on ? (c.ok ? 'PASS' : 'FAIL') : 'PENDING'}
              flash={on}
            />
          )
        })}
        <Tile
          label={done ? bundle.verification.state : running ? 'RUNNING' : 'IDLE'}
          tone={done ? VERIFY_TONE[bundle.verification.state] ?? 'white' : running ? 'white' : 'off'}
          sub="STATE"
          flash={done}
        />
      </div>
      <div className="in-vconsole__foot">
        <HeavyBtn tone="lime" disabled={running} onClick={() => { setLit(0); setRunning(true) }}>
          RUN VERIFY (MOCK)
        </HeavyBtn>
        <span className="in-vconsole__status" role="status" aria-live="polite">{status}</span>
      </div>
      <div className="in-vconsole__details">
        {checks.map((c, i) => {
          const on = i < lit
          return (
            <div className="in-vcdetail" key={c.name} data-on={on || undefined}>
              <Led tone={on ? (c.ok ? 'lime' : 'red') : 'off'} size="sm" />
              <span className="in-vcdetail__name">{c.name.toUpperCase()}</span>
              <span className="in-vcdetail__text">{on ? c.detail : '— pending —'}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function EvidenceBay({ run }: { run: Run }) {
  const b = run.bundle
  const [target, setTarget] = useState<string | null>(null)
  const diffRef = useRef<HTMLDivElement>(null)
  const blockRefs = useRef(new Map<string, HTMLDivElement | null>())

  if (!b) {
    return (
      <div className="in-bay">
        <Panel code="C0" title="No Attested Bundle" note={run.id} span={12}>
          <div className="in-nobundle">
            <Tile label="NOT ATTESTED" tone="white" sub="NO BUNDLE FOR THIS LINEAGE" />
            <div className="in-screen in-nobundle__note">
              {NO_BUNDLE_NOTE[run.status] ?? 'No attested evidence bundle exists for this lineage.'}
            </div>
            <Honesty>{run.caveat}</Honesty>
          </div>
        </Panel>
      </div>
    )
  }

  const blocks = parseDiff(run.workspace.diff)

  const jump = (path: string) => {
    setTarget(path)
    const el = blockRefs.current.get(path)
    const box = diffRef.current
    if (el && box) {
      box.scrollTo({ top: Math.max(el.offsetTop - 10, 0), behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
    }
  }

  return (
    <div className="in-bay">
      <Panel code="C1" title="Changed Files" note={`MANIFEST · ${run.workspace.files.length} PATHS`} span={5}>
        <ScrollX label="Changed files manifest">
          <table className="in-table">
            <thead>
              <tr>
                <th>Path</th><th>St</th><th>+Add</th><th>−Del</th><th>Size</th><th>SHA-256</th>
              </tr>
            </thead>
            <tbody>
              {run.workspace.files.map((f) => (
                <tr key={f.path} data-target={f.path === target || undefined}>
                  <td>
                    <button
                      type="button"
                      className="in-filelink"
                      onClick={() => jump(f.path)}
                      aria-label={`Show ${f.path} in the diff printout`}
                    >
                      {f.path}
                    </button>
                  </td>
                  <td>{f.status.toUpperCase()}</td>
                  <td className="in-pos">+{f.additions}</td>
                  <td className="in-neg">−{f.deletions}</td>
                  <td>{fmtBytes(f.size_bytes)}</td>
                  <td><ShaChip sha={f.sha256} /></td>
                </tr>
              ))}
              {!run.workspace.files.length && (
                <tr><td colSpan={6}>NO FILE CHANGES RECORDED</td></tr>
              )}
            </tbody>
          </table>
        </ScrollX>
        <Note>
          CLICK A PATH TO JUMP THE PRINTOUT · GIT HEAD {run.workspace.git.head_after.slice(0, 8)} ·
          WORKTREE {run.workspace.git.dirty ? 'DIRTY' : 'CLEAN'} · {run.workspace.git.commits} COMMITS
        </Note>
      </Panel>

      <Panel code="C2" title="Diff Printout" note="UNIFIED DIFF · SIGNED INTO SECTION ‘diff’" span={7}>
        <div className="in-screen in-diff" ref={diffRef}>
          {blocks.map((blk) => (
            <div
              key={blk.path}
              ref={(el) => { blockRefs.current.set(blk.path, el) }}
              className={`in-diffblock${blk.path === target ? ' in-diffblock--target' : ''}`}
            >
              {blk.lines.map((l, i) => (
                <div key={i} className={`in-dl in-dl--${l.t}`}>{l.text || ' '}</div>
              ))}
            </div>
          ))}
          {!blocks.length && <div className="in-empty">— NO DIFF RECORDED —</div>}
        </div>
        <Note>PRINTOUT — RED ROWS REMOVED · LIME ROWS ADDED · AMBER HUNK HEADERS</Note>
      </Panel>

      <Panel code="C3" title="Test Bench" note="PASS/FAIL LAMPS · SOURCE TAGS ALWAYS SHOWN" span={6}>
        <div className="in-tbench">
          <div className="in-tbench__tally">{b.observed_tests} Observed · {b.asserted_tests} Asserted</div>
          {groupTests(run.tests).map((g) => (
            <div className="in-tgroup" key={g.name}>
              <div className="in-tgroup__head">
                <span className="in-tgroup__name">{g.name}</span>
                <span className="in-tgroup__tally">{g.pass} PASS · {g.fail} FAIL</span>
              </div>
              {g.tests.map((t, i) => (
                <div className="in-test" key={i}>
                  <Led tone={t.state === 'pass' ? 'lime' : 'red'} size="sm" />
                  <span className="in-test__name">{t.name}</span>
                  <span className="in-test__src">{t.source === 'observed' ? `Observed (${t.tier})` : 'Asserted'}</span>
                  <span className="in-test__dur">{t.duration_ms ? fmtDur(t.duration_ms) : '—'}</span>
                  {t.note && <span className="in-test__note">{t.note}</span>}
                </div>
              ))}
            </div>
          ))}
          {!run.tests.length && <div className="in-screen in-empty">NO TEST ROWS RECORDED FOR THIS LINEAGE</div>}
        </div>
        <Honesty>Passing tests do not establish correctness — they are evidence of what ran, with exact exit statuses.</Honesty>
      </Panel>

      <Panel code="C4" title="Bundle Vault" note={`${b.bundle_id} · ${b.schema}`} span={6}>
        <div className="in-vault">
          {b.sections.map((s) => (
            <div className="in-vplate" key={s.name}>
              <span className="in-vplate__name">{s.name.toUpperCase()}</span>
              <span className="in-vplate__sha"><ShaChip sha={s.sha256} /></span>
              <span className="in-vplate__meta">{fmtBytes(s.bytes)} · {s.rows} ROWS</span>
              <span className="in-vplate__sum">{s.summary}</span>
            </div>
          ))}
        </div>
        <ScrollX label="Bundle section chain diagram">
          <ChainDiagram sections={b.sections} root={b.chain_root} />
        </ScrollX>
        <SpecRow k="CREATED" v={b.created_at} />
        <SpecRow k="LOCATION" v={b.location} />
      </Panel>

      <Panel code="C5" title="Verification Console" note="OFFLINE VERIFIER · §6.3" span={7}>
        <VerifyConsole bundle={b} />
      </Panel>

      <Panel code="C6" title="Signature Plate" note="ED25519" span={5}>
        <div className="in-sigplate">
          <span className="in-sigplate__line">ED25519 · {b.signature.key_id.toUpperCase()} · SELF-ASSERTED (NO PIN)</span>
        </div>
        <SpecRow k="SIGNED OVER" v={b.signature.signed_over} />
        <SpecRow k="KEY TRUST" v="SELF-ASSERTED (NO PIN)" tone="amber" />
        <div className="in-screen in-sigtrust">{b.signature.key_trust}</div>
        <Honesty>A signature is not an identity. Integrity is proven; key trust is not.</Honesty>
      </Panel>
    </div>
  )
}

// ═══════════════════════════════════ RECOVERY ═══════════════════════════════

const GUARD_ACTIONS = [
  { id: 'inspect', label: 'INSPECT WORKSPACE' },
  { id: 'discard', label: 'DISCARD WORKSPACE' },
  { id: 'escalate', label: 'ESCALATE' },
]

function GuardArray({
  decided, onDecide,
}: { decided: string[]; onDecide: (actionId: string, label: string) => void }) {
  const [openGuard, setOpenGuard] = useState<string | null>(null)
  const guardsRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!openGuard) return
    const onDown = (e: MouseEvent) => {
      if (guardsRef.current && !guardsRef.current.contains(e.target as Node)) setOpenGuard(null)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenGuard(null)
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [openGuard])

  return (
    <div className="in-guards" ref={guardsRef}>
      {GUARD_ACTIONS.map((a) => (
        <div className="in-guardcell" key={a.id}>
          <GuardedSwitch
            label={a.label}
            open={openGuard === a.id}
            onOpen={() => setOpenGuard(a.id)}
            onFire={() => {
              setOpenGuard(null)
              onDecide(a.id, a.label)
            }}
          />
          <Tile
            small
            label="DECISION RECORDED (MOCK)"
            tone={decided.includes(a.id) ? 'lime' : 'off'}
            sub={decided.includes(a.id) ? 'LATCHED' : 'ARMED'}
            flash={decided.includes(a.id)}
          />
        </div>
      ))}
    </div>
  )
}

export function RecoveryBay({
  runs, decisions, decided, onDecide,
}: {
  runs: Run[]
  decisions: DecisionEntry[]
  decided: string[]
  onDecide: (actionId: string, label: string) => void
}) {
  const recRun = runs.find((r) => r.scenario === 'interrupted') ?? runs[0]
  const unkRun = runs.find((r) => r.scenario === 'unknown') ?? runs[0]
  const rec = recRun.recovery
  const unk = unkRun.recovery

  return (
    <div className="in-bay">
      <div className="in-station in-s12">
        <span className="in-station__lab">STATION R-1 · INTERRUPTED LINEAGE</span>
        <span className="in-station__id">{recRun.id} — {recRun.label}</span>
        {rec && <Tile small label="ROLLED_BACK" tone="amber" sub="OUTCOME" />}
      </div>

      {rec && (
        <>
          <Panel code="D1" title="Crash Classification" note="OBSERVE CHILD" span={4}>
            <Tile label="RESOURCE_KILLED · MEMORY" tone="amber" sub="CRASH STATE" flash />
            <SpecRow k="CLASSIFIED AT" v={rec.crash.at} />
            <SpecRow k="KILLED REASON" v={(rec.crash.killed_reason ?? '—').toUpperCase()} />
            <div className="in-screen in-crashnote">{rec.crash.note}</div>
            <Tile small label={`INTERRUPTION · ${rec.interruption.toUpperCase()}`} tone="amber" sub="IN-FLIGHT EFFECT" />
            <Honesty>The journal holds the proposal and the pre-digest, but no completion row.</Honesty>
          </Panel>

          <Panel code="D2" title="Workspace Drift" note="VS CHECKPOINT MANIFEST" span={4}>
            {rec.workspace_drift.map((d, i) => (
              <div className="in-driftrow" key={i}>
                <Led tone="amber" />
                <span className="in-driftrow__text">{d}</span>
              </div>
            ))}
            <Note>{rec.workspace_drift.length} ALARM LAMPS — RECONCILED BY THE BOOT SWEEP</Note>
          </Panel>

          <Panel code="D3" title="Checkpoint Register" note="MANIFEST SNAPSHOTS" span={4}>
            <ScrollX label="Checkpoint register">
              <table className="in-table">
                <thead>
                  <tr><th>ID</th><th>At</th><th>Manifest</th><th>Files</th><th>Note</th></tr>
                </thead>
                <tbody>
                  {[...rec.checkpoints].sort((a, c) => a.at.localeCompare(c.at)).map((c) => (
                    <tr key={c.id}>
                      <td>{c.id}</td>
                      <td>{fmtStamp(c.at)}</td>
                      <td><ShaChip sha={c.manifest_hash} /></td>
                      <td>{c.files}</td>
                      <td>{c.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </ScrollX>
          </Panel>

          <Panel code="D4" title="Reconciliation Sequence" note="BOOT SWEEP" span={6}>
            <ol className="in-steps">
              {rec.reconciliation.map((s, i) => (
                <li key={i}>
                  <span className="in-steps__n">{String(i + 1).padStart(2, '0')}</span>
                  <span className="in-steps__t">{s}</span>
                </li>
              ))}
            </ol>
            <Honesty>{rec.decision_note}</Honesty>
          </Panel>

          <Panel code="D5" title="Compensation" note="NEW LINEAGE — NEVER AN UNDO" span={6}>
            {rec.compensation?.actions.map((a, i) => (
              <div className="in-comprow" key={i}>
                <span className="in-comprow__act">{a}</span>
                <Tile small label={rec.compensation!.statuses[i].toUpperCase()} tone="lime" sub="STATUS" flash />
              </div>
            ))}
            <Honesty>Compensation is a new, separately authorized action — never an undo, never history editing.</Honesty>
          </Panel>
        </>
      )}

      <div className="in-station in-s12">
        <span className="in-station__lab">STATION R-2 · UNKNOWN OUTCOME</span>
        <span className="in-station__id">{unkRun.id} — {unkRun.label}</span>
        <Tile small label="UNKNOWN ≠ FAILURE" tone="amber" sub="ENGRAVED PRINCIPLE" />
      </div>

      {unk && (
        <>
          <Panel code="D6" title="Unscheduled Stop" note="PARKED FOR A HUMAN" span={6}>
            <Tile label="UNKNOWN_OUTCOME" tone="amber" sub="STATE — UNKNOWN ≠ FAILURE" flash />
            <SpecRow k="CRASH" v={`${unk.crash.state.toUpperCase()}${unk.crash.signal ? ` · ${unk.crash.signal}` : ''}`} />
            <SpecRow k="AT" v={unk.crash.at} />
            <div className="in-screen in-crashnote">{unk.crash.note}</div>
            {unk.workspace_drift.map((d, i) => (
              <div className="in-driftrow" key={i}>
                <Led tone="amber" />
                <span className="in-driftrow__text">{d}</span>
              </div>
            ))}
            <div className="in-screen in-decnote">{unk.decision_note}</div>
            <Honesty>{unkRun.caveat}</Honesty>
          </Panel>

          <Panel code="D7" title="Guarded Switch Array" note="TWO-STEP · HUMAN GATE" span={6}>
            <GuardArray decided={decided} onDecide={onDecide} />
            <Note>LIFT COVER → EXECUTE · ESC CLOSES · CLICKING AWAY CLOSES — DECISIONS ARE MOCK</Note>
            <Honesty>AWAITING_HUMAN is deliberately not resumable: a crash must not silently become consent.</Honesty>
          </Panel>

          <Panel code="D8" title="Decision Log" note="APPEND-ONLY SCREEN" span={12}>
            <div className="in-screen in-logscreen" role="log" aria-live="polite" aria-label="Human decision log">
              <div className="in-logrow">
                <span className="in-logrow__t">{fmtStamp(unkRun.started_at)}</span>
                <span className="in-logrow__x">LINEAGE OPENED — MANDATE {unkRun.mandate.id} · AWAITING_HUMAN NOT RESUMABLE BY DESIGN</span>
              </div>
              {decisions.map((d, i) => (
                <div className="in-logrow in-logrow--mock" key={i}>
                  <span className="in-logrow__t">{d.at}</span>
                  <span className="in-logrow__x">{d.text}</span>
                </div>
              ))}
            </div>
          </Panel>
        </>
      )}
    </div>
  )
}

// ═══════════════════════════════════ AUTHORITY ══════════════════════════════

function ApprovalStation({
  bundle, onApprove,
}: { bundle: EvidenceBundle; onApprove: (d: 'approved' | 'changes_requested', note: string) => void }) {
  const [note, setNote] = useState('')
  const fire = (d: 'approved' | 'changes_requested') => {
    onApprove(d, note.trim() || '—')
    setNote('')
  }
  return (
    <div className="in-approve">
      <Note>ENDORSEMENT TARGET — {bundle.bundle_id} · PRIMARY LINEAGE run-7f3a2c</Note>
      <label className="in-fieldlab" htmlFor="in-endorse">ENDORSEMENT LOG ENTRY</label>
      <input
        id="in-endorse"
        className="in-input"
        type="text"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="NOTE (OPTIONAL — RECORDED, NOT PROVEN)"
      />
      <div className="in-approve__btns">
        <HeavyBtn tone="lime" onClick={() => fire('approved')}>APPROVE</HeavyBtn>
        <HeavyBtn tone="amber" onClick={() => fire('changes_requested')}>REQUEST CHANGES</HeavyBtn>
      </div>
      <Honesty>Approver identity is asserted, never authenticated. Entries append to the log below (mock).</Honesty>
    </div>
  )
}

const DECISION_LABEL: Record<string, { label: string; tone: Tone }> = {
  approved: { label: 'APPROVED', tone: 'lime' },
  rejected: { label: 'REJECTED', tone: 'red' },
  changes_requested: { label: 'CHANGES REQUESTED', tone: 'amber' },
}

function ApprovalsLog({ bundle, approvals }: { bundle: EvidenceBundle; approvals: MockApproval[] }) {
  return (
    <div className="in-screen in-logscreen" role="log" aria-live="polite" aria-label="Approvals log">
      {bundle.approvals.map((a, i) => (
        <div className="in-logrow" key={`b-${i}`}>
          <span className="in-logrow__t">{fmtStamp(a.recorded_at)}</span>
          <span className="in-logrow__dec" data-tone={DECISION_LABEL[a.decision].tone}>{DECISION_LABEL[a.decision].label}</span>
          <span className="in-logrow__x">
            {a.approver_asserted.id} ({a.approver_asserted.kind}) · Asserted — “{a.note}”
          </span>
        </div>
      ))}
      {approvals.map((a, i) => (
        <div className="in-logrow in-logrow--mock" key={`m-${i}`}>
          <span className="in-logrow__t">{a.at}</span>
          <span className="in-logrow__dec" data-tone={DECISION_LABEL[a.decision].tone}>{DECISION_LABEL[a.decision].label}</span>
          <span className="in-logrow__x">
            operator@workstation (human:operator) · Asserted — “{a.note}” · [MOCK ENTRY]
          </span>
        </div>
      ))}
    </div>
  )
}

export function AuthorityBay({
  runs, approvals, onApprove,
}: { runs: Run[]; approvals: MockApproval[]; onApprove: (d: 'approved' | 'changes_requested', note: string) => void }) {
  const primary = runs.find((r) => r.scenario === 'primary') ?? runs[0]
  const deniedRun = runs.find((r) => r.scenario === 'denied') ?? runs[0]
  const bundle = primary.bundle

  return (
    <div className="in-bay">
      <Panel code="E1" title="Mandate Registry" note="ALL LINEAGES · BASIS LAMPS" span={7}>
        <div className="in-mandates">
          {runs.map((r) => (
            <div className="in-mplate" key={r.id} data-basis={r.mandate.basis}>
              <div className="in-mplate__head">
                <span className="in-mplate__id">{r.mandate.id}</span>
                <Tile
                  small
                  label={r.mandate.basis.toUpperCase()}
                  tone={r.mandate.basis === 'explicit' ? 'lime' : 'amber'}
                  sub="BASIS"
                />
              </div>
              <span className="in-mplate__req">{r.mandate.requester_asserted.id} · {r.mandate.requester_asserted.kind} · Asserted</span>
              <span className="in-mplate__meta">{r.mandate.policy.label} · {fmtInt(r.mandate.scope.budget.tokens)} TOK · {r.mandate.scope.budget.wall_clock_minutes} MIN</span>
              <span className="in-mplate__run">{r.id} — {r.label}</span>
              {r.mandate.basis !== 'explicit' && <Honesty>no authority was recorded</Honesty>}
            </div>
          ))}
        </div>
        <Note>IDENTITY ASSURANCE IS ALWAYS “Asserted” — REQUESTERS ARE NOT AUTHENTICATED</Note>
      </Panel>

      <Panel code="E2" title="Permission Grant Matrix" note="10 PERMISSIONS" span={5}>
        <div className="in-matrix__prof">PROFILE workspace_write · workspace-write @ 5f2e9c1</div>
        <div className="in-matrix">
          {WORKSPACE_WRITE_MATRIX.map((p) => (
            <div className="in-matrix__row" key={p.perm}>
              <Led tone={p.granted ? 'lime' : 'red'} size="sm" />
              <span className="in-matrix__perm">{p.perm}</span>
              <span className="in-matrix__verdict" data-tone={p.granted ? 'lime' : 'red'}>{p.granted ? 'GRANTED' : 'DENIED'}</span>
              {p.evidenced && <span className="in-matrix__ev">PER {p.evidenced}</span>}
            </div>
          ))}
        </div>
        <Note>GRANTS ARE ENUMERABLE — ANYTHING UNLISTED IS DENIED BY DEFAULT</Note>
      </Panel>

      <Panel code="E3" title="Denied Proposals" note={`EXHIBIT · ${deniedRun.id} — BOTH EFFECTS NEVER OCCURRED`} span={12}>
        <div className="in-denied">
          {deniedRun.policy.filter((p) => p.decision === 'STATUS_BLOCKED').map((p) => (
            <div className="in-denyplate" key={p.id}>
              <div className="in-denyplate__head">
                <Tile label={`DENIED · ${p.permission}`} tone="red" sub={`TRIPPED ${fmtTime(p.at)}`} />
                <span className="in-tag">JOURNALED BEFORE DECISION</span>
              </div>
              <RiskMeter value={p.risk_score} />
              <div className="in-screen in-decision__proposed">PROPOSED — {p.proposed}</div>
              {p.anti_goal_match && <div className="in-antigoal">ANTI-GOAL MATCH — {p.anti_goal_match}</div>}
              <div className="in-screen in-decision__reason">{p.reason}</div>
            </div>
          ))}
        </div>
        <Honesty>{deniedRun.caveat}</Honesty>
      </Panel>

      {bundle && (
        <>
          <Panel code="E4" title="Approval Station" note={`TARGET ${bundle.bundle_id}`} span={6}>
            <ApprovalStation bundle={bundle} onApprove={onApprove} />
          </Panel>
          <Panel code="E5" title="Approvals Log" note="APPEND-ONLY SCREEN" span={6}>
            <ApprovalsLog bundle={bundle} approvals={approvals} />
          </Panel>
        </>
      )}
    </div>
  )
}

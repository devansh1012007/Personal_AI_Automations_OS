// ─────────────────────────────────────────────────────────────────────────────
// Concept 05 — Cybernetic Glass Architecture (Vitreous Systems)
//
// Depth as hierarchy. Three spatial layers:
//   L0  ambient depth field   — deep space, slow aurora, faint starfield
//   L1  working surface       — the zone's glass panels (calm, asymmetric)
//   L2  focused inspector     — rises above while L1 recedes
//
// Every translucent surface explains a spatial relationship (ambient / working
// / focused; contained / outside). Text always sits on its own lit plate.
// All data is seeded mock data — no PAA runtime is connected.
// ─────────────────────────────────────────────────────────────────────────────

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties, ReactNode } from 'react'

import '@fontsource/outfit/300.css'
import '@fontsource/outfit/400.css'
import '@fontsource/outfit/500.css'
import '@fontsource/outfit/600.css'
import '@fontsource/dm-mono/400.css'
import '@fontsource/dm-mono/500.css'
import './tokens.css'
import './styles.css'

import { PRODUCT, RUNS, WORKSPACES, ATTENTION, getRun, primaryRun } from '../../data/scenario'
import type {
  ApprovalRow,
  AttentionItem,
  ChangedFile,
  LedgerEvent,
  Permission,
  Run,
  RunScenarioStatus,
  TaskPhase,
  TestResult,
  ToolCall,
  VerificationState,
  VerifyCheck,
} from '../../data/types'

// ─── Zones & navigation ──────────────────────────────────────────────────────

type Zone = 'overview' | 'runs' | 'evidence' | 'recovery' | 'authority'

interface ZoneMeta { id: Zone; label: string; n: string; lead: string }

const ZONES: ZoneMeta[] = [
  { id: 'overview', label: 'Overview', n: '01', lead: 'Five lineages, one workspace. Status halos carry the verdict families — teal resolves, amber withholds, red refuses.' },
  { id: 'runs', label: 'Runs', n: '02', lead: 'Open a lineage to inspect its execution surface: mandate, sandbox containment, phases, events and policy verdicts.' },
  { id: 'evidence', label: 'Evidence', n: '03', lead: 'The attested bundle and its proof. Observed rows are solid, asserted rows are outlined and always named.' },
  { id: 'recovery', label: 'Recovery', n: '04', lead: 'Two lineages that did not end clean: one reconciled by the recovery sweep, one parked for a human decision.' },
  { id: 'authority', label: 'Authority', n: '05', lead: 'Who asked, what was granted, what was refused — and the endorsements that follow the work.' },
]

// ─── Status vocabulary (honesty: caps states exactly as the runtime words them)

type Tone = 'teal' | 'violet' | 'amber' | 'red' | 'frost'

const STATUS: Record<RunScenarioStatus, { label: string; tone: Tone }> = {
  committed: { label: 'COMMITTED', tone: 'teal' },
  blocked: { label: 'BLOCKED', tone: 'red' },
  recovered: { label: 'ROLLED_BACK', tone: 'teal' },
  incomplete: { label: 'INCOMPLETE', tone: 'amber' },
  unknown: { label: 'UNKNOWN_OUTCOME', tone: 'amber' },
}

const STATUS_ORDER: Record<RunScenarioStatus, number> = {
  unknown: 0, incomplete: 1, recovered: 2, blocked: 3, committed: 4,
}

function vTone(state: VerificationState): Tone {
  if (state === 'VERIFIED') return 'teal'
  if (state === 'POLICY_REJECTED' || state === 'INVALID') return 'red'
  return 'amber'
}

const PHASE_SHORT: Record<TaskPhase, string> = {
  CREATED: 'CREATED', QUEUED: 'QUEUED', HYDRATING: 'HYDRATE', PLANNING: 'PLAN',
  POLICY_REVIEW: 'POLICY', EXECUTING: 'EXEC', VALIDATING: 'VALIDATE',
  AWAITING_HUMAN: 'AWAIT', COMMITTED: 'COMMIT', FAILED: 'FAIL', BLOCKED: 'BLOCK',
  ROLLED_BACK: 'ROLLBACK', ABANDONED: 'ABANDON',
}

const WW_GRANTS: Permission[] = ['PERM_SANDBOX_RUN', 'PERM_WRITE_HOT', 'PERM_WRITE_COLD']
const ALL_PERMS: Permission[] = [
  'PERM_SANDBOX_RUN', 'PERM_WRITE_HOT', 'PERM_WRITE_COLD', 'PERM_NET_EGRESS',
  'PERM_EXTERNAL_WRITE', 'PERM_FILE_DELETE', 'PERM_SCHEMA_MIGRATE',
  'PERM_SECRET_READ', 'PERM_MODEL_ESCALATE', 'PERM_CROSS_SESSION_READ',
]

// ─── Formatting helpers ──────────────────────────────────────────────────────

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

const fmtClock = (iso: string) => iso.slice(11, 19)
const fmtDate = (iso: string) => `${MONTHS[parseInt(iso.slice(5, 7), 10) - 1]} ${iso.slice(8, 10)}`
const fmtStamp = (iso: string) => `${fmtDate(iso)} ${fmtClock(iso)}`

function fmtDur(ms: number): string {
  if (ms < 1000) return `${ms} ms`
  const s = ms / 1000
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`
  const m = Math.floor(s / 60)
  const r = Math.round(s % 60)
  return r ? `${m}m ${r}s` : `${m}m`
}

function fmtBytes(b: number): string {
  if (b >= 1_048_576) return `${(b / 1_048_576).toFixed(1)} MiB`
  if (b >= 1024) return `${(b / 1024).toFixed(1)} KiB`
  return `${b} B`
}

const fmtHash = (sha: string, n = 12) => `${sha.slice(0, n)}…`
const fmtTokens = (n: number) => (n >= 1000 ? `${Math.round(n / 1000)}k` : `${n}`)
const lower = (s: string) => s.toLowerCase()

function runMatches(r: Run, q: string): boolean {
  return (
    r.id.includes(q) || lower(r.label).includes(q) || lower(r.task.goal).includes(q) ||
    lower(STATUS[r.status].label).includes(q) || lower(r.summary).includes(q)
  )
}

// ─── Diff helpers ────────────────────────────────────────────────────────────

interface DiffSection { path: string; body: string }

function splitDiff(diff: string): DiffSection[] {
  if (!diff.trim()) return []
  return diff
    .split(/(?=^diff --git )/m)
    .filter((s) => s.trim().length > 0)
    .map((section) => {
      const m = section.match(/^diff --git a\/(\S+) b\/(\S+)/)
      return { path: m ? m[2] : '', body: section.replace(/\n$/, '') }
    })
    .filter((s) => s.path.length > 0)
}

// ─── Geometry helpers (hand-built SVG viz) ───────────────────────────────────

function polar(cx: number, cy: number, r: number, deg: number): [number, number] {
  const a = ((deg - 90) * Math.PI) / 180
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)]
}

function arcPath(cx: number, cy: number, r: number, a0: number, a1: number): string {
  const [x0, y0] = polar(cx, cy, r, a0)
  const [x1, y1] = polar(cx, cy, r, a1)
  const large = a1 - a0 > 180 ? 1 : 0
  return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`
}

// Deterministic starfield (no Math.random — stable renders).
const STARS: { x: number; y: number; d: number; o: number }[] = (() => {
  let s = 987654321
  const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647)
  return Array.from({ length: 26 }, () => ({
    x: +(rnd() * 100).toFixed(2),
    y: +(rnd() * 100).toFixed(2),
    d: +(1 + rnd()).toFixed(2),
    o: +(0.12 + rnd() * 0.18).toFixed(2),
  }))
})()

// Constellation positions (percent of panel body).
const CONST_POS: Record<string, { x: number; y: number }> = {
  'run-7f3a2c': { x: 22, y: 28 },
  'run-91bd0e': { x: 57, y: 14 },
  'run-c447a1': { x: 82, y: 42 },
  'run-e8d92b': { x: 36, y: 62 },
  'run-5b6f30': { x: 66, y: 80 },
}
const CONST_LINKS: [string, string][] = [
  ['run-7f3a2c', 'run-91bd0e'],
  ['run-7f3a2c', 'run-e8d92b'],
  ['run-91bd0e', 'run-c447a1'],
  ['run-e8d92b', 'run-5b6f30'],
  ['run-c447a1', 'run-5b6f30'],
]

// ─── Inline SVG glyphs (geometric, no icon libraries) ────────────────────────

const svgProps = {
  viewBox: '0 0 20 20', width: '1em', height: '1em', fill: 'none',
  stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const, 'aria-hidden': true, focusable: 'false' as const,
}

const IcoOverview = () => (
  <svg {...svgProps}><circle cx="10" cy="10" r="3" /><ellipse cx="10" cy="10" rx="8.2" ry="3.4" transform="rotate(-24 10 10)" /><circle cx="15.9" cy="6.1" r="1.1" fill="currentColor" stroke="none" /></svg>
)
const IcoRuns = () => (
  <svg {...svgProps}><line x1="2.4" y1="10" x2="17.6" y2="10" /><circle cx="5.2" cy="10" r="1.5" /><circle cx="10" cy="10" r="1.5" /><circle cx="14.8" cy="10" r="2.3" /></svg>
)
const IcoEvidence = () => (
  <svg {...svgProps}><path d="M10 2.2 L14.4 10 L10 17.8 L5.6 10 Z" /><line x1="10" y1="6" x2="10" y2="14" /></svg>
)
const IcoRecovery = () => (
  <svg {...svgProps}><path d="M15.4 10.6 A 5.4 5.4 0 1 1 12.4 5.2" /><polyline points="11.2,1.9 12.5,5.3 9.1,6.4" /></svg>
)
const IcoAuthority = () => (
  <svg {...svgProps}><path d="M10 2.4 L16 5 v5 c0 4-2.7 6.5-6 7.6 C6.7 16.5 4 14 4 10 V5 Z" /><path d="M7.3 10.2 l1.9 1.9 3.5-4" /></svg>
)
const IcoSearch = () => (
  <svg {...svgProps}><circle cx="9" cy="9" r="5.4" /><line x1="13.2" y1="13.2" x2="17" y2="17" /></svg>
)
const IcoClose = () => (
  <svg {...svgProps}><line x1="5" y1="5" x2="15" y2="15" /><line x1="15" y1="5" x2="5" y2="15" /></svg>
)
const IcoShield = () => (
  <svg {...svgProps}><path d="M10 2.6 L15.6 5 v4.6 c0 3.6-2.4 5.8-5.6 7 C6.8 15.4 4.4 13.2 4.4 9.6 V5 Z" /></svg>
)
const IcoArrow = () => (
  <svg {...svgProps}><line x1="3.5" y1="10" x2="16" y2="10" /><polyline points="12.4,6.2 16.2,10 12.4,13.8" /></svg>
)

const ZONE_ICONS: Record<Zone, () => JSX.Element> = {
  overview: IcoOverview, runs: IcoRuns, evidence: IcoEvidence,
  recovery: IcoRecovery, authority: IcoAuthority,
}

// ─── Context (inspector / popover / announce / navigation plumbing) ─────────

type Inspector =
  | { kind: 'event'; runId: string; seq: number }
  | { kind: 'file'; runId: string; path: string }
  | { kind: 'check'; runId: string; index: number }
  | { kind: 'call'; runId: string; callId: string }

interface PopoverState { x: number; y: number; below: boolean; content: ReactNode; id: string }

interface GlCtx {
  openInspector: (ins: Inspector) => void
  showPopover: (anchor: HTMLElement, content: ReactNode, id: string) => void
  scheduleHide: () => void
  keepPopover: () => void
  hidePopover: () => void
  announce: (msg: string) => void
  goRun: (runId: string) => void
  startVerify: (runId: string) => void
  search: string
  focusedPanel: string | null
  setFocusedPanel: (id: string | null) => void
  canHover: boolean
  /** mock-verify progress: which run is verifying and how many shards are lit */
  verify: { runId: string; lit: number } | null
}

const Gl = createContext<GlCtx | null>(null)
const useGl = (): GlCtx => {
  const ctx = useContext(Gl)
  if (!ctx) throw new Error('Gl context missing')
  return ctx
}

// ─── Shared atoms ────────────────────────────────────────────────────────────

function TierChip({ tier }: { tier: 'T1' | 'T2' }) {
  return tier === 'T2' ? (
    <span className="gl-chip gl-chip--teal"><i className="gl-dot" />Mediated (T2)</span>
  ) : (
    <span className="gl-chip gl-chip--violet"><i className="gl-dot" />Observed (T1)</span>
  )
}

function SourceChip({ source }: { source: 'observed' | 'asserted' }) {
  return source === 'observed'
    ? <span className="gl-chip gl-chip--teal-solid">observed</span>
    : <span className="gl-chip gl-chip--outline">asserted</span>
}

function StatusChip({ status }: { status: RunScenarioStatus }) {
  const m = STATUS[status]
  return <span className={`gl-chip gl-chip--${m.tone}`}>{m.label}</span>
}

function Note({ children, tone = 'amber' }: { children: ReactNode; tone?: Tone }) {
  return (
    <p className={`gl-note gl-note--${tone}`}>
      <IcoShield />
      <span>{children}</span>
    </p>
  )
}

// ─── Panel (the glass working surface, with grab edge + focus behaviour) ─────

interface PanelProps {
  i: number
  id?: string
  title: string
  kicker?: string
  children: ReactNode
  className?: string
  parallax?: boolean
}

function Panel({ i, id, title, kicker, children, className, parallax = true }: PanelProps) {
  const gl = useGl()
  const focused = id != null && gl.focusedPanel === id
  const cls = ['gl-panel', 'gl-glass', 'gl-anim', focused ? 'is-focused' : '', className ?? '']
    .filter(Boolean).join(' ')
  const onPanelClick = id
    ? (e: React.MouseEvent) => {
        const t = e.target as HTMLElement
        if (t.closest('button, a, input, textarea, select, label, [role="button"]')) return
        gl.setFocusedPanel(focused ? null : id)
      }
    : undefined
  return (
    <section
      id={id ? `gl-p-${id}` : undefined}
      data-parallax={parallax ? 'on' : undefined}
      className={cls}
      style={{ '--i': i } as CSSProperties}
      aria-label={title}
      onClick={onPanelClick}
    >
      <header className="gl-panel__edge">
        <span className="gl-grip" aria-hidden="true"><i /><i /><i /></span>
        <h2 className="gl-panel__title">{title}</h2>
        {kicker && <span className="gl-panel__kicker">{kicker}</span>}
      </header>
      <div className="gl-panel__body">{children}</div>
    </section>
  )
}

function ZoneHead({ meta }: { meta: ZoneMeta }) {
  return (
    <div className="gl-zonehead gl-anim" style={{ '--i': 0 } as CSSProperties}>
      <p className="gl-kicker">Zone {meta.n} / 05</p>
      <h1 className="gl-display">{meta.label}</h1>
      <p className="gl-lead">{meta.lead}</p>
    </div>
  )
}

// ─── Data-viz pieces ─────────────────────────────────────────────────────────

function RiskArc({ score }: { score: number }) {
  const tone: Tone = score >= 0.65 ? 'red' : score >= 0.35 ? 'amber' : 'teal'
  const end = -90 + Math.max(0.02, Math.min(1, score)) * 180
  return (
    <svg className={`gl-risk gl-risk--${tone}`} viewBox="0 0 56 34" width="56" height="34"
      role="img" aria-label={`risk score ${score.toFixed(2)}`}>
      <path className="gl-risk__track" d={arcPath(28, 30, 23, -90, 90)} />
      <path className="gl-risk__val" d={arcPath(28, 30, 23, -90, end)} />
      <text className="gl-risk__num" x="28" y="31" textAnchor="middle">{score.toFixed(2)}</text>
    </svg>
  )
}

function OrbitRing({ run }: { run: Run }) {
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  const asserted = run.tests.filter((t) => t.source === 'asserted').length
  const total = t2 + t1 + asserted
  const segs = [
    { count: t2, cls: 'teal', label: 'Mediated (T2)' },
    { count: t1, cls: 'violet', label: 'Observed (T1)' },
    { count: asserted, cls: 'grey', label: 'Asserted' },
  ].filter((s) => s.count > 0)
  const gap = segs.length > 1 ? 10 : 0
  const avail = 360 - gap * segs.length
  let angle = -90
  const tone = STATUS[run.status].tone
  return (
    <figure className="gl-orbit">
      <svg viewBox="0 0 100 100" width="108" height="108" role="img"
        aria-label={`Mediation coverage: ${t2} Mediated (T2), ${t1} Observed (T1), ${asserted} Asserted`}>
        <circle cx="50" cy="50" r="12" className="gl-orbit__halo" />
        <circle cx="50" cy="50" r="4.5" className={`gl-orbit__core gl-orbit__core--${tone}`} />
        {total > 0 && segs.map((s) => {
          const sweep = (s.count / total) * avail
          const d = arcPath(50, 50, 40, angle, angle + sweep)
          angle += sweep + gap
          return <path key={s.label} className={`gl-orbit__seg gl-orbit__seg--${s.cls}`} d={d} />
        })}
      </svg>
      <figcaption className="gl-orbit__legend">
        {segs.map((s) => (
          <span key={s.label} className={`gl-orbit__leg gl-orbit__leg--${s.cls}`}>
            <i className="gl-dot" />{s.label} · {s.count}
          </span>
        ))}
      </figcaption>
    </figure>
  )
}

function Shards({ checks, lit, onInspect }: {
  checks: VerifyCheck[]
  lit: number | null
  onInspect: (i: number) => void
}) {
  const heights = [40, 30, 46, 34, 42, 26, 36]
  return (
    <svg className="gl-shards" viewBox="0 0 154 56" role="group" aria-label="Seven verification checks as crystal shards">
      {checks.map((c, i) => {
        const h = heights[i % heights.length]
        const x = 14 + i * 21
        const top = 6
        const mid = top + h / 2
        const state = lit == null ? (c.ok ? 'ok' : 'fail') : i < lit ? (c.ok ? 'ok' : 'fail') : 'off'
        return (
          <g key={c.name} className={`gl-shard gl-shard--${state}`} role="button" tabIndex={0}
            aria-label={`Check ${i + 1} of ${checks.length}: ${c.name} — ${c.ok ? 'ok' : 'fail'}`}
            onClick={() => onInspect(i)}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onInspect(i) } }}>
            <polygon points={`${x},${top} ${x + 6.5},${mid} ${x},${top + h} ${x - 6.5},${mid}`} />
          </g>
        )
      })}
    </svg>
  )
}

function TestStrip({ tests }: { tests: TestResult[] }) {
  const passes = tests.filter((t) => t.state === 'pass').length
  const observed = tests.filter((t) => t.source === 'observed').length
  return (
    <div className="gl-teststrip" role="img"
      aria-label={`Test strip: ${passes} pass, ${tests.length - passes} fail, ${observed} observed, ${tests.length - observed} asserted`}>
      {tests.map((t, i) => (
        <span key={i} className={`gl-seg gl-seg--${t.source === 'asserted' ? 'asserted' : t.state}${t.source === 'asserted' ? `-${t.state}` : ''}`} />
      ))}
    </div>
  )
}

function DiffReader({ diff, single = false }: { diff: string; single?: boolean }) {
  const sections = useMemo(() => splitDiff(diff), [diff])
  if (!sections.length) {
    return <p className="gl-empty">No workspace delta was recorded for this lineage.</p>
  }
  return (
    <div className={`gl-diff${single ? ' gl-diff--single' : ''}`} tabIndex={0} role="region"
      aria-label="Unified diff reader — horizontally scrollable">
      {sections.map((sec) => (
        <div key={sec.path} className="gl-diff__file">
          <div className="gl-diff__head gl-mono">{sec.path}</div>
          <pre>
            {sec.body.split('\n').map((ln, i) => (
              <span key={i} className={
                ln.startsWith('+') ? 'gl-ln gl-ln--add' :
                ln.startsWith('-') ? 'gl-ln gl-ln--del' :
                ln.startsWith('@@') ? 'gl-ln gl-ln--hunk' : 'gl-ln'
              }>{ln || ' '}</span>
            ))}
          </pre>
        </div>
      ))}
    </div>
  )
}

// ─── Phase rail (depth timeline with event ticks) ────────────────────────────

function tierOfEvent(e: LedgerEvent): 'T1' | 'T2' | null {
  const t = e.payload?.tier
  return t === 'T1' || t === 'T2' ? t : null
}

function PhaseRail({ run }: { run: Run }) {
  const gl = useGl()
  const phases = run.phases
  const terminalTone = STATUS[run.status].tone
  return (
    <div className="gl-rail">
      <div className="gl-railwrap" tabIndex={0} role="region" aria-label="Phase rail — horizontally scrollable">
        <div className="gl-rail__track">
          {phases.map((p, i) => {
            const terminal = i === phases.length - 1
            return (
              <div key={`${p.phase}-${i}`} className={`gl-rail__node${terminal ? ' is-terminal' : ''}${terminal ? ` gl-tone--${terminalTone}` : ''}`}>
                <span className="gl-rail__orb" />
                <span className="gl-rail__lbl gl-mono">{PHASE_SHORT[p.phase]}</span>
                <span className="gl-rail__time gl-mono">{fmtClock(p.at)}</span>
                {p.note && <span className="gl-rail__note">{p.note}</span>}
              </div>
            )
          })}
        </div>
      </div>
      <div className="gl-rail__events">
        <span className="gl-kicker">Events</span>
        <div className="gl-rail__ticks" role="group" aria-label={`${run.events.length} ledger events — select a tick to inspect`}>
          {run.events.map((e) => {
            const tier = tierOfEvent(e)
            return (
              <button key={e.seq} className={`gl-tick${tier ? ` gl-tick--${tier}` : ''}`}
                onClick={() => gl.openInspector({ kind: 'event', runId: run.id, seq: e.seq })}
                aria-label={`Event ${e.seq}: ${e.event_type} at ${fmtClock(e.recorded_at)}`}
                title={`${e.event_type} · ${fmtClock(e.recorded_at)}`} />
            )
          })}
        </div>
        <span className="gl-kicker gl-kicker--dim">{run.events.length} ticks · click to inspect</span>
      </div>
    </div>
  )
}

// ─── Sandbox enclosure (the signature containment visual) ───────────────────

function ToolPop({ call }: { call: ToolCall }) {
  return (
    <div className="gl-pop__body">
      <p className="gl-pop__title">{call.label}</p>
      <p className="gl-mono gl-pop__mono">{call.tool} · {call.argv_or_target}</p>
      <p className="gl-pop__row"><TierChip tier={call.tier} />
        <span className={`gl-chip gl-chip--${call.outcome === 'deny' ? 'red' : call.outcome === 'ask' ? 'amber' : 'teal'}`}>
          {call.outcome === 'deny' ? 'denied before execution' : call.outcome === 'ask' ? 'no completion row' : 'allow'}
        </span>
      </p>
      {call.duration_ms != null && <p className="gl-mono gl-dim">{fmtDur(call.duration_ms)}</p>}
      {call.pre_sha256 && (
        <p className="gl-mono gl-pop__hash"><span className="gl-dim">pre</span> {fmtHash(call.pre_sha256, 20)}</p>
      )}
      {call.post_sha256 && (
        <p className="gl-mono gl-pop__hash"><span className="gl-dim">post</span> {fmtHash(call.post_sha256, 20)}</p>
      )}
      <p className="gl-pop__hint">{call.summary}</p>
    </div>
  )
}

function ToolChip({ run, call }: { run: Run; call: ToolCall }) {
  const gl = useGl()
  const ref = useRef<HTMLButtonElement>(null)
  const show = () => { if (ref.current) gl.showPopover(ref.current, <ToolPop call={call} />, call.id) }
  const denied = call.outcome === 'deny'
  return (
    <button
      ref={ref}
      className={`gl-toolchip gl-toolchip--${call.tier === 'T2' ? 'teal' : 'violet'}${denied ? ' is-denied' : ''}`}
      onMouseEnter={gl.canHover ? show : undefined}
      onFocus={gl.canHover ? show : undefined}
      onMouseLeave={gl.scheduleHide}
      onBlur={gl.scheduleHide}
      onClick={() => { gl.hidePopover(); gl.openInspector({ kind: 'call', runId: run.id, callId: call.id }) }}
    >
      <span className="gl-toolchip__tool gl-mono">{call.tool}</span>
      <span className="gl-toolchip__label">{call.label}</span>
      {denied && <span className="gl-toolchip__tag">DENIED</span>}
      {call.outcome === 'ask' && <span className="gl-toolchip__tag gl-toolchip__tag--amber">NO COMPLETION</span>}
      <span className="gl-tiermini gl-mono">{call.tier}</span>
    </button>
  )
}

function SandboxField({ run }: { run: Run }) {
  const inside = run.toolCalls.filter((c) => c.mediation === 'mediated')
  const outside = run.toolCalls.filter((c) => c.mediation === 'observed')
  return (
    <div className="gl-sandbox">
      <p className="gl-sandbox__specs gl-mono">
        {run.sandbox.backend} · {run.sandbox.isolation} · {run.sandbox.memory_mb} MB · {run.sandbox.cpu_cores} cores · {run.sandbox.timeout_seconds} s · network: denied
      </p>
      <div className="gl-contain">
        <span className="gl-contain__label"><i className="gl-dot" />{`SANDBOX · ${run.sandbox.isolation} · NETWORK DENIED`}</span>
        <p className="gl-contain__hint">Inside the containment — <strong>Mediated (T2)</strong>: every call crossed the record proxy.</p>
        <div className="gl-contain__chips">
          {inside.map((c) => <ToolChip key={c.id} run={run} call={c} />)}
          {!inside.length && <p className="gl-empty">No mediated calls were recorded.</p>}
        </div>
      </div>
      <div className="gl-outside">
        <p className="gl-contain__hint">Outside the containment — <strong>Observed (T1)</strong>: deltas discovered from outside the field.</p>
        <div className="gl-contain__chips">
          {outside.map((c) => <ToolChip key={c.id} run={run} call={c} />)}
          {!outside.length && <p className="gl-empty">No observe sweep was recorded.</p>}
        </div>
      </div>
    </div>
  )
}

// ─── Run chips & popovers ────────────────────────────────────────────────────

function RunPop({ run }: { run: Run }) {
  const gl = useGl()
  return (
    <div className="gl-pop__body">
      <p className="gl-pop__title gl-mono">{run.id}</p>
      <p className="gl-pop__sub">{run.label}</p>
      <p className="gl-pop__row"><StatusChip status={run.status} />
        <span className="gl-mono gl-dim">{fmtStamp(run.started_at)} · {fmtDur(run.duration_ms)}</span>
      </p>
      <p className="gl-pop__hint">{run.task.goal}</p>
      <button className="gl-btn gl-btn--ghost" onClick={() => gl.goRun(run.id)}>
        <IcoArrow /> Inspect in Runs
      </button>
    </div>
  )
}

function ConstChip({ run }: { run: Run }) {
  const gl = useGl()
  const ref = useRef<HTMLButtonElement>(null)
  const meta = STATUS[run.status]
  const pos = CONST_POS[run.id] ?? { x: 50, y: 50 }
  const primary = run.scenario === 'primary'
  const show = () => { if (ref.current) gl.showPopover(ref.current, <RunPop run={run} />, `c-${run.id}`) }
  return (
    <button
      ref={ref}
      className={`gl-cnode gl-cnode--${meta.tone}${primary ? ' is-primary' : ''}`}
      style={{ left: `${pos.x}%`, top: `${pos.y}%` }}
      onMouseEnter={gl.canHover ? show : undefined}
      onFocus={gl.canHover ? show : undefined}
      onMouseLeave={gl.scheduleHide}
      onBlur={gl.scheduleHide}
      onClick={() => {
        show()
        window.requestAnimationFrame(() => {
          document.getElementById('gl-pop')?.focus()
        })
      }}
      aria-label={`Inspect ${run.id} — ${meta.label}`}
    >
      <span className="gl-cnode__id gl-mono">{run.id}</span>
      <span className="gl-cnode__label">{run.label}</span>
      <span className={`gl-cnode__status gl-mono gl-cnode__status--${meta.tone}`}>{meta.label}</span>
    </button>
  )
}

// ─── Overview zone ───────────────────────────────────────────────────────────

function AttentionRow({ item }: { item: AttentionItem }) {
  const gl = useGl()
  const tone: Tone = item.severity === 'critical' ? 'red' : item.severity === 'warning' ? 'amber' : 'frost'
  return (
    <li className={`gl-att gl-att--${item.severity}`}>
      <span className={`gl-att__orb gl-att__orb--${tone}`} aria-hidden="true" />
      <div className="gl-att__main">
        <p className="gl-att__title">{item.title}</p>
        <p className="gl-att__detail">{item.detail}</p>
        <p className="gl-att__meta gl-mono">{fmtStamp(item.at)}</p>
      </div>
      {item.run_id && (
        <button className="gl-btn gl-btn--ghost" onClick={() => gl.goRun(item.run_id!)}>
          <IcoArrow /> Open run
        </button>
      )}
    </li>
  )
}

function ZoneOverview() {
  const gl = useGl()
  const q = gl.search.trim().toLowerCase()
  const runs = q ? RUNS.filter((r) => runMatches(r, q)) : RUNS
  const att = q
    ? ATTENTION.filter((a) => lower(a.title + ' ' + a.detail).includes(q))
    : ATTENTION
  return (
    <div className="gl-zone">
      <ZoneHead meta={ZONES[0]} />
      <div className="gl-grid gl-grid--ov">
        <div className="gl-col">
          <Panel i={1} id="ov-constellation" title="Run constellation" kicker={`${runs.length} of ${RUNS.length} lineages`}>
            {runs.length ? (
              <div className="gl-constellation">
                <svg className="gl-constellation__lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
                  {CONST_LINKS.map(([a, b]) => {
                    const pa = CONST_POS[a], pb = CONST_POS[b]
                    if (!pa || !pb) return null
                    const hidden = q && !runs.some((r) => r.id === a || r.id === b)
                    return <line key={`${a}-${b}`} x1={pa.x} y1={pa.y} x2={pb.x} y2={pb.y}
                      className={hidden ? 'is-hidden' : ''} vectorEffect="non-scaling-stroke" />
                  }).filter(Boolean)}
                </svg>
                {runs.map((r) => <ConstChip key={r.id} run={r} />)}
              </div>
            ) : (
              <p className="gl-empty">No lineage matches this filter.</p>
            )}
            <p className="gl-legend">
              <span className="gl-legend__item"><i className="gl-dot gl-dot--teal" />resolves</span>
              <span className="gl-legend__item"><i className="gl-dot gl-dot--amber" />withholds</span>
              <span className="gl-legend__item"><i className="gl-dot gl-dot--red" />refuses</span>
              <span className="gl-legend__item gl-dim">hover or focus a chip for its card</span>
            </p>
          </Panel>
          <Panel i={2} id="ov-workspaces" title="Workspaces" kicker="local-first">
            <ul className="gl-wslist">
              {WORKSPACES.map((w) => (
                <li key={w.path} className="gl-ws">
                  <div className="gl-ws__main">
                    <p className="gl-ws__label">{w.label}</p>
                    <p className="gl-ws__path gl-mono">{w.path}</p>
                  </div>
                  <div className="gl-ws__meta">
                    <span className="gl-mono">{w.runs} runs</span>
                    {w.open_attention > 0
                      ? <span className="gl-chip gl-chip--amber">{w.open_attention} open attention</span>
                      : <span className="gl-chip gl-chip--outline">no open attention</span>}
                    <span className="gl-mono gl-dim">{fmtStamp(w.last_activity)}</span>
                  </div>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
        <div className="gl-col">
          <Panel i={3} id="ov-identity" title="Identity" kicker={PRODUCT.version}>
            <div className="gl-ident">
              <p className="gl-ident__name">PAA</p>
              <p className="gl-ident__tagline">{PRODUCT.tagline}</p>
              <p className="gl-ident__principle">{PRODUCT.principle}</p>
              <p className="gl-ident__meta gl-mono">{PRODUCT.category} · v{PRODUCT.version}</p>
            </div>
          </Panel>
          <Panel i={4} id="ov-attention" title="Attention" kicker={`${att.length} items`}>
            {att.length ? (
              <ul className="gl-attlist">
                {att.map((a) => <AttentionRow key={a.id} item={a} />)}
              </ul>
            ) : (
              <p className="gl-empty">No attention item matches this filter.</p>
            )}
          </Panel>
        </div>
      </div>
    </div>
  )
}

// ─── Runs zone ───────────────────────────────────────────────────────────────

interface RunListProps {
  selectedRunId: string
  onSelectRun: (id: string) => void
  filter: 'all' | RunScenarioStatus
  setFilter: (f: 'all' | RunScenarioStatus) => void
  sort: 'recency' | 'status'
  setSort: (s: 'recency' | 'status') => void
}

function RunRow({ run, selected, onSelect }: { run: Run; selected: boolean; onSelect: () => void }) {
  const gl = useGl()
  const ref = useRef<HTMLButtonElement>(null)
  const meta = STATUS[run.status]
  const show = () => { if (ref.current) gl.showPopover(ref.current, <RunPop run={run} />, `r-${run.id}`) }
  return (
    <li>
      <button
        ref={ref}
        className={`gl-runrow${selected ? ' is-sel' : ''}`}
        onMouseEnter={gl.canHover ? show : undefined}
        onFocus={gl.canHover ? show : undefined}
        onMouseLeave={gl.scheduleHide}
        onBlur={gl.scheduleHide}
        onClick={() => { gl.hidePopover(); onSelect() }}
        aria-current={selected ? 'true' : undefined}
      >
        <span className={`gl-runrow__halo gl-runrow__halo--${meta.tone}`} aria-hidden="true" />
        <span className="gl-runrow__id gl-mono">{run.id}</span>
        <span className="gl-runrow__label">{run.label}</span>
        <span className="gl-runrow__meta gl-mono">{fmtStamp(run.started_at)} · {fmtDur(run.duration_ms)}</span>
        <StatusChip status={run.status} />
      </button>
    </li>
  )
}

function DecisionCard({ d }: { d: Run['policy'][number] }) {
  const approved = d.decision === 'STATUS_APPROVED'
  return (
    <article className={`gl-decision${approved ? '' : ' is-blocked'}`}>
      <header className="gl-decision__head">
        <span className={`gl-chip gl-chip--${approved ? 'teal' : 'red'}`}>{approved ? 'STATUS_APPROVED' : 'STATUS_BLOCKED'}</span>
        <span className="gl-decision__perm gl-mono">{d.permission}</span>
        <RiskArc score={d.risk_score} />
      </header>
      <p className="gl-decision__proposed gl-mono">{d.proposed}</p>
      <p className="gl-decision__reason">{d.reason}</p>
      {d.anti_goal_match && (
        <p className="gl-decision__anti">anti-goal match: <span className="gl-mono">{d.anti_goal_match}</span></p>
      )}
      <p className="gl-decision__tags">
        {d.requires_human_gate && <span className="gl-chip gl-chip--amber">human gate required</span>}
        <span className="gl-chip gl-chip--outline">journaled before decision</span>
        <span className="gl-mono gl-dim">{fmtStamp(d.at)}</span>
      </p>
    </article>
  )
}

function ZoneRuns(p: RunListProps) {
  const gl = useGl()
  const run = getRun(p.selectedRunId) ?? primaryRun
  const q = gl.search.trim().toLowerCase()
  const visible = RUNS
    .filter((r) => p.filter === 'all' || r.status === p.filter)
    .filter((r) => !q || runMatches(r, q))
  const sorted = [...visible].sort((a, b) =>
    p.sort === 'status'
      ? STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || b.started_at.localeCompare(a.started_at)
      : b.started_at.localeCompare(a.started_at))
  const events = q
    ? run.events.filter((e) => lower(e.event_type + ' ' + e.summary).includes(q))
    : run.events
  return (
    <div className="gl-zone">
      <ZoneHead meta={ZONES[1]} />
      <div className="gl-grid gl-grid--runs">
        <Panel i={1} id="runs-list" title="Lineages" kicker={`${visible.length} of ${RUNS.length}`}>
          <div className="gl-runcontrols">
            <div className="gl-filterchips" role="group" aria-label="Filter lineages by status">
              <button className={p.filter === 'all' ? 'is-on' : ''} onClick={() => p.setFilter('all')}>All</button>
              {(['unknown', 'incomplete', 'recovered', 'blocked', 'committed'] as RunScenarioStatus[]).map((s) => (
                <button key={s} className={p.filter === s ? 'is-on' : ''} onClick={() => p.setFilter(s)}>
                  {STATUS[s].label}
                </button>
              ))}
            </div>
            <div className="gl-sortbtns" role="group" aria-label="Sort lineages">
              <button className={p.sort === 'recency' ? 'is-on' : ''} onClick={() => p.setSort('recency')}>Recent</button>
              <button className={p.sort === 'status' ? 'is-on' : ''} onClick={() => p.setSort('status')}>Status</button>
            </div>
          </div>
          <ul className="gl-runlist" tabIndex={0} role="region" aria-label="Lineage list — scrollable">
            {sorted.map((r) => (
              <RunRow key={r.id} run={r} selected={r.id === run.id} onSelect={() => p.onSelectRun(r.id)} />
            ))}
            {!sorted.length && <li><p className="gl-empty">No lineage matches this filter.</p></li>}
          </ul>
        </Panel>
        <div className="gl-col">
          <Panel i={2} id="runs-head" title="Run" kicker={run.scenario}>
            <div className="gl-runhead">
              <div className="gl-runhead__main">
                <p className="gl-runhead__id gl-mono">{run.id}</p>
                <p className="gl-runhead__label">{run.label}</p>
                <p className="gl-runhead__goal">{run.task.goal}</p>
                <p className="gl-runhead__meta gl-mono">
                  {fmtStamp(run.started_at)} → {run.ended_at ? fmtStamp(run.ended_at) : 'open'} · {fmtDur(run.duration_ms)} · {run.task.harness} {run.task.harness_version} · {run.task.modality}
                </p>
                <p className="gl-runhead__status"><StatusChip status={run.status} /></p>
              </div>
              <OrbitRing run={run} />
            </div>
            <Note>{run.caveat}</Note>
          </Panel>
          <div className="gl-grid gl-grid--runsurf">
            <Panel i={3} id="runs-mandate" title="Mandate" kicker={run.mandate.id}>
              <div className="gl-mandate">
                <p className="gl-mandate__row">
                  <span className="gl-mandate__id gl-mono">{run.mandate.id}</span>
                  <span className={`gl-chip gl-chip--${run.mandate.basis === 'explicit' ? 'teal' : 'amber'}`}>
                    {run.mandate.basis}
                  </span>
                </p>
                <p className="gl-mandate__req">
                  requester (asserted): <span className="gl-mono">{run.mandate.requester_asserted.kind} · {run.mandate.requester_asserted.id}</span>
                </p>
                <p><span className="gl-chip gl-chip--outline">identity is asserted, not authenticated</span></p>
                <dl className="gl-kv">
                  <div><dt>policy</dt><dd className="gl-mono">{run.mandate.policy.label}</dd></div>
                  <div><dt>policy sha256</dt><dd className="gl-mono" title={run.mandate.policy.sha256}>{fmtHash(run.mandate.policy.sha256, 16)}</dd></div>
                  <div><dt>workspace</dt><dd className="gl-mono">{run.mandate.scope.workspace}</dd></div>
                  <div><dt>mode</dt><dd className="gl-mono">{run.mandate.scope.permission_mode}</dd></div>
                  <div><dt>budget</dt><dd className="gl-mono">{fmtTokens(run.mandate.scope.budget.tokens)} tokens · {run.mandate.scope.budget.wall_clock_minutes} min</dd></div>
                </dl>
              </div>
            </Panel>
            <Panel i={4} id="runs-sandbox" title="Sandbox enclosure" kicker="containment field">
              <SandboxField run={run} />
            </Panel>
          </div>
          <Panel i={5} id="runs-rail" title="Phase rail" kicker="depth timeline">
            <PhaseRail run={run} />
          </Panel>
          <div className="gl-grid gl-grid--runsub">
            <Panel i={6} id="runs-events" title="Ledger events" kicker={`${events.length} events`}>
              <ul className="gl-events" tabIndex={0} role="region" aria-label="Ledger event list — scrollable">
                {events.map((e) => {
                  const tier = tierOfEvent(e)
                  return (
                    <li key={`${e.seq}-${e.event_id}`}>
                      <button className="gl-eventrow" onClick={() => gl.openInspector({ kind: 'event', runId: run.id, seq: e.seq })}>
                        <span className="gl-eventrow__time gl-mono">{fmtClock(e.recorded_at)}</span>
                        <span className="gl-eventrow__type gl-mono">{e.event_type}</span>
                        {tier && (
                          <span className={`gl-tiertag gl-tiertag--${tier === 'T2' ? 'teal' : 'violet'}`}>
                            {tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
                          </span>
                        )}
                        <span className="gl-eventrow__sum">{e.summary}</span>
                      </button>
                    </li>
                  )
                })}
                {!events.length && <li><p className="gl-empty">No event matches this filter.</p></li>}
              </ul>
            </Panel>
            <Panel i={7} id="runs-policy" title="Policy decisions" kicker="deterministic · model-free">
              {run.policy.map((d) => <DecisionCard key={d.id} d={d} />)}
              <p className="gl-dim gl-policyfoot">
                Proposals are journaled before the decision — the ledger sees them first.
                {' '}A model can be argued into yes; this table cannot.
              </p>
            </Panel>
          </div>
        </div>
      </div>
    </div>
  )
}

// ─── Evidence zone ───────────────────────────────────────────────────────────

function FileRow({ run, file }: { run: Run; file: ChangedFile }) {
  const gl = useGl()
  return (
    <button className="gl-filerow" onClick={() => gl.openInspector({ kind: 'file', runId: run.id, path: file.path })}>
      <span className={`gl-filebadge gl-filebadge--${file.status}`}>{file.status}</span>
      <span className="gl-filerow__path gl-mono">{file.path}</span>
      <span className="gl-mono gl-dim">+{file.additions} −{file.deletions}</span>
    </button>
  )
}

function TestRow({ t }: { t: TestResult }) {
  return (
    <li className="gl-testrow">
      <span className={`gl-teststate gl-teststate--${t.state}`}>{t.state === 'pass' ? 'PASS' : 'FAIL'}</span>
      <span className="gl-testrow__name gl-mono">{t.name}</span>
      <SourceChip source={t.source} />
      {t.tier && <TierChip tier={t.tier} />}
      <span className="gl-mono gl-dim">{fmtDur(t.duration_ms)}</span>
      {t.note && <p className="gl-testrow__note">{t.note}</p>}
    </li>
  )
}

function ZoneEvidence({ selectedRunId, onSelectRun }: { selectedRunId: string; onSelectRun: (id: string) => void }) {
  const gl = useGl()
  const run = getRun(selectedRunId) ?? primaryRun
  const bundle = run.bundle
  const q = gl.search.trim().toLowerCase()
  const verifying = gl.verify?.runId === run.id
  const litCount = verifying ? gl.verify?.lit ?? 0 : null
  const files = q ? run.workspace.files.filter((f) => lower(f.path).includes(q)) : run.workspace.files
  const report = q && bundle
    ? bundle.report.filter((r) => lower(r.label + ' ' + r.value).includes(q))
    : bundle?.report ?? []
  const bundled = RUNS.filter((r) => r.bundle)

  if (!bundle) {
    const why: Record<string, string> = {
      denied: 'The lineage was blocked before any workspace mutation — there is nothing to attest.',
      interrupted: 'The lineage was rolled back; compensation was authored as a new lineage. No bundle was sealed.',
      unknown: 'The outcome is unknown and parked for a human decision — no bundle was sealed.',
    }
    return (
      <div className="gl-zone">
        <ZoneHead meta={ZONES[2]} />
        <div className="gl-grid gl-grid--single">
          <Panel i={1} id="ev-empty" title="No attested bundle" kicker={run.id}>
            <p className="gl-empty-big">{why[run.scenario] ?? 'No attested bundle exists for this lineage.'}</p>
            <Note tone="frost">{run.caveat}</Note>
            <div className="gl-switchruns">
              <p className="gl-kicker">Lineages with bundles</p>
              {bundled.map((r) => (
                <button key={r.id} className={`gl-btn gl-btn--ghost${r.id === run.id ? ' is-on' : ''}`} onClick={() => onSelectRun(r.id)}>
                  <IcoArrow /> {r.id} · {r.bundle!.verification.state}
                </button>
              ))}
            </div>
          </Panel>
        </div>
      </div>
    )
  }

  const v = bundle.verification
  return (
    <div className="gl-zone">
      <ZoneHead meta={ZONES[2]} />
      <div className="gl-switchruns gl-switchruns--inline gl-anim" style={{ '--i': 1 } as CSSProperties}>
        <p className="gl-kicker">Bundle for</p>
        {bundled.map((r) => (
          <button key={r.id} className={`gl-btn gl-btn--ghost${r.id === run.id ? ' is-on' : ''}`} onClick={() => onSelectRun(r.id)}>
            {r.id} · {r.bundle!.verification.state}
          </button>
        ))}
      </div>
      <div className="gl-grid gl-grid--ev1">
        <Panel i={1} id="ev-files" title="Changed files" kicker={`${run.workspace.files.length} paths · observed (T1)`}>
          <ul className="gl-filelist">
            {files.map((f) => <li key={f.path}><FileRow run={run} file={f} /></li>)}
            {!files.length && <li><p className="gl-empty">No workspace delta was recorded.</p></li>}
          </ul>
          {run.workspace.git.status_short && (
            <div className="gl-gitstate">
              <p className="gl-kicker">git status</p>
              <pre className="gl-mono">{run.workspace.git.status_short}</pre>
              <p className="gl-mono gl-dim">head {fmtHash(run.workspace.git.head_after, 12)} · dirty: {String(run.workspace.git.dirty)} · commits: {run.workspace.git.commits}</p>
            </div>
          )}
        </Panel>
        <Panel i={2} id="ev-diff" title="Unified diff" kicker="additions teal · deletions red">
          <DiffReader diff={run.workspace.diff} />
        </Panel>
      </div>
      <div className="gl-grid gl-grid--ev2">
        <Panel i={3} id="ev-tests" title="Tests" kicker={`${bundle.observed_tests} observed · ${bundle.asserted_tests} asserted`}>
          <TestStrip tests={run.tests} />
          <p className="gl-legend">
            <span className="gl-legend__item"><i className="gl-segmini gl-segmini--pass" />pass (observed)</span>
            <span className="gl-legend__item"><i className="gl-segmini gl-segmini--fail" />fail</span>
            <span className="gl-legend__item"><i className="gl-segmini gl-segmini--asserted" />asserted (outline)</span>
          </p>
          <ul className="gl-testlist">
            {run.tests.map((t, i) => <TestRow key={`${t.name}-${i}`} t={t} />)}
          </ul>
        </Panel>
        <Panel i={4} id="ev-bundle" title="Attested bundle" kicker={bundle.bundle_id}>
          <div className="gl-bundle">
            <dl className="gl-kv">
              <div><dt>bundle</dt><dd className="gl-mono">{bundle.bundle_id}</dd></div>
              <div><dt>schema</dt><dd className="gl-mono">{bundle.schema}</dd></div>
              <div><dt>created</dt><dd className="gl-mono">{fmtStamp(bundle.created_at)}</dd></div>
              <div><dt>location</dt><dd className="gl-mono">{bundle.location}</dd></div>
            </dl>
            <p className="gl-kicker">Sections</p>
            <ul className="gl-sections">
              {bundle.sections.map((s) => (
                <li key={s.name} className="gl-section">
                  <span className="gl-section__name gl-mono">{s.name}</span>
                  <span className="gl-section__rows gl-mono">{s.rows} rows · {fmtBytes(s.bytes)}</span>
                  <span className="gl-section__sha gl-mono" title={s.sha256}>{fmtHash(s.sha256, 16)}</span>
                  <span className="gl-section__sum">{s.summary}</span>
                </li>
              ))}
            </ul>
            <div className="gl-chainroot">
              <span className="gl-kicker">chain_root</span>
              <span className="gl-mono">{bundle.chain_root}</span>
            </div>
            <div className="gl-sigplate">
              <span className="gl-kicker">Signature</span>
              <p className="gl-sigplate__line gl-mono">ed25519 · {bundle.signature.key_id} · self-asserted (no pin)</p>
              <p className="gl-sigplate__note">{bundle.signature.key_trust}</p>
            </div>
            <p className="gl-kicker">Commands</p>
            <ul className="gl-cmds">
              {bundle.commands.map((c) => (
                <li key={c.command} className="gl-cmd">
                  <span className="gl-cmd__line gl-mono">{c.command}</span>
                  <SourceChip source={c.source} />
                  <span className={`gl-exit gl-exit--${c.exit_code === 0 ? 'ok' : 'fail'} gl-mono`}>exit {c.exit_code}</span>
                  {c.note && <span className="gl-cmd__note">{c.note}</span>}
                </li>
              ))}
            </ul>
            <div className="gl-verify">
              <div className="gl-verify__head">
                <span className={`gl-chip gl-chip--${vTone(v.state)}`}>{v.state}</span>
                <span className="gl-mono gl-dim">exit {v.exit_code} · {fmtStamp(v.verified_at)}</span>
                <button className="gl-btn gl-btn--teal" onClick={() => gl.startVerify(run.id)} disabled={verifying}>
                  {verifying ? `Verifying ${(litCount ?? 0)}/${v.checks.length}…` : 'Verify bundle (mock)'}
                </button>
              </div>
              <Shards
                checks={v.checks}
                lit={litCount}
                onInspect={(i) => gl.openInspector({ kind: 'check', runId: run.id, index: i })}
              />
              <ul className="gl-checklist">
                {v.checks.map((c, i) => (
                  <li key={c.name}>
                    <button className="gl-checkrow" onClick={() => gl.openInspector({ kind: 'check', runId: run.id, index: i })}>
                      <span className={`gl-okchip ${c.ok ? 'is-ok' : 'is-fail'}`}>{c.ok ? 'OK' : 'FAIL'}</span>
                      <span className="gl-checkrow__name gl-mono">{c.name}</span>
                      <span className="gl-checkrow__detail">{c.detail}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </Panel>
      </div>
      <div className="gl-grid gl-grid--single">
        <Panel i={5} id="ev-report" title="Report — the eleven items" kicker="§6.2">
          <ol className="gl-report">
            {report.map((r) => (
              <li key={r.n} className="gl-report__item">
                <span className="gl-report__n gl-mono">{String(r.n).padStart(2, '0')}</span>
                <div className="gl-report__main">
                  <p className="gl-report__label">{r.label}</p>
                  <p className="gl-report__value">{r.value}</p>
                </div>
                <span className="gl-report__prov gl-mono">{r.provenance}</span>
              </li>
            ))}
            {!report.length && <li><p className="gl-empty">No report item matches this filter.</p></li>}
          </ol>
        </Panel>
      </div>
    </div>
  )
}

// ─── Recovery zone ───────────────────────────────────────────────────────────

function ShatterMark() {
  return (
    <svg className="gl-shatter" viewBox="0 0 96 96" aria-hidden="true">
      <rect x="8" y="8" width="80" height="80" rx="14" fill="none" stroke="rgba(234,242,255,0.22)" strokeDasharray="58 14 42 18" />
      <path d="M46 8 L52 30 L44 44 L58 58 L50 88" fill="none" stroke="rgba(244,196,96,0.6)" strokeWidth="1.2" />
      <path d="M52 30 L68 26 M44 44 L30 48 M58 58 L74 62" fill="none" stroke="rgba(244,196,96,0.38)" strokeWidth="1" />
    </svg>
  )
}

function ZoneRecovery({ decision, onDecide }: {
  decision: { action: string; at: string } | null
  onDecide: (action: string) => void
}) {
  const gl = useGl()
  const rec = getRun('run-c447a1')
  const unk = getRun('run-5b6f30')
  return (
    <div className="gl-zone">
      <ZoneHead meta={ZONES[3]} />
      <div className="gl-grid gl-grid--rec">
        {rec && (
          <Panel i={1} id="rec-c447a1" title="Shattered containment" kicker="run-c447a1 · interrupted → ROLLED_BACK">
            <div className="gl-rec">
              <div className="gl-crashplate">
                <ShatterMark />
                <div className="gl-crashplate__main">
                  <p className="gl-kicker">Crash classification</p>
                  <p className="gl-crashplate__state gl-mono">resource_killed · memory</p>
                  <p className="gl-dim">{rec.recovery!.crash.note}</p>
                  <p className="gl-mono gl-dim">{fmtStamp(rec.recovery!.crash.at)}</p>
                </div>
              </div>
              <div className="gl-recblock">
                <p className="gl-kicker">Workspace drift ({rec.recovery!.workspace_drift.length})</p>
                <div className="gl-driftchips">
                  {rec.recovery!.workspace_drift.map((d) => <span key={d} className="gl-driftchip gl-mono">{d}</span>)}
                </div>
              </div>
              <div className="gl-recblock">
                <p className="gl-kicker">Checkpoints</p>
                <div className="gl-ckpt">
                  {[...rec.recovery!.checkpoints].sort((a, b) => a.at.localeCompare(b.at)).map((c) => (
                    <div key={c.id} className="gl-ckpt__node">
                      <span className="gl-ckpt__orb" />
                      <span className="gl-ckpt__id gl-mono">{c.id}</span>
                      <span className="gl-mono gl-dim">{fmtClock(c.at)} · {c.files} files</span>
                      <span className="gl-ckpt__note">{c.note}</span>
                    </div>
                  ))}
                </div>
              </div>
              <div className="gl-recblock">
                <p className="gl-kicker">Reconciliation sequence</p>
                <ol className="gl-steps">
                  {rec.recovery!.reconciliation.map((s, i) => (
                    <li key={i}><span className="gl-step__n gl-mono">{i + 1}</span><p>{s}</p></li>
                  ))}
                </ol>
              </div>
              <div className="gl-recblock">
                <p className="gl-kicker">Compensation — a new lineage, never an undo</p>
                {rec.recovery!.compensation?.actions.map((a, i) => (
                  <div key={a} className="gl-compplate">
                    <p className="gl-mono">{a}</p>
                    <span className="gl-chip gl-chip--teal">{rec.recovery!.compensation!.statuses[i]}</span>
                  </div>
                ))}
              </div>
              <Note tone="amber">{rec.recovery!.decision_note}</Note>
              <button className="gl-btn gl-btn--ghost" onClick={() => gl.goRun(rec.id)}>
                <IcoArrow /> Open run-c447a1 in Runs
              </button>
            </div>
          </Panel>
        )}
        {unk && (
          <Panel i={2} id="rec-5b6f30" title="Decision space" kicker="run-5b6f30 · UNKNOWN_OUTCOME" className="gl-panel--amberlit">
            <div className="gl-unknown">
              <div className="gl-unknown__head">
                <span className="gl-chip gl-chip--amber">UNKNOWN_OUTCOME</span>
                <span className="gl-unknown__motto">unknown is not failure</span>
              </div>
              <p className="gl-unknown__sum">{unk.summary}</p>
              <div className="gl-driftchips">
                {unk.recovery!.workspace_drift.map((d) => <span key={d} className="gl-driftchip gl-mono">{d}</span>)}
              </div>
              <Note tone="amber">{unk.recovery!.decision_note}</Note>
              {!decision ? (
                <div className="gl-decisionspace">
                  <p className="gl-kicker">Human decision required — nothing re-runs on its own</p>
                  <div className="gl-decisionspace__actions">
                    <button className="gl-btn gl-btn--frost" onClick={() => onDecide('Inspect workspace')}>Inspect workspace</button>
                    <button className="gl-btn gl-btn--frost" onClick={() => onDecide('Discard workspace')}>Discard workspace</button>
                    <button className="gl-btn gl-btn--frost" onClick={() => onDecide('Escalate')}>Escalate</button>
                  </div>
                </div>
              ) : (
                <div className="gl-decided">
                  <div className="gl-decided__head">
                    <span className="gl-chip gl-chip--frost">DECIDED (MOCK)</span>
                    <button className="gl-btn gl-btn--ghost" onClick={() => onDecide('')}>Revise decision</button>
                  </div>
                  <p className="gl-decided__line">
                    Decision: <strong>{decision.action}</strong>
                  </p>
                  <p className="gl-mono gl-dim">recorded {fmtStamp(decision.at)} · appended to the mock ledger</p>
                  <p className="gl-dim">A crash must not silently become consent — the decision is recorded before anything resumes or is discarded.</p>
                </div>
              )}
              <button className="gl-btn gl-btn--ghost" onClick={() => gl.goRun(unk.id)}>
                <IcoArrow /> Open run-5b6f30 in Runs
              </button>
            </div>
          </Panel>
        )}
      </div>
    </div>
  )
}

// ─── Authority zone ──────────────────────────────────────────────────────────

function MandateRow({ run }: { run: Run }) {
  const gl = useGl()
  const inferred = run.mandate.basis !== 'explicit'
  return (
    <article className={`gl-mrow${inferred ? ' is-inferred' : ''}`}>
      <header className="gl-mrow__head">
        <button className="gl-mrow__id gl-mono" onClick={() => gl.goRun(run.id)}>{run.id}</button>
        <span className={`gl-chip gl-chip--${inferred ? 'amber' : 'teal'}`}>{run.mandate.basis.toUpperCase()}</span>
      </header>
      <p className="gl-mrow__req gl-mono">{run.mandate.id} · {run.mandate.requester_asserted.kind} · {run.mandate.requester_asserted.id}</p>
      <p className="gl-mrow__meta gl-mono">{run.mandate.policy.label} · {run.mandate.scope.permission_mode} · {fmtTokens(run.mandate.scope.budget.tokens)} tokens</p>
      {inferred && <p className="gl-mrow__honesty">no authority was recorded — the inferred basis is itself evidence</p>}
    </article>
  )
}

function ZoneAuthority({ extraApprovals, onEndorse }: {
  extraApprovals: ApprovalRow[]
  onEndorse: (row: ApprovalRow) => void
}) {
  const gl = useGl()
  const [note, setNote] = useState('')
  const deniedRun = getRun('run-91bd0e')!
  const primary = primaryRun
  const bundle = primary.bundle!
  const approvals = [...bundle.approvals, ...extraApprovals]
  const q = gl.search.trim().toLowerCase()
  const mandates = q ? RUNS.filter((r) => runMatches(r, q)) : RUNS
  const grants = ALL_PERMS.filter((p) => WW_GRANTS.includes(p))
  const denies = ALL_PERMS.filter((p) => !WW_GRANTS.includes(p))

  const endorse = (decision: 'approved' | 'changes_requested') => {
    const row: ApprovalRow = {
      approver_asserted: { kind: 'human:reviewer', id: 'you@workstation (mock)' },
      decision,
      note: note.trim() || '(no note provided)',
      recorded_at: new Date().toISOString(),
    }
    onEndorse(row)
    setNote('')
    gl.announce(
      decision === 'approved'
        ? 'Endorsement recorded (mock): approved — appended to the approvals section.'
        : 'Endorsement recorded (mock): changes requested — appended to the approvals section.',
    )
  }

  return (
    <div className="gl-zone">
      <ZoneHead meta={ZONES[4]} />
      <div className="gl-grid gl-grid--auth">
        <Panel i={1} id="auth-mandates" title="Mandates" kicker="basis per lineage">
          {mandates.map((r) => <MandateRow key={r.id} run={r} />)}
          {!mandates.length && <p className="gl-empty">No mandate matches this filter.</p>}
        </Panel>
        <Panel i={2} id="auth-perms" title="Permission constellation" kicker="workspace_write profile">
          <div className="gl-perms">
            <div className="gl-permcluster">
              <p className="gl-kicker">Granted ({grants.length})</p>
              <ul>
                {grants.map((p) => (
                  <li key={p} className="gl-perm is-granted"><span className="gl-perm__orb" aria-hidden="true" /><span className="gl-mono">{p}</span></li>
                ))}
              </ul>
            </div>
            <div className="gl-permcluster">
              <p className="gl-kicker">Denied ({denies.length})</p>
              <ul>
                {denies.map((p) => (
                  <li key={p} className="gl-perm is-denied"><span className="gl-perm__orb" aria-hidden="true" /><span className="gl-mono">{p}</span></li>
                ))}
              </ul>
            </div>
          </div>
          <p className="gl-dim gl-permfoot">A profile grants; it never negotiates. Denied permissions stay denied for the whole lineage — proposals that need them are blocked, not re-asked.</p>
        </Panel>
      </div>
      <div className="gl-grid gl-grid--auth gl-grid--gap">
        <Panel i={3} id="auth-refusal" title="Refusal record" kicker="run-91bd0e · blocked">
          {deniedRun.policy.map((d) => <DecisionCard key={d.id} d={d} />)}
          <Note tone="red">{deniedRun.caveat}</Note>
          <p className="gl-dim">{deniedRun.summary}</p>
          <button className="gl-btn gl-btn--ghost" onClick={() => gl.goRun(deniedRun.id)}>
            <IcoArrow /> Open run-91bd0e in Runs
          </button>
        </Panel>
        <Panel i={4} id="auth-approval" title="Approval flow" kicker={`${bundle.bundle_id} · primary`}>
          <ul className="gl-approvals">
            {approvals.map((a, i) => (
              <li key={i} className="gl-approval">
                <div className="gl-approval__head">
                  <span className={`gl-chip gl-chip--${a.decision === 'approved' ? 'teal' : a.decision === 'changes_requested' ? 'amber' : 'red'}`}>{a.decision}</span>
                  <span className="gl-mono gl-dim">{fmtStamp(a.recorded_at)}</span>
                </div>
                <p className="gl-approval__by gl-mono">{a.approver_asserted.kind} · {a.approver_asserted.id}</p>
                <p className="gl-approval__note">{a.note}</p>
              </li>
            ))}
          </ul>
          <div className="gl-endorse">
            <p className="gl-kicker">Record an endorsement (mock)</p>
            <label className="gl-sr" htmlFor="gl-endorse-note">Review note</label>
            <textarea id="gl-endorse-note" className="gl-textarea" rows={2}
              placeholder="Review note — recorded with the endorsement"
              value={note} onChange={(e) => setNote(e.target.value)} />
            <div className="gl-endorse__actions">
              <button className="gl-btn gl-btn--teal" onClick={() => endorse('approved')}>Approve</button>
              <button className="gl-btn gl-btn--amber" onClick={() => endorse('changes_requested')}>Request changes</button>
            </div>
            <p><span className="gl-chip gl-chip--outline">approver identity is asserted</span></p>
          </div>
        </Panel>
      </div>
    </div>
  )
}

// ─── Inspector layer (L2 — focused) ─────────────────────────────────────────

function InspectorView({ ins }: { ins: Inspector }) {
  const run = getRun(ins.runId) ?? primaryRun
  switch (ins.kind) {
    case 'event': {
      const e = run.events.find((x) => x.seq === ins.seq)
      if (!e) return null
      const tier = tierOfEvent(e)
      return (
        <>
          <header className="gl-inspector__head">
            <div>
              <p className="gl-kicker">Ledger event · seq {e.seq}</p>
              <h2 className="gl-inspector__title gl-mono">{e.event_type}</h2>
            </div>
            {tier && <TierChip tier={tier} />}
          </header>
          <div className="gl-inspector__body">
            <p className="gl-inspector__sum">{e.summary}</p>
            {e.detail && <p className="gl-inspector__detail">{e.detail}</p>}
            <dl className="gl-kv">
              <div><dt>recorded_at</dt><dd className="gl-mono">{e.recorded_at}</dd></div>
              <div><dt>event_id</dt><dd className="gl-mono">{e.event_id}</dd></div>
              <div><dt>correlation_id</dt><dd className="gl-mono">{e.correlation_id}</dd></div>
              {e.agent_role && <div><dt>agent_role</dt><dd className="gl-mono">{e.agent_role}</dd></div>}
              {e.phase_after && <div><dt>phase_after</dt><dd className="gl-mono">{e.phase_after}</dd></div>}
            </dl>
            <p className="gl-kicker">Hash chain</p>
            <dl className="gl-kv gl-kv--hash">
              <div><dt>prev_hash</dt><dd className="gl-mono">{e.prev_hash}</dd></div>
              <div><dt>event_hash</dt><dd className="gl-mono">{e.event_hash}</dd></div>
            </dl>
            {e.payload && Object.keys(e.payload).length > 0 && (
              <>
                <p className="gl-kicker">Payload</p>
                <dl className="gl-kv">
                  {Object.entries(e.payload).map(([k, val]) => (
                    <div key={k}><dt>{k}</dt><dd className="gl-mono">{String(val)}</dd></div>
                  ))}
                </dl>
              </>
            )}
          </div>
        </>
      )
    }
    case 'file': {
      const f = run.workspace.files.find((x) => x.path === ins.path)
      if (!f) return null
      const section = splitDiff(run.workspace.diff).find((s) => s.path === f.path)
      return (
        <>
          <header className="gl-inspector__head">
            <div>
              <p className="gl-kicker">Changed file · observed (T1)</p>
              <h2 className="gl-inspector__title gl-mono">{f.path}</h2>
            </div>
            <span className={`gl-filebadge gl-filebadge--${f.status}`}>{f.status}</span>
          </header>
          <div className="gl-inspector__body">
            <dl className="gl-kv">
              <div><dt>additions</dt><dd className="gl-mono">+{f.additions}</dd></div>
              <div><dt>deletions</dt><dd className="gl-mono">−{f.deletions}</dd></div>
              <div><dt>size</dt><dd className="gl-mono">{fmtBytes(f.size_bytes)}</dd></div>
              <div><dt>sha256</dt><dd className="gl-mono">{f.sha256}</dd></div>
            </dl>
            <p className="gl-kicker">Diff hunk</p>
            {section ? <DiffReader diff={section.body} single /> : <p className="gl-empty">No hunk recorded for this file.</p>}
          </div>
        </>
      )
    }
    case 'check': {
      const bundle = run.bundle
      if (!bundle) return null
      const c = bundle.verification.checks[ins.index]
      if (!c) return null
      return (
        <>
          <header className="gl-inspector__head">
            <div>
              <p className="gl-kicker">Verification check · {ins.index + 1} of {bundle.verification.checks.length}</p>
              <h2 className="gl-inspector__title gl-mono">{c.name}</h2>
            </div>
            <span className={`gl-okchip ${c.ok ? 'is-ok' : 'is-fail'}`}>{c.ok ? 'OK' : 'FAIL'}</span>
          </header>
          <div className="gl-inspector__body">
            <p className="gl-inspector__sum">{c.detail}</p>
            <dl className="gl-kv">
              <div><dt>state</dt><dd><span className={`gl-chip gl-chip--${vTone(bundle.verification.state)}`}>{bundle.verification.state}</span></dd></div>
              <div><dt>exit_code</dt><dd className="gl-mono">{bundle.verification.exit_code}</dd></div>
              <div><dt>verified_at</dt><dd className="gl-mono">{bundle.verification.verified_at}</dd></div>
              <div><dt>bundle</dt><dd className="gl-mono">{bundle.bundle_id}</dd></div>
            </dl>
            <Note tone="frost">
              Verification states are the output of `paa verify`, never a bundle field. The mock verify button replays the recorded result.
            </Note>
          </div>
        </>
      )
    }
    case 'call': {
      const c = run.toolCalls.find((x) => x.id === ins.callId)
      if (!c) return null
      return (
        <>
          <header className="gl-inspector__head">
            <div>
              <p className="gl-kicker">Tool call · {c.tool}</p>
              <h2 className="gl-inspector__title">{c.label}</h2>
            </div>
            <TierChip tier={c.tier} />
          </header>
          <div className="gl-inspector__body">
            <p className="gl-inspector__sum">{c.summary}</p>
            <dl className="gl-kv">
              <div><dt>at</dt><dd className="gl-mono">{c.at}</dd></div>
              <div><dt>tool</dt><dd className="gl-mono">{c.tool}</dd></div>
              <div><dt>target</dt><dd className="gl-mono">{c.argv_or_target}</dd></div>
              <div><dt>mediation</dt><dd className="gl-mono">{c.mediation}</dd></div>
              <div><dt>outcome</dt><dd><span className={`gl-chip gl-chip--${c.outcome === 'deny' ? 'red' : c.outcome === 'ask' ? 'amber' : 'teal'}`}>{c.outcome}</span></dd></div>
              {c.duration_ms != null && <div><dt>duration</dt><dd className="gl-mono">{fmtDur(c.duration_ms)}</dd></div>}
            </dl>
            {(c.pre_sha256 || c.post_sha256) && (
              <>
                <p className="gl-kicker">Content digests (T2 journal)</p>
                <dl className="gl-kv gl-kv--hash">
                  {c.pre_sha256 && <div><dt>pre_sha256</dt><dd className="gl-mono">{c.pre_sha256}</dd></div>}
                  {c.post_sha256 && <div><dt>post_sha256</dt><dd className="gl-mono">{c.post_sha256}</dd></div>}
                </dl>
              </>
            )}
            <Note tone="frost">
              {c.tier === 'T2'
                ? 'Mediated (T2) — this call crossed a PAA-controlled boundary; the proposal was journalled before the decision.'
                : 'Observed (T1) — discovered from outside the harness. The flight record never infers a tool call from a file change.'}
            </Note>
          </div>
        </>
      )
    }
  }
}

function inspectorAria(ins: Inspector): string {
  switch (ins.kind) {
    case 'event': return 'Ledger event inspector'
    case 'file': return 'Changed file inspector'
    case 'check': return 'Verification check inspector'
    case 'call': return 'Tool call inspector'
  }
}

function InspectorLayer({ ins, onClose }: { ins: Inspector; onClose: () => void }) {
  const ref = useRef<HTMLElement | null>(null)
  useEffect(() => { ref.current?.focus() }, [])
  return (
    <div className="gl-inspect-layer" onClick={onClose} role="presentation">
      <section
        ref={ref}
        className="gl-inspector"
        role="dialog"
        aria-modal="true"
        aria-label={inspectorAria(ins)}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <button className="gl-inspector__close" onClick={onClose} aria-label="Close inspector"><IcoClose /></button>
        <InspectorView ins={ins} />
      </section>
    </div>
  )
}

// ─── Chrome: ambient field, topbar, dock, footer ─────────────────────────────

function AmbientField() {
  return (
    <div className="gl-ambient" aria-hidden="true">
      <div className="gl-aurora gl-aurora--teal" />
      <div className="gl-aurora gl-aurora--violet" />
      <div className="gl-aurora gl-aurora--blue" />
      {STARS.map((s, i) => (
        <i key={i} className="gl-star" style={{ left: `${s.x}%`, top: `${s.y}%`, width: s.d, height: s.d, opacity: s.o }} />
      ))}
    </div>
  )
}

function Dock({ zone, onZone }: { zone: Zone; onZone: (z: Zone) => void }) {
  return (
    <nav className="gl-dock gl-glass" aria-label="Zones">
      {ZONES.map((z) => {
        const Ico = ZONE_ICONS[z.id]
        const current = zone === z.id
        return (
          <button
            key={z.id}
            className={`gl-dock__item${current ? ' is-current' : ''}`}
            onClick={() => onZone(z.id)}
            aria-label={z.label}
            aria-current={current ? 'page' : undefined}
          >
            <span className="gl-dock__ico" aria-hidden="true"><Ico /></span>
            <span className="gl-dock__lbl">{z.label}</span>
          </button>
        )
      })}
    </nav>
  )
}

// ─── Concept root ────────────────────────────────────────────────────────────

export default function Concept() {
  const [zone, setZoneState] = useState<Zone>('overview')
  const [navZone, setNavZone] = useState<Zone>('overview') // dock highlight follows intent immediately
  const [exitZone, setExitZone] = useState<Zone | null>(null)
  const [selectedRunId, setSelectedRunId] = useState<string>(primaryRun.id)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<'all' | RunScenarioStatus>('all')
  const [sort, setSort] = useState<'recency' | 'status'>('recency')
  const [inspector, setInspector] = useState<Inspector | null>(null)
  const [popover, setPopover] = useState<PopoverState | null>(null)
  const [focusedPanel, setFocusedPanel] = useState<string | null>(null)
  const [verify, setVerify] = useState<{ runId: string; lit: number } | null>(null)
  const [unknownDecision, setUnknownDecision] = useState<{ action: string; at: string } | null>(null)
  const [extraApprovals, setExtraApprovals] = useState<ApprovalRow[]>([])
  const [live, setLive] = useState<{ msg: string; id: number }>({ msg: '', id: 0 })
  const [docHidden, setDocHidden] = useState(false)

  const rootRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const inspectorTriggerRef = useRef<HTMLElement | null>(null)
  const popAnchorRef = useRef<HTMLElement | null>(null)
  const popTimer = useRef<number | undefined>(undefined)
  const rafRef = useRef(0)
  const timersRef = useRef<number[]>([])
  const zoneRef = useRef(zone)
  const exitRef = useRef(exitZone)
  zoneRef.current = zone
  exitRef.current = exitZone

  const reduced = useMemo(
    () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)').matches : false),
    [],
  )
  const canHover = useMemo(
    () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(hover: hover) and (pointer: fine)').matches : false),
    [],
  )

  const announce = useCallback((msg: string) => setLive((p) => ({ msg, id: p.id + 1 })), [])

  // — popover plumbing —
  const showPopover = useCallback((anchor: HTMLElement, content: ReactNode, id: string) => {
    window.clearTimeout(popTimer.current)
    popAnchorRef.current = anchor
    const r = anchor.getBoundingClientRect()
    const below = r.top < 190
    const w = Math.min(300, window.innerWidth - 24)
    const lo = w / 2 + 12
    const x = Math.min(Math.max(r.left + r.width / 2, lo), Math.max(lo, window.innerWidth - w / 2 - 12))
    const y = below ? r.bottom + 10 : r.top - 10
    setPopover({ x, y, below, content, id })
  }, [])
  const hidePopover = useCallback(() => {
    window.clearTimeout(popTimer.current)
    setPopover(null)
  }, [])
  const scheduleHide = useCallback(() => {
    window.clearTimeout(popTimer.current)
    popTimer.current = window.setTimeout(() => setPopover(null), 170)
  }, [])
  const keepPopover = useCallback(() => window.clearTimeout(popTimer.current), [])

  // — inspector plumbing —
  const openInspector = useCallback((ins: Inspector) => {
    window.clearTimeout(popTimer.current)
    setPopover(null)
    inspectorTriggerRef.current = (document.activeElement as HTMLElement | null) ?? null
    setInspector(ins)
  }, [])
  const closeInspector = useCallback(() => {
    setInspector(null)
    inspectorTriggerRef.current?.focus?.()
    inspectorTriggerRef.current = null
  }, [])

  // — zone transitions (old recedes 200ms → new rises 250ms, staggered 40ms) —
  const switchZone = useCallback((z: Zone) => {
    if (z === zoneRef.current || exitRef.current) return
    window.clearTimeout(popTimer.current)
    setPopover(null)
    setFocusedPanel(null)
    setNavZone(z)
    if (reduced) { setZoneState(z); return }
    setExitZone(zoneRef.current)
    const t = window.setTimeout(() => { setZoneState(z); setExitZone(null) }, 200)
    timersRef.current.push(t)
  }, [reduced])

  const goRun = useCallback((runId: string) => {
    window.clearTimeout(popTimer.current)
    setPopover(null)
    setSelectedRunId(runId)
    switchZone('runs')
  }, [switchZone])

  // — mock verify: shards light one by one, then the recorded state lands —
  const startVerify = useCallback((runId: string) => {
    const run = getRun(runId)
    const bundle = run?.bundle
    if (!run || !bundle) return
    if (verify?.runId === runId) return
    window.clearTimeout(popTimer.current)
    setPopover(null)
    const n = bundle.verification.checks.length
    setVerify({ runId, lit: 0 })
    announce(`Verifying bundle ${bundle.bundle_id} (mock) — running ${n} checks`)
    for (let i = 1; i <= n; i++) {
      const t = window.setTimeout(() => {
        setVerify((v) => (v && v.runId === runId ? { ...v, lit: i } : v))
      }, 340 * i)
      timersRef.current.push(t)
    }
    const done = window.setTimeout(() => {
      setVerify(null)
      announce(`Verification complete (mock): ${bundle.verification.state} — exit code ${bundle.verification.exit_code}`)
    }, 340 * (n + 1))
    timersRef.current.push(done)
  }, [verify, announce])

  // — recovery decision (mock) —
  const decideUnknown = useCallback((action: string) => {
    if (action === '') {
      setUnknownDecision(null)
      announce('Decision withdrawn (mock) — run-5b6f30 is awaiting a human decision again.')
      return
    }
    setUnknownDecision({ action, at: new Date().toISOString() })
    announce(`Decision recorded (mock): ${action} — appended for run-5b6f30.`)
  }, [announce])

  // — Esc order: inspector → popover → panel focus —
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (inspector) { closeInspector(); return }
      if (popover) { hidePopover(); popAnchorRef.current?.focus?.(); return }
      if (focusedPanel) setFocusedPanel(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [inspector, popover, focusedPanel, closeInspector, hidePopover])

  // — pause the ambient drift while the tab is hidden —
  useEffect(() => {
    const onVis = () => setDocHidden(document.hidden)
    document.addEventListener('visibilitychange', onVis)
    return () => document.removeEventListener('visibilitychange', onVis)
  }, [])

  // — lock background scroll while the inspector layer is up —
  useEffect(() => {
    if (!inspector) return
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = prev }
  }, [inspector])

  // — cleanup timers —
  useEffect(() => () => {
    timersRef.current.forEach((t) => window.clearTimeout(t))
    window.clearTimeout(popTimer.current)
    cancelAnimationFrame(rafRef.current)
  }, [])

  // — hover parallax (≤4px, pointer-based, disabled for touch/reduced-motion) —
  const onStagePointerMove = (e: React.PointerEvent) => {
    if (reduced || e.pointerType === 'touch') return
    const { clientX, clientY } = e.nativeEvent
    cancelAnimationFrame(rafRef.current)
    rafRef.current = requestAnimationFrame(() => {
      const stage = stageRef.current
      if (!stage) return
      const panels = stage.querySelectorAll<HTMLElement>('[data-parallax="on"]')
      const vh = window.innerHeight
      panels.forEach((p) => {
        const r = p.getBoundingClientRect()
        if (r.bottom < -60 || r.top > vh + 60) return
        const dx = (clientX - (r.left + r.width / 2)) / Math.max(r.width, 1)
        const dy = (clientY - (r.top + r.height / 2)) / Math.max(r.height, 1)
        p.style.setProperty('--plx', `${(dx * 4).toFixed(2)}px`)
        p.style.setProperty('--ply', `${(dy * 2.5).toFixed(2)}px`)
      })
    })
  }
  const resetParallax = () => {
    cancelAnimationFrame(rafRef.current)
    stageRef.current?.querySelectorAll<HTMLElement>('[data-parallax="on"]').forEach((p) => {
      p.style.setProperty('--plx', '0px')
      p.style.setProperty('--ply', '0px')
    })
  }

  const ctx = useMemo<GlCtx>(() => ({
    openInspector, showPopover, scheduleHide, keepPopover, hidePopover,
    announce, goRun, startVerify, search, focusedPanel, setFocusedPanel, canHover,
    verify,
  }), [openInspector, showPopover, scheduleHide, keepPopover, hidePopover, announce,
      goRun, startVerify, search, focusedPanel, canHover, verify])

  const renderZone = () => {
    switch (zone) {
      case 'overview': return <ZoneOverview />
      case 'runs': return (
        <ZoneRuns
          selectedRunId={selectedRunId}
          onSelectRun={(id) => setSelectedRunId(id)}
          filter={filter} setFilter={setFilter}
          sort={sort} setSort={setSort}
        />
      )
      case 'evidence': return (
        <ZoneEvidence selectedRunId={selectedRunId} onSelectRun={(id) => setSelectedRunId(id)} />
      )
      case 'recovery': return <ZoneRecovery decision={unknownDecision} onDecide={decideUnknown} />
      case 'authority': return (
        <ZoneAuthority
          extraApprovals={extraApprovals}
          onEndorse={(row) => setExtraApprovals((p) => [...p, row])}
        />
      )
    }
  }

  return (
    <Gl.Provider value={ctx}>
      <div
        ref={rootRef}
        className={`gl-root${docHidden ? ' is-hidden' : ''}${inspector ? ' is-inspecting' : ''}`}
      >
        <AmbientField />

        <div className="gl-l1" aria-hidden={inspector ? true : undefined}>
        <div className="gl-page">
          <header className="gl-topbar">
            <a className="gl-back gl-glass" href="/design-lab">← <span>Design Lab</span></a>
            <div className="gl-topbar__id">
              <p className="gl-kicker">Concept 05 · Vitreous Systems</p>
              <p className="gl-topbar__name">Cybernetic Glass Architecture</p>
            </div>
            <div className="gl-searchwrap gl-glass">
              <span className="gl-searchwrap__ico" aria-hidden="true"><IcoSearch /></span>
              <label className="gl-sr" htmlFor="gl-search">Filter this zone</label>
              <input
                id="gl-search"
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter runs, events, files…"
              />
              {search && (
                <button className="gl-searchwrap__clear" onClick={() => setSearch('')} aria-label="Clear filter">
                  <IcoClose />
                </button>
              )}
            </div>
          </header>

          <main>
            <div
              ref={stageRef}
              key={exitZone ?? zone}
              onPointerMove={onStagePointerMove}
              onPointerLeave={resetParallax}
              className={`gl-stage${exitZone ? ' gl-stage--exit' : ' gl-stage--enter'}${focusedPanel ? ' has-focus' : ''}`}
            >
              {renderZone()}
            </div>
          </main>
        </div>

        <Dock zone={navZone} onZone={switchZone} />

        <p className="gl-footer gl-glass">Design concept 05 · Glass Architecture — mock data, no runtime connected</p>

        {popover && (
          <div
            id="gl-pop"
            className={`gl-pop gl-glass${popover.below ? ' gl-pop--below' : ' gl-pop--above'}`}
            style={{ left: popover.x, top: popover.y }}
            role="dialog"
            aria-label="Details"
            tabIndex={-1}
            onMouseEnter={keepPopover}
            onMouseLeave={scheduleHide}
          >
            <button className="gl-pop__close" onClick={hidePopover} aria-label="Close details"><IcoClose /></button>
            {popover.content}
          </div>
        )}
        </div>

        {inspector && <InspectorLayer ins={inspector} onClose={closeInspector} />}

        <div key={live.id} className="gl-sr" role="status" aria-live="polite">{live.msg}</div>
      </div>
    </Gl.Provider>
  )
}

// ─── PreviewTile (non-interactive 16:10 artwork) ─────────────────────────────

export function PreviewTile() {
  return (
    <div className="gl-tile" role="img" aria-label="Cybernetic Glass Architecture — layered glass panels floating over a deep-space aurora, a containment ring holding teal chips inside and a violet chip outside">
      <div className="gl-tile__aur gl-tile__aur--teal" aria-hidden="true" />
      <div className="gl-tile__aur gl-tile__aur--violet" aria-hidden="true" />
      <i className="gl-tile__star" style={{ left: '12%', top: '18%' }} aria-hidden="true" />
      <i className="gl-tile__star" style={{ left: '30%', top: '8%', opacity: 0.2 }} aria-hidden="true" />
      <i className="gl-tile__star" style={{ left: '58%', top: '14%' }} aria-hidden="true" />
      <i className="gl-tile__star" style={{ left: '78%', top: '26%', opacity: 0.22 }} aria-hidden="true" />
      <i className="gl-tile__star" style={{ left: '88%', top: '62%' }} aria-hidden="true" />
      <i className="gl-tile__star" style={{ left: '44%', top: '78%', opacity: 0.2 }} aria-hidden="true" />
      <i className="gl-tile__star" style={{ left: '18%', top: '66%' }} aria-hidden="true" />

      {/* back panel — a tiny timeline rail with glowing orbs */}
      <div className="gl-tile__p gl-tile__p--back" aria-hidden="true">
        <svg viewBox="0 0 140 30">
          <line x1="6" y1="15" x2="134" y2="15" stroke="rgba(234,242,255,0.25)" strokeWidth="1" />
          <circle cx="18" cy="15" r="2.6" fill="rgba(234,242,255,0.35)" />
          <circle cx="48" cy="15" r="2.6" fill="rgba(234,242,255,0.35)" />
          <circle cx="78" cy="15" r="2.6" fill="rgba(234,242,255,0.35)" />
          <circle cx="108" cy="15" r="2.6" fill="rgba(234,242,255,0.35)" />
          <circle cx="126" cy="15" r="4.4" fill="rgba(45,212,191,0.85)" />
          <circle cx="126" cy="15" r="8" fill="none" stroke="rgba(45,212,191,0.4)" />
          <line x1="30" y1="22" x2="30" y2="26" stroke="rgba(45,212,191,0.6)" />
          <line x1="62" y1="22" x2="62" y2="26" stroke="rgba(167,139,250,0.6)" />
          <line x1="94" y1="22" x2="94" y2="26" stroke="rgba(45,212,191,0.6)" />
        </svg>
      </div>

      {/* containment ring — teal chips inside, violet outside */}
      <svg className="gl-tile__ring" viewBox="0 0 120 120" aria-hidden="true">
        <rect x="26" y="30" width="68" height="58" rx="13" fill="rgba(10,16,32,0.28)"
          stroke="rgba(45,212,191,0.5)" strokeWidth="1" strokeDasharray="26 6 18 8" />
        <circle cx="48" cy="50" r="4" fill="rgba(45,212,191,0.9)" />
        <circle cx="66" cy="46" r="4" fill="rgba(45,212,191,0.55)" />
        <circle cx="56" cy="66" r="4" fill="rgba(45,212,191,0.55)" />
        <line x1="94" y1="59" x2="108" y2="59" stroke="rgba(167,139,250,0.55)" strokeDasharray="2 3" />
        <circle cx="108" cy="59" r="4.5" fill="rgba(167,139,250,0.85)" />
      </svg>

      {/* mid panel — data lines */}
      <div className="gl-tile__p gl-tile__p--mid" aria-hidden="true">
        <span className="gl-tile__bar" />
        <span className="gl-tile__bar gl-tile__bar--short" />
        <span className="gl-tile__bar gl-tile__bar--mid" />
        <span className="gl-tile__chips"><i /><i /><i /></span>
      </div>

      {/* front panel — identity + shards */}
      <div className="gl-tile__p gl-tile__p--front" aria-hidden="true">
        <p className="gl-tile__brand">PAA</p>
        <p className="gl-tile__mono">SANDBOX · PROCESS · NETWORK DENIED</p>
        <svg className="gl-tile__shards" viewBox="0 0 120 26">
          <polygon points="10,2 14,13 10,24 6,13" fill="rgba(45,212,191,0.3)" stroke="#2DD4BF" strokeWidth="1" />
          <polygon points="28,4 31.5,13 28,22 24.5,13" fill="rgba(45,212,191,0.3)" stroke="#2DD4BF" strokeWidth="1" />
          <polygon points="46,2 50,13 46,24 42,13" fill="rgba(234,242,255,0.08)" stroke="rgba(234,242,255,0.3)" strokeWidth="1" />
          <polygon points="64,4 67.5,13 64,22 60.5,13" fill="rgba(234,242,255,0.08)" stroke="rgba(234,242,255,0.3)" strokeWidth="1" />
          <polygon points="82,2 86,13 82,24 78,13" fill="rgba(234,242,255,0.08)" stroke="rgba(234,242,255,0.3)" strokeWidth="1" />
        </svg>
      </div>
    </div>
  )
}

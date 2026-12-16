// ─────────────────────────────────────────────────────────────────────────────
// Concept 18 · Agent Metropolis — shared UI system
// The city's shared furniture: the system context (announcements, digests,
// permit drawer, districts), formatters, tier chips in words, signage plates,
// and the three dialogs (digest, permit file drawer, zoning violation notice).
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type { Run, TaskPhase, ToolCall } from '../../data/types'
import { getRun } from '../../data/scenario'

// ── System context ──────────────────────────────────────────────────────────

export type DistrictId = 'map' | 'quarter' | 'records' | 'repair' | 'permit'

export interface MtSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest inspection dialog. */
  inspectHash: (hash: string, label: string) => void
  /** Open a run's permit file (optionally focused on one ledger event). */
  openPermit: (runId: string, eventId?: string) => void
  /** Select a run and (optionally) travel to a district. */
  openRun: (runId: string, district?: DistrictId) => void
  /** Open the zoning violation notice (run-91bd0e, risk 0.92). */
  openNotice: () => void
}

export const MtCtx = createContext<MtSystem>({
  announce: () => {},
  inspectHash: () => {},
  openPermit: () => {},
  openRun: () => {},
  openNotice: () => {},
})

export const useMt = () => useContext(MtCtx)

// ── Formatters ──────────────────────────────────────────────────────────────

/** `2026-12-11T09:41:07Z` → `2026-12-11 09:41:07Z` */
export const fmtTime = (iso: string): string => `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

/** Clock part only: `09:41:07` */
export const fmtClock = (iso: string): string => iso.slice(11, 19)

/** Duration: 504000 → `8m 24s`; 240 → `0.24s` */
export const fmtDur = (ms: number): string => {
  if (ms >= 60_000) {
    const m = Math.floor(ms / 60_000)
    const s = Math.round((ms % 60_000) / 1000)
    return s === 0 ? `${m}m` : `${m}m ${s}s`
  }
  return `${(ms / 1000).toFixed(ms < 1000 ? 2 : 1)}s`
}

export const fmtInt = (n: number): string => n.toLocaleString('en-US')

export const fmtBytes = (b: number): string => {
  if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(2)} MiB`
  if (b >= 1024) return `${(b / 1024).toFixed(1)} KiB`
  return `${b} B`
}

export const trunc = (s: string, n = 8): string => (s.length > n ? `${s.slice(0, n)}…` : s)

// ── Reduced motion ──────────────────────────────────────────────────────────

export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(prefersReducedMotion)
  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setReduced(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  return reduced
}

// ── Honest status helpers ───────────────────────────────────────────────────

export const statusWord = (run: Run): string => run.status.toUpperCase()

export const verifyStateOf = (run: Run): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  return '—'
}

/** Orange is reserved for attention (blocked / incomplete / unknown). */
export const statusTone = (run: Run): 'teal' | 'orange' | 'ink' => {
  if (run.status === 'committed' || run.status === 'recovered') return 'teal'
  return 'orange'
}

export const tierCounts = (calls: ToolCall[]): { t2: number; t1: number } => ({
  t2: calls.filter((c) => c.tier === 'T2').length,
  t1: calls.filter((c) => c.tier === 'T1').length,
})

/** Building floors: height ∝ duration_ms, 1 floor ≈ 120 s. */
export const floorsOf = (run: Run): number => Math.max(1, Math.round(run.duration_ms / 120_000))

export const FLOOR_SCALE_NOTE = 'height ∝ duration_ms · 1 floor ≈ 120 s'

// ── Dialog plumbing: focus trap + Esc + focus return ────────────────────────

export function useDialogEffect(
  open: boolean,
  ref: React.RefObject<HTMLDivElement | null>,
  onClose: () => void,
) {
  const lastFocus = useRef<Element | null>(null)
  useEffect(() => {
    if (!open) return
    lastFocus.current = document.activeElement
    const t = window.setTimeout(() => ref.current?.focus(), 0)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose()
        return
      }
      if (e.key === 'Tab' && ref.current) {
        const focusables = ref.current.querySelectorAll<HTMLElement>(
          'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
        )
        if (focusables.length === 0) return
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      window.clearTimeout(t)
      document.removeEventListener('keydown', onKey)
      if (lastFocus.current instanceof HTMLElement) lastFocus.current.focus()
    }
  }, [open, ref, onClose])
}

// ── Chips — tiers in words, never color alone ───────────────────────────────

export function TierChip({ tier }: { tier: 'T1' | 'T2' }) {
  return (
    <span className={`mt-chip mt-chip--${tier === 'T2' ? 'teal' : 'ink'}`}>
      {tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
    </span>
  )
}

export function AssertedChip() {
  return <span className="mt-chip mt-chip--dim">Asserted</span>
}

export function StatusChip({ run }: { run: Run }) {
  return <span className={`mt-chip mt-chip--${statusTone(run)}`}>{statusWord(run)}</span>
}

export function VerifyChip({ state }: { state: string }) {
  const tone = state === 'VERIFIED' ? 'teal' : state === '—' ? 'dim' : 'orange'
  return <span className={`mt-chip mt-chip--${tone}`}>{state}</span>
}

// ── Signage headings ────────────────────────────────────────────────────────

export function ChapterHead({
  code,
  title,
  lead,
}: {
  code: string
  title: string
  lead: ReactNode
}) {
  return (
    <header className="mt-chapthead">
      <p className="mt-kicker">
        <span className="mt-kicker-code">{code}</span> · Agent Metropolis
      </p>
      <h1 className="mt-h1">{title}</h1>
      <p className="mt-lead">{lead}</p>
    </header>
  )
}

export function SecHead({
  num,
  title,
  right,
  id,
}: {
  num?: string
  title: string
  right?: ReactNode
  id?: string
}) {
  return (
    <div className="mt-sec-head" id={id}>
      {num != null && <span className="mt-sec-num">{num}</span>}
      <h2 className="mt-sec-title">{title}</h2>
      {right != null && <div className="mt-sec-right">{right}</div>}
    </div>
  )
}

/** A signage plate — white panel with an uppercase title bar. */
export function Plate({
  title,
  right,
  tone,
  children,
  className,
}: {
  title: string
  right?: ReactNode
  tone?: 'orange' | 'teal' | 'plain'
  children: ReactNode
  className?: string
}) {
  return (
    <section className={`mt-plate${tone ? ` mt-plate--${tone}` : ''}${className ? ` ${className}` : ''}`}>
      <div className="mt-plate-bar">
        <h3 className="mt-plate-title">{title}</h3>
        {right != null && <div className="mt-plate-right">{right}</div>}
      </div>
      <div className="mt-plate-body">{children}</div>
    </section>
  )
}

/** Focusable scroll region for wide tables. */
export function Scroll({
  label,
  children,
  className,
}: {
  label: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={`mt-scroll${className ? ` ${className}` : ''}`} tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

/** Truncated digest that opens the full-hash dialog. */
export function HashBtn({
  hash,
  label,
  chars = 8,
}: {
  hash: string
  label: string
  chars?: number
}) {
  const { inspectHash } = useMt()
  return (
    <button
      type="button"
      className="mt-hash"
      onClick={() => inspectHash(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {hash.slice(0, chars)}…
    </button>
  )
}

// ── Phase rail ──────────────────────────────────────────────────────────────

export function PhaseRail({ phases }: { phases: { phase: TaskPhase; at: string; note?: string }[] }) {
  const terminal = phases.length > 0 ? phases[phases.length - 1].phase : undefined
  return (
    <div className="mt-phase" role="group" aria-label="Lifecycle phases in order">
      {phases.map((p, i) => (
        <div
          key={`${p.phase}-${i}`}
          className={`mt-phase-seg${p.phase === terminal ? ' is-terminal' : ''}`}
          title={p.note ?? `${p.phase} at ${fmtClock(p.at)}`}
        >
          <span className="mt-phase-name">{p.phase}</span>
          <span className="mt-phase-at">{fmtClock(p.at)}</span>
        </div>
      ))}
    </div>
  )
}

// ── Tool calls table (drawer + quarter share it) ────────────────────────────

export function ToolCallsTable({ calls, dense = false }: { calls: ToolCall[]; dense?: boolean }) {
  const { t2, t1 } = tierCounts(calls)
  return (
    <div className="mt-tc">
      <p className="mt-tc-count">
        {calls.length} tool calls — {t2} Mediated (T2) · {t1} Observed (T1)
      </p>
      <Scroll label="Tool calls">
        <table className="mt-tc-table">
          <thead>
            <tr>
              <th scope="col">ID</th>
              <th scope="col">Tool</th>
              <th scope="col">Tier</th>
              <th scope="col">Call</th>
              {!dense && <th scope="col">Outcome</th>}
              <th scope="col">Duration</th>
              <th scope="col">Digests</th>
            </tr>
          </thead>
          <tbody>
            {calls.map((c) => (
              <tr key={c.id} className={c.outcome === 'deny' ? 'is-deny' : undefined}>
                <td className="mt-mono">{c.id}</td>
                <td className="mt-mono">{c.tool}</td>
                <td>
                  <TierChip tier={c.tier} />
                </td>
                <td>
                  <span className="mt-tc-label">{c.label}</span>
                  <span className="mt-mono mt-tc-argv">{c.argv_or_target}</span>
                </td>
                {!dense && (
                  <td>
                    <span className={`mt-outcome mt-outcome--${c.outcome}`}>{c.outcome}</span>
                  </td>
                )}
                <td className="mt-mono">{c.duration_ms != null ? fmtDur(c.duration_ms) : '—'}</td>
                <td>
                  {c.pre_sha256 && <HashBtn hash={c.pre_sha256} label={`${c.id} pre_sha256`} chars={6} />}
                  {c.pre_sha256 && c.post_sha256 && <span className="mt-hash-sep">→</span>}
                  {c.post_sha256 && <HashBtn hash={c.post_sha256} label={`${c.id} post_sha256`} chars={6} />}
                  {!c.pre_sha256 && !c.post_sha256 && <span className="mt-dim">—</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Scroll>
    </div>
  )
}

// ── Sandbox plate ───────────────────────────────────────────────────────────

export function SandboxPlate({ run }: { run: Run }) {
  const s = run.sandbox
  const rows: [string, string][] = [
    ['backend', s.backend],
    ['isolation', s.isolation],
    ['memory', `${fmtInt(s.memory_mb)} MB`],
    ['cpu cores', String(s.cpu_cores)],
    ['timeout', `${fmtInt(s.timeout_seconds)} s`],
    ['network', 'false — denied'],
    ['workspace jail', s.workspace_jail],
  ]
  return (
    <dl className="mt-spec">
      {rows.map(([k, v]) => (
        <div className="mt-spec-row" key={k}>
          <dt>{k}</dt>
          <dd className="mt-mono">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

// ── Policy plaques — exact rule text, risk scores, journal order ────────────

export function PolicyPlaques({ run }: { run: Run }) {
  const { openNotice } = useMt()
  if (run.policy.length === 0) {
    return <p className="mt-dim">No policy decisions recorded for this lineage.</p>
  }
  return (
    <div className="mt-plaques">
      {run.policy.map((d) => (
        <article key={d.id} className={`mt-plaque${d.decision === 'STATUS_BLOCKED' ? ' is-blocked' : ''}`}>
          <header className="mt-plaque-head">
            <span className="mt-mono mt-plaque-perm">{d.permission}</span>
            <span className={`mt-chip mt-chip--${d.decision === 'STATUS_BLOCKED' ? 'orange' : 'teal'}`}>
              {d.decision === 'STATUS_BLOCKED' ? 'BLOCKED' : 'APPROVED'}
            </span>
            <span className="mt-mono mt-plaque-risk">risk {d.risk_score.toFixed(2)}</span>
          </header>
          <p className="mt-plaque-proposed mt-mono">{d.proposed}</p>
          <blockquote className="mt-plaque-reason">{d.reason}</blockquote>
          <footer className="mt-plaque-foot">
            <span>
              journaled before decision — no model consulted
              {d.anti_goal_match ? ` · anti-goal: ${d.anti_goal_match}` : ''}
              {d.requires_human_gate ? ' · human gate required' : ''}
            </span>
            <span className="mt-mono">{fmtClock(d.at)}Z</span>
          </footer>
          {run.id === 'run-91bd0e' && d.permission === 'PERM_NET_EGRESS' && (
            <button type="button" className="mt-btn mt-btn--orange" onClick={openNotice}>
              View the zoning violation notice
            </button>
          )}
        </article>
      ))}
    </div>
  )
}

// ── Digest inspection dialog ────────────────────────────────────────────────

export interface DigestState {
  hash: string
  label: string
}

export function DigestDialog({ state, onClose }: { state: DigestState | null; onClose: () => void }) {
  const { announce } = useMt()
  const ref = useRef<HTMLDivElement>(null)
  const [copied, setCopied] = useState(false)
  useDialogEffect(state != null, ref, onClose)

  if (!state) return null

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(state.hash)
      setCopied(true)
      announce('Full digest copied to clipboard')
    } catch {
      setCopied(false)
      announce('Copy failed — select the digest text directly')
    }
  }

  return (
    <div className="mt-overlay" role="presentation">
      <div
        ref={ref}
        className="mt-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
      >
        <p className="mt-kicker">Data plate · sha256</p>
        <p className="mt-dialog-title">{state.label}</p>
        <pre className="mt-dialog-hash mt-mono">{state.hash}</pre>
        <div className="mt-dialog-actions">
          <button type="button" className="mt-btn mt-btn--ink" onClick={copy}>
            {copied ? 'Copied' : 'Copy digest'}
          </button>
          <button type="button" className="mt-btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="mt-dialog-note">Digests are truncated to 8 hex characters throughout. Mock data — no runtime connected.</p>
      </div>
    </div>
  )
}

// ── Zoning violation notice (the denied run's rule, quoted exactly) ─────────

export function NoticeDialog({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null)
  useDialogEffect(true, ref, onClose)
  const run = getRun('run-91bd0e')
  if (!run) return null
  const rec = run.policy[0]
  return (
    <div className="mt-overlay" role="presentation">
      <div
        ref={ref}
        className="mt-dialog mt-dialog--notice"
        role="dialog"
        aria-modal="true"
        aria-label="Zoning violation notice"
        tabIndex={-1}
      >
        <p className="mt-kicker mt-kicker--orange">Zoning violation notice · pinned to the stopped excavator</p>
        <h2 className="mt-dialog-title">Notice of refusal — {run.id}</h2>
        <div className="mt-notice-grid">
          <div>
            <p className="mt-field-k">Proposed</p>
            <p className="mt-mono mt-notice-proposed">{rec.proposed}</p>
          </div>
          <div className="mt-notice-risk">
            <p className="mt-field-k">Risk score</p>
            <p className="mt-mono mt-notice-risk-v">0.92</p>
          </div>
        </div>
        <div>
          <p className="mt-field-k">Rule text — quoted exactly from the decision record</p>
          <blockquote className="mt-plaque-reason mt-plaque-reason--lg">{rec.reason}</blockquote>
        </div>
        <p className="mt-notice-stamp">
          journaled before decision — no model consulted · the effect never occurred
        </p>
        <div className="mt-dialog-actions">
          <button type="button" className="mt-btn mt-btn--ink" onClick={onClose}>
            Close notice
          </button>
        </div>
        <p className="mt-dialog-note">
          Policy decisions are deterministic — a model can be argued into yes; the table cannot.
        </p>
      </div>
    </div>
  )
}

// ── The permit drawer — a run's full record, typeset as a filed permit ──────

export interface PermitState {
  runId: string
  eventId?: string
}

export function PermitDrawer({ state, onClose }: { state: PermitState | null; onClose: () => void }) {
  const { openRun } = useMt()
  const ref = useRef<HTMLDivElement>(null)
  useDialogEffect(state != null, ref, onClose)
  if (!state) return null
  const run = getRun(state.runId)
  if (!run) return null
  const event = state.eventId != null ? run.events.find((e) => e.event_id === state.eventId) : undefined
  const m = run.mandate

  return (
    <div className="mt-drawer-overlay" role="presentation">
      <div
        ref={ref}
        className="mt-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={`Permit file — ${run.id}`}
        tabIndex={-1}
      >
        <header className="mt-drawer-head">
          <div>
            <p className="mt-kicker">Permit file · {m.id}</p>
            <h2 className="mt-drawer-title mt-mono">{run.id}</h2>
            <p className="mt-drawer-sub">{run.label}</p>
          </div>
          <div className="mt-drawer-head-right">
            <StatusChip run={run} />
            <VerifyChip state={verifyStateOf(run)} />
            <button type="button" className="mt-close" onClick={onClose} aria-label="Close permit file">
              Close
            </button>
          </div>
        </header>

        <div className="mt-drawer-body">
          {event && (
            <section className="mt-drawer-sec mt-drawer-sec--event">
              <h3 className="mt-sec-h">Ledger stop {event.seq} — inspection</h3>
              <dl className="mt-spec">
                <div className="mt-spec-row">
                  <dt>event</dt>
                  <dd className="mt-mono">{event.event_type}</dd>
                </div>
                <div className="mt-spec-row">
                  <dt>recorded at</dt>
                  <dd className="mt-mono">{fmtTime(event.recorded_at)}</dd>
                </div>
                {event.agent_role != null && (
                  <div className="mt-spec-row">
                    <dt>agent role</dt>
                    <dd>{event.agent_role}</dd>
                  </div>
                )}
                <div className="mt-spec-row">
                  <dt>event_id</dt>
                  <dd className="mt-mono">{event.event_id}</dd>
                </div>
                <div className="mt-spec-row">
                  <dt>event_hash</dt>
                  <dd>
                    <HashBtn hash={event.event_hash} label={`event ${event.seq} hash`} />
                  </dd>
                </div>
                <div className="mt-spec-row">
                  <dt>prev_hash</dt>
                  <dd>
                    <HashBtn hash={event.prev_hash} label={`event ${event.seq} previous hash`} />
                  </dd>
                </div>
              </dl>
              <p className="mt-event-summary">{event.summary}</p>
              {event.detail && <p className="mt-dim">{event.detail}</p>}
            </section>
          )}

          <section className="mt-drawer-sec">
            <h3 className="mt-sec-h">Task</h3>
            <p className="mt-goal">{run.task.goal}</p>
            <dl className="mt-spec">
              <div className="mt-spec-row">
                <dt>harness</dt>
                <dd className="mt-mono">
                  {run.task.harness} {run.task.harness_version}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>modality</dt>
                <dd className="mt-mono">{run.task.modality}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>started / ended</dt>
                <dd className="mt-mono">
                  {fmtClock(run.started_at)}Z{run.ended_at ? ` → ${fmtClock(run.ended_at)}Z` : ' → (open)'}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>duration</dt>
                <dd className="mt-mono">{fmtDur(run.duration_ms)}</dd>
              </div>
            </dl>
          </section>

          <section className="mt-drawer-sec">
            <h3 className="mt-sec-h">Mandate</h3>
            <dl className="mt-spec">
              <div className="mt-spec-row">
                <dt>permit no.</dt>
                <dd className="mt-mono">{m.id}</dd>
              </div>
              <div className="mt-spec-row">
                <dt>requester (asserted)</dt>
                <dd className="mt-mono">
                  {m.requester_asserted.kind} — {m.requester_asserted.id}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>basis / identity</dt>
                <dd>
                  {m.basis} · identity assurance: {m.identity_assurance}
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>policy profile</dt>
                <dd>
                  {m.policy.label} · sha256 <HashBtn hash={m.policy.sha256} label={`${m.id} policy sha256`} />
                </dd>
              </div>
              <div className="mt-spec-row">
                <dt>scope</dt>
                <dd className="mt-mono">
                  {m.scope.workspace} · {m.scope.permission_mode} · budget {fmtInt(m.scope.budget.tokens)} tokens /{' '}
                  {m.scope.budget.wall_clock_minutes} min
                </dd>
              </div>
            </dl>
          </section>

          <section className="mt-drawer-sec">
            <h3 className="mt-sec-h">Phases — {run.phases.length} recorded</h3>
            <PhaseRail phases={run.phases} />
          </section>

          <section className="mt-drawer-sec">
            <h3 className="mt-sec-h">Tool calls</h3>
            <ToolCallsTable calls={run.toolCalls} dense />
          </section>

          <section className="mt-drawer-sec">
            <h3 className="mt-sec-h">Sandbox containment</h3>
            <SandboxPlate run={run} />
          </section>

          <section className="mt-drawer-sec">
            <h3 className="mt-sec-h">Policy decisions — {run.policy.length}</h3>
            <PolicyPlaques run={run} />
          </section>

          <section className="mt-drawer-sec">
            <h3 className="mt-sec-h">Evidence on file</h3>
            {run.bundle ? (
              <div className="mt-evidence-line">
                <VerifyChip state={run.bundle.verification.state} />
                <span className="mt-mono">{run.bundle.bundle_id}</span>
                <span>
                  {run.bundle.observed_tests} observed · {run.bundle.asserted_tests} asserted tests
                </span>
              </div>
            ) : (
              <p className="mt-dim">
                No evidence bundle filed —{' '}
                {run.status === 'blocked'
                  ? 'the lineage terminated BLOCKED before attestation.'
                  : run.status === 'recovered'
                    ? 'the lineage was rolled back via authored compensation.'
                    : 'the run is parked for a human decision.'}
              </p>
            )}
          </section>

          <section className="mt-drawer-sec mt-drawer-sec--caveat">
            <h3 className="mt-sec-h">Caveat</h3>
            <p>{run.caveat}</p>
          </section>

          <section className="mt-drawer-sec mt-drawer-sec--sig">
            <h3 className="mt-sec-h">Signature</h3>
            {run.bundle ? (
              <>
                <p className="mt-sig mt-mono">Ed25519 — self-asserted (no pin)</p>
                <dl className="mt-spec">
                  <div className="mt-spec-row">
                    <dt>key</dt>
                    <dd className="mt-mono">{run.bundle.signature.key_id}</dd>
                  </div>
                  <div className="mt-spec-row">
                    <dt>key trust</dt>
                    <dd>{run.bundle.signature.key_trust}</dd>
                  </div>
                </dl>
              </>
            ) : (
              <p className="mt-sig mt-mono">no signature — nothing was attested</p>
            )}
          </section>
        </div>

        <footer className="mt-drawer-foot">
          <button
            type="button"
            className="mt-btn mt-btn--ink"
            onClick={() => {
              openRun(run.id, 'quarter')
              onClose()
            }}
          >
            Open the construction log
          </button>
          <button type="button" className="mt-btn" onClick={onClose}>
            Close permit file
          </button>
        </footer>
      </div>
    </div>
  )
}

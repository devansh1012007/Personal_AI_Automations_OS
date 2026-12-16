// ─────────────────────────────────────────────────────────────────────────────
// Concept 14 · Morning Broadsheet — shared UI primitives
// The runtime filed as the morning paper: masthead, columns, drop caps, rules
// of ink. One stamp-red spot color, a warm ochre for "awaiting the editor",
// a fold and a thump of motion — nothing else moves.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  Fragment,
  useContext,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import type { Run, ToolCall } from '../../data/types'
import { getRun } from '../../data/scenario'

// ── System context ──────────────────────────────────────────────────────────

export type SectionId = 'front' | 'runs' | 'exhibits' | 'corrections' | 'classifieds'

export interface BsSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the hash-inspect dialog with a full 64-hex digest. */
  inspectHash: (hash: string, label: string) => void
  /** Open the record drawer for a run — the raw data, typeset. */
  openRecord: (runId: string) => void
  /** Jump to another section of the paper. */
  goto: (section: SectionId) => void
}

export const BsCtx = createContext<BsSystem>({
  announce: () => {},
  inspectHash: () => {},
  openRecord: () => {},
  goto: () => {},
})

export const useBs = () => useContext(BsCtx)

// ── Formatters (agate-honest) ───────────────────────────────────────────────

/** `2026-12-11T09:41:07Z` → `2026-12-11 09:41:07Z` */
export const fmtTime = (iso: string): string => `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

/** Clock part only: `09:41:07` */
export const fmtClock = (iso: string): string => iso.slice(11, 19)

/** Date part only: `Dec. 11` from `2026-12-11` */
export const fmtDateShort = (iso: string): string => {
  const months = ['Jan.', 'Feb.', 'Mar.', 'Apr.', 'May', 'Jun.', 'Jul.', 'Aug.', 'Sep.', 'Oct.', 'Nov.', 'Dec.']
  const m = Number(iso.slice(5, 7)) - 1
  const d = Number(iso.slice(8, 10))
  return `${months[m]} ${d}`
}

/** Duration: 504000 → `8m 24s`; 240 → `0.24s` */
export const fmtDur = (ms: number): string => {
  if (ms >= 60_000) {
    const m = Math.floor(ms / 60_000)
    const s = Math.round((ms % 60_000) / 1000)
    return s === 0 ? `${m}m` : `${m}m ${s}s`
  }
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${(ms / 1000).toFixed(2)}s`
}

export const fmtInt = (n: number): string => n.toLocaleString('en-US')

export const fmtBytes = (b: number): string => {
  if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(2)} MiB`
  if (b >= 1024) return `${(b / 1024).toFixed(1)} KiB`
  return `${b} B`
}

export const trunc = (s: string, n = 8): string => (s.length > n ? `${s.slice(0, n)}…` : s)

export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** Verification state for folios and record cards — from the bundle, or honest fallback. */
export const verificationOf = (run: {
  bundle?: { verification: { state: string } }
  status: string
}): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  return '—'
}

/** Honest tier wording for tool calls — the exact floor strings. */
export const tierWord = (tc: { tier: string; mediation: string }): string =>
  tc.tier === 'T1' ? 'Observed (T1)' : 'Mediated (T2)'

/** Test-row source wording: observed rows keep their tier, asserted rows say so. */
export const testSourceWord = (t: { source: string; tier: string | null }): string =>
  t.source === 'asserted' ? 'Asserted' : `Observed (${t.tier})`

// ── Focus-trap hook shared by the drawer and the dialog ─────────────────────

function useDialogA11y(active: boolean, onClose: () => void, topMost = false) {
  const ref = useRef<HTMLDivElement>(null)
  const lastFocus = useRef<Element | null>(null)
  useEffect(() => {
    if (!active) return
    lastFocus.current = document.activeElement
    const t = window.setTimeout(() => ref.current?.focus(), 0)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        // A top-most overlay (the hash dialog over an open drawer) swallows
        // Escape so the surface underneath stays open.
        if (topMost) e.stopImmediatePropagation()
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
    document.addEventListener('keydown', onKey, topMost ? { capture: true } : undefined)
    return () => {
      window.clearTimeout(t)
      document.removeEventListener('keydown', onKey, topMost ? { capture: true } : undefined)
      if (lastFocus.current instanceof HTMLElement) lastFocus.current.focus()
    }
  }, [active, onClose, topMost])
  return ref
}

// ── Rubber stamp — thumps in once, replays on focus/activate ────────────────

export function Stamp({
  text,
  sub,
  rot = -7,
  tone = 'red',
}: {
  text: string
  sub?: string
  rot?: number
  tone?: 'red' | 'ochre'
}) {
  const [n, setN] = useState(0)
  return (
    <button
      type="button"
      className={`bs-stamp bs-stamp--${tone}`}
      style={{ '--bs-stamp-rot': `${rot}deg` } as CSSProperties}
      aria-label={`${text}${sub ? ` — ${sub}` : ''} stamp. Activate to replay the stamp thump.`}
      onFocus={() => setN((v) => v + 1)}
      onClick={() => setN((v) => v + 1)}
    >
      <span key={n} className="bs-stamp-inner">
        <span className="bs-stamp-text">{text}</span>
        {sub != null && <span className="bs-stamp-sub">{sub}</span>}
      </span>
    </button>
  )
}

// ── Hash inspect button ─────────────────────────────────────────────────────

export function HashButton({
  hash,
  chars = 8,
  label,
}: {
  hash: string
  chars?: number
  label: string
}) {
  const { inspectHash } = useBs()
  return (
    <button
      type="button"
      className="bs-hash"
      onClick={() => inspectHash(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {hash.slice(0, chars)}…
    </button>
  )
}

// ── Focusable scroll region for tables and the diff document ────────────────

export function Scroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="bs-scroll" tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

// ── "See the record" line — every story carries one ─────────────────────────

export function SeeRecord({ run }: { run: Run }) {
  const { openRecord } = useBs()
  return (
    <p className="bs-seerecord">
      <button
        type="button"
        className="bs-seerecord-btn"
        onClick={() => openRecord(run.id)}
      >
        See the record — {run.id} · {run.events.length} events, hash-chained →
      </button>
    </p>
  )
}

// ── Halftone phase plate — stripe width = time spent in each phase ──────────

export function PhaseHalftone({ run }: { run: Run }) {
  const seen = new Set<string>()
  const segs: { phase: string; ms: number }[] = []
  run.phases.forEach((p, i) => {
    if (seen.has(p.phase)) return
    seen.add(p.phase)
    const nextAt = run.phases[i + 1]?.at ?? run.ended_at ?? run.started_at
    const ms = Math.max(0, Date.parse(nextAt) - Date.parse(p.at))
    segs.push({ phase: p.phase, ms })
  })
  const total = segs.reduce((a, s) => a + s.ms, 0) || 1

  const W = 760
  const H = 168
  const pad = 4
  const inner = W - pad * 2
  const gap = 7
  const gaps = (segs.length - 1) * gap
  // Proportional widths with a 16px floor so 1-second phases stay visible.
  let raw = segs.map((s) => (s.ms / total) * (inner - gaps))
  const floor = 16
  const deficit = raw.reduce((a, w, i) => a + (w < floor ? floor - w : 0), 0)
  const surplusIdx = raw.map((w, i) => (w > floor ? i : -1)).filter((i) => i >= 0)
  const surplus = surplusIdx.reduce((a, i) => a + (raw[i] - floor), 0)
  if (deficit > 0 && surplus > 0) {
    const k = Math.min(1, surplus / deficit)
    raw = raw.map((w, i) => {
      if (w < floor) return w + (floor - w) * k
      return w - (w - floor) * (deficit / surplus) * k
    })
  }
  const widths = raw.map((w) => Math.max(w, 3))

  // Halftone dot grid inside each stripe; dot radius tapers with the stripe's share.
  const dots: { cx: number; cy: number; r: number }[] = []
  let x = pad
  const step = 13
  const maxMs = Math.max(...segs.map((s) => s.ms), 1)
  segs.forEach((s, i) => {
    const w = widths[i]
    const r = 1.9 + 2.3 * Math.sqrt(s.ms / maxMs)
    for (let cx = x + step / 2; cx < x + w - 2; cx += step) {
      for (let cy = pad + step / 2 + 6; cy < H - pad - 10; cy += step) {
        dots.push({ cx, cy, r })
      }
    }
    x += w + gap
  })

  const legendLabel = (s: { phase: string; ms: number }): string =>
    `${s.phase.toLowerCase().replace(/_/g, ' ')} ${fmtDur(s.ms)}`
  return (
    <figure className="bs-plate">
      <svg
        className="bs-halftone"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Halftone plate — time in each phase of ${run.id}: ${segs
          .map(legendLabel)
          .join(' · ')}`}
      >
        {dots.map((d, i) => (
          <circle key={i} cx={d.cx} cy={d.cy} r={d.r} />
        ))}
      </svg>
      <figcaption className="bs-plate-cap">
        <em>
          The run, as observed: phases from creation to commit. Halftone plate —
          seeded data; stripe width is time in phase.
        </em>
        <span className="bs-plate-legend">
          {segs.map((s, i) => (
            <Fragment key={s.phase}>
              {i > 0 && <span className="bs-legend-sep"> · </span>}
              <span className="bs-legend-seg">{legendLabel(s)}</span>
            </Fragment>
          ))}
        </span>
      </figcaption>
    </figure>
  )
}

// ── Record card — the agate sidebar every story carries ─────────────────────

export function RecordCard({ run }: { run: Run }) {
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  return (
    <aside className="bs-recard" aria-label={`Record card — ${run.id}`}>
      <p className="bs-recard-h">The Record Card</p>
      <div className="bs-recard-sec">
        <p className="bs-recard-k">Run</p>
        <p className="bs-recard-v bs-recard-v--mono">
          {run.id} · {run.label}
        </p>
        <p className="bs-recard-v">
          Status <strong>{run.status}</strong> · verification{' '}
          <strong>{verificationOf(run)}</strong>
        </p>
        <p className="bs-recard-v">
          {fmtTime(run.started_at)} →{' '}
          {run.ended_at ? fmtTime(run.ended_at) : 'open'} · {fmtDur(run.duration_ms)}
        </p>
      </div>
      <div className="bs-recard-sec">
        <p className="bs-recard-k">Mandate</p>
        <p className="bs-recard-v">
          {run.mandate.id} — basis <strong>{run.mandate.basis}</strong>; requester{' '}
          {run.mandate.requester_asserted.kind} {run.mandate.requester_asserted.id}{' '}
          (identity assurance: {run.mandate.identity_assurance}).
        </p>
        <p className="bs-recard-v">
          Profile {run.mandate.policy.label} · budget{' '}
          {fmtInt(run.mandate.scope.budget.tokens)} tokens /{' '}
          {run.mandate.scope.budget.wall_clock_minutes} min
        </p>
      </div>
      <div className="bs-recard-sec">
        <p className="bs-recard-k">Sandbox</p>
        <p className="bs-recard-v">
          {run.sandbox.backend} · {run.sandbox.isolation} isolation ·{' '}
          {fmtInt(run.sandbox.memory_mb)} MB · {run.sandbox.cpu_cores} cores ·{' '}
          timeout {fmtInt(run.sandbox.timeout_seconds)}s · network:{' '}
          {run.sandbox.network ? 'allowed' : 'denied'} · jailed to{' '}
          {run.sandbox.workspace_jail}
        </p>
      </div>
      <div className="bs-recard-sec">
        <p className="bs-recard-k">Phases</p>
        <ul className="bs-recard-list">
          {run.phases.map((p, i) => (
            <li key={`${p.phase}-${i}`}>
              {fmtClock(p.at)} {p.phase.toLowerCase().replace(/_/g, ' ')}
              {p.note ? ` — ${p.note}` : ''}
            </li>
          ))}
        </ul>
      </div>
      <div className="bs-recard-sec">
        <p className="bs-recard-k">
          Tool calls — {t1} Observed (T1) · {t2} Mediated (T2)
        </p>
        <ul className="bs-recard-list">
          {run.toolCalls.map((c) => (
            <li key={c.id}>
              <span className={c.outcome === 'deny' ? 'bs-red' : undefined}>
                {c.outcome.toUpperCase()}
              </span>{' '}
              {c.tool} · {tierWord(c)} · {c.argv_or_target}
            </li>
          ))}
        </ul>
      </div>
      {run.policy.length > 0 && (
        <div className="bs-recard-sec">
          <p className="bs-recard-k">Policy decisions</p>
          <ul className="bs-recard-list">
            {run.policy.map((p) => (
              <li key={p.id}>
                {p.permission} → <strong>{p.decision}</strong> · risk {p.risk_score}
                {p.requires_human_gate ? ' · human gate required' : ' · no human gate'}
              </li>
            ))}
          </ul>
        </div>
      )}
    </aside>
  )
}

// ── Hash inspect dialog ─────────────────────────────────────────────────────

export interface HashDialogState {
  hash: string
  label: string
}

export function HashDialog({
  state,
  onClose,
}: {
  state: HashDialogState | null
  onClose: () => void
}) {
  const { announce } = useBs()
  const ref = useDialogA11y(state != null, onClose, true)
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (state) setCopied(false)
  }, [state])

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
    <div className="bs-overlay" onClick={onClose} role="presentation">
      <div
        ref={ref}
        className="bs-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <p className="bs-dialog-kicker">{state.label}</p>
        <p className="bs-dialog-title">sha256 · 64 hex · seeded mock digest</p>
        <pre className="bs-dialog-hash">{state.hash}</pre>
        <div className="bs-dialog-actions">
          <button type="button" className="bs-btn bs-btn--solid" onClick={copy}>
            {copied ? 'Copied' : 'Copy digest'}
          </button>
          <button type="button" className="bs-btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="bs-dialog-note">
          Digests are truncated to 8 hex characters in the paper; the full value is
          shown here. Mock data — no runtime connected.
        </p>
      </div>
    </div>
  )
}

// ── Record drawer — the raw run data, typeset on paste-up paper ─────────────

export function RecordDrawer({
  runId,
  onClose,
}: {
  runId: string | null
  onClose: () => void
}) {
  const ref = useDialogA11y(runId != null, onClose)
  const [openEv, setOpenEv] = useState<number | null>(null)
  const run = runId != null ? getRun(runId) : undefined

  useEffect(() => {
    setOpenEv(null)
  }, [runId])

  if (runId == null || !run) return null

  return (
    <div
      className="bs-overlay bs-overlay--side"
      onClick={onClose}
      role="presentation"
    >
      <div
        ref={ref}
        className="bs-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={`Record drawer — ${run.id}`}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="bs-drawer-head">
          <div>
            <p className="bs-drawer-kicker">The Record — typeset, unedited</p>
            <h2 className="bs-drawer-title">{run.id}</h2>
            <p className="bs-drawer-meta">
              {run.label} · status {run.status} · verification {verificationOf(run)}
            </p>
          </div>
          <button type="button" className="bs-drawer-close" onClick={onClose}>
            Close the drawer
          </button>
        </div>

        <div className="bs-drawer-body">
          <section className="bs-drawer-sec">
            <h3>Task</h3>
            <p>{run.task.goal}</p>
            <p className="bs-drawer-agate">
              {run.task.harness} {run.task.harness_version} · modality{' '}
              {run.task.modality} · {fmtTime(run.started_at)} →{' '}
              {run.ended_at ? fmtTime(run.ended_at) : 'open'} · {fmtDur(run.duration_ms)}
            </p>
          </section>

          <section className="bs-drawer-sec">
            <h3>Mandate</h3>
            <p className="bs-drawer-agate">
              {run.mandate.id} · basis {run.mandate.basis} · requester{' '}
              {run.mandate.requester_asserted.kind} {run.mandate.requester_asserted.id}{' '}
              · identity assurance {run.mandate.identity_assurance}
            </p>
            <p className="bs-drawer-agate">
              profile {run.mandate.policy.label} · sha256{' '}
              <HashButton hash={run.mandate.policy.sha256} label={`${run.mandate.id} policy sha256`} />{' '}
              · workspace {run.mandate.scope.workspace} · mode{' '}
              {run.mandate.scope.permission_mode} · budget{' '}
              {fmtInt(run.mandate.scope.budget.tokens)} tokens /{' '}
              {run.mandate.scope.budget.wall_clock_minutes} min
            </p>
          </section>

          {run.toolCalls.length > 0 && (
            <section className="bs-drawer-sec">
              <h3>Tool calls</h3>
              <ul className="bs-drawer-calls">
                {run.toolCalls.map((c: ToolCall) => (
                  <li key={c.id}>
                    <span
                      className={
                        c.outcome === 'deny'
                          ? 'bs-red'
                          : c.outcome === 'ask'
                            ? 'bs-ochre-t'
                            : undefined
                      }
                    >
                      {c.outcome.toUpperCase()}
                    </span>{' '}
                    <strong>{c.tool}</strong> {c.argv_or_target} · {tierWord(c)}
                    {c.duration_ms != null ? ` · ${fmtDur(c.duration_ms)}` : ''} —{' '}
                    {c.summary}
                    {(c.pre_sha256 != null || c.post_sha256 != null) && (
                      <span className="bs-drawer-hashes">
                        {c.pre_sha256 != null && (
                          <>
                            pre <HashButton hash={c.pre_sha256} label={`${c.label} pre-write digest`} />{' '}
                          </>
                        )}
                        {c.post_sha256 != null && (
                          <>
                            post <HashButton hash={c.post_sha256} label={`${c.label} post-write digest`} />
                          </>
                        )}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {run.policy.length > 0 && (
            <section className="bs-drawer-sec">
              <h3>Policy decisions — journalled before the decision</h3>
              {run.policy.map((p) => (
                <div key={p.id} className="bs-drawer-policy">
                  <p className="bs-drawer-agate">
                    {p.permission} → <strong>{p.decision}</strong> · risk {p.risk_score}
                    {p.requires_human_gate ? ' · human gate required' : ' · no human gate'}{' '}
                    · {fmtTime(p.at)}
                  </p>
                  <p className="bs-drawer-quote">“{p.reason}”</p>
                  <p className="bs-drawer-agate">Proposed: {p.proposed}</p>
                </div>
              ))}
            </section>
          )}

          <section className="bs-drawer-sec">
            <h3>
              Events — the ledger, hash-chained ({run.events.length} rows)
            </h3>
            <p className="bs-drawer-agate">
              Each row folds open: prev-hash → event-hash, detail and payload.
              Sequence numbers restart per lineage.
            </p>
            <ul className="bs-ev">
              {run.events.map((e) => {
                const open = openEv === e.seq
                return (
                  <li key={e.event_id} className={open ? 'is-open' : undefined}>
                    <button
                      type="button"
                      className="bs-ev-head"
                      aria-expanded={open}
                      aria-controls={`bs-ev-${run.id}-${e.seq}`}
                      onClick={() => setOpenEv(open ? null : e.seq)}
                    >
                      <span className="bs-ev-seq">#{e.seq}</span>
                      <span className="bs-ev-time">{fmtClock(e.recorded_at)}</span>
                      <span className="bs-ev-type">{e.event_type}</span>
                      <span className="bs-ev-sum">{e.summary}</span>
                    </button>
                    <div id={`bs-ev-${run.id}-${e.seq}`} className="bs-ev-body" hidden={!open}>
                      <p className="bs-drawer-agate">
                        event_id <span className="bs-ev-id">{e.event_id}</span> ·
                        correlation {e.correlation_id}
                        {e.agent_role ? ` · role ${e.agent_role}` : ''}
                        {e.phase_after ? ` · phase ${e.phase_after}` : ''}
                      </p>
                      <p className="bs-drawer-agate">
                        prev_hash <HashButton hash={e.prev_hash} label={`event #${e.seq} prev_hash`} />{' '}
                        → event_hash{' '}
                        <HashButton hash={e.event_hash} label={`event #${e.seq} event_hash`} />
                      </p>
                      {e.detail != null && <p className="bs-drawer-agate">{e.detail}</p>}
                      {e.payload != null && (
                        <dl className="bs-ev-payload">
                          {Object.entries(e.payload).map(([k, v]) => (
                            <div key={k}>
                              <dt>{k}</dt>
                              <dd>{String(v)}</dd>
                            </div>
                          ))}
                        </dl>
                      )}
                    </div>
                  </li>
                )
              })}
            </ul>
          </section>
        </div>
      </div>
    </div>
  )
}

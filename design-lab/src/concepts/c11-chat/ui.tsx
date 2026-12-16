// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — shared UI primitives
// The system object (announce / inspectDigest / openThread), honest formatters,
// and the digest-inspect dialog with focus trap + Esc + focus return.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react'

// ── System context ──────────────────────────────────────────────────────────

export interface ClSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest-inspect dialog for a full 64-hex sha256. */
  inspectDigest: (hash: string, label: string) => void
  /** Switch the messenger to a thread (run or ambient). */
  openThread: (threadId: string) => void
}

export const ClCtx = createContext<ClSystem>({
  announce: () => {},
  inspectDigest: () => {},
  openThread: () => {},
})

export const useCl = (): ClSystem => useContext(ClCtx)

// ── Formatters (tabular, honest) ────────────────────────────────────────────

/** `2026-12-11T09:41:07Z` → `09:41:07` */
export const fmtClock = (iso: string): string => iso.slice(11, 19)

/** `2026-12-11T09:41:07Z` → `2026-12-11 09:41:07Z` */
export const fmtStamp = (iso: string): string => `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

/** `2026-12-11T09:41:07Z` → `Dec 11` */
export const fmtDayShort = (iso: string): string => {
  const d = new Date(iso)
  return d.toLocaleDateString('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric' })
}

/** `2026-12-11T09:41:07Z` → `December 11, 2026` */
export const fmtDayLong = (iso: string): string =>
  new Date(iso).toLocaleDateString('en-US', {
    timeZone: 'UTC',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  })

/** 504000 → `8m 24s`; 240 → `0.24s` */
export const fmtDur = (ms: number): string => {
  if (ms >= 60_000) {
    const m = Math.floor(ms / 60_000)
    const s = Math.round((ms % 60_000) / 1000)
    return s === 0 ? `${m}m` : `${m}m ${s}s`
  }
  return `${(ms / 1000).toFixed(ms < 1000 ? 2 : 1)}s`
}

export const fmtInt = (n: number): string => n.toLocaleString('en-US')

export const trunc = (s: string, n = 8): string => (s.length > n ? `${s.slice(0, n)}…` : s)

export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

// ── Digest chip — truncated hash, opens the inspect dialog ──────────────────

export function DigestChip({
  hash,
  label,
  chars = 10,
  prefix,
}: {
  hash: string
  label: string
  chars?: number
  prefix?: string
}) {
  const { inspectDigest } = useCl()
  return (
    <button
      type="button"
      className="cl-digest"
      onClick={() => inspectDigest(hash, label)}
      title={`Inspect full sha256 — ${label}`}
    >
      {prefix != null && <span className="cl-digest-k">{prefix}</span>}
      {hash.slice(0, chars)}…
    </button>
  )
}

// ── Status / tier chips ─────────────────────────────────────────────────────

export function TierChip({ tier }: { tier: 'T1' | 'T2' }) {
  return (
    <span className={`cl-chip cl-chip--tier-${tier}`}>
      {tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
    </span>
  )
}

export function StatusChip({ status, tone }: { status: string; tone: string }) {
  return <span className={`cl-chip cl-chip--${tone}`}>{status}</span>
}

// ── Modal hook — focus in, Esc closes, focus returns ────────────────────────

export function useModal(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  const lastFocus = useRef<Element | null>(null)

  useEffect(() => {
    if (!open) return
    lastFocus.current = document.activeElement
    const t = window.setTimeout(() => ref.current?.focus({ preventScroll: true }), 0)

    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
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
    document.addEventListener('keydown', onKey, true)
    return () => {
      window.clearTimeout(t)
      document.removeEventListener('keydown', onKey, true)
      if (lastFocus.current instanceof HTMLElement) lastFocus.current.focus()
    }
  }, [open, onClose])

  return ref
}

// ── Digest inspect dialog ───────────────────────────────────────────────────

export interface DigestDialogState {
  hash: string
  label: string
}

export function DigestDialog({
  state,
  onClose,
}: {
  state: DigestDialogState | null
  onClose: () => void
}) {
  const { announce } = useCl()
  const ref = useModal(state != null, onClose)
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
    <div className="cl-overlay" role="presentation" onClick={onClose}>
      <div
        ref={ref}
        className="cl-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={`sha256 digest — ${state.label}`}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <p className="cl-dialog-k">{state.label}</p>
        <p className="cl-dialog-title">sha256 · 64 hex</p>
        <pre className="cl-dialog-hash">{state.hash}</pre>
        <div className="cl-dialog-actions">
          <button type="button" className="cl-btn cl-btn--solid" onClick={copy}>
            {copied ? 'Copied' : 'Copy digest'}
          </button>
          <button type="button" className="cl-btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="cl-dialog-note">
          Digests are truncated to 10 hex characters in the transcript. Mock data — no runtime connected.
        </p>
      </div>
    </div>
  )
}

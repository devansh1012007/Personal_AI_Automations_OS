// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — Thread & Turn
// The runtime as a conversation you can audit. A three-pane messenger:
// thread rail (one per run + ambient digest threads) / transcript with
// composer / follow-along context drawer. Every proposal, denial and proof
// arrives as a message with its evidence attached — the transcript is the
// interface, and the ledger is the transcript.
//
// Panes: rail (≥1280px static, drawer below) · transcript · context (≥1024px
// pane, bottom sheet / overlay below). Concept 11 of 20.
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/manrope/400.css'
import '@fontsource/manrope/500.css'
import '@fontsource/manrope/600.css'
import '@fontsource/manrope/700.css'
import '@fontsource/manrope/800.css'
import '@fontsource/jetbrains-mono/400.css'
import '@fontsource/jetbrains-mono/500.css'
import '@fontsource/jetbrains-mono/700.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, getRun } from '../../data/scenario'
import { buildThreads, presenceOf, type Msg, type Thread } from './threads'
import { matchReply } from './intents'
import { ClCtx, DigestDialog, fmtClock, prefersReducedMotion, type DigestDialogState } from './ui'
import { ThreadRail } from './rail'
import { Transcript, type ApprovalDecision } from './transcript'
import { ContextDrawer } from './drawer'
import { Composer } from './composer'

const THREADS: Thread[] = buildThreads()
const THREAD_BY_ID: Record<string, Thread> = Object.fromEntries(THREADS.map((t) => [t.id, t]))

// ── Mini phase timeline (transcript header) ─────────────────────────────────

const PHASE_CLASS: Record<string, string> = {
  EXECUTING: 'is-exec',
  FAILED: 'is-fail',
  BLOCKED: 'is-fail',
  ROLLED_BACK: 'is-fail',
  AWAITING_HUMAN: 'is-wait',
  COMMITTED: 'is-ok',
}

function PhaseStrip({ phases }: { phases: { phase: string; at: string; note?: string }[] }) {
  if (phases.length === 0) return null
  const last = phases[phases.length - 1].phase
  return (
    <div className="cl-phases">
      <div className="cl-phases-track" aria-hidden="true">
        {phases.map((p, i) => (
          <span
            key={`${p.phase}-${i}`}
            className={`cl-phase-seg${PHASE_CLASS[p.phase] ? ` ${PHASE_CLASS[p.phase]}` : ''}${p.phase === last ? ' is-terminal' : ''}`}
            title={`${p.phase} · ${fmtClock(p.at)}${p.note != null ? ` — ${p.note}` : ''}`}
          />
        ))}
      </div>
      <p className="cl-phases-label" title={phases.map((p) => p.phase).join(' → ')}>
        {phases.map((p) => p.phase).join(' → ')}
      </p>
    </div>
  )
}

// ── The concept ─────────────────────────────────────────────────────────────

export default function Concept() {
  // Threads and their (seeded + live) messages.
  const [threadId, setThreadId] = useState('run-7f3a2c')
  const [messages, setMessages] = useState<Record<string, Msg[]>>(() =>
    Object.fromEntries(THREADS.map((t) => [t.id, [...t.messages]])),
  )
  const [unread, setUnread] = useState<Record<string, number>>(() =>
    Object.fromEntries(THREADS.map((t) => [t.id, t.unread])),
  )
  const [decisions, setDecisions] = useState<Record<string, ApprovalDecision>>({})
  const [typing, setTyping] = useState<Record<string, boolean>>({})

  // Overlays and chrome.
  const [digest, setDigest] = useState<DigestDialogState | null>(null)
  const [railOpen, setRailOpen] = useState(false)
  const [ctxOpen, setCtxOpen] = useState(
    () => typeof window !== 'undefined' && window.innerWidth >= 1024,
  )
  const [wide, setWide] = useState(
    () => typeof window !== 'undefined' && window.matchMedia('(min-width: 1280px)').matches,
  )
  const [desk, setDesk] = useState(
    () => typeof window !== 'undefined' && window.matchMedia('(min-width: 1024px)').matches,
  )
  const [quiet, setQuiet] = useState(false)
  const [live, setLive] = useState('')

  const liveSeq = useRef(0)
  const replyTimers = useRef<number[]>([])
  const railRef = useRef<HTMLElement>(null)
  const ctxRef = useRef<HTMLElement>(null)
  const threadsBtnRef = useRef<HTMLButtonElement>(null)
  const ctxBtnRef = useRef<HTMLButtonElement>(null)

  const thread = THREAD_BY_ID[threadId]
  const current: Thread = useMemo(
    () => ({ ...thread, messages: messages[threadId] ?? thread.messages }),
    [thread, messages, threadId],
  )
  const presence = presenceOf(current)
  const run = current.runId != null ? getRun(current.runId) : undefined

  const announce = useCallback((msg: string) => setLive(msg), [])

  const selectThread = useCallback((id: string) => {
    setThreadId(id)
    setUnread((u) => ({ ...u, [id]: 0 }))
  }, [])

  const sys = useMemo(
    () => ({
      announce,
      inspectDigest: (hash: string, label: string) => setDigest({ hash, label }),
      openThread: selectThread,
    }),
    [announce, selectThread],
  )

  // ── Composer turn-taking: user turn → 600ms typing → honest agent turn ────

  const submitTurn = useCallback(
    (text: string) => {
      const targetId = threadId
      liveSeq.current += 1
      const userMsg: Msg = {
        kind: 'user',
        id: `live-u-${liveSeq.current}`,
        at: new Date().toISOString(),
        text,
      }
      setMessages((m) => ({ ...m, [targetId]: [...(m[targetId] ?? []), userMsg] }))
      setTyping((t) => ({ ...t, [targetId]: true }))

      const reply = matchReply(text)
      const delay = prefersReducedMotion() ? 0 : 600
      const timer = window.setTimeout(() => {
        liveSeq.current += 1
        const agentMsg: Msg = {
          kind: 'agent',
          id: `live-a-${liveSeq.current}`,
          at: new Date().toISOString(),
          text: reply.text,
          cite: reply.cite,
          tools: reply.tools,
          diff: reply.diff,
          digests: reply.digests,
        }
        setMessages((m) => ({ ...m, [targetId]: [...(m[targetId] ?? []), agentMsg] }))
        setTyping((t) => ({ ...t, [targetId]: false }))
      }, delay)
      replyTimers.current.push(timer)
    },
    [threadId],
  )

  useEffect(
    () => () => {
      replyTimers.current.forEach((t) => window.clearTimeout(t))
    },
    [],
  )

  // ── Approval decide (mock, honest about it) ───────────────────────────────

  const decide = useCallback(
    (specId: string, d: 'approved' | 'changes_requested') => {
      setDecisions((prev) => ({ ...prev, [specId]: { decision: d, at: new Date().toISOString() } }))
      announce(
        `Approval recorded: ${d === 'approved' ? 'approved' : 'changes requested'} — decided by human:reviewer (asserted). Recorded locally in this concept only.`,
      )
    },
    [announce],
  )

  // ── Overlay chrome: drawers, Esc, focus ───────────────────────────────────

  const closeRail = useCallback(() => {
    setRailOpen(false)
    requestAnimationFrame(() => threadsBtnRef.current?.focus())
  }, [])

  const closeCtx = useCallback(() => {
    setCtxOpen(false)
    requestAnimationFrame(() => ctxBtnRef.current?.focus())
  }, [])

  // Focus the first thread when the rail drawer opens.
  useEffect(() => {
    if (!railOpen) return
    const t = window.setTimeout(() => {
      railRef.current?.querySelector<HTMLElement>('.cl-thread')?.focus()
    }, 0)
    return () => window.clearTimeout(t)
  }, [railOpen])

  // Focus the sheet/overlay context drawer when it opens below 1024px.
  useEffect(() => {
    if (!ctxOpen || window.matchMedia('(min-width: 1024px)').matches) return
    const t = window.setTimeout(() => ctxRef.current?.focus({ preventScroll: true }), 0)
    return () => window.clearTimeout(t)
  }, [ctxOpen])

  // Esc closes overlays (the digest dialog traps its own Esc); breakpoint
  // crossings tidy the chrome.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (digest != null) return // handled inside the dialog
      if (railOpen) {
        closeRail()
        return
      }
      if (ctxOpen && window.matchMedia('(max-width: 1023px)').matches) closeCtx()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [railOpen, ctxOpen, digest, closeRail, closeCtx])

  useEffect(() => {
    const mql = window.matchMedia('(min-width: 1280px)')
    const on = () => {
      setWide(mql.matches)
      if (mql.matches) setRailOpen(false)
    }
    mql.addEventListener('change', on)
    return () => mql.removeEventListener('change', on)
  }, [])

  useEffect(() => {
    const mql = window.matchMedia('(min-width: 1024px)')
    const on = () => {
      setDesk(mql.matches)
      // Entering the small layout: an open pane would become a surprise sheet.
      if (!mql.matches) setCtxOpen(false)
    }
    mql.addEventListener('change', on)
    return () => mql.removeEventListener('change', on)
  }, [])

  const toggleQuiet = () => {
    setQuiet((v) => {
      announce(
        v
          ? 'Quiet hours off — concept-only control; nothing was muted.'
          : 'Quiet hours on — concept-only control; nothing is muted.',
      )
      return !v
    })
  }

  const toggleCtx = () => {
    if (ctxOpen) {
      closeCtx()
    } else {
      setCtxOpen(true)
    }
  }

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <div
      className={`cl-root${ctxOpen ? ' has-ctx' : ''}${railOpen ? ' rail-open' : ''}${wide ? ' is-wide' : ''}`}
    >
      <ClCtx.Provider value={sys}>
        <div className="cl-shell">
          {/* ── Header ─────────────────────────────────────────────────── */}
          <header className="cl-top">
            <a className="cl-back" href="/design-lab">
              ← Design Lab
            </a>

            <div className="cl-top-actions">
              <div className="cl-quiet">
                <button
                  type="button"
                  role="switch"
                  aria-checked={quiet}
                  className={`cl-switch${quiet ? ' is-on' : ''}`}
                  onClick={toggleQuiet}
                >
                  <span className="cl-switch-knob" aria-hidden="true" />
                </button>
                <span className="cl-quiet-label">
                  Quiet hours <em>concept-only control</em>
                </span>
              </div>
              <button
                ref={threadsBtnRef}
                type="button"
                className="cl-topbtn cl-threadsbtn"
                aria-expanded={railOpen}
                onClick={() => setRailOpen(true)}
              >
                <span className="cl-burger" aria-hidden="true" />
                Threads
              </button>
              <button
                ref={ctxBtnRef}
                type="button"
                className="cl-topbtn cl-ctxbtn"
                aria-expanded={ctxOpen}
                onClick={toggleCtx}
              >
                Context
              </button>
            </div>

            <div className="cl-brand">
              <p className="cl-brand-name">PAA</p>
              <h1 className="cl-h1">Conversational Ledger</h1>
            </div>

            <div className="cl-presence" role="status">
              <span className="cl-orb" aria-hidden="true" />
              <span className={`cl-presence-word cl-presence-word--${presence.tone}`}>
                {presence.word}
              </span>
              <span className="cl-presence-line">{presence.line}</span>
            </div>
          </header>

          {/* ── Left: thread rail (static ≥1280, drawer below) ─────────── */}
          <nav className={`cl-rail${railOpen ? ' is-open' : ''}`} ref={railRef} aria-label="Threads">
            <ThreadRail
              threads={THREADS}
              currentId={threadId}
              onSelect={selectThread}
              onClose={wide ? undefined : closeRail}
            />
          </nav>

          {/* ── Center: transcript + composer ──────────────────────────── */}
          <main className="cl-main" aria-label="Conversation">
            <div className="cl-mainhead">
              <div className="cl-mainhead-row">
                <h2 className="cl-threadtitle">
                  {current.kind === 'run' ? (
                    <span className="cl-threadtitle-id">{current.title}</span>
                  ) : (
                    <span className="cl-threadtitle-plain">{current.title}</span>
                  )}
                  <span className="cl-threadtitle-label">{current.label}</span>
                </h2>
                <span className={`cl-chip cl-chip--${current.statusTone}`}>{current.status}</span>
              </div>
              {run != null ? (
                <PhaseStrip phases={run.phases} />
              ) : (
                <p className="cl-ambient-note">
                  Ambient thread — agent-authored; it follows the ledger, not a single run.
                </p>
              )}
            </div>

            <Transcript
              thread={current}
              typing={typing[current.id] === true}
              decisions={decisions}
              onDecide={decide}
            />

            <Composer onSubmit={submitTurn} busy={typing[current.id] === true} />
          </main>

          {/* ── Right: follow-along context (pane ≥1024, sheet below) ──── */}
          {ctxOpen && (
            <aside className="cl-ctx" ref={ctxRef} role="complementary" aria-label="Run context" tabIndex={-1}>
              <ContextDrawer thread={current} onClose={closeCtx} />
            </aside>
          )}

          {/* ── Footer — on every thread ───────────────────────────────── */}
          <footer className="cl-foot">
            <p>Design concept 11 — mock data, no runtime connected</p>
            <p>
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note}
            </p>
          </footer>
        </div>

        {/* Drawer scrims (overlay modes only) */}
        {railOpen && !wide && (
          <div className="cl-scrim" onClick={closeRail} aria-hidden="true" />
        )}
        {ctxOpen && !desk && (
          <div className="cl-scrim" onClick={closeCtx} aria-hidden="true" />
        )}

        <DigestDialog state={digest} onClose={() => setDigest(null)} />

        {/* Polite announcements: decisions, copies, toggles */}
        <p className="cl-sr" aria-live="polite">
          {live}
        </p>
      </ClCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature three-pane messenger for the gallery ─────────
// Pure HTML/CSS, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="cl-tile" aria-hidden="true">
      <div className="cl-tile-top">
        <span className="cl-tile-brand">PAA · Conversational Ledger</span>
        <span className="cl-tile-orb" />
      </div>
      <div className="cl-tile-body">
        <div className="cl-tile-rail">
          <span className="cl-tile-group">ambient</span>
          <span className="cl-tile-thread">
            <span className="cl-tile-dot" />
            Morning digest
          </span>
          <span className="cl-tile-thread">
            <span className="cl-tile-dot" />
            Attention pings
          </span>
          <span className="cl-tile-group">runs</span>
          <span className="cl-tile-thread is-on">run-7f3a2c</span>
          <span className="cl-tile-thread">
            <span className="cl-tile-dot cl-tile-dot--brick" />
            run-91bd0e
          </span>
          <span className="cl-tile-thread">
            <span className="cl-tile-dot" />
            run-c447a1
          </span>
          <span className="cl-tile-thread">run-e8d92b</span>
          <span className="cl-tile-thread">run-5b6f30</span>
        </div>
        <div className="cl-tile-main">
          <span className="cl-tile-day">December 11, 2026</span>
          <div className="cl-tile-bub cl-tile-bub--user">Fix the flaky reconciliation test…</div>
          <div className="cl-tile-bub cl-tile-bub--agent">
            Suite passed — 39/0.
            <span className="cl-tile-cite">events 16–21</span>
          </div>
          <div className="cl-tile-tool">
            <span className="cl-tile-toolname">bash</span>
            <span className="cl-tile-toolargv">pytest tests/ -q</span>
            <span className="cl-tile-tier">Mediated (T2)</span>
          </div>
          <div className="cl-tile-pol">POLICY_CLEARED — risk 0.11</div>
        </div>
        <div className="cl-tile-ctx">
          <span className="cl-tile-ctxh">M-0421</span>
          <span className="cl-tile-kv">
            basis <b>explicit</b>
          </span>
          <span className="cl-tile-kv">
            tokens <b>180,000</b>
          </span>
          <span className="cl-tile-kv">
            clock <b>45 min</b>
          </span>
          <span className="cl-tile-meter">
            <span />
          </span>
          <span className="cl-tile-seal">VERIFIED</span>
        </div>
      </div>
    </div>
  )
}

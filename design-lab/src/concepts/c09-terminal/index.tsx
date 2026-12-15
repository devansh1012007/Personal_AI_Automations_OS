// ─────────────────────────────────────────────────────────────────────────────
// Concept 09 · Retro-Futurist Terminal — Phosphor Bureau
// An amber CRT operating system with today's information design.
// CRT frame · TUI panes · function keys · a real command line.
//
// Sections: F1 STATUS · F2 RUN · F3 EVIDENCE · F4 RECOVERY · F5 AUTHORITY
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'

import '@fontsource/vt323/400.css'
import '@fontsource/space-mono/400.css'
import '@fontsource/space-mono/700.css'

import './tokens.css'
import './styles.css'

import { AGENTS, DESIGN_LAB, PRODUCT, RUNS, WORKSPACES, getRun, primaryRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import { RtProvider, SECTIONS } from './shared'
import type {
  ApprovalEntry,
  ConsoleLine,
  DecisionKind,
  DecisionRecord,
  InspectTarget,
  SectionId,
  Sys,
  VerifyAnim,
} from './shared'
import { cx, KV } from './ui'
import { CMDS, KEY_LINES, cmdSuggest, tabComplete } from './commander'
import { SectionStatus } from './section-status'
import { SectionRun } from './section-run'
import { SectionEvidence } from './section-evidence'
import { SectionRecovery } from './section-recovery'
import { SectionAuthority } from './section-authority'

const TOTAL_EVENTS = RUNS.reduce((n, r) => n + r.events.length, 0)

export default function Concept() {
  const [reduced, setReduced] = useState<boolean>(
    () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  )
  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const fn = () => setReduced(mq.matches)
    mq.addEventListener('change', fn)
    return () => mq.removeEventListener('change', fn)
  }, [])

  const [section, setSection] = useState<SectionId>('status')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const run: Run = getRun(runId) ?? primaryRun

  const [inspectTarget, setInspectTarget] = useState<InspectTarget>({ t: 'none' })
  const [live, setLive] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [aboutOpen, setAboutOpen] = useState(false)
  const [booting, setBooting] = useState(!reduced)

  const [activePane, setActivePane] = useState<string | null>(null)
  const [sel, setSel] = useState<Record<string, number>>({})

  const [verifyAnim, setVerifyAnim] = useState<VerifyAnim | null>(null)
  const [approvals, setApprovals] = useState<ApprovalEntry[]>([])
  const [decisions, setDecisions] = useState<DecisionRecord[]>([])

  const [logVisible, setLogVisible] = useState(0)
  const [logCleared, setLogCleared] = useState(false)

  const [conLines, setConLines] = useState<ConsoleLine[]>([
    { id: 1, tone: 'sys', text: 'PAA EVIDENCE TERMINAL · OPERATOR CONSOLE — TYPE "HELP" FOR COMMANDS.' },
    { id: 2, tone: 'sys', text: 'F1–F5 (OR ALT+1–5) SWITCH SECTIONS · TAB COMPLETES · ↑↓ HISTORY.' },
  ])
  const conId = useRef(3)
  const [history, setHistory] = useState<string[]>([])

  const [clock, setClock] = useState(() => new Date())
  const mainRef = useRef<HTMLDivElement>(null)
  const focusFirstRef = useRef(false)
  const noticeTimer = useRef<number | null>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])

  const pushConsole = useCallback((text: string, tone: ConsoleLine['tone'] = 'out') => {
    setConLines((ls) => [...ls.slice(-79), { id: conId.current++, tone, text }])
  }, [])

  // live clock
  useEffect(() => {
    const t = window.setInterval(() => setClock(new Date()), 1000)
    return () => window.clearInterval(t)
  }, [])

  // run switch → reset the log stream + announce (capped, once per mount)
  useEffect(() => {
    setLogVisible(reduced ? run.events.length : 0)
    setLogCleared(false)
    announce(`${run.id} mounted — ${run.events.length} ledger events.`)
  }, [run.id]) // eslint-disable-line react-hooks/exhaustive-deps

  // stale verify animation for a previous run
  useEffect(() => {
    setVerifyAnim(null)
  }, [run.id])

  // section switching (F-keys, Alt+1–5, clicks, commands)
  const goSection = useCallback((s: SectionId, focusFirst = false) => {
    setSection((prev) => {
      if (prev !== s && focusFirst) focusFirstRef.current = true
      return s
    })
  }, [])

  useEffect(() => {
    if (!focusFirstRef.current) return
    focusFirstRef.current = false
    const first = mainRef.current?.querySelector<HTMLElement>('.rt-pane')
    first?.focus({ preventScroll: true })
  }, [section])

  // global keyboard: F1–F5, Alt+1–5, Escape
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (booting) {
        setBooting(false)
        return
      }
      if (aboutOpen) {
        if (e.key === 'Escape') setAboutOpen(false)
        return
      }
      const fk = /^F([1-5])$/.exec(e.key)
      if (fk) {
        e.preventDefault()
        goSection(SECTIONS[Number(fk[1]) - 1].key, true)
        return
      }
      if (e.altKey && /^[1-5]$/.test(e.key)) {
        e.preventDefault()
        goSection(SECTIONS[Number(e.key) - 1].key, true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [booting, aboutOpen, goSection])

  // mock verification sequence — checks re-land one by one, then one bloom
  const triggerVerify = useCallback(() => {
    const r = run
    if (!r.bundle) {
      pushConsole(`?VERIFY — NO ATTESTED BUNDLE FOR ${r.id.toUpperCase()}. NOTHING TO VERIFY.`, 'err')
      announce('No bundle to verify.')
      return
    }
    pushConsole(`VERIFY — RE-RUNNING ${r.bundle.verification.checks.length} CHECKS ON ${r.bundle.bundle_id} (MOCK).`)
    setVerifyAnim({ runId: r.id, step: 0, done: false })
  }, [run, pushConsole, announce])

  useEffect(() => {
    if (!verifyAnim || verifyAnim.done) return
    const checks = getRun(verifyAnim.runId)?.bundle?.verification.checks.length ?? 0
    const t = window.setTimeout(() => {
      setVerifyAnim((v) => {
        if (!v) return v
        const next = v.step + 1
        if (next > checks) {
          const b = getRun(v.runId)?.bundle
          announce(`Verification complete: ${b?.verification.state ?? ''}, exit ${b?.verification.exit_code ?? '?'}.`)
          pushConsole(`VERIFY — ${b?.verification.state} · EXIT ${b?.verification.exit_code} · ${b?.bundle_id}`)
          return { ...v, step: next, done: true }
        }
        return { ...v, step: next }
      })
    }, 170)
    return () => window.clearTimeout(t)
  }, [verifyAnim, announce, pushConsole])

  useEffect(() => {
    if (verifyAnim?.done) {
      const t = window.setTimeout(() => setVerifyAnim(null), 1200)
      return () => window.clearTimeout(t)
    }
  }, [verifyAnim])

  // recovery decision for run-5b6f30
  const decide = useCallback(
    (kind: DecisionKind) => {
      setDecisions((ds) => [...ds, { at: new Date().toISOString(), kind, by: 'operator@terminal' }])
      announce(`Decision recorded: ${kind}. Mock — no runtime effect.`)
      pushConsole(`DECISION RECORDED — ${kind} · RUN-5B6F30 · MOCK, NO RUNTIME EFFECT.`)
    },
    [announce, pushConsole],
  )

  // approvals from the command flow
  const recordApproval = useCallback(
    (decision: 'approved' | 'changes_requested', note?: string) => {
      const entry: ApprovalEntry = {
        runId: run.id,
        approver: 'operator@terminal',
        decision,
        note:
          note?.trim() ||
          (decision === 'approved'
            ? 'Recorded from the terminal command line (mock).'
            : 'Changes requested from the terminal command line (mock).'),
        at: new Date().toISOString(),
        session: true,
      }
      setApprovals((as) => [...as, entry])
      announce(`${decision === 'approved' ? 'Approval' : 'Change request'} recorded for ${run.id}.`)
      pushConsole(
        `${decision === 'approved' ? 'APPROVAL' : 'CHANGES REQUESTED'} — ${run.id.toUpperCase()} · "${entry.note}"`,
      )
    },
    [run, announce, pushConsole],
  )

  // sha copy with a status-bar flash
  const copySha = useCallback(
    (sha: string) => {
      const flash = (msg: string) => {
        setNotice(msg)
        if (noticeTimer.current) window.clearTimeout(noticeTimer.current)
        noticeTimer.current = window.setTimeout(() => setNotice(null), 1900)
      }
      const ok = () => {
        flash(`[COPIED] ${sha.slice(0, 12)}…`)
        announce('SHA-256 copied to clipboard.')
      }
      const no = () => {
        flash('[CLIPBOARD UNAVAILABLE]')
        announce('Clipboard copy failed.')
      }
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
          navigator.clipboard.writeText(sha).then(ok, no)
        } else {
          no()
        }
      } catch {
        no()
      }
    },
    [announce],
  )

  const selOf = useCallback(
    (paneId: string, count: number) => {
      const i = sel[paneId] ?? 0
      return count <= 0 ? 0 : Math.min(i, count - 1)
    },
    [sel],
  )

  const setSelOf = useCallback((paneId: string, i: number) => {
    setSel((s) => ({ ...s, [paneId]: i }))
  }, [])

  // ── the command line ───────────────────────────────────────────────────────
  const exec = useCallback(
    (raw: string) => {
      const trimmed = raw.trim()
      if (!trimmed) return
      setHistory((h) => (h[h.length - 1] === trimmed ? h : [...h, trimmed]))
      pushConsole(`> ${trimmed}`, 'in')
      const lower = trimmed.toLowerCase()
      const sp = lower.indexOf(' ')
      const name = sp === -1 ? lower : lower.slice(0, sp)
      const arg = sp === -1 ? '' : trimmed.slice(sp + 1).trim()

      switch (name) {
        case 'help': {
          pushConsole('COMMANDS:')
          for (const c of CMDS) pushConsole(`  ${c.usage}  —  ${c.desc}`)
          break
        }
        case 'keys': {
          for (const l of KEY_LINES) pushConsole(l)
          break
        }
        case 'open': {
          if (!arg) {
            pushConsole('?SYNTAX ERROR — USAGE: OPEN <RUN-ID>. TRY: OPEN RUN-7F3A2C (TAB COMPLETES).', 'err')
            break
          }
          const t = arg.toLowerCase()
          const exact = RUNS.find((r) => r.id.toLowerCase() === t)
          if (!exact && (t.includes(' ') || t.length < 3)) {
            pushConsole(`?SYNTAX ERROR — NO RUN MATCHES "${arg}".`, 'err')
            break
          }
          const partial = RUNS.filter(
            (r) => r.id.toLowerCase().includes(t) || r.label.toLowerCase().includes(t),
          )
          const target = exact ?? (partial.length === 1 ? partial[0] : undefined)
          if (!target) {
            if (partial.length > 1) {
              pushConsole(`?AMBIGUOUS — MATCHES: ${partial.map((r) => r.id.toUpperCase()).join(' · ')}.`, 'err')
            } else {
              pushConsole(
                `?SYNTAX ERROR — NO RUN MATCHES "${arg}". KNOWN: ${RUNS.map((r) => r.id.toUpperCase()).join(' · ')}.`,
                'err',
              )
            }
            break
          }
          setRunId(target.id)
          pushConsole(`OPEN — ${target.id.toUpperCase()} MOUNTED · ${target.label} · ${target.events.length} EVENTS.`)
          announce(`${target.id} mounted.`)
          break
        }
        case 'verify': {
          goSection('evidence')
          triggerVerify()
          break
        }
        case 'decide': {
          const map: Record<string, DecisionKind> = {
            inspect: 'INSPECT WORKSPACE',
            discard: 'DISCARD WORKSPACE',
            escalate: 'ESCALATE',
          }
          const kind = map[arg.toLowerCase()]
          if (!kind) {
            pushConsole('?SYNTAX ERROR — USAGE: DECIDE INSPECT|DISCARD|ESCALATE (RUN-5B6F30).', 'err')
            break
          }
          goSection('recovery')
          decide(kind)
          break
        }
        case 'approve':
        case 'changes': {
          goSection('authority')
          recordApproval(name === 'approve' ? 'approved' : 'changes_requested', arg)
          break
        }
        case 'find': {
          if (!arg) {
            pushConsole('?SYNTAX ERROR — USAGE: FIND <TEXT>.', 'err')
            break
          }
          const q = arg.toLowerCase()
          const runHits = RUNS.filter((r) =>
            `${r.id} ${r.label} ${r.task.goal} ${r.summary}`.toLowerCase().includes(q),
          ).length
          let evN = 0
          for (const r of RUNS) {
            for (const ev of r.events) {
              if (`${ev.event_type} ${ev.summary}`.toLowerCase().includes(q)) evN++
            }
          }
          setInspectTarget({ t: 'find', q: arg })
          pushConsole(`FIND "${arg}" — ${runHits} RUN(S) · ${evN} EVENT(S). RESULTS IN THE INSPECTOR.`)
          announce(`Find ${arg}: ${runHits} runs, ${evN} events.`)
          break
        }
        case 'clear': {
          setConLines([])
          setLogVisible(0)
          setLogCleared(true)
          announce('Console and event log cleared.')
          break
        }
        default: {
          const sugg = cmdSuggest(name)
          pushConsole(`?SYNTAX ERROR — UNKNOWN COMMAND "${name}".`, 'err')
          if (sugg.length) pushConsole(`  DID YOU MEAN: ${sugg.map((s) => s.toUpperCase()).join(' · ')}?`, 'err')
          pushConsole('  TYPE "HELP" FOR THE COMMAND LIST.', 'err')
        }
      }
    },
    [goSection, triggerVerify, decide, recordApproval, pushConsole, announce],
  )

  const sys: Sys = useMemo(
    () => ({
      reduced,
      run,
      section,
      goSection,
      setRunId,
      inspectTarget,
      inspect: setInspectTarget,
      announce,
      copySha,
      decide,
      triggerVerify,
      verifyAnim,
      approvals,
      decisions,
      activePane,
      setActivePane,
      selOf,
      setSelOf,
      logVisible,
      setLogVisible,
      logCleared,
      setLogCleared,
    }),
    [
      reduced,
      run,
      section,
      goSection,
      inspectTarget,
      announce,
      copySha,
      decide,
      triggerVerify,
      verifyAnim,
      approvals,
      decisions,
      activePane,
      selOf,
      setSelOf,
      logVisible,
      logCleared,
    ],
  )

  return (
    <RtProvider value={sys}>
      <div className={cx('rt-root', reduced && 'rt-root--still')}>
        <div className="rt-crt">
          <div className="rt-screen">
            <div className="rt-app">
              <header className="rt-title">
                <span className="rt-title-name">PAA · EVIDENCE TERMINAL</span>
                <span className="rt-title-v">v{PRODUCT.version}</span>
                <span className="rt-title-r">{PRODUCT.tagline.toUpperCase()}</span>
              </header>

              <div ref={mainRef} className={cx('rt-main', `rt-main--${section}`)} aria-label={`${section} panes`}>
                {section === 'status' && <SectionStatus />}
                {section === 'run' && <SectionRun />}
                {section === 'evidence' && <SectionEvidence />}
                {section === 'recovery' && <SectionRecovery />}
                {section === 'authority' && <SectionAuthority />}
              </div>

              <ConsoleBar lines={conLines} history={history} onExec={exec} onInfo={pushConsole} />

              <footer className="rt-status">
                <nav className="rt-fkeys" aria-label="Sections — function keys">
                  {SECTIONS.map((s) => (
                    <button
                      key={s.key}
                      type="button"
                      className={cx('rt-fk', section === s.key && 'rt-fk--on')}
                      aria-pressed={section === s.key}
                      onClick={() => goSection(s.key, true)}
                      title={`${s.fk} or Alt+${s.alt}`}
                    >
                      <b>{s.fk}</b> {s.label}
                    </button>
                  ))}
                </nav>
                <span className="rt-srun">
                  RUN:<b> {run.id}</b>
                </span>
                <span className="rt-status-r">
                  {notice && <span className="rt-notice">{notice}</span>}
                  <span className="rt-live">
                    <i className="rt-dot" aria-hidden />LIVE
                  </span>
                  <span className="rt-clock">{clock.toTimeString().slice(0, 8)}</span>
                  <span className="rt-mock">MOCK DATA · NO RUNTIME</span>
                  <button type="button" className="rt-abtn" onClick={() => setAboutOpen(true)}>
                    [ABOUT]
                  </button>
                  <a className="rt-abtn" href="/design-lab">
                    [EXIT TO LAB]
                  </a>
                </span>
              </footer>
            </div>

            {/* CRT glass — static decoration, never above interaction */}
            <div className="rt-scan" aria-hidden />
            <div className="rt-vig" aria-hidden />
            <div className="rt-glass" aria-hidden />

            {booting && <Boot onDone={() => setBooting(false)} />}
            {aboutOpen && <About onClose={() => setAboutOpen(false)} />}

            <div className="rt-vh" aria-live="polite">
              {live}
            </div>
          </div>

          <div className="rt-base">
            <span className="rt-base-name">PAA · EVIDENCE TERMINAL</span>
            <span className="rt-led" title="POWER" />
          </div>
        </div>
      </div>
    </RtProvider>
  )
}

// ── Boot sequence — skippable with any key or click ──────────────────────────

function Boot({ onDone }: { onDone: () => void }) {
  const lines = useMemo(
    () => [
      `PAA EVIDENCE TERMINAL v${PRODUCT.version}`,
      'INITIALIZING PHOSPHOR…',
      `LEDGER REPLAY… ${TOTAL_EVENTS} EVENTS`,
      'POLICY TABLE LOADED — DETERMINISTIC, MODEL-FREE',
      `AGENTS ONLINE… ${AGENTS.length} ROLES · ${WORKSPACES.length} WORKSPACES`,
      'READY_',
    ],
    [],
  )
  const [n, setN] = useState(0)

  useEffect(() => {
    if (n < lines.length) {
      const t = window.setTimeout(() => setN(n + 1), n === 0 ? 340 : 300)
      return () => window.clearTimeout(t)
    }
    const t = window.setTimeout(onDone, 380)
    return () => window.clearTimeout(t)
  }, [n, lines, onDone])

  useEffect(() => {
    const skip = () => onDone()
    window.addEventListener('keydown', skip)
    window.addEventListener('pointerdown', skip)
    return () => {
      window.removeEventListener('keydown', skip)
      window.removeEventListener('pointerdown', skip)
    }
  }, [onDone])

  return (
    <div className="rt-boot" role="dialog" aria-label="Boot sequence — press any key to skip">
      {lines.slice(0, n).map((l, i) => (
        <div key={i} className={cx('rt-boot-line', i === 0 && 'rt-boot-line--head')}>
          {l}
        </div>
      ))}
      <span className="rt-boot-cur" aria-hidden />
      <div className="rt-boot-skip">PRESS ANY KEY TO SKIP_</div>
    </div>
  )
}

// ── Command bar — console feed + real prompt with a blinking block cursor ───

function ConsoleBar({
  lines,
  history,
  onExec,
  onInfo,
}: {
  lines: ConsoleLine[]
  history: string[]
  onExec: (cmd: string) => void
  onInfo: (text: string, tone?: ConsoleLine['tone']) => void
}) {
  const feedRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const measureRef = useRef<HTMLSpanElement>(null)
  const progRef = useRef(false)

  const [value, setValue] = useState('')
  const [hIdx, setHIdx] = useState(-1)
  const [caret, setCaret] = useState(0)
  const [focused, setFocused] = useState(false)
  const [charW, setCharW] = useState(8.4)

  useEffect(() => {
    const measure = () => {
      if (measureRef.current) setCharW(measureRef.current.getBoundingClientRect().width / 20)
    }
    measure()
    document.fonts?.ready.then(measure).catch(() => {})
  }, [])

  useEffect(() => {
    const el = feedRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [lines])

  const syncCaret = () => {
    const el = inputRef.current
    if (!el) return
    const pos = Math.min(el.selectionStart ?? el.value.length, el.value.length)
    setCaret(Math.max(0, pos * charW - el.scrollLeft))
  }

  // caret parks at the end of the line when the prompt is not focused
  useEffect(() => {
    if (!focused) setCaret(Math.max(0, value.length * charW))
  }, [value, charW, focused])

  // programmatic value changes (history, completion) put the caret at the end
  useEffect(() => {
    if (!progRef.current) return
    progRef.current = false
    const el = inputRef.current
    if (el) {
      el.setSelectionRange(el.value.length, el.value.length)
      if (focused) syncCaret()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])

  const setProg = (v: string) => {
    progRef.current = true
    setValue(v)
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      onExec(value)
      setValue('')
      setHIdx(-1)
      window.requestAnimationFrame(syncCaret)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      if (!history.length) return
      const ni = hIdx < 0 ? history.length - 1 : Math.max(0, hIdx - 1)
      setHIdx(ni)
      setProg(history[ni])
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      if (hIdx < 0) return
      const ni = hIdx + 1
      if (ni >= history.length) {
        setHIdx(-1)
        setProg('')
      } else {
        setHIdx(ni)
        setProg(history[ni])
      }
    } else if (e.key === 'Tab') {
      e.preventDefault()
      const res = tabComplete(value, RUNS.map((r) => r.id))
      if (!res) return
      setProg(res.next)
      if (res.matches.length > 1) {
        onInfo(`MATCHES: ${res.matches.join(' · ').toUpperCase()}`, 'sys')
      }
    }
  }

  return (
    <div className="rt-cmdbar">
      <div ref={feedRef} className="rt-cmdout" aria-label="Console output">
        {lines.map((l) => (
          <div key={l.id} className={`rt-cline rt-cline--${l.tone}`}>
            <span className="rt-pfx" aria-hidden>
              {l.tone === 'in' ? '>' : l.tone === 'err' ? '?' : l.tone === 'sys' ? '·' : ':'}
            </span>
            {l.text}
          </div>
        ))}
      </div>
      <div className="rt-cmdline" onClick={(e) => {
        if (e.target === e.currentTarget) inputRef.current?.focus()
      }}>
        <span className="rt-prompt" aria-hidden>
          &gt;
        </span>
        <div className="rt-inputwrap">
          <input
            ref={inputRef}
            className="rt-cinput"
            type="text"
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            aria-label="Command line — type HELP and press Enter"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={onKeyDown}
            onKeyUp={syncCaret}
            onSelect={syncCaret}
            onFocus={() => {
              setFocused(true)
              syncCaret()
            }}
            onBlur={() => setFocused(false)}
          />
          <span ref={measureRef} className="rt-measure" aria-hidden>
            MMMMMMMMMMMMMMMMMMMM
          </span>
          <span
            className={cx('rt-caret', !focused && 'rt-caret--idle')}
            style={{ transform: `translateX(${caret}px)` }}
            aria-hidden
          />
        </div>
      </div>
    </div>
  )
}

// ── About overlay ────────────────────────────────────────────────────────────

function About({ onClose }: { onClose: () => void }) {
  const boxRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    boxRef.current?.focus()
  }, [])
  return (
    <div
      className="rt-about"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div ref={boxRef} className="rt-about-box" tabIndex={-1} role="dialog" aria-label="About this concept">
        <header className="rt-pane-t">
          <span className="rt-pane-notch" aria-hidden>┤</span>
          <span className="rt-pane-title">ABOUT</span>
          <span className="rt-pane-fill" aria-hidden />
          <span className="rt-pane-notch" aria-hidden>├</span>
        </header>
        <div className="rt-about-body">
          <div className="rt-big">DESIGN CONCEPT 09 · RETRO-FUTURIST TERMINAL</div>
          <p className="rt-dim">
            PHOSPHOR BUREAU — "PHOSPHOR PROFESSIONALISM. AN AMBER CRT OPERATING SYSTEM WITH TODAY'S INFORMATION DESIGN —
            WARM GLASS, MODERN DISCIPLINE."
          </p>
          <div className="rt-kv">
            <KV k="PRODUCT" v={`${PRODUCT.full} · v${PRODUCT.version}`} />
            <KV k="PRINCIPLE" v={PRODUCT.tagline} />
            <KV k="CATEGORY" v={PRODUCT.category} />
            <KV k="DATA" v={DESIGN_LAB.note.toUpperCase()} />
            <KV k="SECTIONS" v="F1 STATUS · F2 RUN · F3 EVIDENCE · F4 RECOVERY · F5 AUTHORITY" />
            <KV
              k="KEYS"
              v="J/K SELECT · ENTER INSPECT · G RESUME LOG · TAB COMPLETE · ALT+1–5 SECTIONS · ↑↓ HISTORY"
            />
          </div>
          <p className="rt-note rt-dim">
            EVERY DECISION, APPROVAL AND VERIFICATION RE-RUN IN THIS CONCEPT IS A LOCAL MOCK EFFECT — NO PAA RUNTIME,
            LEDGER OR API IS CONNECTED.
          </p>
          <div className="rt-btnrow">
            <button type="button" className="rt-btn" onClick={onClose}>
              CLOSE
            </button>
            <a className="rt-btn" href="/design-lab">
              EXIT TO LAB
            </a>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Preview tile — a miniature amber CRT, pure static HTML/CSS ───────────────

export function PreviewTile(): ReactNode {
  return (
    <div className="rt-tile">
      <div className="rt-tile-crt">
        <div className="rt-tile-screen">
          <div className="rt-tpane rt-tpane--a">
            <div className="rt-tpane-t">STATUS</div>
            <div className="rt-tpane-r">
              <i className="g">◆</i>COMMITTED 08:24
            </div>
            <div className="rt-tpane-r">
              <i>⊘</i>BLOCKED 02:41
            </div>
            <div className="rt-tpane-r">
              <i className="d">?</i>UNKNOWN 03:54
            </div>
            <div className="rt-tpane-cur">▌</div>
          </div>
          <div className="rt-tpane">
            <div className="rt-tpane-t">RISK</div>
            <div className="rt-tpane-bar">
              █████████<em>░</em>
              <span className="lbl">0.92</span>
            </div>
            <div className="rt-tpane-bar">
              █<em>░░░░░░░░░</em>
              <span className="lbl">0.11</span>
            </div>
          </div>
          <div className="rt-tpane">
            <div className="rt-tpane-t">VERIFY</div>
            <div className="rt-tpane-big">VERIFIED</div>
            <div className="rt-tpane-sub">39 PASSED · EXIT 0</div>
          </div>
          <div className="rt-tile-scan" aria-hidden />
          <div className="rt-tile-vig" aria-hidden />
        </div>
        <div className="rt-tile-base">
          <span className="rt-tile-name">PAA</span>
          <span className="rt-tile-led" aria-hidden />
        </div>
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Concept 10 · Warm Tactile Workspace — Møbel & Mål
// A calm desk for careful review. Warm neutrals, soft depth, comfortable
// density — evidence you want to sit with. Runs are paper sheets, the bundle
// is a folder, attention is a row of pinned notes under washi tape.
//
// Spaces: Desk · Runs · Evidence · Recovery · Authority
// ─────────────────────────────────────────────────────────────────────────────

import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState,
} from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'

import '@fontsource/source-serif-4/400.css'
import '@fontsource/source-serif-4/400-italic.css'
import '@fontsource/source-serif-4/600.css'
import '@fontsource/nunito-sans/400.css'
import '@fontsource/nunito-sans/600.css'
import '@fontsource/nunito-sans/700.css'

import './tokens.css'
import './styles.css'

import { ATTENTION, DESIGN_LAB, PRODUCT, RUNS, primaryRun } from '../../data/scenario'
import type { ApprovalRow } from '../../data/types'
import {
  Badge, Dot, HashChip, HonestyLine, Label, Quote, SourceBadge, TierBadge,
  WwCtx, cx, diffForFile, fmtBytes, fmtDur, fmtStamp, useWw,
} from './ui'
import type { DrawerState, SpaceId, WwSys } from './ui'
import { DeskSpace } from './desk'
import { RunsSpace } from './runs'
import { EvidenceSpace } from './evidence'
import { RecoverySpace } from './recovery'
import type { UnknownChoice } from './recovery'
import { AuthoritySpace } from './authority'

const SPACES: { id: SpaceId; label: string; blurb: string }[] = [
  { id: 'desk', label: 'Desk', blurb: 'What needs a human eye today' },
  { id: 'runs', label: 'Runs', blurb: 'The selected run, as a workbook' },
  { id: 'evidence', label: 'Evidence', blurb: 'The attested bundle and its paperwork' },
  { id: 'recovery', label: 'Recovery', blurb: 'Two case files, handled carefully' },
  { id: 'authority', label: 'Authority', blurb: 'Mandates, grants, refusals, endorsements' },
]

const SPACE_TITLES: Record<SpaceId, { title: string; blurb: string }> = {
  desk: { title: 'The desk', blurb: 'Pinned notes, current work, and a quiet word about this place.' },
  runs: { title: 'Run workbook', blurb: 'One run at a time — mandate, confinement, lifecycle, calls, decisions, events.' },
  evidence: { title: 'Evidence', blurb: 'The folder, the printout, the ledgers — proof you can sit with.' },
  recovery: { title: 'Recovery shelf', blurb: 'Interrupted work, reconciled honestly. Unknown is not failure.' },
  authority: { title: 'Authority shelf', blurb: 'Who asked, what was granted, what was refused, who vouched.' },
}

// ── Clipboard with a gentle toast ────────────────────────────────────────────

function fallbackCopy(text: string) {
  try {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    document.body.removeChild(ta)
  } catch {
    /* clipboard unavailable — the toast still reads honestly */
  }
}

// ── The inspection drawer ────────────────────────────────────────────────────

const DRAWER_KICKERS: Record<DrawerState['kind'], string> = {
  event: 'Ledger event',
  file: 'Changed file',
  test: 'Test result',
  tool: 'Tool call',
  report: 'Report item',
}

function DrawerBody({ state }: { state: DrawerState }) {
  const sys = useWw()
  const run = RUNS.find((r) => r.id === state.runId)!

  if (state.kind === 'event') {
    const ev = state.ev
    return (
      <>
        <p className="ww-drawer-type ww-mono">{ev.event_type}</p>
        <p className="ww-drawer-summary">{ev.summary}</p>
        {ev.detail && <p className="ww-drawer-detail">{ev.detail}</p>}
        <div className="ww-drawer-facts">
          <div><Label>Sequence</Label><p className="ww-num">#{ev.seq}</p></div>
          <div><Label>Recorded</Label><p>{fmtStamp(ev.recorded_at)}</p></div>
          <div><Label>Role</Label><p>{ev.agent_role ?? '—'}</p></div>
          <div><Label>Phase after</Label><p>{ev.phase_after ?? '—'}</p></div>
        </div>
        <Label>Payload</Label>
        {ev.payload && Object.keys(ev.payload).length > 0 ? (
          <dl className="ww-drawer-payload">
            {Object.entries(ev.payload).map(([k, v]) => (
              <div key={k}>
                <dt className="ww-mono">{k}</dt>
                <dd>{String(v)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="ww-drawer-detail">No payload fields.</p>
        )}
        <Label>Digests</Label>
        <div className="ww-hashrow">
          <HashChip value={ev.event_id} label="event_id" head={16} />
          <HashChip value={ev.prev_hash} label="prev_hash" head={12} />
          <HashChip value={ev.event_hash} label="event_hash" head={12} />
        </div>
        <HonestyLine>
          prev_hash chains this event to the one before it — the ledger is truth, this drawer is a view.
        </HonestyLine>
      </>
    )
  }

  if (state.kind === 'file') {
    const f = state.file
    const lines = diffForFile(run.workspace.diff, f.path)
    return (
      <>
        <p className="ww-drawer-type ww-mono">{f.path}</p>
        <div className="ww-drawer-facts">
          <div>
            <Label>Status</Label>
            <p><Badge tone={f.status === 'created' ? 'sage' : f.status === 'deleted' ? 'clay' : 'neutral'} outline>{f.status}</Badge></p>
          </div>
          <div><Label>Changes</Label><p><span className="ww-tone-sage">+{f.additions}</span> <span className="ww-tone-clay">−{f.deletions}</span></p></div>
          <div><Label>Size</Label><p>{fmtBytes(f.size_bytes)}</p></div>
        </div>
        <Label>Content digest</Label>
        <div className="ww-hashrow">
          <HashChip value={f.sha256} label="sha256" head={16} />
        </div>
        <Label>Diff hunk</Label>
        {lines.length > 0 ? (
          <div className="ww-diff-scroll ww-diff-scroll-drawer" tabIndex={0} role="group" aria-label="Diff hunk — scrollable">
            <pre className="ww-diff"><code>{
              lines.map((l, i) => <span key={i} className={`ww-dl ww-dl-${l.kind}`}>{l.text || ' '}</span>)
            }</code></pre>
          </div>
        ) : (
          <p className="ww-drawer-detail">No hunk recorded for this path.</p>
        )}
      </>
    )
  }

  if (state.kind === 'test') {
    const t = state.test
    return (
      <>
        <p className="ww-drawer-type ww-mono">{t.name}</p>
        <div className="ww-drawer-facts">
          <div>
            <Label>State</Label>
            <p className={cx('ww-test-dot')}>
              <Dot tone={t.state === 'pass' ? 'sage' : 'clay'} />
              <span className={t.state === 'pass' ? 'ww-tone-sage' : 'ww-tone-clay'}>{t.state}</span>
            </p>
          </div>
          <div><Label>Duration</Label><p>{fmtDur(t.duration_ms)}</p></div>
          <div><Label>Source</Label><p><SourceBadge source={t.source} /></p></div>
        </div>
        <Label>Evidence tier</Label>
        <p><TierBadge tier={t.tier} /></p>
        {t.tier === null && (
          <p className="ww-drawer-detail">No tier claim: an asserted row is a recorded claim, not a witnessed run.</p>
        )}
        {t.note && <Quote className="ww-drawer-note">{t.note}</Quote>}
      </>
    )
  }

  if (state.kind === 'tool') {
    const t = state.call
    return (
      <>
        <p className="ww-drawer-type">{t.label}</p>
        <div className="ww-drawer-facts">
          <div>
            <Label>Outcome</Label>
            <p><Badge tone={t.outcome === 'deny' ? 'clay' : t.outcome === 'ask' ? 'amber' : 'sage'}>{t.outcome}</Badge></p>
          </div>
          <div><Label>Tier</Label><p><TierBadge tier={t.tier} /></p></div>
          <div><Label>Duration</Label><p>{t.duration_ms != null ? fmtDur(t.duration_ms) : '—'}</p></div>
          <div><Label>Recorded</Label><p>{fmtStamp(t.at)}</p></div>
        </div>
        <Label>Target</Label>
        <Quote className="ww-mono">{t.tool} · {t.argv_or_target}</Quote>
        <p className="ww-drawer-summary">{t.summary}</p>
        {(t.pre_sha256 || t.post_sha256) && (
          <>
            <Label>Pre / post digests</Label>
            <div className="ww-hashrow">
              {t.pre_sha256 && <HashChip value={t.pre_sha256} label="pre" head={12} />}
              {t.post_sha256 && <HashChip value={t.post_sha256} label="post" head={12} />}
            </div>
          </>
        )}
      </>
    )
  }

  const item = state.item
  return (
    <>
      <p className="ww-drawer-type">Item {item.n} of 11</p>
      <p className="ww-drawer-summary">{item.label}</p>
      <Quote className="ww-drawer-report">{item.value}</Quote>
      <div className="ww-drawer-facts">
        <div>
          <Label>Provenance</Label>
          <p><Badge tone={item.provenance === 'signed' ? 'sage' : 'neutral'} outline={item.provenance !== 'signed'}>{item.provenance}</Badge></p>
        </div>
        <div>
          <Label>Present</Label>
          <p className="ww-test-dot"><Dot tone={item.present ? 'sage' : 'clay'} />{item.present ? 'present' : 'absent'}</p>
        </div>
      </div>
      {item.absence_reason && <p className="ww-drawer-detail">{item.absence_reason}</p>}
    </>
  )
}

function Drawer({ state, onClose }: { state: DrawerState; onClose: () => void }) {
  const drawerRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const [closing, setClosing] = useState(false)

  const close = useCallback(() => {
    setClosing(true)
    window.setTimeout(onClose, 180)
  }, [onClose])

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = prevOverflow
      if (prev && document.contains(prev)) prev.focus()
    }
  }, [])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        close()
        return
      }
      if (e.key === 'Tab' && drawerRef.current) {
        const focusables = drawerRef.current.querySelectorAll<HTMLElement>(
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
    return () => document.removeEventListener('keydown', onKey)
  }, [close])

  const titleId = 'ww-drawer-title'
  return (
    <div className={cx('ww-drawer-root', closing && 'is-closing')}>
      <div className="ww-drawer-backdrop" onClick={close} aria-hidden="true" />
      <aside
        ref={drawerRef}
        className="ww-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <header className="ww-drawer-head">
          <div>
            <p className="ww-drawer-kicker">
              {DRAWER_KICKERS[state.kind]} · <span className="ww-mono">{state.runId}</span>
            </p>
            <h2 className="ww-drawer-title" id={titleId}>Inspect</h2>
          </div>
          <button ref={closeRef} type="button" className="ww-btn ww-btn-walnut" onClick={close}>
            Close
          </button>
        </header>
        <div className="ww-drawer-body">
          <DrawerBody state={state} />
        </div>
      </aside>
    </div>
  )
}

// ── Concept root ─────────────────────────────────────────────────────────────

export default function Concept() {
  const [space, setSpace] = useState<SpaceId>('desk')
  const [runId, setRunId] = useState(primaryRun.id)
  const [live, setLive] = useState('')
  const [drawer, setDrawer] = useState<DrawerState | null>(null)
  const [toast, setToast] = useState<{ id: number; text: string } | null>(null)

  // Desk state — the pinboard
  const [pinned, setPinned] = useState<string[]>(() => ATTENTION.map((a) => a.id))
  const [archived, setArchived] = useState<string[]>([])

  // Evidence state
  const [folderOpen, setFolderOpen] = useState(false)

  // Runs state
  const [eventsSort, setEventsSort] = useState<'oldest' | 'newest'>('oldest')

  // Recovery state
  const [unknownDecision, setUnknownDecision] = useState<UnknownChoice | null>(null)
  const [decisionStamp, setDecisionStamp] = useState('')

  // Authority state
  const [endorsements, setEndorsements] = useState<ApprovalRow[]>(() => primaryRun.bundle!.approvals)

  const toastSeq = useRef(0)
  const toastTimer = useRef<number | null>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])

  const copy = useCallback((text: string, label?: string) => {
    const fire = () => {
      const id = ++toastSeq.current
      setToast({ id, text: `Copied ${label ?? 'to clipboard'}` })
      if (toastTimer.current) window.clearTimeout(toastTimer.current)
      toastTimer.current = window.setTimeout(() => {
        setToast((t) => (t && t.id === id ? null : t))
      }, 1900)
    }
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(fire, () => { fallbackCopy(text); fire() })
    } else {
      fallbackCopy(text)
      fire()
    }
  }, [])

  const openDrawer = useCallback((d: DrawerState) => setDrawer(d), [])
  const selectRun = useCallback((id: string, target?: SpaceId) => {
    setRunId(id)
    if (target) setSpace(target)
  }, [])

  const sys: WwSys = useMemo(
    () => ({ runId, announce, openDrawer, copy, selectRun }),
    [runId, announce, openDrawer, copy, selectRun],
  )

  // Pinboard actions
  const unpinNote = useCallback((id: string) => {
    setPinned((p) => p.filter((x) => x !== id))
    setArchived((a) => [...a, id])
    const item = ATTENTION.find((a) => a.id === id)
    announce(`Note unpinned and archived: ${item?.title ?? id}`)
  }, [announce])

  const restoreNote = useCallback((id: string) => {
    setArchived((a) => a.filter((x) => x !== id))
    setPinned((p) => [...p, id])
    const item = ATTENTION.find((a) => a.id === id)
    announce(`Note restored to the pinboard: ${item?.title ?? id}`)
  }, [announce])

  const moveNote = useCallback((id: string, dir: -1 | 1) => {
    setPinned((p) => {
      const i = p.indexOf(id)
      const j = i + dir
      if (i < 0 || j < 0 || j >= p.length) return p
      const next = [...p]
      ;[next[i], next[j]] = [next[j], next[i]]
      return next
    })
    announce(dir === -1 ? 'Note moved up the pinboard' : 'Note moved down the pinboard')
  }, [announce])

  // Recovery actions
  const decideUnknown = useCallback((choice: UnknownChoice) => {
    setUnknownDecision(choice)
    setDecisionStamp(fmtStamp(new Date().toISOString()))
    const label = choice === 'inspect' ? 'Inspect workspace' : choice === 'discard' ? 'Discard workspace' : 'Escalate'
    announce(`Decision recorded (mock): ${label} — run-5b6f30.`)
  }, [announce])

  const reviseUnknown = useCallback(() => {
    setUnknownDecision(null)
    setDecisionStamp('')
    announce('Decision cleared. run-5b6f30 is awaiting a human decision again.')
  }, [announce])

  // Endorsement actions
  const addEndorsement = useCallback((decision: 'approved' | 'changes_requested', note: string) => {
    setEndorsements((list) => [
      ...list,
      {
        approver_asserted: { kind: 'human:reviewer', id: 'you@workstation' },
        decision,
        note,
        recorded_at: new Date().toISOString(),
      },
    ])
    announce(`Endorsement recorded (mock): ${decision === 'approved' ? 'approved' : 'changes requested'} — "${note}"`)
  }, [announce])

  // ── Sliding pill indicator ────────────────────────────────────────────────
  const trackRef = useRef<HTMLDivElement>(null)
  const tabRefs = useRef<Partial<Record<SpaceId, HTMLButtonElement | null>>>({})
  const [ind, setInd] = useState<{ left: number; width: number; ready: boolean }>({ left: 0, width: 0, ready: false })

  useLayoutEffect(() => {
    const el = tabRefs.current[space]
    if (el) setInd({ left: el.offsetLeft, width: el.offsetWidth, ready: true })
  }, [space])

  useEffect(() => {
    const onResize = () => {
      const el = tabRefs.current[space]
      if (el) setInd({ left: el.offsetLeft, width: el.offsetWidth, ready: true })
    }
    window.addEventListener('resize', onResize)
    // Web-font swaps change pill widths after load — re-measure once fonts settle.
    document.fonts?.ready.then(onResize).catch(() => undefined)
    return () => window.removeEventListener('resize', onResize)
  }, [space])

  const onTabKeys = (e: ReactKeyboardEvent) => {
    const ids = SPACES.map((s) => s.id)
    const i = ids.indexOf(space)
    let next: number | null = null
    if (e.key === 'ArrowRight') next = (i + 1) % ids.length
    else if (e.key === 'ArrowLeft') next = (i - 1 + ids.length) % ids.length
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = ids.length - 1
    if (next !== null) {
      e.preventDefault()
      const target = ids[next]
      setSpace(target)
      requestAnimationFrame(() => tabRefs.current[target]?.focus())
    }
  }

  const meta = SPACE_TITLES[space]

  return (
    <div className="ww-root">
      <WwCtx.Provider value={sys}>
        <div className="ww-page">
          <a className="ww-back" href="/design-lab">← Design Lab</a>

          <header className="ww-masthead">
            <div className="ww-mast-row">
              <div>
                <p className="ww-mark">PAA</p>
                <p className="ww-mark-sub">Personal Autonomous Cognitive Operating System Runtime · v{PRODUCT.version}</p>
              </div>
              <p className="ww-tagline">“{PRODUCT.tagline}”</p>
            </div>

            <nav className="ww-spaces" aria-label="Spaces">
              <div
                ref={trackRef}
                className={cx('ww-spaces-track', ind.ready && 'is-ready')}
                role="tablist"
                aria-label="Workspace spaces"
                onKeyDown={onTabKeys}
              >
                <span
                  className="ww-spaces-ind" aria-hidden="true"
                  style={{
                    transform: `translateX(${ind.left}px)`,
                    width: ind.width,
                    opacity: ind.ready ? 1 : 0,
                  }}
                />
                {SPACES.map((s) => {
                  const active = space === s.id
                  return (
                    <button
                      key={s.id}
                      ref={(el) => { tabRefs.current[s.id] = el }}
                      type="button"
                      role="tab"
                      id={`ww-tab-${s.id}`}
                      aria-selected={active}
                      aria-controls="ww-panel"
                      tabIndex={active ? 0 : -1}
                      className={cx('ww-space-pill', active && 'is-active')}
                      onClick={() => setSpace(s.id)}
                    >
                      {s.label}
                    </button>
                  )
                })}
              </div>
            </nav>
          </header>

          <main id="ww-panel" role="tabpanel" aria-labelledby={`ww-tab-${space}`} tabIndex={-1} className="ww-main">
            <div className="ww-space-head">
              <h1 className="ww-space-title">{meta.title}</h1>
              <p className="ww-space-blurb">{meta.blurb}</p>
            </div>

            {space === 'desk' && (
              <DeskSpace
                pinned={pinned} archived={archived}
                onUnpin={unpinNote} onRestore={restoreNote} onMove={moveNote}
              />
            )}
            {space === 'runs' && <RunsSpace eventsSort={eventsSort} onSort={setEventsSort} />}
            {space === 'evidence' && (
              <EvidenceSpace folderOpen={folderOpen} onFolderToggle={setFolderOpen} />
            )}
            {space === 'recovery' && (
              <RecoverySpace
                unknownDecision={unknownDecision}
                decisionStamp={decisionStamp}
                onDecide={decideUnknown}
                onRevise={reviseUnknown}
              />
            )}
            {space === 'authority' && (
              <AuthoritySpace endorsements={endorsements} onAddEndorsement={addEndorsement} />
            )}
          </main>

          <footer className="ww-foot">
            <p>Design concept 10 · Warm Workspace — mock data, no runtime connected</p>
            <p className="ww-foot-soft">{DESIGN_LAB.note}</p>
          </footer>
        </div>

        {/* Gentle copy toast */}
        <div className="ww-toast-wrap" aria-live="polite">
          {toast && <div key={toast.id} className="ww-toast" role="status">{toast.text}</div>}
        </div>

        {/* Polite announcements for decisions / filters / verification */}
        <p className="ww-sr" aria-live="polite">{live}</p>

        {drawer && <Drawer state={drawer} onClose={() => setDrawer(null)} />}
      </WwCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature warm desk for the gallery ─────────────────────
// Pure CSS artwork, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="ww-tile" aria-hidden="true">
      <div className="ww-tile-lamp" />
      <div className="ww-tile-mark">PAA</div>

      {/* Pinned note under washi tape */}
      <div className="ww-tile-note">
        <span className="ww-tile-tape" />
        <span className="ww-tl-line" />
        <span className="ww-tl-line ww-tl-line-2" />
        <span className="ww-tl-line ww-tl-line-3" />
        <span className="ww-tile-pindot" />
      </div>

      {/* Folder with a tab */}
      <div className="ww-tile-folder">
        <span className="ww-tile-tab" />
        <span className="ww-tl-line" />
        <span className="ww-tl-line ww-tl-line-2" />
        <div className="ww-tile-meter"><span className="ww-tile-meter-fill" /></div>
      </div>

      {/* Ledger card with a sage meter */}
      <div className="ww-tile-card">
        <span className="ww-tl-line" />
        <span className="ww-tl-line ww-tl-line-2" />
        <div className="ww-tile-meter ww-tile-meter-sage"><span className="ww-tile-meter-fill" /></div>
        <div className="ww-tile-dots">
          <span className="ww-tile-dot on" />
          <span className="ww-tile-dot on" />
          <span className="ww-tile-dot" />
        </div>
      </div>

      {/* Stitched paper timeline */}
      <div className="ww-tile-strip">
        <span className="ww-tile-stitch" />
        <span className="ww-tile-tdot on" />
        <span className="ww-tile-tdot" />
        <span className="ww-tile-tdot" />
        <span className="ww-tile-tdot" />
        <span className="ww-tile-tdot term" />
      </div>
    </div>
  )
}

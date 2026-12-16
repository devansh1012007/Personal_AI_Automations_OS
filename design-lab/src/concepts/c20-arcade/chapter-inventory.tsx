// ─────────────────────────────────────────────────────────────────────────────
// Concept 20 · Area 3 — INVENTORY (evidence)
// The attested bundle as an inventory grid. Rarity frames ARE evidence tiers:
// gold = Observed (T1), green = Mediated (T2), grey = Asserted — never
// decoration. Keyboard cursor (arrows + Enter) with the pixel hand; item
// detail opens in a dialogue box (Esc closes). Missing slots keep their names.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react'
import { RUNS, getRun } from '../../data/scenario'
import type { ChangedFile, Run } from '../../data/types'
import {
  CursorHand,
  HashChip,
  PixelItem,
  PixelStar,
  Scroll,
  StatePlate,
  TierTag,
  fmtBytes,
  fmtClock,
  fmtDur,
  fmtTime,
  levelOf,
  questStateOf,
  usePc,
  type ItemIcon,
} from './ui'

type ItemKind =
  | 'mandate' | 'diff' | 'commands' | 'tests' | 'approvals'
  | 'evidence' | 'verify' | 'signet' | 'gap'

interface InvItem {
  id: string
  kind: ItemKind
  name: string
  icon: ItemIcon
  frame: 'T1' | 'T2' | 'asserted' | 'gap'
  caption: string
}

const FRAME_TIER_WORD: Record<InvItem['frame'], string> = {
  T1: 'Observed (T1)',
  T2: 'Mediated (T2)',
  asserted: 'Asserted',
  gap: 'no tier claim',
}

const SECTION_NAMES: { name: string; kind: ItemKind; icon: ItemIcon; frame: InvItem['frame'] }[] = [
  { name: 'MANDATE SCROLL', kind: 'mandate', icon: 'scroll', frame: 'asserted' },
  { name: 'CHANGE SCROLL', kind: 'diff', icon: 'deck', frame: 'T1' },
  { name: 'COMMAND DECK', kind: 'commands', icon: 'deck', frame: 'T2' },
  { name: 'BATTLE RESULTS', kind: 'tests', icon: 'deck', frame: 'T2' },
  { name: 'APPROVAL CREST', kind: 'approvals', icon: 'crest', frame: 'asserted' },
  { name: 'EVIDENCE CHEST', kind: 'evidence', icon: 'chest', frame: 'T1' },
]

function buildItems(run: Run): InvItem[] {
  const bundle = run.bundle
  if (!bundle) {
    // No loot: the would-be sections stay NAMED, never blanked.
    return SECTION_NAMES.map((s) => ({
      id: `gap-${s.kind}`,
      kind: 'gap' as const,
      name: s.name,
      icon: 'gap' as ItemIcon,
      frame: 'gap' as const,
      caption: 'not dropped — this quest ended without an evidence bundle',
    }))
  }
  const sec = (n: string) => bundle.sections.find((s) => s.name === n)
  const items: InvItem[] = SECTION_NAMES.map((s) => {
    const data = sec(s.kind === 'diff' ? 'diff' : s.kind)
    const cap = data ? data.summary : ''
    return {
      id: s.kind,
      kind: s.kind,
      name: s.name,
      icon: s.icon,
      frame: s.frame,
      caption: cap,
    }
  })
  items.push({
    id: 'verify',
    kind: 'verify',
    name: 'CLEAR SCREEN',
    icon: 'screen',
    frame: bundle.verification.state === 'VERIFIED' ? 'T1' : 'asserted',
    caption: `${bundle.verification.state} · exit ${bundle.verification.exit_code} · ${bundle.verification.checks.filter((c) => c.ok).length}/${bundle.verification.checks.length} checks`,
  })
  items.push({
    id: 'signet',
    kind: 'signet',
    name: 'SIGNET',
    icon: 'signet',
    frame: 'asserted',
    caption: 'Ed25519 — self-asserted (no pin)',
  })
  return items
}

function gapItemsFor(run: Run): InvItem[] {
  if (run.id !== 'run-e8d92b' || !run.bundle) return []
  return [
    { id: 'gap-build', kind: 'gap' as const, name: 'BUILD/ SUBTREE', icon: 'gap' as ItemIcon, frame: 'gap' as const, caption: 'unobserved — permission denied during the walk' },
    { id: 'gap-test', kind: 'gap' as const, name: 'TEST ROW', icon: 'gap' as ItemIcon, frame: 'gap' as const, caption: 'asserted, not witnessed by an observe bundle' },
    { id: 'gap-transcript', kind: 'gap' as const, name: 'TRANSCRIPT', icon: 'gap' as ItemIcon, frame: 'gap' as const, caption: 'truncated at 4 KiB' },
  ]
}

// ── Diff classification (add/del/hunk/meta tinting) ────────────────────────

type DiffKind = 'meta' | 'hunk' | 'add' | 'del' | 'ctx'

function classifyDiffLine(ln: string): DiffKind {
  if (ln.startsWith('diff --git') || ln.startsWith('index ') || ln.startsWith('--- ') || ln.startsWith('+++ ')) return 'meta'
  if (ln.startsWith('@@')) return 'hunk'
  if (ln.startsWith('+')) return 'add'
  if (ln.startsWith('-')) return 'del'
  return 'ctx'
}

function DiffScroll({ diff, label }: { diff: string; label: string }) {
  if (!diff) return <p className="pc-data pc-faint-t">No diff recorded.</p>
  return (
    <Scroll label={`Unified diff — ${label}`} className="pc-scrollbox">
      <pre style={{ margin: 0 }}>
        {diff.split('\n').map((ln, i) => {
          const kind = classifyDiffLine(ln)
          return (
            <span key={i} className={`pc-dl-line pc-dl-line--${kind}`}>
              {ln === '' ? '\u00A0' : ln}
            </span>
          )
        })}
      </pre>
    </Scroll>
  )
}

function FileStack({ files }: { files: ChangedFile[] }) {
  if (files.length === 0) return <p className="pc-data pc-faint-t">No files changed.</p>
  return (
    <ul className="pc-mat">
      {files.map((f) => (
        <li key={f.path} className="pc-mat-item">
          <p className="pc-mat-path">{f.path}</p>
          {f.status === 'created' && <span className="pc-mat-count pc-mat-count--new">NEW</span>}
          <span className="pc-mat-count pc-mat-count--add">+{f.additions}</span>
          <span className="pc-mat-count pc-mat-count--del">−{f.deletions}</span>
          <HashChip hash={f.sha256} label={`${f.path} content digest`} />
          <span className="pc-data pc-faint-t">{fmtBytes(f.size_bytes)}</span>
        </li>
      ))}
    </ul>
  )
}

// ── Item detail renderer ────────────────────────────────────────────────────

function DetailBody({ run, item }: { run: Run; item: InvItem }): ReactNode {
  const bundle = run.bundle
  if (!bundle) return null
  const t = (ms: number) => fmtDur(ms)

  switch (item.kind) {
    case 'mandate':
      return (
        <>
          <p className="pc-body pc-dim-t">
            Mandate {run.mandate.id} — basis {run.mandate.basis}; identity assurance{' '}
            {run.mandate.identity_assurance} (identity is asserted, not proven).
          </p>
          <ul className="pc-tests">
            <li className="pc-test">
              <p className="pc-test-name">requester — {run.mandate.requester_asserted.id}</p>
              <TierTag kind="asserted" text={run.mandate.requester_asserted.kind} />
            </li>
            <li className="pc-test">
              <p className="pc-test-name">policy — {run.mandate.policy.label}</p>
              <HashChip hash={run.mandate.policy.sha256} label="policy profile sha256" />
            </li>
            <li className="pc-test">
              <p className="pc-test-name">
                scope — {run.mandate.scope.workspace} · {run.mandate.scope.permission_mode}
              </p>
            </li>
          </ul>
        </>
      )
    case 'diff':
      return (
        <>
          <p className="pc-body pc-dim-t">
            {run.workspace.files.length} changed files · git head {run.workspace.git.head_before.slice(0, 8)}{' '}
            · worktree {run.workspace.git.dirty ? 'dirty' : 'clean'} · {run.workspace.git.commits} commits.
          </p>
          <h3 className="pc-h3">MATERIAL STACKS</h3>
          <FileStack files={run.workspace.files} />
          <h3 className="pc-h3">THE SCROLL</h3>
          <DiffScroll diff={run.workspace.diff} label={run.id} />
        </>
      )
    case 'commands': {
      const sec = bundle.sections.find((s) => s.name === 'commands')
      return (
        <>
          <p className="pc-body pc-dim-t">{sec?.summary}</p>
          <ul className="pc-tests">
            {bundle.commands.map((c, i) => (
              <li key={i} className="pc-test">
                <p className="pc-test-name">{c.command}</p>
                {c.source === 'observed' ? <TierTag kind="T2" /> : <TierTag kind="asserted" />}
                <span className="pc-data pc-faint-t">exit {c.exit_code} · {c.state}</span>
                <HashChip hash={c.evidence_sha256} label={`${c.command} evidence digest`} />
              </li>
            ))}
          </ul>
        </>
      )
    }
    case 'tests': {
      const sec = bundle.sections.find((s) => s.name === 'tests')
      return (
        <>
          <p className="pc-body pc-dim-t">{sec?.summary}</p>
          <ul className="pc-tests">
            {run.tests.map((ts, i) => (
              <li key={i} className={`pc-test${ts.state === 'fail' ? ' pc-test--fail' : ''}`}>
                <p className="pc-test-name">{ts.name}</p>
                {ts.tier === 'T2' ? (
                  <TierTag kind="T2" />
                ) : ts.tier === 'T1' ? (
                  <TierTag kind="T1" />
                ) : (
                  <TierTag kind="asserted" />
                )}
                <span
                  className="pc-plate"
                  style={{
                    background: ts.state === 'pass' ? 'var(--pc-green)' : 'var(--pc-red)',
                    color: ts.state === 'pass' ? 'var(--pc-navy)' : 'var(--pc-paper)',
                    borderColor: 'transparent',
                  }}
                >
                  {ts.state === 'pass' ? 'PASS' : 'FAIL'}
                </span>
                <span className="pc-data pc-faint-t">{t(ts.duration_ms)}</span>
              </li>
            ))}
          </ul>
          {run.tests.some((ts) => ts.note) && (
            <div>
              {run.tests
                .filter((ts) => ts.note)
                .map((ts, i) => (
                  <p key={i} className="pc-data pc-faint-t">
                    {ts.name}: {ts.note}
                  </p>
                ))}
            </div>
          )}
        </>
      )
    }
    case 'approvals':
      return (
        <>
          {bundle.approvals.length === 0 ? (
            <p className="pc-data pc-dim-t">No approvals recorded in this bundle.</p>
          ) : (
            <ul className="pc-tests">
              {bundle.approvals.map((a, i) => (
                <li key={i} className="pc-test">
                  <p className="pc-test-name">
                    {a.approver_asserted.kind} — {a.approver_asserted.id}
                  </p>
                  <TierTag kind="asserted" />
                  <span className="pc-plate pc-plate--cleared">{a.decision}</span>
                  <span className="pc-data pc-faint-t">{fmtTime(a.recorded_at)}</span>
                </li>
              ))}
              {bundle.approvals.map((a, i) => (
                <li key={`n${i}`} className="pc-test">
                  <p className="pc-data pc-dim-t">{a.note}</p>
                </li>
              ))}
            </ul>
          )}
        </>
      )
    case 'evidence': {
      const sec = bundle.sections.find((s) => s.name === 'evidence')
      return (
        <>
          <p className="pc-body pc-dim-t">{sec?.summary}</p>
          <ul className="pc-tests">
            <li className="pc-test">
              <p className="pc-test-name">bundle {bundle.bundle_id}</p>
              <span className="pc-data pc-faint-t">{bundle.schema}</span>
            </li>
            <li className="pc-test">
              <p className="pc-test-name">chain root</p>
              <HashChip hash={bundle.chain_root} label="bundle chain root" />
            </li>
            <li className="pc-test">
              <p className="pc-test-name">location</p>
              <span className="pc-data pc-faint-t">{bundle.location}</span>
            </li>
            <li className="pc-test">
              <p className="pc-test-name">observed / asserted tests</p>
              <TierTag kind="T2" text={`${bundle.observed_tests} observed`} />
              <TierTag kind="asserted" text={`${bundle.asserted_tests} asserted`} />
            </li>
            <li className="pc-test">
              <p className="pc-test-name">sealed at</p>
              <span className="pc-data pc-faint-t">{fmtTime(bundle.created_at)}</span>
            </li>
          </ul>
        </>
      )
    }
    case 'verify':
      return (
        <>
          <p className="pc-body pc-dim-t">
            Offline verifier, {fmtTime(bundle.verification.verified_at)} — exit code{' '}
            {bundle.verification.exit_code}.
          </p>
          <ul className="pc-clear">
            {bundle.verification.checks.map((c) => (
              <li key={c.name} className={`pc-check pc-check--${c.ok ? 'ok' : 'bad'}`}>
                <span style={{ color: c.ok ? 'var(--pc-green)' : 'var(--pc-red)', display: 'inline-flex', flex: 'none' }}>
                  <PixelStarIcon ok={c.ok} />
                </span>
                <div style={{ minWidth: 0 }}>
                  <p className="pc-check-name">
                    {c.name} {c.ok ? '— OK' : '— NOT OK'}
                  </p>
                  <p className="pc-check-detail">{c.detail}</p>
                </div>
              </li>
            ))}
          </ul>
          <p className="pc-plate pc-plate--incomplete" style={{ alignSelf: 'flex-start' }}>
            SIGNED: {bundle.signature.algorithm} — self-asserted (no pin)
          </p>
        </>
      )
    case 'signet':
      return (
        <>
          <p className="pc-body pc-dim-t">
            SIGNED: {bundle.signature.algorithm} — self-asserted (no pin). Key{' '}
            {bundle.signature.key_id}, signed over {bundle.signature.signed_over}.
          </p>
          <blockquote className="pc-quote pc-quote--gold">
            {bundle.signature.key_trust}
          </blockquote>
          <p className="pc-data pc-faint-t">
            A signature proves integrity, never identity — without a pin the key is
            self-asserted, never "trusted".
          </p>
        </>
      )
    default:
      return null
  }
}

function PixelStarIcon({ ok }: { ok: boolean }) {
  return <PixelStar ok={ok} size={14} />
}

// ── Item detail dialogue (focus moves in, Esc closes, focus returns) ────────

function ItemDialog({
  run,
  item,
  onClose,
}: {
  run: Run
  item: InvItem
  onClose: () => void
}) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const lastFocus = useRef<Element | null>(null)
  const bundle = run.bundle

  useEffect(() => {
    lastFocus.current = document.activeElement
    const t = window.setTimeout(() => dialogRef.current?.focus(), 0)
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose()
        return
      }
      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'button, [href], input, [tabindex]:not([tabindex="-1"])',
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
  }, [onClose])

  return (
    <div className="pc-overlay" role="presentation" onClick={onClose}>
      <div
        ref={dialogRef}
        className="pc-dialog pc-invdetail"
        role="dialog"
        aria-modal="true"
        aria-label={`${item.name} — item detail`}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="pc-panel-head">
          <p className="pc-dialog-title">{item.name}</p>
          <span className={`pc-tier ${item.frame === 'T2' ? '' : item.frame === 'T1' ? 'pc-tier--t1' : 'pc-tier--asserted'}`}>
            {FRAME_TIER_WORD[item.frame]}
          </span>
        </div>
        <p className="pc-data pc-faint-t">{item.caption}</p>
        <DetailBody run={run} item={item} />
        <div className="pc-dialog-actions">
          <button type="button" className="pc-btn" onClick={onClose}>
            CLOSE [ESC]
          </button>
        </div>
        <p className="pc-dialog-note">
          {bundle ? `From ${bundle.bundle_id} — mock data, no runtime connected.` : 'Mock data, no runtime connected.'}
        </p>
      </div>
    </div>
  )
}

// ── Chapter ─────────────────────────────────────────────────────────────────

export function InventoryChapter({
  runId,
  onSelectRun,
}: {
  runId: string
  onSelectRun: (id: string) => void
}) {
  const { announce } = usePc()
  const run = getRun(runId) ?? RUNS[0]
  const items = [...buildItems(run), ...gapItemsFor(run)]
  const [cursor, setCursor] = useState(0)
  const [openId, setOpenId] = useState<string | null>(null)
  const slotRefs = useRef<(HTMLDivElement | null)[]>([])

  // Reset the cursor when the level (run) changes.
  useEffect(() => {
    setCursor(0)
    setOpenId(null)
  }, [run.id])

  const openIdx = items.findIndex((i) => i.id === openId)

  const moveCursor = (next: number) => {
    const clamped = Math.max(0, Math.min(items.length - 1, next))
    setCursor(clamped)
    slotRefs.current[clamped]?.focus()
    announce(`${items[clamped].name} — ${FRAME_TIER_WORD[items[clamped].frame]}`)
  }

  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    switch (e.key) {
      case 'ArrowRight':
      case 'ArrowDown':
        e.preventDefault()
        moveCursor(cursor + 1)
        break
      case 'ArrowLeft':
      case 'ArrowUp':
        e.preventDefault()
        moveCursor(cursor - 1)
        break
      case 'Home':
        e.preventDefault()
        moveCursor(0)
        break
      case 'End':
        e.preventDefault()
        moveCursor(items.length - 1)
        break
      case 'Enter':
      case ' ':
        if (items[cursor].frame !== 'gap') {
          e.preventDefault()
          setOpenId(items[cursor].id)
        }
        break
      default:
        break
    }
  }

  const open = openIdx >= 0 ? items[openIdx] : null
  const state = questStateOf(run)

  return (
    <section className="pc-chapter" aria-label="Inventory — evidence bundle">
      <header className="pc-chapterhead">
        <p className="pc-kicker">
          <b>AREA 03</b> · EVIDENCE — THE BUNDLE AS LOOT
        </p>
        <h1 className="pc-h1">INVENTORY</h1>
      </header>

      <div className="pc-searchrow" role="group" aria-label="Level select — choose a run">
        {RUNS.map((r) => (
          <button
            key={r.id}
            type="button"
            className="pc-chip"
            aria-pressed={r.id === run.id}
            onClick={() => onSelectRun(r.id)}
            title={`${r.id} — ${r.label}`}
          >
            {levelOf(r.id)} {r.id}
          </button>
        ))}
      </div>

      <div className="pc-legend" aria-label="Rarity legend — frames show evidence tier, never decoration">
        <span className="pc-legend-item">
          <span className="pc-swatch pc-swatch--gold" aria-hidden="true" />
          Observed (T1) = gold frame
        </span>
        <span className="pc-legend-item">
          <span className="pc-swatch pc-swatch--green" aria-hidden="true" />
          Mediated (T2) = green frame
        </span>
        <span className="pc-legend-item">
          <span className="pc-swatch pc-swatch--grey" aria-hidden="true" />
          Asserted = grey frame
        </span>
        <span className="pc-legend-item pc-faint-t">frames show evidence tier, never decoration</span>
      </div>

      {!run.bundle && (
        <div className="pc-dlg">
          <p className="pc-dlg-title">▸ NO LOOT DROPPED</p>
          <p className="pc-body pc-dim-t">
            {run.id} ended {run.status} before an evidence bundle was sealed. The slots
            below keep their names — a missing item is named, never blanked.
          </p>
          <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
            {run.summary}
          </p>
        </div>
      )}

      <div
        className="pc-invgrid"
        role="listbox"
        aria-label={`Inventory — ${run.id} bundle sections`}
        onKeyDown={onKeyDown}
      >
        {items.map((item, i) => {
          const isGap = item.frame === 'gap'
          const selected = i === cursor
          return (
            <div
              key={item.id}
              ref={(el) => {
                slotRefs.current[i] = el
              }}
              role="option"
              aria-selected={selected}
              aria-disabled={isGap || undefined}
              tabIndex={selected ? 0 : -1}
              className={`pc-slot pc-slot--${isGap ? 'gap' : item.frame === 'T1' ? 't1' : item.frame === 'T2' ? 't2' : 'asserted'}`}
              onClick={() => {
                setCursor(i)
                if (!isGap) setOpenId(item.id)
              }}
              onFocus={() => setCursor(i)}
            >
              <span className="pc-slot-hand" aria-hidden="true">
                <CursorHand size={12} />
              </span>
              <span className="pc-slot-icon" aria-hidden="true">
                <PixelItem icon={item.icon} size={26} />
              </span>
              <p className="pc-slot-name">{item.name}</p>
              <p className="pc-slot-cap">{FRAME_TIER_WORD[item.frame]}</p>
              <p className="pc-slot-cap pc-faint-t">{item.caption}</p>
            </div>
          )
        })}
      </div>

      <p className="pc-data pc-faint-t">
        ARROWS move the cursor hand · ENTER inspects the selected item · ESC closes
        the detail box. {items.length} slots on screen.
      </p>

      {run.bundle && (
        <div className="pc-panel">
          <div className="pc-panel-head">
            <h2 className="pc-h2">CLEAR SCREEN</h2>
            <StatePlate state={state === 'cleared' ? 'cleared' : 'incomplete'} />
          </div>
          <ul className="pc-clear">
            {run.bundle.verification.checks.map((c) => (
              <li key={c.name} className={`pc-check pc-check--${c.ok ? 'ok' : 'bad'}`}>
                <span style={{ color: c.ok ? 'var(--pc-green)' : 'var(--pc-red)', display: 'inline-flex', flex: 'none' }}>
                  <PixelStarIcon ok={c.ok} />
                </span>
                <div style={{ minWidth: 0 }}>
                  <p className="pc-check-name">
                    {c.name} {c.ok ? '— OK' : '— NOT OK'}
                  </p>
                  <p className="pc-check-detail">{c.detail}</p>
                </div>
              </li>
            ))}
          </ul>
          <p className="pc-plate pc-plate--incomplete" style={{ marginTop: 8 }}>
            SIGNED: {run.bundle.signature.algorithm} — self-asserted (no pin)
          </p>
          <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
            Verified at {fmtTime(run.bundle.verification.verified_at)} · exit{' '}
            {run.bundle.verification.exit_code} · bundle {run.bundle.bundle_id} sealed{' '}
            {fmtClock(run.bundle.created_at)}.
          </p>
        </div>
      )}

      {!run.bundle && run.workspace.diff && (
        <div className="pc-panel">
          <div className="pc-panel-head">
            <h2 className="pc-h2">UNATTESTED SCROLL</h2>
            <p className="pc-kicker">NO BUNDLE COVERS IT</p>
          </div>
          <p className="pc-data pc-dim-t">
            A workspace delta exists for {run.id}, but no evidence bundle attests it —
            shown for the record, not as proof.
          </p>
          <DiffScroll diff={run.workspace.diff} label={`${run.id} unattested delta`} />
        </div>
      )}

      {open && run.bundle && (
        <ItemDialog run={run} item={open} onClose={() => setOpenId(null)} />
      )}
    </section>
  )
}

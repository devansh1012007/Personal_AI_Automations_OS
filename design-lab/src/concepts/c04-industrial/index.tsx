// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 04 — INDUSTRIAL CONTROL ROOM (Bauer & Schaltwerk)
//
// SCADA discipline applied to agent authority. Graphite panels, annunciator
// tiles, guarded switches — states you cannot miss. Authority is machinery:
// grants are physical, denials trip alarms, human gates have covers.
//
// Everything renders from the shared seeded mock scenario. No runtime is
// connected; every derived estimate is marked MOCK in the interface.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react'
import '@fontsource/barlow/400.css'
import '@fontsource/barlow/600.css'
import '@fontsource/barlow-condensed/500.css'
import '@fontsource/barlow-condensed/600.css'
import '@fontsource/jetbrains-mono/400.css'
import '@fontsource/jetbrains-mono/500.css'
import './tokens.css'
import './styles.css'

import { PRODUCT, RUNS, primaryRun } from '../../data/scenario'
import type { RunScenarioStatus } from '../../data/types'
import { fmtStamp, terminalPhase, type BayId, type DecisionEntry, type MockApproval } from './derive'
import { Tile } from './parts'
import { AuthorityBay, EvidenceBay, ExecutionBay, OverviewBay, RecoveryBay } from './bays'

const BAYS: { id: BayId; label: string }[] = [
  { id: 'OVERVIEW', label: 'OVERVIEW' },
  { id: 'EXECUTION', label: 'EXECUTION' },
  { id: 'EVIDENCE', label: 'EVIDENCE' },
  { id: 'RECOVERY', label: 'RECOVERY' },
  { id: 'AUTHORITY', label: 'AUTHORITY' },
]

const mockStamp = (): string => {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}Z`
}

export default function Concept() {
  const [bay, setBay] = useState<BayId>('OVERVIEW')
  const [selectedRunId, setSelectedRunId] = useState(primaryRun.id)
  const [statusMask, setStatusMask] = useState<Record<RunScenarioStatus, boolean>>({
    committed: true, blocked: true, recovered: true, incomplete: true, unknown: true,
  })
  const [decisions, setDecisions] = useState<DecisionEntry[]>([])
  const [decided, setDecided] = useState<string[]>([])
  const [approvals, setApprovals] = useState<MockApproval[]>([])

  const run = RUNS.find((r) => r.id === selectedRunId) ?? primaryRun
  const visibleRuns = RUNS.filter((r) => statusMask[r.status])

  // If the engaged lineage is masked off, engage the first visible one.
  useEffect(() => {
    if (visibleRuns.length > 0 && !visibleRuns.some((r) => r.id === selectedRunId)) {
      setSelectedRunId(visibleRuns[0].id)
    }
  }, [statusMask, selectedRunId]) // eslint-disable-line react-hooks/exhaustive-deps

  const openRun = (runId: string, targetBay: BayId) => {
    setSelectedRunId(runId)
    setBay(targetBay)
  }

  const onDecide = (actionId: string, label: string) => {
    const at = mockStamp()
    setDecisions((d) => [
      ...d,
      { at, text: `DECISION RECORDED: ${label} · OPERATOR ${primaryRun.mandate.requester_asserted.id} (Asserted) · [MOCK]` },
    ])
    setDecided((a) => (a.includes(actionId) ? a : [...a, actionId]))
  }

  const onApprove = (decision: 'approved' | 'changes_requested', note: string) => {
    setApprovals((a) => [...a, { decision, note, at: mockStamp() }])
  }

  const onTabsKey = (e: ReactKeyboardEvent) => {
    const ids = BAYS.map((b) => b.id)
    const i = ids.indexOf(bay)
    let n: number | null = null
    if (e.key === 'ArrowRight') n = (i + 1) % ids.length
    else if (e.key === 'ArrowLeft') n = (i - 1 + ids.length) % ids.length
    else if (e.key === 'Home') n = 0
    else if (e.key === 'End') n = ids.length - 1
    if (n == null) return
    e.preventDefault()
    const id = ids[n]
    setBay(id)
    requestAnimationFrame(() => {
      document.getElementById(`in-tab-${id}`)?.focus()
    })
  }

  const term = terminalPhase(run)

  return (
    <div className="in-root">
      <div className="in-page">
        <header className="in-topbar">
          <a className="in-back" href="/design-lab">← Design Lab</a>
          <div className="in-brandplate">
            <div className="in-brand">
              <span className="in-brand__name">PAA · AGENT EVIDENCE RUNTIME</span>
              <span className="in-brand__sub">
                CONTROL CONSOLE — BAUER &amp; SCHALTWERK · V{PRODUCT.version} · {PRODUCT.tagline.toUpperCase()}
              </span>
            </div>
          </div>
          <div className="in-topwarn">
            <Tile small label="MOCK DATA" tone="amber" />
            <Tile small label="NO RUNTIME" tone="white" />
          </div>
        </header>

        <nav className="in-mtabs-wrap" aria-label="Control room bays">
          <div className="in-mtabs" role="tablist" aria-label="Machine tab strip" onKeyDown={onTabsKey}>
            {BAYS.map((b) => (
              <button
                key={b.id}
                id={`in-tab-${b.id}`}
                type="button"
                role="tab"
                aria-selected={bay === b.id}
                aria-controls={`in-bay-${b.id}`}
                tabIndex={bay === b.id ? 0 : -1}
                className="in-mtab"
                data-on={bay === b.id || undefined}
                onClick={() => setBay(b.id)}
              >
                <span className="in-mtab__lamp" aria-hidden="true" />
                {b.label}
              </button>
            ))}
          </div>
        </nav>

        <div className="in-runline">
          <span className="in-runline__k">SELECTED LINEAGE</span>
          <span className="in-runline__id">{run.id}</span>
          <span className="in-runline__sep">·</span>
          <span>{run.label}</span>
          <span className="in-runline__sep">·</span>
          <span>{run.events.length} EVENTS</span>
          <span className="in-runline__sep">·</span>
          <span>MANDATE {run.mandate.id} · {run.mandate.basis.toUpperCase()}</span>
          <span className="in-runline__sep">·</span>
          <span>STARTED {fmtStamp(run.started_at)}</span>
          <span className="in-runline__spacer" />
          <Tile small label={term.phase} tone={term.tone} sub="TERMINAL" />
        </div>

        <section className="in-stage" role="tabpanel" id={`in-bay-${bay}`} aria-labelledby={`in-tab-${bay}`}>
          {bay === 'OVERVIEW' && (
            <OverviewBay
              runs={RUNS}
              selectedId={selectedRunId}
              onSelect={setSelectedRunId}
              onOpen={openRun}
              statusMask={statusMask}
              onMask={(s, v) => setStatusMask((m) => ({ ...m, [s]: v }))}
            />
          )}
          {bay === 'EXECUTION' && <ExecutionBay run={run} />}
          {bay === 'EVIDENCE' && <EvidenceBay run={run} />}
          {bay === 'RECOVERY' && (
            <RecoveryBay runs={RUNS} decisions={decisions} decided={decided} onDecide={onDecide} />
          )}
          {bay === 'AUTHORITY' && (
            <AuthorityBay runs={RUNS} approvals={approvals} onApprove={onApprove} />
          )}
        </section>

        <footer className="in-footer">
          <span className="in-footer__main">DESIGN CONCEPT 04 · INDUSTRIAL CONTROL ROOM — MOCK DATA · NO RUNTIME CONNECTED</span>
          <span className="in-footer__right">SCADA DISCIPLINE FOR AGENT AUTHORITY · BAUER &amp; SCHALTWERK</span>
        </footer>
      </div>
    </div>
  )
}

// ═════════════════════════════════════════════════════════════════════════════
// PreviewTile — non-interactive 16:10 artwork: a miniature control room.
// Graphite field, two rows of annunciator tiles, a small dial, nameplate, screws.
// ═════════════════════════════════════════════════════════════════════════════

function PreviewTileGauge() {
  const ticks: ReactNode[] = []
  for (let i = 0; i <= 4; i++) {
    const phi = Math.PI - (i / 4) * Math.PI
    const dx = Math.cos(phi)
    const dy = -Math.sin(phi)
    ticks.push(
      <line
        key={i}
        x1={60 + 36 * dx} y1={66 + 36 * dy}
        x2={60 + 42 * dx} y2={66 + 42 * dy}
      />,
    )
  }
  return (
    <svg className="in-tileart__dial" viewBox="0 0 120 76" aria-hidden="true">
      <path className="in-tileart__arc" d="M 18 66 A 42 42 0 0 1 102 66" />
      {ticks}
      <g className="in-tileart__needle" transform="rotate(-29 60 66)">
        <line x1="60" y1="66" x2="60" y2="30" />
      </g>
      <circle className="in-tileart__hub" cx="60" cy="66" r="4" />
    </svg>
  )
}

export function PreviewTile() {
  return (
    <div className="in-root in-tileart" role="img" aria-label="Industrial Control Room — graphite annunciator wall, analog gauge and engraved nameplates">
      <div className="in-tileart__nameplate">
        <span>PAA · EVIDENCE CONTROL</span>
        <span>CONCEPT 04</span>
      </div>
      <div className="in-tileart__main">
        <div className="in-tileart__wall">
          <div className="in-tileart__row">
            <span className="in-tileart__ann" data-tone="lime" style={{ flexGrow: 1.15 }}>COMMITTED</span>
            <span className="in-tileart__ann" data-tone="lime">VERIFIED</span>
            <span className="in-tileart__ann" data-tone="off">ATTESTED</span>
          </div>
          <div className="in-tileart__row">
            <span className="in-tileart__ann" data-tone="amber" style={{ flexGrow: 1.5 }}>INCOMPLETE</span>
            <span className="in-tileart__ann" data-tone="red">DENIED</span>
            <span className="in-tileart__ann" data-tone="off">UNKNOWN</span>
          </div>
        </div>
        <div className="in-tileart__gauge">
          <PreviewTileGauge />
          <span className="in-tileart__read">61.4K / 180K TOK · MOCK</span>
        </div>
      </div>
      <div className="in-tileart__foot">
        <span className="in-tileart__led" data-tone="lime" />
        <span className="in-tileart__led" data-tone="amber" />
        <span className="in-tileart__led" data-tone="off" />
        <span className="in-tileart__footlab">RUN 7F3A2C · M-0421 · SELF-ASSERTED (NO PIN)</span>
      </div>
    </div>
  )
}

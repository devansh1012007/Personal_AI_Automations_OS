// ─────────────────────────────────────────────────────────────────────────────
// c04-industrial — physical control-room primitives
// Panels, nameplates, annunciator tiles, LEDs, gauges, switches, breakers.
// Plain CSS + SVG only. All classes scoped under .in-root (see styles.css).
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState, type ReactNode, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import type { BundleSection, Run, TaskPhase, ToolCall } from '../../data/types'
import {
  PHASE_TONE, eventClass, fmtDur, fmtGaugeTick, fmtTime, fmtVal, isAlarmEvent,
  runWallTiles, shortHash, type Tone,
} from './derive'

// ── Panel ────────────────────────────────────────────────────────────────────

export function Panel({
  code, title, note, span, children,
}: { code: string; title: string; note?: ReactNode; span: number; children: ReactNode }) {
  return (
    <section className={`in-panel in-s${span}`}>
      <header className="in-panel__head">
        <div className="in-nameplate">
          <span className="in-nameplate__code">{code}</span>
          <h3 className="in-nameplate__title">{title}</h3>
        </div>
        {note != null && <span className="in-panel__note">{note}</span>}
      </header>
      <div className="in-panel__body">{children}</div>
    </section>
  )
}

// Engraved sub-label (uppercase, letterspaced — machine plate language)
export function Note({ children }: { children: ReactNode }) {
  return <p className="in-note">{children}</p>
}

// Honesty line — mono, exact casing preserved (never uppercased by CSS)
export function Honesty({ children }: { children: ReactNode }) {
  return <p className="in-honesty">{children}</p>
}

// ── Annunciator tile ─────────────────────────────────────────────────────────

export function Tile({
  label, tone, sub, flash, blink, small,
}: { label: string; tone: Tone; sub?: string; flash?: boolean; blink?: boolean; small?: boolean }) {
  return (
    <div
      className={`in-ann${small ? ' in-ann--sm' : ''}${blink ? ' in-ann--blink' : ''}`}
      data-tone={tone}
      data-flash={flash ? '1' : undefined}
    >
      <span className="in-ann__label">{label}</span>
      {sub != null && <span className="in-ann__sub">{sub}</span>}
    </div>
  )
}

// ── LED lamp ─────────────────────────────────────────────────────────────────

export function Led({ tone, size = 'md' }: { tone: Tone; size?: 'sm' | 'md' }) {
  return <span className={`in-led in-led--${size}`} data-tone={tone} aria-hidden="true" />
}

// ── Spec row (engraved key / mono value) ─────────────────────────────────────

export function SpecRow({ k, v, tone }: { k: string; v: ReactNode; tone?: Tone }) {
  return (
    <div className="in-spec">
      <span className="in-spec__k">{k}</span>
      <span className="in-spec__v" data-tone={tone}>{v}</span>
    </div>
  )
}

export function ShaChip({ sha }: { sha: string }) {
  return <span className="in-chip" title={sha}>{shortHash(sha)}</span>
}

// ── Analog gauge (semicircular dial, sweeping needle) ────────────────────────

export function Gauge({
  label, unit, value, max, mock,
}: { label: string; unit: string; value: number; max: number; mock?: boolean }) {
  const pct = max > 0 ? value / max : 0
  const over = pct > 1
  const tone: Tone = over ? 'red' : pct >= 0.75 ? 'amber' : 'lime'
  const target = -90 + 180 * Math.min(Math.max(pct, 0), 1)
  const [angle, setAngle] = useState(-90)
  useEffect(() => {
    const raf = requestAnimationFrame(() => setAngle(target))
    return () => cancelAnimationFrame(raf)
  }, [target])

  const readText = `${fmtVal(value)} / ${fmtVal(max)} ${unit}${over ? ' · OVER CAP' : ''}`
  const tipText = `${label}: ${fmtVal(value)} of ${fmtVal(max)} ${unit} — ${Math.round(pct * 100)}% of scale${mock ? ' (mock estimate)' : ''}`

  const ticks: ReactNode[] = []
  for (let i = 0; i <= 10; i++) {
    const f = i / 10
    const phi = Math.PI - f * Math.PI
    const dx = Math.cos(phi)
    const dy = -Math.sin(phi)
    const major = i % 5 === 0
    const r1 = major ? 68 : 74
    ticks.push(
      <line
        key={i}
        x1={110 + r1 * dx} y1={112 + r1 * dy}
        x2={110 + 82 * dx} y2={112 + 82 * dy}
        className={major ? 'in-gauge__tick in-gauge__tick--major' : 'in-gauge__tick'}
      />,
    )
  }

  return (
    <div className="in-gauge" tabIndex={0} role="img" aria-label={tipText}>
      <div className="in-gauge__dialwrap">
        <svg className="in-gauge__dial" viewBox="0 0 220 132" aria-hidden="true">
          <path className="in-gauge__arc" d="M 28 112 A 82 82 0 0 1 192 112" />
          {ticks}
          <g className="in-gauge__needle" style={{ transform: `rotate(${angle}deg)` }}>
            <line x1="110" y1="112" x2="110" y2="36" />
          </g>
          <circle className="in-gauge__hub" cx="110" cy="112" r="6" />
          <text className="in-gauge__ticklab" x="26" y="128">0</text>
          <text className="in-gauge__ticklab" x="110" y="24" textAnchor="middle">{fmtGaugeTick(max / 2)}</text>
          <text className="in-gauge__ticklab" x="194" y="128" textAnchor="end">{fmtGaugeTick(max)}</text>
        </svg>
        <span className="in-gauge__tip" role="tooltip">{tipText}</span>
      </div>
      <div className="in-gauge__label">{label}{mock ? ' · MOCK EST.' : ''}</div>
      <div className="in-gauge__read" data-tone={tone}>{readText}</div>
    </div>
  )
}

// ── Risk meter (horizontal 0..1 gauge with needle) ───────────────────────────

export function RiskMeter({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(1, value)) * 100
  const tone: Tone = value >= 0.75 ? 'red' : value >= 0.5 ? 'amber' : 'lime'
  return (
    <div className="in-risk" role="img" aria-label={`Risk score ${value.toFixed(2)} of 1.00`}>
      <div className="in-risk__track" aria-hidden="true">
        <span className="in-risk__zone" style={{ left: 0, width: '50%' }} data-tone="lime" />
        <span className="in-risk__zone" style={{ left: '50%', width: '25%' }} data-tone="amber" />
        <span className="in-risk__zone" style={{ left: '75%', width: '25%' }} data-tone="red" />
        <span className="in-risk__needle" style={{ left: `${pct}%` }} />
      </div>
      <div className="in-risk__scale" aria-hidden="true">
        <span>0</span><span>0.25</span><span>0.50</span><span>0.75</span><span>1.00</span>
      </div>
      <span className="in-risk__read" data-tone={tone}>RISK {value.toFixed(2)} / 1.00</span>
    </div>
  )
}

// ── Toggle switch (role=switch, physical nub, ON/OFF engraved) ───────────────

export function Toggle({
  on, onToggle, label, hint,
}: { on: boolean; onToggle: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <div className="in-toggle">
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label={label}
        className="in-toggle__ctl"
        onClick={() => onToggle(!on)}
      >
        <span className="in-toggle__engrave" aria-hidden="true">
          <span className="in-toggle__on" data-lit={on || undefined}>ON</span>
          <span className="in-toggle__off" data-lit={!on || undefined}>OFF</span>
        </span>
        <span className="in-toggle__track" aria-hidden="true">
          <span className="in-toggle__nub" />
        </span>
      </button>
      <span className="in-toggle__meta">
        <span className="in-toggle__name">{label}</span>
        {hint && <span className="in-toggle__hint">{hint}</span>}
      </span>
    </div>
  )
}

// ── Push button (momentary, latched filter buttons) ──────────────────────────

export function PushBtn({
  pressed, onClick, children, ariaLabel,
}: { pressed: boolean; onClick: () => void; children: ReactNode; ariaLabel?: string }) {
  return (
    <button
      type="button"
      className="in-pbtn"
      aria-pressed={pressed}
      aria-label={ariaLabel}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

// ── Heavy button (big machine button — not for destructive paths) ────────────

export function HeavyBtn({
  tone = 'steel', onClick, disabled, children,
}: { tone?: 'lime' | 'amber' | 'steel'; onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button type="button" className="in-heavybtn" data-tone={tone} onClick={onClick} disabled={disabled}>
      {children}
    </button>
  )
}

// ── Breaker column (run selection) ───────────────────────────────────────────

export function BreakerColumn({
  runs, selectedId, onSelect,
}: { runs: Run[]; selectedId: string; onSelect: (id: string) => void }) {
  const onKey = (e: ReactKeyboardEvent) => {
    if (!runs.length) return
    const i = runs.findIndex((r) => r.id === selectedId)
    let n: number | null = null
    if (e.key === 'ArrowDown') n = Math.min(i + 1, runs.length - 1)
    else if (e.key === 'ArrowUp') n = Math.max(i - 1, 0)
    else if (e.key === 'Home') n = 0
    else if (e.key === 'End') n = runs.length - 1
    if (n == null || n < 0 || n === i) return
    e.preventDefault()
    const id = runs[n].id
    onSelect(id)
    requestAnimationFrame(() => {
      document.getElementById(`in-brk-${id}`)?.focus()
    })
  }
  return (
    <div className="in-brkcol" role="radiogroup" aria-label="Run selection breakers" onKeyDown={onKey}>
      {runs.map((r) => {
        const t = runWallTiles(r)
        const on = r.id === selectedId
        return (
          <button
            key={r.id}
            id={`in-brk-${r.id}`}
            type="button"
            role="radio"
            aria-checked={on}
            className="in-breaker"
            data-on={on || undefined}
            onClick={() => onSelect(r.id)}
          >
            <span className="in-breaker__lever" aria-hidden="true" />
            <span className="in-breaker__info">
              <span className="in-breaker__id">{r.id}</span>
              <span className="in-breaker__label">{r.label}</span>
              <span className="in-breaker__meta">{t.status.label} · {r.events.length} EV · MANDATE {r.mandate.id}</span>
            </span>
            <Led tone={t.status.tone === 'white' ? 'off' : t.status.tone} />
          </button>
        )
      })}
      {!runs.length && <div className="in-screen in-empty">NO LINEAGES VISIBLE — LIFT A STATUS FILTER ON THE ANNUNCIATOR WALL</div>}
    </div>
  )
}

// ── Phase sequencer (numbered lifecycle lamps) ───────────────────────────────

const SEQ_STAGES: TaskPhase[] = [
  'CREATED', 'QUEUED', 'HYDRATING', 'PLANNING', 'POLICY_REVIEW',
  'EXECUTING', 'VALIDATING', 'AWAITING_HUMAN', 'COMMITTED',
]

export function PhaseSequencer({ run }: { run: Run }) {
  const counts = new Map<TaskPhase, number>()
  run.phases.forEach((p) => counts.set(p.phase, (counts.get(p.phase) ?? 0) + 1))
  const final = run.phases[run.phases.length - 1]
  const finalTone = PHASE_TONE[final.phase] ?? 'lime'
  return (
    <div className="in-seq" aria-label="Phase sequencer lamps">
      {SEQ_STAGES.map((s, i) => {
        const c = counts.get(s) ?? 0
        const isFinal = final.phase === s
        const state = isFinal ? 'final' : c > 0 ? 'visited' : 'off'
        return (
          <div key={s} className="in-seq__stage" data-state={state} data-tone={isFinal ? finalTone : undefined}>
            <span className="in-seq__n">{String(i + 1).padStart(2, '0')}</span>
            <span className="in-seq__dot" />
            <span className="in-seq__name">{s.replace(/_/g, ' ')}</span>
            {c > 1 && <span className="in-seq__x">×{c}</span>}
          </div>
        )
      })}
    </div>
  )
}

// ── Tool-call LED readout row ────────────────────────────────────────────────

export function ToolRow({ call, maxDur }: { call: ToolCall; maxDur: number }) {
  const w = Math.round(((call.duration_ms ?? 0) / maxDur) * 100)
  const outTone: Tone = call.outcome === 'allow' ? 'lime' : call.outcome === 'deny' ? 'red' : 'amber'
  return (
    <div className="in-trow">
      <span className="in-trow__tier">
        <Led tone={call.tier === 'T2' ? 'white' : 'lime'} size="sm" />
        <span className="in-trow__tiertag">{call.tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}</span>
      </span>
      <span className="in-trow__main">
        <span className="in-trow__tool">{call.tool}</span>
        <span className="in-trow__target">{call.argv_or_target}</span>
        <span className="in-trow__summary">{call.summary}</span>
      </span>
      <span className="in-trow__out">
        <Tile small label={call.outcome.toUpperCase()} tone={outTone} />
      </span>
      <span className="in-trow__thermo">
        <span className="in-thermo" aria-hidden="true">
          <span className="in-thermo__fill" data-tone={outTone} style={{ width: `${w}%` }} />
        </span>
        <span className="in-trow__dur">{fmtDur(call.duration_ms)}</span>
      </span>
    </div>
  )
}

// ── Strip chart (event density over time) ────────────────────────────────────

export function StripChart({ run }: { run: Run }) {
  const N = 36
  const t0 = Date.parse(run.started_at)
  const last = run.events[run.events.length - 1]
  const t1 = Math.max(run.ended_at ? Date.parse(run.ended_at) : 0, Date.parse(last.recorded_at))
  const span = Math.max(t1 - t0, 1)
  const buckets = Array.from({ length: N }, () => ({ n: 0, alarm: false, policy: false }))
  run.events.forEach((e) => {
    const f = (Date.parse(e.recorded_at) - t0) / span
    const i = Math.min(N - 1, Math.max(0, Math.floor(f * N)))
    const b = buckets[i]
    b.n += 1
    if (isAlarmEvent(e)) b.alarm = true
    if (eventClass(e) === 'POLICY') b.policy = true
  })
  const maxN = Math.max(...buckets.map((b) => b.n), 1)
  const W = 640, H = 150, top = 12, axis = 120
  const bw = (W - 24) / N
  const tone = (b: { alarm: boolean; policy: boolean }) => (b.alarm ? 'red' : b.policy ? 'amber' : 'lime')
  return (
    <div className="in-stripwrap">
      <svg
        className="in-strip"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Event density: ${run.events.length} ledger events over ${fmtDur(span)}; peak ${maxN} events per bucket. Red bars contain alarms, amber bars policy events.`}
      >
        <line className="in-strip__axis" x1="12" y1={axis} x2={W - 12} y2={axis} />
        {buckets.map((b, i) => {
          if (b.n === 0) return null
          const h = 5 + (b.n / maxN) * (axis - top - 12)
          return (
            <rect
              key={i}
              className={`in-strip__bar in-strip__bar--${tone(b)}`}
              x={12 + i * bw + 1}
              y={axis - h}
              width={Math.max(bw - 2, 1.5)}
              height={h}
            />
          )
        })}
        <text className="in-strip__lab" x="12" y={axis + 18}>{fmtTime(run.started_at)}</text>
        <text className="in-strip__lab" x={W - 12} y={axis + 18} textAnchor="end">{fmtTime(new Date(t1).toISOString())}</text>
      </svg>
      <div className="in-strip__cap">
        PEAK {maxN} EV / BUCKET · {run.events.length} EVENTS · WINDOW {fmtDur(span)}
      </div>
      <Note>BAR TONE — RED: ALARM EVENT · AMBER: POLICY EVENT · LIME: ROUTINE</Note>
    </div>
  )
}

// ── Bundle chain diagram (6 sections chained to GENESIS) ─────────────────────

export function ChainDiagram({ sections, root }: { sections: BundleSection[]; root: string }) {
  const W = 660, H = 128
  const nw = 78, nh = 40, gap = 12, y = 18
  const gx = 10, gw = 66
  const x0 = gx + gw + 28
  const step = nw + gap
  const midY = y + nh / 2
  const arrow = (x1: number, x2: number, key: string) => (
    <g key={key} className="in-chain__g">
      <line className="in-chain__link" x1={x1} y1={midY} x2={x2 - 5} y2={midY} />
      <path className="in-chain__head" d={`M ${x2 - 5} ${midY - 3.5} L ${x2} ${midY} L ${x2 - 5} ${midY + 3.5} Z`} />
    </g>
  )
  return (
    <svg
      className="in-chain"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`Section hash chain: genesis linked in order to ${sections.map((s) => s.name).join(', ')}; chain root ${shortHash(root)}`}
    >
      <rect className="in-chain__node in-chain__node--genesis" x={gx} y={y} width={gw} height={nh} rx="2" />
      <text className="in-chain__nlab" x={gx + gw / 2} y={y + 16} textAnchor="middle">GENESIS</text>
      <text className="in-chain__nsha" x={gx + gw / 2} y={y + 30} textAnchor="middle">{root.slice(0, 8)}</text>
      {sections.map((s, i) => {
        const x = x0 + i * step
        return (
          <g key={s.name}>
            <rect className="in-chain__node" x={x} y={y} width={nw} height={nh} rx="2" />
            <text className="in-chain__nlab" x={x + nw / 2} y={y + 16} textAnchor="middle">{s.name.toUpperCase()}</text>
            <text className="in-chain__nsha" x={x + nw / 2} y={y + 30} textAnchor="middle">{s.sha256.slice(0, 8)}</text>
          </g>
        )
      })}
      {arrow(gx + gw, x0, 'a-gen')}
      {sections.slice(0, -1).map((s, i) => arrow(x0 + i * step + nw, x0 + (i + 1) * step, `a-${s.name}`))}
      <text className="in-chain__root" x={W / 2} y={y + nh + 40} textAnchor="middle">
        CHAIN RE-COMPUTED FROM GENESIS · ROOT {shortHash(root)}
      </text>
    </svg>
  )
}

// ── Guarded switch (red flip-cover, two-step, destructive paths) ─────────────
// Keyboard: Enter lifts the cover, Enter confirms, Escape closes (handled by
// the owning station); clicking outside closes (also station-level).

export function GuardedSwitch({
  label, open, onOpen, onFire,
}: { label: string; open: boolean; onOpen: () => void; onFire: () => void }) {
  return (
    <div className={`in-guard${open ? ' in-guard--open' : ''}`}>
      <span className="in-guard__name">{label}</span>
      <div className="in-guard__well">
        <button
          type="button"
          className="in-guard__fire"
          onClick={onFire}
          tabIndex={open ? 0 : -1}
          aria-hidden={!open}
          aria-label={`Execute ${label} — records a mock decision`}
        >
          <span className="in-guard__firebig">EXECUTE</span>
          <span className="in-guard__firesub">MOCK DECISION</span>
        </button>
        <button
          type="button"
          className="in-guard__cover"
          aria-expanded={open}
          onClick={() => (open ? onFire() : onOpen())}
          aria-label={`${label} — guarded switch. ${open ? 'Press Enter to execute, Escape to close the cover.' : 'Press Enter to lift the cover.'}`}
        >
          <span className="in-guard__stripe" aria-hidden="true" />
          <span className="in-guard__coverlab">{label}</span>
          <span className="in-guard__coversub">{open ? 'COVER OPEN — PRESS TO EXECUTE' : 'GUARDED · LIFT COVER'}</span>
        </button>
      </div>
    </div>
  )
}

// ── Focusable horizontal scroll region (tables) ──────────────────────────────

export function ScrollX({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="in-scrollx" role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  )
}

// ── Counters (always-visible mono values next to gauges/charts) ──────────────

export function Counter({ k, v, tone }: { k: string; v: ReactNode; tone?: Tone }) {
  return (
    <div className="in-counter">
      <span className="in-counter__k">{k}</span>
      <span className="in-counter__v" data-tone={tone}>{v}</span>
    </div>
  )
}

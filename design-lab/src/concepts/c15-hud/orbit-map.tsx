// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Starship Bridge — the situation table
// An SVG "orbit map" of the targeted run: mandate planet (left), policy gate
// ring, execution trajectory (animated dash flow; retry loop; deflector stop;
// signal-lost break), evidence belt (right), verification beacon. Clicking any
// node targets it in the inspector strip. Selection is navigation.
// ─────────────────────────────────────────────────────────────────────────────

import type { PolicyDecisionRecord, Run } from '../../data/types'
import {
  Fact,
  HashButton,
  Panel,
  fmtBytes,
  fmtDur,
  fmtInt,
  fmtTime,
  stardateOf,
  tierWord,
  useBridge,
} from './ui'

// ── Map geometry (deterministic, hand-authored) ─────────────────────────────

const W = 1040
const H = 505

const PLANET = { x: 250, y: 330, r: 54 }
const RING_R = 122
const GATE = { x: 332, y: 239 }
const START = { x: 286, y: 290 }
const BEACON = { x: 721, y: 161 }
const BREAK = { x: 620, y: 112 }
const LOOP_C = { x: 577, y: 122 }

const TRAJ_FULL = `M ${START.x} ${START.y} L ${GATE.x} ${GATE.y} C 420 162 490 126 556 122 C 646 104 690 120 ${BEACON.x} ${BEACON.y}`
const TRAJ_LOOP = `M ${START.x} ${START.y} L ${GATE.x} ${GATE.y} C 420 162 490 126 556 122 A 21 21 0 1 1 598 122 A 21 21 0 1 1 556 122 C 648 102 692 120 ${BEACON.x} ${BEACON.y}`
const TRAJ_BREAK = `M ${START.x} ${START.y} L ${GATE.x} ${GATE.y} C 420 162 490 126 556 122 C 585 117 602 114 ${BREAK.x} ${BREAK.y}`
const TRAJ_GHOST = `M ${BREAK.x} ${BREAK.y} C 660 112 690 128 ${BEACON.x} ${BEACON.y}`
const TRAJ_HELD = `M ${START.x} ${START.y} L ${GATE.x} ${GATE.y}`

const BELT_OUTER = 'M 719.4 160 A 172 205 0 0 1 719.4 440'
const BELT_INNER = 'M 755.3 170 A 138 171 0 0 1 755.3 430'
const BELT_BAND = 'M 719.4 160 A 172 205 0 0 1 719.4 440 L 755.3 430 A 138 171 0 0 0 755.3 170 Z'

/** Corner-bracket path for the selection reticle. */
const bracket = (x: number, y: number, w: number, h: number, a = 13): string =>
  `M ${x} ${y + a} L ${x} ${y} L ${x + a} ${y} ` +
  `M ${x + w - a} ${y} L ${x + w} ${y} L ${x + w} ${y + a} ` +
  `M ${x + w} ${y + h - a} L ${x + w} ${y + h} L ${x + w - a} ${y + h} ` +
  `M ${x + a} ${y + h} L ${x} ${y + h} L ${x} ${y + h - a}`

/** Deflector burst — eight deterministic radiating strokes. */
const BURST = Array.from({ length: 8 }, (_, i) => {
  const rad = (i * 45 * Math.PI) / 180
  return {
    x1: GATE.x + 16 * Math.cos(rad),
    y1: GATE.y + 16 * Math.sin(rad),
    x2: GATE.x + 33 * Math.cos(rad),
    y2: GATE.y + 33 * Math.sin(rad),
  }
})

const STARS: { x: number; y: number; r: number }[] = [
  { x: 60, y: 70, r: 1.4 }, { x: 140, y: 190, r: 1 }, { x: 96, y: 420, r: 1.2 },
  { x: 190, y: 488, r: 1 }, { x: 330, y: 60, r: 1.3 }, { x: 420, y: 320, r: 1 },
  { x: 500, y: 492, r: 1.1 }, { x: 590, y: 420, r: 1 }, { x: 640, y: 60, r: 1.2 },
  { x: 690, y: 250, r: 0.9 }, { x: 760, y: 330, r: 1.1 }, { x: 850, y: 60, r: 1 },
  { x: 900, y: 130, r: 1.3 }, { x: 960, y: 470, r: 1 }, { x: 1000, y: 70, r: 1.2 },
  { x: 1010, y: 495, r: 1 }, { x: 380, y: 480, r: 1 }, { x: 120, y: 300, r: 1 },
]

// ── Per-run map facts ───────────────────────────────────────────────────────

export type NodeId = 'mandate' | 'gate' | 'trajectory' | 'belt' | 'beacon'

interface BeaconInfo {
  tone: 'ion' | 'dim' | 'amber'
  line: string
}

function beaconOf(run: Run): BeaconInfo | null {
  if (run.bundle) {
    const v = run.bundle.verification
    const pass = v.checks.filter((c) => c.ok).length
    if (v.state === 'VERIFIED') return { tone: 'ion', line: `VERIFIED · ${pass}/${v.checks.length} CHECKS` }
    if (v.state === 'INCOMPLETE') return { tone: 'dim', line: `INCOMPLETE · ${pass}/${v.checks.length} CHECKS` }
    return { tone: 'dim', line: v.state }
  }
  if (run.status === 'unknown') return { tone: 'amber', line: 'UNKNOWN OUTCOME — PARKED' }
  return null
}

function gateOf(run: Run): PolicyDecisionRecord {
  const blocked = run.policy.find((p) => p.decision === 'STATUS_BLOCKED')
  return blocked ?? run.policy[0]
}

/** Does the flight log show a retry (a second EXECUTING phase)? */
const hasRetry = (run: Run): boolean => {
  const exec = run.phases.filter((p) => p.phase === 'EXECUTING')
  return exec.length > 1
}

export function nodesOf(run: Run): NodeId[] {
  const ids: NodeId[] = ['mandate', 'gate', 'trajectory']
  if (run.bundle) ids.push('belt')
  if (beaconOf(run)) ids.push('beacon')
  return ids
}

export function defaultNode(run: Run): NodeId {
  if (beaconOf(run)) return 'beacon'
  return 'gate'
}

const NODE_LABEL: Record<NodeId, string> = {
  mandate: 'Mandate planet',
  gate: 'Policy gate',
  trajectory: 'Execution trajectory',
  belt: 'Evidence belt',
  beacon: 'Verification beacon',
}

// ── Situation table + inspector strip ───────────────────────────────────────

export function SituationTable({
  run,
  mini,
  selected,
  onSelect,
}: {
  run: Run
  mini: boolean
  selected: NodeId
  onSelect: (n: NodeId) => void
}) {
  const { announce } = useBridge()
  const gate = gateOf(run)
  const denied = gate.decision === 'STATUS_BLOCKED'
  const beacon = beaconOf(run)
  const hasBelt = run.bundle != null
  const retried = hasRetry(run)
  const interrupted = run.scenario === 'interrupted'

  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  const tierLine = [
    t2 > 0 ? `${t2}× Mediated (T2)` : '',
    t1 > 0 ? `${t1}× Observed (T1)` : '',
  ]
    .filter(Boolean)
    .join(' · ') || 'NO TOOL CALLS'

  // Type scale: the miniature renders ~40% size, so its labels are enlarged.
  const F = mini
    ? { major: 30, mid: 26, small: 24, id: 30 }
    : { major: 17, mid: 15, small: 13, id: 20 }

  const trajPath = denied
    ? TRAJ_HELD
    : interrupted
      ? TRAJ_BREAK
      : retried
        ? TRAJ_LOOP
        : TRAJ_FULL

  const nodeG = (id: NodeId, ariaLabel: string, children: React.ReactNode) => (
    <g
      className="hb-o-node"
      role="button"
      tabIndex={0}
      aria-pressed={selected === id}
      aria-label={ariaLabel}
      onClick={() => {
        onSelect(id)
        announce(`${NODE_LABEL[id]} targeted — inspector updated`)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onSelect(id)
          announce(`${NODE_LABEL[id]} targeted — inspector updated`)
        }
      }}
    >
      {children}
    </g>
  )

  const summary =
    `Situation table for ${run.id}, ${run.label}. ` +
    `Mandate planet ${run.mandate.id}, ${run.mandate.basis} basis. ` +
    `Policy gate ${denied ? 'deflected' : 'cleared'} at risk ${gate.risk_score.toFixed(2)}. ` +
    `Execution trajectory with ${run.toolCalls.length} tool calls (${tierWord(t2 > 0 ? 'T2' : 'T1')} present)` +
    (retried ? ', one retry loop' : '') +
    (interrupted ? ', broken mid-arc — signal lost' : '') +
    (denied ? ', held at the gate — denied by rule' : '') +
    '. ' +
    (hasBelt
      ? `Evidence belt with ${run.bundle!.sections.length} sections. `
      : 'No evidence belt — no attested bundle. ') +
    (beacon
      ? `Verification beacon: ${beacon.line}.`
      : 'No verification beacon.')

  // Selection reticle boxes (bracket + marching lock).
  const BOX: Record<NodeId, { x: number; y: number; w: number; h: number }> = {
    mandate: { x: 182, y: 262, w: 140, h: 162 },
    gate: denied ? { x: 292, y: 200, w: 84, h: 78 } : { x: 306, y: 214, w: 52, h: 50 },
    trajectory: { x: 428, y: 131, w: 48, h: 44 },
    belt: { x: 712, y: 150, w: 312, h: 336 },
    beacon: { x: 466, y: 148, w: 280, h: 56 },
  }

  return (
    <>
      <Panel
        title="Situation table"
        kicker="Orbit map · selection is navigation"
        right={`SECTOR ${stardateOf(run.started_at)}`}
      >
        <div className="hb-table-reads">
          <span>
            TARGET <b>{run.id}</b> · STATUS <b>{run.status}</b>
          </span>
          <span>
            T+<b>{fmtDur(run.duration_ms)}</b> · MAX RISK{' '}
            <b className={denied ? 'hb-read-amber' : undefined}>
              {run.policy.reduce((m, p) => Math.max(m, p.risk_score), 0).toFixed(2)}
            </b>
          </span>
        </div>

        <svg
          className={`hb-orbit${mini ? ' hb-orbit--mini' : ''}`}
          viewBox={`0 0 ${W} ${H}`}
          role="group"
          aria-label={summary}
        >
          <defs>
            <pattern id="hb-o-gridp" width="52" height="52" patternUnits="userSpaceOnUse">
              <path d="M 52 0 L 0 0 0 52" className="hb-o-grid" />
            </pattern>
            <radialGradient id="hb-o-planetfill" cx="38%" cy="30%" r="85%">
              <stop offset="0%" stopColor="#1e3050" />
              <stop offset="100%" stopColor="#0a1424" />
            </radialGradient>
          </defs>

          {/* Field grid + stars */}
          <rect x="0" y="0" width={W} height={H} fill="url(#hb-o-gridp)" pointerEvents="none" />
          {STARS.map((s, i) => (
            <circle key={i} className="hb-o-star" cx={s.x} cy={s.y} r={s.r} pointerEvents="none" />
          ))}

          {/* Evidence belt */}
          {hasBelt && (
            <g className="hb-o-node" role="button" tabIndex={0}
              aria-pressed={selected === 'belt'}
              aria-label={`Evidence belt — ${run.bundle!.sections.length} sections, bundle ${run.bundle!.bundle_id}`}
              onClick={() => { onSelect('belt'); announce('Evidence belt targeted — inspector updated') }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault(); onSelect('belt'); announce('Evidence belt targeted — inspector updated')
                }
              }}
            >
              <path d={BELT_BAND} className="hb-o-belt-band" />
              <path d={BELT_OUTER} className="hb-o-belt" strokeWidth={mini ? 2.6 : 2} />
              <path d={BELT_INNER} className="hb-o-belt-alt" strokeWidth={mini ? 2 : 1.3} />
              <text className="hb-o-mono" x="850" y="468" textAnchor="middle" fontSize={F.mid}
                aria-hidden="true">
                EVIDENCE BELT · {run.bundle!.sections.length} SECTIONS
              </text>
              <path d={BELT_OUTER} className="hb-o-hit hb-o-hit--belt" strokeWidth={44} fill="none" />
              <path d={BELT_INNER} className="hb-o-hit hb-o-hit--belt" strokeWidth={44} fill="none" />
            </g>
          )}
          {!hasBelt && (
            <text className={`hb-o-mono hb-o-mono--dim hb-o-opt`} x="850" y="468"
              textAnchor="middle" fontSize={13} aria-hidden="true">
              NO EVIDENCE BELT — NO ATTESTED BUNDLE
            </text>
          )}

          {/* Execution trajectory */}
          {nodeG(
            'trajectory',
            `Execution trajectory — ${run.toolCalls.length} tool calls: ${tierLine}` +
              (retried ? ', one retry loop for attempt 2' : '') +
              (interrupted ? '. Trajectory broke mid-arc: signal lost' : '') +
              (denied ? '. Trajectory held at the gate: denied by rule' : ''),
            <>
              <path d={trajPath} className={`hb-o-traj${denied ? ' hb-o-traj--held' : ''}`}
                strokeWidth={mini ? 3.4 : 2} />
              {interrupted && (
                <>
                  <path d={TRAJ_GHOST} className="hb-o-traj--ghost" />
                  <path d={`M ${BREAK.x - 8} ${BREAK.y - 8} L ${BREAK.x + 8} ${BREAK.y + 8} M ${BREAK.x + 8} ${BREAK.y - 8} L ${BREAK.x - 8} ${BREAK.y + 8}`}
                    className="hb-o-signal" strokeWidth={mini ? 3.4 : 2.4} />
                  <text className="hb-o-mono hb-o-mono--amber" x={BREAK.x} y={BREAK.y - 26}
                    textAnchor="middle" fontSize={F.major} aria-hidden="true">
                    SIGNAL LOST
                  </text>
                  <text className="hb-o-mono hb-o-mono--dim hb-o-opt" x={BREAK.x} y={BREAK.y - 46}
                    textAnchor="middle" fontSize={13} aria-hidden="true">
                    EXECUTION FAILED — resource_killed
                  </text>
                </>
              )}
              {retried && (
                <>
                  <path d={`M ${LOOP_C.x + 8} ${LOOP_C.y - 19} L ${LOOP_C.x + 43} ${LOOP_C.y - 32}`}
                    className="hb-o-leader" />
                  <text className="hb-o-label hb-o-opt" x={LOOP_C.x + 68} y={LOOP_C.y - 36}
                    textAnchor="middle" fontSize={13} aria-hidden="true">
                    RETRY LOOP · ATTEMPT 2
                  </text>
                </>
              )}
              {denied ? (
                <>
                  <text className="hb-o-label" x={402} y={352} fontSize={13} aria-hidden="true">
                    EXECUTION TRAJECTORY — DEFLECTED
                  </text>
                  <text className="hb-o-mono hb-o-mono--amber" x={402} y={372} fontSize={13}
                    aria-hidden="true">
                    {run.toolCalls.length} TOOL CALLS · 2 DENIED AT THE GATE
                  </text>
                </>
              ) : (
                <>
                  <text className="hb-o-label hb-o-opt" x={420} y={246} fontSize={13} aria-hidden="true">
                    EXECUTION TRAJECTORY
                  </text>
                  <text className="hb-o-mono hb-o-mono--dim hb-o-opt" x={420} y={266} fontSize={13}
                    aria-hidden="true">
                    {tierLine}
                  </text>
                </>
              )}
              <path d={trajPath} className="hb-o-hit hb-o-hit--traj" strokeWidth={22} fill="none" />
            </>,
          )}

          {/* Policy gate ring + marker */}
          {nodeG(
            'gate',
            `Policy gate — ${denied ? 'deflected, denied by rule' : 'cleared'} at risk ${gate.risk_score.toFixed(2)}, permission ${gate.permission}`,
            <>
              <circle cx={PLANET.x} cy={PLANET.y} r={RING_R} className="hb-o-ring"
                strokeWidth={mini ? 2.2 : 1.4} />
              <text className="hb-o-label hb-o-opt" x={PLANET.x} y={PLANET.y - RING_R - 12}
                textAnchor="middle" fontSize={13} aria-hidden="true">
                POLICY GATE RING
              </text>
              {denied && BURST.map((b, i) => (
                <line key={i} className="hb-o-burst" x1={b.x1} y1={b.y1} x2={b.x2} y2={b.y2}
                  strokeWidth={mini ? 2.6 : 2} />
              ))}
              <path
                d={
                  mini
                    ? `M ${GATE.x} ${GATE.y - 18} L ${GATE.x + 18} ${GATE.y} L ${GATE.x} ${GATE.y + 18} L ${GATE.x - 18} ${GATE.y} Z`
                    : `M ${GATE.x} ${GATE.y - 12} L ${GATE.x + 12} ${GATE.y} L ${GATE.x} ${GATE.y + 12} L ${GATE.x - 12} ${GATE.y} Z`
                }
                className={`hb-o-gate${denied ? ' hb-o-gate--denied' : ''}`}
              />
              <path
                d={`M ${GATE.x + 8} ${GATE.y + 10} L ${GATE.x + 62} ${GATE.y + 58}`}
                className={`hb-o-leader${denied ? ' hb-o-leader--amber' : ''}`}
              />
              {denied ? (
                <>
                  <text className="hb-o-mono hb-o-mono--amber" x={GATE.x + 70} y={GATE.y + 62}
                    fontSize={F.major} aria-hidden="true">
                    DEFLECTED — DENIED BY RULE
                  </text>
                  <text className="hb-o-mono hb-o-mono--dim" x={GATE.x + 70} y={GATE.y + 84}
                    fontSize={F.small} aria-hidden="true">
                    RISK {gate.risk_score.toFixed(2)} · {gate.permission}
                  </text>
                </>
              ) : (
                <text className="hb-o-mono" x={GATE.x + 70} y={GATE.y + 62} fontSize={F.major}
                  aria-hidden="true">
                  POLICY CLEARED · RISK {gate.risk_score.toFixed(2)}
                </text>
              )}
              <circle cx={PLANET.x} cy={PLANET.y} r={RING_R} className="hb-o-hit hb-o-hit--ring"
                strokeWidth={26} fill="none" />
              <circle cx={GATE.x} cy={GATE.y} r={mini ? 26 : 18} className="hb-o-hit hb-o-hit--gate"
                fill="transparent" />
            </>,
          )}

          {/* Mandate planet */}
          {nodeG(
            'mandate',
            `Mandate planet — ${run.mandate.id}, ${run.mandate.basis} basis, requester ${run.mandate.requester_asserted.id} (identity asserted)`,
            <>
              <circle cx={PLANET.x} cy={PLANET.y} r={PLANET.r} className="hb-o-planet" />
              <ellipse cx={PLANET.x} cy={PLANET.y} rx={PLANET.r} ry={16}
                className="hb-o-planet-line" />
              <ellipse cx={PLANET.x} cy={PLANET.y} rx={PLANET.r} ry={34}
                className="hb-o-planet-line" />
              <ellipse cx={PLANET.x} cy={PLANET.y} rx={20} ry={PLANET.r}
                className="hb-o-planet-line" />
              <ellipse cx={PLANET.x} cy={PLANET.y} rx={38} ry={PLANET.r}
                className="hb-o-planet-line" />
              <text className="hb-o-label hb-o-opt" x={PLANET.x} y={PLANET.y - 18}
                textAnchor="middle" fontSize={12} aria-hidden="true">
                MANDATE
              </text>
              <text className="hb-o-mono" x={PLANET.x} y={PLANET.y + 10} textAnchor="middle"
                fontSize={F.id} aria-hidden="true">
                {run.mandate.id}
              </text>
              <text className="hb-o-label hb-o-opt" x={PLANET.x} y={PLANET.y + 68}
                textAnchor="middle" fontSize={13} aria-hidden="true">
                BASIS · {run.mandate.basis.toUpperCase()}
              </text>
              <text className="hb-o-mono hb-o-mono--dim hb-o-opt" x={PLANET.x} y={PLANET.y + 86}
                textAnchor="middle" fontSize={12} aria-hidden="true">
                {run.mandate.requester_asserted.id}
              </text>
              <circle cx={PLANET.x} cy={PLANET.y} r={PLANET.r + 4} className="hb-o-hit hb-o-hit--planet" />
            </>,
          )}

          {/* Verification beacon */}
          {beacon && (
            <g className="hb-o-node" role="button" tabIndex={0}
              aria-pressed={selected === 'beacon'}
              aria-label={`Verification beacon — ${beacon.line}`}
              onClick={() => { onSelect('beacon'); announce('Verification beacon targeted — inspector updated') }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault(); onSelect('beacon'); announce('Verification beacon targeted — inspector updated')
                }
              }}
            >
              <circle cx={BEACON.x} cy={BEACON.y} r={mini ? 20 : 12}
                className={`hb-o-beacon-halo${beacon.tone === 'amber' ? ' hb-o-beacon-halo--amber' : ''}${beacon.tone === 'dim' ? ' hb-o-beacon-halo--dim' : ''}`} />
              <circle cx={BEACON.x} cy={BEACON.y} r={mini ? 9 : 5.5}
                className={`hb-o-beacon${beacon.tone === 'amber' ? ' hb-o-beacon--amber' : ''}${beacon.tone === 'dim' ? ' hb-o-beacon--dim' : ''}`} />
              <path
                d={`M ${BEACON.x - 5} ${BEACON.y + 9} L ${BEACON.x - 24} ${BEACON.y + 30}`}
                className={`hb-o-leader${beacon.tone === 'amber' ? ' hb-o-leader--amber' : ''}`}
              />
              <text
                className={`hb-o-mono${beacon.tone === 'amber' ? ' hb-o-mono--amber' : ''}${beacon.tone === 'dim' ? ' hb-o-mono--dim' : ''}`}
                x={BEACON.x - 31} y={BEACON.y + 34} textAnchor="end" fontSize={F.major}
                aria-hidden="true">
                {beacon.line}
              </text>
              <circle cx={BEACON.x} cy={BEACON.y} r={mini ? 30 : 22} className="hb-o-hit hb-o-hit--beacon"
                fill="transparent" />
            </g>
          )}

          {/* Selection reticle — brackets + marching lock */}
          {(() => {
            const b = BOX[selected]
            const amber = (denied && selected === 'gate') || (beacon?.tone === 'amber' && selected === 'beacon')
            return (
              <g pointerEvents="none" aria-hidden="true">
                <path d={bracket(b.x, b.y, b.w, b.h)}
                  className={`hb-o-bracket${amber ? ' hb-o-bracket--amber' : ''}`} />
                <rect x={b.x - 6} y={b.y - 6} width={b.w + 12} height={b.h + 12}
                  className={`hb-o-lock${amber ? ' hb-o-lock--amber' : ''}`} />
              </g>
            )
          })()}
        </svg>

        {/* Visually-hidden text alternative for the map nodes */}
        <ul className="hb-vh">
          <li>Mandate planet: {run.mandate.id}, {run.mandate.basis} basis, requester {run.mandate.requester_asserted.id} — identity asserted.</li>
          <li>Policy gate: {denied ? 'deflected — denied by rule' : 'cleared'} at risk {gate.risk_score.toFixed(2)} ({gate.permission}).</li>
          <li>Execution trajectory: {run.toolCalls.length} tool calls — {tierLine}{retried ? ', retry loop for attempt 2' : ''}{interrupted ? ', signal lost mid-arc' : ''}{denied ? ', held at the gate' : ''}.</li>
          {hasBelt && <li>Evidence belt: {run.bundle!.sections.length} sections in bundle {run.bundle!.bundle_id}.</li>}
          {beacon && <li>Verification beacon: {beacon.line}.</li>}
          {!beacon && <li>No verification beacon on this lineage.</li>}
        </ul>
      </Panel>

      <NodeInspector run={run} node={selected} gate={gate} beacon={beacon} />
    </>
  )
}

// ── Inspector strip — updates when a node is targeted on the table ──────────

function NodeInspector({
  run,
  node,
  gate,
  beacon,
}: {
  run: Run
  node: NodeId
  gate: PolicyDecisionRecord
  beacon: BeaconInfo | null
}) {
  const denied = gate.decision === 'STATUS_BLOCKED'
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  const outcomes = {
    allow: run.toolCalls.filter((c) => c.outcome === 'allow').length,
    deny: run.toolCalls.filter((c) => c.outcome === 'deny').length,
    ask: run.toolCalls.filter((c) => c.outcome === 'ask').length,
  }

  return (
    <Panel
      title="Node inspector"
      kicker={`Target lock — ${NODE_LABEL[node]}`}
      right={run.id}
    >
      {node === 'mandate' && (
        <dl className="hb-facts">
          <Fact k="Mandate" tone="ion">{run.mandate.id}</Fact>
          <Fact k="Basis">{run.mandate.basis}</Fact>
          <Fact k="Requester (asserted)">{run.mandate.requester_asserted.kind} · {run.mandate.requester_asserted.id}</Fact>
          <Fact k="Identity assurance">{run.mandate.identity_assurance}</Fact>
          <Fact k="Policy profile">{run.mandate.policy.label}</Fact>
          <Fact k="Profile sha256">
            <HashButton hash={run.mandate.policy.sha256} label={`Policy sha256 — ${run.mandate.id}`} />
          </Fact>
          <Fact k="Permission mode">{run.mandate.scope.permission_mode}</Fact>
          <Fact k="Workspace">{run.mandate.scope.workspace}</Fact>
          <Fact k="Budget">{fmtInt(run.mandate.scope.budget.tokens)} tokens · {run.mandate.scope.budget.wall_clock_minutes} min wall</Fact>
        </dl>
      )}

      {node === 'gate' && (
        <>
          <dl className="hb-facts">
            <Fact k="Decision" tone={denied ? 'amber' : 'ion'}>
              {denied ? 'DEFLECTED — STATUS_BLOCKED' : 'CLEARED — STATUS_APPROVED'}
            </Fact>
            <Fact k="Permission">{gate.permission}</Fact>
            <Fact k="Risk" tone={denied ? 'amber' : undefined}>{gate.risk_score.toFixed(2)}</Fact>
            <Fact k="Human gate">{gate.requires_human_gate ? 'REQUIRED' : 'NOT REQUIRED'}</Fact>
            <Fact k="At">{fmtTime(gate.at)}</Fact>
          </dl>
          <blockquote className={`hb-insp-quote${denied ? ' hb-insp-quote--amber' : ''}`}>
            <span className="hb-insp-qk">Proposed action</span>
            {gate.proposed}
          </blockquote>
          <blockquote className={`hb-insp-quote${denied ? ' hb-insp-quote--amber' : ''}`}>
            <span className="hb-insp-qk">Rule reason</span>
            {gate.reason}
          </blockquote>
          <p style={{ margin: '10px 0 0' }}>
            <span className="hb-badge">JOURNALLED BEFORE DECISION — NO MODEL CONSULTED</span>
          </p>
        </>
      )}

      {node === 'trajectory' && (
        <>
          <dl className="hb-facts">
            <Fact k="Tool calls" tone="ion">{run.toolCalls.length}</Fact>
            <Fact k="Mediated (T2)">{t2}</Fact>
            <Fact k="Observed (T1)">{t1}</Fact>
            <Fact k="Outcomes">
              allow {outcomes.allow} · deny {outcomes.deny} · ask {outcomes.ask}
            </Fact>
            <Fact k="Flight time">{fmtDur(run.duration_ms)}</Fact>
            <Fact k="Containment">
              {run.sandbox.backend}/{run.sandbox.isolation} · network DENIED
            </Fact>
          </dl>
          {run.scenario === 'denied' && (
            <blockquote className="hb-insp-quote hb-insp-quote--amber">
              <span className="hb-insp-qk">Trajectory status</span>
              Held at the gate — the proposals are in the ledger; neither denied effect occurred.
            </blockquote>
          )}
          {run.scenario === 'interrupted' && (
            <blockquote className="hb-insp-quote hb-insp-quote--amber">
              <span className="hb-insp-qk">Trajectory status</span>
              Broke mid-arc — the sandbox child was killed mid-write. See Engineering for the
              damage report.
            </blockquote>
          )}
          {run.scenario === 'unknown' && (
            <blockquote className="hb-insp-quote hb-insp-quote--amber">
              <span className="hb-insp-qk">Trajectory status</span>
              Ended without a completion row — the migration call was SIGKILLed mid-run; the
              outcome is unknown and parked for a human.
            </blockquote>
          )}
        </>
      )}

      {node === 'belt' && run.bundle && (
        <dl className="hb-facts">
          <Fact k="Bundle" tone="ion">{run.bundle.bundle_id}</Fact>
          <Fact k="Schema">{run.bundle.schema}</Fact>
          <Fact k="Sections">{run.bundle.sections.length} — {run.bundle.sections.map((s) => s.name).join(', ')}</Fact>
          <Fact k="Total bytes">{fmtBytes(run.bundle.sections.reduce((a, s) => a + s.bytes, 0))}</Fact>
          <Fact k="Chain root">
            <HashButton hash={run.bundle.chain_root} label={`Chain root — ${run.bundle!.bundle_id}`} />
          </Fact>
          <Fact k="Created">{fmtTime(run.bundle.created_at)}</Fact>
          <Fact k="Location">{run.bundle.location}</Fact>
        </dl>
      )}

      {node === 'beacon' && (
        <>
          {run.bundle ? (
            <dl className="hb-facts">
              <Fact k="Verification" tone={beacon?.tone === 'amber' ? 'amber' : 'ion'}>
                {run.bundle.verification.state}
              </Fact>
              <Fact k="Exit code">{run.bundle.verification.exit_code}</Fact>
              <Fact k="Checks">
                {run.bundle.verification.checks.filter((c) => c.ok).length}/{run.bundle.verification.checks.length} pass
              </Fact>
              <Fact k="Verified at">{fmtTime(run.bundle.verification.verified_at)}</Fact>
            </dl>
          ) : (
            <dl className="hb-facts">
              <Fact k="Outcome" tone="amber">UNKNOWN_OUTCOME — PARKED FOR HUMAN</Fact>
              <Fact k="Bundle">none — no attested bundle was built</Fact>
              <Fact k="Awaiting">inspect / discard / escalate</Fact>
            </dl>
          )}
          <blockquote className="hb-insp-quote">
            <span className="hb-insp-qk">Caveat</span>
            {run.caveat}
          </blockquote>
        </>
      )}
    </Panel>
  )
}

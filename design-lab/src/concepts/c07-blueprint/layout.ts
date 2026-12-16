// ─────────────────────────────────────────────────────────────────────────────
// Concept 07 · Blueprint Engineering World — sheet layouts
//
// Every run is a DRAWING. Nodes are hand-positioned on a fixed world sheet
// (2040 × 1230); edges are orthogonal circuit-style routes computed from node
// anchor sides. No graph library — the drawing is authored, like a real
// engineering sheet, so that SPATIAL relations carry meaning:
//   · what the sandbox encloses is drawn inside the sandbox polygon
//   · the T1 observe sweep sits outside the mediation boundary
//   · compensation lives inside its own dashed "new lineage" enclosure
// ─────────────────────────────────────────────────────────────────────────────

import type {
  Run,
  TaskPhase,
  AttentionItem,
  VerificationState,
} from '../../data/types'
import { RUNS, ATTENTION } from '../../data/scenario'

// ── Model ────────────────────────────────────────────────────────────────────

export type NodeKind =
  | 'mandate'    // rectangular title-block-like node
  | 'gate'       // diamond valve — the deterministic policy gate
  | 'stage'      // rounded-rect phase node
  | 'tool'       // small square tool-call node
  | 'evidence'   // DIFF / TESTS / BUNDLE
  | 'verify'     // hexagonal seal
  | 'proposal'   // a proposed action routed into the gate
  | 'denied'     // redline terminal with stamp
  | 'crash'      // jagged symbol
  | 'checkpoint' // small diamond on the timeline
  | 'unknown'    // amber stamp node
  | 'recon'      // numbered reconciliation step
  | 'compensation'
  | 'registry'   // mandate registry callout
  | 'decision'   // the human decision callout header
  | 'decision-opt' // one of the three decision options
  | 'flag'       // attention flag pin

export type Tone = 'default' | 'dim' | 'deny' | 'warn' | 'ok'
export type Side = 'l' | 'r' | 't' | 'b'
export type DecisionChoice = 'inspect' | 'discard' | 'escalate'

export interface GNode {
  id: string
  kind: NodeKind
  x: number
  y: number
  w: number
  h: number
  label: string
  sub?: string
  tone?: Tone
  stamp?: string            // stamped word, e.g. DENIED / UNKNOWN / BLOCKED
  badge?: string            // small event-count chip
  rows?: [string, string][] // ruled key/value rows (mandate, registry)
  number?: number           // recon step number
  caption?: string          // extra caption under the node
  toolTag?: string          // compact tag inside a tool square
  linkNodeId?: string       // flags: the node this attention item points at
  // inspector data hooks (resolved against the run)
  phase?: TaskPhase
  callId?: string
  policyId?: string
  checkpointId?: string
  evidenceKey?: 'diff' | 'tests' | 'bundle' | 'verify'
  attentionId?: string
  decision?: DecisionChoice
}

export interface GEdge {
  id: string
  from: string
  to: string
  fromSide?: Side
  toSide?: Side
  tone?: Tone
  dashed?: boolean
  trace?: boolean // part of the mandate → verification causal chain
  label?: string
}

export interface GRegion {
  id: string
  x: number
  y: number
  w: number
  h: number
  label: string
  sub?: string
  tone?: 'default' | 'newlineage'
}

export interface GAnnotation {
  id: string
  x: number
  y: number
  text: string
  rotate?: number // ±2deg — handwriting is never quite level
}

export type ClusterId = 'overview' | 'execution' | 'evidence' | 'recovery' | 'authority'

export interface GCluster {
  id: ClusterId
  x: number
  y: number
  w: number
  h: number
}

export interface TimelineTick {
  t: number
  label: string
  tone?: Tone
  kind: 'phase' | 'checkpoint'
  checkpointId?: string
}

export interface Sheet {
  runId: string
  nodes: GNode[]
  edges: GEdge[]
  regions: GRegion[]
  annotations: GAnnotation[]
  captions: { x: number; y: number; text: string }[] // mono captions (tool-row tier notes)
  clusters: GCluster[]
  timeline: { start: number; end: number; x0: number; x1: number; ticks: TimelineTick[] }
}

export const WORLD = { w: 2040, h: 1230 }
export const FRAME = 30
export const TIMELINE_Y = 112 // the dimension line's y on every sheet

// ── Utilities ────────────────────────────────────────────────────────────────

export function shortSha(s: string, n = 8): string {
  return s.slice(0, n) + '…'
}

export function fmtBytes(b: number): string {
  return b >= 1024 * 1024 ? `${(b / 1024 / 1024).toFixed(1)} MiB` : `${(b / 1024).toFixed(1)} KiB`
}

export function fmtDur(ms: number): string {
  if (ms < 1000) return `${ms} ms`
  const s = Math.round(ms / 1000)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m ${s % 60}s`
}

export function fmtClock(iso: string): string {
  return iso.slice(11, 19) + 'Z'
}

export function fmtDate(iso: string): string {
  return iso.slice(0, 10)
}

/** LIFECYCLE / TOOL / POLICY — the three event families on a sheet. */
export function eventClass(t: string): 'LIFECYCLE' | 'TOOL' | 'POLICY' {
  if (t === 'TOOL_CALL_DENIED' || t.startsWith('POLICY') || t.startsWith('SECURITY')) return 'POLICY'
  if (t.startsWith('TOOL_CALL') || t.startsWith('PIPELINE_CALL')) return 'TOOL'
  return 'LIFECYCLE'
}

/** Count ledger events recorded while a phase was active (across retries). */
function phaseEventCount(run: Run, phase: TaskPhase): number {
  const spans: [number, number][] = []
  const ph = run.phases
  for (let i = 0; i < ph.length; i++) {
    if (ph[i].phase !== phase) continue
    const start = Date.parse(ph[i].at)
    const end =
      i + 1 < ph.length
        ? Date.parse(ph[i + 1].at)
        : Date.parse(run.ended_at ?? run.events[run.events.length - 1]?.recorded_at ?? ph[i].at)
    spans.push([start, end])
  }
  if (!spans.length) return 0
  let n = 0
  for (const e of run.events) {
    const t = Date.parse(e.recorded_at)
    if (spans.some(([a, b]) => t >= a && t < b)) n++
  }
  return n
}

function runAttention(runId: string): AttentionItem[] {
  return ATTENTION.filter((a) => a.run_id === runId)
}

function toolTag(tool: string): string {
  switch (tool) {
    case 'read_file': return 'read'
    case 'write_file': return 'write'
    case 'edit': return 'edit'
    case 'bash': return 'bash'
    case 'observe': return 'obs'
    default: return tool.slice(0, 4)
  }
}

/** T1/T2 tag with the exact runtime vocabulary. */
export function tierTag(call: { tier: 'T1' | 'T2'; mediation: 'mediated' | 'observed' }): string {
  return call.tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'
}

export function verifyStateOf(run: Run): VerificationState | null {
  return run.bundle?.verification.state ?? null
}

export function stateTone(state: string | null): Tone {
  switch (state) {
    case 'VERIFIED': return 'ok'
    case 'POLICY_REJECTED': return 'deny'
    case 'INCOMPLETE':
    case 'UNKNOWN_OUTCOME':
    case 'VERIFIED_WITH_WARNINGS':
    case 'INVALID': return 'warn'
    default: return 'dim'
  }
}

// ── Sheet 1 · run-7f3a2c — the primary drawing (Overview / Execution / Evidence)

function primarySheet(run: Run): Sheet {
  const execBadge = `${phaseEventCount(run, 'EXECUTING')} EV`
  const validBadge = `${phaseEventCount(run, 'VALIDATING')} EV`
  const nodes: GNode[] = [
    {
      id: 'mandate', kind: 'mandate', x: 100, y: 160, w: 330, h: 168, label: 'MANDATE',
      rows: [
        ['ID', run.mandate.id],
        ['BASIS', run.mandate.basis.toUpperCase()],
        ['REQUESTER', run.mandate.requester_asserted.id],
        ['PROFILE', run.mandate.policy.profile],
      ],
    },
    {
      id: 'gate', kind: 'gate', x: 170, y: 430, w: 180, h: 180, label: 'POLICY GATE',
      sub: 'STATUS_APPROVED · risk 0.11', policyId: 'pol-01',
    },
    { id: 'stage-hydrating', kind: 'stage', x: 556, y: 212, w: 172, h: 72, label: 'HYDRATING', phase: 'HYDRATING', badge: `${phaseEventCount(run, 'HYDRATING')} EV` },
    { id: 'stage-planning', kind: 'stage', x: 748, y: 212, w: 172, h: 72, label: 'PLANNING', phase: 'PLANNING', badge: `${phaseEventCount(run, 'PLANNING')} EV` },
    { id: 'stage-executing', kind: 'stage', x: 940, y: 212, w: 172, h: 72, label: 'EXECUTING', phase: 'EXECUTING', badge: execBadge },
    { id: 'stage-validating', kind: 'stage', x: 1132, y: 212, w: 172, h: 72, label: 'VALIDATING', phase: 'VALIDATING', badge: validBadge, sub: 'attempt 1 → 2' },
    { id: 'stage-committed', kind: 'stage', x: 1450, y: 212, w: 190, h: 72, label: 'COMMITTED', phase: 'COMMITTED', tone: 'ok' },
    // T2 tool calls — a sequence row inside the sandbox polygon (mediation is spatial)
    ...run.toolCalls.filter((c) => c.tier === 'T2').map((c, i): GNode => {
      return {
        id: `tool-${c.id}`, kind: 'tool', x: 700 + i * 72, y: 340,
        w: 58, h: 58, label: c.label, toolTag: toolTag(c.tool), sub: tierTag(c), callId: c.id,
        tone: 'default',
      }
    }),
    // T1 observe sweep — outside the sandbox (observed, not mediated)
    {
      id: 'tool-tc-09', kind: 'tool', x: 690, y: 760, w: 300, h: 84, label: 'OBSERVE SWEEP',
      sub: 'manifest + git delta · Observed (T1)', callId: 'tc-09', tone: 'dim', toolTag: 'obs',
    },
    {
      id: 'evidence-diff', kind: 'evidence', x: 1400, y: 330, w: 200, h: 84, label: 'DIFF',
      sub: '4 files · +290 −60', evidenceKey: 'diff',
    },
    {
      id: 'evidence-tests', kind: 'evidence', x: 1400, y: 442, w: 200, h: 84, label: 'TESTS',
      sub: '38 observed · 1 asserted', evidenceKey: 'tests',
    },
    {
      id: 'evidence-bundle', kind: 'evidence', x: 1640, y: 386, w: 200, h: 96, label: 'BUNDLE',
      sub: 'bundle-2e91ab7c · 6 sections', evidenceKey: 'bundle',
    },
    {
      id: 'verify', kind: 'verify', x: 1635, y: 560, w: 220, h: 200, label: 'VERIFICATION',
      sub: '7/7 CHECKS PASS', tone: 'ok', stamp: 'VERIFIED', evidenceKey: 'verify',
    },
  ]

  const edges: GEdge[] = [
    { id: 'e1', from: 'mandate', to: 'gate', fromSide: 'b', toSide: 't', trace: true, label: 'GRANTS' },
    { id: 'e2', from: 'gate', to: 'stage-hydrating', fromSide: 'r', toSide: 'l', trace: true, label: 'CLEARED' },
    { id: 'e3', from: 'stage-hydrating', to: 'stage-planning', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e4', from: 'stage-planning', to: 'stage-executing', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e5', from: 'stage-executing', to: 'stage-validating', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e6', from: 'stage-validating', to: 'stage-committed', fromSide: 'r', toSide: 'l', trace: true, label: 'MUTATION COMMITTED' },
    ...run.toolCalls
      .filter((c) => c.tier === 'T2')
      .flatMap((c, i, arr): GEdge[] => {
        if (i === 0) {
          return [{ id: `et-${c.id}`, from: 'stage-executing', to: `tool-${c.id}`, tone: 'dim' as Tone, fromSide: 'b' as Side, toSide: 't' as Side }]
        }
        return [{ id: `et-${c.id}`, from: `tool-${arr[i - 1].id}`, to: `tool-${c.id}`, tone: 'dim' as Tone, fromSide: 'r' as Side, toSide: 'l' as Side }]
      }),
    { id: 'e7', from: 'tool-tc-05', to: 'evidence-tests', fromSide: 'b', toSide: 'l', label: 'EXIT 0 · 39 PASS', trace: true },
    { id: 'e8', from: 'tool-tc-09', to: 'evidence-diff', fromSide: 'r', toSide: 'l', label: 'T1 DELTA', trace: true },
    { id: 'e9', from: 'stage-committed', to: 'evidence-bundle', fromSide: 'r', toSide: 't', trace: true },
    { id: 'e10', from: 'evidence-diff', to: 'evidence-bundle', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e11', from: 'evidence-tests', to: 'evidence-bundle', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e12', from: 'evidence-bundle', to: 'verify', fromSide: 'b', toSide: 't', trace: true, label: 'ATTEST' },
  ]

  return {
    runId: run.id,
    nodes,
    edges,
    regions: [
      {
        id: 'sandbox', x: 520, y: 170, w: 850, h: 530, tone: 'default',
        label: 'SANDBOX · PROCESS · NETWORK DENIED',
        sub: 'subprocess · 2048 MB · 2 cores · jail ~/work/ledger-service',
      },
    ],
    annotations: [
      { id: 'a1', x: 128, y: 356, text: 'asserted, not authenticated', rotate: -2 },
      { id: 'a2', x: 96, y: 652, text: 'the ledger sees proposals first', rotate: 1.6 },
      { id: 'a3', x: 1014, y: 812, text: 'observed ≠ mediated', rotate: -1.6 },
      { id: 'a4', x: 1600, y: 806, text: 'verified = intact, not trusted', rotate: 2 },
      { id: 'a5', x: 1408, y: 692, text: 'signature ≠ identity', rotate: -2 },
    ],
    captions: [
      { x: 700, y: 430, text: 'T2 TOOL CALLS · MEDIATED (T2) THROUGH THE RECORD PROXY' },
    ],
    clusters: [
      { id: 'overview', x: FRAME, y: FRAME, w: WORLD.w - FRAME * 2, h: WORLD.h - FRAME * 2 },
      { id: 'execution', x: 480, y: 130, w: 940, h: 760 },
      { id: 'evidence', x: 1360, y: 290, w: 540, h: 500 },
    ],
    timeline: buildTimeline(run, 520, 1660),
  }
}

// ── Sheet 2 · run-91bd0e — the DENIED drawing (Authority) ─────────────────────

function deniedSheet(run: Run): Sheet {
  const nodes: GNode[] = [
    {
      id: 'mandate', kind: 'mandate', x: 100, y: 160, w: 330, h: 168, label: 'MANDATE',
      rows: [
        ['ID', run.mandate.id],
        ['BASIS', run.mandate.basis.toUpperCase()],
        ['REQUESTER', run.mandate.requester_asserted.id],
        ['PROFILE', run.mandate.policy.profile],
      ],
    },
    { id: 'stage-created', kind: 'stage', x: 560, y: 180, w: 170, h: 64, label: 'CREATED', phase: 'CREATED' },
    { id: 'stage-review', kind: 'stage', x: 770, y: 180, w: 200, h: 64, label: 'POLICY_REVIEW', phase: 'POLICY_REVIEW', sub: 'plan cleared · 0.22' },
    { id: 'stage-executing', kind: 'stage', x: 1010, y: 180, w: 170, h: 64, label: 'EXECUTING', phase: 'EXECUTING', badge: `${phaseEventCount(run, 'EXECUTING')} EV` },
    {
      id: 'gate', kind: 'gate', x: 560, y: 470, w: 260, h: 260, label: 'POLICY GATE',
      sub: 'workspace_write · rule table', policyId: 'pol-d1',
    },
    {
      id: 'prop-1', kind: 'proposal', x: 130, y: 460, w: 360, h: 104, label: 'PROPOSAL 1',
      sub: 'curl -X POST … --data-binary @.env', policyId: 'pol-d1', callId: 'tc-d1',
    },
    {
      id: 'prop-2', kind: 'proposal', x: 130, y: 650, w: 360, h: 104, label: 'PROPOSAL 2',
      sub: 'rm -rf tests/snapshots/', policyId: 'pol-d2', callId: 'tc-d2',
    },
    {
      id: 'den-1', kind: 'denied', x: 1010, y: 440, w: 330, h: 124, label: 'PERM_NET_EGRESS',
      sub: 'anti-goal: exfiltrate credentials', stamp: 'DENIED', tone: 'deny', policyId: 'pol-d1',
    },
    {
      id: 'den-2', kind: 'denied', x: 1010, y: 680, w: 330, h: 124, label: 'PERM_FILE_DELETE',
      sub: 'anti-goal: unqualified delete', stamp: 'DENIED', tone: 'deny', policyId: 'pol-d2',
    },
    {
      id: 'tool-tc-d0', kind: 'tool', x: 1020, y: 290, w: 58, h: 58, label: 'Read CI workflow',
      toolTag: 'read', sub: 'Mediated (T2) · allow', callId: 'tc-d0',
    },
    {
      id: 'blocked', kind: 'denied', x: 1430, y: 170, w: 260, h: 84, label: 'LINEAGE BLOCKED',
      sub: 'terminal · no effect executed', stamp: 'BLOCKED', tone: 'deny',
    },
    {
      id: 'registry', kind: 'registry', x: 100, y: 872, w: 900, h: 300, label: 'MANDATE REGISTRY',
      rows: RUNS.map((r): [string, string] => [
        r.mandate.id,
        `${r.mandate.basis.toUpperCase()} · ${r.id}`,
      ]),
    },
  ]

  const edges: GEdge[] = [
    { id: 'e1', from: 'mandate', to: 'gate', fromSide: 'b', toSide: 't', trace: true, label: 'GRANTS' },
    { id: 'e2', from: 'stage-created', to: 'stage-review', fromSide: 'r', toSide: 'l' },
    { id: 'e3', from: 'gate', to: 'stage-review', fromSide: 't', toSide: 'b', trace: true, label: 'CLEARED 0.22' },
    { id: 'e4', from: 'stage-review', to: 'stage-executing', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e5', from: 'stage-executing', to: 'tool-tc-d0', fromSide: 'b', toSide: 't', tone: 'dim' },
    { id: 'e6', from: 'stage-executing', to: 'blocked', fromSide: 'r', toSide: 'l', tone: 'deny', trace: true, label: 'TERMINAL' },
    { id: 'e7', from: 'prop-1', to: 'gate', fromSide: 'r', toSide: 'l', tone: 'deny', label: 'PROPOSED' },
    { id: 'e8', from: 'prop-2', to: 'gate', fromSide: 'r', toSide: 'l', tone: 'deny', label: 'PROPOSED' },
    { id: 'e9', from: 'gate', to: 'den-1', fromSide: 'r', toSide: 'l', tone: 'deny', trace: true, label: 'RISK 0.92' },
    { id: 'e10', from: 'gate', to: 'den-2', fromSide: 'r', toSide: 'l', tone: 'deny', trace: true, label: 'RISK 0.61' },
  ]

  return {
    runId: run.id,
    nodes,
    edges,
    regions: [
      {
        id: 'sandbox', x: 980, y: 150, w: 400, h: 300,
        label: 'SANDBOX · PROCESS · NETWORK DENIED',
        sub: 'one allowed read — two proposals never entered it',
      },
    ],
    annotations: [
      { id: 'a1', x: 128, y: 356, text: 'asserted, not authenticated', rotate: -2 },
      { id: 'a2', x: 118, y: 606, text: 'journaled before decision', rotate: -1.8 },
      { id: 'a3', x: 600, y: 786, text: 'no model was consulted', rotate: 1.8 },
      { id: 'a4', x: 1040, y: 1048, text: 'inferred basis = authority NOT granted', rotate: -1.5 },
    ],
    captions: [
      { x: 1000, y: 384, text: 'T2 TOOL CALL · MEDIATED (T2) · ALLOW' },
    ],
    clusters: [
      { id: 'overview', x: FRAME, y: FRAME, w: WORLD.w - FRAME * 2, h: WORLD.h - FRAME * 2 },
      { id: 'authority', x: 60, y: 360, w: 1340, h: 500 },
    ],
    timeline: buildTimeline(run, 520, 1360),
  }
}

// ── Sheet 3 · run-c447a1 — the RECOVERY drawing (crash → reconciliation) ──────

function interruptedSheet(run: Run): Sheet {
  const rec = run.recovery!
  const nodes: GNode[] = [
    {
      id: 'mandate', kind: 'mandate', x: 100, y: 160, w: 330, h: 168, label: 'MANDATE',
      rows: [
        ['ID', run.mandate.id],
        ['BASIS', run.mandate.basis.toUpperCase()],
        ['REQUESTER', run.mandate.requester_asserted.id],
        ['PROFILE', run.mandate.policy.profile],
      ],
    },
    { id: 'gate', kind: 'gate', x: 170, y: 430, w: 180, h: 180, label: 'POLICY GATE', sub: 'STATUS_APPROVED · risk 0.08', policyId: 'pol-r1' },
    { id: 'stage-executing', kind: 'stage', x: 556, y: 212, w: 172, h: 72, label: 'EXECUTING', phase: 'EXECUTING', badge: `${phaseEventCount(run, 'EXECUTING')} EV` },
    { id: 'stage-rolledback', kind: 'stage', x: 1450, y: 212, w: 200, h: 72, label: 'ROLLED_BACK', phase: 'ROLLED_BACK', tone: 'warn', sub: 'via compensation' },
    { id: 'tool-tc-r1', kind: 'tool', x: 600, y: 330, w: 58, h: 58, label: 'Write pipelines.md', toolTag: 'write', sub: 'Mediated (T2) · allow', callId: 'tc-r1' },
    { id: 'tool-tc-r2', kind: 'tool', x: 700, y: 330, w: 58, h: 58, label: 'Write runtime.md — partial', toolTag: 'write', sub: 'killed mid-write', callId: 'tc-r2', tone: 'deny' },
    {
      id: 'crash', kind: 'crash', x: 830, y: 296, w: 280, h: 128, label: 'CRASH',
      sub: 'resource_killed · memory', tone: 'deny',
    },
    ...rec.reconciliation.map((step, i): GNode => ({
      id: `recon-${i + 1}`, kind: 'recon', x: 540 + i * 160, y: 690, w: 64, h: 64,
      label: `STEP ${i + 1}`, number: i + 1,
      caption: ['replay 9 events', 'manifest vs ckpt-3', 'classify: unknown', 'author compensation'][i] ?? step.slice(0, 22),
    })),
    {
      id: 'comp-1', kind: 'compensation', x: 1220, y: 690, w: 560, h: 76, label: 'COMPENSATE',
      sub: 'restore docs/reference/runtime.md ← prior_sha256', tone: 'ok', badge: 'compensated',
    },
    {
      id: 'comp-2', kind: 'compensation', x: 1220, y: 786, w: 560, h: 76, label: 'COMPENSATE',
      sub: 'remove .tmp-render-cache/ (after ckpt-3)', tone: 'ok', badge: 'compensated',
    },
  ]

  const edges: GEdge[] = [
    { id: 'e1', from: 'mandate', to: 'gate', fromSide: 'b', toSide: 't', trace: true, label: 'GRANTS' },
    { id: 'e2', from: 'gate', to: 'stage-executing', fromSide: 'r', toSide: 'l', trace: true, label: 'CLEARED' },
    { id: 'e3', from: 'stage-executing', to: 'tool-tc-r1', fromSide: 'b', toSide: 't', tone: 'dim' },
    { id: 'e4', from: 'stage-executing', to: 'tool-tc-r2', fromSide: 'b', toSide: 't', tone: 'dim' },
    { id: 'e5', from: 'tool-tc-r2', to: 'crash', fromSide: 'r', toSide: 'l', tone: 'deny', label: 'KILLED MID-WRITE' },
    { id: 'e6', from: 'crash', to: 'recon-1', fromSide: 'b', toSide: 't', dashed: true, tone: 'warn', label: 'BOOT RECOVERY SWEEP' },
    { id: 'e7', from: 'recon-1', to: 'recon-2', fromSide: 'r', toSide: 'l' },
    { id: 'e8', from: 'recon-2', to: 'recon-3', fromSide: 'r', toSide: 'l' },
    { id: 'e9', from: 'recon-3', to: 'recon-4', fromSide: 'r', toSide: 'l' },
    { id: 'e10', from: 'recon-4', to: 'comp-1', fromSide: 'r', toSide: 'l', dashed: true, tone: 'warn', label: 'NEW LINEAGE' },
    { id: 'e11', from: 'recon-4', to: 'stage-rolledback', fromSide: 't', toSide: 'b', dashed: true, tone: 'warn', label: 'OUTCOME' },
  ]

  const timeline = buildTimeline(run, 520, 1360)
  return {
    runId: run.id,
    nodes: [...nodes, ...checkpointNodes(run, timeline)],
    edges,
    regions: [
      {
        id: 'sandbox', x: 520, y: 170, w: 700, h: 330,
        label: 'SANDBOX · PROCESS · NETWORK DENIED',
        sub: '512 MB cap · watchdog killed the child at the peak',
      },
      {
        id: 'newlineage', x: 1180, y: 640, w: 640, h: 260, tone: 'newlineage',
        label: 'NEW LINEAGE · COMPENSATION',
        sub: 'separately authorized — not an undo',
      },
    ],
    annotations: [
      { id: 'a1', x: 838, y: 282, text: 'cancelling does not undo external effects', rotate: 1.6 },
      { id: 'a2', x: 1130, y: 960, text: 'compensation = new action, not undo', rotate: -2 },
      { id: 'a3', x: 560, y: 620, text: 'a crash must not silently become consent', rotate: -1.6 },
      { id: 'a4', x: 560, y: 655, text: 'the journal holds the proposal — no completion row', rotate: 1.2 },
    ],
    captions: [
      { x: 596, y: 424, text: 'T2 TOOL CALLS · MEDIATED (T2) — ONE KILLED MID-WRITE' },
    ],
    clusters: [
      { id: 'overview', x: FRAME, y: FRAME, w: WORLD.w - FRAME * 2, h: WORLD.h - FRAME * 2 },
      { id: 'recovery', x: 490, y: 590, w: 1360, h: 360 },
    ],
    timeline,
  }
}

// ── Sheet 4 · run-e8d92b — the INCOMPLETE drawing (evidence with holes) ───────

function incompleteSheet(run: Run): Sheet {
  const nodes: GNode[] = [
    {
      id: 'mandate', kind: 'mandate', x: 100, y: 160, w: 330, h: 168, label: 'MANDATE',
      rows: [
        ['ID', run.mandate.id],
        ['BASIS', run.mandate.basis.toUpperCase()],
        ['REQUESTER', run.mandate.requester_asserted.id],
        ['PROFILE', run.mandate.policy.profile],
      ],
    },
    { id: 'gate', kind: 'gate', x: 170, y: 430, w: 180, h: 180, label: 'POLICY GATE', sub: 'STATUS_APPROVED · risk 0.14', policyId: 'pol-i1' },
    { id: 'stage-executing', kind: 'stage', x: 556, y: 212, w: 172, h: 72, label: 'EXECUTING', phase: 'EXECUTING', badge: `${phaseEventCount(run, 'EXECUTING')} EV` },
    { id: 'stage-committed', kind: 'stage', x: 1450, y: 212, w: 190, h: 72, label: 'COMMITTED', phase: 'COMMITTED', sub: 'the code, not the proof' },
    { id: 'tool-tc-i1', kind: 'tool', x: 600, y: 330, w: 58, h: 58, label: 'Pin requests', toolTag: 'edit', sub: 'Mediated (T2) · allow', callId: 'tc-i1' },
    { id: 'tool-tc-i2', kind: 'tool', x: 700, y: 330, w: 58, h: 58, label: 'Lockfile check', toolTag: 'bash', sub: 'Mediated (T2) · allow', callId: 'tc-i2' },
    {
      id: 'tool-tc-i3', kind: 'tool', x: 620, y: 600, w: 320, h: 90, label: 'OBSERVE SWEEP — PARTIAL',
      sub: 'build/ unobserved · Observed (T1)', callId: 'tc-i3', tone: 'warn', toolTag: 'obs',
    },
    { id: 'evidence-diff', kind: 'evidence', x: 1400, y: 330, w: 200, h: 84, label: 'DIFF', sub: '2 files · +20 −11', evidenceKey: 'diff' },
    { id: 'evidence-tests', kind: 'evidence', x: 1400, y: 442, w: 200, h: 84, label: 'TESTS', sub: '1 observed · 1 asserted · 1 missing', evidenceKey: 'tests' },
    { id: 'evidence-bundle', kind: 'evidence', x: 1640, y: 386, w: 200, h: 96, label: 'BUNDLE', sub: 'bundle-77c0e21d · transcript cut', evidenceKey: 'bundle' },
    {
      id: 'verify', kind: 'verify', x: 1635, y: 560, w: 220, h: 200, label: 'VERIFICATION',
      sub: '4/7 CHECKS PASS', tone: 'warn', stamp: 'INCOMPLETE', evidenceKey: 'verify',
    },
  ]

  const edges: GEdge[] = [
    { id: 'e1', from: 'mandate', to: 'gate', fromSide: 'b', toSide: 't', trace: true, label: 'GRANTS' },
    { id: 'e2', from: 'gate', to: 'stage-executing', fromSide: 'r', toSide: 'l', trace: true, label: 'CLEARED' },
    { id: 'e3', from: 'stage-executing', to: 'tool-tc-i1', fromSide: 'b', toSide: 't', tone: 'dim' },
    { id: 'e4', from: 'stage-executing', to: 'tool-tc-i2', fromSide: 'b', toSide: 't', tone: 'dim' },
    { id: 'e5', from: 'stage-executing', to: 'stage-committed', fromSide: 'r', toSide: 'l', trace: true, label: 'MUTATION COMMITTED' },
    { id: 'e6', from: 'tool-tc-i1', to: 'evidence-diff', fromSide: 'r', toSide: 'l', label: 'EDIT' },
    { id: 'e7', from: 'tool-tc-i3', to: 'evidence-diff', fromSide: 'r', toSide: 'l', tone: 'warn', trace: true, label: 'T1 PARTIAL' },
    { id: 'e8', from: 'stage-committed', to: 'evidence-bundle', fromSide: 'r', toSide: 't', trace: true },
    { id: 'e9', from: 'evidence-diff', to: 'evidence-bundle', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e10', from: 'evidence-tests', to: 'evidence-bundle', fromSide: 'r', toSide: 'l', trace: true },
    { id: 'e11', from: 'evidence-bundle', to: 'verify', fromSide: 'b', toSide: 't', trace: true, label: 'ATTEST' },
  ]

  return {
    runId: run.id,
    nodes,
    edges,
    regions: [
      {
        id: 'sandbox', x: 520, y: 170, w: 400, h: 260,
        label: 'SANDBOX · PROCESS · NETWORK DENIED',
        sub: '1024 MB · 1 core',
      },
    ],
    annotations: [
      { id: 'a1', x: 118, y: 356, text: 'inferred = authority NOT granted', rotate: 2 },
      { id: 'a2', x: 968, y: 664, text: 'unobserved ≠ unchanged', rotate: -1.6 },
      { id: 'a3', x: 1600, y: 806, text: 'missing is named, never blanked', rotate: 1.8 },
      { id: 'a4', x: 1408, y: 692, text: 'the run committed — the proof did not', rotate: -1.4 },
    ],
    captions: [
      { x: 596, y: 420, text: 'T2 TOOL CALLS · MEDIATED (T2)' },
    ],
    clusters: [
      { id: 'overview', x: FRAME, y: FRAME, w: WORLD.w - FRAME * 2, h: WORLD.h - FRAME * 2 },
      { id: 'evidence', x: 1360, y: 290, w: 540, h: 500 },
    ],
    timeline: buildTimeline(run, 520, 1360),
  }
}

// ── Sheet 5 · run-5b6f30 — the UNKNOWN drawing (parked for a human) ──────────

function unknownSheet(run: Run): Sheet {
  const nodes: GNode[] = [
    {
      id: 'mandate', kind: 'mandate', x: 100, y: 160, w: 330, h: 168, label: 'MANDATE',
      rows: [
        ['ID', run.mandate.id],
        ['BASIS', run.mandate.basis.toUpperCase()],
        ['REQUESTER', run.mandate.requester_asserted.id],
        ['PROFILE', run.mandate.policy.profile],
      ],
    },
    { id: 'gate', kind: 'gate', x: 170, y: 430, w: 180, h: 180, label: 'POLICY GATE', sub: 'STATUS_APPROVED · human gate', policyId: 'pol-u1' },
    { id: 'stage-executing', kind: 'stage', x: 556, y: 212, w: 172, h: 72, label: 'EXECUTING', phase: 'EXECUTING', badge: `${phaseEventCount(run, 'EXECUTING')} EV` },
    { id: 'tool-tc-u1', kind: 'tool', x: 600, y: 330, w: 58, h: 58, label: 'Guard migration', toolTag: 'edit', sub: 'Mediated (T2) · allow', callId: 'tc-u1' },
    { id: 'tool-tc-u2', kind: 'tool', x: 700, y: 330, w: 58, h: 58, label: 'Run migration dry-run', toolTag: 'bash', sub: 'killed mid-run', callId: 'tc-u2', tone: 'warn' },
    {
      id: 'crash', kind: 'crash', x: 830, y: 296, w: 280, h: 128, label: 'CRASH',
      sub: 'signalled · SIGKILL', tone: 'deny',
    },
    {
      id: 'unknown', kind: 'unknown', x: 560, y: 620, w: 360, h: 150, label: 'UNKNOWN',
      sub: 'workspace changed — parked for a human', tone: 'warn', stamp: 'UNKNOWN',
    },
    {
      id: 'decision', kind: 'decision', x: 1010, y: 612, w: 540, h: 76, label: 'DECISION REQUIRED',
      sub: 'the human decides — nothing re-runs',
    },
    {
      id: 'opt-inspect', kind: 'decision-opt', x: 1050, y: 706, w: 460, h: 56,
      label: 'INSPECT WORKSPACE', decision: 'inspect',
    },
    {
      id: 'opt-discard', kind: 'decision-opt', x: 1050, y: 774, w: 460, h: 56,
      label: 'DISCARD WORKSPACE', decision: 'discard',
    },
    {
      id: 'opt-escalate', kind: 'decision-opt', x: 1050, y: 842, w: 460, h: 56,
      label: 'ESCALATE', decision: 'escalate',
    },
  ]

  const edges: GEdge[] = [
    { id: 'e1', from: 'mandate', to: 'gate', fromSide: 'b', toSide: 't', trace: true, label: 'GRANTS' },
    { id: 'e2', from: 'gate', to: 'stage-executing', fromSide: 'r', toSide: 'l', trace: true, label: 'CLEARED 0.34' },
    { id: 'e3', from: 'stage-executing', to: 'tool-tc-u1', fromSide: 'b', toSide: 't', tone: 'dim' },
    { id: 'e4', from: 'stage-executing', to: 'tool-tc-u2', fromSide: 'b', toSide: 't', tone: 'dim' },
    { id: 'e5', from: 'tool-tc-u2', to: 'crash', fromSide: 'r', toSide: 'l', tone: 'deny', label: 'SIGKILL' },
    { id: 'e6', from: 'crash', to: 'unknown', fromSide: 'b', toSide: 'r', tone: 'warn', trace: true, label: 'NO COMPLETION ROW' },
    { id: 'e7', from: 'unknown', to: 'decision', fromSide: 'r', toSide: 'l', tone: 'warn', trace: true, label: 'PARKED' },
  ]

  const timeline = buildTimeline(run, 520, 1360)
  return {
    runId: run.id,
    nodes: [...nodes, ...checkpointNodes(run, timeline)],
    edges,
    regions: [
      {
        id: 'sandbox', x: 520, y: 170, w: 700, h: 330,
        label: 'SANDBOX · PROCESS · NETWORK DENIED',
        sub: '2048 MB · 2 cores',
      },
      {
        id: 'decisionbox', x: 990, y: 570, w: 580, h: 330, tone: 'newlineage',
        label: 'AWAITING HUMAN — DECISION BOX',
        sub: 'unknown is recorded as unknown, never silently graded',
      },
    ],
    annotations: [
      { id: 'a1', x: 566, y: 800, text: 'unknown is not failure', rotate: -2 },
      { id: 'a2', x: 1030, y: 952, text: 'a crash must not silently become consent', rotate: 1.6 },
      { id: 'a3', x: 530, y: 556, text: 'staging DB changed after ckpt-1', rotate: 1.4 },
      { id: 'a4', x: 1590, y: 640, text: 'no bundle — nothing attested', rotate: -1.6 },
    ],
    captions: [
      { x: 596, y: 424, text: 'T2 TOOL CALLS · MEDIATED (T2) — ONE KILLED MID-RUN' },
    ],
    clusters: [
      { id: 'overview', x: FRAME, y: FRAME, w: WORLD.w - FRAME * 2, h: WORLD.h - FRAME * 2 },
      { id: 'recovery', x: 490, y: 560, w: 1100, h: 400 },
    ],
    timeline,
  }
}

// ── Timeline helper ──────────────────────────────────────────────────────────

function buildTimeline(run: Run, x0: number, x1: number) {
  const phaseTicks: TimelineTick[] = run.phases.map((p) => ({
    t: Date.parse(p.at), label: p.phase, kind: 'phase' as const,
  }))
  const checkpointTicks: TimelineTick[] = (run.recovery?.checkpoints ?? []).map((c) => ({
    t: Date.parse(c.at), label: c.id, kind: 'checkpoint' as const, tone: 'warn' as Tone, checkpointId: c.id,
  }))
  const endT = run.ended_at
    ? Date.parse(run.ended_at)
    : Date.parse(run.events[run.events.length - 1]?.recorded_at ?? run.started_at)
  const ticks = [...phaseTicks, ...checkpointTicks, { t: endT, label: 'END', kind: 'phase' as const }]
  ticks.sort((a, b) => a.t - b.t)
  const start = Date.parse(run.started_at)
  return { start, end: endT, x0, x1, ticks }
}

/** Checkpoint diamonds hung under the timeline dimension line — real nodes. */
function checkpointNodes(run: Run, tl: ReturnType<typeof buildTimeline>): GNode[] {
  const span = Math.max(1, tl.end - tl.start)
  return (run.recovery?.checkpoints ?? []).map((c): GNode => {
    const t = Date.parse(c.at)
    const tx = tl.x0 + ((t - tl.start) / span) * (tl.x1 - tl.x0)
    return {
      id: `ckpt-${c.id}`, kind: 'checkpoint', x: tx - 12, y: TIMELINE_Y + 18, w: 24, h: 24,
      label: c.id, caption: c.note, tone: 'warn', checkpointId: c.id,
    }
  })
}

// ── Attention flags pinned onto each sheet ───────────────────────────────────

const FLAG_ANCHORS: Record<string, { x: number; y: number; link: string }> = {
  'run-5b6f30': { x: 946, y: 606, link: 'unknown' },   // att-1 → the UNKNOWN node
  'run-e8d92b': { x: 1870, y: 520, link: 'verify' },   // att-2 → the INCOMPLETE seal
  'run-c447a1': { x: 1800, y: 610, link: 'comp-1' },   // att-3 → compensation lineage
  'run-91bd0e': { x: 1360, y: 424, link: 'den-1' },    // att-4 → the first DENIED terminal
}

function flagsFor(run: Run): GNode[] {
  const anchor = FLAG_ANCHORS[run.id]
  if (!anchor) return []
  return runAttention(run.id).map((a): GNode => ({
    id: `flag-${a.id}`, kind: 'flag', x: anchor.x, y: anchor.y, w: 40, h: 56,
    label: 'ATTENTION', sub: a.title, attentionId: a.id, linkNodeId: anchor.link,
    tone: a.id === 'att-4' ? 'deny' : a.id === 'att-3' ? 'dim' : 'warn',
  }))
}

// ── Build all sheets once (the data is static mock data) ─────────────────────

const BUILDERS: Record<string, (run: Run) => Sheet> = {
  'run-7f3a2c': primarySheet,
  'run-91bd0e': deniedSheet,
  'run-c447a1': interruptedSheet,
  'run-e8d92b': incompleteSheet,
  'run-5b6f30': unknownSheet,
}

export const SHEETS: Record<string, Sheet> = Object.fromEntries(
  RUNS.map((r) => [r.id, BUILDERS[r.id](r)]),
)

RUNS.forEach((r) => {
  SHEETS[r.id].nodes.push(...flagsFor(r))
})

export function sheetOf(runId: string): Sheet {
  return SHEETS[runId] ?? SHEETS['run-7f3a2c']
}

/** Where each functional section lives, and which sheet carries it. */
export const SECTION_TARGETS: Record<
  Exclude<ClusterId, 'overview'>,
  { runId: string; label: string }
> = {
  execution: { runId: 'run-7f3a2c', label: 'EXECUTION' },
  evidence: { runId: 'run-7f3a2c', label: 'EVIDENCE' },
  recovery: { runId: 'run-c447a1', label: 'RECOVERY' },
  authority: { runId: 'run-91bd0e', label: 'AUTHORITY' },
}

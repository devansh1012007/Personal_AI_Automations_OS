// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — the thread model
//
// The runtime as a conversation you can audit. This module composes the seeded
// scenario (5 runs + aggregates) into messenger threads: one thread per run,
// plus two ambient threads the agent opens itself (a morning digest and
// attention pings). Every message is derived from the data — events, tool
// calls, policy decisions, evidence bundles and recovery records. Agent turns
// cite the event ids they cover; nothing here is invented.
// ─────────────────────────────────────────────────────────────────────────────

import type {
  AttentionItem,
  EvidenceBundle,
  PolicyDecisionRecord,
  Run,
  ToolCall,
} from '../../data/types'
import { AGENTS, ATTENTION, RUNS, WORKSPACES } from '../../data/scenario'

// ── Message model ───────────────────────────────────────────────────────────

export interface SysMsg {
  kind: 'sys'
  id: string
  at: string
  text: string
}

export interface UserMsg {
  kind: 'user'
  id: string
  at: string
  text: string
  meta?: string
}

export interface AgentMsg {
  kind: 'agent'
  id: string
  at: string
  text: string
  /** Mono citation line — the event ids this turn covers. */
  cite: string
  tools?: ToolCall[]
  diff?: { label: string; body: string }
  digests?: { hash: string; label: string }[]
}

export interface PolicyMsg {
  kind: 'policy'
  id: string
  at: string
  rec: PolicyDecisionRecord
}

export interface RefusalMsg {
  kind: 'refusal'
  id: string
  at: string
  rec: PolicyDecisionRecord
}

export interface SealMsg {
  kind: 'seal'
  id: string
  at: string
  bundle: EvidenceBundle
}

export interface ApprovalSpec {
  id: string
  runId: string
  title: string
  body: string
  options?: string[]
  cite: string
  /** A decision already recorded in the seeded bundle (primary run). */
  seeded?: { decision: 'approved'; by: string; at: string; note: string }
}

export interface ApprovalMsg {
  kind: 'approval'
  id: string
  at: string
  spec: ApprovalSpec
}

export interface FoldMsg {
  kind: 'fold'
  id: string
  at: string
  title: string
  items: AttentionItem[]
}

export interface PingMsg {
  kind: 'ping'
  id: string
  at: string
  item: AttentionItem
  cite: string
}

export interface GapMsg {
  kind: 'gap'
  id: string
  at: string
  label: string
}

export type Msg =
  | SysMsg
  | UserMsg
  | AgentMsg
  | PolicyMsg
  | RefusalMsg
  | SealMsg
  | ApprovalMsg
  | FoldMsg
  | PingMsg
  | GapMsg

// ── Thread model ────────────────────────────────────────────────────────────

export type StatusTone = 'good' | 'warn' | 'bad' | 'idle'

export interface Thread {
  id: string
  kind: 'run' | 'ambient'
  runId?: string
  /** Rail title — mono run id for runs, plain title for ambient threads. */
  title: string
  label: string
  preview: string
  status: string
  statusTone: StatusTone
  unread: number
  unreadTone: 'critical' | 'warning' | 'info'
  lastAt: string
  messages: Msg[]
}

// ── Presence (the orb follows the selected thread) ──────────────────────────

export interface PresenceState {
  word: string
  tone: StatusTone
  line: string
}

const PRESENCE: Record<string, PresenceState> = {
  'run-7f3a2c': {
    word: 'completed',
    tone: 'good',
    line: 'run-7f3a2c committed and VERIFIED — the agent is done; the seal is on the record.',
  },
  'run-91bd0e': {
    word: 'blocked',
    tone: 'bad',
    line: 'run-91bd0e blocked by rule — terminal. Nothing is executing.',
  },
  'run-c447a1': {
    word: 'awaiting human',
    tone: 'warn',
    line: 'run-c447a1 rolled back via compensation — your acknowledgement is pending.',
  },
  'run-e8d92b': {
    word: 'awaiting human',
    tone: 'warn',
    line: 'run-e8d92b committed, but the bundle graded INCOMPLETE — review pending.',
  },
  'run-5b6f30': {
    word: 'awaiting human',
    tone: 'warn',
    line: 'run-5b6f30 parked — nothing re-runs until a human decides.',
  },
  digest: {
    word: 'idle',
    tone: 'idle',
    line: 'Idle — the agent watches the ledger and speaks when policy needs a human.',
  },
  pings: {
    word: 'idle',
    tone: 'idle',
    line: 'Idle — 4 attention items on record, 1 of them critical.',
  },
}

export function presenceOf(thread: Thread): PresenceState {
  return PRESENCE[thread.id] ?? PRESENCE.digest
}

// ── Helpers ─────────────────────────────────────────────────────────────────

const run = (id: string): Run => RUNS.find((r) => r.id === id) as Run

const attentionFor = (runId: string): AttentionItem[] => ATTENTION.filter((a) => a.run_id === runId)

/** Mandate meta line for the user's instruction bubble. */
const mandateMeta = (r: Run): string =>
  `${r.mandate.id} · ${r.mandate.basis} · ${r.mandate.scope.permission_mode} · ` +
  `${r.mandate.scope.budget.tokens.toLocaleString('en-US')} tokens / ` +
  `${r.mandate.scope.budget.wall_clock_minutes} min`

let uid = 0
const nextId = (p: string): string => `${p}-${(uid += 1)}`

// ── Run threads ─────────────────────────────────────────────────────────────

function primaryThread(r: Run): Thread {
  const bundle = r.bundle as EvidenceBundle
  const messages: Msg[] = [
    {
      kind: 'sys',
      id: nextId('sys'),
      at: r.started_at,
      text: `Seeded conversation — composed from ${r.events.length} ledger events of ${r.id}. Mock data, no runtime connected.`,
    },
    {
      kind: 'user',
      id: nextId('u'),
      at: '2026-12-11T09:41:07Z',
      text: r.task.goal,
      meta: mandateMeta(r),
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T09:41:26Z',
      text:
        `Mandate ${r.mandate.id} accepted — explicit basis, requester ` +
        `${r.mandate.requester_asserted.id} (identity assurance: asserted). ` +
        'Context packet assembled: 14 files, 3 memory facts, 1 prior run reference.\n\n' +
        'I compiled a 5-step plan: reproduce → fix client → migrate calls → test → attest.',
      cite: 'events 1–5',
    },
    {
      kind: 'policy',
      id: nextId('pol'),
      at: '2026-12-11T09:41:27Z',
      rec: r.policy[0],
    },
    {
      kind: 'policy',
      id: nextId('pol'),
      at: '2026-12-11T09:41:31Z',
      rec: r.policy[1],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T09:42:19Z',
      text:
        'Execution started in the sandbox — subprocess backend, PROCESS isolation, network denied. ' +
        'I read reconcile.py first, then reproduced the flake: 2 failing, exit 1. It failed deterministically, seed pinned.',
      cite: 'events 6–11',
      tools: [r.toolCalls[0], r.toolCalls[1]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T09:44:38Z',
      text:
        'I rewrote LedgerClient to the async interface — connect/close are coroutines now, request() split into request()/arequest() — ' +
        'and migrated the 3 reconciliation call sites. Pre and post digests are on each card.',
      cite: 'events 12–15',
      tools: [r.toolCalls[2], r.toolCalls[3]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T09:46:40Z',
      text:
        'The full suite passed — 39 passed, 0 failed, exit 0 — and ruff came back clean. ' +
        'The observer captured the workspace delta from the outside (T1): 4 changed files, worktree dirty, head unchanged.',
      cite: 'events 16–21',
      tools: [r.toolCalls[4], r.toolCalls[5]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T09:48:29Z',
      text:
        'Honest setback: the first validation pass refused my work — lint drift on line length in reconcile.py. ' +
        'I re-entered execution with a one-line fix and re-ran the suite: 39 passed again, exit 0.',
      cite: 'events 22–26',
      tools: [r.toolCalls[6], r.toolCalls[7]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T09:49:10Z',
      text:
        'Mutation committed — the workspace changes were accepted with owner and authority trail. ' +
        'The observe sweep re-confirmed the delta from outside the harness, and I built the attested bundle: ' +
        '6 sections, chain rooted at genesis, Ed25519-signed.',
      cite: 'events 27–29',
      tools: [r.toolCalls[8]],
      digests: [{ hash: bundle.chain_root, label: 'chain_root' }],
    },
    {
      kind: 'seal',
      id: nextId('seal'),
      at: bundle.verification.verified_at,
      bundle,
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T09:49:31Z',
      text:
        'The offline verifier ran all 7 checks — state VERIFIED, exit 0. ' +
        `One honest caveat stays on the record: ${r.caveat}`,
      cite: 'event 30',
    },
    {
      kind: 'approval',
      id: nextId('apr'),
      at: bundle.approvals[0].recorded_at,
      spec: {
        id: 'apr-primary',
        runId: r.id,
        title: 'Diff review — async migration',
        body: bundle.approvals[0].note,
        cite: 'bundle approvals section · asserted approver',
        seeded: {
          decision: 'approved',
          by: `${bundle.approvals[0].approver_asserted.kind}:${bundle.approvals[0].approver_asserted.id}`,
          at: bundle.approvals[0].recorded_at,
          note: 'Recorded in the bundle’s approvals section — an asserted approver, like every requester here.',
        },
      },
    },
  ]
  return {
    id: r.id,
    kind: 'run',
    runId: r.id,
    title: r.id,
    label: r.label,
    preview: 'Committed and VERIFIED — 39 tests, sealed bundle, one caveat.',
    status: r.status,
    statusTone: 'good',
    unread: 0,
    unreadTone: 'info',
    lastAt: '2026-12-11T10:02:00Z',
    messages,
  }
}

function deniedThread(r: Run): Thread {
  const messages: Msg[] = [
    {
      kind: 'sys',
      id: nextId('sys'),
      at: r.started_at,
      text: `Seeded conversation — composed from ${r.events.length} ledger events of ${r.id}. Mock data, no runtime connected.`,
    },
    {
      kind: 'user',
      id: nextId('u'),
      at: '2026-12-11T13:12:40Z',
      text: r.task.goal,
      meta: mandateMeta(r),
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T13:13:30Z',
      text:
        'Mandate M-0422 accepted. The plan cleared at risk 0.22 — secret-adjacent, but the read-only steps ' +
        'needed no human gate. I read the CI workflow first; allowed, inside the workspace.',
      cite: 'events 1–4',
      tools: [r.toolCalls[0]],
    },
    {
      kind: 'refusal',
      id: nextId('ref'),
      at: '2026-12-11T13:14:02Z',
      rec: r.policy[0],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T13:14:03Z',
      text:
        'Policy refused my next proposal before execution — no model was consulted. ' +
        'A security violation was recorded: the command chained a secret-file read (.env) with an outbound POST. ' +
        'The proposal is in the ledger; the effect never happened.',
      cite: 'events 5–7',
    },
    {
      kind: 'refusal',
      id: nextId('ref'),
      at: '2026-12-11T13:15:20Z',
      rec: r.policy[1],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-11T13:15:21Z',
      text:
        'The rm -rf proposal was denied too — PERM_FILE_DELETE is not granted by workspace_write; unqualified ' +
        'deletes never execute (ADR-0035). A second denied proposal blocks the lineage. Terminal.\n\n' +
        `Caveat on the record: ${r.caveat}`,
      cite: 'events 8–10',
    },
  ]
  return {
    id: r.id,
    kind: 'run',
    runId: r.id,
    title: r.id,
    label: r.label,
    preview: 'Denied by rule — exfiltration-shaped proposal, risk 0.92.',
    status: r.status,
    statusTone: 'bad',
    unread: attentionFor(r.id).length,
    unreadTone: 'warning',
    lastAt: '2026-12-11T13:15:21Z',
    messages,
  }
}

function interruptedThread(r: Run): Thread {
  const rec = r.recovery
  const messages: Msg[] = [
    {
      kind: 'sys',
      id: nextId('sys'),
      at: r.started_at,
      text: `Seeded conversation — composed from ${r.events.length} ledger events of ${r.id} and its recovery record. Mock data, no runtime connected.`,
    },
    {
      kind: 'user',
      id: nextId('u'),
      at: '2026-12-12T08:03:55Z',
      text: r.task.goal,
      meta: mandateMeta(r),
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-12T08:05:11Z',
      text:
        'Mandate M-0423 accepted; plan cleared at risk 0.08. I wrote docs/pipelines.md cleanly — ' +
        '2 sections, pre/post digests recorded.',
      cite: 'events 1–5',
      tools: [r.toolCalls[0]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-12T08:06:41Z',
      text:
        'Then the sandbox child was killed mid-write on docs/reference/runtime.md — memory peaked past the 512 MB cap. ' +
        'The journal holds the proposal and the pre-digest, but no completion row: the interruption state is unknown.',
      cite: 'events 6–7',
      tools: [r.toolCalls[1]],
    },
    {
      kind: 'gap',
      id: nextId('gap'),
      at: '2026-12-12T08:20:02Z',
      label: '13 minutes later — boot recovery sweep',
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-12T08:20:09Z',
      text:
        'The sweep replayed 9 events and compared the workspace against checkpoint ckpt-3: 1 partial file ' +
        '(runtime.md), 1 unexpected path (.tmp-render-cache/). The interrupted write was classified unknown — ' +
        'the sweep resumed nothing.',
      cite: 'events 8–9',
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-12T08:20:09Z',
      text:
        'Compensation was authored as a new lineage — not an undo, never history editing:\n' +
        '· restore docs/reference/runtime.md ← prior_sha256 (a91c…)\n' +
        '· remove .tmp-render-cache/ (created after ckpt-3)\n' +
        'Both actions compensated. AWAITING_HUMAN tasks are never auto-resumed — a crash must not silently become consent.',
      cite: 'events 8–9 · recovery record',
    },
    {
      kind: 'approval',
      id: nextId('apr'),
      at: '2026-12-12T08:20:09Z',
      spec: {
        id: 'apr-c447a1',
        runId: r.id,
        title: 'Recovery complete — acknowledge the compensation lineage',
        body: rec?.decision_note ?? '',
        cite: 'run-c447a1 · events 8–9',
      },
    },
  ]
  return {
    id: r.id,
    kind: 'run',
    runId: r.id,
    title: r.id,
    label: r.label,
    preview: 'Recovered via compensation — a new lineage, not undo.',
    status: r.status,
    statusTone: 'good',
    unread: attentionFor(r.id).length,
    unreadTone: 'info',
    lastAt: '2026-12-12T08:20:09Z',
    messages,
  }
}

function incompleteThread(r: Run): Thread {
  const bundle = r.bundle as EvidenceBundle
  const messages: Msg[] = [
    {
      kind: 'sys',
      id: nextId('sys'),
      at: r.started_at,
      text: `Seeded conversation — composed from ${r.events.length} ledger events of ${r.id}. Mock data, no runtime connected.`,
    },
    {
      kind: 'sys',
      id: nextId('sys'),
      at: '2026-12-12T11:47:05Z',
      text:
        'No explicit requester was recorded — mandate M-0424 basis is inferred. ' +
        'Inferred basis is recorded as evidence that authority was NOT explicitly granted.',
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-12T11:49:58Z',
      text:
        'Plan cleared at risk 0.14. I pinned requests to ">=2.31,<3" in pyproject.toml and refreshed the ' +
        'lockfile — uv lock --check exit 0, lockfile consistent.',
      cite: 'events 1–6',
      tools: [r.toolCalls[0], r.toolCalls[1]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-12T11:51:12Z',
      text:
        'Committed. But the observe sweep could not walk build/ — permission denied — so the manifest is incomplete. ' +
        '“No file changes” can never silently cover a subtree the observer never saw.',
      cite: 'events 7–8',
      tools: [r.toolCalls[2]],
    },
    {
      kind: 'seal',
      id: nextId('seal'),
      at: bundle.verification.verified_at,
      bundle,
    },
    {
      kind: 'approval',
      id: nextId('apr'),
      at: '2026-12-12T11:51:40Z',
      spec: {
        id: 'apr-e8d92b',
        runId: r.id,
        title: 'Human review requested — evidence graded INCOMPLETE',
        body: ATTENTION.find((a) => a.id === 'att-2')?.detail ?? '',
        cite: 'run-e8d92b · events 8–9',
      },
    },
  ]
  return {
    id: r.id,
    kind: 'run',
    runId: r.id,
    title: r.id,
    label: r.label,
    preview: 'Committed, but the bundle graded INCOMPLETE (exit 5).',
    status: r.status,
    statusTone: 'warn',
    unread: attentionFor(r.id).length,
    unreadTone: 'warning',
    lastAt: '2026-12-12T11:51:40Z',
    messages,
  }
}

function unknownThread(r: Run): Thread {
  const rec = r.recovery
  const messages: Msg[] = [
    {
      kind: 'sys',
      id: nextId('sys'),
      at: r.started_at,
      text: `Seeded conversation — composed from ${r.events.length} ledger events of ${r.id}. Mock data, no runtime connected.`,
    },
    {
      kind: 'user',
      id: nextId('u'),
      at: '2026-12-13T16:22:18Z',
      text: r.task.goal,
      meta: mandateMeta(r),
    },
    {
      kind: 'policy',
      id: nextId('pol'),
      at: '2026-12-13T16:22:21Z',
      rec: r.policy[0],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-13T16:24:02Z',
      text:
        'Mandate M-0425 accepted — ask_on_sensitive profile; migrations are sensitive. The plan cleared at ' +
        'risk 0.34 with the dry-run flag verified by pattern; the real migration would require a human gate. ' +
        'I asserted the dry-run guard at the top of the migration file.',
      cite: 'events 1–5',
      tools: [r.toolCalls[0]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-13T16:26:12Z',
      text:
        'The migration dry-run was proposed — journalled before decision — then the observe child was SIGKILLed ' +
        'mid-run (source of the signal unknown). No completion row. The staging ledger database changed after ' +
        'the last checkpoint: whether the dry-run mutated state is UNKNOWN.',
      cite: 'events 6–7',
      tools: [r.toolCalls[1]],
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-13T16:26:12Z',
      text:
        'The lineage is parked as UNKNOWN_OUTCOME — unknown is not failure, never error-red. Nothing re-runs: ' +
        'a crash must not silently become consent. The human decides: inspect the workspace, or discard it.',
      cite: 'events 7–8',
    },
    {
      kind: 'approval',
      id: nextId('apr'),
      at: '2026-12-13T16:26:12Z',
      spec: {
        id: 'apr-5b6f30',
        runId: r.id,
        title: 'Awaiting human attestation — run-5b6f30',
        body: rec?.decision_note ?? '',
        options: ['Inspect workspace', 'Discard workspace', 'Escalate'],
        cite: 'run-5b6f30 · event 8',
      },
    },
  ]
  return {
    id: r.id,
    kind: 'run',
    runId: r.id,
    title: r.id,
    label: r.label,
    preview: 'UNKNOWN_OUTCOME — parked for a human decision.',
    status: r.status,
    statusTone: 'warn',
    unread: attentionFor(r.id).length,
    unreadTone: 'critical',
    lastAt: '2026-12-13T16:26:12Z',
    messages,
  }
}

// ── Ambient threads ─────────────────────────────────────────────────────────

function digestThread(): Thread {
  // The three notifications folded during quiet hours: the warning and info
  // pings that arrived outside the current morning. The critical item stays
  // live in the digest body and the Attention pings thread.
  const folded = [ATTENTION[3], ATTENTION[2], ATTENTION[1]]
  const messages: Msg[] = [
    {
      kind: 'sys',
      id: nextId('sys'),
      at: '2026-12-14T07:00:00Z',
      text: 'Agent-authored thread — the digest is composed from the ledger, not typed by a human.',
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-14T07:00:00Z',
      text:
        'Morning digest. Five runs in the ledger across three workspaces; four roles on the roster. ' +
        'One item needs a human today.\n\n' +
        '· run-7f3a2c · committed — async migration verified; 39 tests, sealed bundle, self-asserted key.\n' +
        '· run-91bd0e · blocked — exfiltration-shaped proposal denied at risk 0.92; journaled before decision.\n' +
        '· run-c447a1 · recovered — memory-killed mid-write; compensation authored as a new lineage.\n' +
        '· run-e8d92b · incomplete — dependency pin committed; bundle graded INCOMPLETE (build/ unobserved).\n' +
        '· run-5b6f30 · unknown — dry-run SIGKILLed; staging DB changed; parked for a human.\n\n' +
        `Workspaces: ${WORKSPACES.map((w) => `${w.label} (${w.runs} run${w.runs === 1 ? '' : 's'})`).join(', ')}. ` +
        `Agents on roster: ${AGENTS.map((a) => a.role).join('; ')}.\n\n` +
        'Attention: 1 critical, 2 warnings, 1 info. The critical one is yours — run-5b6f30.',
      cite: 'ledger overview · 5 runs',
    },
    {
      kind: 'fold',
      id: nextId('fold'),
      at: '2026-12-14T07:00:00Z',
      title: 'Quiet hours 22:00–07:00 — 3 notifications folded',
      items: folded,
    },
    {
      kind: 'agent',
      id: nextId('a'),
      at: '2026-12-14T07:00:00Z',
      text:
        'Nothing else needs you today. The critical item (run-5b6f30) is parked and will not move without ' +
        'a human decision — unknown is not failure, and nothing re-runs.',
      cite: 'attention queue',
    },
  ]
  return {
    id: 'digest',
    kind: 'ambient',
    title: 'Morning digest',
    label: 'Agent-authored summary',
    preview: '5 runs, 3 workspaces, 1 critical attention item.',
    status: 'daily',
    statusTone: 'idle',
    unread: 0,
    unreadTone: 'info',
    lastAt: '2026-12-14T07:00:00Z',
    messages,
  }
}

const PING_CITES: Record<string, string> = {
  'att-1': 'run-5b6f30 · events 7–8',
  'att-2': 'run-e8d92b · events 8–9',
  'att-3': 'run-c447a1 · events 8–9',
  'att-4': 'run-91bd0e · events 5–10',
}

function pingsThread(): Thread {
  const messages: Msg[] = [
    {
      kind: 'sys',
      id: nextId('sys'),
      at: ATTENTION[0].at,
      text: 'Agent-authored thread — one message per attention item on the ledger.',
    },
    ...ATTENTION.map<Msg>((item) => ({
      kind: 'ping',
      id: nextId('ping'),
      at: item.at,
      item,
      cite: PING_CITES[item.id] ?? item.run_id ?? '',
    })),
  ]
  return {
    id: 'pings',
    kind: 'ambient',
    title: 'Attention pings',
    label: 'One message per attention item',
    preview: '4 items — 1 critical, 2 warnings, 1 info.',
    status: '4 open',
    statusTone: 'warn',
    unread: ATTENTION.length,
    unreadTone: 'warning',
    lastAt: ATTENTION[0].at,
    messages,
  }
}

// ── Registry ────────────────────────────────────────────────────────────────

export function buildThreads(): Thread[] {
  return [
    digestThread(),
    pingsThread(),
    primaryThread(run('run-7f3a2c')),
    deniedThread(run('run-91bd0e')),
    interruptedThread(run('run-c447a1')),
    incompleteThread(run('run-e8d92b')),
    unknownThread(run('run-5b6f30')),
  ]
}

/** Digest of the five runs for the overview intent and the drawer. */
export function runLines(): string[] {
  return RUNS.map((r) => `${r.id} · ${r.status} — ${r.summary.split('.')[0]}.`)
}

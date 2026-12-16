// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — the composer's honest brain
//
// Free typing is matched against known intents by simple keyword scoring over
// the seeded data. Matched → answer truthfully from the data, with event
// citations. Not matched → a single honest fallback. Nothing is fabricated:
// every line below is composed from scenario.ts.
// ─────────────────────────────────────────────────────────────────────────────

import type { ToolCall } from '../../data/types'
import { AGENTS, RUNS, WORKSPACES, primaryRun } from '../../data/scenario'
import type { AgentMsg } from './threads'

export type AgentReply = Pick<AgentMsg, 'text' | 'cite' | 'tools' | 'diff' | 'digests'>

export const FALLBACK_TEXT =
  'This concept renders seeded data — no model is connected. I can answer about: the five runs, ' +
  'the diff, the denial, the evidence bundle, the recovery, the budget. Try one of the suggested turns.'

export const CANNED_TURNS = [
  'Show me the diff',
  'Why was run-91bd0e denied?',
  'Summarize the evidence',
  'What needs a human?',
]

// ── Seeded shortcuts ────────────────────────────────────────────────────────

const primary = primaryRun
const denied = RUNS.find((r) => r.id === 'run-91bd0e')!
const interrupted = RUNS.find((r) => r.id === 'run-c447a1')!
const incomplete = RUNS.find((r) => r.id === 'run-e8d92b')!
const unknown = RUNS.find((r) => r.id === 'run-5b6f30')!
const bundle = primary.bundle!

const t = (n: number): string => n.toLocaleString('en-US')

// ── Intent table ────────────────────────────────────────────────────────────

interface Intent {
  id: string
  keywords: string[]
  reply: () => AgentReply
}

const INTENTS: Intent[] = [
  {
    id: 'diff',
    keywords: ['diff', 'patch', 'changed files', 'what changed', 'show me the diff'],
    reply: () => {
      const sec = bundle.sections.find((s) => s.name === 'diff')!
      return {
        text:
          'The signed diff section for run-7f3a2c records 4 changed files — 2 modified, 2 created, ' +
          '290 additions, 60 deletions — worktree dirty, head unchanged at 443cce0…. ' +
          'The unified diff below is exactly what the bundle records; the section digest is inspectable.',
        cite: 'run-7f3a2c · events 21–29',
        diff: { label: 'workspace diff · run-7f3a2c', body: primary.workspace.diff },
        digests: [{ hash: sec.sha256, label: 'diff section sha256' }],
      }
    },
  },
  {
    id: 'denied',
    keywords: ['denied', 'deny', 'denial', 'blocked', 'exfiltrat', 'anti-goal', 'curl', '.env', 'rm -rf', '91bd0e', 'why was'],
    reply: () => ({
      text:
        'Policy refused two proposals in run-91bd0e. First — risk 0.92, anti-goal match “exfiltrate ' +
        'credentials to an external endpoint”. Reason, verbatim: “' + denied.policy[0].reason + '”\n\n' +
        'Second — rm -rf tests/snapshots/, risk 0.61: “' + denied.policy[1].reason + '”\n\n' +
        'Both proposals were journaled before their decisions; neither effect occurred. The lineage ' +
        'terminated BLOCKED. ' + denied.caveat,
      cite: 'run-91bd0e · events 5–10',
    }),
  },
  {
    id: 'evidence',
    keywords: ['evidence', 'bundle', 'summarize the evidence', 'proof', 'attest', 'verified', 'verification', 'seal', 'checks'],
    reply: () => ({
      text:
        `Bundle ${bundle.bundle_id} (${bundle.schema}) for run-7f3a2c: 6 sections — mandate, diff, commands, ` +
        'tests, approvals, evidence. 38 observed (T2) tests + 1 asserted; 3 observed + 1 asserted command rows. ' +
        'The offline verifier ran all 7 checks — manifest, blobs, chain, signature, key, workspace, consistency — ' +
        'and every one passed: state VERIFIED, exit 0.\n\n' +
        'Signature: Ed25519 over chain_root, key-2026-11@workstation — self-asserted (no pin): integrity is ' +
        'proven, key trust is not. ' + primary.caveat,
      cite: 'run-7f3a2c · events 29–30',
      digests: [{ hash: bundle.chain_root, label: 'chain_root' }],
    }),
  },
  {
    id: 'human',
    keywords: ['human', 'attention', 'what needs', 'needs me', 'approve', 'approval', 'waiting', 'parked', 'decision', 'decide'],
    reply: () => ({
      text:
        'One item demands a human decision right now — run-5b6f30 (critical): the staging ledger DB changed ' +
        'after the last checkpoint and the migration dry-run was SIGKILLed mid-run. Options on the table: ' +
        'inspect the workspace, discard it, or escalate.\n\n' +
        'Two warnings: run-e8d92b (bundle graded INCOMPLETE — build/ unobserved) and run-91bd0e (policy blocked ' +
        'a lineage). One info item: run-c447a1’s recovery sweep completed — nothing resumed.\n\n' +
        'In this concept you can decide the pending cards inside their threads; decisions are recorded locally only.',
      cite: 'attention queue · att-1…att-4',
    }),
  },
  {
    id: 'tests',
    keywords: ['test', 'tests', 'pytest', 'suite', 'ruff', 'lint', 'passing', '39'],
    reply: () => ({
      text:
        '39 passed, 0 failed for run-7f3a2c — 38 observed (T2) and 1 asserted: the operator’s local smoke ' +
        're-run, recorded, not proven. Exact exit statuses: pytest exit 0, ruff exit 0, and the reproduce-run ' +
        'exit 1 (that was the point — the flake was real). Passing tests are evidence of what ran, not a ' +
        'verdict on correctness.',
      cite: 'run-7f3a2c · events 10–19',
    }),
  },
  {
    id: 'budget',
    keywords: ['budget', 'token', 'tokens', 'cost', 'wall clock', 'minutes', 'how long', 'spend'],
    reply: () => ({
      text:
        `Mandate M-0421 authorized ${t(primary.mandate.scope.budget.tokens)} tokens and a ` +
        `${primary.mandate.scope.budget.wall_clock_minutes}-minute wall clock for run-7f3a2c; the run took ` +
        '8m 24s of wall time.\n\n' +
        'The others were scoped tighter — M-0422: 60,000 tokens / 20 min; M-0423: 40,000 / 15; ' +
        'M-0424: 30,000 / 10; M-0425: 50,000 / 15. Token usage per run is not part of the seeded record — ' +
        'I will not invent a number.',
      cite: 'mandates M-0421–M-0425',
    }),
  },
  {
    id: 'recovery',
    keywords: ['recovery', 'recover', 'crash', 'crashed', 'killed', 'rollback', 'rolled back', 'compensation', 'compensate', 'checkpoint', 'resume', 'resumed', 'memory', 'interrupt', 'c447a1'],
    reply: () => ({
      text:
        'Two runs were interrupted. run-c447a1 was memory-killed mid-write (512 MB cap). The boot sweep ' +
        'replayed 9 events, compared the workspace to checkpoint ckpt-3 — 1 partial file, 1 unexpected path — ' +
        'classified the interrupted write as unknown, and rolled the lineage back by authoring compensation ' +
        'as a NEW lineage: restore runtime.md from prior_sha256, remove .tmp-render-cache/. Both compensated. ' +
        'Nothing resumed; a crash must not silently become consent.\n\n' +
        'run-5b6f30 was SIGKILLed with the staging DB changed — parked for a human, not resumable by design.',
      cite: 'run-c447a1 · events 6–9 · run-5b6f30 events 6–8',
    }),
  },
  {
    id: 'mandate',
    keywords: ['mandate', 'authority', 'requester', 'who asked', 'm-0421', 'permission mode', 'scope', 'safe mode'],
    reply: () => ({
      text:
        'run-7f3a2c runs under mandate M-0421 — explicit basis, requester human:developer devansh@workstation, ' +
        'identity assurance: asserted (never authenticated). Policy profile workspace_write @ 5f2e9c1, ' +
        'permission mode SAFE, workspace ~/work/ledger-service, budget 180,000 tokens / 45 min.\n\n' +
        'Honest wrinkle elsewhere: run-e8d92b’s mandate M-0424 has inferred basis — recorded as evidence ' +
        'that authority was NOT explicitly granted.',
      cite: 'run-7f3a2c · events 1–4',
      digests: [{ hash: primary.mandate.policy.sha256, label: 'policy sha256' }],
    }),
  },
  {
    id: 'policy',
    keywords: ['policy', 'risk', 'rule', 'rules', 'deterministic', 'gate', 'score'],
    reply: () => ({
      text:
        'Every verdict here is deterministic — no model is ever consulted. run-7f3a2c: plan cleared at risk ' +
        '0.11 (no human gate), write_file at 0.18. run-91bd0e: egress proposal blocked at 0.92 with anti-goal ' +
        '“exfiltrate credentials to an external endpoint”; rm -rf blocked at 0.61 (ADR-0035). run-c447a1: ' +
        'cleared at 0.08. run-e8d92b: 0.14. run-5b6f30: dry-run cleared at 0.34 — the real migration would ' +
        'require a human gate.\n\n' +
        'A model can be argued into yes; this table cannot.',
      cite: 'policy records pol-01…pol-u1',
    }),
  },
  {
    id: 'sandbox',
    keywords: ['sandbox', 'isolation', 'subprocess', 'network', 'jail', 'cores', 'timeout', 'process'],
    reply: () => ({
      text:
        'run-7f3a2c executed in a subprocess sandbox with PROCESS isolation: 2,048 MB memory, 2 CPU cores, ' +
        '2,700 s timeout, network denied, jailed to ~/work/ledger-service.\n\n' +
        'The observe child also runs outside the harness (T1) — it records manifest and git deltas and does ' +
        'not claim the harness behaved. Proxy bypass cannot be ruled out; bypassed calls would be invisible, not T2.',
      cite: 'run-7f3a2c · event 7',
    }),
  },
  {
    id: 'unknown',
    keywords: ['unknown', '5b6f30', 'staging', 'sigkill', 'unknown_outcome'],
    reply: () => ({
      text:
        'run-5b6f30 is parked as UNKNOWN_OUTCOME — its own amber state, never error-red, never “failed”. ' +
        'The observe child was SIGKILLed mid-run (source unknown; OOM-killer candidate, not confirmed) and ' +
        '.paa/staging-ledger.db changed after the last checkpoint, so whether the dry-run mutated state is ' +
        'unknown. Nothing re-runs: the human decides — inspect the workspace, discard it, or escalate.',
      cite: 'run-5b6f30 · events 6–8',
    }),
  },
  {
    id: 'incomplete',
    keywords: ['incomplete', 'e8d92b', 'unobserved', 'truncated', 'build/', 'missing'],
    reply: () => ({
      text:
        'run-e8d92b committed, but its bundle graded INCOMPLETE (exit 5): the observer could not walk build/ ' +
        '(permission denied), one test row is operator-asserted, and the transcript truncated at 4 KiB. ' +
        'A missing item is named, never blanked — INCOMPLETE is a property of the evidence, not a verdict ' +
        'on the code.',
      cite: 'run-e8d92b · events 8–9',
    }),
  },
  {
    id: 'digest',
    keywords: ['digest', 'morning', 'overview', 'summarize', 'summary', 'five runs', 'all runs', 'status'],
    reply: () => ({
      text:
        'The five runs, as of this morning:\n\n' +
        RUNS.map((r) => `· ${r.id} · ${r.status} — ${r.summary.split('.')[0]}.`).join('\n') +
        `\n\nWorkspaces: ${WORKSPACES.map((w) => `${w.label} (${w.runs})`).join(', ')}. ` +
        'One critical attention item is open: run-5b6f30, parked for a human.',
      cite: 'ledger overview · 5 runs',
    }),
  },
  {
    id: 'agents',
    keywords: ['agent', 'agents', 'orchestrator', 'observer', 'coder', 'roles', 'roster', 'who does'],
    reply: () => ({
      text:
        'Four roles in this ledger:\n\n' +
        AGENTS.map((a) => `· ${a.role} (${a.kind}) — ${a.description}`).join('\n'),
      cite: 'agent roster',
    }),
  },
  {
    id: 'signing',
    keywords: ['signature', 'signed', 'key', 'ed25519', 'trust', 'pin', 'self-asserted'],
    reply: () => ({
      text:
        'Every bundle is signed with Ed25519 over its chain_root — key-2026-11@workstation. The key is ' +
        'self-asserted: no --trust pin was supplied, so integrity is proven but key trust is not. ' +
        'This interface never says “trusted” — it says self-asserted (no pin).',
      cite: 'run-7f3a2c · event 29',
    }),
  },
  {
    id: 'phases',
    keywords: ['phase', 'phases', 'timeline', 'lifecycle', 'stages', 'when did'],
    reply: () => ({
      text:
        'run-7f3a2c moved CREATED → QUEUED → HYDRATING → PLANNING → POLICY_REVIEW → EXECUTING → VALIDATING → ' +
        'EXECUTING (attempt 2) → VALIDATING → COMMITTED, ending 09:48:44Z — 30 events, hash-chained.\n\n' +
        'run-91bd0e terminated BLOCKED; run-c447a1 ended ROLLED_BACK; run-e8d92b reached COMMITTED with an ' +
        'INCOMPLETE bundle; run-5b6f30 sits at AWAITING_HUMAN — parked, not resumable by design.',
      cite: 'phase projections · all lineages',
    }),
  },
]

// ── Run-id lookup (a thread by name) ────────────────────────────────────────

const RUN_REPLY: Record<string, () => AgentReply> = {
  'run-7f3a2c': () => ({
    text:
      'run-7f3a2c — ledger-service / async migration. ' + primary.summary + '\n\nCaveat on the record: ' +
      primary.caveat,
    cite: 'run-7f3a2c · events 1–30',
  }),
  'run-91bd0e': () => ({
    text: 'run-91bd0e — payments / credential rotation. ' + denied.summary + '\n\nCaveat: ' + denied.caveat,
    cite: 'run-91bd0e · events 1–10',
  }),
  'run-c447a1': () => ({
    text:
      'run-c447a1 — docs / site regeneration. ' + interrupted.summary + '\n\nCaveat: ' + interrupted.caveat,
    cite: 'run-c447a1 · events 1–9',
  }),
  'run-e8d92b': () => ({
    text: 'run-e8d92b — deps / pin requests. ' + incomplete.summary + '\n\nCaveat: ' + incomplete.caveat,
    cite: 'run-e8d92b · events 1–9',
  }),
  'run-5b6f30': () => ({
    text: 'run-5b6f30 — migrations / dry-run 003. ' + unknown.summary + '\n\nCaveat: ' + unknown.caveat,
    cite: 'run-5b6f30 · events 1–8',
  }),
}

// ── Tool-call search (the honest search over the seeded surface) ────────────

const STOP = new Set([
  'the', 'and', 'for', 'was', 'you', 'your', 'with', 'what', 'who', 'why', 'how', 'did', 'does',
  'show', 'tell', 'about', 'me', 'my', 'all', 'any', 'can', 'could', 'would', 'there', 'here',
  'this', 'that', 'from', 'have', 'has', 'had', 'are', 'not', 'but', 'out', 'get', 'give', 'run',
  'runs', 'into', 'when', 'where', 'which', 'will', 'shall', 'should', 'must', 'need', 'needs',
])

function searchToolCalls(input: string): { hits: ToolCall[]; runs: string[]; terms: string[] } | null {
  const terms = input
    .toLowerCase()
    .split(/[^a-z0-9_.\/-]+/)
    .filter((w) => w.length >= 3 && !STOP.has(w))
  if (terms.length === 0) return null
  const hits: ToolCall[] = []
  const runIds = new Set<string>()
  for (const r of RUNS) {
    for (const tc of r.toolCalls) {
      const hay = `${tc.tool} ${tc.label} ${tc.argv_or_target} ${tc.summary}`.toLowerCase()
      if (terms.some((term) => hay.includes(term))) {
        hits.push(tc)
        runIds.add(r.id)
      }
    }
  }
  if (hits.length === 0) return null
  return { hits, runs: [...runIds], terms }
}

// ── The matcher ─────────────────────────────────────────────────────────────

const norm = (s: string): string => s.toLowerCase().replace(/\s+/g, ' ').trim()

export function matchReply(raw: string): AgentReply {
  const input = norm(raw)
  if (input.length === 0) return { text: FALLBACK_TEXT, cite: 'no input' }

  // 1. Intent scoring — keyword hits, weighted by keyword length.
  let best: Intent | null = null
  let bestScore = 0
  for (const intent of INTENTS) {
    let score = 0
    for (const kw of intent.keywords) {
      if (input.includes(kw)) score += kw.includes(' ') || kw.length > 6 ? 2 : 1
    }
    if (score > bestScore) {
      bestScore = score
      best = intent
    }
  }

  // 2. A bare run id selects that thread's story, unless an intent scored harder.
  const runHit = Object.keys(RUN_REPLY).find((id) => input.includes(id))
  if (runHit && bestScore < 3) return RUN_REPLY[runHit]()

  if (best && bestScore >= 1) return best.reply()

  // 3. Tool-call / file search over the seeded surface.
  const search = searchToolCalls(input)
  if (search) {
    const { hits, runs, terms } = search
    return {
      text:
        `Searching the seeded tool calls for “${terms.join('”, “')}” — ${hits.length} match${hits.length === 1 ? '' : 'es'} ` +
        `across ${runs.join(', ')}. Tier and outcome are on each card; digests expand inline.`,
      cite: 'tool-call search · seeded journal',
      tools: hits,
    }
  }

  // 4. The honest fallback.
  return { text: FALLBACK_TEXT, cite: 'unmatched turn' }
}

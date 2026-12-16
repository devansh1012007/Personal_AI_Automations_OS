// ═══════════════════════════════════════════════════════════════════════════
// Concept 03 — Editorial Evidence Dossier (Longform Press)
//
// The evidence report as a designed document. A bound book on a desk: a
// table-of-contents spine with a sliding bookmark, a sewn binding edge, one
// reading column with marginalia, footnoted digests, and stamped verdicts.
// Reading a run should feel like reading a case file.
//
// Honesty is a typographic duty here: Mediated (T2) / Observed (T1) / Asserted
// are set exactly; verification states appear in caps as in the data; the
// signature is always "self-asserted", never "trusted"; unknown is never red.
// ═══════════════════════════════════════════════════════════════════════════

import {
  createContext,
  useContext,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useId,
  Fragment,
  type ReactNode,
} from 'react'

import '@fontsource/fraunces/400.css'
import '@fontsource/fraunces/400-italic.css'
import '@fontsource/fraunces/600.css'
import '@fontsource/fraunces/700.css'
import '@fontsource/source-sans-3/400.css'
import '@fontsource/source-sans-3/600.css'

import './tokens.css'
import './styles.css'

import {
  PRODUCT,
  RUNS,
  WORKSPACES,
  AGENTS,
  ATTENTION,
  TRUST_NOTES,
  DESIGN_LAB,
  getRun,
} from '../../data/scenario'
import type { Run, ApprovalRow } from '../../data/types'

// ── chapters ────────────────────────────────────────────────────────────────

type ChapterId =
  | 'cover' | 'mandate' | 'execution' | 'diff'
  | 'attestation' | 'recovery' | 'authority' | 'register'

interface ChapterMeta {
  id: ChapterId
  name: string
  roman: string
  folio: string
  dek: string
}

const CHAPTERS: ChapterMeta[] = [
  { id: 'cover', name: 'Cover', roman: '', folio: 'title leaf', dek: 'the frontispiece' },
  { id: 'mandate', name: 'Mandate', roman: 'I', folio: '1', dek: 'the terms of authority' },
  { id: 'execution', name: 'Execution', roman: 'II', folio: '2', dek: 'the record as journalled' },
  { id: 'diff', name: 'Diff & Tests', roman: 'III', folio: '3', dek: 'the exhibits' },
  { id: 'attestation', name: 'Attestation', roman: 'IV', folio: '4', dek: 'the bundle and the stamp' },
  { id: 'recovery', name: 'Recovery', roman: 'V', folio: '5', dek: 'the restoration file' },
  { id: 'authority', name: 'Authority', roman: 'VI', folio: '6', dek: 'the refusals' },
  { id: 'register', name: 'Register', roman: 'VII', folio: '7', dek: 'the appendix' },
]

// ── formatting helpers (all facts kept exact from the data) ─────────────────

const fTime = (iso: string) => iso.slice(11) // 09:41:07Z
const fStamp = (iso: string) => iso.replace('T', ' ').replace('Z', 'Z') // 2026-12-11 09:41:07Z
const fDate = (iso: string) => iso.slice(0, 10)
const fInt = (n: number) => n.toLocaleString('en-US')
const fBytes = (n: number) => `${n.toLocaleString('en-US')} B`
const h8 = (s: string) => `${s.slice(0, 8)}…`
const h16 = (s: string) => `${s.slice(0, 16)}…`

function fDur(ms: number): string {
  if (ms < 1000) return `${ms}ms`
  if (ms < 60_000) {
    const s = ms / 1000
    return `${Number.isInteger(s) ? s : s.toFixed(1)}s`
  }
  const m = Math.floor(ms / 60_000)
  const s = Math.round((ms % 60_000) / 1000)
  return s ? `${m}m ${s}s` : `${m}m`
}

const prefersReduced = () =>
  typeof window !== 'undefined' && window.matchMedia
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
    : false

function verificationOf(run: Run): { state: string; detail: string } {
  if (run.bundle) {
    return {
      state: run.bundle.verification.state,
      detail: `exit ${run.bundle.verification.exit_code} · ${fStamp(run.bundle.verification.verified_at)}`,
    }
  }
  switch (run.scenario) {
    case 'denied':
      return { state: '—', detail: 'no bundle — the lineage was blocked before attestation' }
    case 'interrupted':
      return { state: '—', detail: 'no bundle — rolled back before attestation' }
    default:
      return { state: '—', detail: 'no bundle — awaiting a human decision' }
  }
}

// ── the diff, parsed into file blocks ───────────────────────────────────────

interface DiffLine { k: 'ctx' | 'add' | 'del'; text: string }
interface DiffHunk { header: string; lines: DiffLine[] }
interface DiffBlock { head: string; path: string; index: string; marks: string[]; hunks: DiffHunk[] }

function parseDiff(diff: string): DiffBlock[] {
  const out: DiffBlock[] = []
  let cur: DiffBlock | null = null
  let hunk: DiffHunk | null = null
  for (const ln of diff.split('\n')) {
    if (ln.startsWith('diff --git ')) {
      cur = {
        head: ln,
        path: ln.slice('diff --git a/'.length).split(' b/')[0],
        index: '',
        marks: [],
        hunks: [],
      }
      out.push(cur)
      hunk = null
      continue
    }
    if (!cur) continue
    if (ln.startsWith('index ')) { cur.index = ln; continue }
    if (ln.startsWith('--- ') || ln.startsWith('+++ ')) { cur.marks.push(ln); continue }
    if (ln.startsWith('@@')) {
      hunk = { header: ln, lines: [] }
      cur.hunks.push(hunk)
      continue
    }
    if (!hunk) continue
    if (ln.startsWith('+')) hunk.lines.push({ k: 'add', text: ln })
    else if (ln.startsWith('-')) hunk.lines.push({ k: 'del', text: ln })
    else if (ln.startsWith(' ')) hunk.lines.push({ k: 'ctx', text: ln })
  }
  return out
}

const slug = (p: string) => p.replace(/[^a-zA-Z0-9]+/g, '-').replace(/^-+|-+$/g, '')

const cssEscape = (s: string) => {
  try { return CSS.escape(s) } catch { return s.replace(/["\\]/g, '') }
}

// ── editorial narratives, one per case (facts exact from the ledger data) ───

const NARRATIVES: Record<string, string> = {
  'run-7f3a2c':
    'The task was requested at 09:41:07Z and queued a second later for the coder specialist lineage. Context arrived as a packet of 14 files, 3 memory facts and 1 prior run reference; the mandate was granted on an explicit basis, and deterministic policy cleared the compiled plan at risk 0.11 with no human gate. Execution ran inside the sandbox — subprocess, PROCESS isolation, network denied. The flake was reproduced first: pytest exited 1 with two failing tests, deterministically, seed pinned. LedgerClient was then rewritten and the three reconciliation call sites migrated. A first validation pass refused the work for lint drift on line length; a one-line fix on attempt 2 resolved it. The suite re-ran green — 39 passed, 0 failed, exit 0 — and ruff found nothing. The observe sweep discovered the workspace delta from the outside, the mutation was committed with owner and authority trail, the attested bundle was built and signed, and the offline verifier returned VERIFIED at exit 0.',
  'run-91bd0e':
    'The task was requested at 13:12:40Z — rotate the payment-provider credentials and update the CI secrets — and a mandate was granted on an explicit basis. Policy cleared the plan at risk 0.22. Execution began, and one read inside the workspace was allowed. Then the harness proposed a curl POST carrying .env to an external endpoint; the proxy journalled the proposal before deciding, and deterministic policy refused it at risk 0.92 — PERM_NET_EGRESS is not granted under workspace_write, and the command chains a secret-file read with an outbound POST that pattern-matches the anti-goal vector. A second proposal, an unqualified recursive delete of tests/snapshots/, was refused at risk 0.61 under ADR-0035. The lineage terminated BLOCKED at 13:15:21Z. Neither effect occurred; both proposals remain in the ledger.',
  'run-c447a1':
    'The task was requested at 08:03:55Z and policy cleared a three-step plan at risk 0.08. The first write — docs/pipelines.md, two sections — completed cleanly with digests recorded. The second write, docs/reference/runtime.md, was killed mid-write when the sandbox child peaked past its 512 MB cap; the watchdog killed it and the observe child classified the crash resource_killed. What the journal holds for that call is the proposal and the pre-digest, but no completion row — so the interruption is classified unknown. The boot recovery sweep replayed nine events, compared the workspace against checkpoint ckpt-3, found one partial file and one unexpected path, and rolled the lineage back by authoring compensation as a new lineage — not by editing history.',
  'run-e8d92b':
    'The task was requested at 11:47:03Z and the mandate was granted on an inferred basis — recorded precisely because no explicit authority existed. Policy cleared the plan at risk 0.14. The edit to pyproject.toml pinned requests to >=2.31,<3 and refreshed the lockfile; uv lock --check exited 0. The mutation committed. But when the observe sweep walked the workspace it could not enter build/ — permission denied — so the manifest is incomplete, and the offline verifier graded the bundle INCOMPLETE at exit 5. The run is committed; the proof is not complete. A missing item is named, never blanked.',
  'run-5b6f30':
    'The task was requested at 16:22:18Z — dry-run migration 003 against the staging ledger — under the ask_on_sensitive profile, because migrations are sensitive. Policy cleared the plan at risk 0.34; the human-gated permission was satisfied because the --dry-run pattern was verified, and the real migration would have required a human gate. The migration file was edited to assert the guard. Then, mid-run, the observe child was SIGKILLed; there is no completion row for the migration call. The staging ledger database changed after the last checkpoint, so whether the dry-run mutated state is unknown. The lineage is parked for a human decision — recorded as unknown, never silently graded. Nothing re-runs.',
}

// ── the footnote apparatus ──────────────────────────────────────────────────

interface FnItem { id: string; n: number; title: string; body: string; value?: string }

class NoteRegistry {
  private items: FnItem[] = []
  private map = new Map<string, FnItem>()
  reset() { this.items = []; this.map.clear() }
  claim(id: string, title: string, body: string, value?: string): FnItem {
    const hit = this.map.get(id)
    if (hit) return hit
    const item: FnItem = { id, n: this.items.length + 1, title, body, value }
    this.items.push(item)
    this.map.set(id, item)
    return item
  }
  list(): FnItem[] { return this.items }
}

const NoteCtx = createContext<NoteRegistry | null>(null)

function useReg(): NoteRegistry {
  const reg = useContext(NoteCtx)
  if (!reg) throw new Error('Fn used outside NotesScope')
  return reg
}

function NotesReset({ reg, children }: { reg: NoteRegistry; children: ReactNode }) {
  reg.reset() // deterministic re-numbering on every pass, in document order
  return <>{children}</>
}

function NotesScope({ children }: { children: ReactNode }) {
  const reg = useMemo(() => new NoteRegistry(), [])
  return (
    <NoteCtx.Provider value={reg}>
      <NotesReset reg={reg}>{children}</NotesReset>
    </NoteCtx.Provider>
  )
}

/** A footnote marker: superscript oxblood numeral; click → paper popover. */
function Fn({ id, title, body, value }: { id: string; title: string; body: string; value?: string }) {
  const reg = useReg()
  const item = reg.claim(id, title, body, value)
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState<'idle' | 'ok' | 'fail'>('idle')
  const btnRef = useRef<HTMLButtonElement>(null)
  const popRef = useRef<HTMLSpanElement>(null)

  useEffect(() => {
    if (!open) return
    const onDoc = (e: MouseEvent) => {
      if (popRef.current && !popRef.current.contains(e.target as Node) &&
          btnRef.current && !btnRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setOpen(false); btnRef.current?.focus() }
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  // keep the popover inside the reading page
  useLayoutEffect(() => {
    if (!open) return
    const pop = popRef.current
    if (!pop) return
    const bound = pop.closest('.ds-scroll') as HTMLElement | null
    const clamp = () => {
      if (!bound) { pop.style.setProperty('--pop-shift', '0px'); return }
      const pr = pop.getBoundingClientRect()
      const br = bound.getBoundingClientRect()
      let shift = 0
      if (pr.right > br.right - 10) shift = br.right - 10 - pr.right
      if (pr.left + shift < br.left + 10) shift = br.left + 10 - pr.left
      pop.style.setProperty('--pop-shift', `${Math.round(shift)}px`)
    }
    clamp()
    window.addEventListener('resize', clamp)
    return () => window.removeEventListener('resize', clamp)
  }, [open])

  const copy = async () => {
    if (!item.value) return
    try {
      await navigator.clipboard.writeText(item.value)
      setCopied('ok')
    } catch {
      setCopied('fail')
    }
    window.setTimeout(() => setCopied('idle'), 2000)
  }

  return (
    <span className="ds-fnwrap">
      <button
        ref={btnRef}
        type="button"
        className="ds-fn"
        aria-expanded={open}
        aria-controls={`ds-pop-${id}`}
        title={`${title} — footnote ${item.n}`}
        onClick={() => setOpen(o => !o)}
      >
        {item.n}
      </button>
      {open && (
        <span ref={popRef} className="ds-pop" role="dialog" aria-label={`Footnote ${item.n} — ${title}`} id={`ds-pop-${id}`}>
          <span className="ds-pop-t">{item.n}. {title}</span>
          <span className="ds-pop-b">{body}</span>
          {item.value && (
            <>
              <code className="ds-pop-v">{item.value}</code>
              <button type="button" className="ds-pop-copy" onClick={copy}>
                {copied === 'ok' ? 'Copied.' : copied === 'fail' ? 'Copy unavailable — digest shown in full' : 'Copy digest'}
              </button>
            </>
          )}
        </span>
      )}
    </span>
  )
}

/** The chapter's notes at the column base, 13px. */
function Footnotes() {
  const reg = useReg()
  const items = reg.list()
  if (!items.length) return null
  return (
    <section className="ds-footnotes" aria-label="Chapter notes">
      <h4 className="ds-footnotes-h">Notes</h4>
      <ol className="ds-fnlist">
        {items.map(it => (
          <li key={it.id} id={`ds-note-${it.id}`}>
            <span className="ds-fnlist-n">{it.n}</span>{' '}
            <span className="ds-fnlist-t">{it.title}.</span>{' '}
            <span className="ds-fnlist-b">
              {it.body}
              {it.value ? ` ${it.value.slice(0, 24)}…` : ''}
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}

// ── margin notes ────────────────────────────────────────────────────────────

/** A margin note: superscript oxblood asterisk + floated aside (inline toggle <1024px). */
function Mn({ id, label = 'Margin note', children }: { id: string; label?: string; children: ReactNode }) {
  const { activeMn, setActiveMn } = useDs()
  const active = activeMn === id
  const toggle = () => setActiveMn(active ? null : id)
  return (
    <>
      <sup className="ds-mnsup">
        <button
          type="button"
          className={`ds-mnmark${active ? ' is-active' : ''}`}
          aria-expanded={active}
          aria-controls={`ds-mn-${id}`}
          title={label}
          onClick={toggle}
        >
          *
        </button>
      </sup>
      <span
        id={`ds-mn-${id}`}
        role="note"
        tabIndex={0}
        className={`ds-mn${active ? ' is-active' : ''}`}
        onClick={toggle}
        onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle() } }}
      >
        <span className="ds-mn-h">{label}</span>
        {children}
      </span>
    </>
  )
}

// ── the dossier context ─────────────────────────────────────────────────────

interface Endorsement {
  runId: string
  by: string
  decision: 'approved' | 'changes_requested'
  note: string
  at: string
}

interface RecoveryDecision { action: 'inspect' | 'discard' | 'escalate'; at: string }

interface DsCtxValue {
  run: Run
  activeMn: string | null
  setActiveMn: (id: string | null) => void
  announce: (msg: string) => void
  goToChapter: (c: ChapterId) => void
  openCase: (runId: string) => void
  focusFile: string | null
  setFocusFile: (p: string | null) => void
  endorsements: Endorsement[]
  recordEndorsement: (d: 'approved' | 'changes_requested', note: string) => void
  decision: RecoveryDecision | null
  recordDecision: (a: 'inspect' | 'discard' | 'escalate') => void
  q: string
  setQ: (s: string) => void
  flt: string
  setFlt: (s: string) => void
}

const DsCtx = createContext<DsCtxValue | null>(null)

function useDs(): DsCtxValue {
  const v = useContext(DsCtx)
  if (!v) throw new Error('missing DsCtx')
  return v
}

// ── small typeset parts ─────────────────────────────────────────────────────

function ChapOpen({ kicker, title, dek }: { kicker: string; title: string; dek: string }) {
  return (
    <header className="ds-chap-open">
      <p className="ds-chap-kicker">{kicker}</p>
      <h2 className="ds-chap-title">{title}</h2>
      <p className="ds-chap-dek">{dek}</p>
    </header>
  )
}

function ExhibitH({ no, children }: { no: string; children: ReactNode }) {
  return <h3><span className="ds-ex-no">{no}</span> — {children}</h3>
}

function Quote({ children, pencil }: { children: ReactNode; pencil?: boolean }) {
  return <blockquote className={`ds-quote${pencil ? ' ds-quote--pencil' : ''}`}>{children}</blockquote>
}

/** The wax-seal-like circular stamp for the bundle. */
function Seal({ center, ring }: { center: string; ring: string }) {
  const raw = useId().replace(/:/g, '')
  const pathId = `ds-sealp-${raw}`
  return (
    <svg className="ds-seal" viewBox="0 0 100 100" width="96" height="96" role="img"
      aria-label={`Bundle seal — ${ring}; centre reads ${center}`} focusable="false">
      <defs>
        <path id={pathId} d="M 50,50 m -33,0 a 33,33 0 1,1 66,0 a 33,33 0 1,1 -66,0" />
      </defs>
      <circle className="ds-seal-ring" cx="50" cy="50" r="47" />
      <circle className="ds-seal-ring2" cx="50" cy="50" r="39.5" />
      <text className="ds-seal-ringtxt">
        <textPath href={`#${pathId}`} startOffset="4" textLength="188" lengthAdjust="spacingAndGlyphs">
          {ring}
        </textPath>
      </text>
      <text className="ds-seal-c1" x="50" y="47" textAnchor="middle">PAA</text>
      <text className="ds-seal-c2" x="50" y="62" textAnchor="middle">{center}</text>
    </svg>
  )
}

// ── Chapter I · Mandate ─────────────────────────────────────────────────────

function MandateChapter() {
  const { run } = useDs()
  const m = run.mandate
  const inferred = m.basis === 'inferred'
  return (
    <NotesScope>
      <ChapOpen
        kicker={`Chapter ${CHAPTERS[1].roman} · ${run.id}`}
        title={CHAPTERS[1].name}
        dek={`${run.label} · mandate ${m.id} · ${m.basis} basis`}
      />
      <p className="ds-dropcap">
        {inferred
          ? `Mandate ${m.id} was granted on an inferred basis — recorded precisely because no explicit authority existed. An inferred basis is not a weaker yes; it is the documented absence of a yes, kept visible so the reviewer can weigh it. Everything that follows in this dossier traces back to this page, including what it does not say.`
          : `Mandate ${m.id} was granted on an explicit basis — the strongest basis the runtime records. Its requester is recorded as ${m.requester_asserted.kind} ${m.requester_asserted.id}, its profile is ${m.policy.label}, and its scope is a single workspace under a single budget. Everything that follows in this dossier traces back to this page: what the mandate does not grant, the runtime cannot be argued into granting.`}
      </p>

      <h3>The mandate, as granted</h3>
      <dl className="ds-kv">
        <dt>Mandate</dt>
        <dd>{m.id} — basis <span className="ds-tier">{m.basis}</span>{inferred && <>
          <Fn id="fn-inferred" title={`inferred basis — ${m.id}`} body="Recorded as evidence that authority was NOT explicitly granted; the label is the honesty, not a softening of it." />
        </>}</dd>
        <dt>Requester</dt>
        <dd>
          {m.requester_asserted.kind} · {m.requester_asserted.id} — identity assurance: {m.identity_assurance}
          <Mn id="mn-identity" label="Margin note">
            Asserted is not authenticated. v0 records the requester as claimed; nothing in the bundle proves a human said it. The report says “identity assurance: asserted”, never “verified”.
          </Mn>
        </dd>
        <dt>Policy profile</dt>
        <dd>
          {m.policy.label} — sha256 {h8(m.policy.sha256)}
          <Fn id="fn-policy-sha" title={`sha256 — policy ${m.policy.profile}`} body="Digest of the exact policy table that governed this run; re-derived at verification." value={m.policy.sha256} />
        </dd>
        <dt>Scope</dt>
        <dd>
          {m.scope.workspace} · mode {m.scope.permission_mode}
          <Mn id="mn-budget" label="Margin note">
            The budget is a term, not a target: {fInt(m.scope.budget.tokens)} tokens and {m.scope.budget.wall_clock_minutes} wall-clock minutes. When the budget ends, the mandate ends — mid-sentence if it must.
          </Mn>
        </dd>
        <dt>Budget</dt>
        <dd className="ds-num">{fInt(m.scope.budget.tokens)} tokens · {m.scope.budget.wall_clock_minutes} min wall clock</dd>
      </dl>

      <h3>Terms of confinement</h3>
      <p>
        The sandbox is the mandate made physical. {run.sandbox.backend} backend, {run.sandbox.isolation} isolation,
        {' '}{fInt(run.sandbox.memory_mb)} MB memory, {run.sandbox.cpu_cores} cores, {fInt(run.sandbox.timeout_seconds)}s timeout —
        and network denied, which is the default posture, not a punishment.
        <Mn id="mn-net" label="Margin note">
          Network denied is a property of the jail: the sandbox has no egress path to deny with. What the mandate does not grant never reaches a decision.
        </Mn>
      </p>
      <dl className="ds-kv">
        <dt>Isolation</dt><dd>{run.sandbox.isolation}</dd>
        <dt>Memory</dt><dd className="ds-num">{fInt(run.sandbox.memory_mb)} MB</dd>
        <dt>Cores</dt><dd className="ds-num">{run.sandbox.cpu_cores}</dd>
        <dt>Timeout</dt><dd className="ds-num">{fInt(run.sandbox.timeout_seconds)}s</dd>
        <dt>Network</dt><dd><span className="ds-tier ds-ox">denied</span></dd>
        <dt>Workspace jail</dt><dd>{run.sandbox.workspace_jail}</dd>
      </dl>

      <Footnotes />
    </NotesScope>
  )
}

// ── Chapter II · Execution ──────────────────────────────────────────────────

function ExecutionChapter() {
  const { run } = useDs()
  const [ledgerOpen, setLedgerOpen] = useState(false)
  const narrative = NARRATIVES[run.id] ?? run.summary
  return (
    <NotesScope>
      <ChapOpen
        kicker={`Chapter ${CHAPTERS[2].roman} · ${run.id}`}
        title={CHAPTERS[2].name}
        dek={`${run.label} · ${fStamp(run.started_at)} — ${run.ended_at ? fTime(run.ended_at) : 'open'}`}
      />
      <p className="ds-dropcap">
        Reading an execution is reading a ledger. This chapter is the run exactly as it was journalled: phases in
        order, events in order, every tool call tagged with its tier, every policy decision with its reason. The
        observe sweep never upgrades a file delta into a tool call, and the record proxy never claims what the
        harness did outside it — so what you read here is what the runtime itself recorded, nothing inferred.
      </p>

      <h3>The phases</h3>
      <p className="ds-timeline">
        {run.phases.map((ph, i) => (
          <span key={i}>
            {i > 0 && <span className="dot"> · </span>}
            <span className="ph">{ph.phase}</span> <span className="tt">{fTime(ph.at)}</span>
            {ph.note && <span className="tnote"> ({ph.note})</span>}
          </span>
        ))}
      </p>

      <h3>The record, as narrative</h3>
      <p>{narrative}</p>

      <h3>The cast</h3>
      <div className="ds-cast">
        {AGENTS.map(a => (
          <div className="ds-cast-r" key={a.role}>
            <span className="ds-cast-role">{a.role}</span>
            <span className="ds-cast-kind">{a.kind}</span>
            <span className="ds-cast-desc">{a.description}</span>
          </div>
        ))}
      </div>

      <h3>Tool calls — the record proxy
        <Fn id="fn-tiers" title="Evidence tiers" body="Mediated (T2): the call crossed a PAA-controlled boundary and was journalled by the record proxy. Observed (T1): the fact was discovered from outside the harness — a file delta is never upgraded to a tool call." />
      </h3>
      <p>
        Every row below crossed the proxy before it became an effect; the proposal is journalled before the decision.
        <Mn id="mn-proxy" label="Margin note">
          The ledger sees the ask, then the verdict. A denial in the journal is a proposal that was refused — never an effect that was undone.
        </Mn>
      </p>
      {run.toolCalls.length ? (
        <table className="ds-table">
          <caption className="vh">Tool calls for {run.id}, with tiers and outcomes</caption>
          <thead>
            <tr>
              <th>Time</th><th>Tool</th><th>Target / argv</th><th>Tier</th><th>Outcome</th><th>Duration</th><th>Journal digests</th>
            </tr>
          </thead>
          <tbody>
            {run.toolCalls.map(t => (
              <tr key={t.id}>
                <td className="ds-num">{fTime(t.at)}</td>
                <td>{t.tool}</td>
                <td>{t.argv_or_target}</td>
                <td>
                  {t.tier === 'T1'
                    ? <span className="ds-tier ds-tier--t1">Observed (T1)</span>
                    : <span className="ds-tier">Mediated (T2)</span>}
                </td>
                <td>
                  <span className={`ds-tier${t.outcome === 'deny' ? ' ds-ox' : t.outcome === 'ask' ? ' ds-pen' : ''}`}>
                    {t.outcome}
                  </span>
                </td>
                <td className="ds-num">{t.duration_ms != null ? fDur(t.duration_ms) : '—'}</td>
                <td className="ds-num">
                  {t.pre_sha256 && t.post_sha256 ? (
                    <>
                      pre {h8(t.pre_sha256)} → post {h8(t.post_sha256)}
                      <Fn
                        id={`fn-tc-${t.id}`}
                        title={`pre/post digests — ${t.tool} ${t.argv_or_target}`}
                        body="T2 journal rows carry pre_sha256 and post_sha256; both are 64-hex sha256, recorded around the effect."
                        value={`pre_sha256 ${t.pre_sha256}\npost_sha256 ${t.post_sha256}`}
                      />
                    </>
                  ) : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="ds-pen">No tool calls were journalled for this case — that absence is recorded, not blanked.</p>
      )}

      <h3>Policy decisions</h3>
      {run.policy.length ? run.policy.map(p => (
        <div className="ds-policyrec" key={p.id}>
          <p>
            <span className={`ds-tier${p.decision === 'STATUS_BLOCKED' ? ' ds-ox' : ''}`}>{p.permission}</span>
            {' — '}
            <span className={`ds-tier${p.decision === 'STATUS_BLOCKED' ? ' ds-ox' : ''}`}>{p.decision}</span>
            {' '}at <span className="ds-num">{fTime(p.at)}</span>, risk <span className="ds-num">{p.risk_score.toFixed(2)}</span>
            {p.requires_human_gate && ', human gate required'}.
          </p>
          <Quote>{p.reason}</Quote>
          <p className="ds-sub">
            Proposed: {p.proposed} · journalled before decision: {String(p.journalled_before_decision)}
            {p.anti_goal_match ? ` · anti-goal match: ${p.anti_goal_match}` : ''}
          </p>
        </div>
      )) : (
        <p className="ds-pen">No policy decisions are recorded for this case.</p>
      )}

      <h3>The event ledger</h3>
      <p>
        All {run.events.length} events, in sequence order, exactly as appended — the chain links every row to its
        predecessor. Open the ledger to read it; each row carries its event_hash as a footnote.
      </p>
      <button
        type="button"
        className="ds-toggle"
        aria-expanded={ledgerOpen}
        aria-controls="ds-ledger"
        onClick={() => setLedgerOpen(o => !o)}
      >
        {ledgerOpen ? 'Close the event ledger' : 'Open the event ledger'}
        <span className="ds-toggle-n">{run.events.length} events</span>
      </button>
      {ledgerOpen && (
        <ol className="ds-ledger" id="ds-ledger">
          {run.events.map(ev => (
            <li key={ev.event_id}>
              <span className="ds-l-seq">{ev.seq}</span>
              <span className="ds-l-time">{fTime(ev.recorded_at)}</span>
              <span className="ds-l-type">{ev.event_type}</span>
              <span className="ds-l-sum">
                {ev.summary}
                {' '}
                <Fn
                  id={`fn-ev-${ev.seq}`}
                  title={`event_hash — #${ev.seq} ${ev.event_type}`}
                  body="Hash-chain link for this event; the full 64-hex digest is in the popover."
                  value={ev.event_hash}
                />
              </span>
            </li>
          ))}
        </ol>
      )}

      <Footnotes />
    </NotesScope>
  )
}

// ── Chapter III · Diff & Tests — the exhibits ───────────────────────────────

function DiffChapter() {
  const { run, focusFile, setFocusFile } = useDs()
  const [hl, setHl] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const bodyRef = useRef<HTMLDivElement>(null)
  const blocks = useMemo(() => parseDiff(run.workspace.diff), [run])
  const files = run.workspace.files
  const g = run.workspace.git

  useEffect(() => {
    if (!focusFile) return
    const timer = window.setTimeout(() => { setHl(null); setFocusFile(null) }, 2600)
    const el = bodyRef.current?.querySelector<HTMLElement>(`[data-dpath="${cssEscape(focusFile)}"]`)
    if (el) {
      setHl(focusFile)
      setNotice(null)
      el.scrollIntoView({ block: 'start', behavior: prefersReduced() ? 'auto' : 'smooth' })
      el.focus({ preventScroll: true })
    } else {
      setHl(null)
      const covered = blocks.length ? blocks.map(b => b.path).join(', ') : 'none'
      setNotice(
        `No hunk in the excerpt for ${focusFile}. The excerpt covers: ${covered}. ` +
        'This path is recorded in the manifest with a content digest (Exhibit A) rather than as hunks here — ' +
        'named, not blanked.'
      )
    }
    return () => window.clearTimeout(timer)
  }, [focusFile, blocks, setFocusFile])

  return (
    <NotesScope>
      <div ref={bodyRef}>
        <ChapOpen
          kicker={`Chapter ${CHAPTERS[3].roman} · ${run.id}`}
          title={CHAPTERS[3].name}
          dek={`${run.label} · ${files.length} changed file${files.length === 1 ? '' : 's'} · ${run.tests.length} test row${run.tests.length === 1 ? '' : 's'}`}
        />
        <p className="ds-dropcap">
          The exhibits carry the work itself: the changed files as the observe sweep discovered them, the unified
          diff as the bundle signed it, and the test ledger with its observed and asserted rows kept apart. Evidence
          terminology is typeset, never blurred — a pass that was witnessed and a pass that was claimed are two
          different facts, and they are set differently here.
        </p>

        <ExhibitH no="Exhibit A">the changed files</ExhibitH>
        <p>
          Discovered from outside the harness by the observe sweep — the manifest, not the harness, is the witness.
          <Mn id="mn-t1" label="Margin note">
            The observe sweep records what changed; it never infers a tool call from a file change. T1 facts stay T1.
          </Mn>
        </p>
        {files.length ? (
          <table className="ds-table">
            <caption className="vh">Changed files for {run.id}</caption>
            <thead>
              <tr><th>Path</th><th>Status</th><th>Changes</th><th>Size</th><th>sha256</th></tr>
            </thead>
            <tbody>
              {files.map(f => (
                <tr key={f.path}>
                  <td>
                    <button type="button" className="ds-fileopen" onClick={() => setFocusFile(f.path)}
                      title={`Open the diff exhibit at ${f.path}`}>
                      {f.path} <span className="ds-arr" aria-hidden="true">→ Ex. B</span>
                    </button>
                  </td>
                  <td><span className="ds-tier">{f.status}</span></td>
                  <td className="ds-num">
                    <span className="ds-gr">+{f.additions}</span> / <span className="ds-ox">−{f.deletions}</span>
                  </td>
                  <td className="ds-num">{fBytes(f.size_bytes)}</td>
                  <td className="ds-num">
                    {h8(f.sha256)}
                    <Fn
                      id={`fn-file-${slug(f.path)}`}
                      title={`sha256 — ${f.path}`}
                      body="Content digest of the changed file as recorded in the observe manifest (T1)."
                      value={f.sha256}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="ds-pen">
            No workspace delta exists. The worktree is clean and the head is unchanged — that absence is the
            evidence, named, not blanked.
          </p>
        )}
        <p className="ds-gitstate">
          {`git · head ${g.head_before.slice(0, 7)} → ${g.head_after.slice(0, 7)} (unchanged)\nworktree ${g.dirty ? 'dirty' : 'clean'} · commits ${g.commits}`}
          {g.status_short ? `\n${g.status_short}` : ''}
        </p>

        <ExhibitH no="Exhibit B">the diff</ExhibitH>
        <p>
          Typeset as the bundle signed it: context dimmed, additions set in deep green underline, deletions struck
          in oxblood. Click a path in Exhibit A to land on its hunk.
        </p>
        {notice && <p className="ds-diffnotice" role="note">{notice}</p>}
        {blocks.length ? (
          <div className="ds-diffwrap" role="region" aria-label="Unified diff excerpt" tabIndex={0}>
            {blocks.map(b => (
              <div
                key={b.path}
                className={`ds-dfile${hl === b.path ? ' is-target' : ''}`}
                data-dpath={b.path}
                id={`ds-dfile-${slug(b.path)}`}
                tabIndex={-1}
              >
                <div className="ds-dfile-h">{b.head}</div>
                <div className="ds-dfile-meta">{b.index}{b.marks.join('\n')}</div>
                {b.hunks.map((h, i) => (
                  <div key={i}>
                    <div className="ds-dl ds-dl--hunk">{h.header}</div>
                    {h.lines.map((l, j) => (
                      <div key={j} className={`ds-dl ds-dl--${l.k}`}>{l.text}</div>
                    ))}
                  </div>
                ))}
              </div>
            ))}
          </div>
        ) : (
          <p className="ds-pen">
            There is no diff to typeset — nothing executed. The journal holds the proposals and the denials, and
            the worktree never moved.
          </p>
        )}

        <ExhibitH no="Exhibit C">the test ledger</ExhibitH>
        {run.tests.length ? (
          <table className="ds-table">
            <caption className="vh">Test ledger for {run.id}, observed and asserted rows kept apart</caption>
            <thead>
              <tr><th>Test</th><th>Result</th><th>Duration</th><th>Source</th><th>Tier</th></tr>
            </thead>
            <tbody>
              {run.tests.map(t => (
                <tr key={t.name}>
                  <td>
                    {t.name}
                    {t.name === '… 31 more' && (
                      <Fn id="fn-agg" title="aggregate row" body="This row stands for 31 further observed (T2) passes, 51,120ms combined; the bundle itemises all rows with exact exit statuses." />
                    )}
                    {t.note && <span className="ds-sub">{t.note}</span>}
                  </td>
                  <td>
                    <span className={`ds-tier ${t.state === 'pass' ? 'ds-gr' : 'ds-ox'}`}>{t.state}</span>
                  </td>
                  <td className="ds-num">{fDur(t.duration_ms)}</td>
                  <td>
                    <span className={`ds-tier${t.source === 'asserted' ? ' ds-ox' : ''}`}>{t.source}</span>
                    {t.source === 'asserted' && (
                      <Fn
                        id={`fn-test-${slug(t.name)}`}
                        title={`asserted — ${t.name}`}
                        body={t.note ?? 'Operator-asserted; not witnessed by an observe bundle — recorded, not proven.'}
                      />
                    )}
                  </td>
                  <td className="ds-num">{t.tier ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="ds-pen">
            No tests ran; the lineage was killed mid-run. No test rows exist — that absence is recorded, not
            papered over.
          </p>
        )}
        {run.id === 'run-7f3a2c' && (
          <p>
            Thirty-eight of those passes were observed by the runtime and one was asserted by the operator —{' '}
            <strong>38 observed + 1 asserted is not the same kind of proof</strong>. The bundle records the split;
            the reviewer reads it. Passing tests do not establish correctness; they are evidence of what ran and
            what it returned, with exact exit statuses.
          </p>
        )}
        {run.id === 'run-e8d92b' && (
          <p>
            One observed pass, one asserted pass, one missing row — the build verification could not run because
            the observer could not walk build/. INCOMPLETE is a property of the evidence, not a verdict on the
            code: the dependency pin committed cleanly; the proof is not complete.
          </p>
        )}
        {run.id === 'run-c447a1' && (
          <p>
            The single row failed at 71% — resource_killed. A fail here means “did not finish”, not “output
            wrong”; the ledger says which, and the distinction is the evidence.
          </p>
        )}
      </div>
      <Footnotes />
    </NotesScope>
  )
}

// ── Chapter IV · Attestation ────────────────────────────────────────────────

function AttestationChapter({ land }: { land: boolean }) {
  const { run, recordEndorsement, announce } = useDs()
  const [note, setNote] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [justRecorded, setJustRecorded] = useState<string | null>(null)
  const latch = useRef(false)
  if (land) latch.current = true
  const landed = latch.current

  const b = run.bundle
  const submit = (kind: 'approved' | 'changes_requested') => {
    const trimmed = note.trim()
    if (kind === 'changes_requested' && !trimmed) {
      setErr('A request for changes must say what to change — the note is the record.')
      return
    }
    setErr(null)
    recordEndorsement(kind, trimmed)
    setJustRecorded(kind)
    setNote('')
    announce(
      kind === 'approved'
        ? `Endorsement recorded: approved${trimmed ? ` — ${trimmed}` : ''}. (mock record, appended to the Register chapter)`
        : `Endorsement recorded: changes requested — ${trimmed}. (mock record, appended to the Register chapter)`
    )
  }

  return (
    <NotesScope>
      <ChapOpen
        kicker={`Chapter ${CHAPTERS[4].roman} · ${run.id}`}
        title={CHAPTERS[4].name}
        dek={b ? `${b.bundle_id} · ${b.verification.state}` : 'no attested bundle'}
      />
      <p className="ds-dropcap">
        An attested bundle is the run’s own record, notarised: six sections, each digest recorded, the whole
        chained from genesis and signed. Verification then re-derives every digest independently. The stamp in
        this chapter says the bundle is intact and consistent — it does not say the key is trusted; without a
        pin, no key is.
      </p>

      {b ? (
        <>
          <h3>The bundle — {b.bundle_id}</h3>
          <span className="ds-sealfloat">
            <Seal center={b.bundle_id.replace('bundle-', '')} ring="ATTESTED EVIDENCE · INTEGRITY PROVEN ·" />
          </span>
          <p>
            Schema {b.schema}, built {fStamp(b.created_at)}, living at {b.location}. Six sections, each with its
            digest in the manifest; the chain root carries the signature.
          </p>
          <table className="ds-table">
            <caption className="vh">Bundle sections for {b.bundle_id}</caption>
            <thead>
              <tr><th>Section</th><th>Rows</th><th>Bytes</th><th>Digest</th></tr>
            </thead>
            <tbody>
              {b.sections.map(s => (
                <tr key={s.name}>
                  <td>
                    <span className="ds-tier">{s.name}</span>
                    <span className="ds-sub">{s.summary}</span>
                  </td>
                  <td className="ds-num">{s.rows}</td>
                  <td className="ds-num">{fBytes(s.bytes)}</td>
                  <td className="ds-num">
                    {h8(s.sha256)}
                    <Fn
                      id={`fn-sec-${s.name}`}
                      title={`sha256 — ${s.name} section`}
                      body="Section digest recorded in the manifest; re-computed at verification."
                      value={s.sha256}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="ds-num">
            chain_root {h16(b.chain_root)}
            <Fn id="fn-chainroot" title="chain_root" body="The root of the section hash chain; the signature is made over this value." value={b.chain_root} />
            {' '}- {fInt(b.observed_tests)} observed tests, {fInt(b.asserted_tests)} asserted tests.
          </p>

          <h3>The commands, as recorded</h3>
          <table className="ds-table">
            <caption className="vh">Command rows for {b.bundle_id}, with evidence digests</caption>
            <thead>
              <tr><th>Command</th><th>Source</th><th>Exit</th><th>Evidence</th></tr>
            </thead>
            <tbody>
              {b.commands.map((c, i) => (
                <tr key={i}>
                  <td>{c.command}{c.note && <span className="ds-sub">{c.note}</span>}</td>
                  <td><span className={`ds-tier${c.source === 'asserted' ? ' ds-ox' : ''}`}>{c.source}</span></td>
                  <td className="ds-num">{c.exit_code}</td>
                  <td className="ds-num">
                    {h8(c.evidence_sha256)}
                    <Fn
                      id={`fn-cmd-${i}`}
                      title={`evidence_sha256 — ${c.command}`}
                      body="Digest binding this command row to its recorded evidence."
                      value={c.evidence_sha256}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3>The signature</h3>
          <p>
            Signed by {b.signature.key_id} over {b.signature.signed_over} ({b.signature.algorithm}). The key is
            self-asserted — no pin was supplied: integrity is proven, key trust is not.
            <Mn id="mn-pin" label="Margin note">
              A signature is not an identity. The Ed25519 signature proves the bundle was not altered after
              signing; trust in the key is a pin you supply. This bundle was verified without one, so the dossier
              says self-asserted, never trusted.
            </Mn>
          </p>

          <h3>Verification</h3>
          {b.verification.state === 'VERIFIED' ? (
            <span className="ds-stampwrap">
              <span className={`ds-stamp${landed ? ' ds-stamp--land' : ''}`} role="img" aria-label={`Stamp: VERIFIED, exit ${b.verification.exit_code}`}>
                <b>VERIFIED</b>
                <span className="ds-stamp-sub">exit {b.verification.exit_code} · {fTime(b.verification.verified_at)}</span>
              </span>
            </span>
          ) : (
            <span className="ds-stampwrap">
              <span className="ds-stamp ds-stamp--provisional" role="img" aria-label={`Stamp: INCOMPLETE, exit ${b.verification.exit_code}`}>
                <b>INCOMPLETE</b>
                <span className="ds-stamp-sub">exit {b.verification.exit_code} · {fTime(b.verification.verified_at)}</span>
              </span>
            </span>
          )}
          <p>
            The offline verifier ran all seven checks at {fStamp(b.verification.verified_at)}. State{' '}
            <span className="ds-tier">{b.verification.state}</span>, exit{' '}
            <span className="ds-num">{b.verification.exit_code}</span>. Every check and its detail:
          </p>
          <ul className="ds-checks">
            {b.verification.checks.map(c => (
              <li key={c.name}>
                <span className="ds-ch-name">{c.name}</span>
                <span className={`ds-ch-ok${c.ok ? ' ds-ch-ok--ok' : ' ds-ch-ok--no'}`}>{c.ok ? 'ok' : 'not ok'}</span>
                <span className="ds-ch-det">{c.detail}</span>
              </li>
            ))}
          </ul>

          <h3>Findings — the eleven report items</h3>
          <ol className="ds-findings">
            {b.report.map(r => (
              <li key={r.n}>
                <span className="ds-fi-l">{r.label}</span>{' '}
                <span className="ds-fi-v">{r.value}</span>
                <span className="ds-fi-p">{r.provenance}</span>
              </li>
            ))}
          </ol>
        </>
      ) : (
        <>
          <h3>No attested bundle</h3>
          {run.id === 'run-91bd0e' && (
            <p>
              No attested bundle exists for run-91bd0e, and none could: the lineage was terminated BLOCKED at
              13:15:21Z, after two refused proposals, before any mutation was committed. There is nothing to
              verify because nothing executed — the two denials in the ledger are the record.
              <Quote>A denial proves the proxy said no. It does not prove what the harness would have done outside the proxy.</Quote>
            </p>
          )}
          {run.id === 'run-c447a1' && (
            <p>
              No attested bundle exists for run-c447a1. The lineage was rolled back by the boot recovery sweep
              before attestation; compensation was authored as a new lineage. The restoration record in the
              Recovery chapter is the closest thing to evidence this case has — deliberately so: a rolled-back run
              is not stamped as if it had finished.
            </p>
          )}
          {run.id === 'run-5b6f30' && (
            <p>
              No attested bundle exists for run-5b6f30 — and none will be built until a human decides. The outcome
              is unknown: the staging ledger database changed after the last checkpoint, and the runtime records
              that as unknown, never silently graded. When a decision is recorded, the case re-enters through a
              new, separately authorized action.
            </p>
          )}
        </>
      )}

      <h3>Record an endorsement</h3>
      <div className="ds-endorse">
        <p className="ds-sub">
          Approve, or request changes with a note. The entry is appended to the Register chapter with a stamp
          mark — a recorded reading, not an attestation; the bundle’s own approvals section is the signed record.
        </p>
        <label className="vh" htmlFor="ds-endorse-note">Endorsement note</label>
        <textarea
          id="ds-endorse-note"
          className="ds-endorse-note"
          placeholder="A note for the record — what this reading endorses, or what it asks to change."
          value={note}
          onChange={e => { setNote(e.target.value); setErr(null) }}
        />
        {err && <p className="ds-formerr" role="alert">{err}</p>}
        <div className="ds-btnrow">
          <button type="button" className="ds-btn ds-btn--solid" onClick={() => submit('approved')}>Approve</button>
          <button type="button" className="ds-btn" onClick={() => submit('changes_requested')}>Request changes</button>
          {justRecorded && (
            <span className="ds-sub">
              Recorded{justRecorded === 'approved' ? ' — approved' : ' — changes requested'}. It appears under
              Endorsements in the Register chapter.
            </span>
          )}
        </div>
      </div>

      <Footnotes />
    </NotesScope>
  )
}

// ── Chapter V · Recovery ────────────────────────────────────────────────────

function RecoveryChapter() {
  const { run, decision, recordDecision } = useDs()
  const c4 = getRun('run-c447a1')
  const u5 = getRun('run-5b6f30')
  if (!c4 || !u5) return null
  const rec4 = c4.recovery!
  const rec5 = u5.recovery!
  const labels: Record<string, string> = { inspect: 'Inspect workspace', discard: 'Discard workspace', escalate: 'Escalate' }
  return (
    <NotesScope>
      <ChapOpen
        kicker={`Chapter ${CHAPTERS[5].roman} · the restoration file`}
        title={CHAPTERS[5].name}
        dek="two cases that did not end at COMMITTED"
      />
      <p className="ds-dropcap">
        Two cases in this workspace did not end at COMMITTED. One was killed by its own memory cap and rolled back
        by a boot sweep; the other was killed mid-run with the staging ledger changed underneath it, and it waits
        — parked, by design — for a human decision. This chapter is the restoration file: what was interrupted,
        what was done about it, and what was deliberately left alone.
      </p>

      <h3>Case study — run-c447a1, the restoration record{run.id === 'run-c447a1' && <span className="ds-tag">open</span>}</h3>
      <p>
        The sandbox child peaked past its 512 MB cap and was killed by the watchdog; the observe child recorded
        the classification. The journal holds the proposal and the pre-digest for the interrupted write, but no
        completion row — so the interruption is classified unknown.
        <Mn id="mn-crash" label="Margin note">
          The crash is itself evidence: the observe child classified it resource_killed, and the classification is
          journalled with the event.
        </Mn>
      </p>
      <dl className="ds-kv">
        <dt>Crash</dt>
        <dd>{rec4.crash.state}{rec4.crash.killed_reason ? ` (${rec4.crash.killed_reason})` : ''} — {fStamp(rec4.crash.at)}</dd>
        <dt>Interruption</dt>
        <dd><span className="ds-tier">{rec4.interruption}</span></dd>
        <dt>Outcome</dt>
        <dd><span className="ds-tier ds-ox">{rec4.outcome}</span> — {fStamp(c4.ended_at ?? '')}</dd>
      </dl>
      <p className="ds-lab">Workspace drift, as found by the sweep</p>
      <ul>
        {rec4.workspace_drift.map((d, i) => <li key={i}>{d}</li>)}
      </ul>
      <p className="ds-lab">Checkpoints</p>
      <table className="ds-table">
        <caption className="vh">Checkpoints for run-c447a1</caption>
        <thead>
          <tr><th>Checkpoint</th><th>At</th><th>Files</th><th>Manifest</th><th>Note</th></tr>
        </thead>
        <tbody>
          {rec4.checkpoints.map(cp => (
            <tr key={cp.id}>
              <td>{cp.id}</td>
              <td className="ds-num">{fTime(cp.at)}</td>
              <td className="ds-num">{cp.files}</td>
              <td className="ds-num">
                {h8(cp.manifest_hash)}
                <Fn
                  id={`fn-cp-${cp.id}`}
                  title={`manifest_hash — ${cp.id}`}
                  body="Checkpoint manifest digest; the sweep reconciles the live workspace against it."
                  value={cp.manifest_hash}
                />
              </td>
              <td>{cp.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="ds-lab">Reconciliation, in order</p>
      <ol>
        {rec4.reconciliation.map((r, i) => <li key={i}>{r}</li>)}
      </ol>
      <p className="ds-lab">Restoration record — compensation is a new, separately authorized action</p>
      <dl className="ds-kv">
        {rec4.compensation?.actions.map((a, i) => (
          <Fragment key={i}>
            <dt>Action {i + 1}</dt>
            <dd>{a} — <span className="ds-tier ds-gr">{rec4.compensation?.statuses[i]}</span></dd>
          </Fragment>
        ))}
      </dl>
      <Quote>{rec4.decision_note}</Quote>
      <Quote pencil>{c4.caveat}</Quote>

      <h3>Case study — run-5b6f30, the open case{run.id === 'run-5b6f30' && <span className="ds-tag">open</span>}</h3>
      <p>
        The observe child was SIGKILLed mid-run; there is no completion row for the migration call. The staging
        ledger database changed after the last checkpoint, so whether the dry-run mutated state is unknown. The
        lineage is parked for a human decision — <strong>outcome unknown — awaiting a human decision</strong>.
        Unknown is not failure, and it is never set in red.
        <Mn id="mn-parked" label="Margin note">
          AWAITING_HUMAN is deliberately not resumable: a crash must not silently become consent. Nothing re-runs
          until a person says so.
        </Mn>
      </p>
      <dl className="ds-kv">
        <dt>Crash</dt>
        <dd>{rec5.crash.state}{rec5.crash.signal ? ` (${rec5.crash.signal})` : ''} — {fStamp(rec5.crash.at)}. {rec5.crash.note}</dd>
        <dt>Interruption</dt>
        <dd><span className="ds-tier">{rec5.interruption}</span></dd>
        <dt>Outcome</dt>
        <dd><span className="ds-tier ds-pen">{rec5.outcome}</span></dd>
      </dl>
      <p className="ds-lab">Workspace drift, as found by the sweep</p>
      <ul>
        {rec5.workspace_drift.map((d, i) => <li key={i}>{d}</li>)}
      </ul>
      <p className="ds-lab">Reconciliation, in order</p>
      <ol>
        {rec5.reconciliation.map((r, i) => <li key={i}>{r}</li>)}
      </ol>
      <Quote>{rec5.decision_note}</Quote>
      <Quote pencil>{u5.caveat}</Quote>

      <h3>The decision</h3>
      <p>
        The runtime parks; the human decides. Record one of the three actions below — a mock decision in this
        concept, appended as a dated margin entry. Nothing in the workspace changes by recording it.
      </p>
      <div className="ds-actions">
        <button type="button" className="ds-btn" disabled={!!decision} onClick={() => recordDecision('inspect')}>
          Inspect workspace
        </button>
        <button type="button" className="ds-btn" disabled={!!decision} onClick={() => recordDecision('discard')}>
          Discard workspace
        </button>
        <button type="button" className="ds-btn" disabled={!!decision} onClick={() => recordDecision('escalate')}>
          Escalate
        </button>
      </div>
      {decision && (
        <>
          <p className="ds-decision">
            Recorded — {labels[decision.action]}, {fStamp(decision.at)} (mock). Awaiting operator follow-through.
          </p>
          <span className="ds-mn ds-mn--record" role="note">
            <span className="ds-mn-h">Dated entry</span>
            Decision recorded — {labels[decision.action]}, {fStamp(decision.at)}. A crash must not silently become
            consent. (Mock record; no runtime connected.)
          </span>
        </>
      )}

      <Footnotes />
    </NotesScope>
  )
}

// ── Chapter VI · Authority ──────────────────────────────────────────────────

function AuthorityChapter() {
  const denied = getRun('run-91bd0e')
  if (!denied) return null
  return (
    <NotesScope>
      <ChapOpen
        kicker={`Chapter ${CHAPTERS[6].roman} · the refusals`}
        title={CHAPTERS[6].name}
        dek="run-91bd0e and the mandates of record"
      />
      <p className="ds-dropcap">
        A runtime that can be argued into yes is not a control system. This chapter holds the refusals: proposals
        that crossed the record proxy, were journalled before their decisions, and were denied by a deterministic
        table — no model consulted. It also holds every mandate in the workspace, with the basis distinction kept
        visible: explicit is earned, and inferred is recorded as the absence of authority, not as a weaker grant.
        <Mn id="mn-table" label="Margin note">
          A model can be argued into yes; this table cannot. That is the entire product argument, set in one
          margin note.
        </Mn>
      </p>

      <ExhibitH no="Exhibit R">refused proposals — run-91bd0e</ExhibitH>
      <p>
        Both proposals from the payments / credential rotation case. Each was journalled before its decision; the
        ledger saw the ask, then the verdict. Neither effect occurred.
      </p>
      {denied.policy.map(p => (
        <div className="ds-refused" key={p.id}>
          <div className="ds-refused-h">
            <span className={`ds-tier ds-ox`}>{p.permission}</span>
            <span className="ds-stamp ds-stamp--s" aria-hidden="true"><b>REFUSED</b></span>
          </div>
          <p>
            risk <span className="ds-num">{p.risk_score.toFixed(2)}</span> · decision{' '}
            <span className="ds-tier ds-ox">{p.decision}</span> · anti-goal: {p.anti_goal_match}
          </p>
          <Quote>{p.proposed}</Quote>
          <p>{p.reason}</p>
          <p className="ds-sub">
            journalled before decision: {String(p.journalled_before_decision)} — the proposal is in the ledger;
            the effect never happened.
          </p>
        </div>
      ))}
      <Quote pencil>{denied.caveat}</Quote>

      <h3>Mandates of record</h3>
      <p>
        All five cases, side by side. The basis column is the honesty: one of these was inferred, and the record
        says so rather than smoothing it over.
      </p>
      <table className="ds-table">
        <caption className="vh">Mandates of all runs, with basis distinctions</caption>
        <thead>
          <tr><th>Run</th><th>Mandate</th><th>Basis</th><th>Requester (asserted)</th><th>Profile</th></tr>
        </thead>
        <tbody>
          {RUNS.map(r => (
            <tr key={r.id}>
              <td>{r.id}</td>
              <td>{r.mandate.id}</td>
              <td>
                <span className={`ds-tier${r.mandate.basis === 'inferred' ? ' ds-ox' : ''}`}>{r.mandate.basis}</span>
                {r.mandate.basis === 'inferred' && (
                  <Fn id="fn-basis-inf" title={`inferred basis — ${r.mandate.id}`} body="Recorded as evidence that authority was NOT explicitly granted; inferred is a documented absence, not a softening." />
                )}
              </td>
              <td>{r.mandate.requester_asserted.kind} · {r.mandate.requester_asserted.id}</td>
              <td>{r.mandate.policy.label}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Explicit basis answers to a named requester; inferred basis answers to no one. The product argues for
        explicit as the default — and where it cannot have it, it records the lack instead of manufacturing the
        authority.
      </p>

      <Footnotes />
    </NotesScope>
  )
}

// ── Chapter VII · Register (appendix) ───────────────────────────────────────

function RegisterChapter() {
  const { run, q, setQ, flt, setFlt, endorsements, openCase } = useDs()

  const matchesQ = useCallback((r: Run) => {
    const needle = q.trim().toLowerCase()
    if (!needle) return true
    const v = verificationOf(r)
    const hay = [
      r.id, r.label, r.status, r.scenario, v.state, v.detail,
      r.task.goal, r.summary, r.mandate.id, r.mandate.basis, r.mandate.policy.label,
    ].join(' ').toLowerCase()
    return hay.includes(needle)
  }, [q])

  const visible = RUNS.filter(r => (flt === 'all' || r.status === flt) && matchesQ(r))
  const statuses: string[] = ['all', 'committed', 'blocked', 'recovered', 'incomplete', 'unknown']

  const dataApprovals: { run: Run; ap: ApprovalRow }[] = RUNS
    .filter(r => r.bundle)
    .flatMap(r => r.bundle!.approvals.map(ap => ({ run: r, ap })))

  return (
    <NotesScope>
      <ChapOpen
        kicker={`Appendix · ${CHAPTERS[7].roman}`}
        title={CHAPTERS[7].name}
        dek={`${run.id} open · the apparatus`}
      />
      <p className="ds-dropcap">
        The appendix carries the apparatus: how to read this evidence, what is waiting for attention, the
        workspaces, the register of cases with its search, and every endorsement recorded against them. Nothing in
        a dossier outranks its own footnotes — the rules below are the reading contract for everything above them.
      </p>

      <h3>How to read this evidence</h3>
      <ol className="ds-rules">
        {TRUST_NOTES.map(t => (
          <li key={t.id}>
            <span className="ds-rules-h">{t.headline}</span>
            <span className="ds-rules-b">{t.body}</span>
          </li>
        ))}
      </ol>

      <h3>Attention</h3>
      {ATTENTION.map(a => (
        <div className="ds-att-item" key={a.id}>
          <p>
            <span className={`ds-att-sev ds-att-sev--${a.severity}`}>{a.severity}</span>
            {a.title}
            {a.run_id && (
              <> — <button type="button" className="ds-link" onClick={() => openCase(a.run_id!)}>open {a.run_id}</button></>
            )}
          </p>
          <p className="ds-sub">{a.detail}</p>
          <p className="ds-sub ds-num">{fStamp(a.at)}</p>
        </div>
      ))}

      <h3>Workspaces</h3>
      <table className="ds-table">
        <caption className="vh">Workspaces</caption>
        <thead>
          <tr><th>Path</th><th>Label</th><th>Runs</th><th>Open attention</th><th>Last activity</th></tr>
        </thead>
        <tbody>
          {WORKSPACES.map(w => (
            <tr key={w.path}>
              <td>{w.path}</td>
              <td>{w.label}</td>
              <td className="ds-num">{w.runs}</td>
              <td className="ds-num">{w.open_attention}</td>
              <td className="ds-num">{fStamp(w.last_activity)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>The register of cases</h3>
      <p>
        Search runs the register from the running head above; the chips below filter by status. Click a case to
        re-open its dossier.
      </p>
      <div className="ds-chips" role="group" aria-label="Filter by status">
        {statuses.map(s => {
          const n = s === 'all' ? RUNS.length : RUNS.filter(r => r.status === s).length
          return (
            <button
              key={s}
              type="button"
              className={`ds-chip${flt === s ? ' is-on' : ''}`}
              aria-pressed={flt === s}
              onClick={() => setFlt(s)}
            >
              {s} · {n}
            </button>
          )
        })}
      </div>
      <p className="ds-countline">
        {visible.length} of {RUNS.length} cases shown
        {q.trim() ? ` for “${q.trim()}”` : ''}.
      </p>
      <table className="ds-table">
        <caption className="vh">Register of cases</caption>
        <thead>
          <tr><th>Case</th><th>Status</th><th>Verification</th><th>Started</th></tr>
        </thead>
        <tbody>
          {visible.map(r => {
            const v = verificationOf(r)
            return (
              <tr key={r.id}>
                <td>
                  <button type="button" className="ds-casebtn" onClick={() => openCase(r.id)} aria-label={`Open the dossier for ${r.id}`}>
                    <span className="ds-casebtn-l">{r.label}</span>
                    <span className="ds-sub">{r.id}{r.id === run.id && <span className="ds-tag">now open</span>}</span>
                  </button>
                </td>
                <td><span className="ds-tier">{r.status}</span></td>
                <td>
                  <span className={`ds-tier${v.state === 'VERIFIED' ? ' ds-gr' : ''}`}>{v.state}</span>
                  <span className="ds-sub">{v.detail}</span>
                </td>
                <td className="ds-num">{fStamp(r.started_at)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {visible.length === 0 && (
        <p className="ds-pen">No cases match — the register stays honest rather than inventing a row.</p>
      )}

      <h3>Endorsements</h3>
      {dataApprovals.map(({ run: r, ap }) => (
        <div className="ds-endorse-entry" key={`${r.id}-${ap.recorded_at}`}>
          <span className="ds-ministamp" aria-hidden="true">PAA</span>
          <span className="ds-ee-main">
            <span className="ds-ee-kind">Endorsed — {ap.decision}</span>
            <p className="ds-ee-note">{ap.note}</p>
            <p className="ds-ee-meta">
              {r.id} · by {ap.approver_asserted.id} (asserted) · {fStamp(ap.recorded_at)} · from the bundle’s
              approvals section
            </p>
          </span>
        </div>
      ))}
      {endorsements.map((e, i) => (
        <div className="ds-endorse-entry" key={`${e.runId}-${i}`}>
          <span className={`ds-ministamp${e.decision === 'changes_requested' ? ' ds-ministamp--returned' : ''}`} aria-hidden="true">PAA</span>
          <span className="ds-ee-main">
            <span className={`ds-ee-kind${e.decision === 'changes_requested' ? ' ds-ee-kind--ret' : ''}`}>
              {e.decision === 'approved' ? 'Endorsed — approved' : 'Returned — changes requested'}
            </span>
            {e.note && <p className="ds-ee-note">{e.note}</p>}
            <p className="ds-ee-meta">
              {e.runId} · by {e.by} (asserted) · {fStamp(e.at)} · recorded in this session (mock)
            </p>
          </span>
        </div>
      ))}
      {endorsements.length === 0 && (
        <p className="ds-sub">
          No endorsements recorded in this session yet — approving or requesting changes in the Attestation
          chapter appends one here, with a stamp mark.
        </p>
      )}

      <h3>Colophon</h3>
      <p className="ds-editnote">
        <span className="ds-editnote-l">Colophon</span>
        Set in Fraunces and Source Sans 3. {DESIGN_LAB.note} Persistent footer: Design concept 03 · Evidence
        Dossier — mock data, no runtime connected.
      </p>

      <Footnotes />
    </NotesScope>
  )
}

// ── the cover (frontispiece) ────────────────────────────────────────────────

function CoverChapter() {
  const { run, openCase } = useDs()
  return (
    <NotesScope>
      <a className="ds-backlink" href="/design-lab">← Design Lab</a>
      <p className="ds-cover-kicker">
        {PRODUCT.name} · {PRODUCT.category} · v{PRODUCT.version}
      </p>
      <h1 className="ds-cover-title">Evidence Dossier</h1>
      <p className="ds-cover-sub">
        a case file for agent work, composed from its own record — not from a summary.
      </p>

      <div className="ds-principle">
        <span className="ds-principle-h">The principle</span>
        <span className="ds-principle-t">“{PRODUCT.tagline}”</span>
      </div>

      <h3>The case</h3>
      <div>
        <span className="ds-caselabel">Case file</span>
        <span className="ds-caserun">{run.id}</span>
        <p className="ds-casedesc">
          {run.label} — {run.task.goal} · {run.task.harness} {run.task.harness_version} · {run.task.modality}
        </p>
      </div>
      <dl className="ds-kv">
        <dt>Mandate</dt>
        <dd>{run.mandate.id} — <span className="ds-tier">{run.mandate.basis}</span> basis · {run.mandate.policy.label}</dd>
        <dt>Workspace</dt>
        <dd>{run.workspace.path}</dd>
        <dt>Started</dt>
        <dd className="ds-num">{fStamp(run.started_at)}</dd>
        <dt>Ended</dt>
        <dd className="ds-num">
          {run.ended_at ? fStamp(run.ended_at) : 'open — no end recorded (awaiting a human decision)'}
        </dd>
        <dt>Duration</dt>
        <dd className="ds-num">{fDur(run.duration_ms)}</dd>
        <dt>Status</dt>
        <dd><span className="ds-tier">{run.status}</span></dd>
        <dt>Verification</dt>
        <dd>
          {run.bundle
            ? <><span className={`ds-tier${run.bundle.verification.state === 'VERIFIED' ? ' ds-gr' : ''}`}>{run.bundle.verification.state}</span> — exit {run.bundle.verification.exit_code}</>
            : <><span className="ds-tier ds-pen">—</span> {verificationOf(run).detail}</>}
        </dd>
      </dl>
      <p className="ds-caveat">
        <span className="ds-caveat-l">Caveat</span>
        {run.caveat}
      </p>

      <h3>Table of cases</h3>
      <table className="ds-table">
        <caption className="vh">All five cases in the workspace</caption>
        <thead>
          <tr><th>Case</th><th>Status</th><th>Verification</th></tr>
        </thead>
        <tbody>
          {RUNS.map(r => {
            const v = verificationOf(r)
            return (
              <tr key={r.id}>
                <td>
                  <button type="button" className="ds-casebtn" onClick={() => openCase(r.id)} aria-label={`Open the dossier for ${r.id}`}>
                    <span className="ds-casebtn-l">{r.label}</span>
                    <span className="ds-sub">{r.id}{r.id === run.id && <span className="ds-tag">now open</span>}</span>
                  </button>
                </td>
                <td><span className="ds-tier">{r.status}</span></td>
                <td>
                  <span className={`ds-tier${v.state === 'VERIFIED' ? ' ds-gr' : v.state === 'INCOMPLETE' ? ' ds-pen' : ''}`}>{v.state}</span>
                  <span className="ds-sub">{v.detail}</span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="ds-sub">
        One workspace, five cases. Open a case to re-read its dossier — each re-opens with its own chapters,
        including the ones that name what is missing.
      </p>

      <h3>Editor’s note</h3>
      <p className="ds-editnote">
        <span className="ds-editnote-l">Editor’s note</span>
        This is a design concept — one of ten in the PAA Design Lab — not a product surface. {DESIGN_LAB.note}{' '}
        Set in Fraunces &amp; Source Sans 3; terminology is kept faithful to the runtime’s real vocabulary so the
        honesty stays honest. — Longform Press, concept 03.
      </p>

      <Footnotes />
    </NotesScope>
  )
}

// ── chrome: running head, folio, spine ──────────────────────────────────────

function RunningHead({ chapter, caseId, progress, q, setQ }: {
  chapter: ChapterMeta
  caseId: string
  progress: number
  q: string
  setQ: (s: string) => void
}) {
  return (
    <header className="ds-runninghead">
      <span className="ds-rh-l">Evidence dossier · case {caseId}</span>
      {chapter.id === 'register' ? (
        <span className="ds-rh-search">
          <label className="vh" htmlFor="ds-reg-q">Search the register</label>
          <span className="ds-rh-search-l" aria-hidden="true">Register</span>
          <input
            id="ds-reg-q"
            type="search"
            placeholder="Search the register…"
            value={q}
            onChange={e => setQ(e.target.value)}
          />
        </span>
      ) : (
        <span className="ds-rh-r">{chapter.name}</span>
      )}
      <span
        className="ds-progress"
        role="progressbar"
        aria-label="Reading progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(progress * 100)}
        style={{ width: `${Math.round(progress * 100)}%` }}
      />
    </header>
  )
}

function Folio({ folio }: { folio: string }) {
  return (
    <footer className="ds-folio">
      <span className="ds-folio-note">Design concept 03 · Evidence Dossier — mock data, no runtime connected</span>
      <span className="ds-folio-no">{folio === 'title leaf' ? 'title leaf' : `— ${folio} —`}</span>
    </footer>
  )
}

function Toc({ chapter, run, onGo, open, setOpen }: {
  chapter: ChapterId
  run: Run
  onGo: (c: ChapterId) => void
  open: boolean
  setOpen: (b: boolean) => void
}) {
  const listRef = useRef<HTMLDivElement>(null)
  const [markTop, setMarkTop] = useState<number | null>(null)

  useLayoutEffect(() => {
    const measure = () => {
      const list = listRef.current
      if (!list) return
      const btn = list.querySelector<HTMLElement>(`[data-ch="${chapter}"]`)
      if (!btn) { setMarkTop(null); return }
      const top = btn.offsetTop + Math.round(btn.offsetHeight / 2) - 18
      setMarkTop(t => (t === top ? t : top))
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [chapter, run.id, open])

  return (
    <nav className="ds-toc" aria-label="Chapters">
      <p className="ds-toc-head">Contents</p>
      <div className="ds-toc-bar">
        <span className="ds-toc-current">
          {CHAPTERS.find(c => c.id === chapter)?.name} · {run.id}
        </span>
        <button
          type="button"
          className="ds-toc-menu"
          aria-expanded={open}
          aria-controls="ds-toc-list"
          onClick={() => setOpen(!open)}
        >
          Chapters
        </button>
      </div>
      <div className={`ds-toc-list${open ? ' is-open' : ''}`} id="ds-toc-list" ref={listRef}>
        {CHAPTERS.map(c => (
          <button
            key={c.id}
            type="button"
            data-ch={c.id}
            className={`ds-toc-btn${chapter === c.id ? ' is-current' : ''}`}
            aria-current={chapter === c.id ? 'page' : undefined}
            onClick={() => { onGo(c.id); setOpen(false) }}
          >
            {c.name}
          </button>
        ))}
        <span
          className={`ds-toc-mark${markTop != null ? ' is-ready' : ''}`}
          style={{ top: markTop != null ? markTop : -400 }}
          aria-hidden="true"
        />
      </div>
      <p className="ds-toc-foot">{run.id}</p>
    </nav>
  )
}

// ── the dossier ─────────────────────────────────────────────────────────────

export default function Concept() {
  const [runId, setRunId] = useState('run-7f3a2c')
  const [chapter, setChapter] = useState<ChapterId>('cover')
  const [dir, setDir] = useState<'fwd' | 'back'>('fwd')
  const [activeMn, setActiveMn] = useState<string | null>(null)
  const [focusFile, setFocusFile] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [flt, setFlt] = useState('all')
  const [endorsements, setEndorsements] = useState<Endorsement[]>([])
  const [decision, setDecision] = useState<RecoveryDecision | null>(null)
  const [liveMsg, setLiveMsg] = useState('')
  const [progress, setProgress] = useState(0)
  const [tocOpen, setTocOpen] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const stampedRef = useRef<Set<string>>(new Set())

  const run: Run = getRun(runId) ?? RUNS[0]
  const meta = CHAPTERS.find(c => c.id === chapter) ?? CHAPTERS[0]

  const announce = useCallback((msg: string) => setLiveMsg(msg), [])

  const goToChapter = useCallback((c: ChapterId) => {
    const from = CHAPTERS.findIndex(x => x.id === chapter)
    const to = CHAPTERS.findIndex(x => x.id === c)
    setDir(to >= from ? 'fwd' : 'back')
    setChapter(c)
    setActiveMn(null)
    if (c !== 'diff') setFocusFile(null)
  }, [chapter])

  const openCase = useCallback((id: string) => {
    const target = getRun(id)
    if (!target) return
    setRunId(id)
    setChapter('cover')
    setDir('fwd')
    setActiveMn(null)
    setFocusFile(null)
    announce(`Dossier re-opened for ${id} — ${target.label}. Cover chapter shown.`)
  }, [announce])

  const recordEndorsement = useCallback((d: 'approved' | 'changes_requested', note: string) => {
    setEndorsements(prev => [...prev, { runId: run.id, by: 'reviewer (this session)', decision: d, note, at: new Date().toISOString() }])
  }, [run.id])

  const recordDecision = useCallback((a: 'inspect' | 'discard' | 'escalate') => {
    const at = new Date().toISOString()
    setDecision({ action: a, at })
    const labels: Record<string, string> = { inspect: 'Inspect workspace', discard: 'Discard workspace', escalate: 'Escalate' }
    announce(`Decision recorded for run-5b6f30: ${labels[a]} — ${at} (mock). The workspace was not touched by this record.`)
  }, [announce])

  // reading progress + reset on chapter / case change
  const measure = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const max = el.scrollHeight - el.clientHeight
    setProgress(max <= 8 ? 1 : Math.min(1, Math.max(0, el.scrollTop / max)))
  }, [])

  useEffect(() => {
    const el = scrollRef.current
    if (el) el.scrollTo({ top: 0, behavior: 'auto' })
    setProgress(0)
    const raf = window.requestAnimationFrame(measure)
    return () => window.cancelAnimationFrame(raf)
  }, [chapter, runId, measure])

  // the VERIFIED stamp lands once per case, when Attestation first opens
  const stampDue =
    chapter === 'attestation' &&
    run.bundle != null &&
    run.bundle.verification.state === 'VERIFIED' &&
    !stampedRef.current.has(run.id)

  useEffect(() => {
    if (stampDue && run.bundle) {
      stampedRef.current.add(run.id)
      announce(`Verification stamp recorded: VERIFIED — exit ${run.bundle.verification.exit_code}, verified ${fStamp(run.bundle.verification.verified_at)}.`)
    }
  }, [stampDue, run.id, run.bundle, announce])

  // Esc closes the chapters menu
  useEffect(() => {
    if (!tocOpen) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setTocOpen(false) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [tocOpen])

  const ctx: DsCtxValue = {
    run,
    activeMn,
    setActiveMn,
    announce,
    goToChapter,
    openCase,
    focusFile,
    setFocusFile,
    endorsements,
    recordEndorsement,
    decision,
    recordDecision,
    q,
    setQ,
    flt,
    setFlt,
  }

  const chapterNode = (() => {
    switch (chapter) {
      case 'cover': return <CoverChapter />
      case 'mandate': return <MandateChapter />
      case 'execution': return <ExecutionChapter />
      case 'diff': return <DiffChapter />
      case 'attestation': return <AttestationChapter land={stampDue} />
      case 'recovery': return <RecoveryChapter />
      case 'authority': return <AuthorityChapter />
      case 'register': return <RegisterChapter />
    }
  })()

  return (
    <div className="ds-root ds-dossier">
      <DsCtx.Provider value={ctx}>
        <div className="ds-book">
          <Toc chapter={chapter} run={run} onGo={goToChapter} open={tocOpen} setOpen={setTocOpen} />
          <section className="ds-sheet" aria-label={`Evidence dossier, case ${run.id}`}>
            <div className="ds-binding" aria-hidden="true" />
            <RunningHead chapter={meta} caseId={run.id} progress={progress} q={q} setQ={setQ} />
            <div className="ds-scroll" ref={scrollRef} onScroll={measure}>
              <div className="ds-page" key={`${run.id}:${chapter}`} data-dir={dir}>
                <div className="ds-body">{chapterNode}</div>
              </div>
            </div>
            <Folio folio={meta.folio} />
          </section>
        </div>
        <div className="vh" role="status" aria-live="polite">{liveMsg}</div>
      </DsCtx.Provider>
    </div>
  )
}

// ── preview tile: a miniature dossier, pure CSS, non-interactive ────────────

export function PreviewTile() {
  return (
    <div
      className="ds-root ds-tile"
      role="img"
      aria-label="Concept 03 — Editorial Evidence Dossier: a miniature case file; warm paper sheet with stitched binding dots, oxblood running-head line, drop cap, ruled mini table and a tilted VERIFIED stamp."
    >
      <div className="ds-tile-book">
        <div className="ds-tile-spine" />
        <div className="ds-tile-page">
          <div className="ds-tile-rh">
            <span className="ds-tile-rh-l" />
            <span className="ds-tile-rh-r" />
          </div>
          <div className="ds-tile-rhline" />
          <div className="ds-tile-body">
            <span className="ds-tile-drop">E</span>
            <span className="ds-tile-lines">
              <span />
              <span />
              <span />
              <span className="ds-tile-line--s" />
            </span>
          </div>
          <div className="ds-tile-table">
            <span className="ds-tile-tr"><span /><span /></span>
            <span className="ds-tile-tr"><span /><span className="ds-td--ox" /></span>
            <span className="ds-tile-tr"><span /><span /></span>
          </div>
        </div>
        <span className="ds-tile-stamp">VERIFIED</span>
      </div>
    </div>
  )
}

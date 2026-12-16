// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — the transcript
// The center pane: a role="log" feed of turns. User turns are right-aligned
// ink bubbles; agent turns are paper bubbles with a teal accent bar that end
// in a mono event-id citation; tool calls, policy dividers, refusals, sealed
// verifications, approvals, quiet-hour folds and attention pings all live in
// the flow. The seal stamps once when it scrolls into view.
// ─────────────────────────────────────────────────────────────────────────────

import { Fragment, useEffect, useRef, useState } from 'react'
import type {
  AgentMsg,
  ApprovalMsg,
  FoldMsg,
  Msg,
  PingMsg,
  PolicyMsg,
  RefusalMsg,
  SealMsg,
  Thread,
  UserMsg,
} from './threads'
import {
  DigestChip,
  TierChip,
  fmtClock,
  fmtDur,
  fmtStamp,
  prefersReducedMotion,
} from './ui'

export type ApprovalDecision = { decision: 'approved' | 'changes_requested'; at: string }

// ── Day divider ─────────────────────────────────────────────────────────────

function DayDivider({ iso }: { iso: string }) {
  const d = new Date(iso)
  const label = d.toLocaleDateString('en-US', {
    timeZone: 'UTC',
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  })
  return (
    <div className="cl-day" role="separator">
      <span>{label}</span>
    </div>
  )
}

// ── System note (thread banners, inferred-mandate notes) ────────────────────

function SysNote({ text }: { text: string }) {
  return <p className="cl-sysnote">{text}</p>
}

// ── User turn — right-aligned ink bubble ────────────────────────────────────

function UserBubble({ msg }: { msg: UserMsg }) {
  return (
    <div className={`cl-turn cl-turn--user${msg.id.startsWith('live-') ? ' is-new' : ''}`}>
      <div className="cl-bubble cl-bubble--user">
        <p className="cl-bubble-text">{msg.text}</p>
        {msg.meta != null && <p className="cl-bubble-meta">{msg.meta}</p>}
      </div>
      <p className="cl-turn-time cl-turn-time--user">{fmtClock(msg.at)}</p>
    </div>
  )
}

// ── Agent turn — paper bubble, teal accent bar, event-id citation ───────────

function AgentBubble({ msg }: { msg: AgentMsg }) {
  return (
    <div className={`cl-turn cl-turn--agent${msg.id.startsWith('live-') ? ' is-new' : ''}`}>
      <span className="cl-agent-bar" aria-hidden="true" />
      <div className="cl-agent-stack">
        <div className="cl-bubble cl-bubble--agent">
          <p className="cl-bubble-text">{msg.text}</p>
        </div>
        {msg.tools != null &&
          msg.tools.map((tc) => (
            <ToolCallCard
              key={tc.id}
              tool={tc.tool}
              argv={tc.argv_or_target}
              tier={tc.tier}
              outcome={tc.outcome}
              duration={tc.duration_ms}
              pre={tc.pre_sha256}
              post={tc.post_sha256}
              summary={tc.summary}
            />
          ))}
        {msg.diff != null && <DiffCard label={msg.diff.label} body={msg.diff.body} />}
        {msg.digests != null && msg.digests.length > 0 && (
          <p className="cl-digestrow">
            {msg.digests.map((d) => (
              <DigestChip key={d.label} hash={d.hash} label={d.label} />
            ))}
          </p>
        )}
        <p className="cl-cite">
          <span className="cl-cite-mark" aria-hidden="true" />
          {msg.cite}
          <span className="cl-cite-time"> · {fmtClock(msg.at)}</span>
        </p>
      </div>
    </div>
  )
}

// ── Tool call card — compact, expandable to pre/post digests ────────────────

function ToolCallCard({
  tool,
  argv,
  tier,
  outcome,
  duration,
  pre,
  post,
  summary,
}: {
  tool: string
  argv: string
  tier: 'T1' | 'T2'
  outcome: 'allow' | 'deny' | 'ask'
  duration?: number
  pre?: string
  post?: string
  summary: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className={`cl-tool${open ? ' is-open' : ''}`}>
      <div className="cl-tool-head">
        <span className="cl-tool-name">{tool}</span>
        <span className="cl-tool-argv" title={argv}>
          {argv}
        </span>
        <span className="cl-tool-side">
          {outcome !== 'allow' && (
            <span className={`cl-chip cl-chip--${outcome === 'deny' ? 'brick' : 'amber'}`}>
              {outcome === 'deny' ? 'denied' : 'interrupted'}
            </span>
          )}
          <TierChip tier={tier} />
          {duration != null && <span className="cl-tool-dur">{fmtDur(duration)}</span>}
        </span>
      </div>
      <p className="cl-tool-summary">{summary}</p>
      <button
        type="button"
        className="cl-tool-expand"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? 'Collapse' : 'Expand'}
      </button>
      {open && (
        <div className="cl-tool-detail">
          <code className="cl-tool-fullargv">{argv}</code>
          {pre != null && <DigestChip hash={pre} label="pre-execution content digest" prefix="pre" />}
          {post != null && <DigestChip hash={post} label="post-execution content digest" prefix="post" />}
          {pre == null && post == null && (
            <p className="cl-tool-nodigest">No content digests — this call does not mutate files.</p>
          )}
          <p className="cl-tool-note">
            {tier === 'T2'
              ? 'Mediated through the record proxy — journalled before the decision.'
              : 'Observed from outside the harness — a file delta is never upgraded to a tool call.'}
          </p>
        </div>
      )}
    </div>
  )
}

// ── Inline diff card ────────────────────────────────────────────────────────

function DiffCard({ label, body }: { label: string; body: string }) {
  const lines = body.split('\n')
  return (
    <div className="cl-diff" tabIndex={0} role="region" aria-label={`Unified diff — ${label}`}>
      <p className="cl-diff-label">{label}</p>
      <pre className="cl-diff-body">
        {lines.map((ln, i) => (
          <span
            key={i}
            className={
              ln.startsWith('+++') || ln.startsWith('---')
                ? 'cl-dl cl-dl--meta'
                : ln.startsWith('+')
                  ? 'cl-dl cl-dl--add'
                  : ln.startsWith('-')
                    ? 'cl-dl cl-dl--del'
                    : ln.startsWith('@')
                      ? 'cl-dl cl-dl--hunk'
                      : 'cl-dl'
            }
          >
            {ln || ' '}
          </span>
        ))}
      </pre>
    </div>
  )
}

// ── Policy divider — small, centered ────────────────────────────────────────

function PolicyDivider({ msg }: { msg: PolicyMsg }) {
  const { rec } = msg
  const head = rec.decision === 'STATUS_APPROVED' ? 'POLICY_CLEARED' : 'POLICY_BLOCKED'
  const gate =
    rec.decision !== 'STATUS_APPROVED'
      ? 'denied by rule'
      : rec.requires_human_gate
        ? 'human gate required for the real migration'
        : 'no human gate required'
  return (
    <div className="cl-poldiv" role="separator">
      <span className="cl-poldiv-rule" aria-hidden="true" />
      <span className="cl-poldiv-text">
        <span className={`cl-poldiv-mark cl-poldiv-mark--${rec.decision === 'STATUS_APPROVED' ? 'teal' : 'brick'}`} aria-hidden="true" />
        {head} — risk {rec.risk_score.toFixed(2)} — {gate}
      </span>
      <span className="cl-poldiv-rule" aria-hidden="true" />
      <span className="cl-poldiv-sub">
        {rec.permission} · {rec.id} · {fmtClock(rec.at)}
      </span>
    </div>
  )
}

// ── Refusal card — brick border, exact rule text ────────────────────────────

function RefusalCard({ msg }: { msg: RefusalMsg }) {
  const { rec } = msg
  return (
    <div className="cl-refusal">
      <div className="cl-refusal-head">
        <p className="cl-refusal-title">Denied by rule</p>
        <span className="cl-chip cl-chip--brick">risk {rec.risk_score.toFixed(2)}</span>
      </div>
      <p className="cl-refusal-prop">
        <span className="cl-refusal-k">proposed</span>
        <code>{rec.proposed}</code>
      </p>
      <p className="cl-refusal-prop">
        <span className="cl-refusal-k">anti-goal</span>
        <span>{rec.anti_goal_match}</span>
      </p>
      <p className="cl-refusal-reason">{rec.reason}</p>
      <p className="cl-refusal-foot">
        <span className="cl-badge">{rec.journalled_before_decision ? 'journaled before decision' : ''}</span>
        <span className="cl-refusal-perm">
          {rec.permission} · {fmtClock(rec.at)}
        </span>
      </p>
    </div>
  )
}

// ── Sealed verification card — stamps once on scroll into view ──────────────

function SealCard({ msg }: { msg: SealMsg }) {
  const { bundle } = msg
  const cardRef = useRef<HTMLDivElement>(null)
  const [stamped, setStamped] = useState(false)

  useEffect(() => {
    if (prefersReducedMotion()) {
      setStamped(true)
      return
    }
    const el = cardRef.current
    if (el == null) return
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((en) => en.isIntersecting)) {
          setStamped(true)
          io.disconnect()
        }
      },
      { threshold: 0.12 },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [])

  const ok = bundle.verification.state === 'VERIFIED'
  const failed = bundle.verification.checks.filter((c) => !c.ok)
  return (
    <div
      ref={cardRef}
      className={`cl-seal${ok ? '' : ' cl-seal--broken'}${stamped ? ' is-stamped' : ''}`}
    >
      <div className="cl-seal-head">
        <span className="cl-seal-disc" aria-hidden="true">
          <span className="cl-seal-disc-ring">
            <span className="cl-seal-disc-state">{bundle.verification.state === 'VERIFIED' ? 'VERIFIED' : 'INCOMPLETE'}</span>
            <span className="cl-seal-disc-exit">exit {bundle.verification.exit_code}</span>
          </span>
        </span>
        <div className="cl-seal-titlewrap">
          <p className="cl-seal-title">Sealed verification</p>
          <p className="cl-seal-sub">
            {bundle.bundle_id} · {fmtStamp(bundle.verification.verified_at)}
          </p>
          <span className={`cl-chip cl-chip--${ok ? 'teal' : 'amber'}`}>
            {bundle.verification.state} · exit {bundle.verification.exit_code}
          </span>
        </div>
      </div>
      <ul className="cl-seal-checks">
        {bundle.verification.checks.map((c) => (
          <li key={c.name} className={`cl-check${c.ok ? '' : ' is-fail'}`}>
            <span className={`cl-check-mark${c.ok ? '' : ' is-fail'}`} aria-hidden="true">
              {c.ok ? '✓' : '✗'}
            </span>
            <span className="cl-check-name">{c.name}</span>
            <span className="cl-check-detail">{c.detail}</span>
          </li>
        ))}
      </ul>
      <p className="cl-seal-sig">
        {bundle.signature.algorithm} · {bundle.signature.key_id} · self-asserted (no pin)
      </p>
      {!ok && failed.length > 0 && (
        <p className="cl-seal-note">
          {failed.length} of {bundle.verification.checks.length} checks failed. A missing item is named,
          never blanked — INCOMPLETE is a property of the evidence, not a verdict on the code.
        </p>
      )}
      {ok && (
        <p className="cl-seal-note">
          {bundle.signature.key_trust}
        </p>
      )}
    </div>
  )
}

// ── Approval card — interactive; flips to a decided state ───────────────────

function ApprovalCard({
  msg,
  decision,
  onDecide,
}: {
  msg: ApprovalMsg
  decision?: ApprovalDecision
  onDecide: (specId: string, decision: 'approved' | 'changes_requested') => void
}) {
  const { spec } = msg
  const seeded = spec.seeded
  const decided: ApprovalDecision | undefined =
    seeded != null ? { decision: seeded.decision, at: seeded.at } : decision

  return (
    <div className={`cl-approval${decided ? ' is-decided' : ''}${seeded ? ' is-seeded' : ''}`}>
      <div className="cl-approval-head">
        <p className="cl-approval-k">{decided ? 'Decision recorded' : 'Approval requested'}</p>
        <span className="cl-approval-run">{spec.runId}</span>
      </div>
      <p className="cl-approval-title">{spec.title}</p>
      <p className="cl-approval-body">{spec.body}</p>
      {spec.options != null && spec.options.length > 0 && (
        <ul className="cl-approval-opts">
          {spec.options.map((o) => (
            <li key={o}>{o}</li>
          ))}
        </ul>
      )}
      {decided == null ? (
        <div className="cl-approval-actions">
          <button
            type="button"
            className="cl-btn cl-btn--solid"
            onClick={() => onDecide(spec.id, 'approved')}
          >
            Approve
          </button>
          <button type="button" className="cl-btn" onClick={() => onDecide(spec.id, 'changes_requested')}>
            Request changes
          </button>
        </div>
      ) : (
        <div className="cl-approval-decided">
          <span
            className={`cl-chip cl-chip--${decided.decision === 'approved' ? 'teal' : 'amber'}`}
          >
            {decided.decision === 'approved' ? 'approved' : 'changes requested'}
          </span>
          <p className="cl-approval-byline">
            decided {fmtStamp(decided.at)} · by human:reviewer (asserted)
          </p>
          {seeded != null ? (
            <p className="cl-approval-note">{seeded.note}</p>
          ) : (
            <p className="cl-approval-note">recorded locally in this concept only</p>
          )}
          {seeded == null && (
            <p className="cl-approval-note">This decision does not change any runtime state — none is connected.</p>
          )}
        </div>
      )}
      <p className="cl-cite cl-cite--card">
        <span className="cl-cite-mark" aria-hidden="true" />
        {spec.cite}
        <span className="cl-cite-time"> · {fmtClock(msg.at)}</span>
      </p>
    </div>
  )
}

// ── Quiet-hours fold card ───────────────────────────────────────────────────

function FoldCard({ msg }: { msg: FoldMsg }) {
  const [open, setOpen] = useState(false)
  return (
    <div className={`cl-fold${open ? ' is-open' : ''}`}>
      <div className="cl-fold-head">
        <span className="cl-fold-corner" aria-hidden="true" />
        <p className="cl-fold-title">{msg.title}</p>
        <button
          type="button"
          className="cl-tool-expand"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? 'Collapse' : 'Expand'}
        </button>
      </div>
      {open && (
        <ul className="cl-fold-items">
          {msg.items.map((a) => (
            <li key={a.id} className="cl-fold-item">
              <span className={`cl-chip cl-chip--${a.severity === 'critical' ? 'brick' : a.severity === 'warning' ? 'amber' : 'idle'}`}>
                {a.severity}
              </span>
              <div className="cl-fold-itembody">
                <p className="cl-fold-itemtitle">{a.title}</p>
                <p className="cl-fold-itemdetail">{a.detail}</p>
                <p className="cl-fold-itemmeta">
                  {a.run_id} · {fmtStamp(a.at)}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// ── Attention ping ──────────────────────────────────────────────────────────

function PingCard({ msg }: { msg: PingMsg }) {
  const { item } = msg
  const tone = item.severity === 'critical' ? 'brick' : item.severity === 'warning' ? 'amber' : 'idle'
  return (
    <div className="cl-turn cl-turn--agent">
      <span className="cl-agent-bar" aria-hidden="true" />
      <div className="cl-agent-stack">
        <div className="cl-ping">
          <p className="cl-ping-head">
            <span className={`cl-chip cl-chip--${tone}`}>{item.severity}</span>
            <span className="cl-ping-title">{item.title}</span>
          </p>
          <p className="cl-ping-detail">{item.detail}</p>
        </div>
        <p className="cl-cite">
          <span className="cl-cite-mark" aria-hidden="true" />
          {msg.cite}
          <span className="cl-cite-time"> · {fmtClock(msg.at)}</span>
        </p>
      </div>
    </div>
  )
}

// ── Gap divider ─────────────────────────────────────────────────────────────

function GapDivider({ label, at }: { label: string; at: string }) {
  return (
    <div className="cl-gap" role="separator">
      <span className="cl-gap-rule" aria-hidden="true" />
      <span className="cl-gap-label">
        {label} · {fmtClock(at)}
      </span>
      <span className="cl-gap-rule" aria-hidden="true" />
    </div>
  )
}

// ── Typing indicator ────────────────────────────────────────────────────────

function TypingDots() {
  return (
    <div className="cl-turn cl-turn--agent cl-typing" aria-label="Agent is typing">
      <span className="cl-agent-bar" aria-hidden="true" />
      <div className="cl-bubble cl-bubble--agent cl-bubble--typing">
        <span className="cl-tdot" aria-hidden="true" />
        <span className="cl-tdot" aria-hidden="true" />
        <span className="cl-tdot" aria-hidden="true" />
      </div>
    </div>
  )
}

// ── Row dispatch ────────────────────────────────────────────────────────────

function MessageRow({
  msg,
  decision,
  onDecide,
}: {
  msg: Msg
  decision?: ApprovalDecision
  onDecide: (specId: string, d: 'approved' | 'changes_requested') => void
}) {
  switch (msg.kind) {
    case 'sys':
      return <SysNote text={msg.text} />
    case 'user':
      return <UserBubble msg={msg} />
    case 'agent':
      return <AgentBubble msg={msg} />
    case 'policy':
      return <PolicyDivider msg={msg} />
    case 'refusal':
      return <RefusalCard msg={msg} />
    case 'seal':
      return <SealCard msg={msg} />
    case 'approval':
      return <ApprovalCard msg={msg} decision={decision} onDecide={onDecide} />
    case 'fold':
      return <FoldCard msg={msg} />
    case 'ping':
      return <PingCard msg={msg} />
    case 'gap':
      return <GapDivider label={msg.label} at={msg.at} />
  }
}

// ── The transcript ──────────────────────────────────────────────────────────

export function Transcript({
  thread,
  typing,
  decisions,
  onDecide,
}: {
  thread: Thread
  typing: boolean
  decisions: Record<string, ApprovalDecision>
  onDecide: (specId: string, d: 'approved' | 'changes_requested') => void
}) {
  const scrollRef = useRef<HTMLDivElement>(null)

  // Keep the feed pinned to the newest turn — on thread switch and on append.
  useEffect(() => {
    const el = scrollRef.current
    if (el == null) return
    el.scrollTop = el.scrollHeight
  }, [thread.id, thread.messages.length, typing])

  let prevDay = ''
  return (
    <div
      className="cl-scroll"
      ref={scrollRef}
      role="log"
      aria-live="polite"
      aria-label={`${thread.title} — conversation transcript`}
    >
      <div className="cl-feed">
        {thread.messages.map((m) => {
          const day = m.at.slice(0, 10)
          const showDay = day !== prevDay
          prevDay = day
          return (
            <Fragment key={m.id}>
              {showDay && <DayDivider iso={m.at} />}
              <MessageRow
                msg={m}
                decision={decisions[m.kind === 'approval' ? m.spec.id : '']}
                onDecide={onDecide}
              />
            </Fragment>
          )
        })}
        {typing && <TypingDots />}
      </div>
    </div>
  )
}

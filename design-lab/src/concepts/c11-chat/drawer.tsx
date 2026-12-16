// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — the follow-along context drawer
// The right pane mirrors the selected thread: mandate card, policy profile
// with an inspectable sha256, budget meters from mandate.scope.budget, sandbox
// spec, workspace deltas and the run's caveat. Ambient threads get the ledger
// overview instead — workspaces, agent roster, attention queue, trust notes.
// ─────────────────────────────────────────────────────────────────────────────

import type { ReactNode } from 'react'
import type { Run } from '../../data/types'
import { AGENTS, ATTENTION, RUNS, TRUST_NOTES, WORKSPACES, getRun } from '../../data/scenario'
import type { Thread } from './threads'
import { DigestChip, fmtDur, fmtInt } from './ui'

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="cl-ctx-sec">
      <h3 className="cl-ctx-h">{title}</h3>
      {children}
    </section>
  )
}

function KV({ k, v, mono }: { k: string; v: ReactNode; mono?: boolean }) {
  return (
    <p className="cl-kv">
      <span className="cl-kv-k">{k}</span>
      <span className={`cl-kv-v${mono ? ' cl-kv-v--mono' : ''}`}>{v}</span>
    </p>
  )
}

/** Wall-clock meter: honest — fill is duration vs authorized budget. */
function Meter({ label, value, max, note }: { label: string; value?: number; max: number; note: string }) {
  const pct = value != null ? Math.min(100, Math.round((value / max) * 100)) : 100
  return (
    <div className="cl-meter">
      <p className="cl-meter-label">
        <span>{label}</span>
        <span className="cl-meter-note">{note}</span>
      </p>
      <div className="cl-meter-track" role="img" aria-label={`${label} — ${note}`}>
        <span className="cl-meter-fill" style={{ width: `${value == null ? 100 : pct}%` }} />
      </div>
    </div>
  )
}

function RunContext({ run }: { run: Run }) {
  const m = run.mandate
  const sb = run.sandbox
  const budgetTokens = m.scope.budget.tokens
  const budgetMin = m.scope.budget.wall_clock_minutes
  return (
    <>
      <Section title="Mandate">
        <div className="cl-ctx-card">
          <KV k="id" v={m.id} mono />
          <KV k="requester" v={m.requester_asserted.kind} mono />
          <KV k="requester id" v={m.requester_asserted.id} mono />
          <KV k="basis" v={m.basis} />
          <KV k="identity assurance" v={m.identity_assurance} />
          <KV k="permission mode" v={m.scope.permission_mode} />
          <KV k="workspace" v={m.scope.workspace} mono />
        </div>
      </Section>

      <Section title="Policy profile">
        <div className="cl-ctx-card">
          <KV k="profile" v={m.policy.profile} mono />
          <KV k="label" v={m.policy.label} mono />
          <p className="cl-ctx-digestrow">
            <span className="cl-kv-k">sha256</span>
            <DigestChip hash={m.policy.sha256} label={`policy profile ${m.policy.profile}`} />
          </p>
          <p className="cl-ctx-fine">
            Deterministic rule table — no model is ever consulted for a verdict.
          </p>
        </div>
      </Section>

      <Section title="Budget (authorized)">
        <div className="cl-ctx-card">
          <Meter
            label="tokens"
            max={budgetTokens}
            note={`${fmtInt(budgetTokens)} authorized`}
          />
          <Meter
            label="wall clock"
            value={run.duration_ms}
            max={budgetMin * 60_000}
            note={`${fmtDur(run.duration_ms)} of ${budgetMin} min`}
          />
          <p className="cl-ctx-fine">
            Token usage per run is not part of the seeded record — no number is invented.
          </p>
        </div>
      </Section>

      <Section title="Sandbox">
        <div className="cl-ctx-card">
          <KV k="backend" v={sb.backend} mono />
          <KV k="isolation" v={sb.isolation} mono />
          <KV k="memory" v={`${fmtInt(sb.memory_mb)} MB`} />
          <KV k="cpu" v={`${sb.cpu_cores} core${sb.cpu_cores === 1 ? '' : 's'}`} />
          <KV k="timeout" v={`${fmtInt(sb.timeout_seconds)} s`} />
          <KV k="network" v={sb.network ? 'allowed' : 'denied'} />
          <KV k="jail" v={sb.workspace_jail} mono />
        </div>
      </Section>

      <Section title="Workspace delta">
        <div className="cl-ctx-card">
          {run.workspace.files.length === 0 ? (
            <p className="cl-ctx-fine">
              No workspace changes — both proposals were denied before execution.
            </p>
          ) : (
            <ul className="cl-files">
              {run.workspace.files.map((f) => (
                <li key={f.path} className="cl-file">
                  <p className="cl-file-path" title={f.path}>{f.path}</p>
                  <p className="cl-file-stat">
                    <span className={`cl-chip cl-chip--${f.status === 'created' ? 'teal' : 'idle'}`}>{f.status}</span>
                    <span className="cl-file-nums">
                      +{f.additions} −{f.deletions}
                    </span>
                  </p>
                  <DigestChip hash={f.sha256} label={`file digest — ${f.path}`} />
                </li>
              ))}
            </ul>
          )}
        </div>
      </Section>

      {run.recovery != null && (
        <Section title="Recovery">
          <div className="cl-ctx-card">
            <KV k="crash" v={`${run.recovery.crash.state}${run.recovery.crash.signal ? ` (${run.recovery.crash.signal})` : ''}`} mono />
            <KV k="interruption" v={run.recovery.interruption} />
            <KV k="outcome" v={run.recovery.outcome} mono />
            <KV k="checkpoints" v={run.recovery.checkpoints.map((c) => c.id).join(', ')} mono />
          </div>
        </Section>
      )}

      <Section title="Caveat">
        <blockquote className="cl-caveat">{run.caveat}</blockquote>
      </Section>
    </>
  )
}

function AmbientContext() {
  return (
    <>
      <Section title="The ledger, at a glance">
        <div className="cl-ctx-card">
          <KV k="runs" v={String(RUNS.length)} />
          <KV k="workspaces" v={String(WORKSPACES.length)} />
          <KV k="agents" v={String(AGENTS.length)} />
          <KV k="attention items" v={`${ATTENTION.length} (${ATTENTION.filter((a) => a.severity === 'critical').length} critical)`} />
        </div>
      </Section>

      <Section title="Workspaces">
        <ul className="cl-ctx-list">
          {WORKSPACES.map((w) => (
            <li key={w.path}>
              <p className="cl-ctx-listmain">
                {w.label} <span className="cl-ctx-listmono">{w.runs} run{w.runs === 1 ? '' : 's'}</span>
              </p>
              <p className="cl-ctx-listsub">
                {w.path} · {w.open_attention} open attention
              </p>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Agent roster">
        <ul className="cl-ctx-list">
          {AGENTS.map((a) => (
            <li key={a.role}>
              <p className="cl-ctx-listmain">
                {a.role} <span className="cl-ctx-listmono">{a.kind}</span>
              </p>
              <p className="cl-ctx-listsub">{a.description}</p>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Honesty notes">
        <ul className="cl-trust">
          {TRUST_NOTES.map((n) => (
            <li key={n.id}>
              <p className="cl-trust-h">{n.headline}</p>
              <p className="cl-trust-b">{n.body}</p>
            </li>
          ))}
        </ul>
      </Section>
    </>
  )
}

export function ContextDrawer({
  thread,
  onClose,
}: {
  thread: Thread
  onClose?: () => void
}) {
  const run = thread.runId != null ? getRun(thread.runId) : undefined
  return (
    <div className="cl-ctx-inner">
      <div className="cl-ctx-head">
        <h2 className="cl-ctx-title">Context</h2>
        <p className="cl-ctx-follows">
          follows <span className="cl-ctx-follows-id">{thread.title}</span>
        </p>
        {onClose != null && (
          <button type="button" className="cl-iconbtn" aria-label="Close context drawer" onClick={onClose}>
            <span className="cl-x" aria-hidden="true" />
          </button>
        )}
      </div>
      <div className="cl-ctx-scroll">
        {run != null ? <RunContext run={run} /> : <AmbientContext />}
      </div>
    </div>
  )
}

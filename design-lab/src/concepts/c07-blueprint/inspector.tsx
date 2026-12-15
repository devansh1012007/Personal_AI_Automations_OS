// ─────────────────────────────────────────────────────────────────────────────
// Concept 07 · Blueprint Engineering World — the inspector drawer
//
// Selecting a node opens its DETAIL SHEET: a mini drawing sheet where the
// node's full data is typeset as dimensioned callouts — a label, a leader
// line, a value. Dense where the canvas is sparse.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useRef, useState, type ReactNode } from 'react'

import type { Run, ChangedFile, TestResult } from '../../data/types'
import { ATTENTION, RUNS } from '../../data/scenario'
import { DECISION_LABELS } from './graph'
import {
  fmtBytes, fmtClock, fmtDur, shortSha, tierTag,
  type DecisionChoice, type GNode,
} from './layout'

// ── Small building blocks ────────────────────────────────────────────────────

const cx = (...xs: Array<string | false | undefined | null>) => xs.filter(Boolean).join(' ')

function Callout({ k, v, tone }: { k: string; v: ReactNode; tone?: 'warn' | 'deny' | 'ok' }) {
  return (
    <div className={cx('bp-co', tone && `is-${tone}`)}>
      <span className="bp-co-k">{k}</span>
      <span className="bp-co-line" aria-hidden="true" />
      <span className="bp-co-v">{v}</span>
    </div>
  )
}

function Section({ title, children, note }: { title: string; children: ReactNode; note?: string }) {
  return (
    <section className="bp-sec">
      <h4 className="bp-sec-h">{title}</h4>
      {note && <p className="bp-sec-note">{note}</p>}
      {children}
    </section>
  )
}

function StampChip({ text, tone }: { text: string; tone: 'ok' | 'warn' | 'deny' | 'dim' }) {
  return <span className={cx('bp-chip', `is-${tone}`)}>{text}</span>
}

// ── Inspector props ──────────────────────────────────────────────────────────

export interface InspectorProps {
  run: Run
  node: GNode
  decision: DecisionChoice | null
  reducedMotion: boolean
  onClose: () => void
  onOpenLedger: () => void
  onOpenDiffFile: (path: string) => void
  onDecide: (choice: DecisionChoice) => void
  onShowNode: (id: string) => void
  announce: (msg: string) => void
}

// ── Verification panel with the RE-VERIFY (MOCK) sequence ────────────────────

function VerifyPanel({ run, reducedMotion, announce }: { run: Run; reducedMotion: boolean; announce: (m: string) => void }) {
  const bundle = run.bundle!
  const v = bundle.verification
  const [lit, setLit] = useState(v.checks.length)
  const [running, setRunning] = useState(false)
  const [done, setDone] = useState(false)
  const timers = useRef<number[]>([])

  useEffect(
    () => () => {
      timers.current.forEach((t) => window.clearTimeout(t))
    },
    [],
  )

  const start = () => {
    if (running) return
    setRunning(true)
    setDone(false)
    setLit(0)
    const finish = () => {
      const ok = v.checks.filter((c) => c.ok).length
      setDone(true)
      setRunning(false)
      setLit(v.checks.length)
      announce(`Re-verification complete (mock): ${ok} of ${v.checks.length} checks passed. State ${v.state}.`)
    }
    if (reducedMotion) {
      finish()
      return
    }
    v.checks.forEach((_, i) => {
      timers.current.push(window.setTimeout(() => setLit(i + 1), 240 * (i + 1)))
    })
    timers.current.push(window.setTimeout(finish, 240 * (v.checks.length + 1)))
  }

  return (
    <>
      <Section title="SEVEN CHECKS" note={`verified at ${fmtClock(v.verified_at)} · exit code ${v.exit_code}`}>
        <div className="bp-checks">
          {v.checks.map((c, i) => (
            <div key={c.name} className={cx('bp-check', i < lit && 'is-lit', !c.ok && 'is-bad')}>
              <span className="bp-check-ok">{c.ok ? 'OK' : '✗'}</span>
              <span className="bp-check-name">{c.name}</span>
              <span className="bp-check-detail">{c.detail}</span>
            </div>
          ))}
        </div>
        <button type="button" className="bp-btn is-verify" onClick={start} disabled={running}>
          {running ? 'RE-RUNNING…' : 'RE-VERIFY (MOCK)'}
        </button>
        <p className={cx('bp-rv-result', done && 'is-on')} role="status">
          {done
            ? `STATE ${v.state} — re-landed (mock re-run; key still self-asserted, no pin)`
            : '\u00a0'}
        </p>
      </Section>
      <Section title="SIGNATURE">
        <Callout k="algorithm" v={bundle.signature.algorithm} />
        <Callout k="key" v={bundle.signature.key_id} />
        <Callout k="trust" v="self-asserted (no pin)" tone="warn" />
        <Callout k="signed over" v={bundle.signature.signed_over} />
        <p className="bp-sec-note">{bundle.signature.key_trust}</p>
      </Section>
      <Section title="REPORT — ELEVEN ITEMS" note="§6.2 items, verbatim labels">
        <ol className="bp-report">
          {bundle.report.map((item) => (
            <li key={item.n} className={cx('bp-report-item', !item.present && 'is-absent')}>
              <span className="bp-report-n">{item.n}</span>
              <span className="bp-report-body">
                <span className="bp-report-label">{item.label}</span>
                <span className="bp-report-value">{item.value}</span>
                {item.absence_reason && <span className="bp-report-absent">{item.absence_reason}</span>}
                <span className="bp-report-prov">{item.provenance}</span>
              </span>
            </li>
          ))}
        </ol>
      </Section>
    </>
  )
}

// ── Bundle chain — a dimensioned chain, GENESIS → … → chain_root ─────────────

function BundleChain({ run }: { run: Run }) {
  const b = run.bundle!
  return (
    <div className="bp-chain">
      <div className="bp-chain-gen">GENESIS</div>
      {b.sections.map((s) => (
        <div key={s.name} className="bp-chain-link">
          <span className="bp-chain-name">{s.name}</span>
          <span className="bp-co-line" aria-hidden="true" />
          <span className="bp-chain-sha">{shortSha(s.sha256, 10)}</span>
        </div>
      ))}
      <div className="bp-chain-root">
        <span>CHAIN ROOT</span>
        <span className="bp-chain-sha">{shortSha(b.chain_root, 10)}</span>
      </div>
    </div>
  )
}

// ── Tests ledger (always text, observed/asserted always visible) ─────────────

function TestLedger({ tests }: { tests: TestResult[] }) {
  return (
    <div className="bp-tests">
      {tests.map((t) => (
        <div key={t.name} className={cx('bp-test', t.state === 'fail' && 'is-fail')}>
          <span className={cx('bp-test-state', t.state === 'pass' ? 'is-ok' : 'is-deny')}>
            {t.state === 'pass' ? 'PASS' : 'FAIL'}
          </span>
          <span className="bp-test-name">{t.name}</span>
          <span className="bp-test-meta">
            {fmtDur(t.duration_ms)} ·{' '}
            {t.source === 'observed' ? (
              <span className="is-ok">OBSERVED{t.tier ? ` (${t.tier})` : ''}</span>
            ) : (
              <span className="is-warn">ASSERTED</span>
            )}
          </span>
          {t.note && <span className="bp-test-note">{t.note}</span>}
        </div>
      ))}
    </div>
  )
}

// ── Diff file list ───────────────────────────────────────────────────────────

function DiffFileList({ files, onOpen }: { files: ChangedFile[]; onOpen: (p: string) => void }) {
  return (
    <div className="bp-files">
      {files.map((f) => (
        <button key={f.path} type="button" className="bp-file" onClick={() => onOpen(f.path)}>
          <span className={cx('bp-file-status', `is-${f.status}`)}>{f.status.toUpperCase()}</span>
          <span className="bp-file-path">{f.path}</span>
          <span className="bp-file-delta">
            <span className="is-ok">+{f.additions}</span> <span className="is-deny">−{f.deletions}</span>
          </span>
          <span className="bp-file-sha">{shortSha(f.sha256, 10)}</span>
        </button>
      ))}
    </div>
  )
}

// ── Decision options ─────────────────────────────────────────────────────────

function DecisionOptions({
  decision,
  onDecide,
}: {
  decision: DecisionChoice | null
  onDecide: (c: DecisionChoice) => void
}) {
  const choices: DecisionChoice[] = ['inspect', 'discard', 'escalate']
  return (
    <div className="bp-opts">
      {choices.map((c) => (
        <button
          key={c}
          type="button"
          className={cx('bp-opts-btn', decision === c && 'is-chosen')}
          onClick={() => onDecide(c)}
        >
          {DECISION_LABELS[c]}
        </button>
      ))}
    </div>
  )
}

// ── Attention flag detail ────────────────────────────────────────────────────

function FlagDetail({ node, onShowNode }: { node: GNode; onShowNode: (id: string) => void }) {
  const item = ATTENTION.find((a) => a.id === node.attentionId)
  if (!item) return null
  return (
    <>
      <div className="bp-flag-meta">
        <StampChip
          text={item.severity.toUpperCase()}
          tone={item.severity === 'critical' ? 'deny' : item.severity === 'warning' ? 'warn' : 'dim'}
        />
        <span className="bp-flag-at">{fmtClock(item.at)}</span>
      </div>
      <p className="bp-flag-title">{item.title}</p>
      <p className="bp-sec-note">{item.detail}</p>
      {node.linkNodeId && (
        <button type="button" className="bp-btn" onClick={() => onShowNode(node.linkNodeId!)}>
          SHOW ON SHEET
        </button>
      )}
    </>
  )
}

// ── The inspector ────────────────────────────────────────────────────────────

export function Inspector(props: InspectorProps) {
  const { run, node, decision } = props
  const call = run.toolCalls.find((t) => t.id === node.callId)
  const pol = run.policy.find((p) => p.id === node.policyId)
  const ckpt = run.recovery?.checkpoints.find((c) => c.id === node.checkpointId)

  return (
    <aside className="bp-inspector" role="region" aria-label={`Detail sheet — ${node.label}`}>
      <header className="bp-inspector-head">
        <div>
          <p className="bp-inspector-kind">DETAIL SHEET · {node.kind.toUpperCase().replace('-', ' ')}</p>
          <h3 className="bp-inspector-title">{node.label}</h3>
          {node.sub && <p className="bp-inspector-sub">{node.sub}</p>}
        </div>
        <button type="button" className="bp-inspector-close" onClick={props.onClose} aria-label="Close detail sheet">
          ESC ✕
        </button>
      </header>
      <div className="bp-inspector-body">
        {node.kind === 'mandate' && (
          <Section
            title="MANDATE"
            note={
              run.mandate.basis === 'inferred'
                ? 'Inferred basis — recorded as evidence that authority was NOT explicitly granted.'
                : 'Explicit basis. The requester\u2019s identity is asserted, never authenticated.'
            }
          >
            <Callout k="id" v={run.mandate.id} />
            <Callout
              k="basis"
              v={run.mandate.basis.toUpperCase()}
              tone={run.mandate.basis === 'inferred' ? 'warn' : undefined}
            />
            <Callout k="identity assurance" v={run.mandate.identity_assurance} tone="warn" />
            <Callout
              k="requester (asserted)"
              v={`${run.mandate.requester_asserted.kind} · ${run.mandate.requester_asserted.id}`}
            />
            <Callout k="policy profile" v={run.mandate.policy.label} />
            <Callout k="policy sha256" v={shortSha(run.mandate.policy.sha256, 14)} />
            <Callout k="workspace" v={run.mandate.scope.workspace} />
            <Callout k="permission mode" v={run.mandate.scope.permission_mode} />
            <Callout
              k="budget"
              v={`${run.mandate.scope.budget.tokens.toLocaleString('en-US')} tok · ${run.mandate.scope.budget.wall_clock_minutes} min`}
            />
          </Section>
        )}

        {(node.kind === 'gate' || node.kind === 'proposal' || node.kind === 'denied') && pol && (
          <Section
            title="POLICY DECISION"
            note="Calls are journalled BEFORE the decision — the ledger sees proposals first. No model is ever consulted."
          >
            <Callout k="decision" v={pol.decision} tone={pol.decision === 'STATUS_BLOCKED' ? 'deny' : 'ok'} />
            <Callout k="permission" v={pol.permission} />
            <Callout k="risk score" v={pol.risk_score.toFixed(2)} tone={pol.risk_score > 0.5 ? 'deny' : undefined} />
            <Callout
              k="human gate"
              v={pol.requires_human_gate ? 'REQUIRED' : 'not required'}
              tone={pol.requires_human_gate ? 'warn' : undefined}
            />
            {pol.anti_goal_match && <Callout k="anti-goal match" v={pol.anti_goal_match} tone="deny" />}
            <Callout k="at" v={fmtClock(pol.at)} />
            <div className="bp-block">
              <span className="bp-block-k">PROPOSED</span>
              <code className="bp-block-v">{pol.proposed}</code>
            </div>
            <div className="bp-block">
              <span className="bp-block-k">REASON</span>
              <p className="bp-block-v">{pol.reason}</p>
            </div>
            {node.kind === 'denied' && (
              <p className="bp-sec-note is-deny">
                A denial proves the proxy said no. It does not prove what the harness would have done outside the proxy.
              </p>
            )}
          </Section>
        )}

        {node.kind === 'stage' && (
          <Section
            title={`PHASE — ${node.label}`}
            note={
              run.phases
                .filter((p) => p.phase === node.phase)
                .map((p) => p.note)
                .filter(Boolean)
                .join(' · ') || undefined
            }
          >
            {run.phases
              .filter((p) => p.phase === node.phase)
              .map((p, i) => (
                <Callout key={i} k={`entered ${i + 1}`} v={fmtClock(p.at)} />
              ))}
            {node.badge && <Callout k="events folded" v={node.badge} />}
            {node.phase === 'EXECUTING' && (
              <button type="button" className="bp-btn" onClick={props.onOpenLedger}>
                OPEN FULL LEDGER
              </button>
            )}
            {node.phase === 'COMMITTED' && (
              <p className="bp-sec-note">
                Mutation committed — workspace changes accepted with an owner and an authority trail.
                {run.bundle ? ' The bundle attests what was committed.' : ' No bundle was built for this run.'}
              </p>
            )}
          </Section>
        )}

        {node.kind === 'tool' && call && (
          <>
            <Section title="TOOL CALL" note={call.summary}>
              <Callout k="tool" v={call.tool} />
              <Callout k="tier" v={tierTag(call)} tone={call.tier === 'T2' ? undefined : 'warn'} />
              <Callout k="mediation" v={call.mediation} />
              <Callout k="outcome" v={call.outcome} tone={call.outcome === 'deny' ? 'deny' : 'ok'} />
              <Callout k="at" v={fmtClock(call.at)} />
              {call.duration_ms !== undefined && <Callout k="duration" v={fmtDur(call.duration_ms)} />}
              <div className="bp-block">
                <span className="bp-block-k">TARGET</span>
                <code className="bp-block-v">{call.argv_or_target}</code>
              </div>
            </Section>
            {(call.pre_sha256 || call.post_sha256) && (
              <Section title="DIGESTS" note="pre/post content digests journaled around the mutation">
                {call.pre_sha256 && <Callout k="pre sha256" v={shortSha(call.pre_sha256, 16)} />}
                {call.post_sha256 && <Callout k="post sha256" v={shortSha(call.post_sha256, 16)} />}
                {call.outcome === 'ask' && (
                  <p className="bp-sec-note is-warn">
                    No completion row — the call was interrupted. The journal holds the proposal and the pre-digest only.
                  </p>
                )}
              </Section>
            )}
            {call.tier === 'T1' && (
              <Section title="OBSERVATION, NOT MEDIATION">
                <p className="bp-sec-note">
                  Observed (T1): the delta was discovered from outside the harness. A file delta is never upgraded to a
                  tool call; a tool call the harness made outside the record proxy would be invisible here.
                </p>
              </Section>
            )}
          </>
        )}

        {node.kind === 'evidence' && node.evidenceKey === 'diff' && (
          <Section
            title="EVIDENCE · DIFF"
            note="Every file opens its hunk on the diff sheet. Unified diff, additions green, deletions red."
          >
            <DiffFileList files={run.workspace.files} onOpen={props.onOpenDiffFile} />
            <Callout k="head before" v={shortSha(run.workspace.git.head_before, 12)} />
            <Callout k="head after" v={shortSha(run.workspace.git.head_after, 12)} />
            <Callout
              k="worktree"
              v={run.workspace.git.dirty ? 'DIRTY' : 'clean'}
              tone={run.workspace.git.dirty ? 'warn' : 'ok'}
            />
            <Callout k="commits" v={String(run.workspace.git.commits)} />
          </Section>
        )}

        {node.kind === 'evidence' && node.evidenceKey === 'tests' && (
          <Section
            title="EVIDENCE · TESTS"
            note={`${
              run.bundle?.observed_tests ?? run.tests.filter((t) => t.source === 'observed').length
            } observed · ${
              run.bundle?.asserted_tests ?? run.tests.filter((t) => t.source === 'asserted').length
            } asserted. Passing tests do not establish correctness.`}
          >
            <TestLedger tests={run.tests} />
          </Section>
        )}

        {node.kind === 'evidence' && node.evidenceKey === 'bundle' && run.bundle && (
          <>
            <Section title="EVIDENCE · BUNDLE" note={`${run.bundle.schema} · ${run.bundle.location}`}>
              <Callout k="bundle id" v={run.bundle.bundle_id} />
              <Callout k="created at" v={fmtClock(run.bundle.created_at)} />
              <Callout k="observed tests" v={String(run.bundle.observed_tests)} />
              <Callout k="asserted tests" v={String(run.bundle.asserted_tests)} tone="warn" />
            </Section>
            <Section title="SIX SECTIONS">
              <div className="bp-secs">
                {run.bundle.sections.map((s) => (
                  <div key={s.name} className="bp-sec-row">
                    <span className="bp-sec-name">{s.name}</span>
                    <span className="bp-sec-sha">{shortSha(s.sha256, 10)}</span>
                    <span className="bp-sec-bytes">{fmtBytes(s.bytes)}</span>
                    <span className="bp-sec-rows">{s.rows} rows</span>
                    <span className="bp-sec-sum">{s.summary}</span>
                  </div>
                ))}
              </div>
            </Section>
            <Section title="CHAIN" note="section hash chain, re-computed from genesis by the verifier">
              <BundleChain run={run} />
            </Section>
          </>
        )}

        {node.kind === 'verify' && run.bundle && (
          <>
            <Section title="VERIFICATION STATE">
              <div className="bp-state-row">
                <StampChip
                  text={run.bundle.verification.state}
                  tone={run.bundle.verification.state === 'VERIFIED' ? 'ok' : 'warn'}
                />
                <span className="bp-sec-note">exit code {run.bundle.verification.exit_code}</span>
              </div>
              <p className="bp-sec-note">
                Verified means the bundle is intact and the recorded evidence is consistent — it is not a statement that
                the key is trusted or that capture was complete.
              </p>
            </Section>
            <VerifyPanel run={run} reducedMotion={props.reducedMotion} announce={props.announce} />
          </>
        )}

        {node.kind === 'verify' && !run.bundle && (
          <Section title="VERIFICATION STATE">
            <p className="bp-sec-note">No attested bundle exists for this run — nothing was verified.</p>
          </Section>
        )}

        {node.kind === 'crash' && run.recovery && (
          <Section title="CRASH" note={run.recovery.crash.note}>
            <Callout k="classification" v={run.recovery.crash.state} tone="deny" />
            {run.recovery.crash.signal && <Callout k="signal" v={run.recovery.crash.signal} tone="deny" />}
            {run.recovery.crash.killed_reason && (
              <Callout k="killed reason" v={run.recovery.crash.killed_reason} tone="deny" />
            )}
            <Callout k="at" v={fmtClock(run.recovery.crash.at)} />
            <Callout k="interruption" v={run.recovery.interruption} tone="warn" />
          </Section>
        )}

        {node.kind === 'checkpoint' && ckpt && (
          <Section title="CHECKPOINT" note={ckpt.note}>
            <Callout k="id" v={ckpt.id} />
            <Callout k="at" v={fmtClock(ckpt.at)} />
            <Callout k="manifest hash" v={shortSha(ckpt.manifest_hash, 16)} />
            <Callout k="files" v={String(ckpt.files)} />
          </Section>
        )}

        {node.kind === 'unknown' && (
          <>
            <Section
              title="UNKNOWN OUTCOME"
              note="Unknown is not failure. Nothing re-runs — a crash must not silently become consent."
            >
              <StampChip text="UNKNOWN" tone="warn" />
              <Callout k="interruption" v={run.recovery?.interruption ?? 'unknown'} tone="warn" />
              <Callout k="outcome" v={run.recovery?.outcome ?? 'PARKED_HUMAN'} tone="warn" />
              {decision && (
                <Callout k="decision" v={`DECIDED (MOCK) — ${DECISION_LABELS[decision]}`} tone="ok" />
              )}
            </Section>
            <Section title="WORKSPACE DRIFT" note="named, never blanked">
              {(run.recovery?.workspace_drift ?? []).map((d) => (
                <p key={d} className="bp-drift">
                  · {d}
                </p>
              ))}
            </Section>
          </>
        )}

        {node.kind === 'decision' && (
          <Section title="HUMAN DECISION" note={run.recovery?.decision_note}>
            <DecisionOptions decision={decision} onDecide={props.onDecide} />
            <p className="bp-sec-note">
              AWAITING_HUMAN is deliberately not resumable. The recorded decision lands as a revision on the title block.
            </p>
          </Section>
        )}

        {node.kind === 'decision-opt' && (
          <Section title="DECISION OPTION" note={run.recovery?.decision_note}>
            <DecisionOptions decision={decision} onDecide={props.onDecide} />
          </Section>
        )}

        {node.kind === 'recon' && (
          <Section title={`RECONCILIATION STEP ${node.number}`}>
            <p className="bp-recon-text">{run.recovery?.reconciliation[(node.number ?? 1) - 1]}</p>
            <p className="bp-sec-note">{run.recovery?.decision_note}</p>
          </Section>
        )}

        {node.kind === 'compensation' && run.recovery?.compensation && (
          <Section
            title="COMPENSATION"
            note="Compensation is a new, separately authorized action — never an undo, never history editing."
          >
            <Callout k="action" v={run.recovery.compensation.actions[node.id === 'comp-2' ? 1 : 0]} />
            <Callout
              k="status"
              v={run.recovery.compensation.statuses[node.id === 'comp-2' ? 1 : 0]}
              tone="ok"
            />
          </Section>
        )}

        {node.kind === 'registry' && (
          <Section
            title="MANDATE REGISTRY"
            note="Basis across all runs. Inferred basis is recorded as evidence that authority was NOT explicitly granted."
          >
            {RUNS.map((r) => (
              <div key={r.id} className={cx('bp-reg-row', r.mandate.basis !== 'explicit' && 'is-warn')}>
                <span className="bp-reg-id">{r.mandate.id}</span>
                <span className="bp-reg-basis">{r.mandate.basis.toUpperCase()}</span>
                <span className="bp-reg-run">{r.id}</span>
                <span className="bp-reg-req">{r.mandate.requester_asserted.id}</span>
              </div>
            ))}
          </Section>
        )}

        {node.kind === 'flag' && (
          <Section title="ATTENTION" note="Flags are pinned on the sheet near the node they concern.">
            <FlagDetail node={node} onShowNode={props.onShowNode} />
          </Section>
        )}
      </div>
    </aside>
  )
}

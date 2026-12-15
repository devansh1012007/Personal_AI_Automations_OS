// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Evidence
// Changed files (+adds/−dels, copyable sha chips), unified diff in a
// terminal-dark viewer, tests with observed/asserted provenance, commands,
// the attested bundle (6 sections + chain_root), verification checks (7 LEDs
// with a mock re-run animation), and the honest signature line.
// ─────────────────────────────────────────────────────────────────────────────
import { useCallback, useEffect, useRef, useState } from 'react'
import type { BundleSection, TestResult } from '../../data/types'
import {
  Chip, Icon, KV, Led, Panel, ScrollX, ShaChip, SourceChip, Th, TierChip, VerifyChip,
  fmtBytes, fmtDayTime, fmtDur, useCk,
} from './ui'

export function Evidence() {
  const ck = useCk()
  const run = ck.run
  const bundle = run.bundle

  return (
    <>
      <Panel
        label="Evidence"
        span={12}
        right={
          <span className="ck-panel-right ck-mono">
            {bundle ? `${bundle.bundle_id} · ${bundle.schema}` : 'no attested bundle for this lineage'}
          </span>
        }
      >
        <div className="ck-ev-head">
          <p className="ck-ev-head-goal">{run.task.goal}</p>
          {bundle ? (
            <span className="ck-ev-head-chips">
              <VerifyChip state={bundle.verification.state} />
              <Chip tone="neutral">exit {bundle.verification.exit_code}</Chip>
              <Chip tone="neutral">{bundle.location}</Chip>
            </span>
          ) : (
            <span className="ck-ev-head-chips">
              <Chip tone="amber">no attested bundle</Chip>
            </span>
          )}
        </div>
        {!bundle ? (
          <p className="ck-note">
            {run.id === 'run-91bd0e'
              ? 'Both proposals were denied before execution — no managed effect reached the workspace, so no bundle was built. What remains is the journal of proposals.'
              : 'This lineage has no attested evidence bundle. Workspace observations below are all the evidence there is; absence is named, never blanked.'}
          </p>
        ) : null}
      </Panel>

      {/* ── Changed files ──────────────────────────────────────────────────── */}
      <Panel
        label="Changed files"
        span={12}
        right={<span className="ck-panel-right ck-mono">{run.workspace.files.length} files · {fmtBytes(run.workspace.files.reduce((n, f) => n + f.size_bytes, 0))} · worktree {run.workspace.git.dirty ? 'dirty' : 'clean'}</span>}
      >
        {run.workspace.files.length === 0 ? (
          <p className="ck-pin-empty">No workspace changes were recorded for this run.</p>
        ) : (
          <ScrollX label="Changed files table">
            <div className="ck-table ck-table--files" aria-label="Changed files">
              <Th cols={['status', 'path', 'adds', 'dels', 'sha256', 'size']} />
              {run.workspace.files.map((f) => (
                <div key={f.path} className="ck-trow">
                  <span className="ck-td">
                    <span className={`ck-fstat ck-fstat--${f.status}`}>
                      <Led tone={fileTone(f.status)} pulse={false} size={6} />
                      {f.status[0].toUpperCase()}
                    </span>
                  </span>
                  <span className="ck-td ck-td--path ck-mono" title={f.path}>{f.path}</span>
                  <span className="ck-td ck-mono ck-add">+{f.additions}</span>
                  <span className="ck-td ck-mono ck-del">−{f.deletions}</span>
                  <span className="ck-td"><ShaChip sha={f.sha256} toast={ck.toast} /></span>
                  <span className="ck-td ck-mono ck-dim">{fmtBytes(f.size_bytes)}</span>
                </div>
              ))}
            </div>
          </ScrollX>
        )}
      </Panel>

      {/* ── Tests ──────────────────────────────────────────────────────────── */}
      <Panel
        label="Tests"
        span={7}
        right={
          <span className="ck-panel-right ck-mono">
            {bundle ? `${bundle.observed_tests} observed · ${bundle.asserted_tests} asserted` : `${run.tests.length} rows`}
          </span>
        }
      >
        {run.tests.length === 0 ? (
          <p className="ck-pin-empty">No test rows recorded for this run.</p>
        ) : (
          <div className="ck-tests" role="list" aria-label="Test results">
            {run.tests.map((t, i) => (
              <TestRow key={`${t.name}-${i}`} t={t} />
            ))}
          </div>
        )}
        <p className="ck-note">observed rows were witnessed by a bundle; asserted rows were typed by an operator — recorded, not proven.</p>
      </Panel>

      {/* ── Unified diff ───────────────────────────────────────────────────── */}
      <Panel label="Unified diff" span={12} right={<span className="ck-panel-right ck-mono">git head {run.workspace.git.head_after.slice(0, 8)} · {run.workspace.git.commits} commits</span>}>
        {run.workspace.diff ? (
          <DiffView diff={run.workspace.diff} />
        ) : (
          <p className="ck-pin-empty">No diff — no managed effect reached the workspace.</p>
        )}
      </Panel>

      {bundle ? (
        <>
          {/* ── Commands ───────────────────────────────────────────────────── */}
          <Panel label="Commands" span={5} right={<span className="ck-panel-right ck-mono">{bundle.commands.filter((c) => c.source === 'observed').length} observed · {bundle.commands.filter((c) => c.source === 'asserted').length} asserted</span>}>
            <div className="ck-cmds" role="list" aria-label="Recorded commands">
              {bundle.commands.map((c, i) => (
                <div key={i} className="ck-cmd" role="listitem">
                  <span className="ck-cmd-c ck-mono" title={c.command}>{c.command}</span>
                  <span className="ck-cmd-side">
                    <SourceChip source={c.source} />
                    <span className={`ck-mono ck-exit${c.exit_code === 0 ? ' ok' : ' bad'}`}>exit {c.exit_code}</span>
                  </span>
                  {c.note ? <span className="ck-cmd-note">{c.note}</span> : null}
                </div>
              ))}
            </div>
          </Panel>

          {/* ── Bundle ─────────────────────────────────────────────────────── */}
          <Panel label="Evidence bundle" span={7} right={<span className="ck-panel-right ck-mono">chain_root <ShaChip sha={bundle.chain_root} toast={ck.toast} /></span>}>
            <ScrollX label="Bundle sections">
              <div className="ck-table ck-table--bundle" aria-label="Bundle sections">
                <Th cols={['section', 'sha256', 'bytes', 'rows', 'summary']} />
                {bundle.sections.map((s) => (
                  <BundleSectionRow key={s.name} s={s} />
                ))}
              </div>
            </ScrollX>
            <div className="ck-bundle-meta">
              <KV k="bundle id">{bundle.bundle_id}</KV>
              <KV k="schema">{bundle.schema}</KV>
              <KV k="created">{fmtDayTime(bundle.created_at)}</KV>
              <KV k="location">{bundle.location}</KV>
            </div>
          </Panel>

          {/* ── Verification ───────────────────────────────────────────────── */}
          <VerificationPanel />

          {/* ── Signature ──────────────────────────────────────────────────── */}
          <Panel label="Signature" span={12}>
            <p className="ck-sig ck-mono">
              <Icon n="lock" size={13} />
              {bundle.signature.algorithm} · {bundle.signature.key_id} · self-asserted (no pin)
            </p>
            <p className="ck-note">{bundle.signature.key_trust} Signed over {bundle.signature.signed_over}.</p>
          </Panel>
        </>
      ) : null}
    </>
  )
}

function TestRow({ t }: { t: TestResult }) {
  return (
    <div className={`ck-test${t.state === 'fail' ? ' is-fail' : ''}`} role="listitem">
      <span className={`ck-test-state ck-test-state--${t.state}`}>
        <Led tone={t.state === 'pass' ? 'green' : 'red'} pulse={false} size={6} />
        {t.state}
      </span>
      <span className="ck-test-name ck-mono" title={t.note ?? t.name}>{t.name}</span>
      <span className="ck-test-side">
        <SourceChip source={t.source} />
        {t.tier ? <TierChip tier={t.tier} /> : <span className="ck-dim ck-mono ck-test-notier">no tier</span>}
        <span className="ck-test-dur ck-mono ck-dim">{fmtDur(t.duration_ms)}</span>
      </span>
    </div>
  )
}

function BundleSectionRow({ s }: { s: BundleSection }) {
  const ck = useCk()
  return (
    <div className="ck-trow">
      <span className="ck-td ck-td--tool ck-mono">{s.name}</span>
      <span className="ck-td"><ShaChip sha={s.sha256} toast={ck.toast} /></span>
      <span className="ck-td ck-mono ck-dim">{fmtBytes(s.bytes)}</span>
      <span className="ck-td ck-mono ck-dim">{s.rows}</span>
      <span className="ck-td ck-td--sum" title={s.summary}>{s.summary}</span>
    </div>
  )
}

// ── Diff viewer — terminal-dark, tinted rows ─────────────────────────────────

export function DiffView({ diff }: { diff: string }) {
  const lines = diff.split('\n')
  return (
    <div className="ck-scrollx ck-diffwrap" tabIndex={0} role="region" aria-label="Unified diff of workspace changes">
      <pre className="ck-diff ck-mono">
        {lines.map((ln, i) => {
          const cls = ln.startsWith('+++') || ln.startsWith('---')
            ? 'm'
            : ln.startsWith('+')
              ? 'a'
              : ln.startsWith('-')
                ? 'd'
                : ln.startsWith('@@')
                  ? 'h'
                  : ln.startsWith('diff') || ln.startsWith('index')
                    ? 'm'
                    : ''
          return (
            <span key={i} className={`ck-dl ck-dl--${cls}`}>{ln || ' '}</span>
          )
        })}
      </pre>
    </div>
  )
}

// ── Verification — 7 checks, mock re-run with staggered re-lighting ─────────

function VerificationPanel() {
  const ck = useCk()
  const bundle = ck.run.bundle
  const [phase, setPhase] = useState<'idle' | 'running'>('idle')
  const [lit, setLit] = useState<number>(bundle ? bundle.verification.checks.length : 0)
  const timers = useRef<number[]>([])

  const checks = bundle?.verification.checks ?? []
  const passCount = checks.filter((c) => c.ok).length

  const runVerify = useCallback(() => {
    if (!bundle || phase === 'running') return
    ck.announce('Re-running verification (mock) — 7 checks.')
    if (ck.reduced) {
      setLit(checks.length)
      ck.announce(
        `Verification re-run (mock) complete — state ${bundle.verification.state}, ${passCount} of ${checks.length} checks passed.`,
      )
      return
    }
    setPhase('running')
    setLit(0)
    timers.current.forEach((t) => window.clearTimeout(t))
    timers.current = []
    checks.forEach((_, i) => {
      timers.current.push(
        window.setTimeout(() => setLit(i + 1), 200 * (i + 1)),
      )
    })
    timers.current.push(
      window.setTimeout(() => {
        setPhase('idle')
        ck.announce(
          `Verification re-run (mock) complete — state ${bundle.verification.state}, ${passCount} of ${checks.length} checks passed.`,
        )
      }, 200 * checks.length + 450),
    )
  }, [bundle, checks, passCount, phase, ck])

  useEffect(() => {
    if (ck.run.bundle) setLit(ck.run.bundle.verification.checks.length)
  }, [ck.run])

  // palette trigger: "Verify bundle (mock)" jumps here and fires the re-run
  useEffect(() => {
    if (ck.verifyTrigger > 0) runVerify()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ck.verifyTrigger])

  useEffect(() => () => timers.current.forEach((t) => window.clearTimeout(t)), [])

  if (!bundle) return null
  const v = bundle.verification

  return (
    <Panel
      label="Verification"
      span={5}
      right={
        <span className="ck-panel-right">
          <VerifyChip state={v.state} />
          <span className="ck-mono ck-dim">exit {v.exit_code}</span>
        </span>
      }
    >
      <div className="ck-verify">
        <ul className="ck-checks" aria-label={`Verification checks — ${passCount} of ${checks.length} passed`}>
          {checks.map((c, i) => {
            const on = i < lit
            return (
              <li key={c.name} className={`ck-check${on ? ' is-lit' : ''} ck-check--${on ? (c.ok ? 'ok' : 'bad') : 'dim'}`}>
                <span className="ck-check-led">
                  <Led tone={on ? (c.ok ? 'green' : 'red') : 'slate'} pulse={false} size={7} />
                </span>
                <span className="ck-check-name ck-mono">{c.name}</span>
                <span className={`ck-check-res ck-mono`}>{on ? (c.ok ? 'ok' : 'FAIL') : '···'}</span>
                <span className="ck-check-detail">{c.detail}</span>
              </li>
            )
          })}
        </ul>
        <div className="ck-verify-foot">
          <button type="button" className="ck-btn ck-btn--primary" onClick={runVerify} disabled={phase === 'running'}>
            <Icon n="rotate" size={13} />
            {phase === 'running' ? 'Verifying…' : 'Re-run verification (mock)'}
          </button>
          <span className="ck-mono ck-dim">verified_at {fmtDayTime(v.verified_at)}</span>
        </div>
      </div>
    </Panel>
  )
}

function fileTone(s: 'created' | 'modified' | 'deleted'): 'green' | 'cyan' | 'red' {
  return s === 'created' ? 'green' : s === 'modified' ? 'cyan' : 'red'
}

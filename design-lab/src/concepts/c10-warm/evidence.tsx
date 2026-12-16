// ─────────────────────────────────────────────────────────────────────────────
// Warm Workspace · Evidence — the bundle folder & its paperwork
// The flip-card folder (closed face → section list), changed files, the diff
// printout, the tests ledger, mediation coverage, verification (re-verify mock),
// and the eleven §6.2 findings.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useRef, useState } from 'react'
import { getRun } from '../../data/scenario'
import type { BundleSection, Run, VerifyCheck } from '../../data/types'
import {
  Badge, Card, CoverageDonut, Dot, HashChip, HonestyLine, Label, Meter, Quote,
  SoftButton, SourceBadge, TierBadge, cx, diffForFile, fmtBytes, fmtDur, fmtNum,
  fmtStamp, parseDiff, runTone, useWw,
} from './ui'

// ── The bundle folder (flip card) ────────────────────────────────────────────

function BundleFolder({
  run, open, onToggle,
}: { run: Run; open: boolean; onToggle: (next: boolean) => void }) {
  const sys = useWw()
  const b = run.bundle!
  const frontRef = useRef<HTMLDivElement>(null)
  const backRef = useRef<HTMLDivElement>(null)

  // Keep the hidden face out of the tab order (inert) — the visible face owns focus.
  useEffect(() => {
    const set = (el: HTMLDivElement | null, hidden: boolean) => {
      if (el) (el as HTMLDivElement & { inert?: boolean }).inert = hidden
    }
    set(frontRef.current, open)
    set(backRef.current, !open)
  }, [open])

  return (
    <div className="ww-folder-scene">
      <div className={cx('ww-folder', open && 'is-open')}>
        {/* Front — the closed folder */}
        <div ref={frontRef} className="ww-folder-face ww-folder-front" aria-hidden={open}>
          <span className="ww-folder-tab" aria-hidden="true">bundle</span>
          <div className="ww-folder-front-body">
            <p className="ww-kicker">Attested evidence bundle</p>
            <p className="ww-folder-id ww-mono">{b.bundle_id}</p>
            <p className="ww-folder-schema">{b.schema}</p>
            <ul className="ww-folder-summary">
              <li><span className="ww-num">{b.sections.length}</span> sections</li>
              <li><span className="ww-num">{fmtNum(b.observed_tests)}</span> observed tests</li>
              <li><span className="ww-num">{b.asserted_tests}</span> asserted</li>
            </ul>
            <p className="ww-folder-root">
              <span className="ww-folder-root-k">chain root</span>
              <button
                type="button" className="ww-hash ww-folder-hash"
                onClick={() => sys.copy(b.chain_root, 'chain root')}
                aria-label="Copy chain root digest"
              >
                <span className="ww-hash-v">{b.chain_root.slice(0, 14)}…</span>
              </button>
            </p>
            <button
              type="button" className="ww-btn ww-btn-walnut ww-folder-openbtn"
              aria-expanded={open}
              aria-controls="ww-folder-back"
              onClick={() => onToggle(true)}
            >
              Open the folder
            </button>
          </div>
        </div>

        {/* Back — the section list */}
        <div ref={backRef} id="ww-folder-back" className="ww-folder-face ww-folder-back" aria-hidden={!open}>
          <div className="ww-folder-back-body">
            <p className="ww-kicker">Inside {b.bundle_id}</p>
            <ul className="ww-sections">
              {b.sections.map((s: BundleSection) => (
                <li key={s.name} className="ww-section">
                  <div className="ww-section-head">
                    <span className="ww-section-name ww-mono">{s.name}</span>
                    <span className="ww-section-rows"><span className="ww-num">{s.rows}</span> rows · {fmtBytes(s.bytes)}</span>
                  </div>
                  <p className="ww-section-summary">{s.summary}</p>
                  <HashChip value={s.sha256} label="sha256" head={14} />
                </li>
              ))}
            </ul>
            <div className="ww-folder-back-foot">
              <p className="ww-folder-loc ww-mono">{b.location}</p>
              <button
                type="button" className="ww-btn ww-btn-walnut"
                aria-expanded={open}
                aria-controls="ww-folder-back"
                onClick={() => onToggle(false)}
              >
                Close the folder
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Changed files ────────────────────────────────────────────────────────────

function ChangedFilesCard({ run }: { run: Run }) {
  const sys = useWw()
  const totalAdd = run.workspace.files.reduce((a, f) => a + f.additions, 0)
  const totalDel = run.workspace.files.reduce((a, f) => a + f.deletions, 0)
  return (
    <Card
      title="Changed files" rot="a"
      meta={<>{run.workspace.files.length} paths · <span className="ww-tone-sage">+{fmtNum(totalAdd)}</span> / <span className="ww-tone-clay">−{fmtNum(totalDel)}</span> · head {run.workspace.git.commits === 0 ? 'unchanged, worktree dirty' : 'moved'}</>}
    >
      {run.workspace.files.length > 0 ? (
        <ul className="ww-ledger">
          {run.workspace.files.map((f) => (
            <li key={f.path}>
              <button
                type="button" className="ww-row"
                onClick={() => sys.openDrawer({ kind: 'file', runId: run.id, file: f })}
                aria-label={`Inspect changed file ${f.path}`}
              >
                <span className="ww-row-lead">
                  <Badge tone={f.status === 'created' ? 'sage' : f.status === 'deleted' ? 'clay' : 'neutral'} outline>{f.status}</Badge>
                </span>
                <span className="ww-row-main">
                  <span className="ww-row-title ww-mono">{f.path}</span>
                  <span className="ww-row-sub"><span className="ww-tone-sage">+{f.additions}</span> <span className="ww-tone-clay">−{f.deletions}</span> · {fmtBytes(f.size_bytes)}</span>
                </span>
                <span className="ww-row-tail">
                  <span className="ww-hash-v">{f.sha256.slice(0, 8)}…</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="ww-pin-empty">No workspace changes — nothing crossed the workspace boundary.</p>
      )}
      <p className="ww-tl-note">
        Observed from outside the harness (T1): a file delta is evidence of change, never of which
        tool made it.
      </p>
    </Card>
  )
}

// ── Diff printout ────────────────────────────────────────────────────────────

function DiffPrintout({ run }: { run: Run }) {
  if (!run.workspace.diff) return null
  const lines = parseDiff(run.workspace.diff)
  return (
    <Card
      title="The diff, as a printout" rot="b"
      meta={`${lines.filter((l) => l.kind === 'add').length} additions · ${lines.filter((l) => l.kind === 'del').length} deletions`}
      className="ww-printout-card"
    >
      <div className="ww-diff-scroll" tabIndex={0} role="group" aria-label="Unified diff — scrollable">
        <pre className="ww-diff"><code>{
          lines.map((l, i) => (
            <span key={i} className={`ww-dl ww-dl-${l.kind}`}>{l.text || ' '}</span>
          ))
        }</code></pre>
      </div>
    </Card>
  )
}

// ── Tests ledger ─────────────────────────────────────────────────────────────

function TestsCard({ run }: { run: Run }) {
  const sys = useWw()
  const passes = run.tests.filter((t) => t.state === 'pass').length
  const fails = run.tests.length - passes
  const observed = run.tests.filter((t) => t.source === 'observed').length
  const asserted = run.tests.filter((t) => t.source === 'asserted').length
  return (
    <Card
      title="Tests ledger" rot="a"
      meta={<>{run.tests.length} rows · <span className="ww-tone-sage">{passes} pass</span> · <span className="ww-tone-clay">{fails} fail</span> · {observed} observed / {asserted} asserted</>}
    >
      {run.tests.length > 0 ? (
        <ul className="ww-ledger">
          {run.tests.map((t, i) => (
            <li key={`${t.name}-${i}`}>
              <button
                type="button" className="ww-row"
                onClick={() => sys.openDrawer({ kind: 'test', runId: run.id, test: t })}
                aria-label={`Inspect test ${t.name} — ${t.state}, ${t.source}`}
              >
                <span className="ww-row-lead">
                  <span className="ww-test-dot">
                    <Dot tone={t.state === 'pass' ? 'sage' : 'clay'} />
                    <span className={t.state === 'pass' ? 'ww-tone-sage' : 'ww-tone-clay'}>{t.state}</span>
                  </span>
                </span>
                <span className="ww-row-main">
                  <span className="ww-row-title ww-mono">{t.name}</span>
                  {t.note && <span className="ww-row-sub">{t.note}</span>}
                </span>
                <span className="ww-row-tail">
                  <SourceBadge source={t.source} />
                  <span className="ww-row-dur">{fmtDur(t.duration_ms)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="ww-pin-empty">No test rows were recorded for this run.</p>
      )}
      {run.bundle && (
        <HonestyLine>
          {run.bundle.observed_tests} observed + {run.bundle.asserted_tests} asserted is not the same
          kind of proof — asserted rows are recorded, not witnessed.
        </HonestyLine>
      )}
    </Card>
  )
}

// ── Mediation coverage ───────────────────────────────────────────────────────

function CoverageCard({ run }: { run: Run }) {
  const t2 = run.toolCalls.filter((t) => t.tier === 'T2').length
  const t1 = run.toolCalls.filter((t) => t.tier === 'T1').length
  const asserted = (run.bundle
    ? run.bundle.commands.filter((c) => c.source === 'asserted').length + run.bundle.asserted_tests
    : run.tests.filter((t) => t.source === 'asserted').length)
  return (
    <Card title="Mediation coverage" meta="What crossed a boundary vs. what was claimed" rot="b">
      <CoverageDonut t2={t2} t1={t1} asserted={asserted} />
      <p className="ww-tl-note">
        T2 proves a call crossed a PAA-controlled boundary; T1 proves an outside observer saw the
        result. Asserted rows are neither — they are recorded claims.
      </p>
    </Card>
  )
}

// ── Verification (with the re-verify mock) ───────────────────────────────────

function VerificationCard({ run }: { run: Run }) {
  const sys = useWw()
  const b = run.bundle!
  const [phase, setPhase] = useState<'idle' | 'running'>('idle')
  const [cursor, setCursor] = useState(-1)
  const [lastRun, setLastRun] = useState<string | null>(null)
  const timers = useRef<number[]>([])

  useEffect(() => () => { timers.current.forEach(clearTimeout) }, [])

  const reverify = () => {
    if (phase === 'running') return
    setPhase('running')
    setCursor(0)
    const checks = b.verification.checks
    checks.forEach((_, i) => {
      timers.current.push(window.setTimeout(() => setCursor(i + 1), 260 * (i + 1)))
    })
    timers.current.push(window.setTimeout(() => {
      setPhase('idle')
      setCursor(-1)
      const stamp = new Date().toISOString().slice(11, 19) + 'Z'
      setLastRun(stamp)
      sys.announce(
        `Re-verify (mock) complete for ${b.bundle_id}: state ${b.verification.state}, ${checks.filter((c) => c.ok).length} of ${checks.length} checks pass.`,
      )
    }, 260 * (checks.length + 1)))
  }

  const state = b.verification.state
  const okCount = b.verification.checks.filter((c: VerifyCheck) => c.ok).length
  const tone = state === 'VERIFIED' ? 'sage' : 'amber'

  return (
    <Card title="Verification" meta={`Offline verifier · exit ${b.verification.exit_code}`} rot="a" className="ww-verify-card">
      <div className={cx('ww-verify-banner', `ww-banner-${tone}`)} role="status">
        <Dot tone={tone} />
        <span className="ww-verify-state">{state}</span>
        <span className="ww-verify-stamp">
          {lastRun ? `re-verified (mock) at ${lastRun}` : `verified at ${fmtStamp(b.verification.verified_at)}`}
        </span>
      </div>
      <ul className="ww-checks">
        {b.verification.checks.map((c: VerifyCheck, i: number) => {
          const checking = phase === 'running' && i === cursor
          const done = phase === 'running' && i < cursor
          return (
            <li key={c.name} className={cx('ww-check', checking && 'is-checking', done && 'is-done')}>
              <span className="ww-check-dot">
                <Dot tone={c.ok ? 'sage' : 'clay'} />
                <span className={c.ok ? 'ww-tone-sage' : 'ww-tone-clay'}>{c.ok ? 'pass' : 'fail'}</span>
              </span>
              <span className="ww-check-name ww-mono">{c.name}</span>
              <span className="ww-check-detail">{c.detail}</span>
            </li>
          )
        })}
      </ul>
      <Meter value={okCount / b.verification.checks.length} tone={tone} thin />
      <p className="ww-tl-note"><span className="ww-num">{okCount}</span> of <span className="ww-num">{b.verification.checks.length}</span> checks pass.</p>
      <SoftButton tone="walnut" onClick={reverify} disabled={phase === 'running'} className="ww-reverify">
        {phase === 'running' ? 'Re-verifying (mock)…' : 'Re-verify (mock)'}
      </SoftButton>
      <p className="ww-signature ww-mono">
        {b.signature.algorithm} · {b.signature.key_id} · self-asserted (no pin)
      </p>
      <HonestyLine>
        {b.signature.key_trust}
      </HonestyLine>
    </Card>
  )
}

// ── Findings (the eleven §6.2 report items) ─────────────────────────────────

function FindingsCard({ run }: { run: Run }) {
  const sys = useWw()
  const b = run.bundle!
  return (
    <Card
      title="Findings" rot="b"
      meta={`${b.report.length} report items · every item present, every absence named`}
      className="ww-findings-card"
    >
      <ol className="ww-findings">
        {b.report.map((item) => (
          <li key={item.n}>
            <button
              type="button" className="ww-finding"
              onClick={() => sys.openDrawer({ kind: 'report', runId: run.id, item })}
              aria-label={`Inspect finding ${item.n}: ${item.label}`}
            >
              <span className="ww-finding-n ww-num">{item.n}</span>
              <span className="ww-finding-main">
                <span className="ww-finding-label">{item.label}</span>
                <span className="ww-finding-value">{item.value}</span>
              </span>
              <span className="ww-row-tail">
                <Badge tone={item.provenance === 'signed' ? 'sage' : 'neutral'} outline={item.provenance !== 'signed'}>{item.provenance}</Badge>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </Card>
  )
}

// ── Evidence space ───────────────────────────────────────────────────────────

const NO_BUNDLE_NOTE: Record<string, string> = {
  denied: 'The lineage was blocked before any evidence bundle was built — the two refused proposals are the record.',
  interrupted: 'The run was rolled back; the workspace drift and compensations are recorded in Recovery instead.',
  unknown: 'The outcome is unknown and parked for a human — no bundle will be built until the decision is made.',
}

export function EvidenceSpace({ folderOpen, onFolderToggle }: { folderOpen: boolean; onFolderToggle: (open: boolean) => void }) {
  const sys = useWw()
  const run = getRun(sys.runId)!
  const tone = runTone(run)

  if (!run.bundle) {
    return (
      <div className="ww-space ww-stagger" key={`ev-${run.id}`}>
        <Card title="No attested bundle" rot="b" meta={`run ${run.id} · status ${run.status}`} className="ww-nobundle">
          <p className="ww-nobundle-line">
            <Dot tone={tone} />This run produced no evidence bundle.
          </p>
          <p>{NO_BUNDLE_NOTE[run.scenario] ?? 'No bundle exists for this run.'}</p>
          {run.workspace.files.length > 0 && (
            <>
              <Label>Workspace evidence, un-attested</Label>
              <ChangedFilesCard run={run} />
            </>
          )}
          <HonestyLine>{run.caveat}</HonestyLine>
        </Card>
        {run.workspace.diff && <DiffPrintout run={run} />}
      </div>
    )
  }

  return (
    <div className="ww-space ww-stagger" key={`ev-${run.id}`}>
      <div className="ww-ev-grid-1 ww-stagger">
        <div className="ww-folder-col">
          <BundleFolder run={run} open={folderOpen} onToggle={onFolderToggle} />
        </div>
        <ChangedFilesCard run={run} />
      </div>
      <DiffPrintout run={run} />
      <div className="ww-ev-grid-2 ww-stagger">
        <TestsCard run={run} />
        <div className="ww-ev-side ww-stagger">
          <VerificationCard run={run} />
          <CoverageCard run={run} />
        </div>
      </div>
      <FindingsCard run={run} />
    </div>
  )
}

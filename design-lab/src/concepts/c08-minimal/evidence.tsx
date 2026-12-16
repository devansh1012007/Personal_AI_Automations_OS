// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism (Stille) — Evidence
//
// An evidence page you could print: files, a typeset diff, the test ledger,
// the bundle, the seven checks, the eleven findings — and one modal.
// ─────────────────────────────────────────────────────────────────────────────
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react'

import type { EvidenceBundle, ReportItem, Run } from '../../data/types'
import {
  Bar,
  Dot,
  Empty,
  Hash,
  RunSwitcher,
  Section,
  ViewHead,
  fmtBytes,
  fmtDateTime,
  fmtDur,
  runVerification,
  stagger,
  useMn,
} from './ui'

// ── Files ────────────────────────────────────────────────────────────────────

function Files({ run }: { run: Run }) {
  if (!run.workspace.files.length) {
    return (
      <Empty>
        {run.status === 'blocked'
          ? 'No files changed — every proposal was denied before execution.'
          : 'No files changed.'}
      </Empty>
    )
  }
  return (
    <ul className="mn-rows" aria-label="Changed files">
      {run.workspace.files.map((f, i) => (
        <li key={f.path} className="mn-file mn-rise" style={stagger(i)}>
          <p className="mn-file-l1">
            <span className="mn-scaps mn-grey">{f.status}</span>
            <span className="mn-file-path">{f.path}</span>
          </p>
          <p className="mn-small mn-grey mn-file-l2">
            +{f.additions} −{f.deletions} · {fmtBytes(f.size_bytes)} · <Hash value={f.sha256} label="file digest" />
          </p>
        </li>
      ))}
    </ul>
  )
}

// ── Diff ─────────────────────────────────────────────────────────────────────

function diffClass(line: string): string {
  if (
    line.startsWith('diff --git') ||
    line.startsWith('index ') ||
    line.startsWith('--- ') ||
    line.startsWith('+++ ')
  ) {
    return 'mn-diff-meta'
  }
  if (line.startsWith('@@')) return 'mn-diff-hunk'
  if (line.startsWith('+')) return 'mn-diff-add'
  if (line.startsWith('-')) return 'mn-diff-del'
  return 'mn-diff-ctx'
}

function DiffBlock({ diff }: { diff: string }) {
  return (
    <div className="mn-diff">
      {diff.split('\n').map((line, i) => (
        <p key={i} className={diffClass(line)}>{line || ' '}</p>
      ))}
    </div>
  )
}

// ── Tests ────────────────────────────────────────────────────────────────────

function Tests({ run, bundle }: { run: Run; bundle?: EvidenceBundle }) {
  if (!run.tests.length && !bundle) {
    return <Empty>No test rows recorded.</Empty>
  }
  const maxDur = Math.max(...run.tests.map((t) => t.duration_ms), 1)
  return (
    <div>
      {run.tests.length === 0 ? (
        <Empty>No test rows recorded.</Empty>
      ) : (
        <ul className="mn-rows" aria-label="Test results">
          {run.tests.map((t, i) => (
            <li
              key={t.name}
              className={`mn-test mn-rise${t.name.startsWith('…') ? ' is-aggregate' : ''}`}
              style={stagger(i)}
            >
              <p className="mn-test-l1">
                <span className="mn-test-state">
                  <Dot tone={t.state === 'pass' ? 'green' : 'red'} />
                  <span className="mn-scaps">{t.state}</span>
                </span>
                <span className="mn-test-name">{t.name}</span>
              </p>
              <p className="mn-small mn-grey mn-test-l2">
                {t.duration_ms > 0 && (
                  <>
                    <Bar pct={(t.duration_ms / maxDur) * 100} /> {fmtDur(t.duration_ms)} ·{' '}
                  </>
                )}
                <span className={t.source === 'asserted' ? 'mn-asserted' : undefined}>
                  {t.source}
                  {t.tier ? ` · ${t.tier}` : ''}
                </span>
                {t.source === 'asserted' && t.note ? ` — ${t.note}` : ''}
              </p>
            </li>
          ))}
        </ul>
      )}

      {bundle && bundle.commands.length > 0 && (
        <div className="mn-subblock">
          <h3 className="mn-h3">Commands</h3>
          <ul className="mn-rows" aria-label="Commands in the bundle">
            {bundle.commands.map((c) => (
              <li key={c.command} className="mn-test">
                <p className="mn-test-l1">
                  <span className="mn-scaps mn-grey">exit {c.exit_code}</span>
                  <span className="mn-test-name">{c.command}</span>
                </p>
                <p className="mn-small mn-grey mn-test-l2">
                  <span className={c.source === 'asserted' ? 'mn-asserted' : undefined}>{c.source}</span>
                  {' · '}{c.state}
                  {c.note ? ` — ${c.note}` : ''}
                  {' · '}
                  <Hash value={c.evidence_sha256} label="evidence digest" />
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

// ── Bundle ───────────────────────────────────────────────────────────────────

function BundleView({ bundle }: { bundle: EvidenceBundle }) {
  return (
    <div>
      <p className="mn-small mn-grey">
        <span className="mn-tab">{bundle.bundle_id}</span> · {bundle.schema} · built{' '}
        {fmtDateTime(bundle.created_at)} · {bundle.location}
      </p>
      <ol className="mn-rows mn-seclist" aria-label="Bundle sections">
        {bundle.sections.map((s, i) => (
          <li key={s.name} className="mn-rise" style={stagger(i)}>
            <span className="mn-num" aria-hidden="true">{String(i + 1).padStart(2, '0')}</span>
            <span className="mn-sec-name">{s.name}</span>
            <span className="mn-sec-meta mn-small">
              {s.rows} {s.rows === 1 ? 'row' : 'rows'} · {fmtBytes(s.bytes)}
            </span>
            <span className="mn-sec-summary mn-small mn-grey">{s.summary}</span>
            <span className="mn-sec-sha">
              <Hash value={s.sha256} label={`${s.name} section digest`} />
            </span>
          </li>
        ))}
      </ol>
      <p className="mn-chain">
        Chain root <Hash value={bundle.chain_root} label="chain root" />
        <span className="mn-small mn-grey"> — signs all six sections</span>
      </p>
      <p className="mn-small mn-grey">
        {bundle.observed_tests} observed tests · {bundle.asserted_tests} asserted tests
      </p>
    </div>
  )
}

// ── Verification ─────────────────────────────────────────────────────────────

function Verification({ run }: { run: Run }) {
  const { announce, verifyTick } = useMn()
  const bundle = run.bundle
  const [checkIdx, setCheckIdx] = useState(-1)
  const [running, setRunning] = useState(false)
  const [ranAt, setRanAt] = useState<string | null>(null)
  const timers = useRef<number[]>([])

  useEffect(() => () => {
    timers.current.forEach((t) => window.clearTimeout(t))
    timers.current = []
  }, [])

  const runVerify = useCallback(() => {
    if (!bundle) {
      announce(`${run.id} has no attested bundle — nothing to verify`)
      return
    }
    if (running) return
    setRunning(true)
    setCheckIdx(-1)
    bundle.verification.checks.forEach((_, i) => {
      timers.current.push(window.setTimeout(() => setCheckIdx(i), 240 * (i + 1)))
    })
    timers.current.push(
      window.setTimeout(
        () => {
          setCheckIdx(-1)
          setRunning(false)
          setRanAt(new Date().toISOString())
          announce(`Verification re-run complete — ${bundle.verification.state} (mock)`)
        },
        240 * bundle.verification.checks.length + 420,
      ),
    )
  }, [bundle, running, announce, run.id])

  const verifyRef = useRef(runVerify)
  verifyRef.current = runVerify
  useEffect(() => {
    if (verifyTick > 0) verifyRef.current()
  }, [verifyTick])

  if (!bundle) {
    const v = runVerification(run)
    return (
      <div>
        <p className="mn-vhead">
          <Dot tone={v.tone} /> <span className="mn-caps">{v.text}</span>
        </p>
        <p className="mn-body">{v.detail}.</p>
        <p className="mn-small mn-grey">
          {run.status === 'unknown'
            ? 'Unknown is not failure — verification has not run; the outcome is parked for a human, not graded.'
            : 'Nothing to verify without an attested bundle.'}
        </p>
      </div>
    )
  }

  const v = bundle.verification
  return (
    <div>
      <h3 className="mn-vstate-h">
        <Dot tone={v.state === 'VERIFIED' ? 'green' : 'amber'} /> {v.state}
      </h3>
      <p className="mn-small mn-grey">
        Verified {fmtDateTime(v.verified_at)} · exit {v.exit_code}
        {ranAt ? ` · re-ran (mock) ${fmtDateTime(ranAt)}` : ''}
      </p>
      <ul className="mn-rows mn-checks" aria-label="Verification checks">
        {v.checks.map((c, i) => {
          const checking = running && checkIdx === i
          const word = checking ? 'checking' : c.ok ? 'pass' : 'fail'
          const tone = checking ? 'blue' : c.ok ? 'green' : 'red'
          return (
            <li key={c.name} className={`mn-check mn-rise${checking ? ' is-checking' : ''}`} style={stagger(i)}>
              <span className="mn-check-state">
                <Dot tone={tone} />
                <span className="mn-scaps">{word}</span>
              </span>
              <span className="mn-check-name">{c.name}</span>
              <span className="mn-check-detail">{c.detail}</span>
            </li>
          )
        })}
      </ul>
      <p className="mn-signature">
        {bundle.signature.algorithm} · {bundle.signature.key_id} · self-asserted (no pin)
      </p>
      <p className="mn-small mn-grey">{bundle.signature.key_trust}</p>
      <p className="mn-verifybtn mn-noprint">
        <button type="button" className="mn-linkbtn" onClick={runVerify} disabled={running}>
          {running ? 'Verifying…' : 'Re-run verification (mock)'}
        </button>
      </p>
    </div>
  )
}

// ── Findings + the one modal ─────────────────────────────────────────────────

function Findings({ bundle, onOpen }: { bundle: EvidenceBundle; onOpen: (item: ReportItem) => void }) {
  return (
    <ol className="mn-rows mn-findings" aria-label="Report items">
      {bundle.report.map((item, i) => (
        <li key={item.n} className="mn-rise" style={stagger(i)}>
          <button type="button" className="mn-finding" onClick={() => onOpen(item)}>
            <span className="mn-num" aria-hidden="true">{String(item.n).padStart(2, '0')}</span>
            <span className="mn-finding-body">
              <span className="mn-finding-label">{item.label}</span>
              <span className="mn-finding-value">{item.value}</span>
            </span>
            <span className="mn-finding-prov mn-scaps mn-grey">{item.provenance}</span>
          </button>
        </li>
      ))}
    </ol>
  )
}

function ReportModal({ item, onClose }: { item: ReportItem; onClose: () => void }) {
  const { copy, announce } = useMn()
  const ref = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = ''
      if (prev && prev.isConnected) prev.focus()
    }
  }, [])

  const onKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
      return
    }
    if (e.key === 'Tab') {
      const focusables = Array.from(
        ref.current?.querySelectorAll<HTMLElement>(
          'button, a[href], input, textarea, select, [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      ).filter((el) => !(el as HTMLButtonElement).disabled)
      if (!focusables.length) return
      const first = focusables[0]
      const last = focusables[focusables.length - 1]
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault()
        first.focus()
      }
    }
  }

  return (
    <div
      className="mn-scrim mn-scrim--center"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        ref={ref}
        className="mn-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="mn-modal-t"
        onKeyDown={onKey}
      >
        <p className="mn-small mn-grey">Inspect report item</p>
        <h3 id="mn-modal-t" className="mn-modal-title">
          <span className="mn-num" aria-hidden="true">{String(item.n).padStart(2, '0')}</span>
          {item.label}
        </h3>
        <p className="mn-modal-value">{item.value}</p>
        {item.absence_reason && <p className="mn-small mn-grey">{item.absence_reason}</p>}
        <p className="mn-small mn-grey">Provenance — {item.provenance}</p>
        <div className="mn-modal-actions mn-noprint">
          <button
            type="button"
            className="mn-linkbtn"
            onClick={() => {
              const text = `Report item ${item.n}: ${item.label} ${item.value} — provenance: ${item.provenance}`
              copy(text)
              announce('Report item copied')
            }}
          >
            Copy item
          </button>
          <span className="mn-sep" aria-hidden="true">·</span>
          <button ref={closeRef} type="button" className="mn-linkbtn" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  )
}

// ── The view ─────────────────────────────────────────────────────────────────

const BUNDLE_EMPTY: Record<string, string> = {
  blocked: 'No attested bundle — the lineage terminated BLOCKED before attestation.',
  recovered: 'No attested bundle — the lineage was rolled back before attestation.',
  unknown: 'No attested bundle — the outcome is UNKNOWN_OUTCOME and parked for a human decision.',
}

export function EvidenceView({ run }: { run: Run }) {
  const bundle = run.bundle
  const [modalItem, setModalItem] = useState<ReportItem | null>(null)

  return (
    <div className="mn-view">
      <ViewHead
        title="Evidence"
        lead={`The evidence for ${run.id} — ${run.label}. Files and diff as observed from outside the harness; tests and commands with their source; the attested bundle and its verification.`}
        note="A signature is not an identity."
      />
      <p className="mn-small mn-grey mn-switchline mn-noprint">
        For <span className="mn-tab">{run.id}</span> · <RunSwitcher run={run} /> · or press ⌘K
      </p>

      <Section id="mn-files" title="Files">
        <Files run={run} />
      </Section>

      <Section id="mn-diffs" title="Diff">
        {run.workspace.diff ? (
          <DiffBlock diff={run.workspace.diff} />
        ) : (
          <Empty>
            {run.status === 'blocked'
              ? 'No diff — no effects occurred. Both proposals are in the ledger; neither ran.'
              : 'No diff recorded.'}
          </Empty>
        )}
      </Section>

      <Section id="mn-tests" title="Tests">
        <Tests run={run} bundle={bundle} />
      </Section>

      <Section id="mn-bundle" title="Bundle">
        {bundle ? (
          <BundleView bundle={bundle} />
        ) : (
          <Empty>{BUNDLE_EMPTY[run.status] ?? 'No attested bundle.'}</Empty>
        )}
      </Section>

      <Section id="mn-verify" title="Verification">
        <Verification run={run} />
      </Section>

      <Section id="mn-findings" title="Findings">
        {bundle ? (
          <Findings bundle={bundle} onOpen={setModalItem} />
        ) : (
          <Empty>No report items — there is no attested bundle to report from.</Empty>
        )}
      </Section>

      {modalItem && <ReportModal item={modalItem} onClose={() => setModalItem(null)} />}
    </div>
  )
}

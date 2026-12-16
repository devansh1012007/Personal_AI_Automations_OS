// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 · EVIDENCE — THE PROOF, PRINTED LOUD
//
// Changed files as a brutal table, the diff as a printout (additions on green
// blocks, deletions struck on red), test tallies as oversized numerals, the
// bundle as a slab with an SVG chain, the 7 verification checks with a mock
// re-verify animation, the signature block (SELF-ASSERTED — NO PIN), and the
// eleven report items as a numbered brutal list.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { BundleSection, Run } from '../../data/types'
import { RUNS } from '../../data/scenario'
import {
  fileChurn, fmtBytes, fmtDate, fmtDur, fmtNum, mockStampNow, parseDiff, sha8, statusColor,
  statusWord, testCounts,
} from './derive'
import {
  BigButton, Fact, HashChip, Live, Numeral, SectionTitle, SquareSwitch, Stamp, Sticker, TableScroll, Tag,
  cx, fill, useReducedMotion,
} from './ui'

// ── run switcher ─────────────────────────────────────────────────────────────

function RunSwitcher({
  selectedRunId, onSelectRun,
}: {
  selectedRunId: string
  onSelectRun: (id: string) => void
}) {
  return (
    <div className="nb-s12 nb-evswitch" role="group" aria-label="Choose which run's evidence is shown">
      <span className="nb-evswitch__label">EVIDENCE FOR:</span>
      {RUNS.map((r) => (
        <button
          key={r.id}
          type="button"
          aria-pressed={r.id === selectedRunId}
          className={cx('nb-chip', 'nb-panel--hover', r.id === selectedRunId ? fill(statusColor(r)) : 'nb-o-black')}
          onClick={() => onSelectRun(r.id)}
        >
          {r.id} · {statusWord(r)}
        </button>
      ))}
    </div>
  )
}

// ── changed files ────────────────────────────────────────────────────────────

function FilesSection({ run }: { run: Run }) {
  const churn = fileChurn(run.workspace.files)
  if (run.workspace.files.length === 0) {
    return (
      <section className="nb-s12 nb-nothing nb-o-black">
        <p className="nb-nothing__kicker">CHANGED FILES</p>
        <p className="nb-nothing__word">NONE</p>
        <p className="nb-nothing__why">
          {run.status === 'blocked'
            ? 'Every effect was refused before execution — the lineage changed nothing. A denial proves the proxy said no.'
            : 'No workspace delta was recorded for this lineage.'}
        </p>
      </section>
    )
  }
  return (
    <section className="nb-s12">
      <SectionTitle n="01" note="Observed (T1) from outside the harness — the flight record never infers a tool call from a file change.">
        CHANGED FILES ({run.workspace.files.length})
      </SectionTitle>
      <div className="nb-tallies">
        <Numeral tone="green" value={`+${fmtNum(churn.additions)}`} label="ADDITIONS" />
        <Numeral tone="red" value={`−${fmtNum(churn.deletions)}`} label="DELETIONS" />
        <Numeral tone="bone" value={run.workspace.files.length} label="FILES TOUCHED" />
      </div>
      <TableScroll label="Changed files table">
        <table className="nb-table">
          <thead>
            <tr>
              <th scope="col">PATH</th>
              <th scope="col">STATUS</th>
              <th scope="col">ADDITIONS</th>
              <th scope="col">DELETIONS</th>
              <th scope="col">SIZE</th>
              <th scope="col">SHA256</th>
            </tr>
          </thead>
          <tbody>
            {run.workspace.files.map((f) => (
              <tr key={f.path}>
                <td className="nb-td-mono">{f.path}</td>
                <td>
                  {f.status === 'created' && <Tag tone="green">CREATED</Tag>}
                  {f.status === 'modified' && <Tag tone="bone">MODIFIED</Tag>}
                  {f.status === 'deleted' && <Tag tone="red">DELETED</Tag>}
                </td>
                <td className="nb-td-mono nb-td-pos">+{fmtNum(f.additions)}</td>
                <td className="nb-td-mono nb-td-neg">−{fmtNum(f.deletions)}</td>
                <td className="nb-td-mono">{fmtBytes(f.size_bytes)}</td>
                <td><HashChip sha={f.sha256} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <div className="nb-gitstate">
        <Fact k="GIT HEAD BEFORE" v={run.workspace.git.head_before.slice(0, 12)} mono />
        <Fact k="GIT HEAD AFTER" v={run.workspace.git.head_after.slice(0, 12)} mono />
        <Fact k="WORKTREE" v={run.workspace.git.dirty ? 'DIRTY' : 'CLEAN'} />
        <Fact k="COMMITS" v={run.workspace.git.commits} />
        {run.workspace.git.status_short && (
          <pre className="nb-gitstate__short nb-mono">{run.workspace.git.status_short}</pre>
        )}
      </div>
    </section>
  )
}

// ── the diff — brutal printout ───────────────────────────────────────────────

function DiffSection({ run }: { run: Run }) {
  const lines = parseDiff(run.workspace.diff)
  if (lines.length === 0) {
    return (
      <section className="nb-s12 nb-nothing nb-o-black">
        <p className="nb-nothing__kicker">THE DIFF</p>
        <p className="nb-nothing__word">NO DIFF</p>
        <p className="nb-nothing__why">
          {run.status === 'blocked'
            ? 'Nothing to print — both proposals were denied before any byte was written.'
            : 'No unified diff was captured for this lineage.'}
        </p>
      </section>
    )
  }
  return (
    <section className="nb-s12">
      <SectionTitle n="02" note="A printout, not a decoration: context on bone, additions on green, deletions struck on red.">
        THE DIFF — BRUTAL PRINTOUT
      </SectionTitle>
      <TableScroll label="Unified diff printout">
        <pre className="nb-diff">
          {lines.map((line, i) => (
            <span key={i} className={`nb-diff__line nb-diff__line--${line.kind}`}>{line.text || ' '}</span>
          ))}
        </pre>
      </TableScroll>
    </section>
  )
}

// ── tests ────────────────────────────────────────────────────────────────────

function TestsSection({ run }: { run: Run }) {
  const counts = testCounts(run)
  const [assertedOnly, setAssertedOnly] = useState(false)
  const rows = assertedOnly ? run.tests.filter((t) => t.source === 'asserted') : run.tests
  return (
    <section className="nb-s12">
      <SectionTitle n="03" note="Observed is witnessed by an observe bundle. Asserted is operator-claimed — recorded, never proven.">
        TESTS
      </SectionTitle>
      <div className="nb-tallies">
        <Numeral
          tone="cobalt" outlineVariant
          value={counts.observed}
          label="OBSERVED"
          sub={run.bundle ? 'rows witnessed in the bundle' : 'rows in the ledger'}
        />
        <Numeral
          tone="black" outlineVariant
          value={counts.asserted}
          label="ASSERTED"
          sub="operator-claimed, not witnessed"
        />
        {run.tests.length > 0 && (
          <div className="nb-tallies__side">
            <Tag tone="acid">{counts.pass} PASS</Tag>
            {counts.fail > 0 && <Tag tone="red">{counts.fail} FAIL</Tag>}
            <SquareSwitch
              on={assertedOnly}
              onToggle={() => setAssertedOnly((v) => !v)}
              label="ASSERTED ONLY"
            />
          </div>
        )}
      </div>
      {run.tests.length === 0 ? (
        <div className="nb-nothing nb-o-black">
          <p className="nb-nothing__kicker">TEST ROWS</p>
          <p className="nb-nothing__word">NONE</p>
          <p className="nb-nothing__why">
            {run.status === 'unknown'
              ? 'The run was killed before validation — no test rows exist to show.'
              : 'No test rows were recorded for this lineage.'}
          </p>
        </div>
      ) : (
        <>
          <Live>{`${rows.length} OF ${run.tests.length} TEST ROWS SHOWN${assertedOnly ? ' — ASSERTED ONLY' : ''}`}</Live>
          <TableScroll label="Test results table">
            <table className="nb-table">
              <thead>
                <tr>
                  <th scope="col">TEST</th>
                  <th scope="col">STATE</th>
                  <th scope="col">DURATION</th>
                  <th scope="col">SOURCE</th>
                  <th scope="col">NOTE</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((t, i) => (
                  <tr key={`${t.name}-${i}`}>
                    <td className="nb-td-mono">{t.name}</td>
                    <td>
                      {t.state === 'pass' ? <Tag tone="acid">PASS</Tag> : <Tag tone="red">FAIL</Tag>}
                    </td>
                    <td className="nb-td-mono">{fmtDur(t.duration_ms)}</td>
                    <td>
                      {t.source === 'observed'
                        ? <Tag tone="cobalt">OBSERVED{t.tier ? ` · ${t.tier}` : ''}</Tag>
                        : <Tag outlineVariant tone="black">ASSERTED</Tag>}
                    </td>
                    <td>{t.note ?? '—'}</td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={5}>
                      <strong>NO ASSERTED ROWS IN THIS RUN.</strong> Every test row was observed.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </TableScroll>
        </>
      )}
    </section>
  )
}

// ── the bundle slab ──────────────────────────────────────────────────────────

function ChainSVG({ sections }: { sections: BundleSection[] }) {
  const W = 98
  const H = 84
  const GAP = 30
  const X0 = 4
  const Y = 8
  const names = ['GENESIS', ...sections.map((s) => s.name), 'ROOT']
  const total = names.length * W + (names.length - 1) * GAP + 8
  const mono = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
  return (
    <svg
      className="nb-chain"
      viewBox={`0 0 ${total} ${H + 16}`}
      role="img"
      aria-label={`Chain diagram: GENESIS linked to ${sections.map((s) => s.name).join(', ')}, rooted at the chain root. 3-pixel black strokes, flat blocks.`}
    >
      {names.slice(0, -1).map((_, i) => {
        const x1 = X0 + i * (W + GAP) + W
        const x2 = x1 + GAP
        return (
          <line key={`l-${i}`} x1={x1} y1={Y + H / 2} x2={x2} y2={Y + H / 2} stroke="#0D0D0D" strokeWidth="3" />
        )
      })}
      {names.map((name, i) => {
        const x = X0 + i * (W + GAP)
        const isGenesis = i === 0
        const isRoot = i === names.length - 1
        const sec = !isGenesis && !isRoot ? sections[i - 1] : null
        return (
          <g key={name}>
            <rect
              x={x} y={Y} width={W} height={H}
              fill={isGenesis || isRoot ? '#0D0D0D' : '#FFFDF5'}
              stroke="#0D0D0D" strokeWidth="3"
            />
            {isGenesis && (
              <>
                <text x={x + W / 2} y={Y + 38} textAnchor="middle" fontFamily={mono} fontSize="12" fontWeight="700" fill="#FFFDF5">GENESIS</text>
                <text x={x + W / 2} y={Y + 60} textAnchor="middle" fontFamily={mono} fontSize="10" fill="#F5F749">BLOCK 0</text>
              </>
            )}
            {sec && (
              <>
                <text x={x + W / 2} y={Y + 24} textAnchor="middle" fontFamily={mono} fontSize="10" fill="#3D3A30">{String(i).padStart(2, '0')}</text>
                <text x={x + W / 2} y={Y + 46} textAnchor="middle" fontFamily={mono} fontSize="13" fontWeight="700" fill="#0D0D0D">{sec.name.toUpperCase()}</text>
                <text x={x + W / 2} y={Y + 68} textAnchor="middle" fontFamily={mono} fontSize="10" fill="#0D0D0D">{sha8(sec.sha256)}</text>
              </>
            )}
            {isRoot && (
              <>
                <text x={x + W / 2} y={Y + 38} textAnchor="middle" fontFamily={mono} fontSize="12" fontWeight="700" fill="#FFFDF5">CHAIN</text>
                <text x={x + W / 2} y={Y + 60} textAnchor="middle" fontFamily={mono} fontSize="12" fontWeight="700" fill="#F5F749">ROOT</text>
              </>
            )}
          </g>
        )
      })}
    </svg>
  )
}

function BundleSection_({ run }: { run: Run }) {
  const bundle = run.bundle!
  return (
    <section className="nb-s12">
      <SectionTitle n="04" note="Local-first artifact. Six content-addressed sections, hash-chained from genesis, signed over the chain root.">
        THE BUNDLE — A SLAB
      </SectionTitle>
      <div className="nb-bundle">
        <div className="nb-bundle__head">
          <code className="nb-bundle__id">{bundle.bundle_id}</code>
          <div className="nb-bundle__headfacts">
            <Fact k="SCHEMA" v={bundle.schema} mono />
            <Fact k="CREATED" v={`${fmtDate(bundle.created_at)}`} mono />
            <Fact k="LOCATION" v={bundle.location} mono />
          </div>
        </div>
        <div className="nb-bundle__root">
          <span className="nb-bundle__rootlabel">CHAIN_ROOT</span>
          <code className="nb-bundle__rootvalue">{bundle.chain_root}</code>
          <HashChip sha={bundle.chain_root} label="CHAIN ROOT" />
        </div>
        <TableScroll label="Bundle chain diagram — scrollable">
          <div className="nb-chainwrap">
            <ChainSVG sections={bundle.sections} />
          </div>
        </TableScroll>
        <div className="nb-bundle__sections">
          {bundle.sections.map((s) => (
            <div key={s.name} className="nb-bundle__section">
              <p className="nb-bundle__secname">{s.name.toUpperCase()}</p>
              <HashChip sha={s.sha256} />
              <p className="nb-bundle__secmeta nb-mono">{fmtBytes(s.bytes)} · {s.rows} {s.rows === 1 ? 'ROW' : 'ROWS'}</p>
              <p className="nb-bundle__secsummary">{s.summary}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

// ── verification — 7 checks + mock re-verify ─────────────────────────────────

type CheckPhase = 'pass' | 'fail' | 'run'
interface WorkingCheck {
  name: string
  ok: boolean
  detail: string
  phase: CheckPhase
}

function VerificationSection({ run }: { run: Run }) {
  const bundle = run.bundle!
  const reduced = useReducedMotion()
  const original = bundle.verification.checks
  const [checks, setChecks] = useState<WorkingCheck[]>(
    original.map((c) => ({ ...c, phase: c.ok ? 'pass' : 'fail' as CheckPhase })),
  )
  const [state, setState] = useState(bundle.verification.state)
  const [exit, setExit] = useState(bundle.verification.exit_code)
  const [running, setRunning] = useState(false)
  const [doneAt, setDoneAt] = useState<string | null>(null)
  const [announce, setAnnounce] = useState('')
  const timers = useRef<number[]>([])
  useEffect(() => () => { timers.current.forEach((t) => window.clearTimeout(t)) }, [])

  const reverify = () => {
    if (running) return
    const n = original.length
    setRunning(true)
    setDoneAt(null)
    setChecks(original.map((c) => ({ ...c, ok: true, phase: 'run' as CheckPhase })))
    setAnnounce(`MOCK RE-VERIFY RUNNING — 0 OF ${n} CHECKS PASSED`)
    if (reduced) {
      setChecks(original.map((c) => ({ ...c, ok: true, phase: 'pass' as CheckPhase })))
      setState('VERIFIED')
      setExit(0)
      setRunning(false)
      setDoneAt(mockStampNow())
      setAnnounce(`MOCK RE-VERIFY COMPLETE — ${n} OF ${n} CHECKS PASSED — STATE: VERIFIED (MOCK)`)
      return
    }
    original.forEach((c, i) => {
      const t = window.setTimeout(() => {
        setChecks((prev) => prev.map((pc, j) => (j <= i ? { ...pc, ok: true, phase: 'pass' as CheckPhase } : pc)))
        if (i === original.length - 1) {
          setState('VERIFIED')
          setExit(0)
          setRunning(false)
          setDoneAt(mockStampNow())
          setAnnounce(`MOCK RE-VERIFY COMPLETE — ${original.length} OF ${original.length} CHECKS PASSED — STATE: VERIFIED (MOCK)`)
        } else {
          setAnnounce(`MOCK RE-VERIFY RUNNING — ${i + 1} OF ${original.length} CHECKS PASSED`)
        }
      }, 120 * (i + 1))
      timers.current.push(t)
    })
  }

  const stateTone = state === 'VERIFIED' || state === 'VERIFIED_WITH_WARNINGS' ? 'acid' : state === 'INCOMPLETE' ? 'amber' : 'bone'

  return (
    <section className="nb-s12">
      <SectionTitle
        n="05"
        note="paa verify — offline, independent of the run. Exit codes are stable CI codes."
      >
        VERIFICATION — {original.length} CHECKS
      </SectionTitle>
      <div className="nb-verify">
        <div className="nb-verify__head">
          <Stamp word={state} tone={stateTone} size="lg" />
          {doneAt && <Sticker tone="acid" revealKey={doneAt}>RE-VERIFIED (MOCK)</Sticker>}
          <div className="nb-verify__headfacts">
            <Fact k="EXIT CODE" v={exit} mono />
            <Fact k="VERIFIED AT" v={doneAt ?? bundle.verification.verified_at} mono />
          </div>
          <BigButton tone="cobalt" onClick={reverify} disabled={running} className="nb-verify__btn">
            {running ? 'CHECKING…' : 'RE-VERIFY (MOCK)'}
          </BigButton>
        </div>
        <ol className="nb-checks">
          {checks.map((c) => (
            <li key={c.name} className="nb-check">
              <span className="nb-check__name nb-mono">{c.name.toUpperCase()}</span>
              <span className="nb-check__tagwrap nb-reveal" key={`${c.name}-${c.phase}`}>
                {c.phase === 'pass' && <Tag tone="acid">PASS</Tag>}
                {c.phase === 'fail' && <Tag tone="red">FAIL</Tag>}
                {c.phase === 'run' && <Tag tone="amber">CHECKING</Tag>}
              </span>
              <span className="nb-check__detail">{c.detail}</span>
            </li>
          ))}
        </ol>
        <Live>{announce}</Live>
        <p className="nb-verify__mocknote">
          MOCK — this button animates the design, it does not run a verifier. Real verification is
          offline and independent; its verdict is whatever the evidence says.
        </p>
      </div>
    </section>
  )
}

// ── signature ────────────────────────────────────────────────────────────────

function SignatureSection({ run }: { run: Run }) {
  const sig = run.bundle!.signature
  return (
    <section className="nb-s12 nb-signature nb-b-black">
      <p className="nb-signature__kicker">SIGNATURE — OVER CHAIN_ROOT</p>
      <p className="nb-signature__main">{sig.algorithm.toUpperCase()} · {sig.key_id.toUpperCase()}</p>
      <p className="nb-signature__trust">{sig.key_trust}</p>
      <div className="nb-signature__stickerrow">
        <Sticker outlineVariant tone="pink">SELF-ASSERTED — NO PIN</Sticker>
        <span className="nb-signature__note">
          Integrity is proven. Key trust is not. Without a pin the UI says self-asserted — never
          “trusted”.
        </span>
      </div>
    </section>
  )
}

// ── the eleven report items ──────────────────────────────────────────────────

function ReportSection({ run }: { run: Run }) {
  const report = run.bundle!.report
  return (
    <section className="nb-s12">
      <SectionTitle n="06" note="The §6.2 report — eleven items, every one either present or named-missing.">
        THE REPORT — {report.length} ITEMS
      </SectionTitle>
      <ol className="nb-report">
        {report.map((item) => (
          <li
            key={item.n}
            className={cx('nb-report__item', item.present ? 'nb-b-bone' : 'nb-b-red')}
          >
            <span className="nb-report__n" aria-hidden="true">{String(item.n).padStart(2, '0')}</span>
            <div className="nb-report__body">
              <p className="nb-report__label">{item.label}</p>
              <p className="nb-report__value">{item.value}</p>
              <p className="nb-report__absence">{item.absence_reason ?? ''}</p>
              <div className="nb-report__tags">
                {item.provenance === 'signed' && <Tag tone="acid">SIGNED</Tag>}
                {item.provenance === 'live' && <Tag tone="cobalt">LIVE</Tag>}
                {item.provenance === 'derived' && <Tag outlineVariant tone="black">DERIVED</Tag>}
                {item.present ? <Tag tone="green">PRESENT</Tag> : <Tag tone="red">MISSING</Tag>}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}

// ── no bundle / nothing to verify ────────────────────────────────────────────

function NoBundle({ run }: { run: Run }) {
  return (
    <section className="nb-s12 nb-nothing nb-o-black">
      <p className="nb-nothing__kicker">ATTESTED BUNDLE</p>
      <p className="nb-nothing__word">NO BUNDLE</p>
      <p className="nb-nothing__why">
        {run.status === 'recovered'
          ? 'The lineage was rolled back before attestation — compensation is a new, separately authorized action, so there is nothing signed here to verify.'
          : 'No attested evidence bundle was built for this lineage.'}
      </p>
    </section>
  )
}

function NothingToVerify({ run }: { run: Run }) {
  return (
    <section className="nb-s12 nb-nothing nb-o-black">
      <p className="nb-nothing__kicker">EVIDENCE</p>
      <p className="nb-nothing__word">NOTHING TO VERIFY</p>
      <p className="nb-nothing__why">
        {run.status === 'blocked'
          ? 'run-91bd0e was BLOCKED before any effect occurred: no files changed, no tests ran, no bundle was built. The denials themselves are the evidence — two journaled proposals, zero executed effects. A denial proves the proxy said no; it does not prove what the harness would have done outside the proxy.'
          : 'No evidence was captured for this lineage.'}
      </p>
      <p className="nb-nothing__caveat">CAVEAT — {run.caveat}</p>
    </section>
  )
}

// ── the view ─────────────────────────────────────────────────────────────────

export function ViewEvidence({
  selectedRunId, onSelectRun,
}: {
  selectedRunId: string
  onSelectRun: (id: string) => void
}) {
  const run = RUNS.find((r) => r.id === selectedRunId) ?? RUNS[0]
  const hasAnyEvidence =
    run.workspace.files.length > 0 || run.workspace.diff.length > 0 || run.tests.length > 0 || !!run.bundle

  let body: ReactNode
  if (!hasAnyEvidence) {
    body = <NothingToVerify run={run} />
  } else {
    body = (
      <>
        <FilesSection run={run} />
        <DiffSection run={run} />
        <TestsSection run={run} />
        {run.bundle ? (
          <>
            <BundleSection_ run={run} />
            <VerificationSection key={run.id} run={run} />
            <SignatureSection run={run} />
            <ReportSection run={run} />
          </>
        ) : (
          <NoBundle run={run} />
        )}
      </>
    )
  }

  return (
    <div className="nb-grid">
      <RunSwitcher selectedRunId={selectedRunId} onSelectRun={onSelectRun} />
      {body}
    </div>
  )
}

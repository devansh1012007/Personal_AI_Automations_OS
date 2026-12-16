// ─────────────────────────────────────────────────────────────────────────────
// Concept 18 · Agent Metropolis — District 3: RECORDS HALL
// The evidence bundle as a hall interior: reading desks for the sections,
// a blueprint cabinet for the diff, filing rows for the tests, and the
// inspection certificate with its 7 checks. Gap shelves are named, never
// blanked; runs without bundles get honest empty slots.
// ─────────────────────────────────────────────────────────────────────────────

import { useRef, useState } from 'react'
import { RUNS } from '../../data/scenario'
import type { BundleSectionName, Run } from '../../data/types'
import {
  AssertedChip,
  ChapterHead,
  HashBtn,
  Scroll,
  SecHead,
  TierChip,
  VerifyChip,
  fmtBytes,
  fmtClock,
  fmtDur,
  useMt,
  useReducedMotion,
  verifyStateOf,
} from './ui'

const SECTION_TIER: Record<BundleSectionName, string> = {
  mandate: 'Asserted',
  diff: 'Observed (T1)',
  commands: 'Mediated (T2) · Asserted',
  tests: 'Mediated (T2) · Asserted',
  approvals: 'Asserted',
  evidence: 'Observed (T1)',
}

const FILED = RUNS.filter((r) => r.bundle != null)
const UNFILED = RUNS.filter((r) => r.bundle == null)

function DiffView({ diff }: { diff: string }) {
  const lines = diff.split('\n')
  return (
    <Scroll label="Unified diff — blueprint cabinet" className="mt-diff-scroll">
      <pre className="mt-diff mt-mono">
        {lines.map((l, i) => {
          let cls = 'mt-diff-line'
          if (l.startsWith('@@')) cls += ' is-hunk'
          else if (l.startsWith('+++') || l.startsWith('---')) cls += ' is-meta'
          else if (l.startsWith('+')) cls += ' is-add'
          else if (l.startsWith('-')) cls += ' is-del'
          return (
            <span key={i} className={cls}>
              {l === '' ? ' ' : l}
            </span>
          )
        })}
      </pre>
    </Scroll>
  )
}

function FloorPlan({
  activeRoom,
  activeSection,
  onRoom,
  onDesk,
  incomplete,
}: {
  activeRoom: string | null
  activeSection: string | null
  onRoom: (room: string, targetId: string) => void
  onDesk: (section: string) => void
  incomplete: boolean
}) {
  const desks: { name: string; x: number; y: number }[] = [
    { name: 'mandate', x: 38, y: 44 },
    { name: 'diff', x: 130, y: 44 },
    { name: 'commands', x: 222, y: 44 },
    { name: 'tests', x: 38, y: 118 },
    { name: 'approvals', x: 130, y: 118 },
    { name: 'evidence', x: 222, y: 118 },
  ]
  return (
    <svg className="mt-hallplan" viewBox="0 0 780 430" role="group" aria-label="Records Hall floor plan">
      {/* outer walls */}
      <rect className="mt-hp-wall" x={10} y={10} width={760} height={380} rx={4} />
      <rect className="mt-hp-floor" x={18} y={18} width={744} height={364} rx={2} />

      {/* Reading room */}
      <g
        className={`mt-hp-room${activeRoom === 'sections' ? ' is-active' : ''}`}
        role="button"
        tabIndex={0}
        aria-label="Reading Room — six desks, one per bundle section. Activate to open the section plates."
        onClick={() => onRoom('sections', 'mt-rec-sections')}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onRoom('sections', 'mt-rec-sections')
          }
        }}
      >
        <rect className="mt-hp-room-box" x={24} y={30} width={278} height={160} rx={2} />
        <text className="mt-hp-room-name" x={36} y={52}>
          READING ROOM
        </text>
        <text className="mt-hp-room-sub" x={36} y={66}>
          bundle sections
        </text>
        {desks.map((d) => (
          <g key={d.name}>
            <rect
              className={`mt-hp-desk${activeSection === d.name ? ' is-active' : ''}${incomplete && (d.name === 'evidence' || d.name === 'tests') ? ' is-gap' : ''}`}
              x={d.x}
              y={d.y}
              width={78}
              height={30}
              rx={2}
            />
            <text className="mt-hp-desk-label" x={d.x + 39} y={d.y + 19} textAnchor="middle">
              {d.name}
            </text>
          </g>
        ))}
        {incomplete && <text className="mt-hp-gap-tag" x={36} y={182}>gap shelves labeled below</text>}
      </g>

      {/* Blueprint cabinet */}
      <g
        className={`mt-hp-room${activeRoom === 'diff' ? ' is-active' : ''}`}
        role="button"
        tabIndex={0}
        aria-label="Blueprint Cabinet — the git diff and changed files. Activate to open the blueprints."
        onClick={() => onRoom('diff', 'mt-rec-diff')}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onRoom('diff', 'mt-rec-diff')
          }
        }}
      >
        <rect className="mt-hp-room-box" x={322} y={30} width={226} height={120} rx={2} />
        <text className="mt-hp-room-name" x={334} y={52}>
          BLUEPRINT CABINET
        </text>
        <text className="mt-hp-room-sub" x={334} y={66}>
          diff · changed files
        </text>
        {[0, 1, 2].map((i) => (
          <rect key={i} className="mt-hp-drawer" x={334} y={78 + i * 22} width={202} height={16} rx={2} />
        ))}
      </g>

      {/* Filing rows */}
      <g
        className={`mt-hp-room${activeRoom === 'tests' ? ' is-active' : ''}`}
        role="button"
        tabIndex={0}
        aria-label="Filing Rows — test results with observed and asserted markers. Activate to open the filing rows."
        onClick={() => onRoom('tests', 'mt-rec-tests')}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onRoom('tests', 'mt-rec-tests')
          }
        }}
      >
        <rect className="mt-hp-room-box" x={568} y={30} width={190} height={280} rx={2} />
        <text className="mt-hp-room-name" x={580} y={52}>
          FILING ROWS
        </text>
        <text className="mt-hp-room-sub" x={580} y={66}>
          tests
        </text>
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <line key={i} className="mt-hp-row" x1={580} y1={86 + i * 34} x2={746} y2={86 + i * 34} />
        ))}
      </g>

      {/* Inspection desk */}
      <g
        className={`mt-hp-room${activeRoom === 'verify' ? ' is-active' : ''}`}
        role="button"
        tabIndex={0}
        aria-label="Inspection Desk — the verification certificate and signature. Activate to open the certificate."
        onClick={() => onRoom('verify', 'mt-rec-verify')}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onRoom('verify', 'mt-rec-verify')
          }
        }}
      >
        <rect className="mt-hp-room-box" x={322} y={170} width={226} height={140} rx={2} />
        <text className="mt-hp-room-name" x={334} y={192}>
          INSPECTION DESK
        </text>
        <text className="mt-hp-room-sub" x={334} y={206}>
          7 checks · signature
        </text>
        <circle className="mt-hp-stamp" cx={516} cy={282} r={16} />
        <text className="mt-hp-stamp-txt" x={516} y={286} textAnchor="middle">
          7
        </text>
      </g>

      {/* entrance + stacks of unfiled runs */}
      <text className="mt-hp-room-name" x={36} y={226}>
        UNFILED STACKS
      </text>
      <text className="mt-hp-room-sub" x={36} y={240}>
        runs without bundles — honest empty slots
      </text>
      {[0, 1, 2].map((i) => (
        <rect key={i} className="mt-hp-slot" x={36 + i * 88} y={252} width={76} height={34} rx={2} />
      ))}
      <text className="mt-hp-entrance" x={390} y={392} textAnchor="middle">
        ▽ ENTRANCE — evidence is filed, not summarized ▽
      </text>
    </svg>
  )
}

export function RecordsChapter({ runId }: { runId: string }) {
  const { openPermit, openRun } = useMt()
  const reduced = useReducedMotion()
  const [activeRoom, setActiveRoom] = useState<string | null>(null)
  const [activeSection, setActiveSection] = useState<string | null>(null)
  const sectionsRef = useRef<HTMLDivElement>(null)

  const withBundle = FILED.some((r) => r.id === runId)
  const run = (withBundle ? RUNS.find((r) => r.id === runId) : FILED[0]) as Run
  const bundle = run.bundle
  if (!bundle) return null
  const incomplete = bundle.verification.state === 'INCOMPLETE'

  const scrollTo = (id: string) => {
    const el = document.getElementById(id)
    if (!el) return
    el.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' })
  }

  return (
    <div className="mt-chapter">
      <ChapterHead
        code="D3"
        title="Records Hall"
        lead={
          <>
            Enter the hall: six reading desks (one per bundle section), the blueprint cabinet with the diff, filing rows
            of tests, and the inspection certificate. Tier stamps are words — Observed (T1), Mediated (T2), Asserted —
            because color never carries the claim alone.
          </>
        }
      />

      {/* filed runs */}
      <div className="mt-rec-tabs" role="group" aria-label="Bundles on file">
        <span className="mt-rec-tabs-label">On file:</span>
        {FILED.map((r) => (
          <button
            key={r.id}
            type="button"
            className={`mt-rec-tab${r.id === run.id ? ' is-active' : ''}`}
            aria-pressed={r.id === run.id}
            onClick={() => openRun(r.id)}
          >
            <span className="mt-mono">{r.id}</span>
            <VerifyChip state={verifyStateOf(r)} />
          </button>
        ))}
      </div>

      <div className="mt-scroll mt-hallplan-scroll" tabIndex={0} role="region" aria-label="Records Hall floor plan">
        <FloorPlan
          activeRoom={activeRoom}
          activeSection={activeSection}
          incomplete={incomplete}
          onRoom={(room, target) => {
            setActiveRoom(room)
            scrollTo(target)
          }}
          onDesk={(section) => {
            setActiveSection(section)
            scrollTo('mt-rec-sections')
          }}
        />
      </div>
      <p className="mt-hall-note">The floor plan is a navigation device — activate a room to walk to its shelves.</p>

      {incomplete && (
        <section className="mt-gapshelf" aria-label="Named gaps — empty shelves">
          <h2 className="mt-sec-title">Gap shelf — a missing item is named, never blanked</h2>
          <ul className="mt-gap-tags">
            <li className="mt-gap-tag">build/ subtree — unobserved</li>
            <li className="mt-gap-tag">test row — asserted</li>
            <li className="mt-gap-tag">transcript — truncated</li>
          </ul>
          <p className="mt-dim">
            The run committed; the proof is not complete. INCOMPLETE is a property of the evidence, not a verdict on the
            code.
          </p>
        </section>
      )}

      <div ref={sectionsRef} id="mt-rec-sections" className="mt-rec-anchor">
        <SecHead num="R·1" title="Reading desks — bundle sections" right={<span className="mt-mono mt-dim">{bundle.bundle_id}</span>} />
        <div className="mt-desks">
          {bundle.sections.map((s) => (
            <article key={s.name} className={`mt-desk${activeSection === s.name ? ' is-focus' : ''}`}>
              <header className="mt-desk-head">
                <h3 className="mt-desk-name">{s.name}</h3>
                <span className={`mt-chip mt-chip--${incomplete && (s.name === 'evidence' || s.name === 'tests') ? 'orange' : 'ink'}`}>
                  {SECTION_TIER[s.name]}
                </span>
              </header>
              <p className="mt-desk-summary">{s.summary}</p>
              <dl className="mt-desk-specs mt-mono">
                <div>
                  <dt>sha256</dt>
                  <dd>
                    <HashBtn hash={s.sha256} label={`${s.name} section sha256`} chars={10} />
                  </dd>
                </div>
                <div>
                  <dt>bytes</dt>
                  <dd>{fmtBytes(s.bytes)}</dd>
                </div>
                <div>
                  <dt>rows</dt>
                  <dd>{s.rows}</dd>
                </div>
              </dl>
            </article>
          ))}
        </div>
      </div>

      <div id="mt-rec-diff" className="mt-rec-anchor">
        <SecHead
          num="R·2"
          title="Blueprint cabinet — the diff"
          right={
            <span className="mt-mono mt-dim">
              {run.workspace.files.length} files · {run.workspace.git.commits} commits
            </span>
          }
        />
        <div className="mt-cabinet">
          <Scroll label="Changed files">
            <table className="mt-files">
              <thead>
                <tr>
                  <th scope="col">Path</th>
                  <th scope="col">Status</th>
                  <th scope="col">+/−</th>
                  <th scope="col">Size</th>
                  <th scope="col">sha256</th>
                </tr>
              </thead>
              <tbody>
                {run.workspace.files.map((f) => (
                  <tr key={f.path}>
                    <td className="mt-mono">{f.path}</td>
                    <td>{f.status}</td>
                    <td className="mt-mono">
                      <span className="mt-add-n">+{f.additions}</span> <span className="mt-del-n">−{f.deletions}</span>
                    </td>
                    <td className="mt-mono">{fmtBytes(f.size_bytes)}</td>
                    <td>
                      <HashBtn hash={f.sha256} label={`${f.path} sha256`} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
          <DiffView diff={run.workspace.diff} />
          <div className="mt-gitplate mt-mono">
            <span>head {run.workspace.git.head_before.slice(0, 8)} → {run.workspace.git.head_after.slice(0, 8)}</span>
            <span>dirty {String(run.workspace.git.dirty)}</span>
            <span>commits {run.workspace.git.commits}</span>
            <span className="mt-git-status">{run.workspace.git.status_short}</span>
          </div>
        </div>
      </div>

      <div id="mt-rec-tests" className="mt-rec-anchor">
        <SecHead
          num="R·3"
          title="Filing rows — tests"
          right={
            <span className="mt-mono mt-dim">
              {bundle.observed_tests} observed · {bundle.asserted_tests} asserted
            </span>
          }
        />
        <Scroll label="Test results">
          <table className="mt-tests">
            <thead>
              <tr>
                <th scope="col">Test</th>
                <th scope="col">State</th>
                <th scope="col">Source</th>
                <th scope="col">Duration</th>
                <th scope="col">Note</th>
              </tr>
            </thead>
            <tbody>
              {run.tests.map((t) => (
                <tr key={t.name}>
                  <td className="mt-mono">{t.name}</td>
                  <td>
                    <span className={`mt-chip mt-chip--${t.state === 'pass' ? 'teal' : 'orange'}`}>{t.state}</span>
                  </td>
                  <td>{t.source === 'observed' && t.tier != null ? <TierChip tier={t.tier} /> : <AssertedChip />}</td>
                  <td className="mt-mono">{fmtDur(t.duration_ms)}</td>
                  <td className="mt-dim">{t.note ?? '—'}</td>
                </tr>
              ))}
              {run.tests.length === 0 && (
                <tr>
                  <td colSpan={5} className="mt-dim">
                    No test rows filed for this run.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </Scroll>
        <p className="mt-dim mt-tests-note">
          A fail can mean “did not finish”, not “output wrong” — read the note before judging the code.
        </p>
      </div>

      <div id="mt-rec-verify" className="mt-rec-anchor">
        <SecHead
          num="R·4"
          title="Inspection certificate — verification"
          right={<VerifyChip state={bundle.verification.state} />}
        />
        <div className="mt-cert">
          <div className="mt-cert-head">
            <p className="mt-cert-title">
              {bundle.bundle_id} · <span className="mt-mono">{bundle.verification.state}</span>
            </p>
            <p className="mt-mono mt-dim">
              verified {fmtClock(bundle.verification.verified_at)}Z · exit {bundle.verification.exit_code} ·{' '}
              {bundle.location}
            </p>
          </div>
          <ul className="mt-checks">
            {bundle.verification.checks.map((c) => (
              <li key={c.name} className={`mt-check${c.ok ? '' : ' is-fail'}`}>
                <span className={`mt-check-ok mt-mono${c.ok ? '' : ' is-fail'}`}>{c.ok ? 'OK' : 'FAIL'}</span>
                <span className="mt-mono mt-check-name">{c.name}</span>
                <span className="mt-check-detail">{c.detail}</span>
              </li>
            ))}
          </ul>
          <div className="mt-cert-sig">
            <p className="mt-sig mt-mono">Ed25519 — self-asserted (no pin)</p>
            <p className="mt-dim">
              key <span className="mt-mono">{bundle.signature.key_id}</span> · signed over{' '}
              <span className="mt-mono">{bundle.signature.signed_over}</span>
            </p>
            <p className="mt-dim">{bundle.signature.key_trust}</p>
            <p className="mt-dim">
              chain_root <HashBtn hash={bundle.chain_root} label="bundle chain_root" chars={12} />
            </p>
          </div>
        </div>
      </div>

      <SecHead num="R·5" title="Unfiled stacks — honest empty slots" />
      <div className="mt-slots">
        {UNFILED.map((r) => (
          <article key={r.id} className="mt-slot">
            <header className="mt-slot-head">
              <span className="mt-mono">{r.id}</span>
              <span className={`mt-chip mt-chip--${r.status === 'unknown' ? 'orange' : 'dim'}`}>{verifyStateOf(r)}</span>
            </header>
            <p className="mt-dim">
              {r.status === 'blocked' && 'No bundle filed — the lineage terminated BLOCKED before attestation.'}
              {r.status === 'recovered' && 'No bundle filed — the lineage was rolled back via authored compensation.'}
              {r.status === 'unknown' && 'No bundle filed — parked for a human attestation; unknown is not failure.'}
            </p>
            <button type="button" className="mt-btn" onClick={() => openPermit(r.id)}>
              Open permit file
            </button>
          </article>
        ))}
      </div>
    </div>
  )
}

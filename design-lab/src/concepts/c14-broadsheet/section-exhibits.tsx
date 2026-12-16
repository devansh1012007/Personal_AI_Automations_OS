// ─────────────────────────────────────────────────────────────────────────────
// Concept 14 · Exhibits — the evidence page
// Area 3 of 5 (Evidence): the attested bundle filed as Exhibits A–F, the diff
// as a typeset legal document, tests as an agate table with observed/asserted
// markers per row, the printed verification checklist, the fine print (the
// eleven §6.2 report items) and the signature line with its ink stamp.
// ─────────────────────────────────────────────────────────────────────────────

import { useState, type ReactNode } from 'react'
import { getRun, primaryRun } from '../../data/scenario'
import {
  HashButton,
  Scroll,
  fmtBytes,
  fmtDur,
  fmtTime,
  testSourceWord,
  useBs,
} from './ui'

// ── The diff as a typeset legal document ────────────────────────────────────

function diffLineClass(ln: string): string {
  if (ln.startsWith('diff ') || ln.startsWith('index ') || ln.startsWith('--- ') || ln.startsWith('+++ ')) {
    return 'bs-dl-meta'
  }
  if (ln.startsWith('@@')) return 'bs-dl-hunk'
  if (ln.startsWith('+')) return 'bs-dl-add'
  if (ln.startsWith('-')) return 'bs-dl-del'
  return 'bs-dl-ctx'
}

function DiffDoc({ diff, label }: { diff: string; label: string }) {
  const lines = diff.split('\n')
  return (
    <Scroll label={label}>
      <pre className="bs-diffdoc">
        {lines.map((ln, i) => (
          <span key={i} className={diffLineClass(ln)}>
            {ln || ' '}
          </span>
        ))}
      </pre>
    </Scroll>
  )
}

// ── Circular ink stamp (decorative; the facts sit in adjacent text) ─────────

function RoundStamp() {
  return (
    <div className="bs-roundstamp-wrap" aria-hidden="true">
      <svg className="bs-roundstamp" viewBox="0 0 170 170">
        <circle cx="85" cy="85" r="80" />
        <circle cx="85" cy="85" r="69" />
        <defs>
          <path id="bs-rs-top" d="M 25,85 A 60,60 0 0 1 145,85" />
          <path id="bs-rs-bot" d="M 25,85 A 60,60 0 0 0 145,85" />
        </defs>
        <text className="bs-rs-arc">
          <textPath href="#bs-rs-top" startOffset="50%" textAnchor="middle">
            THE LEDGER GAZETTE · ATTESTATION DESK
          </textPath>
        </text>
        <text className="bs-rs-arc">
          <textPath href="#bs-rs-bot" startOffset="50%" textAnchor="middle">
            SELF-ASSERTED · NO PIN
          </textPath>
        </text>
        <text className="bs-rs-mid" x="85" y="72" textAnchor="middle">
          ED25519
        </text>
        <text className="bs-rs-mid" x="85" y="92" textAnchor="middle">
          FILED
        </text>
        <text className="bs-rs-mid" x="85" y="112" textAnchor="middle">
          2026-12-11
        </text>
      </svg>
    </div>
  )
}

// ── Exhibit frame ───────────────────────────────────────────────────────────

function Exhibit({
  letter,
  title,
  caption,
  plate,
  children,
  expandLabel,
}: {
  letter: string
  title: string
  caption: ReactNode
  plate: ReactNode
  children: ReactNode
  expandLabel: string
}) {
  const [open, setOpen] = useState(false)
  const id = `bs-ex-${letter}`
  return (
    <figure className="bs-exhibit" aria-labelledby={`bs-ex-cap-${letter}`}>
      <div className="bs-exhibit-plate">{plate}</div>
      <figcaption className="bs-exhibit-capwrap" id={`bs-ex-cap-${letter}`}>
        <p className="bs-exhibit-cap">
          Exhibit {letter} — {title}
        </p>
        <div className="bs-exhibit-body">{caption}</div>
        <button
          type="button"
          className="bs-exhibit-btn"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
        >
          {open ? 'Fold this exhibit closed' : `Unfold this exhibit — ${expandLabel}`}
        </button>
        <div id={id} className="bs-exhibit-detail" hidden={!open}>
          {children}
        </div>
      </figcaption>
    </figure>
  )
}

// ── Plates (typographic and halftone) ───────────────────────────────────────

function PlateMandate() {
  const m = primaryRun.mandate
  return (
    <div className="bs-plate-typo">
      <p className="bs-typo-h">Mandate {m.id}</p>
      <p>basis {m.basis} · requester {m.requester_asserted.kind}</p>
      <p>{m.requester_asserted.id} — identity assurance: {m.identity_assurance}</p>
      <p>profile {m.policy.label}</p>
      <p>
        budget {m.scope.budget.tokens.toLocaleString('en-US')} tokens ·{' '}
        {m.scope.budget.wall_clock_minutes} min
      </p>
    </div>
  )
}

function PlateAddsDels() {
  const adds = primaryRun.workspace.files.reduce((a, f) => a + f.additions, 0)
  const dels = primaryRun.workspace.files.reduce((a, f) => a + f.deletions, 0)
  const total = adds + dels
  const W = 760
  const H = 132
  const gap = 16
  const addW = Math.round(((W - gap) * adds) / total)
  const delW = W - gap - addW
  const step = 14
  const dotsAdd: { cx: number; cy: number }[] = []
  for (let x = 8; x < addW - 6; x += step) {
    for (let y = 12; y < H - 12; y += step) dotsAdd.push({ cx: x, cy: y })
  }
  const dotsDel: { cx: number; cy: number }[] = []
  for (let x = addW + gap + 8; x < W - 6; x += step) {
    for (let y = 12; y < H - 12; y += step) dotsDel.push({ cx: x, cy: y })
  }
  return (
    <div className="bs-plate-halftone">
      <svg
        className="bs-halftone"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Halftone plate — ${adds} additions as filled dots, ${dels} deletions as hollow dots; area proportional`}
      >
        {dotsAdd.map((d, i) => (
          <circle key={`a${i}`} className="bs-ht-fill" cx={d.cx} cy={d.cy} r={4} />
        ))}
        {dotsDel.map((d, i) => (
          <circle key={`d${i}`} className="bs-ht-hollow" cx={d.cx} cy={d.cy} r={4} />
        ))}
      </svg>
      <p className="bs-plate-legend">
        <span className="bs-ht-fillword">■ {adds} additions (filled)</span> ·{' '}
        <span className="bs-ht-hollowword">□ {dels} deletions (hollow)</span> · area
        proportional
      </p>
    </div>
  )
}

function PlateCommands() {
  const cmds = primaryRun.bundle?.commands ?? []
  return (
    <div className="bs-plate-typo bs-plate-typo--rows">
      {cmds.map((c) => (
        <p key={c.command}>
          <span className={c.source === 'asserted' ? 'bs-ochre-t' : undefined}>
            [{c.source}]
          </span>{' '}
          {c.command} <span className="bs-dim">exit {c.exit_code}</span>
        </p>
      ))}
    </div>
  )
}

function PlateTests() {
  const observed = primaryRun.bundle?.observed_tests ?? 0
  const asserted = primaryRun.bundle?.asserted_tests ?? 0
  const cols = 20
  const step = 15
  const H = Math.ceil((observed + asserted) / cols) * step + step
  const W = cols * step + step
  const dots = []
  for (let i = 0; i < observed + asserted; i++) {
    dots.push({
      cx: step / 2 + (i % cols) * step + 4,
      cy: step / 2 + Math.floor(i / cols) * step + 4,
      hollow: i >= observed,
    })
  }
  return (
    <div className="bs-plate-halftone">
      <svg
        className="bs-halftone"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Halftone plate — ${observed} observed test rows as filled dots, ${asserted} asserted row as a hollow dot`}
      >
        {dots.map((d, i) => (
          <circle
            key={i}
            className={d.hollow ? 'bs-ht-hollow' : 'bs-ht-fill'}
            cx={d.cx}
            cy={d.cy}
            r={4.4}
          />
        ))}
      </svg>
      <p className="bs-plate-legend">
        <span className="bs-ht-fillword">■ {observed} observed</span> ·{' '}
        <span className="bs-ht-hollowword">□ {asserted} asserted</span> · one dot per
        passing test row
      </p>
    </div>
  )
}

function PlateApproval() {
  const ap = primaryRun.bundle?.approvals[0]
  return (
    <div className="bs-plate-cert">
      <p className="bs-cert-word">Approved</p>
      <p className="bs-cert-sub">
        {ap ? `${ap.approver_asserted.kind} ${ap.approver_asserted.id}` : 'no approvals recorded'}
      </p>
      <p className="bs-cert-note">asserted approver — recorded, not authenticated</p>
    </div>
  )
}

function PlateChain() {
  const sections = primaryRun.bundle?.sections ?? []
  return (
    <div className="bs-plate-chain">
      {sections.map((s, i) => (
        <span key={s.name} className="bs-chain-item">
          <span className="bs-chain-block">
            <span className="bs-chain-name">{s.name}</span>
            <span className="bs-chain-sha">{s.sha256.slice(0, 8)}…</span>
          </span>
          {i < sections.length - 1 && <span className="bs-chain-arrow">→</span>}
        </span>
      ))}
      <span className="bs-chain-arrow">→</span>
      <span className="bs-chain-block bs-chain-block--root">
        <span className="bs-chain-name">chain_root</span>
        <span className="bs-chain-sha">{primaryRun.bundle?.chain_root.slice(0, 8)}…</span>
      </span>
    </div>
  )
}

// ── Checklist ───────────────────────────────────────────────────────────────

function Checklist({
  checks,
  compact,
}: {
  checks: { name: string; ok: boolean; detail: string }[]
  compact?: boolean
}) {
  return (
    <ul className={compact ? 'bs-checklist bs-checklist--compact' : 'bs-checklist'}>
      {checks.map((c) => (
        <li key={c.name} className={c.ok ? 'is-pass' : 'is-fail'}>
          <span className="bs-check-box" aria-hidden="true">
            {c.ok ? '✓' : '✗'}
          </span>
          <div>
            <p className="bs-check-name">
              {c.name} — <strong>{c.ok ? 'pass' : 'fail'}</strong>
            </p>
            <p className="bs-check-detail">{c.detail}</p>
          </div>
        </li>
      ))}
    </ul>
  )
}

// ── The page ────────────────────────────────────────────────────────────────

export function ExhibitsSection() {
  const { inspectHash } = useBs()
  const run = primaryRun
  const bundle = run.bundle
  if (!bundle) return null
  const incomplete = getRun('run-e8d92b')
  const sec = (name: string) => bundle.sections.find((s) => s.name === name)

  return (
    <div className="bs-sheet">
      <header className="bs-sechead">
        <p className="bs-runhead">
          <span className="bs-runhead-l">The Ledger Gazette</span>
          <span className="bs-runhead-c">Exhibits</span>
          <span className="bs-runhead-r">Page 3 · Seeded Edition</span>
        </p>
        <h1 className="bs-h1">Exhibits</h1>
        <p className="bs-sechead-deck">
          The evidence of the lead story, filed as exhibits. Each figure frames one
          section of the attested bundle; each caption says exactly what was observed,
          what was asserted, and what the signature does and does not prove.
        </p>
        <div className="bs-bundlemeta">
          <p>
            Bundle <strong>{bundle.bundle_id}</strong> · schema {bundle.schema} ·
            created {fmtTime(bundle.created_at)} · {bundle.sections.length} sections ·{' '}
            {bundle.observed_tests} observed / {bundle.asserted_tests} asserted test
            rows
          </p>
          <p>
            chain_root{' '}
            <HashButton hash={bundle.chain_root} label="bundle chain root" /> ·
            location {bundle.location}
          </p>
        </div>
      </header>

      <div className="bs-exhibit-grid">
        <Exhibit
          letter="A"
          title="Mandate, as recorded"
          caption={
            <p>
              {sec('mandate')?.summary} {sec('mandate')?.rows} row ·{' '}
              {fmtBytes(sec('mandate')?.bytes ?? 0)} · sha256{' '}
              <HashButton hash={sec('mandate')?.sha256 ?? ''} label="Exhibit A section digest" />.
              The requester's identity is asserted, never authenticated.
            </p>
          }
          plate={<PlateMandate />}
          expandLabel="the full mandate"
        >
          <div className="bs-plate-typo bs-plate-typo--doc">
            <p>mandate {run.mandate.id}</p>
            <p>basis: {run.mandate.basis}</p>
            <p>
              requester: {run.mandate.requester_asserted.kind}{' '}
              {run.mandate.requester_asserted.id}
            </p>
            <p>identity_assurance: {run.mandate.identity_assurance}</p>
            <p>policy: {run.mandate.policy.label}</p>
            <p>
              policy sha256:{' '}
              <HashButton hash={run.mandate.policy.sha256} label="mandate policy sha256" />
            </p>
            <p>workspace: {run.mandate.scope.workspace}</p>
            <p>permission_mode: {run.mandate.scope.permission_mode}</p>
            <p>
              budget: {run.mandate.scope.budget.tokens.toLocaleString('en-US')} tokens
              · {run.mandate.scope.budget.wall_clock_minutes} wall-clock minutes
            </p>
          </div>
        </Exhibit>

        <Exhibit
          letter="B"
          title="Git delta, observed (T1)"
          caption={
            <p>
              {sec('diff')?.summary} {sec('diff')?.rows} rows ·{' '}
              {fmtBytes(sec('diff')?.bytes ?? 0)} · sha256{' '}
              <HashButton hash={sec('diff')?.sha256 ?? ''} label="Exhibit B section digest" />.
              Discovered from outside the harness by the observe sweep — a file delta
              is never upgraded to a tool call.
            </p>
          }
          plate={<PlateAddsDels />}
          expandLabel="the diff, typeset in full"
        >
          <DiffDoc
            diff={run.workspace.diff}
            label="Git diff — ledger_client.py and reconcile.py, unified format"
          />
          <Scroll label="Changed files table">
            <table className="bs-agate-table">
              <thead>
                <tr>
                  <th scope="col">Path</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="bs-num">Additions</th>
                  <th scope="col" className="bs-num">Deletions</th>
                  <th scope="col" className="bs-num">Size</th>
                  <th scope="col">sha256</th>
                </tr>
              </thead>
              <tbody>
                {run.workspace.files.map((f) => (
                  <tr key={f.path}>
                    <td>{f.path}</td>
                    <td>{f.status}</td>
                    <td className="bs-num">{f.additions}</td>
                    <td className="bs-num">{f.deletions}</td>
                    <td className="bs-num">{fmtBytes(f.size_bytes)}</td>
                    <td>
                      <HashButton hash={f.sha256} label={`${f.path} digest`} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
          <div className="bs-plate-typo bs-plate-typo--doc">
            <p>
              head_before {run.workspace.git.head_before.slice(0, 12)}… · head_after{' '}
              {run.workspace.git.head_after.slice(0, 12)}… · head unchanged
            </p>
            <p>
              worktree {run.workspace.git.dirty ? 'dirty' : 'clean'} ·{' '}
              {run.workspace.git.commits} commits
            </p>
            <pre className="bs-gitstatus">{run.workspace.git.status_short}</pre>
          </div>
        </Exhibit>

        <Exhibit
          letter="C"
          title="Commands, with their witnesses"
          caption={
            <p>
              {sec('commands')?.summary} {sec('commands')?.rows} rows ·{' '}
              {fmtBytes(sec('commands')?.bytes ?? 0)} · sha256{' '}
              <HashButton hash={sec('commands')?.sha256 ?? ''} label="Exhibit C section digest" />.
              Observed rows carry an evidence digest; asserted rows say who typed them.
            </p>
          }
          plate={<PlateCommands />}
          expandLabel="every command row"
        >
          <Scroll label="Commands table — observed vs asserted">
            <table className="bs-agate-table">
              <thead>
                <tr>
                  <th scope="col">Command</th>
                  <th scope="col">Source</th>
                  <th scope="col" className="bs-num">Exit</th>
                  <th scope="col">State</th>
                  <th scope="col">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {bundle.commands.map((c) => (
                  <tr key={c.command}>
                    <td>
                      {c.command}
                      {c.note != null && <span className="bs-cellnote"> — {c.note}</span>}
                    </td>
                    <td className={c.source === 'asserted' ? 'bs-ochre-t' : undefined}>
                      {c.source === 'asserted' ? 'Asserted' : 'Observed'}
                    </td>
                    <td className="bs-num">{c.exit_code}</td>
                    <td>{c.state}</td>
                    <td>
                      <HashButton hash={c.evidence_sha256} label={`${c.command} evidence digest`} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        </Exhibit>

        <Exhibit
          letter="D"
          title="Tests, observed and asserted"
          caption={
            <p>
              {sec('tests')?.summary} {sec('tests')?.rows} rows ·{' '}
              {fmtBytes(sec('tests')?.bytes ?? 0)} · sha256{' '}
              <HashButton hash={sec('tests')?.sha256 ?? ''} label="Exhibit D section digest" />.
              Passing tests are evidence of what ran — correctness against intent
              remains a human judgement.
            </p>
          }
          plate={<PlateTests />}
          expandLabel="the agate table, every row"
        >
          <Scroll label="Test results table — observed vs asserted per row">
            <table className="bs-agate-table">
              <thead>
                <tr>
                  <th scope="col">Test</th>
                  <th scope="col">State</th>
                  <th scope="col" className="bs-num">Duration</th>
                  <th scope="col">Source</th>
                  <th scope="col">Note</th>
                </tr>
              </thead>
              <tbody>
                {run.tests.map((t) => (
                  <tr key={t.name}>
                    <td>{t.name}</td>
                    <td>{t.state}</td>
                    <td className="bs-num">{fmtDur(t.duration_ms)}</td>
                    <td className={t.source === 'asserted' ? 'bs-ochre-t' : undefined}>
                      {testSourceWord(t)}
                    </td>
                    <td>{t.note ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        </Exhibit>

        <Exhibit
          letter="E"
          title="Approvals, as asserted"
          caption={
            <p>
              {sec('approvals')?.summary} {sec('approvals')?.rows} row ·{' '}
              {fmtBytes(sec('approvals')?.bytes ?? 0)} · sha256{' '}
              <HashButton hash={sec('approvals')?.sha256 ?? ''} label="Exhibit E section digest" />.
              The approver is recorded as asserted — the bundle never claims the
              approval was authenticated.
            </p>
          }
          plate={<PlateApproval />}
          expandLabel="the approval record"
        >
          {bundle.approvals.map((a) => (
            <div key={a.recorded_at} className="bs-plate-typo bs-plate-typo--doc">
              <p>
                decision: <strong>{a.decision}</strong>
              </p>
              <p>
                approver_asserted: {a.approver_asserted.kind} {a.approver_asserted.id}
              </p>
              <p>recorded_at: {fmtTime(a.recorded_at)}</p>
              <p className="bs-diffquote">“{a.note}”</p>
            </div>
          ))}
        </Exhibit>

        <Exhibit
          letter="F"
          title="Evidence artifacts and the chain"
          caption={
            <p>
              {sec('evidence')?.summary} {sec('evidence')?.rows} rows ·{' '}
              {fmtBytes(sec('evidence')?.bytes ?? 0)} · sha256{' '}
              <HashButton hash={sec('evidence')?.sha256 ?? ''} label="Exhibit F section digest" />.
              Section digests chain from genesis; the root is what the signature
              covers.
            </p>
          }
          plate={<PlateChain />}
          expandLabel="every section of the bundle"
        >
          <Scroll label="Bundle sections table">
            <table className="bs-agate-table">
              <thead>
                <tr>
                  <th scope="col">Section</th>
                  <th scope="col" className="bs-num">Rows</th>
                  <th scope="col" className="bs-num">Bytes</th>
                  <th scope="col">sha256</th>
                  <th scope="col">Summary</th>
                </tr>
              </thead>
              <tbody>
                {bundle.sections.map((s) => (
                  <tr key={s.name}>
                    <td>{s.name}</td>
                    <td className="bs-num">{s.rows}</td>
                    <td className="bs-num">{fmtBytes(s.bytes)}</td>
                    <td>
                      <HashButton hash={s.sha256} label={`section ${s.name} digest`} />
                    </td>
                    <td>{s.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        </Exhibit>
      </div>

      {/* ── The printed checklist ──────────────────────────────────────── */}
      <section className="bs-checkblock" aria-labelledby="bs-check-h">
        <h2 id="bs-check-h" className="bs-sec-h">
          The Checklist — all seven checks
        </h2>
        <p className="bs-sec-note">
          Offline verification, {fmtTime(bundle.verification.verified_at)} · state{' '}
          <strong>{bundle.verification.state}</strong> · exit{' '}
          {bundle.verification.exit_code}. Marks are printed; the words pass and fail
          are printed with them — never colour alone.
        </p>
        <Checklist checks={bundle.verification.checks} />

        {incomplete?.bundle && (
          <div className="bs-annex">
            <h3 className="bs-annex-h">Annex — an incomplete edition's checklist</h3>
            <p className="bs-sec-note">
              A second bundle, {incomplete.bundle.bundle_id} ({incomplete.id}), graded{' '}
              <strong>{incomplete.bundle.verification.state}</strong> — exit{' '}
              {incomplete.bundle.verification.exit_code}. Three checks failed on named
              gaps; the failures are printed, not hidden.
            </p>
            <Checklist checks={incomplete.bundle.verification.checks} compact />
          </div>
        )}
      </section>

      {/* ── The fine print: the eleven report items ────────────────────── */}
      <section className="bs-fineprintblock" aria-labelledby="bs-fp-h">
        <h2 id="bs-fp-h" className="bs-sec-h">
          The Fine Print — the eleven report items
        </h2>
        <ol className="bs-fineprint">
          {bundle.report.map((r) => (
            <li key={r.n}>
              <p className="bs-fp-label">{r.n}. {r.label}</p>
              <p className="bs-fp-value">{r.value}</p>
              <p className="bs-fp-prov">
                provenance: {r.provenance}
                {r.present ? '' : ` — ${r.absence_reason ?? 'absent'}`}
              </p>
            </li>
          ))}
        </ol>
      </section>

      {/* ── The signature line ─────────────────────────────────────────── */}
      <section className="bs-signblock" aria-labelledby="bs-sign-h">
        <h2 id="bs-sign-h" className="bs-sec-h">
          The Signature
        </h2>
        <div className="bs-signrow">
          <RoundStamp />
          <div className="bs-sign-text">
            <p className="bs-sign-line">Signed: Ed25519 — self-asserted (no pin)</p>
            <p className="bs-sign-meta">
              key {bundle.signature.key_id} · signed over {bundle.signature.signed_over}{' '}
              · chain root{' '}
              <button
                type="button"
                className="bs-hash"
                onClick={() => inspectHash(bundle.chain_root, 'bundle chain root')}
              >
                {bundle.chain_root.slice(0, 8)}…
              </button>
            </p>
            <p className="bs-sign-note">
              <em>“{bundle.signature.key_trust}”</em>
            </p>
            <p className="bs-sign-meta">
              A signature is not an identity: it proves the bundle was not altered
              after signing. Whether the key belongs to someone you trust is a
              separate fact — without a pin, the paper says self-asserted, never
              trusted.
            </p>
          </div>
        </div>
      </section>
    </div>
  )
}

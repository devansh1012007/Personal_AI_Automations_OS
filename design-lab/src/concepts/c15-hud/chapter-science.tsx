// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Station 03 — SCIENCE (evidence)
// The assay console: bundle sections as sample trays (tier stamps on every
// tray), the git diff as a spectrum scan, the test table with observed/asserted
// markers, the seven verification checks, and the signature honesty readout.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { BundleSection, BundleSectionName, Run } from '../../data/types'
import {
  AssertedChip,
  Fact,
  HashButton,
  Panel,
  Scroll,
  fmtBytes,
  fmtDur,
  fmtInt,
  fmtTime,
  useBridge,
} from './ui'

/** Honest tier stamps per section — only the sanctioned wordings. */
function stampsFor(name: BundleSectionName): string[] {
  switch (name) {
    case 'mandate':
      return ['Asserted']
    case 'diff':
      return ['Observed (T1)']
    case 'commands':
      return ['Mediated (T2)', 'Asserted']
    case 'tests':
      return ['Mediated (T2)', 'Asserted']
    case 'approvals':
      return ['Asserted']
    case 'evidence':
      return ['Observed (T1)']
  }
}

export function ScienceStation({ run }: { run: Run }) {
  return (
    <>
      <header className="hb-station-head">
        <p className="hb-station-kicker">Station 03 · Evidence</p>
        <h1 className="hb-h1">Science — assay console</h1>
        <p className="hb-station-lead">
          The attested bundle, dissected. Every tray carries its tier stamp; every digest
          is inspectable; the signature is reported honestly — integrity proven, key
          trust not.
        </p>
      </header>

      {run.bundle ? (
        <>
          <SampleTrays run={run} />
          <VerificationPanel run={run} />
          <SignatureReadout run={run} />
        </>
      ) : (
        <NoBundleConsole run={run} />
      )}
    </>
  )
}

// ── Sample trays — one per bundle section, expandable ───────────────────────

function SampleTrays({ run }: { run: Run }) {
  const b = run.bundle!
  const [open, setOpen] = useState<Set<BundleSectionName>>(new Set())
  const { announce } = useBridge()

  const toggle = (name: BundleSectionName) => {
    setOpen((prev) => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      announce(`${name} tray ${next.has(name) ? 'expanded' : 'collapsed'}`)
      return next
    })
  }

  return (
    <Panel
      title="Sample trays"
      kicker={`Bundle ${b.bundle_id} · ${b.schema}`}
      right={`${b.sections.length} SECTIONS · ${fmtBytes(b.sections.reduce((a, s) => a + s.bytes, 0))}`}
    >
      <div className="hb-trays">
        {b.sections.map((s) => (
          <Tray
            key={s.name}
            section={s}
            run={run}
            open={open.has(s.name)}
            onToggle={() => toggle(s.name)}
          />
        ))}
      </div>
      <p className="hb-station-lead" style={{ marginTop: 12 }}>
        Activate a tray to expand its sample. Tier stamps are properties of the evidence,
        not judgements on the code.
      </p>
    </Panel>
  )
}

function Tray({
  section,
  run,
  open,
  onToggle,
}: {
  section: BundleSection
  run: Run
  open: boolean
  onToggle: () => void
}) {
  const stamps = stampsFor(section.name)
  return (
    <article className="hb-tray">
      <div className="hb-tray-edge">
        <div className="hb-tray-in">
          <button type="button" className="hb-tray-toggle" aria-expanded={open} onClick={onToggle}>
            <span className="hb-tray-head">
              <span className="hb-tray-name">{section.name}</span>
              <span className="hb-tray-caret" aria-hidden="true">{open ? '▾' : '▸'}</span>
            </span>
            <span className="hb-tray-stamps">
              {stamps.map((st) => (
                <span
                  key={st}
                  className={`hb-chip ${st === 'Asserted' ? 'hb-chip--asserted' : st === 'Observed (T1)' ? 'hb-chip--t1' : 'hb-chip--t2'}`}
                >
                  {st}
                </span>
              ))}
            </span>
            <span className="hb-tray-meta">
              {fmtInt(section.rows)} rows · {fmtBytes(section.bytes)}
            </span>
            <span className="hb-tray-sum">{section.summary}</span>
            <span className="hb-tray-toggle-hint">
              {open ? 'Collapse tray' : 'Expand tray'}
            </span>
          </button>
          <p className="hb-tray-digest">
            sha256{' '}
            <HashButton hash={section.sha256} label={`Section ${section.name} — ${run.bundle!.bundle_id}`} />
          </p>
          {open && (
            <div className="hb-tray-body">
              <TrayBody name={section.name} run={run} />
            </div>
          )}
        </div>
      </div>
    </article>
  )
}

/** Expanded tray content, per section. */
function TrayBody({ name, run }: { name: BundleSectionName; run: Run }) {
  const b = run.bundle!

  if (name === 'mandate') {
    return (
      <dl className="hb-facts">
        <Fact k="Mandate" tone="ion">{run.mandate.id}</Fact>
        <Fact k="Basis" tone={run.mandate.basis === 'inferred' ? 'amber' : undefined}>
          {run.mandate.basis}
        </Fact>
        <Fact k="Requester (asserted)">{run.mandate.requester_asserted.id}</Fact>
        <Fact k="Policy profile">{run.mandate.policy.label}</Fact>
      </dl>
    )
  }

  if (name === 'diff') {
    return (
      <>
        <SpectrumScan diff={run.workspace.diff} />
        <Scroll label={`Changed files — ${run.id}`}>
          <table className="hb-datatable">
            <thead>
              <tr>
                <th scope="col">Path</th>
                <th scope="col">Status</th>
                <th scope="col">Add / del</th>
                <th scope="col">Bytes</th>
                <th scope="col">sha256</th>
              </tr>
            </thead>
            <tbody>
              {run.workspace.files.map((f) => (
                <tr key={f.path}>
                  <td className="hb-mono-c">{f.path}</td>
                  <td className={`hb-word ${f.status === 'deleted' ? 'hb-word--amber' : 'hb-word--ion'}`}>
                    {f.status}
                  </td>
                  <td className="hb-mono-c">
                    <span className="hb-ion-c">+{f.additions}</span> /{' '}
                    <span className="hb-amber-c">−{f.deletions}</span>
                  </td>
                  <td className="hb-mono-c">{fmtBytes(f.size_bytes)}</td>
                  <td className="hb-mono-c">
                    <HashButton hash={f.sha256} label={`File digest — ${f.path}`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
        <dl className="hb-facts">
          <Fact k="Head before">{run.workspace.git.head_before.slice(0, 16)}…</Fact>
          <Fact k="Head after">{run.workspace.git.head_after.slice(0, 16)}…</Fact>
          <Fact k="Worktree">{run.workspace.git.dirty ? 'dirty' : 'clean'} · {run.workspace.git.commits} commits</Fact>
        </dl>
      </>
    )
  }

  if (name === 'commands') {
    return (
      <Scroll label={`Command rows — ${run.id}`}>
        <table className="hb-datatable">
          <thead>
            <tr>
              <th scope="col">Command</th>
              <th scope="col">Source</th>
              <th scope="col">Exit</th>
              <th scope="col">State</th>
            </tr>
          </thead>
          <tbody>
            {b.commands.map((c, i) => (
              <tr key={i}>
                <td className="hb-mono-c">{c.command}</td>
                <td>
                  {c.source === 'observed' ? (
                    <span className="hb-chip hb-chip--t2">Mediated (T2)</span>
                  ) : (
                    <AssertedChip />
                  )}
                </td>
                <td className="hb-mono-c">{c.exit_code}</td>
                <td className="hb-dim-c">
                  {c.state}
                  {c.note != null && <span className="hb-tray-meta"> — {c.note}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Scroll>
    )
  }

  if (name === 'tests') {
    return <TestsTable run={run} />
  }

  if (name === 'approvals') {
    if (b.approvals.length === 0) {
      return <p className="hb-empty">No approvals recorded.</p>
    }
    return (
      <dl className="hb-facts">
        {b.approvals.map((a, i) => (
          <Fact key={i} k={`${a.decision} · ${fmtTime(a.recorded_at)}`}>
            {a.approver_asserted.kind} · {a.approver_asserted.id} (asserted) — {a.note}
          </Fact>
        ))}
      </dl>
    )
  }

  // evidence
  return (
    <dl className="hb-facts">
      <Fact k="Observed tests">{fmtInt(b.observed_tests)}</Fact>
      <Fact k="Asserted tests">{fmtInt(b.asserted_tests)}</Fact>
      <Fact k="Location">{b.location}</Fact>
      <Fact k="Chain root">
        <HashButton hash={b.chain_root} label={`Chain root — ${b.bundle_id}`} />
      </Fact>
    </dl>
  )
}

// ── Tests table — observed vs asserted markers ──────────────────────────────

function TestsTable({ run }: { run: Run }) {
  return (
    <Scroll label={`Test results — ${run.id}`}>
      <table className="hb-datatable">
        <thead>
          <tr>
            <th scope="col">Test</th>
            <th scope="col">State</th>
            <th scope="col">Duration</th>
            <th scope="col">Source</th>
            <th scope="col">Note</th>
          </tr>
        </thead>
        <tbody>
          {run.tests.map((t, i) => (
            <tr key={i}>
              <td className="hb-mono-c">{t.name}</td>
              <td>
                <span className={`hb-word ${t.state === 'pass' ? 'hb-word--ion' : 'hb-word--amber'}`}>
                  {t.state}
                </span>
              </td>
              <td className="hb-mono-c">{fmtDur(t.duration_ms)}</td>
              <td>
                {t.source === 'observed' ? (
                  <span className="hb-chip hb-chip--t2">Mediated (T2)</span>
                ) : (
                  <AssertedChip />
                )}
              </td>
              <td className="hb-dim-c">{t.note ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {run.tests.length === 0 && <p className="hb-empty">No test rows recorded.</p>}
    </Scroll>
  )
}

// ── Spectrum scan — the git diff with add/del tinting ───────────────────────

function SpectrumScan({ diff }: { diff: string }) {
  if (diff === '') {
    return <p className="hb-empty">No diff recorded — the effect never happened.</p>
  }
  return (
    <div className="hb-scanwrap">
      <div className="hb-scanlines" tabIndex={0} role="region" aria-label="Spectrum scan — unified git diff">
        <pre className="hb-diff">
          {diff.split('\n').map((line, i) => {
            let cls: string | undefined
            if (line.startsWith('+')) cls = 'hb-diff-add'
            else if (line.startsWith('-')) cls = 'hb-diff-del'
            else if (line.startsWith('@@')) cls = 'hb-diff-hunk'
            return (
              <span key={i} className={cls}>
                {line}
              </span>
            )
          })}
        </pre>
      </div>
    </div>
  )
}

// ── Verification checklist — all seven checks ───────────────────────────────

function VerificationPanel({ run }: { run: Run }) {
  const v = run.bundle!.verification
  const pass = v.checks.filter((c) => c.ok).length
  const allPass = pass === v.checks.length
  return (
    <Panel
      title="Verification checks"
      kicker={`Offline verifier · exit ${v.exit_code}`}
      right={`${pass}/${v.checks.length} PASS`}
      tone={allPass ? undefined : 'amber'}
    >
      <dl className="hb-facts" style={{ marginBottom: 12 }}>
        <Fact k="State" tone={allPass ? 'ion' : 'amber'}>{v.state}</Fact>
        <Fact k="Exit code">{v.exit_code}</Fact>
        <Fact k="Verified at">{fmtTime(v.verified_at)}</Fact>
      </dl>
      <div className="hb-checklist">
        {v.checks.map((c) => (
          <div key={c.name} className={`hb-check${c.ok ? '' : ' hb-check--fail'}`}>
            <span className="hb-check-glyph">{c.ok ? 'PASS' : 'FAIL'}</span>
            <span className="hb-check-name">{c.name}</span>
            <span className="hb-check-detail">{c.detail}</span>
          </div>
        ))}
      </div>
    </Panel>
  )
}

// ── Signature readout — the honesty floor ───────────────────────────────────

function SignatureReadout({ run }: { run: Run }) {
  const sig = run.bundle!.signature
  return (
    <Panel title="Signature readout" kicker="Integrity vs trust — stated separately">
      <p className="hb-dialog-title" style={{ marginBottom: 10 }}>
        Ed25519 · self-asserted (no pin)
      </p>
      <dl className="hb-facts">
        <Fact k="Algorithm">{sig.algorithm}</Fact>
        <Fact k="Key id" tone="amber">{sig.key_id}</Fact>
        <Fact k="Signed over">{sig.signed_over}</Fact>
      </dl>
      <blockquote className="hb-insp-quote hb-insp-quote--amber" style={{ marginTop: 12 }}>
        <span className="hb-insp-qk">Key trust — verbatim</span>
        {sig.key_trust}
      </blockquote>
      <p className="hb-station-lead" style={{ marginTop: 10 }}>
        The signature proves the bundle was not altered after signing. Whether the key
        belongs to someone you trust is a separate fact — without a pin, the bridge says
        “self-asserted”, never “trusted”.
      </p>
    </Panel>
  )
}

// ── Lineages without a bundle — honest absence, named ───────────────────────

function NoBundleConsole({ run }: { run: Run }) {
  const why: Record<string, string> = {
    denied:
      'The lineage was terminated BLOCKED at the gate — no diff, no tests, no bundle. The denied proposals are journalled; the effects never happened.',
    interrupted:
      'The lineage was memory-killed mid-write and rolled back by the recovery sweep — no attested bundle was built. The workspace drift and the compensation order are on the Engineering station.',
    unknown:
      'The run was SIGKILLed mid-flight and parked for a human — no bundle was built. Whether the dry-run mutated the staging ledger is UNKNOWN; nothing is silently graded.',
  }
  return (
    <>
      <Panel title="Assay console" kicker={`No attested bundle — ${run.id}`} tone="amber">
        <p className="hb-empty hb-empty--amber">{why[run.scenario] ?? 'No attested bundle for this lineage.'}</p>
        <h3 className="hb-h3" style={{ marginTop: 16 }}>What the observer did see</h3>
        <dl className="hb-facts">
          <Fact k="Changed files" tone={run.workspace.files.length > 0 ? 'amber' : undefined}>
            {run.workspace.files.length > 0
              ? run.workspace.files.map((f) => f.path).join(' · ')
              : 'none — the worktree is clean'}
          </Fact>
          <Fact k="Tests">{run.tests.length > 0 ? `${run.tests.length} row(s) — see below` : 'no test rows'}</Fact>
          <Fact k="Worktree">
            {run.workspace.git.dirty ? 'dirty' : 'clean'} · head {run.workspace.git.head_after.slice(0, 12)}…
          </Fact>
        </dl>
        {run.tests.length > 0 && (
          <div style={{ marginTop: 12 }}>
            <TestsTable run={run} />
          </div>
        )}
      </Panel>
    </>
  )
}

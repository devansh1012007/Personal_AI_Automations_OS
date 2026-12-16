// ─────────────────────────────────────────────────────────────────────────────
// Concept 16 · Harvest — the evidence area
// The bundle is the harvest basket: one fruit per section, each stamped with
// its tier — Observed (T1) sections are apples, asserted rows are berries
// marked "asserted, not proven", mixed sections are pears. The diff is a book
// of pressed leaves; files are seeds; tests are taste-tests; verification is
// the harvest certificate, signed self-asserted (no pin). The incomplete
// basket visibly misses fruit — the gaps are named, never blanked.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { BundleSectionName, CommandRow, EvidenceBundle, Run, TestResult } from '../../data/types'
import { RUNS } from '../../data/scenario'
import {
  AssertChip,
  DigestButton,
  Scroll,
  Tag,
  TierChip,
  fmtBytes,
  fmtDur,
  fmtInt,
  fmtTime,
  useGh,
} from './ui'

// ── fruit art ───────────────────────────────────────────────────────────────

function FruitArt({ kind }: { kind: 'apple' | 'berry' | 'pear' | 'pod' | 'gap' }) {
  if (kind === 'gap') {
    return (
      <svg viewBox="0 0 40 40" width="38" height="38" aria-hidden="true" focusable="false">
        <circle cx="20" cy="20" r="14" fill="none" stroke="var(--gh-loam-3)" strokeWidth="2" strokeDasharray="4 4" />
        <path d="M13,20 h14" stroke="var(--gh-loam-3)" strokeWidth="2" strokeLinecap="round" />
      </svg>
    )
  }
  if (kind === 'apple') {
    return (
      <svg viewBox="0 0 40 40" width="38" height="38" aria-hidden="true" focusable="false">
        <path d="M20,10 q1,-5 5,-7" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="2" strokeLinecap="round" />
        <path d="M21,9 q6,-6 10,-1 q-4,7 -10,3 Z" fill="var(--gh-leaf)" stroke="var(--gh-leaf-deep)" strokeWidth="1.4" />
        <path d="M20,12 C13,10 8,15 8,22 C8,30 14,35 20,34 C26,35 32,30 32,22 C32,15 27,10 20,12 Z" fill="var(--gh-sprout)" stroke="var(--gh-sprout-deep)" strokeWidth="1.6" />
        <path d="M14,18 q-2,4 0,8 M26,18 q2,4 0,8" fill="none" stroke="var(--gh-sprout-deep)" strokeOpacity="0.5" strokeWidth="1.2" />
      </svg>
    )
  }
  if (kind === 'berry') {
    return (
      <svg viewBox="0 0 40 40" width="38" height="38" aria-hidden="true" focusable="false">
        <path d="M20,8 q1,-4 4,-6" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="2" strokeLinecap="round" />
        <circle cx="14" cy="22" r="6.5" fill="var(--gh-clay)" stroke="var(--gh-clay-deep)" strokeWidth="1.5" />
        <circle cx="26" cy="24" r="6.5" fill="var(--gh-clay)" stroke="var(--gh-clay-deep)" strokeWidth="1.5" />
        <circle cx="20" cy="31" r="6.5" fill="var(--gh-clay)" stroke="var(--gh-clay-deep)" strokeWidth="1.5" />
        <circle cx="13" cy="21" r="1.4" fill="var(--gh-kraft)" />
        <circle cx="25" cy="23" r="1.4" fill="var(--gh-kraft)" />
        <circle cx="19" cy="30" r="1.4" fill="var(--gh-kraft)" />
      </svg>
    )
  }
  if (kind === 'pear') {
    return (
      <svg viewBox="0 0 40 40" width="38" height="38" aria-hidden="true" focusable="false">
        <path d="M20,7 q1,-3 4,-4" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="2" strokeLinecap="round" />
        <path d="M21,6 q5,-5 9,-1 q-3,6 -8,3 Z" fill="var(--gh-leaf)" stroke="var(--gh-leaf-deep)" strokeWidth="1.3" />
        <path d="M20,9 C18,12 14,15 13,21 C11.5,29 15,35 20,35 C25,35 28.5,29 27,21 C26,15 22,12 20,9 Z" fill="var(--gh-sprout)" stroke="var(--gh-sprout-deep)" strokeWidth="1.6" />
        <path d="M17,26 q3,3 6,0" fill="none" stroke="var(--gh-clay-wash)" strokeWidth="2.2" strokeLinecap="round" />
      </svg>
    )
  }
  // seed pod — the mandate
  return (
    <svg viewBox="0 0 40 40" width="38" height="38" aria-hidden="true" focusable="false">
      <path d="M20,7 C12,9 9,16 11,24 C13,32 18,35 20,34 C22,35 27,32 29,24 C31,16 28,9 20,7 Z" fill="var(--gh-kraft)" stroke="var(--gh-clay-deep)" strokeWidth="1.6" />
      <path d="M20,8 L20,33" stroke="var(--gh-clay-deep)" strokeWidth="1.2" />
      <ellipse cx="16.5" cy="15" rx="2.4" ry="3.4" fill="#8a5a2c" />
      <ellipse cx="23.5" cy="21" rx="2.4" ry="3.4" fill="#8a5a2c" />
      <ellipse cx="16.5" cy="27" rx="2.4" ry="3.4" fill="#8a5a2c" />
    </svg>
  )
}

// ── the basket art (woven, behind the fruit) ────────────────────────────────

function BasketArt({ uid }: { uid: string }) {
  const weaveId = `gh-weave-${uid}`
  return (
    <svg viewBox="0 0 720 110" className="gh-basketart" aria-hidden="true" focusable="false">
      <defs>
        <pattern id={weaveId} width="16" height="12" patternUnits="userSpaceOnUse">
          <path d="M0 0 H16 M0 6 H16" stroke="var(--gh-clay)" strokeOpacity="0.5" strokeWidth="2" />
        </pattern>
      </defs>
      {/* the handle */}
      <path d="M150,44 C230,-12 490,-12 570,44" fill="none" stroke="var(--gh-clay-deep)" strokeWidth="7" strokeLinecap="round" />
      {/* the body */}
      <path d="M40,42 L680,42 L640,104 L80,104 Z" fill={`url(#${weaveId})`} stroke="var(--gh-clay-deep)" strokeWidth="3" />
      {/* the rim */}
      <rect x="32" y="32" width="656" height="16" rx="8" fill="var(--gh-clay)" stroke="var(--gh-clay-deep)" strokeWidth="2.5" />
    </svg>
  )
}

// ── section → fruit mapping, from the actual bundle data ────────────────────

interface FruitSpec {
  kind: 'apple' | 'berry' | 'pear' | 'pod'
  stamp: string
  assertBerry: boolean
}

function fruitFor(section: BundleSectionName, bundle: EvidenceBundle): FruitSpec {
  switch (section) {
    case 'mandate':
      return { kind: 'pod', stamp: 'identity: asserted', assertBerry: false }
    case 'diff':
      return { kind: 'apple', stamp: 'Observed (T1)', assertBerry: false }
    case 'commands': {
      const obs = bundle.commands.filter((c) => c.source === 'observed').length
      const ast = bundle.commands.filter((c) => c.source === 'asserted').length
      return { kind: 'pear', stamp: `${obs} observed (T2) · ${ast} asserted`, assertBerry: ast > 0 && obs === 0 }
    }
    case 'tests':
      return {
        kind: 'pear',
        stamp: `${bundle.observed_tests} observed · ${bundle.asserted_tests} asserted`,
        assertBerry: false,
      }
    case 'approvals':
      return {
        kind: 'berry',
        stamp: bundle.approvals.length > 0 ? 'Asserted — asserted, not proven' : 'no rows — empty stem',
        assertBerry: bundle.approvals.length > 0,
      }
    default:
      return { kind: 'apple', stamp: 'Observed (T1)', assertBerry: false }
  }
}

// ── crate contents per section ──────────────────────────────────────────────

function PressedLeaves({ diff }: { diff: string }) {
  const lines = diff.split('\n')
  return (
    <Scroll label="Pressed leaves — the git diff, scrollable">
      <pre className="gh-diff" style={{ marginBottom: 0 }}>
        {lines.map((line, i) => {
          const cls = line.startsWith('@@')
            ? 'hunk'
            : line.startsWith('+') && !line.startsWith('+++')
              ? 'add'
              : line.startsWith('-') && !line.startsWith('---')
                ? 'del'
                : 'meta'
          return (
            <span key={i} className={cls}>
              {line}
            </span>
          )
        })}
      </pre>
    </Scroll>
  )
}

function SeedsList({ run }: { run: Run }) {
  return (
    <ul className="gh-seeds">
      {run.workspace.files.map((f) => (
        <li key={f.path} className="gh-seed-row">
          <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true" focusable="false" style={{ flex: 'none' }}>
            <ellipse cx="10" cy="10" rx="5.5" ry="8" fill="#8a5a2c" transform="rotate(-18 10 10)" />
            <path d="M10,3 L10,17" stroke="var(--gh-kraft)" strokeWidth="1" />
          </svg>
          <span className="gh-seed-path">{f.path}</span>
          <Tag tone={f.status === 'created' ? 'green' : f.status === 'deleted' ? 'clay' : 'loam'}>{f.status}</Tag>
          <span className="gh-seed-add">+{fmtInt(f.additions)}</span>
          <span className="gh-seed-del">−{fmtInt(f.deletions)}</span>
          <DigestButton hash={f.sha256} label={`file ${f.path}`} />
          <span className="gh-tag">{fmtBytes(f.size_bytes)}</span>
        </li>
      ))}
    </ul>
  )
}

function CommandRows({ rows }: { rows: CommandRow[] }) {
  return (
    <ul className="gh-taste">
      {rows.map((c) => (
        <li key={c.command} className="gh-taste-row">
          <span className="gh-taste-name">$ {c.command}</span>
          {c.source === 'observed' ? <TierChip tier="T2" /> : <AssertChip />}
          <span className="gh-tag">exit {c.exit_code}</span>
          <span className="gh-tag">{c.state}</span>
          <DigestButton hash={c.evidence_sha256} label={`command evidence — ${c.command}`} />
          {c.note && <p className="gh-taste-note">{c.note}</p>}
        </li>
      ))}
    </ul>
  )
}

function TasteTests({ tests }: { tests: TestResult[] }) {
  return (
    <ul className="gh-taste">
      {tests.map((t) => (
        <li key={t.name} className="gh-taste-row">
          <span className="gh-taste-name">{t.name}</span>
          {t.source === 'observed' && t.tier != null ? <TierChip tier={t.tier} /> : <AssertChip />}
          <span className={`gh-statusword gh-statusword--${t.state === 'pass' ? 'green' : 'clay'}`}>
            {t.state === 'pass' ? 'pass' : 'fail'}
          </span>
          <span className="gh-tag">{fmtDur(t.duration_ms)}</span>
          {t.note && <p className="gh-taste-note">{t.note}</p>}
        </li>
      ))}
    </ul>
  )
}

function Crate({
  run,
  section,
}: {
  run: Run
  section: BundleSectionName
}) {
  const bundle = run.bundle
  if (!bundle) return null
  const sec = bundle.sections.find((s) => s.name === section)
  if (!sec) return null
  return (
    <div className="gh-crate">
      <div className="gh-crate-head">
        <h3 className="gh-h3">Crate — section “{section}”</h3>
        <DigestButton hash={sec.sha256} label={`bundle section ${section}`} />
        <span className="gh-tag">{fmtBytes(sec.bytes)}</span>
        <span className="gh-tag">{sec.rows} rows</span>
      </div>
      <p style={{ margin: '0 0 var(--gh-s3)' }}>{sec.summary}</p>

      {section === 'mandate' && (
        <ul className="gh-kv">
          <li>
            <span className="k">mandate</span>
            <span className="v v--mono">{run.mandate.id} · basis {run.mandate.basis}</span>
          </li>
          <li>
            <span className="k">requester (asserted)</span>
            <span className="v v--mono">
              {run.mandate.requester_asserted.kind} · {run.mandate.requester_asserted.id}
            </span>
          </li>
          <li>
            <span className="k">identity assurance</span>
            <span className="v v--mono">{run.mandate.identity_assurance} — never authenticated</span>
          </li>
          <li>
            <span className="k">policy profile</span>
            <span className="v v--mono">{run.mandate.policy.label}</span>
          </li>
          <li>
            <span className="k">profile digest</span>
            <span className="v">
              <DigestButton hash={run.mandate.policy.sha256} label="mandate policy sha256" />
            </span>
          </li>
        </ul>
      )}

      {section === 'diff' && (
        <>
          <h4 className="gh-h3">Pressed leaves — the diff</h4>
          <PressedLeaves diff={run.workspace.diff} />
          <h4 className="gh-h3" style={{ marginTop: 'var(--gh-s4)' }}>
            Seeds sown — changed files
          </h4>
          <SeedsList run={run} />
        </>
      )}

      {section === 'commands' && <CommandRows rows={bundle.commands} />}
      {section === 'tests' && <TasteTests tests={run.tests} />}

      {section === 'approvals' &&
        (bundle.approvals.length === 0 ? (
          <p className="gh-note">No approvals recorded — an honest empty stem, not a blank.</p>
        ) : (
          <ul className="gh-taste">
            {bundle.approvals.map((a) => (
              <li key={a.recorded_at} className="gh-taste-row">
                <span className="gh-taste-name">
                  {a.approver_asserted.kind} · {a.approver_asserted.id}
                </span>
                <span className={`gh-chip gh-chip--${a.decision === 'approved' ? 'allow' : 'deny'}`}>
                  {a.decision}
                </span>
                <span className="gh-tag">{fmtTime(a.recorded_at)}</span>
                <p className="gh-taste-note">{a.note}</p>
              </li>
            ))}
          </ul>
        ))}

      {section === 'evidence' && (
        <ul className="gh-kv">
          <li>
            <span className="k">bundle</span>
            <span className="v v--mono">{bundle.bundle_id} · {bundle.schema}</span>
          </li>
          <li>
            <span className="k">chain root</span>
            <span className="v">
              <DigestButton hash={bundle.chain_root} label="bundle chain root" />
            </span>
          </li>
          <li>
            <span className="k">created</span>
            <span className="v v--mono">{fmtTime(bundle.created_at)}</span>
          </li>
          <li>
            <span className="k">location</span>
            <span className="v v--mono">{bundle.location}</span>
          </li>
        </ul>
      )}
    </div>
  )
}

// ── the harvest certificate ─────────────────────────────────────────────────

function Certificate({ run }: { run: Run }) {
  const b = run.bundle
  if (!b) return null
  const v = b.verification
  const failCount = v.checks.filter((c) => !c.ok).length
  return (
    <div className="gh-cert">
      <div className="gh-cert-head">
        <span className={`gh-statusword gh-statusword--${v.state === 'VERIFIED' ? 'green' : 'clay'}`}>
          {v.state}
        </span>
        <span className="gh-tag">exit {v.exit_code}</span>
        <span className="gh-tag">{fmtTime(v.verified_at)}</span>
        <span className="gh-tag">{v.checks.length - failCount} of {v.checks.length} checks pass</span>
      </div>
      <ul className="gh-cert-checks">
        {v.checks.map((c) => (
          <li key={c.name} className="gh-cert-check">
            <span className="gh-cert-check-name">{c.name}</span>
            <span className={`gh-cert-word gh-cert-word--${c.ok ? 'ok' : 'fail'}`}>{c.ok ? 'pass' : 'fail'}</span>
            <p>{c.detail}</p>
          </li>
        ))}
      </ul>
      <div className="gh-cert-sign">
        <p style={{ margin: '0 0 var(--gh-s1)' }}>
          <span className="gh-stampword">self-asserted (no pin)</span> — {b.signature.algorithm} ·{' '}
          <span style={{ fontFamily: 'var(--gh-font-mono)', fontSize: 'var(--gh-t-12)' }}>{b.signature.key_id}</span> ·
          signed over {b.signature.signed_over}
        </p>
        <p style={{ margin: 0, fontSize: 'var(--gh-t-12)', color: 'var(--gh-loam-2)' }}>
          “{b.signature.key_trust}”
        </p>
      </div>
    </div>
  )
}

// ── one basket ──────────────────────────────────────────────────────────────

function Basket({
  run,
  gaps,
  defaultOpen,
}: {
  run: Run
  gaps?: { name: string; note: string }[]
  defaultOpen: BundleSectionName | null
}) {
  const [open, setOpen] = useState<BundleSectionName | null>(defaultOpen)
  const { announce } = useGh()
  const bundle = run.bundle
  if (!bundle) return null
  const stampTone = bundle.verification.state === 'VERIFIED' ? 'green' : 'clay'
  return (
    <section className="gh-panel" aria-label={`Harvest basket for ${run.id}`}>
      <div className="gh-panel-head">
        <h2 className="gh-h2">{run.label}</h2>
        <span className={`gh-statusword gh-statusword--${stampTone}`}>
          {bundle.verification.state}
        </span>
      </div>
      <ul className="gh-kv" style={{ marginBottom: 'var(--gh-s3)' }}>
        <li>
          <span className="k">basket tag</span>
          <span className="v v--mono">{bundle.bundle_id}</span>
        </li>
        <li>
          <span className="k">picked</span>
          <span className="v v--mono">{fmtTime(bundle.created_at)}</span>
        </li>
        <li>
          <span className="k">stored at</span>
          <span className="v v--mono">{bundle.location}</span>
        </li>
        <li>
          <span className="k">taste tests</span>
          <span className="v">
            {bundle.observed_tests} observed · {bundle.asserted_tests} asserted
          </span>
        </li>
      </ul>

      <div className="gh-basketwrap" style={{ padding: 0 }}>
        <ul className="gh-fruits">
          {bundle.sections.map((s) => {
            const fruit = fruitFor(s.name, bundle)
            const isOpen = open === s.name
            return (
              <li key={s.name}>
                <button
                  type="button"
                  className={`gh-fruit gh-fruit--${fruit.assertBerry ? 'assert' : 'obs'}${isOpen ? ' is-open' : ''}`}
                  aria-expanded={isOpen}
                  onClick={() => {
                    setOpen(isOpen ? null : s.name)
                    announce(isOpen ? `Closed the ${s.name} crate` : `Opened the ${s.name} crate — ${fruit.stamp}`)
                  }}
                >
                  <FruitArt kind={fruit.kind} />
                  <span className="gh-fruit-name">{s.name}</span>
                  <span className="gh-fruit-stamp">{fruit.stamp}</span>
                </button>
              </li>
            )
          })}
          {(gaps ?? []).map((g) => (
            <li key={g.name}>
              <div className="gh-fruit gh-fruit--missing" aria-label={`Missing from this basket: ${g.name} — ${g.note}`}>
                <FruitArt kind="gap" />
                <span className="gh-gap-name">{g.name}</span>
                <span className="gh-gap-note">{g.note}</span>
              </div>
            </li>
          ))}
        </ul>
        <BasketArt uid={run.id} />
      </div>

      {gaps && gaps.length > 0 && (
        <p className="gh-note">
          A missing item is named, never blanked. INCOMPLETE is a property of the evidence,
          not a verdict on the code.
        </p>
      )}

      {open && <Crate run={run} section={open} />}

      <h3 className="gh-h3" style={{ marginTop: 'var(--gh-s5)' }}>
        The harvest certificate
      </h3>
      <Certificate run={run} />

      <h3 className="gh-h3" style={{ marginTop: 'var(--gh-s5)' }}>
        The eleven-row harvest ledger
      </h3>
      <Scroll label="Eleven report rows — scrollable">
        <ul className="gh-report">
          {bundle.report.map((r) => (
            <li key={r.n}>
              <span className="n">{String(r.n).padStart(2, '0')}</span>
              <span className="label">{r.label}</span>
              <span className="value">
                {r.value} <span className="gh-chip gh-chip--obs">{r.provenance}</span>
              </span>
            </li>
          ))}
        </ul>
      </Scroll>
    </section>
  )
}

// ── the harvest area ────────────────────────────────────────────────────────

export function HarvestArea() {
  const primary = RUNS.find((r) => r.scenario === 'primary') as Run
  const incomplete = RUNS.find((r) => r.scenario === 'incomplete') as Run
  const bare = RUNS.filter((r) => !r.bundle)

  return (
    <div>
      <header style={{ marginBottom: 'var(--gh-s4)' }}>
        <p className="gh-kicker">Bed 03 · what the planting proved</p>
        <h1 className="gh-h1">The Harvest</h1>
        <p className="gh-lead">
          Evidence is the fruit, and every fruit is stamped with how it was captured. An
          apple is <b>Observed (T1)</b>; a berry is <b>Asserted</b> — asserted, not proven;
          a pear carries both. Open a fruit to unpack its crate: the diff as pressed leaves,
          files as seeds, tests as taste-tests, and the certificate signed{' '}
          <b>self-asserted (no pin)</b>.
        </p>
      </header>

      <div className="gh-trellis-grid">
        <Basket run={primary} defaultOpen="diff" />
        <Basket
          run={incomplete}
          defaultOpen={null}
          gaps={[
            { name: 'build/ subtree', note: 'unobserved' },
            { name: 'one test row', note: 'asserted' },
            { name: 'transcript', note: 'truncated' },
          ]}
        />
      </div>

      <section className="gh-panel" style={{ marginTop: 'var(--gh-s4)' }} aria-labelledby="gh-noharv-h">
        <div className="gh-panel-head">
          <h2 className="gh-h2" id="gh-noharv-h">
            No harvest this season
          </h2>
          <p className="gh-panel-sub">three plantings bear no attested fruit</p>
        </div>
        <ul className="gh-noharvest">
          {bare.map((r) => (
            <li key={r.id}>
              <b>{r.id}</b>
              {r.scenario === 'denied'
                ? 'Pruned at the gate before flowering — both proposals journaled, neither effect occurred. Nothing to attest.'
                : r.scenario === 'interrupted'
                  ? 'Transplanted after the crash — the workspace was rolled back by compensation. The changes live on the grafting bench, not in a bundle.'
                  : 'Bud unopened — the run is parked for a human. No bundle is built on an unknown outcome.'}
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}

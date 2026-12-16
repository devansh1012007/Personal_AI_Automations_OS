// ─────────────────────────────────────────────────────────────────────────────
// Concept 19 · Liquid States — Area 3: THE ASSAY (evidence)
//
// The bundle is a sample being assayed. It pours into section cuvettes, each
// stamped with its tier in words; the diff is an etched plate; files settle as
// sediment; tests carry observed/asserted markers; verification is the assay
// certificate — with the key's honesty written on it. The incomplete sample
// pours visibly short, and every gap is named.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { BundleSection, Run } from '../../data/types'
import { RUNS } from '../../data/scenario'
import {
  AreaHead,
  DigestButton,
  Fact,
  Kicker,
  Scroll,
  SectionTitle,
  TierChip,
  fmtBytes,
  fmtDur,
  fmtInt,
  fmtTime,
  materialStateOf,
  useLq,
} from './ui'

const INCOMPLETE_GAPS = [
  'build/ subtree — unobserved',
  'one test row — asserted',
  'transcript — truncated',
]

/** Tier stamps, in words, derived from what each section actually records. */
const SECTION_TIER: Record<string, 'T1' | 'T2' | 'asserted'> = {
  mandate: 'asserted',
  diff: 'T1',
  commands: 'T2',
  tests: 'T2',
  approvals: 'asserted',
  evidence: 'T1',
}

// ── Section cuvette ─────────────────────────────────────────────────────────

function Cuvette({
  section,
  fillPct,
  short,
  open,
  onInspect,
}: {
  section: BundleSection
  fillPct: number
  short: boolean
  open: boolean
  onInspect: (s: BundleSection) => void
}) {
  const stamp = SECTION_TIER[section.name] ?? 'asserted'
  return (
    <li className="lq-cuvette-item">
      <button
        type="button"
        className={`lq-cuvette${open ? ' is-open' : ''}${short ? ' is-short' : ''}`}
        aria-pressed={open}
        aria-label={`Inspect ${section.name} section — ${fmtInt(section.rows)} rows, ${fmtBytes(section.bytes)}`}
        onClick={() => onInspect(section)}
      >
        <span className="lq-cuvette-vessel" aria-hidden="true">
          <span className="lq-cuvette-fill" style={{ height: `${fillPct}%` }} />
          <span className="lq-cuvette-tick" />
        </span>
        <span className="lq-cuvette-name lq-mono">{section.name}</span>
        <span className="lq-cuvette-rows lq-mono">{fmtInt(section.rows)} rows</span>
        <span className="lq-cuvette-bytes lq-mono">{fmtBytes(section.bytes)}</span>
        <TierChip tier={stamp} />
      </button>
    </li>
  )
}

// ── Diff line tinting — never color alone: + / − prefixes carry the meaning ──

function DiffPlate({ run }: { run: Run }) {
  const lines = run.workspace.diff.split('\n')
  if (lines.length <= 1 && lines[0] === '') {
    return <p className="lq-diff-empty">No diff was recorded for this lineage — no mutation happened.</p>
  }
  return (
    <Scroll label="Git diff — etched plate" className="lq-diffscroll">
      <pre className="lq-diff lq-mono">
        {lines.map((ln, i) => {
          let cls = 'lq-diff-l'
          if (ln.startsWith('+++') || ln.startsWith('---')) cls += ' lq-diff-head'
          else if (ln.startsWith('+')) cls += ' lq-diff-add'
          else if (ln.startsWith('-')) cls += ' lq-diff-del'
          else if (ln.startsWith('@@')) cls += ' lq-diff-hunk'
          return (
            <span key={i} className={cls}>
              {ln || ' '}
            </span>
          )
        })}
      </pre>
    </Scroll>
  )
}

// ── The chapter ──────────────────────────────────────────────────────────────

export function AssayChapter() {
  const { selectedRunId, announce, openRun } = useLq()
  const run = RUNS.find((r) => r.id === selectedRunId) ?? RUNS[0]
  const [inspect, setInspect] = useState<string | null>(null)
  const bundle = run.bundle
  const m = materialStateOf(run)

  const maxRows = bundle != null ? Math.max(...bundle.sections.map((s) => s.rows)) : 1
  const inspected =
    bundle != null && inspect != null ? bundle.sections.find((s) => s.name === inspect) : undefined

  const inspectSection = (s: BundleSection) => {
    if (inspect === s.name) {
      setInspect(null)
      announce(`${s.name} cuvette closed`)
    } else {
      setInspect(s.name)
      announce(`${s.name} section — ${fmtInt(s.rows)} rows, ${fmtBytes(s.bytes)}, sha256 ${s.sha256.slice(0, 8)}`)
    }
  }

  return (
    <div className="lq-area">
      <AreaHead
        num="03"
        title="THE ASSAY"
        lead={
          <>
            Evidence is a sample, and samples get assayed. The bundle pours into section cuvettes —
            each stamped with its tier in words — the diff is etched, files settle as sediment, and
            verification returns a certificate. An incomplete sample pours short, and its gaps are
            named, never blanked.
          </>
        }
        stateWord={`sample ${run.id} · ${bundle != null ? bundle.verification.state : 'no bundle to assay'}`}
      />

      {/* run selector chips */}
      <div className="lq-plate lq-runselect" role="group" aria-label="Select a run to assay">
        <Kicker>Samples</Kicker>
        <ul className="lq-runlist">
          {RUNS.map((r) => {
            const on = r.id === run.id
            return (
              <li key={r.id}>
                <button
                  type="button"
                  className={`lq-chip${on ? ' is-on' : ''}`}
                  aria-pressed={on}
                  onClick={() => {
                    openRun(r.id)
                    setInspect(null)
                  }}
                >
                  <span className={`lq-chipdot lq-chipdot--${r.scenario}`} aria-hidden="true" />
                  <span className="lq-mono">{r.id}</span>
                  <span className="lq-chipsub">{r.bundle != null ? 'bundle' : 'no bundle'}</span>
                </button>
              </li>
            )
          })}
        </ul>
      </div>

      {bundle == null ? (
        /* ── the honest empty bench ─────────────────────────────────────── */
        <section className="lq-plate lq-nobundle" aria-labelledby="lq-nb-t">
          <SectionTitle id="lq-nb-t" num="3.1" title="No bundle on the bench" />
          <p className="lq-nobundle-state">{m.material} — this lineage never reached attestation.</p>
          <p className="lq-lens-prose">{run.summary}</p>
          <div className="lq-nobundle-facts">
            <Fact k="ledger events" mono>
              {run.events.length}
            </Fact>
            <Fact k="tool calls" mono>
              {run.toolCalls.length}
            </Fact>
            <Fact k="verification" mono>
              none — nothing to verify
            </Fact>
          </div>
          <p className="lq-lens-caveat">{run.caveat}</p>
          <p className="lq-sec-note">
            A bundle is only built when a lineage reaches attestation. Proposals that were denied
            before execution, lineages rolled back by compensation, and runs parked for a human
            produce no bundle — and the assay says so instead of pouring an empty one.
          </p>
        </section>
      ) : (
        <>
          {/* ── 3.1 cuvette bench ────────────────────────────────────────── */}
          <section className="lq-plate" aria-labelledby="lq-cuv-t">
            <SectionTitle
              id="lq-cuv-t"
              num="3.1"
              title="Section cuvettes"
              right={
                <span className="lq-mono lq-dim">
                  {bundle.bundle_id} · {bundle.schema}
                </span>
              }
            />
            <p className="lq-sec-note">
              The bundle pours into one cuvette per section; fill height is the row count. Select a
              cuvette to read its digest. Tier stamps are words, never colors alone.
            </p>
            <ul className="lq-cuvettes">
              {bundle.sections.map((s) => (
                <Cuvette
                  key={s.name}
                  section={s}
                  fillPct={Math.max(9, Math.round((s.rows / maxRows) * 100))}
                  short={run.scenario === 'incomplete'}
                  open={inspect === s.name}
                  onInspect={inspectSection}
                />
              ))}
            </ul>

            {run.scenario === 'incomplete' && (
              <div className="lq-assay-gaps">
                <p className="lq-storyhead lq-copper-text">SHORT POUR — named gaps</p>
                <ul className="lq-poolplate-gaps">
                  {INCOMPLETE_GAPS.map((g) => (
                    <li key={g}>{g}</li>
                  ))}
                </ul>
                <p className="lq-sec-note">
                  A missing item is named, never blanked. INCOMPLETE is a property of the evidence,
                  not a verdict on the code.
                </p>
              </div>
            )}

            {inspected != null && (
              <div className="lq-cuvette-detail">
                <Kicker>Cuvette inspection · {inspected.name}</Kicker>
                <Fact k="sha256">
                  <DigestButton hash={inspected.sha256} label={`section ${inspected.name} sha256`} />
                </Fact>
                <Fact k="bytes" mono>
                  {fmtBytes(inspected.bytes)}
                </Fact>
                <Fact k="rows" mono>
                  {fmtInt(inspected.rows)}
                </Fact>
                <p className="lq-lens-prose">{inspected.summary}</p>
              </div>
            )}
          </section>

          <div className="lq-assaygrid">
            {/* ── 3.2 the diff, etched ─────────────────────────────────── */}
            <section className="lq-plate" aria-labelledby="lq-diff-t">
              <SectionTitle
                id="lq-diff-t"
                num="3.2"
                title="The diff, etched"
                right={
                  <span className="lq-mono lq-dim">
                    {run.workspace.files.length} files · head {run.workspace.git.head_after.slice(0, 7)} ·{' '}
                    {run.workspace.git.dirty ? 'worktree dirty' : 'clean'}
                  </span>
                }
              />
              <DiffPlate run={run} />
              <p className="lq-diff-legend">
                <span className="lq-diff-key lq-diff-key--add">+ additions</span>
                <span className="lq-diff-key lq-diff-key--del">− deletions</span>
                <span className="lq-diff-key">@@ hunk headers</span>
              </p>
            </section>

            {/* ── 3.3 files as sediment ────────────────────────────────── */}
            <section className="lq-plate" aria-labelledby="lq-files-t">
              <SectionTitle id="lq-files-t" num="3.3" title="Files, as sediment" />
              <ul className="lq-sediment">
                {run.workspace.files.map((f) => (
                  <li key={f.path} className="lq-sed-row">
                    <span className={`lq-sed-status lq-sed-status--${f.status}`}>{f.status}</span>
                    <div className="lq-sed-main">
                      <p className="lq-sed-path lq-mono">{f.path}</p>
                      <p className="lq-sed-meta lq-mono">
                        +{fmtInt(f.additions)} / −{fmtInt(f.deletions)} · {fmtBytes(f.size_bytes)} ·{' '}
                        <DigestButton hash={f.sha256} label={`file ${f.path} sha256`} />
                      </p>
                    </div>
                  </li>
                ))}
                {run.workspace.files.length === 0 && (
                  <li className="lq-sed-row">
                    <span className="lq-sed-status">none</span>
                    <div className="lq-sed-main">
                      <p className="lq-sed-path">No files settled — no mutation was allowed.</p>
                    </div>
                  </li>
                )}
              </ul>
              {run.workspace.git.status_short !== '' && (
                <Scroll label="git status short" className="lq-gitstatus">
                  <pre className="lq-mono">{run.workspace.git.status_short}</pre>
                </Scroll>
              )}
            </section>
          </div>

          {/* ── 3.4 tests, with observed/asserted markers ─────────────────── */}
          <section className="lq-plate" aria-labelledby="lq-tests-t">
            <SectionTitle
              id="lq-tests-t"
              num="3.4"
              title="Tests"
              right={
                <span className="lq-mono lq-dim">
                  {fmtInt(bundle.observed_tests)} observed · {fmtInt(bundle.asserted_tests)} asserted
                </span>
              }
            />
            <Scroll label="Test results with observed or asserted markers">
              <table className="lq-table">
                <thead>
                  <tr>
                    <th scope="col">Test</th>
                    <th scope="col">State</th>
                    <th scope="col">Marker</th>
                    <th scope="col" className="lq-num">Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {run.tests.map((t) => (
                    <tr key={t.name}>
                      <td className="lq-td-strong lq-mono">
                        {t.name}
                        {t.note != null && <span className="lq-td-note">{t.note}</span>}
                      </td>
                      <td>
                        <span className={`lq-teststate lq-teststate--${t.state}`}>{t.state}</span>
                      </td>
                      <td>
                        {t.source === 'observed' ? (
                          <TierChip tier={t.tier ?? 'none'} />
                        ) : (
                          <TierChip tier="asserted" />
                        )}
                      </td>
                      <td className="lq-num lq-mono">{fmtDur(t.duration_ms)}</td>
                    </tr>
                  ))}
                  {run.tests.length === 0 && (
                    <tr>
                      <td colSpan={4} className="lq-td-dim">
                        No test rows were recorded for this lineage.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </Scroll>
            <p className="lq-sec-note">
              Observed rows were witnessed by the runtime; asserted rows were typed in by an
              operator and are recorded, not proven. Wherever tests appear, the split is visible.
            </p>
          </section>

          {/* ── 3.5 the assay certificate ────────────────────────────────── */}
          <section className="lq-plate lq-certificate" aria-labelledby="lq-cert-t">
            <SectionTitle
              id="lq-cert-t"
              num="3.5"
              title="Assay certificate"
              right={
                <span className={`lq-cert-state${bundle.verification.state === 'VERIFIED' ? '' : ' lq-copper-text'}`}>
                  {bundle.verification.state} · exit {bundle.verification.exit_code}
                </span>
              }
            />
            <p className="lq-cert-when lq-mono">verified at {fmtTime(bundle.verification.verified_at)}</p>
            <ul className="lq-checks">
              {bundle.verification.checks.map((c) => (
                <li key={c.name} className={`lq-check${c.ok ? '' : ' is-failed'}`}>
                  <span className="lq-check-name lq-mono">{c.name}</span>
                  <span className={`lq-check-ok${c.ok ? '' : ' lq-copper-text'}`}>{c.ok ? 'ok' : 'FAILED'}</span>
                  <span className="lq-check-detail">{c.detail}</span>
                </li>
              ))}
            </ul>
            <div className="lq-cert-sig">
              <Kicker>Signature</Kicker>
              <p className="lq-cert-alg">
                Ed25519 — self-asserted (no pin) · <span className="lq-mono">{bundle.signature.key_id}</span>
              </p>
              <p className="lq-cert-trust">{bundle.signature.key_trust}</p>
              <p className="lq-cert-signed lq-mono">signed over: {bundle.signature.signed_over}</p>
              <Fact k="chain root">
                <DigestButton hash={bundle.chain_root} label="bundle chain root" />
              </Fact>
              <Fact k="location" mono>
                {bundle.location}
              </Fact>
            </div>
            <p className="lq-sec-note">
              A signature is not an identity: the Ed25519 proof shows the bundle was not altered
              after signing. Whether the key is trusted is a separate fact — without a pin, it reads
              self-asserted, never trusted.
            </p>
          </section>
        </>
      )}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Chapter 03 · Evidence — the attested bundle, typeset
// Changed files · unified diff · tests (observed vs asserted) · sections ·
// verification checks · signature line · the eleven report items.
// ─────────────────────────────────────────────────────────────────────────────

import { Fragment, useMemo } from 'react'
import { RUNS, getRun, primaryRun } from '../../data/scenario'
import {
  Bar,
  ChapterHead,
  HashButton,
  Scroll,
  SectionTitle,
  Sparkline,
  Token,
  fmtBytes,
  fmtDur,
  fmtInt,
  fmtTime,
  useSw,
} from './ui'

// ── Diff renderer — ink/red annotation gutter ───────────────────────────────

type DiffKind = 'meta' | 'hunk' | 'add' | 'del' | 'ctx'

function classifyDiffLine(ln: string): DiffKind {
  if (ln.startsWith('diff --git') || ln.startsWith('index ') || ln.startsWith('--- ') || ln.startsWith('+++ ')) {
    return 'meta'
  }
  if (ln.startsWith('@@')) return 'hunk'
  if (ln.startsWith('+')) return 'add'
  if (ln.startsWith('-')) return 'del'
  return 'ctx'
}

function DiffBlock({ diff, label }: { diff: string; label: string }) {
  const lines = diff.split('\n')
  const adds = lines.filter((l) => l.startsWith('+') && !l.startsWith('+++')).length
  const dels = lines.filter((l) => l.startsWith('-') && !l.startsWith('---')).length
  return (
    <div>
      <p className="sw-sec-note" style={{ marginBottom: 12 }}>
        {adds} additions · {dels} deletions — additions underlined, deletions struck
        in red, context dimmed.
      </p>
      <Scroll label={`Unified diff — ${label}`}>
        <pre className="sw-diff">
          {lines.map((ln, i) => {
            const kind = classifyDiffLine(ln)
            const mark = kind === 'add' ? '+' : kind === 'del' ? '−' : ''
            return (
              <span key={i} className={`sw-dl sw-dl--${kind}`}>
                <span className="sw-dl-gutter" aria-hidden="true">
                  {mark || '\u00A0'}
                </span>
                <span className="sw-dl-text">{ln === '' ? '\u00A0' : ln}</span>
              </span>
            )
          })}
        </pre>
      </Scroll>
    </div>
  )
}

// ── Chapter ─────────────────────────────────────────────────────────────────

export function EvidenceChapter({ runId }: { runId: string }) {
  const { openRun } = useSw()
  const run = getRun(runId) ?? primaryRun
  const bundle = run.bundle

  const sparkValues = useMemo(
    () => (bundle ? run.tests.filter((t) => !t.name.startsWith('…')).map((t) => t.duration_ms) : []),
    [bundle, run.tests],
  )
  const maxTestDur = Math.max(1, ...run.tests.map((t) => t.duration_ms))

  if (!bundle) {
    return (
      <div>
        <ChapterHead
          num="03"
          kicker="The attested bundle"
          title="Evidence"
          lead={
            <>
              The evidence chapter typesets the attested bundle: sections, digests,
              diffs, tests with their source, and the verifier’s seven checks.
            </>
          }
          keyFact={`No attested bundle for ${run.id} — Not applicable`}
        />
        <div className="sw-controls">
          <label className="sw-selectwrap">
            Run dossier
            <select
              className="sw-select"
              value={run.id}
              onChange={(e) => openRun(e.target.value)}
            >
              {RUNS.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.id} — {r.label}
                  {r.bundle ? '' : ' · no bundle'}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="sw-empty">
          <p>
            Not applicable — this run produced no attested bundle, and the chapter
            will not invent one.
          </p>
          <p className="sw-empty-dim">
            {run.id} ended {run.status} ({run.phases[run.phases.length - 1]?.phase ?? '—'}).
           {' '}{run.summary}
          </p>
          <p className="sw-empty-dim">{run.caveat}</p>
          <p className="sw-empty-dim">
            Runs with bundles:{' '}
            {RUNS.filter((r) => r.bundle).map((r) => (
              <Fragment key={r.id}>
                <button
                  type="button"
                  className="sw-linkish"
                  onClick={() => openRun(r.id, 'evidence')}
                >
                  {r.id}
                </button>{' '}
              </Fragment>
            ))}
          </p>
        </div>
      </div>
    )
  }

  const checks = bundle.verification.checks
  const failed = checks.filter((c) => !c.ok).length

  return (
    <div>
      <ChapterHead
        num="03"
        kicker="The attested bundle"
        title="Evidence"
        lead={
          <>
            Bundle {bundle.bundle_id} — {bundle.schema}, {bundle.sections.length}{' '}
            sections, signed over chain_root, graded by the offline verifier.
            Observed and asserted rows stay visibly separate; nothing here upgrades
            an assertion into an observation.
          </>
        }
        keyFact={bundle.verification.state}
      />

      <div className="sw-controls">
        <label className="sw-selectwrap">
          Run dossier
          <select
            className="sw-select"
            value={run.id}
            onChange={(e) => openRun(e.target.value)}
          >
            {RUNS.map((r) => (
              <option key={r.id} value={r.id}>
                {r.id} — {r.label}
                {r.bundle ? '' : ' · no bundle'}
              </option>
            ))}
          </select>
        </label>
        <p className="sw-count">
          {bundle.observed_tests} observed · {bundle.asserted_tests} asserted tests
        </p>
      </div>

      <div className="sw-grid">
        {/* ── 3.1 Bundle facts ──────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec sw-sec--ink">
          <SectionTitle num="3.1" title="Bundle facts" right={<span>local-first artifact</span>} />
          <dl className="sw-facts">
            <div className="sw-fact">
              <dt>Bundle</dt>
              <dd>{bundle.bundle_id}</dd>
            </div>
            <div className="sw-fact">
              <dt>Schema</dt>
              <dd>{bundle.schema}</dd>
            </div>
            <div className="sw-fact">
              <dt>Created</dt>
              <dd>{fmtTime(bundle.created_at)}</dd>
            </div>
            <div className="sw-fact">
              <dt>Chain root</dt>
              <dd>
                <HashButton
                  hash={bundle.chain_root}
                  label={`chain_root — ${bundle.bundle_id}`}
                  inline
                />
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Location</dt>
              <dd>{bundle.location}</dd>
            </div>
            <div className="sw-fact">
              <dt>Verification</dt>
              <dd>
                <Token tone={bundle.verification.state === 'VERIFIED' ? 'ink' : 'red'}>
                  {bundle.verification.state}
                </Token>
                <span className="sw-cellsub">
                  exit {bundle.verification.exit_code} · {fmtTime(bundle.verification.verified_at)}
                </span>
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Tests</dt>
              <dd>
                {bundle.observed_tests} observed · {bundle.asserted_tests} asserted
              </dd>
            </div>
            <div className="sw-fact">
              <dt>Git head</dt>
              <dd>
                <HashButton
                  hash={run.workspace.git.head_after}
                  label={`git head — ${run.id}`}
                  inline
                />
                <span className="sw-cellsub">
                  before = after · {run.workspace.git.commits} commits · worktree{' '}
                  {run.workspace.git.dirty ? 'dirty' : 'clean'}
                </span>
              </dd>
            </div>
          </dl>
        </section>

        {/* ── 3.2 Changed files ─────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="3.2"
            title="Changed files"
            right={<span>{run.workspace.files.length} paths · T1 observed</span>}
          />
          <Scroll label={`Changed files — ${run.id}`}>
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Path</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="sw-num">+ Adds</th>
                  <th scope="col" className="sw-num">− Dels</th>
                  <th scope="col">sha256</th>
                  <th scope="col" className="sw-num">Size</th>
                </tr>
              </thead>
              <tbody>
                {run.workspace.files.map((f) => (
                  <tr key={f.path}>
                    <td className="sw-cmd sw-td-strong">{f.path}</td>
                    <td>
                      <Token tone="dim">{f.status}</Token>
                    </td>
                    <td className="sw-num">{f.additions}</td>
                    <td className="sw-num">{f.deletions}</td>
                    <td>
                      <HashButton
                        hash={f.sha256}
                        label={`sha256 — ${f.path} — ${run.id}`}
                      />
                    </td>
                    <td className="sw-num">{fmtBytes(f.size_bytes)}</td>
                  </tr>
                ))}
                {run.workspace.files.length === 0 && (
                  <tr>
                    <td colSpan={6} className="sw-td-dim">
                      No file changes — the lineage was blocked before any mutation.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            Discovered by the observe sweep from outside the harness — the flight
            record never infers a tool call from a file change.
          </p>
        </section>

        {/* ── 3.3 Unified diff ──────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle num="3.3" title="Unified diff" right={<span>typeset</span>} />
          {run.workspace.diff ? (
            <DiffBlock diff={run.workspace.diff} label={`${run.id} diff`} />
          ) : (
            <p className="sw-td-dim">No diff recorded.</p>
          )}
        </section>

        {/* ── 3.4 Tests ─────────────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="3.4"
            title="Tests"
            right={<span>{run.tests.length} rows · observed vs asserted</span>}
          />
          {sparkValues.length > 1 && (
            <Sparkline
              values={sparkValues}
              label={`Test durations — ${run.id}`}
            />
          )}
          <Scroll label={`Tests — ${run.id}`}>
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Test</th>
                  <th scope="col">State</th>
                  <th scope="col" className="sw-num">Duration</th>
                  <th scope="col">Source</th>
                  <th scope="col">Note</th>
                </tr>
              </thead>
              <tbody>
                {run.tests.map((t, i) => {
                  const agg = t.name.startsWith('…')
                  return (
                    <tr key={`${t.name}-${i}`}>
                      <td className={`sw-cmd ${agg ? 'sw-cellmain--agg' : 'sw-td-strong'}`}>
                        {t.name}
                      </td>
                      <td className={t.state === 'fail' ? 'sw-td-strong' : ''}>
                        {t.state === 'fail' ? 'fail' : 'pass'}
                        {t.state === 'fail' && (
                          <span className="sw-cellsub">did not finish ≠ wrong output</span>
                        )}
                      </td>
                      <td className="sw-num">
                        {fmtDur(t.duration_ms)}
                        {!agg && <Bar value={t.duration_ms} max={maxTestDur} />}
                      </td>
                      <td>
                        {agg ? (
                          <span className="sw-td-dim">observed · aggregate row</span>
                        ) : (
                          <>
                            <span
                              className={
                                t.source === 'asserted' ? 'sw-td-strong' : 'sw-td-dim'
                              }
                            >
                              {t.source}
                            </span>
                            {t.tier ? (
                              <span className="sw-cellsub">
                                tier {t.tier} · {t.tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
                              </span>
                            ) : (
                              <span className="sw-cellsub">no tier claim</span>
                            )}
                          </>
                        )}
                      </td>
                      <td className="sw-td-dim">
                        {t.source === 'asserted' ? t.note ?? 'Asserted — not witnessed.' : t.note ?? '—'}
                      </td>
                    </tr>
                  )
                })}
                {run.tests.length === 0 && (
                  <tr>
                    <td colSpan={5} className="sw-td-dim">
                      No test rows recorded for this lineage.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            Every <strong>asserted</strong> row carries its note: an assertion is
            recorded, never proven. The aggregate row is excluded from the duration
            chart.
          </p>
        </section>

        {/* ── 3.5 Bundle sections ───────────────────────────────────────── */}
        <section className="sw-col-6 sw-sec">
          <SectionTitle
            num="3.5"
            title="Bundle sections"
            right={<span>{bundle.sections.length} sections</span>}
          />
          <Scroll label="Bundle sections">
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Section</th>
                  <th scope="col">sha256</th>
                  <th scope="col" className="sw-num">Bytes</th>
                  <th scope="col" className="sw-num">Rows</th>
                </tr>
              </thead>
              <tbody>
                {bundle.sections.map((s) => (
                  <tr key={s.name}>
                    <td className="sw-td-strong">
                      {s.name}
                      <span className="sw-cellsub">{s.summary}</span>
                    </td>
                    <td>
                      <HashButton
                        hash={s.sha256}
                        label={`section sha256 — ${s.name} — ${bundle.bundle_id}`}
                      />
                    </td>
                    <td className="sw-num">{fmtInt(s.bytes)}</td>
                    <td className="sw-num">{s.rows}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        </section>

        {/* ── 3.6 Verification checks ───────────────────────────────────── */}
        <section className="sw-col-6 sw-sec">
          <SectionTitle
            num="3.6"
            title="Verification checks"
            right={
              <span>
                {checks.length - failed} ok · {failed} fail
              </span>
            }
          />
          <Scroll label="Verification checks">
            <table className="sw-table">
              <thead>
                <tr>
                  <th scope="col">Check</th>
                  <th scope="col">Result</th>
                  <th scope="col">Detail</th>
                </tr>
              </thead>
              <tbody>
                {checks.map((c) => (
                  <tr key={c.name}>
                    <td className="sw-td-strong">{c.name}</td>
                    <td>
                      <Token tone={c.ok ? 'ink' : 'red'}>{c.ok ? 'ok' : 'fail'}</Token>
                    </td>
                    <td className="sw-td-dim">{c.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
          <p className="sw-sec-note">
            Run offline by the verifier extension — verification states are outputs,
            never bundle fields.
          </p>
        </section>

        {/* ── 3.7 Signature line ────────────────────────────────────────── */}
        <section className="sw-col-12 sw-sec sw-signature">
          <SectionTitle num="3.7" title="Signature" right={<span>integrity, not identity</span>} />
          <p className="sw-signature-line">
            {bundle.signature.algorithm} · {bundle.signature.key_id} ·{' '}
            <span className="sw-red">self-asserted (no pin)</span>
          </p>
          <p className="sw-signature-sub">
            {bundle.signature.key_trust} Signed over {bundle.signature.signed_over} — a
            signature is not an identity: without a pin, the UI says self-asserted,
            never trusted.
          </p>
        </section>

        {/* ── 3.8 The eleven report items ───────────────────────────────── */}
        <section className="sw-col-12 sw-sec">
          <SectionTitle
            num="3.8"
            title="Report — the eleven items"
            right={<span>§6.2 · signed</span>}
          />
          <ol className="sw-ol">
            {bundle.report.map((item) => (
              <li key={item.n}>
                <div>
                  <span className="sw-ol-label">{item.label}</span>
                  <span className="sw-ol-value">
                    {item.present ? (
                      item.value
                    ) : (
                      <>
                        Missing — {item.absence_reason ?? 'not recorded'}
                      </>
                    )}
                  </span>
                </div>
                <span className="sw-ol-side">{item.provenance}</span>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </div>
  )
}

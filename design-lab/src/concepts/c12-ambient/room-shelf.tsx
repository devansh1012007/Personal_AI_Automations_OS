// ─────────────────────────────────────────────────────────────────────────────
// Concept 12 · Ambient Agent — THE SHELF (evidence)
//
// Evidence bundles are physical objects. The primary run's bundle is a book
// you pick up — it lifts with a soft shadow and opens into a reading overlay.
// The incomplete bundle shows its missing pages by name. Runs without bundles
// get honest empty slots, never a blank.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { ReactNode } from 'react'
import { RUNS } from '../../data/scenario'
import type { BundleSection, EvidenceBundle, Run } from '../../data/types'
import {
  Fields,
  Field,
  HashBtn,
  RoomHead,
  Scroll,
  SourceMark,
  TierChip,
  fmtBytes,
  fmtDur,
  fmtStamp,
  statusWord,
  useTopDialog,
} from './ui'

// ── Book sizing: thickness honest to the bundle's byte weight ───────────────

function bundleBytes(b: EvidenceBundle): number {
  return b.sections.reduce((n, s) => n + s.bytes, 0)
}

function bookThickness(b: EvidenceBundle): number {
  // 30px floor, then honest proportion against the largest bundle in the room
  const max = Math.max(...RUNS.filter((r) => r.bundle).map((r) => bundleBytes(r.bundle!)))
  return Math.round(34 + (bundleBytes(b) / max) * 58)
}

/** The named gaps of the incomplete bundle — a missing page is named, never blanked. */
function namedGaps(): string[] {
  return [
    'build/ subtree manifest — unobserved (permission denied during the walk)',
    'build verification — test row missing',
    'test transcript — truncated at 4 KiB',
  ]
}

// ── A book on the shelf ─────────────────────────────────────────────────────

function Book({
  run,
  lifted,
  onOpen,
}: {
  run: Run
  lifted: boolean
  onOpen: () => void
}) {
  const b = run.bundle!
  const incomplete = b.verification.state === 'INCOMPLETE'
  const state = incomplete ? 'incomplete' : 'verified'
  const gaps = incomplete ? namedGaps() : []

  return (
    <div className="am-bookwrap">
      <button
        type="button"
        className={`am-book${incomplete ? ' am-book--gapped' : ''}${lifted ? ' is-lifted' : ''}`}
        style={{ width: bookThickness(b) }}
        onClick={onOpen}
        aria-haspopup="dialog"
        aria-label={`Pick up bundle ${b.bundle_id} — ${run.label}, ${state}`}
      >
        <span className="am-book-pages" aria-hidden="true">
          {gaps.map((g, i) => (
            <span key={i} className="am-book-notch" style={{ top: `${18 + i * 26}%` }} />
          ))}
        </span>
        <span className="am-book-spine">
          <span className="am-mono am-book-bid">{b.bundle_id}</span>
          <span className={`am-book-state${incomplete ? ' am-book-state--incomplete' : ''}`}>
            {state}
          </span>
          <span className="am-book-run">{run.label}</span>
        </span>
      </button>
      <p className="am-book-caption">
        <span className="am-mono">{run.id}</span> · {run.label} · {fmtBytes(bundleBytes(b))} ·{' '}
        {b.sections.length} sections
        {incomplete && (
          <>
            <br />
            <span className="am-book-gaps">missing pages: {gaps.map((g) => g.split(' — ')[0]).join(' · ')}</span>
          </>
        )}
      </p>
    </div>
  )
}

// ── An honest empty slot ────────────────────────────────────────────────────

function slotReason(run: Run): string {
  if (run.status === 'blocked') {
    return 'not applicable — the lineage was blocked before any mutation; there is nothing to attest'
  }
  if (run.status === 'recovered') {
    return 'not applicable — rolled back by compensation; the workspace was restored, not proven'
  }
  return 'no bundle yet — outcome UNKNOWN_OUTCOME; attestation waits for your decision'
}

function Slot({ run }: { run: Run }) {
  return (
    <div className="am-bookwrap am-slotwrap">
      <div className="am-slot" aria-label={`Empty slot — ${run.id}`}>
        <span className="am-slot-word">no bundle</span>
      </div>
      <p className="am-book-caption">
        <span className="am-mono">{run.id}</span> · {statusWord(run)}
        <br />
        <span className="am-book-gaps">{slotReason(run)}</span>
      </p>
    </div>
  )
}

// ── The reading overlay — an opened book ────────────────────────────────────

function ReadingSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="am-readsec">
      <h3 className="am-readsec-title">{title}</h3>
      {children}
    </section>
  )
}

function BundleReading({ run, onClose }: { run: Run; onClose: () => void }) {
  const b = run.bundle!
  const dlgRef = useTopDialog(onClose)
  const titleId = 'am-read-title'
  const v = b.verification
  const incomplete = v.state === 'INCOMPLETE'

  return (
    <div className="am-veil" role="presentation">
      <div
        ref={dlgRef}
        className="am-read"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <header className="am-read-head">
          <span className="am-read-spine am-mono" aria-hidden="true">
            {b.bundle_id}
          </span>
          <div className="am-read-headtxt">
            <p className="am-kicker">
              evidence bundle · <span className="am-mono">{run.id}</span> · {run.label}
            </p>
            <h2 id={titleId} className="am-read-title">
              {b.bundle_id} — {v.state}
            </h2>
            <p className="am-read-sub">
              built {fmtStamp(b.created_at)} · schema {b.schema} · chain root{' '}
              <HashBtn hash={b.chain_root} label="chain_root" /> · verifier exit {v.exit_code} at{' '}
              {v.verified_at.slice(11, 19)} UTC
            </p>
          </div>
          <button type="button" className="am-read-close" onClick={onClose}>
            close · esc
          </button>
        </header>

        <div className="am-read-body">
          {incomplete && (
            <div className="am-read-gaps">
              <h3 className="am-readsec-title">missing pages — named, never blanked</h3>
              <ul>
                {namedGaps().map((g) => (
                  <li key={g}>{g}</li>
                ))}
              </ul>
              <p>
                The run committed; the proof is not complete. INCOMPLETE is a
                property of the evidence, not a verdict on the code.
              </p>
            </div>
          )}

          <ReadingSection title="verification — the offline verifier's seven checks">
            <ul className="am-checks">
              {v.checks.map((c) => (
                <li key={c.name} className={c.ok ? 'am-check' : 'am-check am-check--fail'}>
                  <span className="am-check-word">{c.ok ? 'ok' : 'failed'}</span>
                  <span className="am-mono am-check-name">{c.name}</span>
                  <span className="am-check-detail">{c.detail}</span>
                </li>
              ))}
            </ul>
            <p className="am-sec-note">
              Verified means the bundle is intact and the recorded evidence is
              consistent — it is not a statement that the key is trusted or
              that capture was complete.
            </p>
          </ReadingSection>

          <ReadingSection title="sections">
            <Scroll label="Bundle sections — scrollable table">
              <table className="am-readtable">
                <thead>
                  <tr>
                    <th scope="col">section</th>
                    <th scope="col">rows</th>
                    <th scope="col">bytes</th>
                    <th scope="col">sha256</th>
                    <th scope="col">summary</th>
                  </tr>
                </thead>
                <tbody>
                  {b.sections.map((s: BundleSection) => (
                    <tr key={s.name}>
                      <td className="am-mono">{s.name}</td>
                      <td className="am-mono">{s.rows}</td>
                      <td className="am-mono">{fmtBytes(s.bytes)}</td>
                      <td>
                        <HashBtn hash={s.sha256} label={`section sha256 — ${s.name}`} chars={10} />
                      </td>
                      <td>{s.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Scroll>
          </ReadingSection>

          <ReadingSection title="the diff — what actually changed">
            {run.workspace.diff ? (
              <Scroll label="Git diff — scrollable">
                <pre className="am-diff">
                  {run.workspace.diff.split('\n').map((line, i) => (
                    <span
                      key={i}
                      className={
                        line.startsWith('+++') || line.startsWith('@@') || line.startsWith('diff')
                          ? 'am-dl am-dl-meta'
                          : line.startsWith('+')
                            ? 'am-dl am-dl-add'
                            : line.startsWith('-')
                              ? 'am-dl am-dl-del'
                              : 'am-dl'
                      }
                    >
                      {line || ' '}
                    </span>
                  ))}
                </pre>
              </Scroll>
            ) : (
              <p className="am-empty">No diff recorded — this run changed nothing.</p>
            )}
            <p className="am-sec-note">
              git head {run.workspace.git.head_before.slice(0, 8)} →{' '}
              {run.workspace.git.head_after.slice(0, 8)} · worktree{' '}
              {run.workspace.git.dirty ? 'dirty' : 'clean'} · {run.workspace.git.commits} commits —
              changes sit uncommitted in the workspace.
            </p>
          </ReadingSection>

          <ReadingSection title="changed files">
            {run.workspace.files.length === 0 ? (
              <p className="am-empty">No changed files recorded.</p>
            ) : (
              <Scroll label="Changed files — scrollable table">
                <table className="am-readtable">
                  <thead>
                    <tr>
                      <th scope="col">path</th>
                      <th scope="col">status</th>
                      <th scope="col">changes</th>
                      <th scope="col">size</th>
                      <th scope="col">sha256</th>
                    </tr>
                  </thead>
                  <tbody>
                    {run.workspace.files.map((f) => (
                      <tr key={f.path}>
                        <td className="am-mono">{f.path}</td>
                        <td>{f.status}</td>
                        <td className="am-mono">
                          +{f.additions} / −{f.deletions}
                        </td>
                        <td className="am-mono">{fmtBytes(f.size_bytes)}</td>
                        <td>
                          <HashBtn hash={f.sha256} label={`file sha256 — ${f.path}`} chars={10} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Scroll>
            )}
          </ReadingSection>

          <ReadingSection title="commands — observed vs asserted">
            <ul className="am-cmds">
              {b.commands.map((c) => (
                <li key={c.command} className="am-cmd">
                  <span className="am-mono am-cmd-line">{c.command}</span>
                  <span className="am-cmd-meta">
                    <SourceMark source={c.source} /> · exit {c.exit_code} · {c.state}
                    {c.note ? ` · ${c.note}` : ''}
                  </span>
                </li>
              ))}
            </ul>
          </ReadingSection>

          <ReadingSection title={`tests — ${b.observed_tests} observed · ${b.asserted_tests} asserted`}>
            <ul className="am-tests">
              {run.tests.map((t) => (
                <li
                  key={t.name}
                  className={t.state === 'fail' ? 'am-test am-test--fail' : 'am-test'}
                >
                  <span className={`am-test-state am-test-state--${t.state}`}>{t.state}</span>
                  <span className="am-mono am-test-name">{t.name}</span>
                  <span className="am-test-meta">
                    {fmtDur(t.duration_ms)} · <SourceMark source={t.source} />
                    {t.tier ? (
                      <>
                        {' '}
                        · <TierChip tier={t.tier} />
                      </>
                    ) : (
                      ' · no tier claim'
                    )}
                  </span>
                  {t.note && <span className="am-test-note">{t.note}</span>}
                </li>
              ))}
            </ul>
            <p className="am-sec-note">
              Passing tests do not establish correctness — they are evidence of
              what ran and what it returned, with exact exit statuses.
            </p>
          </ReadingSection>

          <ReadingSection title="approvals">
            {b.approvals.length === 0 ? (
              <p className="am-empty">No approvals recorded for this bundle.</p>
            ) : (
              <ul className="am-approvals">
                {b.approvals.map((a, i) => (
                  <li key={i} className="am-approval">
                    <span className="am-approval-word">{a.decision}</span>
                    <span>
                      {a.approver_asserted.id}{' '}
                      <span className="am-td-dim">({a.approver_asserted.kind}, asserted)</span> ·{' '}
                      {fmtStamp(a.recorded_at)}
                    </span>
                    <span className="am-approval-note">“{a.note}”</span>
                  </li>
                ))}
              </ul>
            )}
          </ReadingSection>

          <ReadingSection title="signature — honesty about the key">
            <Fields>
              <Field k="algorithm">
                <span className="am-mono">{b.signature.algorithm}</span>
              </Field>
              <Field k="key">
                <span className="am-mono">{b.signature.key_id}</span> ·{' '}
                <span className="am-word am-word--incomplete">self-asserted (no pin)</span>
              </Field>
              <Field k="signed over">
                <span className="am-mono">{b.signature.signed_over}</span>
              </Field>
            </Fields>
            <p className="am-sec-note">{b.signature.key_trust}</p>
          </ReadingSection>

          <ReadingSection title="the eleven report items">
            <ol className="am-report">
              {b.report.map((item) => (
                <li key={item.n} className="am-report-item">
                  <span className="am-mono am-report-n">{item.n}</span>
                  <div>
                    <p className="am-report-label">{item.label}</p>
                    <p className="am-report-value">{item.value}</p>
                  </div>
                </li>
              ))}
            </ol>
          </ReadingSection>

          <p className="am-read-loc">
            lives at <span className="am-mono">{b.location}</span> — a local-first
            artifact. Seeded mock data; no runtime is connected.
          </p>
        </div>
      </div>
    </div>
  )
}

// ── THE SHELF ───────────────────────────────────────────────────────────────

export function RoomShelf() {
  const [openId, setOpenId] = useState<string | null>(null)
  const bound = RUNS.filter((r) => r.bundle)
  const unbound = RUNS.filter((r) => !r.bundle)
  const openRun = openId != null ? RUNS.find((r) => r.bundle?.bundle_id === openId) : undefined

  return (
    <div className="am-shelfroom">
      <RoomHead
        kicker="the shelf · evidence"
        title="Two bound bundles, three empty slots"
        lead="Evidence is an object you pick up. The primary bundle opens for reading; the incomplete one shows its missing pages by name; the empty slots say honestly why they are empty."
      />

      <div className="am-shelfunit">
        <div className="am-shelfrow">
          <div className="am-books">
            {bound.map((run) => (
              <Book
                key={run.id}
                run={run}
                lifted={openId === run.bundle!.bundle_id}
                onOpen={() => setOpenId(run.bundle!.bundle_id)}
              />
            ))}
            {openRun && (
              <p className="am-inhands" role="status">
                {openRun.bundle!.bundle_id} is in your hands — esc sets it back down
              </p>
            )}
          </div>
          <div className="am-plank" aria-hidden="true" />
          <p className="am-shelflabel">bound bundles — pick one up</p>
        </div>

        <div className="am-shelfrow">
          <div className="am-books">
            {unbound.map((run) => (
              <Slot key={run.id} run={run} />
            ))}
          </div>
          <div className="am-plank" aria-hidden="true" />
          <p className="am-shelflabel">empty slots — labeled, never blanked</p>
        </div>
      </div>

      <p className="am-shelf-note">
        A signature is not an identity. A bundle proves what was recorded — the
        words “self-asserted (no pin)” stay on every cover until a key is
        actually pinned.
      </p>

      {openRun && <BundleReading run={openRun} onClose={() => setOpenId(null)} />}
    </div>
  )
}

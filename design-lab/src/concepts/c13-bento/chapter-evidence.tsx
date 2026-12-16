// ─────────────────────────────────────────────────────────────────────────────
// Concept 13 · Bento Grid OS — Area 3 “Proof Box” (Evidence)
// The attested bundle as a tile constellation: six sections, the full diff,
// changed files, tests with observed/asserted markers, every verification
// check — and named gaps, never blanks, when the proof is incomplete.
// ─────────────────────────────────────────────────────────────────────────────

import type { Run } from '../../data/types'
import { RUNS, primaryRun } from '../../data/scenario'
import {
  AreaHead,
  AssertedChip,
  Chip,
  DiffView,
  Row,
  Scroll,
  StatusWord,
  TierChip,
  Tile,
  fmtBytes,
  fmtClock,
  fmtDur,
  trunc,
  useBt,
} from './ui'

const BUNDLE_RUNS = RUNS.filter((r) => r.bundle != null)

export function EvidenceArea({ runId }: { runId: string }) {
  const { openSheet, openRun, announce } = useBt()
  const withBundle = RUNS.find((r) => r.id === runId && r.bundle != null)
  const run = withBundle ?? primaryRun
  const bundle = run.bundle!
  const incomplete = bundle.verification.state === 'INCOMPLETE'
  const git = run.workspace.git

  const switchBundle = (id: string) => {
    openRun(id)
    const r = RUNS.find((x) => x.id === id)
    announce(`Proof box — ${id} (${r?.bundle?.verification.state ?? 'no bundle'})`)
  }

  return (
    <div>
      <AreaHead
        num="03"
        kicker="Evidence"
        title="Proof Box"
        lead={
          <>
            The bundle is the product&apos;s receipt: six sealed sections, a
            signed diff, tests split by what was observed versus asserted, and
            seven verification checks. A missing item is named, never blanked.
          </>
        }
        meta={
          <div className="bt-controls">
            <div className="bt-chips" role="group" aria-label="Pick a bundle">
              {BUNDLE_RUNS.map((r) => (
                <Chip key={r.id} on={r.id === run.id} onClick={() => switchBundle(r.id)} label={`Show bundle ${r.bundle!.bundle_id}`}>
                  <span className="bt-mono">{r.bundle!.bundle_id}</span>
                  <span className={`bt-chip-word bt-chip-word--${r.status}`}>{r.bundle!.verification.state}</span>
                </Chip>
              ))}
            </div>
          </div>
        }
      />

      <div className="bt-grid">
        {/* ── Bundle identity ──────────────────────────────────────────── */}
        <Tile
          label={`Bundle — ${bundle.bundle_id}`}
          span={4}
          onMore={() => openSheet(reportSheet(run))}
          moreLabel="Open the eleven report items"
        >
          <div className="bt-kvs">
            <Row k="schema" mono>
              {bundle.schema}
            </Row>
            <Row k="created" mono>
              {fmtClock(bundle.created_at)}
            </Row>
            <Row k="chain root" mono>
              {trunc(bundle.chain_root, 16)}
            </Row>
            <Row k="location" mono>
              {bundle.location}
            </Row>
            <Row k="state">
              <StatusWord word={bundle.verification.state} />
            </Row>
          </div>
        </Tile>

        {/* ── Signature honesty ────────────────────────────────────────── */}
        <Tile
          label="Signature"
          span={2}
          onMore={() =>
            openSheet({
              kicker: 'Signature — honesty record',
              title: bundle.signature.key_id,
              blocks: [
                {
                  kind: 'kv',
                  rows: [
                    ['Algorithm', bundle.signature.algorithm],
                    ['Key id', <span className="bt-mono">{bundle.signature.key_id}</span>],
                    ['Signed over', <span className="bt-mono">{bundle.signature.signed_over}</span>],
                    ['Key trust', bundle.signature.key_trust],
                  ],
                },
                { kind: 'note', text: 'A signature is not an identity. Without a --trust pin the UI says “self-asserted”, never “trusted”.' },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <div className="bt-kvs">
            <Row k="algorithm">{bundle.signature.algorithm}</Row>
            <Row k="key" mono>
              {bundle.signature.key_id}
            </Row>
            <Row k="signed over" mono>
              {bundle.signature.signed_over}
            </Row>
            <Row k="trust">
              <strong>self-asserted (no pin)</strong>
            </Row>
          </div>
        </Tile>

        {/* ── Section constellation ────────────────────────────────────── */}
        {bundle.sections.map((s) => (
          <Tile
            key={s.name}
            label={`Section — ${s.name}`}
            span={2}
            muted={incomplete}
            onMore={() =>
              openSheet({
                kicker: 'Bundle section',
                title: s.name,
                blocks: [
                  {
                    kind: 'kv',
                    rows: [
                      ['Summary', s.summary],
                      ['Rows', <span className="bt-mono">{s.rows}</span>],
                      ['Bytes', <span className="bt-mono">{fmtBytes(s.bytes)}</span>],
                      ['sha256', <span className="bt-mono">{s.sha256}</span>],
                      ['Sealed inside', <span className="bt-mono">{bundle.bundle_id}</span>],
                    ],
                  },
                ],
                foot: 'Mock data — no runtime connected.',
              })
            }
          >
            <div className="bt-section">
              <p className="bt-section-summary">{s.summary}</p>
              <p className="bt-section-meta bt-mono">
                {s.rows} rows · {fmtBytes(s.bytes)} · sha {trunc(s.sha256, 8)}
              </p>
            </div>
          </Tile>
        ))}

        {/* ── Named gaps — labels, not blanks (incomplete bundles) ─────── */}
        {incomplete && <GapTile label="Gap — manifest" span={2} title="build/ subtree — unobserved" detail="The observer could not walk build/ (permission denied). “No file changes” can never silently cover a subtree the observer never saw." />}
        {incomplete && <GapTile label="Gap — tests" span={2} title="test row — asserted" detail="tests/smoke/import_service is operator-asserted; the build verification row is missing entirely. Asserted is recorded, not proven." />}
        {incomplete && <GapTile label="Gap — evidence" span={2} title="transcript — truncated" detail="The evidence section transcript truncates at 4 KiB. The bundle is graded INCOMPLETE — a property of the evidence, not a verdict on the code." />}

        {/* ── Diff — the full text, colored, scrollable in-region ──────── */}
        <Tile
          label={`Git diff — ${run.workspace.files.length} files`}
          span={6}
          rows={2}
          onMore={() =>
            openSheet({
              kicker: 'Git state',
              title: run.id,
              blocks: [
                {
                  kind: 'kv',
                  rows: [
                    ['Head before', <span className="bt-mono">{git.head_before}</span>],
                    ['Head after', <span className="bt-mono">{git.head_after}</span>],
                    ['Worktree', git.dirty ? 'dirty' : 'clean'],
                    ['Commits', <span className="bt-mono">{git.commits}</span>],
                  ],
                },
                { kind: 'mono', title: 'git status --short', lines: git.status_short === '' ? ['(clean)'] : git.status_short.split('\n') },
                { kind: 'note', text: 'Head unchanged: the run leaves a dirty worktree on purpose — committing is a separate, human-owned action.' },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <div className="bt-diff-head">
            <span className="bt-mono">
              head {trunc(git.head_after, 8)} · {git.dirty ? 'worktree dirty' : 'clean'} · {git.commits} commits
            </span>
            <span className="bt-diff-hint">scrolls sideways inside the tile</span>
          </div>
          <Scroll label={`Git diff — ${run.id}, horizontally scrollable`} className="bt-scroll--diff">
            <DiffView diff={run.workspace.diff} />
          </Scroll>
        </Tile>

        {/* ── Changed files ────────────────────────────────────────────── */}
        <Tile
          label="Changed files"
          span={3}
          rows={2}
          onMore={() =>
            openSheet({
              kicker: 'Changed files',
              title: run.id,
              blocks: [
                {
                  kind: 'list',
                  title: `${run.workspace.files.length} files`,
                  items: run.workspace.files.map((f) => (
                    <span key={f.path} className="bt-mono">
                      {f.status} · {f.path} · +{f.additions} −{f.deletions} · {fmtBytes(f.size_bytes)} · sha {trunc(f.sha256, 12)}
                    </span>
                  )),
                },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <ul className="bt-files">
            {run.workspace.files.map((f) => (
              <li key={f.path} className="bt-file">
                <span className="bt-file-path bt-mono">{f.path}</span>
                <span className="bt-file-line">
                  <span className={`bt-filestatus bt-filestatus--${f.status}`}>{f.status}</span>
                  <span className="bt-file-adds bt-mono">+{f.additions}</span>
                  <span className="bt-file-dels bt-mono">−{f.deletions}</span>
                </span>
              </li>
            ))}
            {run.workspace.files.length === 0 && (
              <li className="bt-file">
                <span className="bt-file-path">No workspace changes recorded in the bundle.</span>
              </li>
            )}
          </ul>
        </Tile>

        {/* ── Tests — observed vs asserted, always visible ─────────────── */}
        <Tile
          label={`Tests — ${bundle.observed_tests} observed · ${bundle.asserted_tests} asserted`}
          span={3}
          rows={2}
          onMore={() =>
            openSheet({
              kicker: 'Test rows',
              title: run.id,
              blocks: [
                {
                  kind: 'list',
                  title: 'All rows with sources',
                  items: run.tests.map((t) => (
                    <span key={t.name} className="bt-mono">
                      {t.state.toUpperCase()} · {t.name} · {t.source}
                      {t.tier != null ? ` (${t.tier})` : ' (no tier claim)'}
                      {t.note != null ? ` — ${t.note}` : ''}
                    </span>
                  )),
                },
                { kind: 'note', text: 'Passing tests do not establish correctness — they are evidence of what ran, with exact exit statuses.' },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <Scroll label={`Tests — ${run.id}`} className="bt-scroll--tile">
            <ul className="bt-tests">
              {run.tests.map((t) => (
                <li key={t.name} className="bt-test">
                  <span className="bt-test-line">
                    <StatusWord word={t.state} />
                    <span className="bt-test-name bt-mono">{t.name}</span>
                  </span>
                  <span className="bt-test-meta">
                    {t.source === 'observed' ? (
                      t.tier === 'T1' ? <TierChip tier="T1" /> : <TierChip tier="T2" />
                    ) : (
                      <AssertedChip />
                    )}
                    <span className="bt-mono">{fmtDur(t.duration_ms)}</span>
                  </span>
                  {t.note != null && <span className="bt-test-note">{t.note}</span>}
                </li>
              ))}
              {run.tests.length === 0 && (
                <li className="bt-test">
                  <span className="bt-test-note">No test rows — this lineage never reached a validating step.</span>
                </li>
              )}
            </ul>
          </Scroll>
        </Tile>

        {/* ── Verification checks ──────────────────────────────────────── */}
        <Tile
          label={`Verification — exit ${bundle.verification.exit_code}`}
          span={6}
          onMore={() =>
            openSheet({
              kicker: 'Offline verifier',
              title: bundle.bundle_id,
              blocks: [
                {
                  kind: 'list',
                  title: `All ${bundle.verification.checks.length} checks`,
                  items: bundle.verification.checks.map((c) => (
                    <span key={c.name} className="bt-mono">
                      {c.ok ? 'PASS' : 'FAIL'} · {c.name} — {c.detail}
                    </span>
                  )),
                },
                {
                  kind: 'kv',
                  rows: [
                    ['State', bundle.verification.state],
                    ['Verified at', fmtClock(bundle.verification.verified_at)],
                  ],
                },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <Scroll label={`Verification checks — ${run.id}`} className="bt-scroll--tile">
            <ul className="bt-checks">
              {bundle.verification.checks.map((c) => (
                <li key={c.name} className={`bt-check${c.ok ? '' : ' is-bad'}`}>
                  <span className="bt-check-name bt-mono">{c.name}</span>
                  <span className="bt-check-state">
                    {c.ok ? <StatusWord word="approved" /> : <StatusWord word="fail" />}
                  </span>
                  <span className="bt-check-detail">{c.detail}</span>
                </li>
              ))}
            </ul>
          </Scroll>
        </Tile>
      </div>
    </div>
  )
}

// ── Named gap tile — grayed, but it says exactly what is missing ────────────

function GapTile({
  label,
  span,
  title,
  detail,
}: {
  label: string
  span: 2 | 3 | 4 | 6
  title: string
  detail: string
}) {
  return (
    <Tile label={label} span={span} muted className="bt-gap">
      <p className="bt-gap-title">{title}</p>
      <p className="bt-gap-detail">{detail}</p>
    </Tile>
  )
}

// ── The eleven §6.2 report items ────────────────────────────────────────────

function reportSheet(run: Run) {
  const bundle = run.bundle!
  return {
    kicker: 'Bundle report — eleven items',
    title: bundle.bundle_id,
    blocks: [
      {
        kind: 'list' as const,
        title: 'Every item, verbatim',
        items: bundle.report.map((it) => (
          <span key={it.n}>
            <span className="bt-mono">{String(it.n).padStart(2, '0')}</span>{' '}
            <strong>{it.label}</strong> {it.value}{' '}
            <span className="bt-sheet-dim">({it.provenance})</span>
          </span>
        )),
      },
      { kind: 'note' as const, text: run.caveat },
    ],
    foot: 'Mock data — no runtime connected.',
  }
}

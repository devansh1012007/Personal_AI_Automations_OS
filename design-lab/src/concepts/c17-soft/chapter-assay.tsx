// ─────────────────────────────────────────────────────────────────────────────
// Area 03 · Assay Desk — the evidence bundle under the loupe
// A rack of raised section slots (tiers stamped in words), the diff in a big
// inset well, files and tests plates, the verification checklist plaque and
// the signature honesty line. Gaps are named, never blanked.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import type { BundleSectionName, Run } from '../../data/types'
import { RUNS, primaryRun } from '../../data/scenario'
import {
  ChapterHead,
  DigestButton,
  RunPills,
  Scroll,
  SectionHead,
  TierChip,
  fmtBytes,
  fmtInt,
  fmtTime,
  usePl,
} from './ui'

export function AssayChapter({
  runId,
  onSelectRun,
}: {
  runId: string
  onSelectRun: (id: string) => void
}) {
  const run: Run = RUNS.find((r) => r.id === runId) ?? primaryRun

  return (
    <div className="pl-assay">
      <ChapterHead
        area="Area 03 · Assay Desk"
        title="The bundle, under the loupe"
        lead={
          <>
            Evidence is graded, not assumed: sections stamped with their tier in
            words, the diff read in mono, tests split observed versus asserted,
            seven verification checks — and the key says{' '}
            <strong>self-asserted (no pin)</strong>, never “trusted”.
          </>
        }
      />

      <RunPills runId={run.id} onSelect={onSelectRun} label="Assay desk — run selector" />

      {run.bundle ? (
        <BundleDesk run={run} />
      ) : (
        <NoBundleDesk run={run} />
      )}
    </div>
  )
}

// ── Tier stamps — exact words, composed from the recorded rows ──────────────

function sectionStamps(run: Run, name: BundleSectionName): string[] {
  const b = run.bundle!
  switch (name) {
    case 'mandate':
      return ['Asserted']
    case 'diff':
      return ['Observed (T1)']
    case 'commands': {
      const obs = b.commands.filter((c) => c.source === 'observed').length
      const asr = b.commands.filter((c) => c.source === 'asserted').length
      const out: string[] = []
      if (obs > 0) out.push(`${obs} × Mediated (T2)`)
      if (asr > 0) out.push(`${asr} × Asserted`)
      return out
    }
    case 'tests': {
      const out: string[] = []
      if (b.observed_tests > 0) out.push(`${b.observed_tests} × Mediated (T2)`)
      if (b.asserted_tests > 0) out.push(`${b.asserted_tests} × Asserted`)
      return out
    }
    case 'approvals':
      return b.approvals.length > 0 ? ['Asserted'] : ['none recorded']
    case 'evidence':
      return ['Observed (T1)']
  }
}

/** Accent class for a tier stamp — same word/color discipline as the chips. */
function stampClass(stamp: string): string {
  if (stamp.includes('Mediated')) return 'pl-slot-stamp--lav'
  if (stamp.includes('Observed')) return 'pl-slot-stamp--coral'
  return 'pl-slot-stamp--ink'
}

// ── The full desk for a run with an attested bundle ─────────────────────────

function BundleDesk({ run }: { run: Run }) {
  const b = run.bundle!
  const vState = b.verification.state
  const reportPresent = b.report.filter((r) => r.present).length
  const gaps = useMemo(() => {
    const failed = b.verification.checks.filter((c) => !c.ok)
    const missingRows = run.tests.filter(
      (t) => t.state === 'fail' && t.source === 'asserted',
    )
    return [...failed.map((c) => `${c.name} — ${c.detail}`), ...missingRows.map((t) => `${t.name} — ${t.note ?? 'missing'}`)]
  }, [b, run])

  return (
    <>
      {/* ── Bundle head plate ─────────────────────────────────────────── */}
      <section className="pl-plate" aria-labelledby="pl-h-bundle">
        <SectionHead
          id="pl-h-bundle"
          num="A"
          title="Attested bundle"
          note="raised plate · identity of the artifact"
        />
        <div className="pl-statrow">
          <span className="pl-stat">
            <span className="pl-stat-label">bundle</span>
            <span className="pl-stat-value">{b.bundle_id}</span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">schema</span>
            <span className="pl-stat-value">{b.schema}</span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">created</span>
            <span className="pl-stat-value">{fmtTime(b.created_at)}</span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">chain root</span>
            <span className="pl-stat-value">
              <DigestButton hash={b.chain_root} label={`chain_root — ${b.bundle_id}`} />
            </span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">report</span>
            <span className="pl-stat-value">{reportPresent} of 11 items present</span>
          </span>
          <span className="pl-stat">
            <span className="pl-stat-label">location</span>
            <span className="pl-stat-value">{b.location}</span>
          </span>
        </div>
        <p className={`pl-vword pl-vword--${vState === 'VERIFIED' ? 'ink' : 'amber'}`}>
          verification state: <strong>{vState}</strong> · exit{' '}
          <span className="pl-mono">{b.verification.exit_code}</span> · verified{' '}
          <span className="pl-mono">{fmtTime(b.verification.verified_at)}</span>
        </p>
      </section>

      {/* ── Section rack — raised slots, tier stamped in words ────────── */}
      <section aria-labelledby="pl-h-sections">
        <SectionHead
          id="pl-h-sections"
          num="B"
          title="Section rack"
          note="raised slots · tier stamped in words"
        />
        <ul className="pl-rack">
          {b.sections.map((s) => (
            <li key={s.name} className="pl-slot">
              <p className="pl-slot-name">{s.name}</p>
              <div className="pl-slot-stamps">
                {sectionStamps(run, s.name).map((stamp) => (
                  <span
                    key={stamp}
                    className={`pl-slot-stamp ${stampClass(stamp)}`}
                  >
                    {stamp}
                  </span>
                ))}
              </div>
              <p className="pl-mono pl-slot-figs">
                {s.rows} rows · {fmtBytes(s.bytes)} ·{' '}
                <DigestButton hash={s.sha256} label={`section sha256 — ${s.name}`} chars={6} />
              </p>
              <p className="pl-slot-summary">{s.summary}</p>
            </li>
          ))}
        </ul>
      </section>

      {/* ── The diff — a big inset well, mono, tinted rows ────────────── */}
      <section aria-labelledby="pl-h-diff">
        <SectionHead
          id="pl-h-diff"
          num="C"
          title="Diff well"
          note="inset well · additions lavender, deletions coral · scrolls sideways"
        />
        <DiffWell run={run} attested />
      </section>

      {/* ── Files plate ───────────────────────────────────────────────── */}
      <section className="pl-plate" aria-labelledby="pl-h-files">
        <SectionHead
          id="pl-h-files"
          num="D"
          title="Files plate"
          note={`${run.workspace.files.length} changed paths · +/− counts`}
        />
        {run.workspace.files.length === 0 ? (
          <p className="pl-empty">
            No file changes — the lineage was blocked before any mutation.
          </p>
        ) : (
          <ul className="pl-files">
            {run.workspace.files.map((f) => (
              <li key={f.path} className="pl-file">
                <span className="pl-mono pl-file-path">{f.path}</span>
                <span className="pl-file-status">{f.status}</span>
                <span className="pl-mono pl-file-add">+{fmtInt(f.additions)}</span>
                <span className="pl-mono pl-file-del">−{fmtInt(f.deletions)}</span>
                <span className="pl-mono pl-file-size">{fmtBytes(f.size_bytes)}</span>
                <DigestButton hash={f.sha256} label={`file sha256 — ${f.path}`} chars={6} />
              </li>
            ))}
          </ul>
        )}
        <p className="pl-mono pl-git">
          git: {run.workspace.git.head_before.slice(0, 8)} →{' '}
          {run.workspace.git.head_after.slice(0, 8)} ·{' '}
          {run.workspace.git.dirty ? 'worktree dirty' : 'worktree clean'} ·{' '}
          {run.workspace.git.commits} commits
        </p>
      </section>

      {/* ── Tests — inset rows, observed/asserted markers ─────────────── */}
      <section aria-labelledby="pl-h-tests">
        <SectionHead
          id="pl-h-tests"
          num="E"
          title="Tests"
          note={`inset rows · ${b.observed_tests} observed · ${b.asserted_tests} asserted`}
        />
        {run.tests.length === 0 ? (
          <p className="pl-empty">No test rows recorded for this lineage.</p>
        ) : (
          <ul className="pl-tests">
            {run.tests.map((t) => (
              <li key={t.name} className="pl-test">
                <span className="pl-mono pl-test-name">{t.name}</span>
                <span className={`pl-word-${t.state === 'pass' ? 'ink' : 'coral'}`}>
                  {t.state}
                </span>
                <span className="pl-mono pl-test-dur">
                  {t.duration_ms > 0 ? `${t.duration_ms} ms` : '—'}
                </span>
                <TierChip tier={t.source === 'observed' ? (t.tier ?? 'T1') : 'asserted'} />
                {t.note && <span className="pl-test-note">{t.note}</span>}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* ── Verification — a checklist plaque ─────────────────────────── */}
      <section className="pl-plate" aria-labelledby="pl-h-verify">
        <SectionHead
          id="pl-h-verify"
          num="F"
          title="Verification plaque"
          note={`7 checks · state ${vState}`}
        />
        <ul className="pl-checks">
          {b.verification.checks.map((c) => (
            <li key={c.name} className={`pl-check${c.ok ? '' : ' is-fail'}`}>
              <span className={`pl-check-mark${c.ok ? '' : ' is-fail'}`}>
                {c.ok ? 'pass' : 'fail'}
              </span>
              <span className="pl-mono pl-check-name">{c.name}</span>
              <span className="pl-check-detail">{c.detail}</span>
            </li>
          ))}
        </ul>
        <p className="pl-signline">
          <span className="pl-sign-alg">Ed25519 — self-asserted (no pin)</span>
          <span className="pl-mono">{b.signature.key_id}</span>
          <span className="pl-sign-trust">{b.signature.key_trust}</span>
          <span className="pl-mono">signed over {b.signature.signed_over}</span>
        </p>
      </section>

      {/* ── Named gaps — engraved empty slots with labels ─────────────── */}
      {gaps.length > 0 && (
        <section aria-labelledby="pl-h-gaps">
          <SectionHead
            id="pl-h-gaps"
            num="G"
            title="Named gaps"
            note="engraved empty slots — a missing item is named, never blanked"
          />
          <ul className="pl-gaps">
            {gaps.map((g) => (
              <li key={g} className="pl-gap">
                <span className="pl-gap-word">unobserved</span>
                <span className="pl-gap-label">{g}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}

// ── The honest desk for a lineage with no bundle ─────────────────────────────

function NoBundleDesk({ run }: { run: Run }) {
  return (
    <>
      <section className="pl-groove" aria-labelledby="pl-h-nobundle">
        <SectionHead
          id="pl-h-nobundle"
          num="A"
          title="No attested bundle"
          note="pressed groove — the honest empty state"
        />
        <p className="pl-empty-title">
          No attested evidence bundle exists for{' '}
          <span className="pl-mono">{run.id}</span>.
        </p>
        <p className="pl-empty-body">{noBundleReason(run)}</p>
        <p className="pl-fine">
          What follows is the workspace delta as recorded — it was never
          attested, and it must not read as proof.
        </p>
      </section>

      <section aria-labelledby="pl-h-diff2">
        <SectionHead
          id="pl-h-diff2"
          num="B"
          title="Workspace delta (unattested)"
          note="inset well · recorded, never signed over"
        />
        <DiffWell run={run} attested={false} />
      </section>

      <section className="pl-plate" aria-labelledby="pl-h-files2">
        <SectionHead
          id="pl-h-files2"
          num="C"
          title="Files plate (unattested)"
          note={`${run.workspace.files.length} changed paths`}
        />
        {run.workspace.files.length === 0 ? (
          <p className="pl-empty">No file changes recorded.</p>
        ) : (
          <ul className="pl-files">
            {run.workspace.files.map((f) => (
              <li key={f.path} className="pl-file">
                <span className="pl-mono pl-file-path">{f.path}</span>
                <span className="pl-file-status">{f.status}</span>
                <span className="pl-mono pl-file-add">+{fmtInt(f.additions)}</span>
                <span className="pl-mono pl-file-del">−{fmtInt(f.deletions)}</span>
                <span className="pl-mono pl-file-size">{fmtBytes(f.size_bytes)}</span>
                <DigestButton hash={f.sha256} label={`file sha256 — ${f.path}`} chars={6} />
              </li>
            ))}
          </ul>
        )}
      </section>

      {run.tests.length > 0 && (
        <section aria-labelledby="pl-h-tests2">
          <SectionHead
            id="pl-h-tests2"
            num="D"
            title="Tests (unattested)"
            note="inset rows — recorded, never signed over"
          />
          <ul className="pl-tests">
            {run.tests.map((t) => (
              <li key={t.name} className="pl-test">
                <span className="pl-mono pl-test-name">{t.name}</span>
                <span className={`pl-word-${t.state === 'pass' ? 'ink' : 'coral'}`}>
                  {t.state}
                </span>
                <span className="pl-mono pl-test-dur">
                  {t.duration_ms > 0 ? `${t.duration_ms} ms` : '—'}
                </span>
                <TierChip tier={t.source === 'observed' ? (t.tier ?? 'T1') : 'asserted'} />
                {t.note && <span className="pl-test-note">{t.note}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}

function noBundleReason(run: Run): string {
  switch (run.scenario) {
    case 'denied':
      return 'The lineage terminated BLOCKED before attestation — both proposals were denied at the proxy, and neither effect occurred.'
    case 'interrupted':
      return 'The lineage was rolled back via authored compensation — the aborted work was never attested into a bundle.'
    case 'unknown':
      return 'The observe child was SIGKILLed mid-run and the lineage parked for a human — the outcome is UNKNOWN_OUTCOME; attestation never happened.'
    default:
      return 'No bundle was recorded for this lineage in the mock data.'
  }
}

// ── The diff well — mono rows, tinted adds/dels, sideways scroll ────────────

function DiffWell({ run, attested }: { run: Run; attested: boolean }) {
  const { announce } = usePl()
  const [wrapped, setWrapped] = useState(false)
  const lines = run.workspace.diff ? run.workspace.diff.split('\n') : []

  if (lines.length === 0) {
    return (
      <div className="pl-diffwell">
        <p className="pl-empty">
          No diff recorded — nothing was written to the workspace.
        </p>
      </div>
    )
  }

  return (
    <div className="pl-diffwell">
      <div className="pl-diff-bar">
        <span className="pl-diff-attest">
          {attested ? 'attested — matches the signed diff section' : 'unattested — recorded only'}
        </span>
        <button
          type="button"
          className="pl-pill pl-pill--sm"
          aria-pressed={wrapped}
          onClick={() => {
            setWrapped((w) => !w)
            announce(wrapped ? 'Diff lines un-wrapped' : 'Diff lines wrapped')
          }}
        >
          {wrapped ? 'long lines: wrapped' : 'long lines: scroll'}
        </button>
      </div>
      <Scroll
        label={`Git diff — ${lines.length} lines, additions and deletions tinted, scrolls horizontally`}
        className="pl-diff-scroll"
      >
        <div className={`pl-diff${wrapped ? ' is-wrapped' : ''}`}>
          {lines.map((line, i) => {
            const cls = line.startsWith('+++') || line.startsWith('---')
              ? 'pl-diff-line pl-diff-line--file'
              : line.startsWith('diff --git') || line.startsWith('index ')
                ? 'pl-diff-line pl-diff-line--meta'
                : line.startsWith('+')
                  ? 'pl-diff-line pl-diff-line--add'
                  : line.startsWith('-')
                    ? 'pl-diff-line pl-diff-line--del'
                    : line.startsWith('@@')
                      ? 'pl-diff-line pl-diff-line--hunk'
                      : 'pl-diff-line'
            return (
              <span key={i} className={cls}>
                <span className="pl-diff-n">{i + 1}</span>
                <span className="pl-diff-t">{line || ' '}</span>
              </span>
            )
          })}
        </div>
      </Scroll>
    </div>
  )
}

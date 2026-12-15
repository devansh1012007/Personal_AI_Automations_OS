// ─────────────────────────────────────────────────────────────────────────────
// F3 · EVIDENCE — the attested bundle for the selected run: verification
// readout with the 7 checks and the mock re-verify sequence (phosphor bloom),
// files, tests ledger (observed vs asserted), bundle sections with the chain
// diagram, the 11 report items, and the unified diff.
// ─────────────────────────────────────────────────────────────────────────────

import { Fragment } from 'react'
import { useRt } from './shared'
import { barCells, fmtBytes, fmtMs } from './shared'
import { Bar, Big, cx, Empty, KbdRows, Pane, Readout, ShaChip, Spark, Tag, useKbdList } from './ui'
import { InspectorPane } from './inspector'
import type { Run } from '../../data/types'

function diffClass(line: string): string {
  if (line.startsWith('diff ') || line.startsWith('index ') || line.startsWith('+++') || line.startsWith('---')) {
    return 'rt-dl rt-dl--meta'
  }
  if (line.startsWith('@@')) return 'rt-dl rt-dl--hunk'
  if (line.startsWith('+')) return 'rt-dl rt-dl--add'
  if (line.startsWith('-')) return 'rt-dl rt-dl--del'
  return 'rt-dl'
}

function DiffBlock({ diff }: { diff: string }) {
  return (
    <div className="rt-diff">
      {diff.split('\n').map((ln, i) => (
        <div key={i} className={diffClass(ln)}>
          {ln || ' '}
        </div>
      ))}
    </div>
  )
}

export function SectionEvidence() {
  const sys = useRt()
  if (!sys.run.bundle) return <NoBundleEvidence />
  return <EvidenceFull />
}

function EvidenceFull() {
  const sys = useRt()
  const run = sys.run
  const bundle = run.bundle!
  const v = bundle.verification
  const anim = sys.verifyAnim && sys.verifyAnim.runId === run.id ? sys.verifyAnim : null
  const verified = v.state === 'VERIFIED'

  const checkNav = useKbdList('ev-checks', v.checks, (c) =>
    sys.inspect({ t: 'check', runId: run.id, name: c.name }),
  )
  const fileNav = useKbdList('ev-files', run.workspace.files, (f) =>
    sys.inspect({ t: 'file', runId: run.id, path: f.path }),
  )
  const testNav = useKbdList('ev-tests', run.tests, (t) =>
    sys.inspect({ t: 'test', runId: run.id, name: t.name }),
  )
  const secNav = useKbdList('ev-bsec', bundle.sections, (s) =>
    sys.inspect({ t: 'bsec', runId: run.id, name: s.name }),
  )
  const repNav = useKbdList('ev-report', bundle.report, (r) =>
    sys.inspect({ t: 'report', runId: run.id, n: r.n }),
  )
  const maxDur = Math.max(...run.tests.map((x) => x.duration_ms), 1)

  return (
    <>
      <Pane id="ev-verify" area="verify" title="VERIFICATION" meta={`EXIT ${v.exit_code} · ${bundle.bundle_id}`}>
        <div className="rt-verify">
          <div className="rt-verify-state">
            <Big xl tone={verified ? 'green' : undefined} bloom={!!anim?.done}>
              {v.state}
            </Big>
            <div className="rt-dim">EXIT {v.exit_code} · {v.verified_at.replace('T', ' ')}</div>
            <button type="button" className="rt-btn" onClick={sys.triggerVerify} disabled={!!anim}>
              {anim ? `RE-RUNNING ${Math.min(anim.step, v.checks.length)}/${v.checks.length}…` : 'RE-VERIFY (MOCK)'}
            </button>
          </div>
          <div>
            <div className="rt-subsec">CHECKS · {v.checks.length}</div>
            <KbdRows
              paneId="ev-checks"
              items={v.checks}
              label="Verification checks"
              keyOf={(c) => c.name}
              onOpen={(c) => sys.inspect({ t: 'check', runId: run.id, name: c.name })}
              render={(c) => {
                const step = anim ? v.checks.indexOf(c) < anim.step : true
                if (!step) {
                  return (
                    <div className="rt-row-c rt-row--check">
                      <span className="rt-dim">···</span>
                      <span className="rt-dim">{c.name}</span>
                      <span className="rt-dim rt-ellip">{c.detail}</span>
                    </div>
                  )
                }
                return (
                  <div className="rt-row-c rt-row--check">
                    <span className={c.ok ? 'rt-green' : 'rt-red'}>{c.ok ? 'PASS' : 'FAIL'}</span>
                    <span className="rt-bright">{c.name}</span>
                    <span className="rt-ellip">{c.detail}</span>
                  </div>
                )
              }}
            />
          </div>
        </div>
        <div className="rt-sig">
          {bundle.signature.algorithm.toUpperCase()} · {bundle.signature.key_id.toUpperCase()} · SELF-ASSERTED (NO PIN)
        </div>
        <p className="rt-note rt-dim">{bundle.signature.key_trust}</p>
      </Pane>

      <Pane
        id="ev-files"
        area="files"
        title="FILES"
        meta={`${run.workspace.files.length} CHANGED · T1 OBSERVED`}
        onKey={fileNav.onPaneKey}
      >
        {run.workspace.files.length === 0 ? (
          <Empty>NO FILE CHANGES RECORDED.</Empty>
        ) : (
          <KbdRows
            paneId="ev-files"
            items={run.workspace.files}
            label="Changed files"
            keyOf={(f) => f.path}
            onOpen={(f) => sys.inspect({ t: 'file', runId: run.id, path: f.path })}
            render={(f) => (
              <div className="rt-row-c rt-row--file">
                <span className={f.status === 'created' ? 'rt-green' : f.status === 'deleted' ? 'rt-red' : 'rt-bright'}>
                  {f.status === 'created' ? '+' : f.status === 'deleted' ? '−' : 'M'}
                </span>
                <span className="rt-ellip">{f.path}</span>
                <span>
                  <span className="rt-green">+{f.additions}</span> <span className="rt-red">−{f.deletions}</span>
                </span>
                <ShaChip sha={f.sha256} k="file sha" />
              </div>
            )}
          />
        )}
      </Pane>

      <Pane
        id="ev-tests"
        area="tests"
        title="TESTS"
        meta={
          <>
            <Spark vals={run.tests.map((t) => t.duration_ms)} label="Test durations" />{' '}
            {bundle.observed_tests} OBSERVED · {bundle.asserted_tests} ASSERTED
          </>
        }
        onKey={testNav.onPaneKey}
      >
        {run.tests.length === 0 ? (
          <Empty>NO TEST ROWS.</Empty>
        ) : (
          <>
            <div className="rt-readouts rt-readouts--tests">
              <Readout
                n={String(bundle.observed_tests + bundle.asserted_tests).padStart(2, '0')}
                label="TESTS PASSED"
                tone="green"
              />
              <Readout
                n={String(run.tests.filter((t) => t.state === 'fail' && !t.name.startsWith('…')).length).padStart(2, '0')}
                label="FAILED / MISSING"
              />
              <Readout n={String(bundle.observed_tests).padStart(2, '0')} label="OBSERVED" />
              <Readout n={String(bundle.asserted_tests).padStart(2, '0')} label="ASSERTED*" />
            </div>
            <KbdRows
              paneId="ev-tests"
              items={run.tests}
              label="Test ledger"
              keyOf={(t, i) => `${t.name}-${i}`}
              onOpen={(t) => sys.inspect({ t: 'test', runId: run.id, name: t.name })}
              render={(t) => {
                const [bn] = barCells(t.duration_ms / maxDur, 10)
                return (
                  <div className="rt-row-c rt-row--test">
                    <span className={t.state === 'pass' ? 'rt-green' : 'rt-red'}>
                      {t.state.toUpperCase()}
                      {t.source === 'asserted' ? '*' : ''}
                    </span>
                    <span className="rt-dim">{fmtMs(t.duration_ms)}</span>
                    <span className={cx('rt-ellip', t.name.startsWith('…') && 'rt-dim')}>{t.name}</span>
                    <span title={`${fmtMs(t.duration_ms)} of max ${fmtMs(maxDur)}`}>
                      <Bar n={bn} w={10} />
                    </span>
                    <span className={t.source === 'asserted' ? 'rt-bright' : undefined}>{t.source.toUpperCase()}</span>
                  </div>
                )
              }}
            />
            <p className="rt-foot rt-dim">* OPERATOR-ASSERTED, NOT WITNESSED — RECORDED, NOT PROVEN.</p>
          </>
        )}
      </Pane>

      <Pane
        id="ev-bsec"
        area="bundle"
        title="BUNDLE"
        meta={bundle.bundle_id}
        onKey={secNav.onPaneKey}
      >
        <div className="rt-chain rt-chain--bundle" aria-label="Section hash chain">
          <span className="rt-chain-step">GENESIS</span>
          {bundle.sections.map((s) => (
            <Fragment key={s.name}>
              <span className="rt-chain-arrow" aria-hidden>
                →
              </span>
              <span className="rt-chain-step">{s.name}</span>
            </Fragment>
          ))}
          <span className="rt-chain-arrow" aria-hidden>
            →
          </span>
          <span className="rt-chain-step rt-chain-step--cur">chain_root</span>
        </div>
        <KbdRows
          paneId="ev-bsec"
          items={bundle.sections}
          label="Bundle sections"
          keyOf={(s) => s.name}
          onOpen={(s) => sys.inspect({ t: 'bsec', runId: run.id, name: s.name })}
          render={(s) => (
            <div className="rt-row-c rt-row--bsec">
              <span className="rt-bright">{s.name}</span>
              <span className="rt-dim">
                {s.rows} ROWS · {fmtBytes(s.bytes)}
              </span>
              <ShaChip sha={s.sha256} k="section sha" />
            </div>
          )}
        />
        <div className="rt-kv" style={{ marginTop: 8 }}>
          <span className="rt-k">CHAIN ROOT</span>
          <span className="rt-v">
            <ShaChip sha={bundle.chain_root} k="chain root" />
          </span>
          <span className="rt-k">SCHEMA</span>
          <span className="rt-v">{bundle.schema}</span>
          <span className="rt-k">CREATED</span>
          <span className="rt-v">{bundle.created_at.replace('T', ' ')}</span>
          <span className="rt-k">LOCATION</span>
          <span className="rt-v">{bundle.location}</span>
        </div>
      </Pane>

      <Pane id="ev-report" area="report" title="REPORT · 11 ITEMS" meta="§6.2 READOUT" onKey={repNav.onPaneKey}>
        <KbdRows
          paneId="ev-report"
          items={bundle.report}
          label="Report items"
          keyOf={(r) => String(r.n)}
          onOpen={(r) => sys.inspect({ t: 'report', runId: run.id, n: r.n })}
          render={(r) => (
            <div className="rt-row-c rt-row--rep">
              <span className="rt-faint">{String(r.n).padStart(2, '0')}</span>
              <div className="rt-min0">
                <div className="rt-dim">{r.label}</div>
                <div className="rt-ellip">{r.value}</div>
              </div>
            </div>
          )}
        />
      </Pane>

      <Pane
        id="ev-diff"
        area="diff"
        title="DIFF · UNIFIED"
        meta={run.workspace.git.dirty ? 'WORKTREE DIRTY · HEAD UNCHANGED' : 'CLEAN'}
      >
        {run.workspace.diff ? (
          <DiffBlock diff={run.workspace.diff} />
        ) : (
          <Empty>NO DIFF RECORDED.</Empty>
        )}
        <div className="rt-kv" style={{ marginTop: 8 }}>
          <span className="rt-k">GIT</span>
          <span className="rt-v">
            HEAD {run.workspace.git.head_after.slice(0, 10)}… · {run.workspace.git.commits} COMMITS ·{' '}
            {run.workspace.git.dirty ? 'WORKTREE DIRTY' : 'CLEAN'}
          </span>
        </div>
      </Pane>

      <InspectorPane />
    </>
  )
}

// ── runs without a bundle get an honest explanation, not a fake one ─────────

function NoBundleEvidence() {
  const sys = useRt()
  const run: Run = sys.run
  const reason: Record<Run['scenario'], string> = {
    denied: 'THE LINEAGE WAS BLOCKED BEFORE ANY EFFECT — NO EVIDENCE BUNDLE EXISTS. THE PROPOSALS ARE IN THE LEDGER; THE EFFECTS NEVER HAPPENED.',
    interrupted: 'THE LINEAGE WAS ROLLED BACK — COMPENSATION IS A NEW, SEPARATELY AUTHORIZED ACTION. NO BUNDLE WAS ATTESTED FOR THE INTERRUPTED WORK (SEE F4).',
    unknown: 'OUTCOME UNKNOWN — PARKED FOR A HUMAN DECISION (SEE F4). NO BUNDLE CAN BE ATTESTED UNTIL THE WORKSPACE IS RESOLVED.',
    incomplete: '',
    primary: '',
  }
  return (
    <>
      <Pane id="ev-verify" area="verify" title="VERIFICATION" meta={run.id.toUpperCase()}>
        <Big>NO BUNDLE</Big>
        <p>{reason[run.scenario] || 'NO ATTESTED BUNDLE FOR THIS RUN.'}</p>
        <p className="rt-note rt-dim">{run.caveat}</p>
        <p className="rt-note rt-dim">THE VERIFY COMMAND HAS NOTHING TO CHECK HERE.</p>
      </Pane>
      <Pane id="ev-files" area="files" title="FILES · T1 OBSERVED" meta={`${run.workspace.files.length} CHANGED`}>
        {run.workspace.files.length ? (
          <div className="rt-rows">
            {run.workspace.files.map((f) => (
              <div key={f.path} className="rt-row rt-row--file">
                <span className={f.status === 'created' ? 'rt-green' : f.status === 'deleted' ? 'rt-red' : 'rt-bright'}>
                  {f.status === 'created' ? '+' : f.status === 'deleted' ? '−' : 'M'}
                </span>
                <span className="rt-ellip">{f.path}</span>
                <span>
                  <span className="rt-green">+{f.additions}</span> <span className="rt-red">−{f.deletions}</span>
                </span>
                <ShaChip sha={f.sha256} k="file sha" />
              </div>
            ))}
          </div>
        ) : (
          <Empty>NO FILE CHANGES RECORDED — THE PROXY SAID NO BEFORE ANY WRITE.</Empty>
        )}
      </Pane>
      {run.workspace.diff && (
        <Pane id="ev-diff" area="diff" title="DIFF · UNIFIED">
          <DiffBlock diff={run.workspace.diff} />
        </Pane>
      )}
      {run.tests.length > 0 && (
        <Pane id="ev-tests" area="tests" title="TESTS">
          <div className="rt-rows">
            {run.tests.map((t, i) => (
              <div key={i} className="rt-row rt-row--test">
                <span className={t.state === 'pass' ? 'rt-green' : 'rt-red'}>
                  {t.state.toUpperCase()}
                  {t.source === 'asserted' ? '*' : ''}
                </span>
                <span className="rt-dim">{fmtMs(t.duration_ms)}</span>
                <span className="rt-ellip">{t.name}</span>
                <span>{t.source.toUpperCase()}</span>
              </div>
            ))}
          </div>
          <p className="rt-foot rt-dim">* OPERATOR-ASSERTED, NOT WITNESSED.</p>
        </Pane>
      )}
      <InspectorPane />
    </>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// F4 · RECOVERY — run-c447a1 as a SYSTEM LOG pane set (crash, drift,
// checkpoints, reconciliation, compensation) and run-5b6f30 as the
// UNKNOWN case: outcome readout in amber (never red), the decision note,
// three bracket-buttons and the decision log.
// ─────────────────────────────────────────────────────────────────────────────

import { RUNS, getRun } from '../../data/scenario'
import { fmtT, useRt } from './shared'
import { Big, Empty, Pane, ShaChip, Tag } from './ui'
import { InspectorPane } from './inspector'

const sysRun = getRun('run-c447a1') ?? RUNS[2]
const unkRun = getRun('run-5b6f30') ?? RUNS[4]

export function SectionRecovery() {
  const rt = useRt()
  const rec = sysRun.recovery
  const unk = unkRun.recovery

  return (
    <>
      <div className="rt-col" style={{ gridArea: 'syslog' }}>
        <Pane id="rc-crash" title={`SYSTEM LOG · ${sysRun.id.toUpperCase()}`} meta={sysRun.label}>
          {rec && (
            <>
              <Big tone="red">
                CRASH: {rec.crash.state.toUpperCase()}
                {rec.crash.killed_reason ? ` (${rec.crash.killed_reason.toUpperCase()})` : rec.crash.signal ? ` (${rec.crash.signal})` : ''}
              </Big>
              <div className="rt-dim">
                {fmtT(rec.crash.at)} · INTERRUPTION: {rec.interruption.toUpperCase()} · OUTCOME: {rec.outcome}
              </div>
              <p className="rt-note rt-dim">{rec.crash.note}</p>
            </>
          )}
        </Pane>

        <Pane id="rc-drift" title="WORKSPACE DRIFT" meta={rec ? `${rec.workspace_drift.length} PATHS` : '—'}>
          {rec && rec.workspace_drift.length > 0 ? (
            rec.workspace_drift.map((d, i) => (
              <div key={i} className="rt-drift">
                <span className="rt-faint">▸ </span>
                {d}
              </div>
            ))
          ) : (
            <Empty>NO DRIFT RECORDED.</Empty>
          )}
        </Pane>

        <Pane id="rc-ck" title="CHECKPOINTS" meta={rec ? `${rec.checkpoints.length} TAKEN` : '—'}>
          <div className="rt-rows">
            {(rec?.checkpoints ?? []).map((cp) => (
              <div key={cp.id} className="rt-row rt-row--ck">
                <span className="rt-bright">{cp.id.toUpperCase()}</span>
                <span className="rt-dim">{fmtT(cp.at)}</span>
                <span>{cp.files} FILES</span>
                <span className="rt-dim rt-ellip">{cp.note}</span>
                <ShaChip sha={cp.manifest_hash} k="manifest hash" />
              </div>
            ))}
          </div>
        </Pane>

        <Pane id="rc-rec" title="RECONCILIATION" meta="BOOT RECOVERY SWEEP">
          <ol className="rt-num">
            {(rec?.reconciliation ?? []).map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
          {rec && <p className="rt-note rt-dim">{rec.decision_note}</p>}
        </Pane>

        <Pane id="rc-comp" title="COMPENSATION" meta="NEW, SEPARATELY AUTHORIZED">
          {rec?.compensation ? (
            <>
              {rec.compensation.actions.map((a, i) => (
                <div key={i} className="rt-comp">
                  <span className="rt-ellip">{a}</span>
                  <Tag tone="green">[{rec.compensation!.statuses[i].toUpperCase()}]</Tag>
                </div>
              ))}
              <p className="rt-note rt-dim">
                ROLLBACK IS NOT UNDO — COMPENSATION IS A NEW, SEPARATELY AUTHORIZED ACTION. CANCELING EXECUTION NEVER
                UNDOES EXTERNAL EFFECTS.
              </p>
            </>
          ) : (
            <Empty>NO COMPENSATION AUTHORED.</Empty>
          )}
        </Pane>
      </div>

      <div className="rt-col" style={{ gridArea: 'unknown' }}>
        <Pane id="rc-unk" title={`UNKNOWN OUTCOME · ${unkRun.id.toUpperCase()}`} meta="PARKED FOR HUMAN">
          {unk && (
            <>
              <Big>OUTCOME: UNKNOWN</Big>
              <p className="rt-flagline">UNKNOWN IS NOT FAILURE</p>
              <div className="rt-kv">
                <span className="rt-k">CRASH</span>
                <span className="rt-v">
                  {unk.crash.state.toUpperCase()}
                  {unk.crash.signal ? ` (${unk.crash.signal})` : ''}
                </span>
                <span className="rt-k">INTERRUPTION</span>
                <span className="rt-v">{unk.interruption.toUpperCase()}</span>
                <span className="rt-k">WORKSPACE DRIFT</span>
                <span className="rt-v">{unk.workspace_drift.length} PATHS — STAGING DB CHANGED AFTER CKPT-1</span>
                <span className="rt-k">OUTCOME</span>
                <span className="rt-v rt-bright">{unk.outcome}</span>
              </div>
              <p className="rt-note rt-dim">{unk.decision_note}</p>
              <div className="rt-btnrow">
                <button type="button" className="rt-btn" onClick={() => rt.decide('INSPECT WORKSPACE')}>
                  INSPECT WORKSPACE
                </button>
                <button type="button" className="rt-btn" onClick={() => rt.decide('DISCARD WORKSPACE')}>
                  DISCARD WORKSPACE
                </button>
                <button type="button" className="rt-btn" onClick={() => rt.decide('ESCALATE')}>
                  ESCALATE
                </button>
              </div>
              <p className="rt-note rt-dim">
                {rt.decisions.length > 0
                  ? `LAST DECISION · ${rt.decisions[rt.decisions.length - 1].kind} AT ${fmtT(rt.decisions[rt.decisions.length - 1].at)} (MOCK)`
                  : 'NO DECISION RECORDED — NOTHING RE-RUNS UNTIL A HUMAN DECIDES. A CRASH MUST NOT SILENTLY BECOME CONSENT.'}
              </p>
            </>
          )}
        </Pane>

        <Pane id="rc-dec" title="DECISION LOG" meta={`${rt.decisions.length} ENTRIES · MOCK`}>
          {rt.decisions.length === 0 ? (
            <Empty>NO DECISIONS RECORDED — USE THE BUTTONS ABOVE, OR: DECIDE INSPECT|DISCARD|ESCALATE.</Empty>
          ) : (
            <div className="rt-rows">
              {rt.decisions.map((d, i) => (
                <div key={i} className="rt-row rt-row--dec">
                  <span className="rt-dim">{fmtT(d.at)}</span>
                  <span className="rt-bright">{d.kind}</span>
                  <span className="rt-dim rt-ellip">
                    {d.by} · MOCK — NO RUNTIME EFFECT
                  </span>
                </div>
              ))}
            </div>
          )}
        </Pane>
      </div>

      <InspectorPane />
    </>
  )
}

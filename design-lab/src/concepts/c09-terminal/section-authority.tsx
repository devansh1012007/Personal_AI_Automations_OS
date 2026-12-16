// ─────────────────────────────────────────────────────────────────────────────
// F5 · AUTHORITY — mandates for every run (inferred basis called out),
// the workspace_write permission table, run-91bd0e's denied proposals
// (quoted commands, risk bars, journaled-before-decision), and the
// approvals pane fed by the APPROVE / CHANGES command flow.
// ─────────────────────────────────────────────────────────────────────────────

import { RUNS, getRun } from '../../data/scenario'
import { combinedApprovals, useRt } from './shared'
import type { ApprovalView } from './shared'
import { Empty, KbdRows, Pane, Risk, Tag, useKbdList } from './ui'
import { InspectorPane } from './inspector'

const deniedRun = getRun('run-91bd0e') ?? RUNS[1]

const GRANTS: Array<[string, 'GRANTED' | 'GATE' | 'DENIED', string]> = [
  ['PERM_SANDBOX_RUN', 'GRANTED', 'execution inside the workspace jail'],
  ['PERM_WRITE_HOT', 'GRANTED', 'workspace-relative · pre-digest journaled'],
  ['PERM_WRITE_COLD', 'GRANTED', 'workspace-relative writes'],
  ['PERM_SCHEMA_MIGRATE', 'GATE', 'human gate under ask_on_sensitive — run-5b6f30 dry-run only'],
  ['PERM_NET_EGRESS', 'DENIED', 'blocked 2026-12-11 · run-91bd0e (risk 0.92)'],
  ['PERM_FILE_DELETE', 'DENIED', 'unqualified delete rule ADR-0035 · run-91bd0e'],
  ['PERM_SECRET_READ', 'DENIED', '.env read chained with egress — blocked'],
  ['PERM_EXTERNAL_WRITE', 'DENIED', 'outside the workspace jail'],
  ['PERM_MODEL_ESCALATE', 'DENIED', 'no model may widen its own authority'],
  ['PERM_CROSS_SESSION_READ', 'DENIED', 'session isolation'],
]

export function SectionAuthority() {
  const sys = useRt()
  const run = sys.run

  const mandNav = useKbdList('au-mand', RUNS, (r) => sys.inspect({ t: 'mandate', runId: r.id }))
  const denNav = useKbdList('au-den', deniedRun.policy, (p) =>
    sys.inspect({ t: 'policy', runId: deniedRun.id, polId: p.id }),
  )

  const combined: ApprovalView[] = combinedApprovals(run, sys.approvals)
  const apprNav = useKbdList('au-appr', combined, (a) => sys.inspect({ t: 'approval', entry: a }))

  return (
    <>
      <Pane id="au-mand" area="mandates" title="MANDATES · ALL RUNS" meta={`${RUNS.length} LINEAGES`} onKey={mandNav.onPaneKey}>
        <KbdRows
          paneId="au-mand"
          items={RUNS}
          label="Mandates"
          keyOf={(r) => r.id}
          onOpen={(r) => sys.inspect({ t: 'mandate', runId: r.id })}
          render={(r) => (
            <div className="rt-row-c rt-row--mand">
              <span className="rt-bright">{r.mandate.id}</span>
              <span>{r.mandate.basis.toUpperCase()}</span>
              <span className="rt-ellip">
                <b className="rt-bright">{r.id}</b> · {r.label}
              </span>
              <span className="rt-dim rt-ellip">
                {r.mandate.requester_asserted.id} · {r.mandate.policy.profile}
              </span>
              {r.mandate.basis !== 'explicit' && (
                <span className="rt-warn">△ BASIS: INFERRED — NO AUTHORITY WAS RECORDED</span>
              )}
            </div>
          )}
        />
      </Pane>

      <Pane id="au-perm" area="permissions" title="PERMISSIONS · workspace_write" meta="DETERMINISTIC TABLE">
        <div className="rt-rows">
          {GRANTS.map(([perm, st, note]) => (
            <div key={perm} className="rt-row rt-row--perm">
              <span>{perm}</span>
              <span className={st === 'GRANTED' ? 'rt-green' : st === 'GATE' ? 'rt-bright' : 'rt-dim'}>
                {st === 'GATE' ? 'HUMAN GATE' : st === 'DENIED' ? 'NOT GRANTED' : 'GRANTED'}
              </span>
              <span className="rt-dim rt-ellip">{note}</span>
            </div>
          ))}
        </div>
        <p className="rt-foot rt-dim">
          A MODEL CAN BE ARGUED INTO YES — THIS TABLE CANNOT. EVERY PROPOSAL IS JOURNALED BEFORE ITS DECISION.
        </p>
      </Pane>

      <Pane
        id="au-den"
        area="denied"
        title="DENIED PROPOSALS"
        meta={`${deniedRun.id.toUpperCase()} · ${deniedRun.policy.length} BLOCKED`}
        onKey={denNav.onPaneKey}
      >
        <KbdRows
          paneId="au-den"
          items={deniedRun.policy}
          label="Denied proposals"
          keyOf={(p) => p.id}
          onOpen={(p) => sys.inspect({ t: 'policy', runId: deniedRun.id, polId: p.id })}
          render={(p) => (
            <div className="rt-row-c rt-row--den">
              <div className="rt-dencol">
                <span className="rt-red">{p.decision}</span>
                <span className="rt-bright">{p.permission}</span>
                <Tag>JOURNALED BEFORE DECISION</Tag>
              </div>
              <div className="rt-quote">▸ {p.proposed}</div>
              <div>
                <Risk v={p.risk_score} />{' '}
                {p.anti_goal_match && <span className="rt-red">ANTI-GOAL: {p.anti_goal_match.toUpperCase()}</span>}
              </div>
              <div className="rt-dim">{p.reason}</div>
            </div>
          )}
        />
      </Pane>

      <Pane
        id="au-appr"
        area="approvals"
        title="APPROVALS"
        meta={`FOR ${run.id.toUpperCase()}`}
        onKey={apprNav.onPaneKey}
      >
        {combined.length === 0 ? (
          <Empty>NO APPROVALS RECORDED FOR {run.id.toUpperCase()} — TYPE: APPROVE [NOTE] OR CHANGES [NOTE].</Empty>
        ) : (
          <KbdRows
            paneId="au-appr"
            items={combined}
            label="Approvals"
            keyOf={(a, i) => `${a.at}-${i}`}
            onOpen={(a) => sys.inspect({ t: 'approval', entry: a })}
            render={(a) => (
              <div className="rt-row-c rt-row--appr">
                <span
                  className={
                    a.decision === 'approved' ? 'rt-green' : a.decision === 'rejected' ? 'rt-red' : 'rt-bright'
                  }
                >
                  {a.decision === 'approved'
                    ? 'APPROVED'
                    : a.decision === 'changes_requested'
                      ? 'CHANGES REQUESTED'
                      : 'REJECTED'}
                </span>
                <span className="rt-ellip">
                  {a.approver} <span className="rt-dim">(ASSERTED)</span>
                </span>
                <span className="rt-dim">{a.at.replace('T', ' ')}</span>
                <span className="rt-dim rt-ellip">
                  {a.note} {a.session && <Tag tone="bright">SESSION · MOCK</Tag>}
                </span>
              </div>
            )}
          />
        )}
        <p className="rt-foot rt-dim">APPROVER IDENTITY IS ASSERTED, NEVER AUTHENTICATED.</p>
      </Pane>

      <InspectorPane />
    </>
  )
}

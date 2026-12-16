// ─────────────────────────────────────────────────────────────────────────────
// Concept 13 · Bento Grid OS — Area 5 “House Rules” (Authority)
// Rules you can flip: every policy decision on a 3D tile, the mandate that
// started it, the approvals that were asserted — and the deterministic-vs-
// model story this runtime hangs on, told prominently, not in a footnote.
// ─────────────────────────────────────────────────────────────────────────────

import type { PolicyDecisionRecord, Run } from '../../data/types'
import { AGENTS, PRODUCT, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import {
  AreaHead,
  FlipTile,
  Row,
  StatusWord,
  Tile,
  fmtClock,
  fmtInt,
  fmtTime,
  trunc,
  useBt,
} from './ui'

const ALL_DECISIONS: { run: Run; d: PolicyDecisionRecord }[] = RUNS.flatMap((run) =>
  run.policy.map((d) => ({ run, d })),
)

export function AuthorityArea() {
  const { announce, openSheet } = useBt()
  const approvals = primaryRun.bundle?.approvals ?? []
  const modelAgents = AGENTS.filter((a) => a.kind === 'model')
  const policyAgent = AGENTS.find((a) => a.kind === 'deterministic')
  const observer = AGENTS.find((a) => a.kind === 'observer')

  return (
    <div>
      <AreaHead
        num="05"
        kicker="Authority"
        title="House Rules"
        lead={
          <>
            Authority here is a table, not a temperament. Flip any rule tile to
            read the exact text the runtime applied — models propose, the rule
            table decides, and every verdict was journalled before it existed.
          </>
        }
      />

      <div className="bt-grid">
        {/* ── The story, told prominently ──────────────────────────────── */}
        <Tile label="Who decides" span={6} className="bt-tile--story">
          <div className="bt-story">
            <div className="bt-story-side">
              <p className="bt-story-head">Models propose</p>
              {modelAgents.map((a) => (
                <p key={a.role} className="bt-story-row">
                  <span className={`bt-kind bt-kind--${a.kind}`}>{a.kind}</span> {a.role}
                </p>
              ))}
              <p className="bt-story-sub">
                Composes plans and routes steps — proposes, never decides.
              </p>
            </div>
            <div className="bt-story-vs" aria-hidden="true">
              vs
            </div>
            <div className="bt-story-side bt-story-side--rule">
              <p className="bt-story-head">The rule table decides</p>
              <p className="bt-story-row">
                <span className="bt-kind bt-kind--deterministic">deterministic</span>{' '}
                {policyAgent?.role}
              </p>
              <p className="bt-story-quote">“{policyAgent?.description}”</p>
            </div>
            <div className="bt-story-side bt-story-side--obs">
              <p className="bt-story-head">Observers watch</p>
              <p className="bt-story-row">
                <span className="bt-kind bt-kind--observer">observer</span> {observer?.role}
              </p>
              <p className="bt-story-sub">{observer?.description}</p>
            </div>
          </div>
        </Tile>

        {/* ── Mandate M-0421 ───────────────────────────────────────────── */}
        <Tile
          label={`Mandate ${primaryRun.mandate.id}`}
          span={3}
          onMore={() =>
            openSheet({
              kicker: 'Mandate — the authority trail',
              title: primaryRun.mandate.id,
              blocks: [
                {
                  kind: 'kv',
                  rows: [
                    ['Requester (asserted)', `${primaryRun.mandate.requester_asserted.kind} · ${primaryRun.mandate.requester_asserted.id}`],
                    ['Basis', primaryRun.mandate.basis],
                    ['Identity assurance', primaryRun.mandate.identity_assurance],
                    ['Policy profile', primaryRun.mandate.policy.profile],
                    ['Policy sha256', <span className="bt-mono">{primaryRun.mandate.policy.sha256}</span>],
                    ['Workspace', <span className="bt-mono">{primaryRun.mandate.scope.workspace}</span>],
                    ['Permission mode', primaryRun.mandate.scope.permission_mode],
                    ['Budget', `${fmtInt(primaryRun.mandate.scope.budget.tokens)} tokens · ${primaryRun.mandate.scope.budget.wall_clock_minutes} min`],
                  ],
                },
                { kind: 'note', text: 'Explicit basis: the requester asked for this. The identity itself is asserted, never authenticated — v0 honesty.' },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          <div className="bt-kvs">
            <Row k="requester">{primaryRun.mandate.requester_asserted.id}</Row>
            <Row k="basis">{primaryRun.mandate.basis}</Row>
            <Row k="profile">{primaryRun.mandate.policy.label}</Row>
            <Row k="workspace" mono>
              {primaryRun.mandate.scope.workspace}
            </Row>
            <Row k="budget" mono>
              {fmtInt(primaryRun.mandate.scope.budget.tokens)} tok · {primaryRun.mandate.scope.budget.wall_clock_minutes}m
            </Row>
          </div>
        </Tile>

        {/* ── Approvals ────────────────────────────────────────────────── */}
        <Tile
          label="Approvals"
          span={3}
          onMore={() =>
            openSheet({
              kicker: 'Approvals — asserted, recorded',
              title: primaryRun.id,
              blocks: [
                {
                  kind: 'list',
                  title: `${approvals.length} approval${approvals.length === 1 ? '' : 's'} · 0 denials`,
                  items: approvals.map((a, i) => (
                    <span key={i}>
                      <StatusWord word={a.decision} /> · {a.approver_asserted.kind} {a.approver_asserted.id} — {a.note}
                      <span className="bt-mono"> · {fmtTime(a.recorded_at)}</span>
                    </span>
                  )),
                },
                { kind: 'note', text: 'The approver identity is asserted, not authenticated — recorded as such.' },
              ],
              foot: 'Mock data — no runtime connected.',
            })
          }
        >
          {approvals.length > 0 ? (
            <ul className="bt-rows">
              {approvals.map((a, i) => (
                <li key={i} className="bt-rows-li">
                  <span className="bt-rows-main">
                    <StatusWord word={a.decision} /> {a.approver_asserted.id}
                  </span>
                  <span className="bt-rows-dim bt-mono">{fmtClock(a.recorded_at)}</span>
                </li>
              ))}
              <li className="bt-rows-li">
                <span className="bt-rows-main">denials in this run</span>
                <span className="bt-rows-dim bt-mono">0</span>
              </li>
            </ul>
          ) : (
            <p className="bt-tile-note">No approvals recorded.</p>
          )}
        </Tile>

        {/* ── Every policy decision as a flip tile ─────────────────────── */}
        {ALL_DECISIONS.map(({ run, d }) => (
          <FlipTile
            key={d.id}
            label={d.permission}
            span={2}
            front={
              <span className="bt-rule-front">
                <StatusWord word={d.decision === 'STATUS_APPROVED' ? 'approved' : 'blocked'} big />
                <span className="bt-rule-risk bt-mono">risk {d.risk_score.toFixed(2)}</span>
                <span className="bt-rule-run bt-mono">{run.id}</span>
                <span className="bt-flip-hint">tap to read the rule</span>
              </span>
            }
            back={
              <span className="bt-rule-back">
                <span className="bt-flip-quote">“{d.reason}”</span>
                {d.anti_goal_match != null && (
                  <span className="bt-rule-anti">anti-goal: {d.anti_goal_match}</span>
                )}
                <span className="bt-rule-meta bt-mono">
                  {fmtClock(d.at)} · proposed “{trunc(d.proposed, 42)}”
                </span>
                <span className="bt-journalled">journalled before decision</span>
              </span>
            }
            onFlip={(f) =>
              announce(
                f
                  ? `Rule tile flipped — ${d.permission} on ${run.id}: ${d.decision === 'STATUS_APPROVED' ? 'approved' : 'blocked'} at risk ${d.risk_score.toFixed(2)}`
                  : 'Rule tile flipped back',
              )
            }
          />
        ))}

        {/* ── Principles as flip tiles ─────────────────────────────────── */}
        <FlipTile
          label="Principle"
          span={2}
          front={
            <span className="bt-rule-front">
              <span className="bt-rule-big">The ledger is truth.</span>
              <span className="bt-flip-hint">tap to read it whole</span>
            </span>
          }
          back={
            <span className="bt-rule-back">
              <span className="bt-flip-quote">“{PRODUCT.principle}”</span>
              <span className="bt-rule-meta">product principle · v{PRODUCT.version}</span>
            </span>
          }
          onFlip={(f) => announce(f ? 'Principle flipped — the full product principle' : 'Principle flipped back')}
        />
        <FlipTile
          label="Principle"
          span={2}
          front={
            <span className="bt-rule-front">
              <span className="bt-rule-big">Trust the work, not the summary.</span>
              <span className="bt-flip-hint">tap for the slogan&apos;s source</span>
            </span>
          }
          back={
            <span className="bt-rule-back">
              <span className="bt-flip-quote">“{PRODUCT.tagline}”</span>
              <span className="bt-rule-meta">{PRODUCT.full}</span>
            </span>
          }
          onFlip={(f) => announce(f ? 'Principle flipped — the product tagline' : 'Principle flipped back')}
        />
        <FlipTile
          label="Principle"
          span={2}
          front={
            <span className="bt-rule-front">
              <span className="bt-rule-big">A signature is not an identity.</span>
              <span className="bt-flip-hint">tap for the trust note</span>
            </span>
          }
          back={
            <span className="bt-rule-back">
              <span className="bt-flip-quote">“{TRUST_NOTES[2].body}”</span>
              <span className="bt-rule-meta">trust note {TRUST_NOTES[2].id}</span>
            </span>
          }
          onFlip={(f) => announce(f ? 'Principle flipped — signature vs identity' : 'Principle flipped back')}
        />

        {/* ── Trust notes — a stack of quiet tiles ─────────────────────── */}
        {TRUST_NOTES.map((n) => (
          <Tile key={n.id} label={n.headline} span={3} className="bt-tile--quiet">
            <p className="bt-note-body">{n.body}</p>
          </Tile>
        ))}
      </div>
    </div>
  )
}

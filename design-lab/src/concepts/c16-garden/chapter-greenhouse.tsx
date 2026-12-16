// ─────────────────────────────────────────────────────────────────────────────
// Concept 16 · Greenhouse — the overview bench
// Every planting on one bench: five runs as plants at their growth stage,
// three plots (workspaces), four gardeners (agents), and the amber
// "needs the gardener" queue. Pruning is not failure — it is the trellis
// doing its job.
// ─────────────────────────────────────────────────────────────────────────────

import type { AgentInfo, AttentionItem, Run, WorkspaceInfo } from '../../data/types'
import { AGENTS, ATTENTION, RUNS, WORKSPACES } from '../../data/scenario'
import {
  PlantGlyph,
  Scroll,
  Tag,
  statusToneFine,
  statusWord,
  useGh,
  verificationOf,
  STAGE_WORD,
} from './ui'

const SEVERITY_WORD: Record<AttentionItem['severity'], string> = {
  critical: 'needs the gardener now',
  warning: 'needs the gardener',
  info: 'gardener informed',
}

function AttentionRow({ item }: { item: AttentionItem }) {
  const { openRun } = useGh()
  return (
    <li className="gh-attention-item">
      <span className="gh-attention-when">{item.at.slice(0, 16).replace('T', ' ')}Z</span>
      <div className="gh-attention-body">
        <p className="gh-attention-item-title">
          <span className={`gh-chip gh-chip--${item.severity === 'critical' ? 'amber' : item.severity === 'warning' ? 'assert' : 'obs'}`}>
            {SEVERITY_WORD[item.severity]}
          </span>{' '}
          {item.title}
        </p>
        <p>{item.detail}</p>
      </div>
      {item.run_id && (
        <button
          type="button"
          className="gh-attention-link"
          onClick={() => openRun(item.run_id as string, 'beds')}
        >
          walk to this bed →
        </button>
      )}
    </li>
  )
}

function PlantingCard({ run }: { run: Run }) {
  const { openRun } = useGh()
  const tone = statusToneFine(run.status)
  return (
    <li>
      <button type="button" className="gh-plantcard" onClick={() => openRun(run.id, 'beds')}>
        <PlantGlyph scenario={run.scenario} className="gh-plantcard-art" />
        <span className="gh-plantcard-head">
          <Tag tone={tone === 'wilt' ? 'clay' : tone}>{run.id}</Tag>
          <span className={`gh-statusword gh-statusword--${tone === 'wilt' ? 'clay' : tone}`}>
            {statusWord(run.status)}
          </span>
        </span>
        <span className="gh-plantcard-stage">{STAGE_WORD[run.scenario]}</span>
        <span className="gh-plantcard-goal">{run.task.goal}</span>
        <span className="gh-plantcard-caveat">{run.caveat}</span>
        <span className="gh-tag">{verificationOf(run)}</span>
      </button>
    </li>
  )
}

function PlotTile({ ws }: { ws: WorkspaceInfo }) {
  return (
    <div className="gh-plot">
      <h3 className="gh-h3">{ws.label}</h3>
      <Tag>{ws.path}</Tag>
      <ul className="gh-plot-kv">
        <li>
          <span>plantings</span>
          <span>{ws.runs}</span>
        </li>
        <li>
          <span>open attention</span>
          <span>{ws.open_attention}</span>
        </li>
        <li>
          <span>last tended</span>
          <span>{ws.last_activity.slice(0, 16).replace('T', ' ')}Z</span>
        </li>
      </ul>
    </div>
  )
}

const KIND_CHIP: Record<AgentInfo['kind'], string> = {
  model: 'gh-chip--model',
  deterministic: 'gh-chip--det',
  observer: 'gh-chip--obs',
}

function GardenerRow({ agent }: { agent: AgentInfo }) {
  return (
    <li className="gh-gardener">
      <span className="gh-gardener-role">{agent.role}</span>
      <span className={`gh-chip ${KIND_CHIP[agent.kind]}`}>{agent.kind}</span>
      <p>{agent.description}</p>
    </li>
  )
}

export function GreenhouseArea() {
  const top = ATTENTION.slice(0, 3)
  const rest = ATTENTION.slice(3)
  return (
    <div>
      <header style={{ marginBottom: 'var(--gh-s5)' }}>
        <p className="gh-kicker">Bed 01 · the whole bench</p>
        <h1 className="gh-h1">The Greenhouse</h1>
        <p className="gh-lead">
          Five plantings this season, each grown from a mandate seed under the same trellis.
          One is in flower, one was pruned at the gate, one is a transplant with a new
          lineage tag, one is wilting where the observer could not see, and one is a bud
          that has not opened. Trust the work, not the summary.
        </p>
      </header>

      {/* Needs the gardener — amber, the one loud panel */}
      <section className="gh-attention" aria-labelledby="gh-att-h">
        <div className="gh-attention-head">
          <h2 className="gh-attention-title" id="gh-att-h">
            Needs the gardener
          </h2>
          <span className="gh-tag gh-tag--amber">attention queue · top 3</span>
        </div>
        <ul className="gh-attention-list">
          {top.map((item) => (
            <AttentionRow key={item.id} item={item} />
          ))}
        </ul>
        {rest.length > 0 && (
          <p className="gh-note">
            {rest.length} older note{rest.length > 1 ? 's' : ''} on the bench —{' '}
            {rest.map((r) => r.run_id).join(', ')}: policy block, journaled before its
            decision.
          </p>
        )}
      </section>

      {/* The bench of plantings */}
      <section aria-labelledby="gh-bench-h">
        <div className="gh-panel-head" style={{ margin: '0 0 var(--gh-s4)' }}>
          <h2 className="gh-h2" id="gh-bench-h">
            The bench — five plantings
          </h2>
          <p className="gh-panel-sub">Select a planting to walk to its bed.</p>
        </div>
        <ul className="gh-bench">{RUNS.map((run) => <PlantingCard key={run.id} run={run} />)}</ul>
      </section>

      {/* The plots */}
      <section className="gh-panel" style={{ marginTop: 'var(--gh-s4)' }} aria-labelledby="gh-plots-h">
        <div className="gh-panel-head">
          <h2 className="gh-h2" id="gh-plots-h">
            The plots — three beds under glass
          </h2>
          <p className="gh-panel-sub">Workspaces, tilled and jailed.</p>
        </div>
        <div className="gh-plots">
          {WORKSPACES.map((ws) => (
            <PlotTile key={ws.path} ws={ws} />
          ))}
        </div>
      </section>

      {/* The gardeners */}
      <section className="gh-panel" style={{ marginTop: 'var(--gh-s4)' }} aria-labelledby="gh-gardeners-h">
        <div className="gh-panel-head">
          <h2 className="gh-h2" id="gh-gardeners-h">
            The gardeners — four pairs of hands
          </h2>
          <p className="gh-panel-sub">
            Models propose. The deterministic table decides. The observer watches from
            outside the harness.
          </p>
        </div>
        <Scroll label="Gardeners — agent roles and kinds">
          <ul className="gh-gardeners">
            {AGENTS.map((a) => (
              <GardenerRow key={a.role} agent={a} />
            ))}
          </ul>
        </Scroll>
      </section>
    </div>
  )
}

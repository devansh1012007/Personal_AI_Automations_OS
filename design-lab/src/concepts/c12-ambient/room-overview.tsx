// ─────────────────────────────────────────────────────────────────────────────
// Concept 12 · Ambient Agent — THE ROOM (overview)
//
// The signature surface: a paused clock, a breathing presence orb, one
// sentence of state — then a dim periphery field that brightens as you
// approach (hover / focus), and the single loud element: the amber
// attention queue, never more than three items.
// ─────────────────────────────────────────────────────────────────────────────

import { AGENTS, ATTENTION, RUNS, TRUST_NOTES, WORKSPACES } from '../../data/scenario'
import type { AgentInfo, Run, WorkspaceInfo } from '../../data/types'
import {
  ClockDial,
  NOW_DATE,
  NOW_ISO,
  fmtClock,
  fmtStamp,
  rankAttention,
  statusWord,
  useAm,
} from './ui'

const NUM_WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven'] as const

function numWord(n: number): string {
  return NUM_WORDS[n] ?? String(n)
}

// ── Periphery tiles ─────────────────────────────────────────────────────────

function RunTile({ run }: { run: Run }) {
  const sys = useAm()
  return (
    <button
      type="button"
      className={`am-tile${run.status === 'unknown' ? ' am-tile--await' : ''}`}
      onClick={() => sys.openRun(run.id, 'wall')}
    >
      <span className="am-tile-kind">run · {statusWord(run)}</span>
      <span className="am-tile-name">{run.label}</span>
      <span className="am-tile-id">{run.id}</span>
      <span className="am-tile-more">{run.caveat}</span>
    </button>
  )
}

function AgentTile({ agent }: { agent: AgentInfo }) {
  const sys = useAm()
  return (
    <button
      type="button"
      className="am-tile"
      onClick={() => {
        sys.goRoom('rules')
        sys.announce(`${agent.role} — described on the house rules wall`)
      }}
    >
      <span className="am-tile-kind">agent · {agent.kind}</span>
      <span className="am-tile-name">{agent.role}</span>
      <span className="am-tile-id">proposes, never decides</span>
      <span className="am-tile-more">{agent.description}</span>
    </button>
  )
}

function WorkspaceTile({ ws }: { ws: WorkspaceInfo }) {
  const sys = useAm()
  return (
    <button
      type="button"
      className="am-tile"
      onClick={() => {
        sys.goRoom('wall')
        sys.announce(`${ws.label} — its runs hang on the wall`)
      }}
    >
      <span className="am-tile-kind">
        workspace{ws.open_attention > 0 ? ` · ${ws.open_attention} open attention` : ''}
      </span>
      <span className="am-tile-name">{ws.label}</span>
      <span className="am-tile-id">{ws.path}</span>
      <span className="am-tile-more">
        {ws.runs} {ws.runs === 1 ? 'run' : 'runs'} · last activity {fmtStamp(ws.last_activity)}
      </span>
    </button>
  )
}

function RulesTile() {
  const sys = useAm()
  return (
    <button
      type="button"
      className="am-tile"
      onClick={() => {
        sys.goRoom('rules')
        sys.announce('House rules — mandates, the table, the sandbox')
      }}
    >
      <span className="am-tile-kind">the house rules</span>
      <span className="am-tile-name">The table decides</span>
      <span className="am-tile-id">
        {RUNS.length} mandates · {TRUST_NOTES.length} margin notes
      </span>
      <span className="am-tile-more">
        a model can be argued into yes; the table cannot
      </span>
    </button>
  )
}

// ── The attention queue — the single loud element ───────────────────────────

function QueueItem({ item }: { item: (typeof ATTENTION)[number] }) {
  const sys = useAm()
  return (
    <li className={`am-q-item am-q-item--${item.severity}`}>
      <p className="am-q-sev">
        <span className="am-q-sevdot" aria-hidden="true" />
        {item.severity}
      </p>
      <h3 className="am-q-title">{item.title}</h3>
      <p className="am-q-detail">{item.detail}</p>
      <p className="am-q-at">{fmtStamp(item.at)}</p>
      {item.run_id != null && (
        <button
          type="button"
          className="am-q-go"
          onClick={() => sys.openRun(item.run_id as string, 'wall')}
        >
          open {item.run_id} on the wall →
        </button>
      )}
    </li>
  )
}

// ── The Room ────────────────────────────────────────────────────────────────

export function RoomOverview() {
  const ranked = rankAttention(ATTENTION)
  const top = ranked.slice(0, 3)
  const folded = ranked.length - top.length

  const parked = RUNS.filter((r) => r.status === 'unknown').length
  const incomplete = RUNS.filter((r) => r.status === 'incomplete').length
  const stateSentence = `${numWord(parked).charAt(0).toUpperCase() + numWord(parked).slice(1)} run ${
    parked === 1 ? 'parked for you' : 'runs parked for you'
  }; ${numWord(incomplete)} bundle ${
    incomplete === 1 ? 'is' : 'are'
  } incomplete; the rest is quiet.`

  return (
    <div className="am-room">
      {/* ── The ambient header: clock · presence · one sentence ──────────── */}
      <section className="am-ambient" aria-label="Ambient state of the room">
        <div className="am-clockzone">
          <div className="am-clock">
            <ClockDial date={NOW_DATE} />
            <div className="am-clock-digits">
              <time className="am-clock-time" dateTime={NOW_ISO}>
                {fmtClock(NOW_ISO)}
              </time>
              <p className="am-clock-date">
                {NOW_ISO.slice(0, 10)} · UTC
              </p>
            </div>
          </div>
          <p className="am-clock-honest">paused clock · seeded scenario</p>
        </div>

        <div className="am-presencezone">
          <div className="am-orb" role="status" aria-label="Agent presence — awaiting you">
            <span className="am-orb-halo" aria-hidden="true" />
            <span className="am-orb-core" aria-hidden="true" />
          </div>
          <p className="am-presence-word">{parked > 0 ? 'awaiting you' : 'all quiet'}</p>
        </div>

        <div className="am-statezone">
          <p className="am-kicker">the room · overview</p>
          <h1 className="am-state-sentence">{stateSentence}</h1>
          <p className="am-state-lead">
            The agent lives at the edge of your attention — quiet by default,
            glanceable in passing, loud only when policy needs a human.
          </p>
        </div>
      </section>

      {/* ── The periphery field — dim until approached ───────────────────── */}
      <section className="am-periphery" aria-label="Periphery — runs, agents, workspaces, rules">
        <h2 className="am-group-label">
          runs <span className="am-group-n">— {RUNS.length}</span>
        </h2>
        <div className="am-grid am-grid--runs">
          {RUNS.map((run) => (
            <RunTile key={run.id} run={run} />
          ))}
        </div>

        <h2 className="am-group-label">
          agents <span className="am-group-n">— {AGENTS.length}</span>
        </h2>
        <div className="am-grid am-grid--agents">
          {AGENTS.map((agent) => (
            <AgentTile key={agent.role} agent={agent} />
          ))}
        </div>

        <h2 className="am-group-label">
          workspaces <span className="am-group-n">— {WORKSPACES.length}</span>
        </h2>
        <div className="am-grid am-grid--ws">
          {WORKSPACES.map((ws) => (
            <WorkspaceTile key={ws.path} ws={ws} />
          ))}
        </div>

        <h2 className="am-group-label">
          rules <span className="am-group-n">— 1</span>
        </h2>
        <div className="am-grid am-grid--rules">
          <RulesTile />
        </div>

        <p className="am-field-note">
          Approach anything in the periphery — hover or tab — and it comes to
          the center: full detail, then a way in. Nothing moves until you do.
        </p>
      </section>

      {/* ── The attention queue — the only loud thing in the room ────────── */}
      <section className="am-queue" aria-labelledby="am-queue-title">
        <div className="am-queue-head">
          <h2 id="am-queue-title" className="am-queue-title">
            needs a human
          </h2>
          <p className="am-queue-count">
            {top.length} of {ATTENTION.length} shown · by severity
          </p>
        </div>
        <ul className="am-queue-list">
          {top.map((item) => (
            <QueueItem key={item.id} item={item} />
          ))}
        </ul>
        {folded > 0 && (
          <p className="am-queue-folded">…and {folded} more, folded</p>
        )}
        <p className="am-queue-note">
          Amber means a decision is yours. Everything else in this room is the
          system working — which should be boring.
        </p>
      </section>
    </div>
  )
}

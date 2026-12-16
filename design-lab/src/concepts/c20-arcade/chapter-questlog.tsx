// ─────────────────────────────────────────────────────────────────────────────
// Concept 20 · Area 1 — QUEST LOG (overview)
// Every run is a quest in the log. CLEARED earns XP from evidence only;
// REFUSED quotes the rule table; PAUSED offers CONTINUE?; INCOMPLETE lists
// named gap slots; GLITCHED is static — unknown is not failure.
// Side panel: STATUS (HP/XP), PARTY (the agents), MAP (workspaces), ALERTS.
// ─────────────────────────────────────────────────────────────────────────────

import { AGENTS, ATTENTION, PRODUCT, RUNS, WORKSPACES, getRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  CursorHand,
  Meter,
  PixelAlert,
  PixelCoin,
  QUEST_LABEL,
  StatePlate,
  Typewriter,
  fmtDur,
  fmtInt,
  fmtTime,
  levelOf,
  questStateOf,
  questXP,
  usePc,
} from './ui'

/** Named gap slots for the INCOMPLETE quest — from the graded bundle. */
function gapSlotsOf(run: Run): string[] {
  if (run.id !== 'run-e8d92b' || !run.bundle) return []
  const gaps: string[] = []
  const manifest = run.bundle.verification.checks.find((c) => c.name === 'manifest')
  if (manifest && !manifest.ok) gaps.push('build/ subtree: unobserved')
  if (run.bundle.asserted_tests > 0) gaps.push('test row: asserted')
  const consistency = run.bundle.verification.checks.find((c) => c.name === 'consistency')
  if (consistency && !consistency.ok) gaps.push('transcript: truncated')
  return gaps
}

function QuestRow({
  run,
  selected,
  onSelect,
}: {
  run: Run
  selected: boolean
  onSelect: () => void
}) {
  const { openRun } = usePc()
  const state = questStateOf(run)
  const xp = questXP(run)
  const gaps = gapSlotsOf(run)

  return (
    <div
      className={`pc-quest pc-quest--${state}`}
    >
      <div className="pc-quest-top">
        <span className="pc-quest-id">
          LV {levelOf(run.id)} · {run.id}
        </span>
        <StatePlate state={state} bounce={state === 'cleared'} />
        <span style={{ marginLeft: 'auto', display: 'inline-flex', color: 'var(--pc-gold)' }}>
          {selected ? <CursorHand /> : null}
        </span>
      </div>

      <h3 className="pc-quest-title">{run.label}</h3>
      <p className="pc-data pc-dim-t">{run.task.goal}</p>

      {state === 'cleared' && (
        <p className="pc-quest-xp">
          XP {xp.xp} — {xp.parts.join(' + ')}. XP for evidence, not for effort.
        </p>
      )}
      {state === 'cleared' && (
        <p className="pc-data pc-faint-t">{run.caveat}</p>
      )}

      {state === 'refused' && (
        <p className="pc-data pc-dim-t">
          A wild proposal appeared — the rule table said no. Risk 0.92, journaled before
          the decision, no model consulted. Exact rule text on the battle log.
        </p>
      )}
      {state === 'refused' && <p className="pc-data pc-faint-t">{run.caveat}</p>}

      {state === 'paused' && (
        <p className="pc-data pc-dim-t">
          Memory-killed mid-write past the 512 MB cap — save file reconciled by the
          recovery sweep, lineage rolled back via compensation. CONTINUE? Insert a
          checkpoint on the CONTINUE screen — nothing re-runs without a human.
        </p>
      )}

      {state === 'incomplete' && (
        <ul className="pc-gaps" aria-label="Named evidence gaps">
          {gaps.map((g) => (
            <li key={g} className="pc-gap">
              {g}
            </li>
          ))}
        </ul>
      )}
      {state === 'incomplete' && (
        <p className="pc-data pc-faint-t">XP {xp.xp} — earned only from evidence that verified.</p>
      )}

      {state === 'glitched' && (
        <p className="pc-plate pc-plate--glitched">
          UNKNOWN_OUTCOME — not failure, parked for a human
        </p>
      )}
      {state === 'glitched' && (
        <p className="pc-data pc-dim-t">
          The observe child was killed mid-run and the workspace changed. Unknown is
          recorded as unknown — it is never silently graded.
        </p>
      )}

      <div className="pc-runmeta">
        <button
          type="button"
          className="pc-btn"
          onClick={() => openRun(run.id, 'battlelog')}
        >
          OPEN BATTLE LOG
        </button>
        <button
          type="button"
          className="pc-btn"
          aria-pressed={selected}
          onClick={onSelect}
        >
          {selected ? 'SELECTED' : 'SELECT RUN'}
        </button>
      </div>
    </div>
  )
}

export function QuestLogChapter({
  runId,
  onSelectRun,
}: {
  runId: string
  onSelectRun: (id: string) => void
}) {
  const { openRun } = usePc()
  const run = getRun(runId) ?? RUNS[0]
  const xp = questXP(run)

  // HP: wall-clock budget remaining (data-derived from mandate + duration).
  const wallBudgetMin = run.mandate.scope.budget.wall_clock_minutes
  const usedMs = run.duration_ms
  const remainingMs = Math.max(0, wallBudgetMin * 60_000 - usedMs)
  const tokens = run.mandate.scope.budget.tokens

  // XP bar: phases completed this lineage, against the deepest seeded run (10).
  const maxPhases = Math.max(...RUNS.map((r) => r.phases.length))

  const intro = `${PRODUCT.tagline} Five quests on file. XP is earned for evidence, not for effort — the ledger is truth; models propose; deterministic policy decides.`

  return (
    <section className="pc-chapter" aria-label="Quest log — all runs">
      <header className="pc-chapterhead">
        <p className="pc-kicker">
          <b>AREA 01</b> · OVERVIEW — THE RUN LEDGER AS A QUEST LOG
        </p>
        <h1 className="pc-h1">QUEST LOG</h1>
      </header>

      <div className="pc-dlg">
        <p className="pc-dlg-title">▸ PARTY CHAT — ORCHESTRATOR</p>
        <Typewriter text={intro} />
      </div>

      <div className="pc-questgrid">
        <div className="pc-questlist" role="list" aria-label="Quests — one per run">
          {RUNS.map((r) => (
            <div role="listitem" key={r.id}>
              <QuestRow
                run={r}
                selected={r.id === runId}
                onSelect={() => {
                  onSelectRun(r.id)
                }}
              />
            </div>
          ))}
        </div>

        <aside className="pc-questside">
          {/* STATUS — HP / XP of the selected quest */}
          <div className="pc-panel pc-panel--fill">
            <div className="pc-panel-head">
              <h2 className="pc-h2">STATUS</h2>
              <p className="pc-kicker">
                LV {levelOf(run.id)} · {run.id}
              </p>
            </div>
            <Meter
              label="HP"
              value={remainingMs}
              max={wallBudgetMin * 60_000}
              tone={remainingMs > 0 ? 'green' : 'red'}
              valueText={`CLOCK — ${fmtDur(remainingMs)} LEFT OF ${wallBudgetMin}m`}
            />
            <Meter
              label="MP"
              value={tokens}
              max={tokens}
              tone="grey"
              valueText={`TOKENS — ${fmtInt(tokens)} BUDGETED`}
            />
            <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
              Token consumption is not tracked in this mock — the meter shows the
              budgeted amount, never an invented spend.
            </p>
            <Meter
              label="XP"
              value={run.phases.length}
              max={maxPhases}
              tone="gold"
              valueText={`PHASES — ${run.phases.length}/${maxPhases} COMPLETED`}
            />
            <p className="pc-quest-xp" style={{ marginTop: 8 }}>
              QUEST XP {xp.xp} — {QUEST_LABEL[questStateOf(run)]}
            </p>
          </div>

          {/* PARTY — the agents */}
          <div className="pc-panel">
            <div className="pc-panel-head">
              <h2 className="pc-h2">PARTY</h2>
              <p className="pc-kicker">4 MEMBERS</p>
            </div>
            <ul className="pc-party">
              {AGENTS.map((a) => (
                <li key={a.role} className="pc-member">
                  <div className="pc-member-top">
                    <p className="pc-member-name">{a.role}</p>
                    <span className={`pc-kind pc-kind--${a.kind}`}>{a.kind}</span>
                  </div>
                  <p className="pc-member-desc">{a.description}</p>
                </li>
              ))}
            </ul>
            <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
              The policy agent is deterministic — it cannot be argued into yes.
            </p>
          </div>

          {/* MAP — workspaces as level tiles */}
          <div className="pc-panel">
            <div className="pc-panel-head">
              <h2 className="pc-h2">MAP</h2>
              <p className="pc-kicker">3 AREAS</p>
            </div>
            <div className="pc-map" role="list" aria-label="Workspaces">
              {WORKSPACES.map((w, i) => (
                <div
                  key={w.path}
                  role="listitem"
                  className={`pc-tile${w.open_attention > 0 ? ' pc-tile--active' : ''}`}
                >
                  <p className="pc-tile-lv">W{i + 1}</p>
                  <p className="pc-tile-name">{w.label}</p>
                  <p className="pc-tile-meta">{w.runs} runs</p>
                  <p className="pc-tile-meta" style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                    {w.open_attention > 0 ? (
                      <>
                        <span style={{ color: 'var(--pc-gold)', display: 'inline-flex' }}>
                          <PixelAlert size={10} />
                        </span>
                        {w.open_attention} open
                      </>
                    ) : (
                      'clear'
                    )}
                  </p>
                </div>
              ))}
            </div>
          </div>

          {/* ALERTS — the attention queue */}
          <div className="pc-panel">
            <div className="pc-panel-head">
              <h2 className="pc-h2">ALERTS</h2>
              <p className="pc-kicker">{ATTENTION.length} OPEN</p>
            </div>
            <ul className="pc-att">
              {ATTENTION.map((a) => (
                <li key={a.id} className={`pc-att-item pc-att-item--${a.severity}`}>
                  <span
                    style={{
                      color:
                        a.severity === 'critical'
                          ? 'var(--pc-red)'
                          : a.severity === 'warning'
                            ? 'var(--pc-gold)'
                            : 'var(--pc-green)',
                      display: 'inline-flex',
                      flex: 'none',
                    }}
                  >
                    <PixelAlert size={12} />
                  </span>
                  <div style={{ minWidth: 0 }}>
                    <p className="pc-att-title">{a.title}</p>
                    <p className="pc-att-detail">{a.detail}</p>
                    {a.run_id && (
                      <button
                        type="button"
                        className="pc-btn"
                        style={{ marginTop: 4 }}
                        onClick={() => openRun(a.run_id as string, 'battlelog')}
                      >
                        OPEN {a.run_id}
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>

          <p className="pc-data pc-faint-t">
            Last ledger activity: {fmtTime(ATTENTION[0].at)} — all times from the seeded
            mock scenario.
          </p>
        </aside>
      </div>
    </section>
  )
}

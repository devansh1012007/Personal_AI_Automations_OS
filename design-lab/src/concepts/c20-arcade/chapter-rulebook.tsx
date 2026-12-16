// ─────────────────────────────────────────────────────────────────────────────
// Concept 20 · Area 5 — RULEBOOK (authority)
// The game manual: mandate M-0421 as a character sheet (requester asserted —
// identity is asserted, not proven), the deterministic policy table as the
// HOUSE RULES page ("Models propose; deterministic policy decides"),
// capability toggles as equipment slots (recorded state), budget as HP/MP
// meters, and all seven trust notes as TIPS FROM THE DEVELOPERS.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo } from 'react'
import { RUNS, TRUST_NOTES, getRun } from '../../data/scenario'
import type { Permission, PolicyDecisionRecord } from '../../data/types'
import {
  HashChip,
  Meter,
  fmtDur,
  fmtInt,
  levelOf,
  usePc,
} from './ui'

interface EquipSlot {
  permission: Permission
  approved: boolean
  humanGate: boolean
  risks: number[]
  runs: string[]
  reason: string
}

function buildEquipment(): EquipSlot[] {
  const byPerm = new Map<Permission, EquipSlot>()
  for (const run of RUNS) {
    for (const pd of run.policy) {
      const slot = byPerm.get(pd.permission) ?? {
        permission: pd.permission,
        approved: true,
        humanGate: false,
        risks: [],
        runs: [],
        reason: pd.reason,
      }
      if (pd.decision === 'STATUS_BLOCKED') slot.approved = false
      if (pd.requires_human_gate) slot.humanGate = true
      slot.risks.push(pd.risk_score)
      if (!slot.runs.includes(run.id)) slot.runs.push(run.id)
      if (!slot.approved) slot.reason = pd.reason
      byPerm.set(pd.permission, slot)
    }
  }
  return [...byPerm.values()].sort((a, b) => a.permission.localeCompare(b.permission))
}

function RuleRow({ pd }: { pd: PolicyDecisionRecord }) {
  const denied = pd.decision === 'STATUS_BLOCKED'
  return (
    <li className={`pc-rule ${denied ? 'pc-rule--denied' : 'pc-rule--ok'}`}>
      <div className="pc-rule-top">
        <p className="pc-member-name" style={{ margin: 0 }}>
          {pd.permission}
        </p>
        {denied ? (
          <span className="pc-plate pc-plate--refused">BLOCKED</span>
        ) : (
          <span className="pc-plate pc-plate--cleared">APPROVED</span>
        )}
        {pd.requires_human_gate && <span className="pc-plate pc-plate--paused">HUMAN GATE</span>}
        <span className="pc-data pc-faint-t">risk {pd.risk_score.toFixed(2)}</span>
        <span className="pc-data pc-faint-t">{pd.at.slice(11, 19)}Z</span>
      </div>
      <blockquote className={`pc-quote ${denied ? '' : 'pc-quote--ok'}`}>{pd.reason}</blockquote>
      <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
        proposed: {pd.proposed} — journalled before decision; no model consulted.
      </p>
    </li>
  )
}

export function RulebookChapter({
  runId,
  onSelectRun,
}: {
  runId: string
  onSelectRun: (id: string) => void
}) {
  const { inspectDigest } = usePc()
  const run = getRun(runId) ?? RUNS[0]
  const equipment = useMemo(buildEquipment, [])

  const wallBudgetMin = run.mandate.scope.budget.wall_clock_minutes
  const remainingMs = Math.max(0, wallBudgetMin * 60_000 - run.duration_ms)
  const tokens = run.mandate.scope.budget.tokens

  return (
    <section className="pc-chapter" aria-label="Rulebook — authority">
      <header className="pc-chapterhead">
        <p className="pc-kicker">
          <b>AREA 05</b> · AUTHORITY — THE GAME MANUAL
        </p>
        <h1 className="pc-h1">RULEBOOK</h1>
      </header>

      <div className="pc-searchrow" role="group" aria-label="Level select — choose a run">
        {RUNS.map((r) => (
          <button
            key={r.id}
            type="button"
            className="pc-chip"
            aria-pressed={r.id === run.id}
            onClick={() => onSelectRun(r.id)}
            title={`${r.id} — ${r.label}`}
          >
            {levelOf(r.id)} {r.id}
          </button>
        ))}
      </div>

      {/* Character sheet — the mandate */}
      <div className="pc-panel pc-panel--fill">
        <div className="pc-panel-head">
          <h2 className="pc-h2">CHARACTER SHEET — MANDATE {run.mandate.id}</h2>
          <p className="pc-kicker">LV {levelOf(run.id)} · {run.id}</p>
        </div>
        <div className="pc-sheet">
          <div className="pc-stat">
            <p className="pc-stat-k">REQUESTER (ASSERTED)</p>
            <p className="pc-stat-v">
              {run.mandate.requester_asserted.kind} — {run.mandate.requester_asserted.id}
            </p>
            <p className="pc-data pc-faint-t">
              identity is asserted, not proven — assurance: {run.mandate.identity_assurance}
            </p>
          </div>
          <div className="pc-stat">
            <p className="pc-stat-k">BASIS</p>
            <p className="pc-stat-v">{run.mandate.basis}</p>
            <p className="pc-data pc-faint-t">
              {run.mandate.basis === 'inferred'
                ? 'inferred basis is recorded as evidence that authority was NOT explicitly granted'
                : 'explicitly granted by the requester'}
            </p>
          </div>
          <div className="pc-stat">
            <p className="pc-stat-k">POLICY PROFILE</p>
            <p className="pc-stat-v">{run.mandate.policy.profile}</p>
            <p className="pc-data pc-faint-t" style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
              {run.mandate.policy.label} · sha256{' '}
              <HashChip hash={run.mandate.policy.sha256} label={`${run.mandate.id} policy profile sha256`} />
            </p>
          </div>
          <div className="pc-stat">
            <p className="pc-stat-k">SCOPE</p>
            <p className="pc-stat-v">
              {run.mandate.scope.workspace} · {run.mandate.scope.permission_mode}
            </p>
          </div>
          <div className="pc-stat">
            <p className="pc-stat-k">HARNESS</p>
            <p className="pc-stat-v">
              {run.task.harness} {run.task.harness_version}
            </p>
            <p className="pc-data pc-faint-t">modality {run.task.modality}</p>
          </div>
          <div className="pc-stat">
            <p className="pc-stat-k">SANDBOX</p>
            <p className="pc-stat-v">
              {run.sandbox.backend} · {run.sandbox.isolation} · net {String(run.sandbox.network)}
            </p>
          </div>
        </div>
        <div style={{ marginTop: 16 }}>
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
            tone="gold"
            valueText={`TOKENS — ${fmtInt(tokens)} BUDGETED`}
          />
          <p className="pc-data pc-faint-t" style={{ marginTop: 8 }}>
            Meters show the mandate's budget. Wall-clock remaining is derived from the
            run duration; token consumption is not tracked in this mock — no invented
            spend is drawn.
          </p>
        </div>
      </div>

      {/* House rules — the deterministic policy table */}
      <div className="pc-panel">
        <div className="pc-panel-head">
          <h2 className="pc-h2">HOUSE RULES — THE POLICY TABLE</h2>
          <p className="pc-kicker">{run.policy.length} DECISIONS ON FILE</p>
        </div>
        <div className="pc-motto" style={{ marginBottom: 16 }}>
          <p className="pc-motto-text" style={{ fontSize: 'var(--pc-fz-12)' }}>
            MODELS PROPOSE; DETERMINISTIC POLICY DECIDES
          </p>
        </div>
        <ul className="pc-rules">
          {run.policy.map((pd) => (
            <RuleRow key={pd.id} pd={pd} />
          ))}
        </ul>
        <p className="pc-data pc-faint-t" style={{ marginTop: 16 }}>
          A model can be argued into yes; this table cannot. Every proposal is
          journalled in the ledger BEFORE the decision — the rule text above is quoted
          exactly as recorded.
        </p>
      </div>

      {/* Equipment — capability toggles, recorded state */}
      <div className="pc-panel">
        <div className="pc-panel-head">
          <h2 className="pc-h2">EQUIPMENT — CAPABILITIES</h2>
          <p className="pc-kicker">RECORDED STATE · READ-ONLY</p>
        </div>
        <div className="pc-equip">
          {equipment.map((s) => (
            <div
              key={s.permission}
              className={`pc-eqslot${s.approved ? (s.humanGate ? ' pc-eqslot--gate' : ' pc-eqslot--on') : ' pc-eqslot--off'}`}
            >
              <p className="pc-member-name">{s.permission}</p>
              {s.approved ? (
                <span className="pc-plate pc-plate--cleared">
                  GRANTED{!s.humanGate ? '' : ' + GATE'}
                </span>
              ) : (
                <span className="pc-plate pc-plate--refused">NOT GRANTED</span>
              )}
              <p className="pc-data pc-dim-t">
                risk {Math.min(...s.risks).toFixed(2)}–{Math.max(...s.risks).toFixed(2)} ·
                seen in {s.runs.length} run{s.runs.length > 1 ? 's' : ''}
              </p>
              <p className="pc-data pc-faint-t">{s.reason}</p>
            </div>
          ))}
        </div>
        <p className="pc-data pc-faint-t" style={{ marginTop: 16 }}>
          These are recorded verdicts from the seeded ledger — this manual displays
          state, it never grants permissions. No runtime is connected.
        </p>
      </div>

      {/* Tips from the developers — the trust notes */}
      <div className="pc-panel">
        <div className="pc-panel-head">
          <h2 className="pc-h2">TIPS FROM THE DEVELOPERS</h2>
          <p className="pc-kicker">{TRUST_NOTES.length} PAGES</p>
        </div>
        <div className="pc-tips">
          {TRUST_NOTES.map((n, i) => (
            <article key={n.id} className="pc-tip">
              <p className="pc-tip-n">PAGE {String(i + 1).padStart(2, '0')} / 07</p>
              <h3 className="pc-tip-h">{n.headline}</h3>
              <p className="pc-tip-b">{n.body}</p>
            </article>
          ))}
        </div>
      </div>

      <p className="pc-data pc-faint-t">
        The full policy profile sha256 is inspectable:{' '}
        <button
          type="button"
          className="pc-hash"
          onClick={() => inspectDigest(run.mandate.policy.sha256, `${run.mandate.id} policy profile sha256`)}
        >
          inspect {run.mandate.policy.sha256.slice(0, 8)}…
        </button>
      </p>
    </section>
  )
}

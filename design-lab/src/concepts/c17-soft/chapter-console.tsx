// ─────────────────────────────────────────────────────────────────────────────
// Area 05 · Control Console — authority made physical
// Read-only risk knobs that rotate to the recorded values, a concept-only
// budget slider, capability pits, the mandate nameplate, trust notes as soft
// plaques, and the doctrine line. Controls show; they do not grant.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { Permission, PolicyDecisionRecord } from '../../data/types'
import { PRODUCT, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import {
  ChapterHead,
  DecisionChip,
  PitToggle,
  RiskKnob,
  SectionHead,
  fmtInt,
} from './ui'

interface KnobRow {
  pol: PolicyDecisionRecord
  runId: string
}

export function ConsoleChapter() {
  const knobs: KnobRow[] = RUNS.flatMap((r) =>
    r.policy.map((pol) => ({ pol, runId: r.id })),
  )
  const mandate = primaryRun.mandate
  const [budget, setBudget] = useState(mandate.scope.budget.tokens)

  return (
    <div className="pl-consolearea">
      <ChapterHead
        area="Area 05 · Control Console"
        title="The controls, honestly labelled"
        lead={
          <>
            Every knob on this console is a <strong>recorded value</strong> —
            the instrument replays what deterministic policy decided. The one
            moving part, the budget slider, is labelled what it is: a
            concept-only control.
          </>
        }
      />

      {/* ── Risk knobs — read-only, rotated to the recorded scores ─────── */}
      <section aria-labelledby="pl-h-knobs">
        <SectionHead
          id="pl-h-knobs"
          num="A"
          title="Policy risk thresholds"
          note={`${knobs.length} recorded verdicts · knobs rotate to the recorded value · read-only`}
        />
        <ul className="pl-knobs">
          {knobs.map(({ pol, runId }) => (
            <li key={pol.id} className="pl-knob">
              <RiskKnob score={pol.risk_score} label={`Risk for ${pol.permission} on ${runId}`} />
              <p className="pl-mono pl-knob-risk">risk {pol.risk_score.toFixed(2)}</p>
              <p className="pl-knob-perm">{pol.permission}</p>
              <p className="pl-mono pl-knob-run">{runId}</p>
              <DecisionChip decision={pol.decision} />
              <p className="pl-knob-ro">recorded value</p>
            </li>
          ))}
        </ul>
        <p className="pl-fine">
          The knobs replay the ledger. They are not thresholds you can turn —
          changing policy happens outside this concept, in the profile, with a
          digest.
        </p>
      </section>

      <div className="pl-duo">
        {/* ── Budget slider — a concept-only control ──────────────────── */}
        <section className="pl-plate" aria-labelledby="pl-h-slider">
          <SectionHead
            id="pl-h-slider"
            num="B"
            title="Budget slider"
            note="real slider · concept-only control"
          />
          <p className="pl-slider-note">
            Mandate <span className="pl-mono">{mandate.id}</span> granted a
            ceiling of{' '}
            <span className="pl-mono">
              {fmtInt(mandate.scope.budget.tokens)} tokens /{' '}
              {mandate.scope.budget.wall_clock_minutes} min
            </span>
            . Dragging moves the number — it grants nothing.
          </p>
          <div className="pl-slider">
            <input
              type="range"
              min={0}
              max={180000}
              step={1000}
              value={budget}
              className="pl-range"
              aria-label="Budget ceiling — concept-only control"
              aria-valuetext={`${fmtInt(budget)} tokens (concept-only)`}
              onChange={(e) => setBudget(Number(e.target.value))}
            />
            <p className="pl-mono pl-slider-readout">
              {fmtInt(budget)} tokens
            </p>
          </div>
          <p className="pl-fine">
            concept-only control — no runtime is connected, so no ceiling moves
            anywhere but here.
          </p>
        </section>

        {/* ── Capability pits — recorded grant state ──────────────────── */}
        <section className="pl-plate" aria-labelledby="pl-h-caps">
          <SectionHead
            id="pl-h-caps"
            num="C"
            title="Capability pits"
            note="pressed pits · recorded grant state, read-only"
          />
          <div className="pl-pits">
            {(['PERM_SANDBOX_RUN', 'PERM_WRITE_HOT', 'PERM_SCHEMA_MIGRATE', 'PERM_NET_EGRESS', 'PERM_FILE_DELETE'] as Permission[]).map(
              (perm) => {
                const ds = knobs.filter((k) => k.pol.permission === perm)
                const blocked = ds.some((k) => k.pol.decision === 'STATUS_BLOCKED')
                const worst = Math.max(...ds.map((k) => k.pol.risk_score))
                const gated = ds.some((k) => k.pol.requires_human_gate)
                return (
                  <PitToggle
                    key={perm}
                    name={perm}
                    on={!blocked}
                    word={blocked ? 'not granted' : gated ? 'granted · human gate' : 'granted'}
                    note={`recorded verdict${ds.length > 1 ? 's' : ''} · risk up to ${worst.toFixed(2)} · ${ds.length} decision${ds.length > 1 ? 's' : ''}`}
                  />
                )
              },
            )}
          </div>
          <p className="pl-fine">
            The pits show what deterministic policy actually granted. A model
            may propose any of these; the table already answered.
          </p>
        </section>
      </div>

      <div className="pl-duo">
        {/* ── Mandate nameplate — engraved ────────────────────────────── */}
        <section className="pl-nameplate" aria-labelledby="pl-h-mandate">
          <SectionHead
            id="pl-h-mandate"
            num="D"
            title="Mandate nameplate"
            note="engraved · who asked, and on what basis"
          />
          <p className="pl-nameplate-id">{mandate.id}</p>
          <div className="pl-statrow">
            <span className="pl-stat">
              <span className="pl-stat-label">requester</span>
              <span className="pl-stat-value">
                {mandate.requester_asserted.id}
              </span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">kind</span>
              <span className="pl-stat-value">
                {mandate.requester_asserted.kind}
              </span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">basis</span>
              <span className="pl-stat-value">{mandate.basis}</span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">identity assurance</span>
              <span className="pl-stat-value">{mandate.identity_assurance}</span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">profile</span>
              <span className="pl-stat-value">{mandate.policy.label}</span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">mode</span>
              <span className="pl-stat-value">
                {mandate.scope.permission_mode}
              </span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">workspace</span>
              <span className="pl-stat-value">{mandate.scope.workspace}</span>
            </span>
            <span className="pl-stat">
              <span className="pl-stat-label">budget</span>
              <span className="pl-stat-value">
                {fmtInt(mandate.scope.budget.tokens)} tokens /{' '}
                {mandate.scope.budget.wall_clock_minutes} min
              </span>
            </span>
          </div>
          <p className="pl-nameplate-digest">
            policy sha256{' '}
            <span className="pl-mono">{mandate.policy.sha256.slice(0, 16)}…</span>{' '}
            — the rules that answered every proposal on this console.
          </p>
        </section>

        {/* ── Trust notes — a stack of soft plaques ───────────────────── */}
        <section aria-labelledby="pl-h-trust">
          <SectionHead
            id="pl-h-trust"
            num="E"
            title="Trust notes"
            note="soft plaques · the distinctions this instrument refuses to blur"
          />
          <ul className="pl-notes">
            {TRUST_NOTES.map((n) => (
              <li key={n.id} className="pl-note">
                <p className="pl-note-head">{n.headline}</p>
                <p className="pl-note-body">{n.body}</p>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* ── Doctrine — the engraved line ──────────────────────────────── */}
      <section className="pl-doctrine" aria-labelledby="pl-h-doctrine">
        <p className="pl-kicker" id="pl-h-doctrine">
          Doctrine
        </p>
        <p className="pl-doctrine-line">Models propose; deterministic policy decides.</p>
        <p className="pl-doctrine-sub">— {PRODUCT.principle}</p>
      </section>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// Concept 16 · Grafting — the recovery area
// The interrupted run is a transplant on the grafting bench: the crash story,
// reconciliation as soil preparation, compensation as a numbered grafting work
// order (a NEW lineage — never an undo), checkpoints as graft clips. The
// unknown run is the parked bud: three calm options, recorded by a human,
// because nothing re-runs without one.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { Run } from '../../data/types'
import { RUNS } from '../../data/scenario'
import { PlantBud, PlantTransplant, Tag, fmtTime, useGh } from './ui'

function CrashStory({ run }: { run: Run }) {
  const rec = run.recovery
  if (!rec) return null
  const crashWord =
    rec.crash.state === 'resource_killed'
      ? `resource_killed — ${rec.crash.killed_reason}`
      : rec.crash.signal
        ? `${rec.crash.state} — ${rec.crash.signal}`
        : rec.crash.state
  return (
    <section className="gh-panel" aria-label="The crash, told plainly">
      <div className="gh-panel-head">
        <h2 className="gh-h2">The crash, told plainly</h2>
        <Tag tone="clay">{crashWord}</Tag>
      </div>
      <ul className="gh-kv">
        <li>
          <span className="k">planting</span>
          <span className="v v--mono">{run.id} · {run.label}</span>
        </li>
        <li>
          <span className="k">when</span>
          <span className="v v--mono">{fmtTime(rec.crash.at)}</span>
        </li>
        <li>
          <span className="k">in-flight effect</span>
          <span className="v v--mono">interruption: {rec.interruption}</span>
        </li>
      </ul>
      <blockquote className="gh-quote" style={{ marginTop: 'var(--gh-s3)' }}>
        “{rec.crash.note}”
        <cite>observe child — the record survives the crash</cite>
      </blockquote>
      <p style={{ marginTop: 'var(--gh-s3)', marginBottom: 0, fontSize: 'var(--gh-t-13)', color: 'var(--gh-loam-2)' }}>
        The journal holds the proposal and the pre-digest of the interrupted write, but no
        completion row — so the effect is classified unknown, not assumed.
      </p>
    </section>
  )
}

function SoilPreparation({ run }: { run: Run }) {
  const rec = run.recovery
  if (!rec) return null
  return (
    <section className="gh-panel" aria-label="Soil preparation — reconciliation">
      <div className="gh-panel-head">
        <h2 className="gh-h2">Soil preparation</h2>
        <p className="gh-panel-sub">reconciliation, before any graft is attempted</p>
      </div>
      <ol className="gh-prep">
        {rec.reconciliation.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
    </section>
  )
}

function WorkOrder({ run }: { run: Run }) {
  const rec = run.recovery
  if (!rec || !rec.compensation) return null
  const { actions, statuses } = rec.compensation
  return (
    <section className="gh-panel" aria-label="Grafting work order — compensation">
      <div className="gh-panel-head">
        <h2 className="gh-h2">Grafting work order</h2>
        <p className="gh-panel-sub">compensation — a new, separately authorized action</p>
      </div>
      <ol className="gh-workorder">
        {actions.map((action, i) => (
          <li key={action} className="gh-wo-item">
            <span className="gh-wo-num" aria-hidden="true">
              {i + 1}
            </span>
            <div>
              <p className="gh-wo-action">
                <span className="gh-mono">{action}</span>
              </p>
              <span className={`gh-chip gh-chip--${statuses[i] === 'compensated' ? 'allow' : 'assert'}`}>
                {statuses[i]}
              </span>
              <br />
              <span className="gh-newlineage">NEW lineage — not an undo</span>
            </div>
          </li>
        ))}
      </ol>
      <p className="gh-note">
        Rollback is not undo: cancelling execution never undoes external effects. Each
        graft above is journaled as its own authorized action with its own evidence.
      </p>
    </section>
  )
}

function GraftClips({ run }: { run: Run }) {
  const rec = run.recovery
  if (!rec) return null
  return (
    <section className="gh-panel" aria-label="Graft clips — checkpoints">
      <div className="gh-panel-head">
        <h2 className="gh-h2">Graft clips</h2>
        <p className="gh-panel-sub">checkpoints the sweep reconciled against</p>
      </div>
      <div className="gh-clips">
        {rec.checkpoints.map((cp) => (
          <div key={cp.id} className="gh-clip">
            <span className="gh-clip-id">{cp.id}</span>
            <span className="gh-tag">{fmtTime(cp.at)}</span>
            <span className="gh-tag">{cp.files} files</span>
            <span className="gh-clip-note">{cp.note}</span>
            <span className="gh-tag gh-tag--green">manifest {cp.manifest_hash.slice(0, 8)}…</span>
          </div>
        ))}
      </div>
      {rec.workspace_drift.length > 0 && (
        <>
          <h3 className="gh-h3" style={{ marginTop: 'var(--gh-s4)' }}>
            Drift found in the bed
          </h3>
          <ul className="gh-kv">
            {rec.workspace_drift.map((d) => (
              <li key={d}>
                <span className="k">drift</span>
                <span className="v v--mono">{d}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

// ── the parked bud — unknown outcome, three calm options ────────────────────

const OPTIONS = [
  {
    key: 'inspect',
    title: 'Inspect the workspace',
    body: 'Walk the drift by hand: .paa/staging-ledger.db changed after ckpt-1. Confirm the change is a benign dry-run side-effect.',
  },
  {
    key: 'discard',
    title: 'Discard the workspace',
    body: 'Throw the soil out and restore from the checkpoint manifest. The migration edit is re-grown from seed if still wanted.',
  },
  {
    key: 'escalate',
    title: 'Escalate',
    body: 'Hand the pot to someone with more context. The bud stays parked either way — no option re-runs anything.',
  },
] as const

function ParkedBud({ run }: { run: Run }) {
  const [choice, setChoice] = useState<string | null>(null)
  const { announce } = useGh()
  const rec = run.recovery
  return (
    <section className="gh-parked" aria-labelledby="gh-parked-h">
      <div className="gh-parked-head">
        <PlantBud className="gh-plantcard-art" />
        <div style={{ flex: '1 1 320px' }}>
          <p className="gh-kicker" style={{ color: 'var(--gh-amber-ink)' }}>
            the parked bud · unknown is not failure
          </p>
          <h2 className="gh-h2" id="gh-parked-h">
            {run.id} — a bud that has not opened
          </h2>
          <p style={{ margin: 'var(--gh-s2) 0 0', fontSize: 'var(--gh-t-13)', color: 'var(--gh-loam-2)' }}>
            The observe child was SIGKILLed mid-run; the staging ledger database changed
            after the last checkpoint, so whether the dry-run mutated state is unknown.
            The lineage is parked for a human decision — an unknown outcome is recorded as
            unknown, never silently graded.
          </p>
        </div>
      </div>

      {rec && (
        <ul className="gh-kv" style={{ marginTop: 'var(--gh-s3)' }}>
          <li>
            <span className="k">crash</span>
            <span className="v v--mono">
              {rec.crash.state}
              {rec.crash.signal ? ` · ${rec.crash.signal}` : ''} — {rec.crash.note}
            </span>
          </li>
          {rec.workspace_drift.map((d) => (
            <li key={d}>
              <span className="k">drift</span>
              <span className="v v--mono">{d}</span>
            </li>
          ))}
          <li>
            <span className="k">sweep</span>
            <span className="v v--mono">{rec.reconciliation[0]}</span>
          </li>
        </ul>
      )}

      <div className="gh-options" role="group" aria-label="Decision for the parked bud — inspect, discard, or escalate">
        {OPTIONS.map((o) => {
          const chosen = choice === o.key
          return (
            <button
              key={o.key}
              type="button"
              className={`gh-option${chosen ? ' is-chosen' : ''}`}
              aria-pressed={chosen}
              onClick={() => {
                setChoice(o.key)
                announce(
                  `Recorded (mock): ${o.title} chosen for ${run.id}. Nothing re-runs without a human — and nothing is connected to a runtime.`,
                )
              }}
            >
              <h4>{o.title}</h4>
              <p>{o.body}</p>
              <span className={`gh-chip gh-chip--${chosen ? 'amber' : 'obs'}`}>
                {chosen ? 'recorded (mock)' : 'record a decision'}
              </span>
            </button>
          )
        })}
      </div>

      <p className="gh-decision-record" aria-live="polite">
        {choice
          ? `Recorded (mock): “${OPTIONS.find((o) => o.key === choice)?.title}” for ${run.id}. In the real runtime this decision would be journaled with your asserted identity; here it is a design mock — no runtime connected, nothing re-ran.`
          : 'No decision recorded yet. The bud stays parked — nothing re-runs without a human.'}
      </p>
    </section>
  )
}

// ── the grafting area ───────────────────────────────────────────────────────

export function GraftingArea() {
  const interrupted = RUNS.find((r) => r.scenario === 'interrupted') as Run
  const unknown = RUNS.find((r) => r.scenario === 'unknown') as Run

  return (
    <div>
      <header style={{ marginBottom: 'var(--gh-s4)' }}>
        <p className="gh-kicker">Bed 04 · repair, honestly</p>
        <h1 className="gh-h1">The Grafting Bench</h1>
        <p className="gh-lead">
          A crash does not end the story — it starts a graft. The sweep replays the ledger,
          prepares the soil, and authors compensation as a new lineage. And the bud that
          never opened waits on the shed bench for a gardener&rsquo;s decision.
        </p>
      </header>

      <section className="gh-motto" aria-label="The bench motto">
        <p>Nothing re-runs without a human.</p>
        <cite>
          “The sweep resumed nothing. AWAITING_HUMAN tasks are never auto-resumed — a crash
          must not silently become consent.”
        </cite>
      </section>

      <div className="gh-graft-grid">
        <div>
          <div style={{ display: 'grid', placeItems: 'center', padding: 'var(--gh-s3) 0' }}>
            <PlantTransplant className="gh-plantcard-art" />
          </div>
          <CrashStory run={interrupted} />
          <SoilPreparation run={interrupted} />
        </div>
        <div>
          <WorkOrder run={interrupted} />
          <GraftClips run={interrupted} />
        </div>
      </div>

      <ParkedBud run={unknown} />
    </div>
  )
}

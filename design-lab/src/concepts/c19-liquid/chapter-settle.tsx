// ─────────────────────────────────────────────────────────────────────────────
// Concept 19 · Liquid States — Area 4: THE SETTLE (recovery)
//
// What settled where. The interrupted run's story reads as settling strata —
// crash layer, reconciliation layer, compensation layer (a NEW lineage, never
// an undo), with checkpoint nodules embedded in the sediment. Above the strata
// hangs the suspended droplet of the unknown run, and its three options are
// copper-rimmed: a human decides. Nothing re-runs without a human.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { Run } from '../../data/types'
import { RUNS } from '../../data/scenario'
import {
  AreaHead,
  DROPLET_PATH,
  DigestButton,
  Fact,
  Kicker,
  SectionTitle,
  fmtTime,
  materialStateOf,
  useLq,
} from './ui'

// ── Strata geometry — a settling column, hand-drawn and deterministic ───────

const COLUMN = { x0: 130, x1: 730, top: 96, bottom: 344 }

const LAYERS = [
  { key: 'crash', y0: 276, y1: COLUMN.bottom, label: 'CRASH LAYER' },
  { key: 'recon', y0: 196, y1: 276, label: 'RECONCILIATION LAYER' },
  { key: 'comp', y0: COLUMN.top, y1: 196, label: 'COMPENSATION — NEW LINEAGE' },
]

// ── Checkpoint nodule ───────────────────────────────────────────────────────

function Nodule({
  cx,
  cy,
  id,
  open,
  onSelect,
}: {
  cx: number
  cy: number
  id: string
  open: boolean
  onSelect: (id: string) => void
}) {
  return (
    <g
      className={`lq-nodule${open ? ' is-open' : ''}`}
      role="button"
      tabIndex={0}
      aria-label={`Checkpoint ${id} — select to read its manifest`}
      onClick={() => onSelect(id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onSelect(id)
        }
      }}
    >
      <circle className="lq-nodule-body" cx={cx} cy={cy} r={13} />
      <circle className="lq-nodule-core" cx={cx} cy={cy} r={5} />
      <text className="lq-nodule-label lq-mono" x={cx} y={cy - 20} textAnchor="middle">
        {id}
      </text>
    </g>
  )
}

// ── The decision buttons — copper-rimmed, human hands only ──────────────────

const OPTIONS: { key: 'inspect' | 'discard' | 'escalate'; label: string; hint: string }[] = [
  { key: 'inspect', label: 'Inspect', hint: 'confirm the staging DB change is benign' },
  { key: 'discard', label: 'Discard', hint: 'throw the workspace away' },
  { key: 'escalate', label: 'Escalate', hint: 'hand the decision up' },
]

function DropletDecision({ run }: { run: Run }) {
  const { announce } = useLq()
  const [decision, setDecision] = useState<{ key: string; label: string; at: string } | null>(null)

  const decide = (o: (typeof OPTIONS)[number]) => {
    setDecision({ key: o.key, label: o.label, at: new Date().toISOString() })
    announce(
      `Decision recorded: ${o.label.toUpperCase()} — mock decision, no runtime connected. The droplet stays parked; nothing re-runs without a human.`,
    )
  }

  return (
    <section className="lq-plate lq-decision" aria-labelledby="lq-decide-t">
      <SectionTitle
        id="lq-decide-t"
        num="4.4"
        title="The suspended droplet — decide"
        right={<span className="lq-copper-text">human hands only</span>}
      />
      <div className="lq-decision-head">
        <svg className="lq-decision-droplet" viewBox="-46 -62 92 130" aria-hidden="true">
          <path className="lq-droplet-copper" d={DROPLET_PATH} />
          <ellipse className="lq-dropshadow" cx={0} cy={58} rx={30} ry={4} />
        </svg>
        <div>
          <p className="lq-decision-state lq-copper-text">
            UNKNOWN_OUTCOME — neither passed nor failed; parked for a human
          </p>
          <p className="lq-lens-prose">{run.summary}</p>
          <p className="lq-decision-note">{run.recovery?.decision_note}</p>
        </div>
      </div>
      <ul className="lq-options">
        {OPTIONS.map((o) => {
          const on = decision?.key === o.key
          return (
            <li key={o.key}>
              <button
                type="button"
                className={`lq-option${on ? ' is-chosen' : ''}`}
                aria-pressed={on}
                onClick={() => decide(o)}
              >
                <span className="lq-option-label">{o.label}</span>
                <span className="lq-option-hint">{o.hint}</span>
              </button>
            </li>
          )
        })}
      </ul>
      <p className="lq-decision-status" role="status">
        {decision != null ? (
          <>
            Decision recorded: <strong>{decision.label.toUpperCase()}</strong> at{' '}
            <span className="lq-mono">{fmtTime(decision.at)}</span> — this is a mock decision; no
            runtime is connected. The lineage stays parked; cancelling execution never undoes
            external effects.
          </>
        ) : (
          <>No decision recorded yet — three options, copper-rimmed, waiting for a human.</>
        )}
      </p>
    </section>
  )
}

// ── The chapter ──────────────────────────────────────────────────────────────

export function SettleChapter() {
  const { announce } = useLq()
  const interrupted = RUNS.find((r) => r.scenario === 'interrupted') as Run
  const unknown = RUNS.find((r) => r.scenario === 'unknown') as Run
  const rec = interrupted.recovery
  const [nodule, setNodule] = useState<string | null>(null)
  const ckpt = rec?.checkpoints.find((c) => c.id === nodule)
  const m = materialStateOf(interrupted)

  const selectNodule = (id: string) => {
    if (nodule === id) {
      setNodule(null)
      announce(`Checkpoint ${id} closed`)
    } else {
      setNodule(id)
      const c = rec?.checkpoints.find((x) => x.id === id)
      announce(c != null ? `Checkpoint ${id} — ${c.files} files, at ${c.at}` : `Checkpoint ${id}`)
    }
  }

  if (rec == null) return null

  return (
    <div className="lq-area">
      <AreaHead
        num="04"
        title="THE SETTLE"
        lead={
          <>
            Interruption is not chaos — it is sedimentation. The crash settles to the bottom,
            reconciliation layers over it, and compensation settles on top as a new, separately
            authorized lineage. Checkpoints sit in the sediment like nodules. And the droplet that
            will not settle waits above, for a human.
          </>
        }
        stateWord={`${interrupted.id} · outcome ${rec.outcome} · ${m.material.toLowerCase()}`}
      />

      {/* ── 4.1 the strata ─────────────────────────────────────────────── */}
      <section className="lq-plate" aria-labelledby="lq-strata-t">
        <SectionTitle
          id="lq-strata-t"
          num="4.1"
          title="Settling strata"
          right={<span className="lq-mono lq-dim">{interrupted.id}</span>}
        />
        <svg
          className="lq-stratasvg"
          viewBox="0 0 900 420"
          role="group"
          aria-label="Settling strata of the interrupted run — crash layer, reconciliation layer, compensation layer, with checkpoint nodules"
        >
          <defs>
            <linearGradient id="lq-strata-merc" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#c9d3dc" />
              <stop offset="100%" stopColor="#7e8c9a" />
            </linearGradient>
            <radialGradient id="lq-strata-copper" cx="38%" cy="30%" r="85%">
              <stop offset="0%" stopColor="#f4c9a8" />
              <stop offset="48%" stopColor="#e08d5a" />
              <stop offset="100%" stopColor="#a95f34" />
            </radialGradient>
          </defs>

          {/* column walls */}
          <line className="lq-column-wall" x1={COLUMN.x0 - 12} y1={COLUMN.top - 26} x2={COLUMN.x0 - 12} y2={COLUMN.bottom + 6} />
          <line className="lq-column-wall" x1={COLUMN.x1 + 12} y1={COLUMN.top - 26} x2={COLUMN.x1 + 12} y2={COLUMN.bottom + 6} />
          <line className="lq-column-base" x1={COLUMN.x0 - 26} y1={COLUMN.bottom + 6} x2={COLUMN.x1 + 26} y2={COLUMN.bottom + 6} />

          {/* layers, bottom up */}
          <g className="lq-layer lq-layer--crash">
            <rect x={COLUMN.x0} y={LAYERS[0].y0} width={COLUMN.x1 - COLUMN.x0} height={LAYERS[0].y1 - LAYERS[0].y0} />
            <text className="lq-layer-label" x={COLUMN.x0 + 16} y={LAYERS[0].y1 - 12}>
              {LAYERS[0].label}
            </text>
            <text className="lq-layer-sub lq-mono" x={COLUMN.x0 + 16} y={LAYERS[0].y1 - 30}>
              resource_killed · memory · 08:06:41
            </text>
          </g>
          <g className="lq-layer lq-layer--recon">
            <rect x={COLUMN.x0} y={LAYERS[1].y0} width={COLUMN.x1 - COLUMN.x0} height={LAYERS[1].y1 - LAYERS[1].y0} />
            <text className="lq-layer-label" x={COLUMN.x0 + 16} y={LAYERS[1].y1 - 12}>
              {LAYERS[1].label}
            </text>
            <text className="lq-layer-sub lq-mono" x={COLUMN.x0 + 16} y={LAYERS[1].y1 - 30}>
              replay 9 events · drift vs ckpt-3 · classify unknown
            </text>
          </g>
          <g className="lq-layer lq-layer--comp">
            <rect x={COLUMN.x0} y={LAYERS[2].y0} width={COLUMN.x1 - COLUMN.x0} height={LAYERS[2].y1 - LAYERS[2].y0} />
            <text className="lq-layer-label" x={COLUMN.x0 + 16} y={LAYERS[2].y1 - 12}>
              {LAYERS[2].label}
            </text>
            <text className="lq-layer-sub lq-mono" x={COLUMN.x0 + 16} y={LAYERS[2].y1 - 30}>
              restore runtime.md · remove .tmp-render-cache · separately authorized
            </text>
            <line className="lq-layer-newline" x1={COLUMN.x0} y1={LAYERS[2].y1 + 4} x2={COLUMN.x1} y2={LAYERS[2].y1 + 4} />
          </g>

          {/* the suspended droplet above the column — will not settle */}
          <g className="lq-strata-droplet" aria-hidden="true">
            <path className="lq-droplet-copper" d={DROPLET_PATH} transform="translate(800,60) scale(0.62)" />
            <ellipse className="lq-dropshadow" cx={800} cy={112} rx={30} ry={4} />
            <text className="lq-layer-sub lq-mono" x={800} y={138} textAnchor="middle">
              run-5b6f30 · suspended
            </text>
          </g>

          {/* checkpoint nodules */}
          <Nodule cx={COLUMN.x0 + 60} cy={LAYERS[0].y0 + 34} id="ckpt-2" open={nodule === 'ckpt-2'} onSelect={selectNodule} />
          <Nodule cx={COLUMN.x0 + 130} cy={LAYERS[1].y0 + 34} id="ckpt-3" open={nodule === 'ckpt-3'} onSelect={selectNodule} />
        </svg>

        {ckpt != null ? (
          <div className="lq-nodule-detail">
            <Kicker>Checkpoint nodule · {ckpt.id}</Kicker>
            <Fact k="at" mono>
              {fmtTime(ckpt.at)}
            </Fact>
            <Fact k="files" mono>
              {ckpt.files}
            </Fact>
            <Fact k="note">{ckpt.note}</Fact>
            <Fact k="manifest_hash">
              <DigestButton hash={ckpt.manifest_hash} label={`checkpoint ${ckpt.id} manifest hash`} />
            </Fact>
          </div>
        ) : (
          <p className="lq-sec-note">
            Select a nodule to read its manifest. Checkpoints are facts in the sediment — the sweep
            reconciled the workspace against ckpt-3, the last one taken.
          </p>
        )}
      </section>

      <div className="lq-settlegrid">
        {/* ── 4.2 the crash, honestly ─────────────────────────────────── */}
        <section className="lq-plate" aria-labelledby="lq-crash-t">
          <SectionTitle id="lq-crash-t" num="4.2" title="The crash layer" />
          <Fact k="state" mono>
            {rec.crash.state}
          </Fact>
          {rec.crash.killed_reason != null && (
            <Fact k="killed reason" mono>
              {rec.crash.killed_reason}
            </Fact>
          )}
          <Fact k="at" mono>
            {fmtTime(rec.crash.at)}
          </Fact>
          <Fact k="interruption" mono>
            {rec.interruption} — the journal holds the proposal and the pre-digest, no completion row
          </Fact>
          <p className="lq-lens-prose">{rec.crash.note}</p>
          <Kicker>Workspace drift</Kicker>
          <ul className="lq-drift">
            {rec.workspace_drift.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        </section>

        {/* ── 4.3 reconciliation & compensation ────────────────────────── */}
        <section className="lq-plate" aria-labelledby="lq-comp-t">
          <SectionTitle id="lq-comp-t" num="4.3" title="Reconciliation, then compensation" />
          <Kicker>Reconciliation — what the sweep did</Kicker>
          <ol className="lq-recon">
            {rec.reconciliation.map((r, i) => (
              <li key={r}>
                <span className="lq-mono lq-dim">{i + 1}</span> {r}
              </li>
            ))}
          </ol>
          <Kicker>Compensation — the NEW lineage</Kicker>
          <ul className="lq-comp">
            {rec.compensation?.actions.map((a, i) => (
              <li key={a}>
                <span className="lq-comp-action">{a}</span>
                <span className="lq-comp-status lq-mono">{rec.compensation?.statuses[i]}</span>
              </li>
            ))}
          </ul>
          <p className="lq-lens-caveat">{interrupted.caveat}</p>
        </section>
      </div>

      {/* the motto plate */}
      <section className="lq-plate lq-motto" aria-labelledby="lq-motto-t">
        <h2 className="lq-motto-line" id="lq-motto-t">
          nothing re-runs without a human
        </h2>
        <p className="lq-motto-sub">{rec.decision_note}</p>
      </section>

      {/* ── 4.4 the suspended droplet — the decision ───────────────────── */}
      <DropletDecision run={unknown} />
    </div>
  )
}

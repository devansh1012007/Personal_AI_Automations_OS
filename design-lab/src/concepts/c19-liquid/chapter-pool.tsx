// ─────────────────────────────────────────────────────────────────────────────
// Concept 19 · Liquid States — Area 1: THE POOL (overview)
//
// The signature surface: five run-blobs in a mercury pool. State is physical —
// the committed run settles into a still disc, the recovered run settles into
// strata, the incomplete run is a short pour with a missing notch, the unknown
// run is a suspended droplet (copper, never red), and the denied run has split
// off and hardened into a flat shard outside the goo group. Selecting a blob
// raises it (scale 1.06, 300ms gooey morph) into THE LENS — a crisp plate
// where the same information is typeset solid.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useRef, useState } from 'react'
import type { Run } from '../../data/types'
import { AGENTS, ATTENTION, RUNS, WORKSPACES } from '../../data/scenario'
import {
  AreaHead,
  DROPLET_PATH,
  Fact,
  GooDefs,
  Kicker,
  SectionTitle,
  TierChip,
  blobPath,
  cssVars,
  fmtClock,
  fmtInt,
  materialStateOf,
  mulberry32,
  hashStr,
  prefersReducedMotion,
  shardPoints,
  useLq,
  verificationOf,
} from './ui'

// ── Pool geometry — fixed, deterministic, hand-tuned ────────────────────────

const VB = { w: 1200, h: 780 }

interface BlobGeo {
  x: number
  y: number
  r: number
  /** deterministic settle offset (first-render settling animation) */
  dx: number
  dy: number
}

const geoOf = (id: string, x: number, y: number, r: number): BlobGeo => {
  const rand = mulberry32(hashStr(`settle-${id}`))
  return { x, y, r, dx: Math.round((rand() - 0.5) * 40), dy: Math.round((rand() - 0.5) * 34) }
}

const POOL_GEO: Record<string, BlobGeo> = {
  'run-7f3a2c': geoOf('run-7f3a2c', 135, 350, 92),
  'run-c447a1': geoOf('run-c447a1', 355, 380, 60),
  'run-e8d92b': geoOf('run-e8d92b', 585, 365, 74),
  'run-5b6f30': geoOf('run-5b6f30', 815, 235, 56),
  'run-91bd0e': geoOf('run-91bd0e', 1055, 340, 74),
}

/** HTML plate anchors — % of the stage, bottom-anchored so plates never overflow. */
const PLATE_X: Record<string, number> = {
  'run-7f3a2c': 10,
  'run-c447a1': 29.2,
  'run-e8d92b': 48.4,
  'run-5b6f30': 67.6,
  'run-91bd0e': 87.9,
}

/** One settling animation per session — the pool settles only the first time. */
let poolHasSettled = false

/** The three named gaps of the incomplete run (from the seeded data). */
const INCOMPLETE_GAPS = [
  'build/ subtree — unobserved',
  'one test row — asserted',
  'transcript — truncated',
]

/** Where each attention item's action leads. */
const ATTENTION_ACTION: Record<string, { label: string; area: 'stream' | 'assay' | 'settle' }> = {
  'att-1': { label: 'Decide on the suspended droplet', area: 'settle' },
  'att-2': { label: 'Assay the short pour', area: 'assay' },
  'att-3': { label: 'Read the settling strata', area: 'settle' },
  'att-4': { label: 'Follow the denied stream', area: 'stream' },
}

const blobAria = (run: Run): string => {
  const m = materialStateOf(run)
  return `Raise ${run.id} — ${m.word}, material state ${m.material} — into the lens`
}

// ── The goo blob (liquid states) ─────────────────────────────────────────────

function GooBlob({
  run,
  raised,
  hovered,
  onRaise,
  onHover,
  registerRef,
}: {
  run: Run
  raised: boolean
  hovered: boolean
  onRaise: (id: string) => void
  onHover: (id: string | null) => void
  registerRef: (id: string, el: SVGGElement | null) => void
}) {
  const geo = POOL_GEO[run.id]
  const isUnknown = run.scenario === 'unknown'
  const isStrata = run.scenario === 'interrupted'
  const isIncomplete = run.scenario === 'incomplete'
  const m = materialStateOf(run)
  const path = useMemo(() => {
    if (isUnknown) return DROPLET_PATH
    if (isStrata) return blobPath(run.id, geo.r, { points: 9, jitter: 0.05 })
    if (isIncomplete) return blobPath(run.id, geo.r, { points: 9, jitter: 0.11, dent: 0.62, dentAt: 1 })
    return blobPath(run.id, geo.r, { points: 10, jitter: 0.045 })
  }, [run.id, geo.r, isUnknown, isStrata, isIncomplete])

  return (
    <g
      ref={(el) => registerRef(run.id, el)}
      className={`lq-blobwrap${hovered ? ' is-hovered' : ''}`}
      style={cssVars({
        '--lq-bx': `${geo.x}px`,
        '--lq-by': `${geo.y}px`,
        '--lq-bs': raised ? '1.06' : '1',
        '--lq-dx': `${geo.dx}px`,
        '--lq-dy': `${geo.dy}px`,
      })}
      role="button"
      tabIndex={0}
      aria-label={blobAria(run)}
      onClick={() => onRaise(run.id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onRaise(run.id)
        }
      }}
      onMouseEnter={() => onHover(run.id)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(run.id)}
      onBlur={() => onHover(null)}
    >
      <title>{`${run.id} — ${m.material}`}</title>
      {/* the body — mercury, or copper for the suspended unknown */}
      <path
        className={`lq-blobbody${isUnknown ? ' lq-blobbody--copper' : ''}`}
        d={path}
        fill={`url(#lq-merc${isStrata ? 'deep' : ''}-pool)`}
      />
      {/* sediment strata inside the recovered disc */}
      {isStrata && (
        <g className="lq-strata" aria-hidden="true">
          <clipPath id={`lq-clip-${run.id}`}>
            <circle cx={0} cy={0} r={geo.r - 3} />
          </clipPath>
          <g clipPath={`url(#lq-clip-${run.id})`}>
            <line x1={-geo.r} y1={-16} x2={geo.r} y2={-16} />
            <line x1={-geo.r} y1={2} x2={geo.r} y2={2} />
            <line x1={-geo.r} y1={20} x2={geo.r} y2={20} />
          </g>
        </g>
      )}
      {/* hover / focus ripples — organic, inside the goo field */}
      {!isUnknown && (
        <g className="lq-ripples" aria-hidden="true">
          <circle className="lq-ripple lq-ripple--a" cx={0} cy={0} r={geo.r * 0.92} />
          <circle className="lq-ripple lq-ripple--b" cx={0} cy={0} r={geo.r * 0.7} />
        </g>
      )}
    </g>
  )
}

// ── The shard — split off, hardened, flat. A denial is a hard boundary. ─────

function ShardBlob({
  run,
  raised,
  onRaise,
  onHover,
  registerRef,
}: {
  run: Run
  raised: boolean
  onRaise: (id: string) => void
  onHover: (id: string | null) => void
  registerRef: (id: string, el: SVGGElement | null) => void
}) {
  const geo = POOL_GEO[run.id]
  const m = materialStateOf(run)
  const points = useMemo(() => shardPoints(run.id, geo.r, 7), [run.id, geo.r])
  return (
    <g
      ref={(el) => registerRef(run.id, el)}
      className={`lq-blobwrap lq-shardwrap${raised ? ' is-raised' : ''}`}
      style={cssVars({
        '--lq-bx': `${geo.x}px`,
        '--lq-by': `${geo.y}px`,
        '--lq-bs': raised ? '1.06' : '1',
        '--lq-dx': `${geo.dx}px`,
        '--lq-dy': `${geo.dy}px`,
      })}
      role="button"
      tabIndex={0}
      aria-label={blobAria(run)}
      onClick={() => onRaise(run.id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onRaise(run.id)
        }
      }}
      onMouseEnter={() => onHover(run.id)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(run.id)}
      onBlur={() => onHover(null)}
    >
      <title>{`${run.id} — ${m.material}`}</title>
      {/* flat fill — hardened metal has no specular gradient */}
      <polygon className="lq-shardbody" points={points} />
      {/* hard facet lines */}
      <g className="lq-shardfacets" aria-hidden="true">
        <line x1={-geo.r * 0.62} y1={-geo.r * 0.28} x2={geo.r * 0.18} y2={-geo.r * 0.72} />
        <line x1={geo.r * 0.18} y1={-geo.r * 0.72} x2={geo.r * 0.55} y2={geo.r * 0.1} />
        <line x1={-geo.r * 0.62} y1={-geo.r * 0.28} x2={-geo.r * 0.05} y2={geo.r * 0.66} />
      </g>
    </g>
  )
}

// ── Wide pool stage (≥ 861px container) ─────────────────────────────────────

function PoolStage({
  raisedId,
  hoveredId,
  settling,
  onRaise,
  onHover,
  registerRef,
}: {
  raisedId: string | null
  hoveredId: string | null
  settling: boolean
  onRaise: (id: string) => void
  onHover: (id: string | null) => void
  registerRef: (id: string, el: SVGGElement | null) => void
}) {
  const denied = RUNS.find((r) => r.scenario === 'denied') as Run
  const gooRuns = RUNS.filter((r) => r.scenario !== 'denied')
  return (
    <div className="lq-poolstage">
      <svg
        className={`lq-poolsvg${settling ? ' is-settling' : ''}`}
        viewBox={`0 0 ${VB.w} ${VB.h}`}
        role="group"
        aria-label="The pool — one mercury blob per run; select a blob to raise it into the lens"
      >
        <GooDefs uid="pool" />
        {/* the field: a still horizon under the pool */}
        <line className="lq-horizon" x1={0} y1={528} x2={VB.w} y2={528} aria-hidden="true" />

        {/* the liquid field — everything in this group merges and splits */}
        <g className="lq-googroup" filter="url(#lq-goo-pool)">
          {/* the pool body itself */}
          <ellipse className="lq-puddle" cx={480} cy={486} rx={430} ry={56} filter="url(#lq-mercdeep-pool)" />
          {gooRuns.map((run) => (
            <GooBlob
              key={run.id}
              run={run}
              raised={raisedId === run.id}
              hovered={hoveredId === run.id}
              onRaise={onRaise}
              onHover={onHover}
              registerRef={registerRef}
            />
          ))}
        </g>

        {/* the suspended droplet's still shadow on the pool plane */}
        <ellipse
          className="lq-dropshadow"
          cx={POOL_GEO['run-5b6f30'].x}
          cy={452}
          rx={58}
          ry={9}
          aria-hidden="true"
        />

        {/* crisp overlay: chrome rims — never gooed */}
        <g className="lq-crisplayer" aria-hidden="true">
          {gooRuns.map((run) => {
            const geo = POOL_GEO[run.id]
            const show = hoveredId === run.id || raisedId === run.id
            return (
              <circle
                key={run.id}
                className={`lq-crisprim${run.scenario === 'unknown' ? ' lq-crisprim--copper' : ''}`}
                cx={geo.x}
                cy={geo.y}
                r={geo.r + 12}
                style={{ opacity: show ? 1 : 0 }}
              />
            )
          })}
          {/* the settled disc carries a permanent chrome rim — committed + verified */}
          <circle
            className="lq-crisprim lq-crisprim--still"
            cx={POOL_GEO['run-7f3a2c'].x}
            cy={POOL_GEO['run-7f3a2c'].y}
            r={POOL_GEO['run-7f3a2c'].r + 7}
          />
        </g>

        {/* hardened fragments — the trail of the split */}
        <g className="lq-fragments" aria-hidden="true">
          <polygon points="934,404 958,396 962,416 940,424" />
          <polygon points="972,428 992,420 996,436 978,442" />
          <polygon points="952,452 968,448 970,460 956,463" />
        </g>

        {/* the shard — outside the goo group: it split off and hardened */}
        <ShardBlob
          run={denied}
          raised={raisedId === denied.id}
          onRaise={onRaise}
          onHover={onHover}
          registerRef={registerRef}
        />
      </svg>

      {/* plates — solid slate, floating above the fluid */}
      <div className="lq-poolplates">
        {RUNS.map((run) => (
          <PoolPlate
            key={run.id}
            run={run}
            bright={hoveredId === run.id || raisedId === run.id}
            onRaise={onRaise}
          />
        ))}
      </div>
    </div>
  )
}

// ── Pool plate — run id, status word, and the state's own words ──────────────

function PoolPlate({
  run,
  bright,
  onRaise,
}: {
  run: Run
  bright: boolean
  onRaise: (id: string) => void
}) {
  const m = materialStateOf(run)
  const left = `${PLATE_X[run.id]}%`
  const deniedPolicy = run.scenario === 'denied' ? run.policy[0] : null

  return (
    <div
      className={`lq-plate lq-poolplate${bright ? ' is-bright' : ''}${
        run.scenario === 'denied' ? ' lq-poolplate--shard' : ''
      }`}
      style={{ left }}
    >
      <p className="lq-poolplate-id lq-mono">{run.id}</p>
      <p className={`lq-poolplate-state${run.scenario === 'unknown' ? ' lq-copper-text' : ''}`}>
        {m.material} · {m.word}
      </p>
      {run.scenario === 'unknown' && (
        <p className="lq-poolplate-key lq-copper-text">
          UNKNOWN_OUTCOME — neither passed nor failed; parked for a human
        </p>
      )}
      {run.scenario === 'incomplete' && (
        <ul className="lq-poolplate-gaps" aria-label="Named gaps in the evidence">
          {INCOMPLETE_GAPS.map((g) => (
            <li key={g}>{g}</li>
          ))}
        </ul>
      )}
      {run.scenario !== 'unknown' && run.scenario !== 'incomplete' && (
        <p className="lq-poolplate-key">{m.key}</p>
      )}
      {deniedPolicy != null && (
        <div className="lq-poolplate-denied">
          <p className="lq-poolplate-deniedhead">DENIED BY RULE · risk {deniedPolicy.risk_score.toFixed(2)}</p>
          <p className="lq-poolplate-journaled">journaled before decision — no model consulted</p>
          <div
            className="lq-poolplate-rule lq-scroll"
            tabIndex={0}
            role="region"
            aria-label="Exact rule text"
          >
            <p>“{deniedPolicy.reason}”</p>
          </div>
        </div>
      )}
      <button type="button" className="lq-plateopen" onClick={() => onRaise(run.id)}>
        raise into the lens
      </button>
    </div>
  )
}

// ── Stacked pool (< 861px container) — the pool pours into a column ─────────

function StackedPool({
  raisedId,
  hoveredId,
  onRaise,
  onHover,
  registerRef,
}: {
  raisedId: string | null
  hoveredId: string | null
  onRaise: (id: string) => void
  onHover: (id: string | null) => void
  registerRef: (id: string, el: SVGGElement | null) => void
}) {
  return (
    <ul className="lq-stackpool" aria-label="The pool, stacked — one run per row">
      {RUNS.map((run) => {
        const m = materialStateOf(run)
        const isDenied = run.scenario === 'denied'
        const isUnknown = run.scenario === 'unknown'
        const isStrata = run.scenario === 'interrupted'
        const isIncomplete = run.scenario === 'incomplete'
        const path = isUnknown
          ? DROPLET_PATH
          : isStrata
            ? blobPath(run.id, 34, { points: 9, jitter: 0.05 })
            : isIncomplete
              ? blobPath(run.id, 38, { points: 9, jitter: 0.11, dent: 0.62, dentAt: 1 })
              : blobPath(run.id, 38, { points: 10, jitter: 0.045 })
        const shard = shardPoints(run.id, 38, 7)
        return (
          <li key={run.id} className="lq-stackrow">
            <svg
              className="lq-stacksvg"
              viewBox="-60 -60 120 120"
              role="group"
              aria-hidden="true"
            >
              <defs>
                <filter id={`lq-goo-s-${run.id}`} x="-40%" y="-40%" width="180%" height="180%">
                  <feGaussianBlur in="SourceGraphic" stdDeviation="4" result="b" />
                  <feColorMatrix
                    in="b"
                    type="matrix"
                    mode="matrix"
                    values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 24 -12"
                    result="g"
                  />
                  <feComposite in="SourceGraphic" in2="g" operator="atop" />
                </filter>
                <radialGradient id={`lq-mg-${run.id}`} cx="38%" cy="30%" r="85%">
                  <stop offset="0%" stopColor="#f4f8fb" />
                  <stop offset="45%" stopColor="#c9d3dc" />
                  <stop offset="100%" stopColor="#8b99a7" />
                </radialGradient>
                <radialGradient id={`lq-mc-${run.id}`} cx="38%" cy="30%" r="85%">
                  <stop offset="0%" stopColor="#f4c9a8" />
                  <stop offset="48%" stopColor="#e08d5a" />
                  <stop offset="100%" stopColor="#a95f34" />
                </radialGradient>
              </defs>
              {isUnknown && <ellipse className="lq-dropshadow" cx={0} cy={46} rx={30} ry={5} />}
              {!isDenied && (
                <g filter={`url(#lq-goo-s-${run.id})`}>
                  <path
                    className={`lq-blobbody${isUnknown ? ' lq-blobbody--copper' : ''}`}
                    d={path}
                    fill={isUnknown ? `url(#lq-mc-${run.id})` : `url(#lq-mg-${run.id})`}
                  />
                </g>
              )}
              {isDenied && <polygon className="lq-shardbody" points={shard} />}
              {isStrata && (
                <g className="lq-strata" aria-hidden="true">
                  <line x1={-30} y1={-9} x2={30} y2={-9} />
                  <line x1={-30} y1={1} x2={30} y2={1} />
                  <line x1={-30} y1={11} x2={30} y2={11} />
                </g>
              )}
              {!isDenied && (
                <circle
                  className={`lq-crisprim${isUnknown ? ' lq-crisprim--copper' : ''}`}
                  cx={0}
                  cy={isUnknown ? -2 : 0}
                  r={isUnknown ? 54 : 46}
                  style={{ opacity: hoveredId === run.id || raisedId === run.id ? 1 : 0 }}
                />
              )}
            </svg>
            <div
              className={`lq-plate lq-stackplate${raisedId === run.id ? ' is-bright' : ''}`}
            >
              <p className="lq-poolplate-id lq-mono">{run.id}</p>
              <p className={`lq-poolplate-state${isUnknown ? ' lq-copper-text' : ''}`}>
                {m.material} · {m.word}
              </p>
              {isUnknown ? (
                <p className="lq-poolplate-key lq-copper-text">
                  UNKNOWN_OUTCOME — neither passed nor failed; parked for a human
                </p>
              ) : (
                <p className="lq-poolplate-key">{m.key}</p>
              )}
              {isIncomplete && (
                <ul className="lq-poolplate-gaps" aria-label="Named gaps in the evidence">
                  {INCOMPLETE_GAPS.map((g) => (
                    <li key={g}>{g}</li>
                  ))}
                </ul>
              )}
              <button
                type="button"
                className="lq-plateopen"
                onClick={() => onRaise(run.id)}
                aria-label={blobAria(run)}
              >
                raise into the lens
              </button>
            </div>
          </li>
        )
      })}
    </ul>
  )
}

// ── THE LENS — a crisp plate where the raised blob's facts are typeset ───────

function LensPanel({
  run,
  onClose,
}: {
  run: Run
  onClose: () => void
}) {
  const { openRun } = useLq()
  const lensRef = useRef<HTMLDivElement>(null)
  const m = materialStateOf(run)
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  const deniedPolicy = run.scenario === 'denied' ? run.policy[0] : null
  const secondDenial = run.scenario === 'denied' ? run.policy[1] : null

  useEffect(() => {
    lensRef.current?.focus({ preventScroll: true })
  }, [run.id])

  return (
    <section
      ref={lensRef}
      className="lq-plate lq-lens"
      aria-label={`Lens — ${run.id}`}
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onClose()
      }}
    >
      <div className="lq-lens-top">
        <p className="lq-kicker">The lens · raised from the pool</p>
        <button type="button" className="lq-lensclose" onClick={onClose} aria-label="Close the lens (Esc)">
          close ✕
        </button>
      </div>
      <h2 className="lq-lens-title">
        <span className="lq-mono">{run.id}</span>
        <span className={`lq-lens-material${run.scenario === 'unknown' ? ' lq-copper-text' : ''}`}>
          {m.material}
        </span>
      </h2>
      <p className="lq-lens-label">{run.label}</p>

      <div className="lq-lens-body">
        <div className="lq-lens-cols">
          <div>
            <Kicker>Task</Kicker>
            <p className="lq-lens-prose">{run.task.goal}</p>
            <Kicker>Mandate</Kicker>
            <Fact k="id" mono>
              {run.mandate.id}
            </Fact>
            <Fact k="basis">{run.mandate.basis}</Fact>
            <Fact k="requester (asserted)" mono>
              {run.mandate.requester_asserted.kind} · {run.mandate.requester_asserted.id}
            </Fact>
            <Fact k="policy" mono>
              {run.mandate.policy.label}
            </Fact>
            <Fact k="budget" mono>
              {fmtInt(run.mandate.scope.budget.tokens)} tokens · {run.mandate.scope.budget.wall_clock_minutes} min
            </Fact>
          </div>
          <div>
            <Kicker>Counts</Kicker>
            <Fact k="ledger events" mono>
              {run.events.length}
            </Fact>
            <Fact k="tool calls" mono>
              {run.toolCalls.length}
            </Fact>
            <div className="lq-lens-tiers">
              <TierChip tier="T2" /> <span className="lq-lens-tiern lq-mono">×{t2}</span>
              <TierChip tier="T1" /> <span className="lq-lens-tiern lq-mono">×{t1}</span>
            </div>
            <Kicker>Phases</Kicker>
            <ol className="lq-lens-phases">
              {run.phases.map((p, i) => (
                <li key={`${p.phase}-${i}`}>
                  <span className="lq-lens-phase">{p.phase}</span>
                  <span className="lq-mono lq-dim">{fmtClock(p.at)}</span>
                </li>
              ))}
            </ol>
          </div>
        </div>

        {/* state stories — the physical event, in words */}
        {deniedPolicy != null && (
          <div className="lq-lens-story lq-lens-story--denied">
            <p className="lq-storyhead">DENIED BY RULE · risk {deniedPolicy.risk_score.toFixed(2)}</p>
            <p className="lq-mono lq-dim">proposed: {deniedPolicy.proposed}</p>
            <p className="lq-lens-rule">“{deniedPolicy.reason}”</p>
            <p className="lq-lens-journaled">journaled before decision — no model consulted</p>
            {secondDenial != null && (
              <p className="lq-lens-rule2">
                Second denial, same lineage — risk {secondDenial.risk_score.toFixed(2)}: “
                {secondDenial.reason}”
              </p>
            )}
          </div>
        )}
        {run.scenario === 'incomplete' && (
          <div className="lq-lens-story">
            <p className="lq-storyhead">SHORT POUR — named gaps</p>
            <ul className="lq-poolplate-gaps">
              {INCOMPLETE_GAPS.map((g) => (
                <li key={g}>{g}</li>
              ))}
            </ul>
            <p className="lq-lens-prose">{run.summary}</p>
          </div>
        )}
        {run.scenario === 'unknown' && (
          <div className="lq-lens-story lq-lens-story--copper">
            <p className="lq-storyhead lq-copper-text">
              UNKNOWN_OUTCOME — neither passed nor failed; parked for a human
            </p>
            <p className="lq-lens-prose">{run.summary}</p>
          </div>
        )}
        {run.scenario === 'interrupted' && run.recovery != null && (
          <div className="lq-lens-story">
            <p className="lq-storyhead">SETTLED · STRATA — outcome {run.recovery.outcome}</p>
            <p className="lq-lens-prose">{run.summary}</p>
          </div>
        )}
        {run.scenario === 'primary' && run.bundle != null && (
          <div className="lq-lens-story">
            <p className="lq-storyhead">
              SETTLED — {run.bundle.verification.state} (exit {run.bundle.verification.exit_code})
            </p>
            <p className="lq-lens-prose">{run.summary}</p>
          </div>
        )}

        <Kicker>Caveat — verbatim</Kicker>
        <p className="lq-lens-caveat">{run.caveat}</p>
        <p className="lq-lens-vstate lq-mono">
          verification: {verificationOf(run)}
        </p>

        <div className="lq-lens-actions">
          <button type="button" className="lq-btn lq-btn--chrome" onClick={() => openRun(run.id, 'stream')}>
            Follow into the Stream
          </button>
          <button type="button" className="lq-btn" onClick={() => openRun(run.id, 'assay')}>
            Assay the bundle
          </button>
          {run.scenario === 'unknown' && (
            <button type="button" className="lq-btn lq-btn--copper" onClick={() => openRun(run.id, 'settle')}>
              Decide on the droplet
            </button>
          )}
        </div>
      </div>
    </section>
  )
}

// ── The chapter ──────────────────────────────────────────────────────────────

export function PoolChapter() {
  const { announce, openRun } = useLq()
  const [raisedId, setRaisedId] = useState<string | null>(null)
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [settling, setSettling] = useState(false)
  const blobRefs = useRef(new Map<string, SVGGElement>())

  // ONE settling animation — the first time the pool renders this session.
  useEffect(() => {
    if (poolHasSettled || prefersReducedMotion()) return
    poolHasSettled = true
    setSettling(true)
    const t = window.setTimeout(() => setSettling(false), 700)
    return () => window.clearTimeout(t)
  }, [])

  const registerRef = (id: string, el: SVGGElement | null) => {
    if (el) blobRefs.current.set(id, el)
    else blobRefs.current.delete(id)
  }

  const raise = (id: string) => {
    setRaisedId(id)
    const run = RUNS.find((r) => r.id === id)
    if (run) announce(`${run.id} raised into the lens — ${materialStateOf(run).material}`)
  }

  const closeLens = () => {
    const prev = raisedId
    setRaisedId(null)
    if (prev) {
      const el = blobRefs.current.get(prev)
      // focus returns only if that blob's pool is the visible one
      if (el && el.ownerSVGElement && el.ownerSVGElement.clientWidth > 0) el.focus()
      announce('Lens closed — focus returned to the pool')
    }
  }

  const attention = ATTENTION.slice(0, 3)

  return (
    <div className="lq-area">
      <AreaHead
        num="01"
        title="THE POOL"
        lead={
          <>
            Every run is a body of liquid metal in one pool. State is physical: work ripples,
            commitment settles into a still disc, denial hardens into a shard, missing evidence
            leaves a notch, and an unknown outcome hangs suspended — copper, never red. Raise a
            blob into the lens to read its facts typeset solid.
          </>
        }
        stateWord="executing ripples · committed settles · denied hardens · incomplete falls short · unknown suspends"
      />

      {/* visually-hidden parallel list — the pool, as plain runs */}
      <ul className="lq-sr">
        {RUNS.map((run) => (
          <li key={run.id}>
            {run.id} — {run.status}; verification {verificationOf(run)}. Caveat: {run.caveat}.{' '}
            <button type="button" className="lq-srbtn" onClick={() => raise(run.id)}>
              Raise {run.id} into the lens
            </button>
          </li>
        ))}
      </ul>

      <div className="lq-poolgrid">
        <div className="lq-poolmain">
          <div className="lq-widewrap">
            <PoolStage
              raisedId={raisedId}
              hoveredId={hoveredId}
              settling={settling}
              onRaise={raise}
              onHover={setHoveredId}
              registerRef={registerRef}
            />
          </div>
          <div className="lq-stackwrap">
            <StackedPool
              raisedId={raisedId}
              hoveredId={hoveredId}
              onRaise={raise}
              onHover={setHoveredId}
              registerRef={() => {}}
            />
          </div>
        </div>
        {raisedId != null ? (
          <LensPanel run={RUNS.find((r) => r.id === raisedId) as Run} onClose={closeLens} />
        ) : (
          <div className="lq-plate lq-lens lq-lens--empty">
            <p className="lq-kicker">The lens</p>
            <p className="lq-lens-emptyline">The lens is empty.</p>
            <p className="lq-lens-prose">
              Select a blob in the pool — it raises here, and its facts settle onto a solid plate:
              task, mandate, phases, counts, tiers, caveat. Nothing is read off the liquid itself.
            </p>
          </div>
        )}
      </div>

      {/* material states — the legend, every state has its word */}
      <section className="lq-plate lq-states" aria-labelledby="lq-states-t">
        <SectionTitle id="lq-states-t" num="1.1" title="Material states" right={<span>the contract</span>} />
        <ul className="lq-states-list">
          <li>
            <svg viewBox="-30 -30 60 60" aria-hidden="true" className="lq-state-demo">
              <defs>
                <radialGradient id="lq-merc-legend" cx="38%" cy="30%" r="85%">
                  <stop offset="0%" stopColor="#f4f8fb" />
                  <stop offset="45%" stopColor="#c9d3dc" />
                  <stop offset="100%" stopColor="#8b99a7" />
                </radialGradient>
                <radialGradient id="lq-copper-legend" cx="38%" cy="30%" r="85%">
                  <stop offset="0%" stopColor="#f4c9a8" />
                  <stop offset="48%" stopColor="#e08d5a" />
                  <stop offset="100%" stopColor="#a95f34" />
                </radialGradient>
              </defs>
              <circle className="lq-demo-body" cx={0} cy={0} r={18} />
              <circle className="lq-demo-ripple" cx={0} cy={0} r={16} />
              <circle className="lq-demo-ripple lq-demo-ripple--b" cx={0} cy={0} r={12} />
            </svg>
            <span className="lq-state-word">executing</span>
            <span className="lq-state-sub">rippling</span>
          </li>
          <li>
            <svg viewBox="-30 -30 60 60" aria-hidden="true" className="lq-state-demo">
              <circle className="lq-demo-body" cx={0} cy={0} r={16} />
              <circle className="lq-demo-rim" cx={0} cy={0} r={21} />
            </svg>
            <span className="lq-state-word">committed</span>
            <span className="lq-state-sub">settled disc</span>
          </li>
          <li>
            <svg viewBox="-30 -30 60 60" aria-hidden="true" className="lq-state-demo">
              <polygon className="lq-demo-shard" points="-16,-9 4,-19 17,2 6,17 -12,12" />
            </svg>
            <span className="lq-state-word">denied</span>
            <span className="lq-state-sub">hardened shard</span>
          </li>
          <li>
            <svg viewBox="-30 -30 60 60" aria-hidden="true" className="lq-state-demo">
              <path
                className="lq-demo-body"
                d={blobPath('demo-notch', 17, { points: 8, jitter: 0.1, dent: 0.62, dentAt: 1 })}
              />
            </svg>
            <span className="lq-state-word">incomplete</span>
            <span className="lq-state-sub">short pour</span>
          </li>
          <li>
            <svg viewBox="-30 -30 60 60" aria-hidden="true" className="lq-state-demo">
              <path className="lq-demo-body lq-demo-body--copper" d={DROPLET_PATH} transform="scale(0.42)" />
              <ellipse className="lq-demo-shadow" cx={0} cy={22} rx={12} ry={2.5} />
            </svg>
            <span className="lq-state-word lq-copper-text">unknown</span>
            <span className="lq-state-sub">suspended</span>
          </li>
        </ul>
      </section>

      {/* attention strip — copper edge, the only warm thing that demands a look */}
      <section className="lq-plate lq-attention" aria-labelledby="lq-att-t">
        <SectionTitle
          id="lq-att-t"
          num="1.2"
          title="Attention"
          right={<span>top {attention.length} · copper edge</span>}
        />
        <ul className="lq-att-list">
          {attention.map((a) => {
            const act = ATTENTION_ACTION[a.id]
            return (
              <li key={a.id} className={`lq-att-item lq-att-item--${a.severity}`}>
                <p className="lq-att-sev">{a.severity}</p>
                <div className="lq-att-body">
                  <p className="lq-att-title">{a.title}</p>
                  <p className="lq-att-detail">{a.detail}</p>
                  <p className="lq-att-meta lq-mono">
                    {a.at.replace('T', ' ').replace('Z', 'Z')}
                    {a.run_id != null && <> · {a.run_id}</>}
                  </p>
                </div>
                {a.run_id != null && act != null && (
                  <button
                    type="button"
                    className="lq-att-action"
                    onClick={() => openRun(a.run_id as string, act.area)}
                  >
                    {act.label}
                  </button>
                )}
              </li>
            )
          })}
        </ul>
      </section>

      <div className="lq-poolfoot">
        {/* workspaces — still pools */}
        <section className="lq-plate" aria-labelledby="lq-ws-t">
          <SectionTitle id="lq-ws-t" num="1.3" title="Workspaces" right={<span>still pools</span>} />
          <ul className="lq-ws-list">
            {WORKSPACES.map((w) => (
              <li key={w.path} className="lq-ws-item">
                <span className="lq-ws-disc" aria-hidden="true" />
                <div>
                  <p className="lq-ws-label">{w.label}</p>
                  <p className="lq-ws-path lq-mono">{w.path}</p>
                  <p className="lq-ws-meta lq-mono">
                    {w.runs} runs · {w.open_attention} open attention · last {w.last_activity.slice(0, 10)}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        {/* agents — flow sources */}
        <section className="lq-plate" aria-labelledby="lq-ag-t">
          <SectionTitle id="lq-ag-t" num="1.4" title="Agents" right={<span>flow sources</span>} />
          <ul className="lq-ag-list">
            {AGENTS.map((a) => (
              <li key={a.role} className={`lq-ag-item lq-ag-item--${a.kind}`}>
                <span className="lq-ag-dot" aria-hidden="true">
                  <i />
                </span>
                <div>
                  <p className="lq-ag-role">{a.role}</p>
                  <p className={`lq-ag-kind lq-mono${a.kind === 'deterministic' ? ' lq-copper-text' : ''}`}>
                    {a.kind}
                  </p>
                  <p className="lq-ag-desc">{a.description}</p>
                </div>
              </li>
            ))}
          </ul>
          <p className="lq-ag-note">
            Models propose, deterministic policy decides — the deterministic agent above carries its
            operating rule in its own description, verbatim from the ledger's policy rows.
          </p>
        </section>
      </div>
    </div>
  )
}

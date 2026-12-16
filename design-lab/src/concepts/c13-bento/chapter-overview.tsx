// ─────────────────────────────────────────────────────────────────────────────
// Concept 13 · Bento Grid OS — Area 1 “The Bento” (Overview)
// The full mosaic: every run, the attention queue, the policy flip tile, the
// ledger stream, budget, workspaces, agents, verification — one fact per tile.
// Category chips filter; focus mode dims every tile that is not the chosen run.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import type { Run } from '../../data/types'
import { AGENTS, ATTENTION, RUNS, WORKSPACES, primaryRun } from '../../data/scenario'
import {
  AreaHead,
  Chip,
  EventSpark,
  FlipTile,
  Meter,
  PhaseRing,
  StatusWord,
  TierChip,
  Tile,
  eventsSheet,
  fmtClock,
  fmtDur,
  fmtInt,
  fmtShort,
  runSheet,
  trunc,
  useBt,
} from './ui'

type Category = 'all' | 'runs' | 'evidence' | 'recovery' | 'rules'

const CATEGORIES: { key: Category; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'runs', label: 'Runs' },
  { key: 'evidence', label: 'Evidence' },
  { key: 'recovery', label: 'Recovery' },
  { key: 'rules', label: 'Rules' },
]

const OTHER_RUNS = RUNS.filter((r) => r.id !== primaryRun.id)

export function OverviewArea({ intro }: { intro: boolean }) {
  const { announce, openSheet } = useBt()
  const [cat, setCat] = useState<Category>('all')
  const [rendered, setRendered] = useState<Category>('all')
  const [leaving, setLeaving] = useState<string[]>([])
  const [focusId, setFocusId] = useState<string | null>(null)
  const timer = useRef<number | null>(null)

  // ── Category filter: tiles animate out with a 150ms fade, then reflow ────
  const applyCategory = (next: Category) => {
    if (next === cat) return
    setCat(next)
    if (timer.current != null) window.clearTimeout(timer.current)
    if (typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setRendered(next)
      setLeaving([])
      announce(`Mosaic filtered — ${labelOf(next)}`)
      return
    }
    // Everything currently shown that falls out of the filter fades out first.
    const out = TILE_CATS.filter(([, c]) => c !== next && c !== 'all').map(([id]) => id)
    setLeaving(out)
    timer.current = window.setTimeout(() => {
      setRendered(next)
      setLeaving([])
    }, 150)
    announce(`Mosaic filtered — ${labelOf(next)}`)
  }
  useEffect(() => () => {
    if (timer.current != null) window.clearTimeout(timer.current)
  }, [])

  // ── Focus mode: Esc exits ─────────────────────────────────────────────────
  useEffect(() => {
    if (focusId == null) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setFocusId(null)
        announce('Focus cleared — all tiles bright')
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [focusId, announce])

  const focusOn = (id: string) => {
    setFocusId(id)
    const r = RUNS.find((x) => x.id === id)
    announce(`Focus mode — showing tiles that belong to ${id} (${r ? r.label : 'run'}). Press Escape to clear.`)
  }

  const dim = (runs?: string[]) => focusId != null && !(runs ?? []).includes(focusId)
  const badge = (runs?: string[]) =>
    focusId != null && (runs ?? []).includes(focusId) ? (
      <span className="bt-focus-badge">focus</span>
    ) : undefined

  const show = (id: string) => rendered === 'all' || TILE_CATS.find(([i]) => i === id)?.[1] === rendered

  const heroBundle = primaryRun.bundle

  // ── Tile catalogue (id → category) ────────────────────────────────────────
  const tiles = useMemo(
    () => [
      {
        id: 'hero',
        cls: 'bt-c4 bt-r2',
        node: (
          <Tile
            label="Primary run"
            span={4}
            rows={2}
            focusRuns={[primaryRun.id]}
            dim={dim([primaryRun.id])}
            badge={badge([primaryRun.id])}
          >
            <div className="bt-hero">
              <div className="bt-hero-ring">
                <PhaseRing phases={primaryRun.phases} />
                <p className="bt-ring-note">
                  last phase <span className="bt-mono">{primaryRun.phases[primaryRun.phases.length - 1].phase}</span>
                  <br />
                  at <span className="bt-mono">{fmtClock(primaryRun.phases[primaryRun.phases.length - 1].at)}</span>
                </p>
              </div>
              <div className="bt-hero-facts">
                <p className="bt-hero-id bt-mono">{primaryRun.id}</p>
                <p className="bt-hero-label">{primaryRun.label}</p>
                <p className="bt-hero-status">
                  <StatusWord word="committed" big />
                  <span className="bt-hero-dur bt-mono">
                    {fmtDur(primaryRun.duration_ms)} · {primaryRun.events.length} events
                  </span>
                </p>
                <p className="bt-hero-caveat">{primaryRun.caveat}</p>
                <button
                  type="button"
                  className="bt-btn bt-btn--solid"
                  onClick={() => openSheet(runSheet(primaryRun))}
                >
                  Open record
                </button>
              </div>
            </div>
          </Tile>
        ),
      },
      ...OTHER_RUNS.map((r) => ({
        id: `run-${r.id}`,
        cls: 'bt-c2',
        node: <RunTile key={r.id} run={r} focused={focusId === r.id} dim={dim([r.id])} badge={badge([r.id])} onFocus={focusOn} />,
      })),
      {
        id: 'attention',
        cls: 'bt-c3',
        node: (
          <Tile
            label="Attention"
            span={3}
            className="bt-tile--amber"
            focusRuns={ATTENTION.map((a) => a.run_id).filter((x): x is string => x != null)}
            dim={dim(ATTENTION.map((a) => a.run_id).filter((x): x is string => x != null))}
            badge={badge(ATTENTION.map((a) => a.run_id).filter((x): x is string => x != null))}
            onMore={() =>
              openSheet({
                kicker: 'Attention queue',
                title: `${ATTENTION.length} open items`,
                blocks: [
                  {
                    kind: 'list',
                    title: 'All open items',
                    items: ATTENTION.map((a) => (
                      <span key={a.id}>
                        <StatusWord word={a.severity} /> · {a.title} — {a.detail}
                        <span className="bt-mono"> · {fmtClock(a.at)}</span>
                      </span>
                    )),
                  },
                  { kind: 'note', text: 'Critical items are parked for a human — nothing auto-resumes.' },
                ],
                foot: 'Mock data — no runtime connected.',
              })
            }
          >
            <div className="bt-att">
              <p className="bt-att-count bt-mono">{ATTENTION.length}</p>
              <div className="bt-att-item">
                <p className="bt-att-title">
                  <StatusWord word={ATTENTION[0].severity} /> {ATTENTION[0].title}
                </p>
                <button
                  type="button"
                  className="bt-linkish"
                  onClick={() => {
                    const r = RUNS.find((x) => x.id === ATTENTION[0].run_id)
                    if (r) openSheet(runSheet(r))
                  }}
                >
                  Open {ATTENTION[0].run_id} record
                </button>
              </div>
            </div>
          </Tile>
        ),
      },
      {
        id: 'policy',
        cls: 'bt-c3',
        node: (
          <FlipTile
            label="Policy — flip me"
            span={3}
            dim={dim([primaryRun.id])}
            badge={badge([primaryRun.id])}
            front={
              <span className="bt-flip-front">
                <span className="bt-flip-big">Deterministic policy</span>
                <span className="bt-flip-sub">
                  workspace-write profile, risk <span className="bt-mono">0.11</span>
                </span>
                <span className="bt-flip-hint">tap to read the rule</span>
              </span>
            }
            back={
              <span className="bt-flip-back">
                <span className="bt-flip-quote">
                  “{primaryRun.policy[0].reason}”
                </span>
                <span className="bt-flip-meta bt-mono">
                  sha256 {trunc(primaryRun.mandate.policy.sha256, 12)}
                </span>
                <span className="bt-journalled">journalled before decision</span>
              </span>
            }
            onFlip={(f) => announce(f ? 'Policy tile flipped — rule text and sha256 shown' : 'Policy tile flipped back')}
          />
        ),
      },
      {
        id: 'ledger',
        cls: 'bt-c3 bt-r2',
        node: (
          <Tile
            label="Ledger stream"
            span={3}
            rows={2}
            focusRuns={[primaryRun.id]}
            dim={dim([primaryRun.id])}
            badge={badge([primaryRun.id])}
            onMore={() => openSheet(eventsSheet(primaryRun))}
          >
            <ul className="bt-ledger">
              {primaryRun.events.slice(-6).map((e, i) => (
                <li
                  key={e.event_id}
                  className={`bt-ledger-row${intro ? ' bt-tickrow' : ''}`}
                  style={intro ? ({ '--i': i } as CSSProperties) : undefined}
                >
                  <span className="bt-seq bt-mono">{String(e.seq).padStart(2, '0')}</span>
                  <span className="bt-etype bt-mono">{e.event_type}</span>
                  <span className="bt-esum">{e.summary}</span>
                </li>
              ))}
            </ul>
            <p className="bt-tile-note">
              hash-chained · append-only · last {Math.min(6, primaryRun.events.length)} of{' '}
              {primaryRun.events.length} events
            </p>
          </Tile>
        ),
      },
      {
        id: 'budget',
        cls: 'bt-c2',
        node: (
          <Tile
            label="Budget — M-0421"
            span={2}
            focusRuns={[primaryRun.id]}
            dim={dim([primaryRun.id])}
            badge={badge([primaryRun.id])}
            onMore={() =>
              openSheet({
                kicker: 'Mandate budget',
                title: primaryRun.mandate.id,
                blocks: [
                  {
                    kind: 'kv',
                    rows: [
                      ['Tokens budgeted', <span className="bt-mono">{fmtInt(primaryRun.mandate.scope.budget.tokens)}</span>],
                      ['Wall clock budget', <span className="bt-mono">{primaryRun.mandate.scope.budget.wall_clock_minutes} min</span>],
                      ['Run duration (recorded)', <span className="bt-mono">{fmtDur(primaryRun.duration_ms)}</span>],
                      ['Token usage', 'not journalled in the ledger — no number is invented here'],
                    ],
                  },
                  { kind: 'note', text: 'The ledger records what happened; token spend was not one of the recorded facts for this run.' },
                ],
                foot: 'Mock data — no runtime connected.',
              })
            }
          >
            <div className="bt-meters">
              <Meter
                label="Tokens"
                valueText={fmtInt(primaryRun.mandate.scope.budget.tokens)}
                fill={null}
                note="usage not journalled — shown as a named gap, not a guess"
              />
              <Meter
                label="Wall clock"
                valueText={`${fmtDur(primaryRun.duration_ms)} of ${primaryRun.mandate.scope.budget.wall_clock_minutes}m`}
                fill={primaryRun.duration_ms / (primaryRun.mandate.scope.budget.wall_clock_minutes * 60_000)}
              />
            </div>
          </Tile>
        ),
      },
      {
        id: 'verification',
        cls: 'bt-c6',
        node: (
          <Tile
            label="Verification"
            span={6}
            focusRuns={[primaryRun.id]}
            dim={dim([primaryRun.id])}
            badge={badge([primaryRun.id])}
            onMore={() =>
              openSheet({
                kicker: 'Verification — offline verifier',
                title: heroBundle ? heroBundle.bundle_id : primaryRun.id,
                blocks: [
                  {
                    kind: 'list',
                    title: heroBundle ? `All ${heroBundle.verification.checks.length} checks` : 'Checks',
                    items: (heroBundle?.verification.checks ?? []).map((c) => (
                      <span key={c.name} className="bt-mono">
                        {c.ok ? 'PASS' : 'FAIL'} · {c.name} — {c.detail}
                      </span>
                    )),
                  },
                  heroBundle
                    ? {
                        kind: 'kv' as const,
                        rows: [
                          ['State', heroBundle.verification.state],
                          ['Exit code', <span className="bt-mono">{heroBundle.verification.exit_code}</span>],
                          ['Verified at', fmtClock(heroBundle.verification.verified_at)],
                          ['Signature', `${heroBundle.signature.algorithm} · ${heroBundle.signature.key_id}`],
                          ['Key trust', heroBundle.signature.key_trust],
                        ],
                      }
                    : { kind: 'note' as const, text: 'No attested bundle for this run.' },
                ],
                foot: 'Mock data — no runtime connected.',
              })
            }
          >
            <div className="bt-verify">
              <StatusWord word="VERIFIED" big />
              <p className="bt-verify-count bt-mono">
                {heroBundle ? `${heroBundle.verification.checks.length} of ${heroBundle.verification.checks.length} checks pass` : '—'}
              </p>
              <p className="bt-verify-sig">
                Ed25519 · <strong>self-asserted (no pin)</strong>
              </p>
            </div>
          </Tile>
        ),
      },
      {
        id: 'workspaces',
        cls: 'bt-c3',
        node: (
          <Tile
            label="Workspaces"
            span={3}
            dim={dim([])}
            onMore={() =>
              openSheet({
                kicker: 'Workspaces',
                title: `${WORKSPACES.length} local-first`,
                blocks: [
                  {
                    kind: 'list',
                    title: 'All workspaces',
                    items: WORKSPACES.map((w) => (
                      <span key={w.path}>
                        <span className="bt-mono">{w.path}</span> — {w.runs} runs · {w.open_attention} open attention ·
                        last activity {fmtShort(w.last_activity)}
                      </span>
                    )),
                  },
                  { kind: 'note', text: 'Workspaces are derived state, rebuilt by replay — the ledger is truth.' },
                ],
                foot: 'Mock data — no runtime connected.',
              })
            }
          >
            <ul className="bt-rows">
              {WORKSPACES.map((w) => (
                <li key={w.path} className="bt-rows-li">
                  <span className="bt-rows-main">
                    {w.label} <span className="bt-mono bt-rows-dim">{w.runs} runs</span>
                  </span>
                  <span className={`bt-rows-att${w.open_attention > 0 ? ' has-open' : ''}`}>
                    {w.open_attention > 0 ? `${w.open_attention} open` : fmtShort(w.last_activity)}
                  </span>
                </li>
              ))}
            </ul>
          </Tile>
        ),
      },
      {
        id: 'agents',
        cls: 'bt-c3',
        node: (
          <Tile
            label="Agents"
            span={3}
            dim={dim([])}
            onMore={() =>
              openSheet({
                kicker: 'Agents — the cast',
                title: `${AGENTS.length} roles`,
                blocks: [
                  {
                    kind: 'list',
                    title: 'All roles',
                    items: AGENTS.map((a) => (
                      <span key={a.role}>
                        {a.role} ({a.kind}) — {a.description}
                      </span>
                    )),
                  },
                  { kind: 'note', text: 'Models propose; deterministic policy decides. No model is ever consulted on a permission.' },
                ],
                foot: 'Mock data — no runtime connected.',
              })
            }
          >
            <ul className="bt-rows">
              {AGENTS.map((a) => (
                <li key={a.role} className="bt-rows-li">
                  <span className="bt-rows-main">{a.role}</span>
                  <span className={`bt-kind bt-kind--${a.kind}`}>{a.kind}</span>
                </li>
              ))}
            </ul>
          </Tile>
        ),
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [focusId, intro],
  )

  const visibleTiles = tiles.filter((t) => show(t.id))

  return (
    <div>
      <AreaHead
        num="01"
        kicker="Overview"
        title="The Bento"
        lead={
          <>
            Every fact in its own box: five runs, one attention queue, one rule
            that flips. Tiles rearrange in your head — the mosaic is the map.
          </>
        }
        meta={
          <div className="bt-controls">
            <div className="bt-chips" role="group" aria-label="Filter the mosaic by category">
              {CATEGORIES.map((c) => (
                <Chip key={c.key} on={cat === c.key} onClick={() => applyCategory(c.key)}>
                  {c.label}
                </Chip>
              ))}
            </div>
            {focusId != null && (
              <Chip
                on={false}
                onClick={() => {
                  setFocusId(null)
                  announce('Focus cleared — all tiles bright')
                }}
                label="Clear focus mode"
              >
                Clear focus · {focusId}
              </Chip>
            )}
          </div>
        }
      />

      <div className={`bt-grid${focusId != null ? ' is-focused' : ''}`}>
        {visibleTiles.map((t) => (
          <div
            key={t.id}
            className={`bt-cell ${t.cls}${leaving.includes(t.id) ? ' is-leaving' : ''}`}
          >
            {t.node}
          </div>
        ))}
      </div>

      <p className="bt-grid-note">
        {focusId != null
          ? `Focus mode — tiles that do not belong to ${focusId} are dimmed. Escape clears.`
          : 'Select “Focus run” on any run tile to dim the rest of the mosaic.'}
      </p>
    </div>
  )
}

// ── Run tile — id, honest status word, tiers, sparkline, focus + more ────────

function RunTile({
  run,
  focused,
  dim,
  badge,
  onFocus,
}: {
  run: Run
  focused: boolean
  dim: boolean
  badge: ReactNode
  onFocus: (id: string) => void
}) {
  const { openSheet } = useBt()
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  return (
    <Tile
      label={run.label}
      span={2}
      dim={dim}
      badge={badge}
      onMore={() => openSheet(runSheet(run))}
      className={focused ? 'is-focus-run' : undefined}
    >
      <div className="bt-run">
        <div className="bt-run-top">
          <p className="bt-run-id bt-mono">{run.id}</p>
          <StatusWord word={run.status} />
        </div>
        <p className="bt-run-goal">{run.task.goal}</p>
        <div className="bt-run-tiers">
          {t2 > 0 && (
            <span className="bt-tierwrap">
              <TierChip tier="T2" /> <span className="bt-mono">×{t2}</span>
            </span>
          )}
          {t1 > 0 && (
            <span className="bt-tierwrap">
              <TierChip tier="T1" /> <span className="bt-mono">×{t1}</span>
            </span>
          )}
        </div>
        <EventSpark events={run.events} />
        <div className="bt-run-actions">
          <button type="button" className="bt-btn bt-btn--quiet" onClick={() => onFocus(run.id)}>
            Focus run
          </button>
        </div>
      </div>
    </Tile>
  )
}

// ── helpers ─────────────────────────────────────────────────────────────────

function labelOf(c: Category): string {
  return CATEGORIES.find((x) => x.key === c)?.label ?? 'All'
}

const TILE_CATS: [string, Category][] = [
  ['hero', 'runs'],
  ['run-run-91bd0e', 'runs'],
  ['run-run-c447a1', 'runs'],
  ['run-run-e8d92b', 'runs'],
  ['run-run-5b6f30', 'runs'],
  ['attention', 'recovery'],
  ['policy', 'rules'],
  ['ledger', 'evidence'],
  ['budget', 'rules'],
  ['verification', 'evidence'],
  ['workspaces', 'runs'],
  ['agents', 'rules'],
]

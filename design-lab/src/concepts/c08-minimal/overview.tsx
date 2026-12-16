// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism (Stille) — Overview
//
// One quiet list of runs, the selected run's facts beneath it, then Attention
// and Workspaces. Vertical rhythm only — no modules, no tiling.
// ─────────────────────────────────────────────────────────────────────────────
import { useEffect, useMemo, useRef, useState } from 'react'

import { ATTENTION, RUNS, WORKSPACES, primaryRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  Dot,
  FactSheet,
  Section,
  SEV_LABEL,
  SEV_TONE,
  STATUS_LABEL,
  STATUS_TONE,
  ViewHead,
  fmtDate,
  fmtDur,
  focusId,
  handleListKeys,
  runVerification,
  stagger,
  useMn,
  type MnArea,
} from './ui'

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'committed', label: 'Committed' },
  { id: 'blocked', label: 'Blocked' },
  { id: 'recovered', label: 'Recovered' },
  { id: 'incomplete', label: 'Incomplete' },
  { id: 'unknown', label: 'Unknown' },
] as const

type FilterId = (typeof FILTERS)[number]['id']

/** Each attention item points at the area where a human can act on it. */
const ATT_AREA: Record<string, MnArea> = {
  'att-1': 'recovery',
  'att-2': 'evidence',
  'att-3': 'recovery',
  'att-4': 'authority',
}

export function Overview() {
  const { openRun } = useMn()
  const [filter, setFilter] = useState<FilterId>('all')
  const [q, setQ] = useState('')
  const [detailId, setDetailId] = useState(primaryRun.id)
  const [cursor, setCursor] = useState(0)
  const [goDetail, setGoDetail] = useState(false)
  const detailRef = useRef<HTMLElement>(null)

  const runs = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return RUNS.filter((r) => {
      if (filter !== 'all' && r.status !== filter) return false
      if (!needle) return true
      return `${r.id} ${r.label} ${r.task.goal} ${r.status}`.toLowerCase().includes(needle)
    })
  }, [filter, q])

  useEffect(() => {
    if (cursor >= runs.length) setCursor(Math.max(0, runs.length - 1))
  }, [runs.length, cursor])

  useEffect(() => {
    if (goDetail) {
      detailRef.current?.focus()
      setGoDetail(false)
    }
  }, [goDetail, detailId])

  const detail = useMemo(
    () => RUNS.find((r) => r.id === detailId) ?? primaryRun,
    [detailId],
  )

  const select = (run: Run, viaKeyboard: boolean) => {
    setDetailId(run.id)
    if (viaKeyboard) setGoDetail(true)
  }

  return (
    <div className="mn-view">
      <ViewHead
        title="Overview"
        lead="Five runs in one workspace — committed, blocked, recovered, incomplete and unknown. Select a run to read its facts."
        note="Trust the work, not the summary."
      />

      {/* ── Runs: the one list ─────────────────────────────────────────── */}
      <Section
        id="mn-runs"
        title="Runs"
        aside={
          <span className="mn-toggle" role="group" aria-label="Filter runs by status">
            {FILTERS.map((f, i) => (
              <span key={f.id} className="mn-toggle-wrap">
                {i > 0 && <span className="mn-sep" aria-hidden="true">·</span>}
                <button
                  type="button"
                  className={filter === f.id ? 'is-active' : ''}
                  aria-pressed={filter === f.id}
                  onClick={() => setFilter(f.id)}
                >
                  {f.label}
                </button>
              </span>
            ))}
          </span>
        }
      >
        <div className="mn-searchoffset mn-noprint">
          <input
            className="mn-search"
            type="search"
            aria-label="Search runs"
            placeholder="Search runs…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>

        {runs.length === 0 ? (
          <p className="mn-empty">No runs match. <button type="button" className="mn-linkbtn" onClick={() => { setQ(''); setFilter('all') }}>Clear</button></p>
        ) : (
          <ul
            className="mn-rows"
            aria-label="Runs"
            onKeyDown={(e) => handleListKeys(e, '.mn-runrow')}
          >
            {runs.map((r, i) => {
              const v = runVerification(r)
              const selected = r.id === detailId
              return (
                <li key={r.id} className="mn-rise" style={stagger(i)}>
                  <button
                    type="button"
                    id={`mn-runrow-${r.id}`}
                    className={`mn-runrow${selected ? ' is-selected' : ''}`}
                    tabIndex={i === cursor ? 0 : -1}
                    aria-current={selected ? 'true' : undefined}
                    onFocus={() => setCursor(i)}
                    onClick={(e) => {
                      setCursor(i)
                      select(r, e.detail === 0)
                    }}
                  >
                    <span className="mn-runrow-l1">
                      <span className="mn-runrow-status">
                        <Dot tone={STATUS_TONE[r.status]} />
                        {STATUS_LABEL[r.status]}
                      </span>
                      <span className="mn-runrow-id">{r.id}</span>
                      <span className="mn-runrow-date">{fmtDate(r.started_at)}</span>
                    </span>
                    <span className="mn-runrow-l2">
                      <span className="mn-runrow-goal">{r.task.goal}</span>
                      <span className="mn-runrow-meta">
                        <span className="mn-vstate">{v.text}</span>
                        <span aria-hidden="true">·</span>
                        <span>{fmtDur(r.duration_ms)}</span>
                      </span>
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        )}
      </Section>

      {/* ── The selected run, in place ─────────────────────────────────── */}
      <section
        ref={detailRef}
        tabIndex={-1}
        className="mn-section mn-runfact"
        aria-labelledby="mn-runfact-h"
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault()
            focusId(`mn-runrow-${detailId}`)
          }
        }}
      >
        <div className="mn-section-head">
          <h2 id="mn-runfact-h">{detail.label}</h2>
        </div>
        <p className="mn-small mn-grey mn-runfact-sub">
          <span className="mn-tab">{detail.id}</span> · <span className="mn-vstate">{runVerification(detail).text}</span>
          {' · '}
          <button
            type="button"
            className="mn-linkbtn"
            onClick={() => openRun(detail.id, 'runs')}
          >
            Open execution detail →
          </button>
        </p>
        <FactSheet run={detail} />
      </section>

      {/* ── Attention ──────────────────────────────────────────────────── */}
      <Section id="mn-attention" title="Attention">
        <ul
          className="mn-rows"
          aria-label="Attention items"
          onKeyDown={(e) => handleListKeys(e, '.mn-attrow')}
        >
          {ATTENTION.map((a, i) => (
            <li key={a.id} className="mn-rise" style={stagger(i)}>
              <button
                type="button"
                className="mn-attrow"
                tabIndex={i === 0 ? 0 : -1}
                onClick={() => {
                  const target = ATT_AREA[a.id] ?? 'overview'
                  if (a.run_id) openRun(a.run_id, target)
                  else openRun(primaryRun.id, target)
                }}
              >
                <span className="mn-attrow-l1">
                  <span className="mn-runrow-status">
                    <Dot tone={SEV_TONE[a.severity]} />
                    {SEV_LABEL[a.severity]}
                  </span>
                  <span className="mn-attrow-title">{a.title}</span>
                  <span className="mn-runrow-date">{fmtDate(a.at)}</span>
                </span>
                <span className="mn-attrow-l2">{a.detail}</span>
              </button>
            </li>
          ))}
        </ul>
      </Section>

      {/* ── Workspaces ─────────────────────────────────────────────────── */}
      <Section id="mn-workspaces" title="Workspaces">
        <ul className="mn-rows" aria-label="Workspaces">
          {WORKSPACES.map((w, i) => (
            <li key={w.path} className="mn-wsrow mn-rise" style={stagger(i)}>
              <p className="mn-wsrow-l1">
                <span className="mn-wsrow-label">{w.label}</span>
                <span className="mn-wsrow-path">{w.path}</span>
              </p>
              <p className="mn-small mn-grey">
                {w.runs} {w.runs === 1 ? 'run' : 'runs'} · {w.open_attention} open attention · last activity {fmtDate(w.last_activity)}
              </p>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  )
}

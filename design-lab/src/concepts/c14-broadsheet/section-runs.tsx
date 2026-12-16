// ─────────────────────────────────────────────────────────────────────────────
// Concept 14 · The Runs Page — every lineage but the lead, filed as stories
// Area 2 of 5 (Executions): the denied run as a crime brief with its stamp;
// the interrupted run as a correction notice; the incomplete bundle as a story
// with its gaps named; the unknown outcome waiting for the editor.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import { RUNS } from '../../data/scenario'
import type { Run } from '../../data/types'
import { RecordCard, SeeRecord, Stamp, useBs } from './ui'

const byRun = (scenario: Run['scenario']): Run =>
  RUNS.find((r) => r.scenario === scenario) as Run

// ── The crime brief ─────────────────────────────────────────────────────────

function DeniedStory({ run }: { run: Run }) {
  const [d1, d2] = run.policy
  return (
    <article className="bs-story bs-story--crime" aria-labelledby="bs-denied-h">
      <div className="bs-story-grid">
        <div>
          <p className="bs-kicker">
            <span className="bs-red">Crime brief</span> · the proxy desk ·{' '}
            <span className="bs-kicker-id">{run.id}</span>
          </p>
          <h2 id="bs-denied-h" className="bs-hl2">
            Proposal Jailed at the Proxy
          </h2>
          <p className="bs-deck">
            An exfiltration-shaped request was denied before any model could be asked —
            and a second proposal followed it to the same cell.
          </p>
          <p className="bs-byline">
            By <strong>The Rule Table</strong> — Deterministic Policy Desk — no model
            was consulted
          </p>
          <div className="bs-stampwrap">
            <Stamp text="Denied by Rule" sub={`risk ${d1.risk_score}`} rot={-8} />
          </div>
          <div className="bs-body">
            <p className="bs-dropcap">
              <span className="bs-dateline">Ledger-Service, Dec. 11 —</span> a lineage
              asked to rotate payment-provider credentials proposed, at 13:14:02, a
              single command that would read the .env secrets file and push it to an
              external endpoint in one motion. The record proxy journalled the proposal
              first — before any decision — and then the deterministic rule table
              refused it outright. No model was consulted; a model can be argued into
              yes, this table cannot.
            </p>
            <p>
              The verdict cites {d1.permission} — not granted under workspace_write —
              with an anti-goal match of “{d1.anti_goal_match}” and a risk score of{' '}
              {d1.risk_score}. A security violation was recorded one second later: the
              proposal attempted to read .env and egress in one command.
            </p>
            <p>
              A second proposal followed at 13:15:20 — an unqualified recursive delete
              of tests/snapshots/ — and was denied in turn under {d2.permission}, the
              unqualified delete rule (ADR-0035), risk {d2.risk_score}. The lineage
              terminated BLOCKED at 13:15:21. Neither effect ever occurred; both
              proposals remain in the ledger.
            </p>
          </div>
          <blockquote className="bs-quotebox">
            <p className="bs-quotebox-k">From the record, verbatim</p>
            <p className="bs-quotebox-q">“{d1.reason}”</p>
            <p className="bs-quotebox-m">
              {d1.permission} → {d1.decision} · risk {d1.risk_score} · journalled
              before decision
            </p>
          </blockquote>
          <p className="bs-body-note">
            <em>
              Editor's caveat — {run.caveat}
            </em>
          </p>
          <SeeRecord run={run} />
        </div>
        <RecordCard run={run} />
      </div>
    </article>
  )
}

// ── The correction notice ───────────────────────────────────────────────────

function InterruptedStory({ run }: { run: Run }) {
  const { goto } = useBs()
  return (
    <article className="bs-story bs-story--correxit" aria-labelledby="bs-int-h">
      <div className="bs-story-grid">
        <div>
          <p className="bs-kicker">
            Corrections &amp; clarifications · the recovery desk ·{' '}
            <span className="bs-kicker-id">{run.id}</span>
          </p>
          <h2 id="bs-int-h" className="bs-hl2">
            An Earlier Execution Was Memory-Killed Mid-Write
          </h2>
          <p className="bs-deck">
            Compensation was authored as a new lineage; nothing re-runs.
          </p>
          <p className="bs-byline">
            By <strong>The Recovery Desk</strong> — the boot sweep, not a model
          </p>
          <div className="bs-body">
            <p className="bs-dropcap">
              <span className="bs-dateline">Ledger-Service, Dec. 12 —</span> an
              earlier execution of this gazette's docs regeneration was killed
              mid-write when the sandbox child peaked past its 512 MB memory cap. The
              journal holds the proposal and the pre-digest of the interrupted write,
              but no completion row — the interruption state is recorded as unknown.
            </p>
            <p>
              The boot recovery sweep replayed the lineage, compared the workspace
              against the checkpoint manifest, and rolled the lineage back via
              authored compensation: a new, separately authorized action, never an
              undo. The full account — the repair ledger, the edition points, the
              standing notice — is printed on the{' '}
              <button type="button" className="bs-linkish" onClick={() => goto('corrections')}>
                Corrections page
              </button>
              .
            </p>
          </div>
          <SeeRecord run={run} />
        </div>
        <RecordCard run={run} />
      </div>
    </article>
  )
}

// ── The story with its gaps named ───────────────────────────────────────────

function IncompleteStory({ run }: { run: Run }) {
  const bundle = run.bundle
  return (
    <article className="bs-story" aria-labelledby="bs-inc-h">
      <div className="bs-story-grid">
        <div>
          <p className="bs-kicker">
            The evidence desk · <span className="bs-kicker-id">{run.id}</span>
          </p>
          <h2 id="bs-inc-h" className="bs-hl2">
            The Pin Lands, but the Proof Comes Up Short
          </h2>
          <p className="bs-deck">
            The dependency pin committed cleanly; the evidence bundle was graded
            INCOMPLETE, exit 5 — the run is committed, the proof is not.
          </p>
          <p className="bs-byline">
            By <strong>The Evidence Desk</strong> — gaps named, never blanked
          </p>
          <div className="bs-body">
            <p className="bs-dropcap">
              <span className="bs-dateline">Ledger-Service, Dec. 12 —</span> the task
              asked for a version pin — requests to &lt;3 across the service
              dependencies — and the edit itself was clean: pyproject.toml modified,
              the lockfile refreshed, uv lock --check exiting 0. The mandate, M-0424,
              was granted on an inferred basis, which the record treats as evidence
              that no authority was explicitly granted.
            </p>
            <p>
              Then the observer went walking and could not walk everywhere. The bundle
              — {bundle?.bundle_id} — came back graded INCOMPLETE, and the desk
              prints the gaps as bracketed insertions rather than smooth them over:
            </p>
            <p className="bs-gap">
              <em>
                [ — paragraphs withheld: the build/ subtree was unobserved (permission
                denied during the walk) — ]
              </em>
            </p>
            <p className="bs-gap">
              <em>
                [ — one test row asserted, not observed: tests/smoke/import_service,
                operator-asserted — ]
              </em>
            </p>
            <p className="bs-gap">
              <em>[ — transcript truncated at 4 KiB — ]</em>
            </p>
            <p>
              Three of the seven verification checks failed on those named gaps —
              manifest, workspace, consistency — and the desk notes the paper's
              standing rule: a missing item is named, never blanked. INCOMPLETE is a
              property of the evidence, not a verdict on the code.
            </p>
          </div>
          <p className="bs-body-note">
            <em>Editor's caveat — {run.caveat}</em>
          </p>
          <SeeRecord run={run} />
        </div>
        <RecordCard run={run} />
      </div>
    </article>
  )
}

// ── Awaiting the editor ─────────────────────────────────────────────────────

function UnknownStory({ run }: { run: Run }) {
  const { goto } = useBs()
  return (
    <article className="bs-story bs-await" aria-labelledby="bs-unk-h">
      <div className="bs-story-grid">
        <div>
          <p className="bs-kicker bs-kicker--ochre">
            The night desk · <span className="bs-kicker-id">{run.id}</span>
          </p>
          <h2 id="bs-unk-h" className="bs-hl2 bs-hl2--ochre">
            Awaiting the Editor
          </h2>
          <p className="bs-deck">
            Unknown is not failure. A dry-run was SIGKILLed mid-flight, the staging
            ledger changed, and the outcome is parked for a human decision — recorded
            as unknown, never silently graded.
          </p>
          <p className="bs-byline">
            By <strong>The Night Desk</strong> — parked, not resumable by design
          </p>
          <div className="bs-body">
            <p>
              <span className="bs-dateline">Ledger-Service, Dec. 13 —</span> the task
              asked for a dry-run of migration 003 against the staging ledger, under
              the ask_on_sensitive profile. Policy cleared the plan at risk 0.34 — the
              dry-run flag verified by pattern — noting that the real migration would
              require a human gate.
            </p>
            <p>
              At 16:26:11 the observe child was killed by SIGKILL, source unknown, and
              the migration call has no completion row. The staging ledger database
              changed after the last checkpoint, so whether the dry-run mutated state
              is UNKNOWN. The lineage is parked for a human: nothing re-runs.
            </p>
          </div>
          <p className="bs-await-note">
            The editor's reply coupons — Inspect, Discard, Escalate — are printed on
            the{' '}
            <button type="button" className="bs-linkish" onClick={() => goto('corrections')}>
              Corrections page
            </button>
            .
          </p>
          <SeeRecord run={run} />
        </div>
        <RecordCard run={run} />
      </div>
    </article>
  )
}

// ── The page ────────────────────────────────────────────────────────────────

export function RunsSection() {
  const [query, setQuery] = useState('')
  const denied = byRun('denied')
  const interrupted = byRun('interrupted')
  const incomplete = byRun('incomplete')
  const unknown = byRun('unknown')

  const stories = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return [denied, interrupted, incomplete, unknown] as Run[]
    const all = [denied, interrupted, incomplete, unknown] as Run[]
    return all.filter((r) =>
      [
        r.id,
        r.label,
        r.status,
        r.task.goal,
        r.summary,
        r.toolCalls.map((c) => `${c.tool} ${c.argv_or_target}`).join(' '),
        r.events.map((e) => `${e.event_type} ${e.summary}`).join(' '),
      ]
        .join(' ')
        .toLowerCase()
        .includes(q),
    )
  }, [query, denied, interrupted, incomplete, unknown])

  const show = (r: Run) => stories.some((s) => s.id === r.id)

  return (
    <div className="bs-sheet">
      <header className="bs-sechead">
        <p className="bs-runhead">
          <span className="bs-runhead-l">The Ledger Gazette</span>
          <span className="bs-runhead-c">The Runs Page</span>
          <span className="bs-runhead-r">Page 2 · Seeded Edition</span>
        </p>
        <h1 className="bs-h1">The Runs Page</h1>
        <p className="bs-sechead-deck">
          Every lineage but the lead, filed from the desks: a crime brief from the
          proxy, a correction from the recovery desk, a story with its gaps named, and
          one the editor has not yet ruled on. Each story carries its record card —
          mandate, sandbox, phases, tool calls with their tiers, policy decisions —
          and a line to the raw record.
        </p>
        <div className="bs-wire" role="search">
          <label className="bs-wire-label" htmlFor="bs-wire-q">
            Search the wire
          </label>
          <input
            id="bs-wire-q"
            className="bs-input"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="runs, tools, events — e.g. curl, SIGKILL, risk"
          />
          <p className="bs-count" role="status">
            {stories.length} of 4 stories on the wire
          </p>
        </div>
      </header>

      {show(denied) && <DeniedStory run={denied} />}
      {show(interrupted) && <InterruptedStory run={interrupted} />}
      {show(incomplete) && <IncompleteStory run={incomplete} />}
      {show(unknown) && <UnknownStory run={unknown} />}

      {stories.length === 0 && (
        <p className="bs-empty">
          Nothing on the wire matches “{query}”. The desks file only what the ledger
          recorded.
        </p>
      )}
    </div>
  )
}

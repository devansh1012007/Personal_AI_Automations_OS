// ─────────────────────────────────────────────────────────────────────────────
// Concept 14 · Front Page — the masthead, the lead story, the fold, the briefs
// Area 1 of 5 (Overview): all five runs at a glance, workspaces (the bureaus),
// agents (the masthead staff) and the attention queue (pressing matters).
// ─────────────────────────────────────────────────────────────────────────────

import type { Run } from '../../data/types'
import { AGENTS, ATTENTION, PRODUCT, RUNS, WORKSPACES, primaryRun } from '../../data/scenario'
import {
  PhaseHalftone,
  SeeRecord,
  fmtDateShort,
  fmtTime,
  useBs,
  verificationOf,
} from './ui'

const SEV_LABEL: Record<string, string> = {
  critical: 'Pressing',
  warning: 'Noted',
  info: 'For the record',
}

function Brief({ run, lead }: { run: Run; lead?: boolean }) {
  const { goto, openRecord } = useBs()
  return (
    <article className="bs-brief">
      <h3 className="bs-brief-h">
        {lead ? 'The lead story, continued — ' : ''}
        {run.label}
      </h3>
      <p className="bs-brief-meta">
        {run.id} · {run.status} · {verificationOf(run)} · filed {fmtDateShort(run.started_at)}
      </p>
      <p className="bs-brief-body">{run.summary}</p>
      <p className="bs-brief-note">
        <em>Editor's caveat — {run.caveat}</em>
      </p>
      <p className="bs-brief-actions">
        <button type="button" className="bs-linkish" onClick={() => openRecord(run.id)}>
          See the record →
        </button>
        {!lead && (
          <>
            <span aria-hidden="true"> · </span>
            <button type="button" className="bs-linkish" onClick={() => goto('runs')}>
              Full story, Runs page →
            </button>
          </>
        )}
      </p>
    </article>
  )
}

export function FrontSection() {
  const { goto, openRecord } = useBs()

  const leadStory = (
    <article className="bs-story" aria-labelledby="bs-lead-h">
      <p className="bs-kicker">
        Lead story · the primary run ·{' '}
        <span className="bs-kicker-id">{primaryRun.id}</span>
      </p>
      <h2 id="bs-lead-h" className="bs-hl">
        Async Migration Clears All Seven Checks
      </h2>
      <p className="bs-deck">
        Flaky reconciliation test fixed and LedgerClient migrated to the async
        interface under an explicit mandate — the offline verifier returned VERIFIED,
        exit 0, at 09:49:31Z.
      </p>
      <p className="bs-byline">
        By <strong>The Rule Table</strong> — Deterministic Policy Desk — no model was
        consulted
      </p>

      <div className="bs-leadgrid">
        <div className="bs-story-plate">
          <PhaseHalftone run={primaryRun} />
        </div>
        <div className="bs-body bs-cols-3">
          <p className="bs-dropcap">
            <span className="bs-dateline">Ledger-Service, Dec. 11 —</span> a coding
            agent acting under an explicit mandate fixed the flaky reconciliation test
            and migrated LedgerClient to the async interface in the payments module on
            Thursday, and by 09:49 the offline verifier had run all seven checks and
            returned VERIFIED with exit 0 — the first lineage of this edition to clear
            the gazette's proof desk.
          </p>
          <p>
            The mandate, M-0421, was granted on an explicit basis to requester{' '}
            {primaryRun.mandate.requester_asserted.id}, whose identity assurance is
            recorded honestly as asserted, under the workspace-write profile
            (workspace_write @ 5f2e9c1) — a budget of{' '}
            {primaryRun.mandate.scope.budget.tokens.toLocaleString('en-US')} tokens and{' '}
            {primaryRun.mandate.scope.budget.wall_clock_minutes} minutes of wall clock.
          </p>
          <p>
            Deterministic policy cleared the five-step plan — reproduce, fix client,
            migrate calls, test, attest — at 09:41:27 with a risk score of 0.11 and no
            human gate required. Eight tool calls crossed the record proxy as Mediated
            (T2) rows; an observe sweep then read the workspace from the outside as
            Observed (T1): four changed files, worktree dirty, head unchanged.
          </p>
          <p>
            The first attempt was honest work that failed honestly: the flake
            reproduced deterministically (pytest exit 1, two failing), the rewrite of
            ledger_client.py landed 96 additions against 41 deletions, three call sites
            were migrated to await, the full suite passed 39 of 39, and ruff found
            nothing — until validation refused the pass for lint drift on line length
            in reconcile.py.
          </p>
          <p>
            Attempt 2 re-entered execution with a single-line fix, the suite went green
            again — 39 passed — and the mutation was committed at 09:48:44 with owner
            and authority trail attached.
          </p>
          <p>
            The attested bundle, bundle-2e91ab7c, holds six sections chained from
            genesis and signed with Ed25519. Verification passed all seven checks. The
            proof desk notes, without blinking: 38 of the 39 passing tests were
            observed, one was operator-asserted — recorded, not proven — and the
            signing key is self-asserted (no pin): integrity is proven, key trust is
            not.
          </p>
          <p>
            “{primaryRun.caveat}”
          </p>
        </div>
      </div>

      <SeeRecord run={primaryRun} />
    </article>
  )

  return (
    <div className="bs-sheet">
      {/* ── The masthead ─────────────────────────────────────────────────── */}
      <header className="bs-masthead">
        <div className="bs-mast-folio" role="group" aria-label="Folio line">
          <span className="bs-folio-cell">Price: one mandate</span>
          <span className="bs-folio-cell bs-folio-c">
            Vol. IV · No. 42 · Seeded Edition · 2026-12-13
          </span>
          <span className="bs-folio-cell">PAA {PRODUCT.version}</span>
        </div>
        <div className="bs-rule-dbl" />
        <h1 className="bs-mast-name">The Ledger Gazette</h1>
        <p className="bs-mast-sub">
          The morning broadsheet of the evidence runtime · {PRODUCT.full}
        </p>
        <div className="bs-rule-dbl" />
        <div className="bs-mast-tagline">
          <p className="bs-mast-motto">“Trust the work, not the summary.”</p>
          <p className="bs-mast-principle">
            The ledger is truth. Models propose; deterministic policy decides.
          </p>
        </div>
        <div className="bs-rule-heavy" />
      </header>

      {leadStory}

      {/* ── The fold ─────────────────────────────────────────────────────── */}
      <div className="bs-fold" aria-hidden="true">
        <span className="bs-fold-label">The Fold</span>
      </div>

      {/* ── Below the fold: briefs + rail ───────────────────────────────── */}
      <div className="bs-btf">
        <section className="bs-briefs" aria-labelledby="bs-briefs-h">
          <h2 id="bs-briefs-h" className="bs-sec-h">
            In This Edition
          </h2>
          <p className="bs-sec-note">
            Every lineage of the edition, at a glance. The paper files each run as a
            story; the ledger files it as evidence. {RUNS.length} runs below.
          </p>
          <div className="bs-briefs-list">
            {RUNS.map((run, i) => (
              <Brief key={run.id} run={run} lead={i === 0} />
            ))}
          </div>
        </section>

        <aside className="bs-rail">
          <section className="bs-railbox" aria-labelledby="bs-att-h">
            <h2 id="bs-att-h" className="bs-sec-h">
              Pressing Matters
            </h2>
            <ul className="bs-att">
              {ATTENTION.map((a) => (
                <li key={a.id} className="bs-att-item">
                  <p className={`bs-att-sev${a.severity === 'critical' ? ' is-critical' : ''}`}>
                    {SEV_LABEL[a.severity] ?? a.severity} · {fmtTime(a.at)}
                  </p>
                  <p className="bs-att-title">{a.title}</p>
                  <p className="bs-att-detail">{a.detail}</p>
                  {a.run_id != null && (
                    <p className="bs-att-meta">
                      <button
                        type="button"
                        className="bs-linkish"
                        onClick={() => openRecord(a.run_id as string)}
                      >
                        See the record — {a.run_id} →
                      </button>
                    </p>
                  )}
                </li>
              ))}
            </ul>
          </section>

          <section className="bs-railbox" aria-labelledby="bs-ws-h">
            <h2 id="bs-ws-h" className="bs-sec-h">
              The Bureaus
            </h2>
            <ul className="bs-ws">
              {WORKSPACES.map((w) => (
                <li key={w.path}>
                  <p className="bs-ws-label">
                    {w.label} <span className="bs-ws-runs">· {w.runs} runs</span>
                  </p>
                  <p className="bs-ws-path">{w.path}</p>
                  <p className="bs-ws-meta">
                    open attention: {w.open_attention} · last activity {fmtTime(w.last_activity)}
                  </p>
                </li>
              ))}
            </ul>
            <p className="bs-sec-note">
              Workspaces are derived state, rebuilt by replay — the ledger is truth.
            </p>
          </section>

          <section className="bs-railbox" aria-labelledby="bs-staff-h">
            <h2 id="bs-staff-h" className="bs-sec-h">
              The Masthead — who decides
            </h2>
            <ul className="bs-staff">
              {AGENTS.map((ag) => (
                <li key={ag.role}>
                  <p className="bs-staff-role">
                    {ag.role}{' '}
                    <span
                      className={`bs-staff-kind${
                        ag.kind === 'deterministic' ? ' is-det' : ag.kind === 'observer' ? ' is-obs' : ''
                      }`}
                    >
                      {ag.kind}
                    </span>
                  </p>
                  <p className="bs-staff-desc">{ag.description}</p>
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>

      <p className="bs-frontfoot">
        The exhibits for the lead story are filed on the{' '}
        <button type="button" className="bs-linkish" onClick={() => goto('exhibits')}>
          Exhibits page
        </button>
        ; the rules that governed it run in the{' '}
        <button type="button" className="bs-linkish" onClick={() => goto('classifieds')}>
          Classifieds
        </button>
        .
      </p>
    </div>
  )
}

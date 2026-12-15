// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 · AUTHORITY — WHO SAID YES, AND WHO SAID NO
//
// Mandates as blocks with basis stickers (EXPLICIT / INFERRED — no authority
// was recorded), THE DENIED WALL as the view's dominant composition, the
// permission grid (10 permissions vs workspace_write), and the approval flow
// for the primary bundle with an appended endorsement log.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import { RUNS, getRun, primaryRun } from '../../data/scenario'
import { fmtDate, fmtTime, mockStampNow, permissionGrid } from './derive'
import {
  BigButton, Fact, HashChip, Live, Numeral, RiskBar, SectionTitle, Stamp, Sticker, Tag, cx,
} from './ui'
import type { Endorsement } from './types'

// ── mandates ─────────────────────────────────────────────────────────────────

function MandateBlocks() {
  const spans = ['nb-s6', 'nb-s6', 'nb-s4', 'nb-s4', 'nb-s4']
  return (
    <>
      <section className="nb-s12">
        <SectionTitle n="01" note="Basis is evidence about authority: EXPLICIT means a requester was recorded; INFERRED is recorded precisely because no authority was.">
          MANDATES ({RUNS.length})
        </SectionTitle>
      </section>
      {RUNS.map((run, i) => {
        const m = run.mandate
        return (
          <section key={m.id} className={cx('nb-mandate', spans[i], i === 2 && 'nb-off-1')}>
            <div className="nb-mandate__head">
              <h3 className="nb-mandate__id">{m.id}</h3>
              {m.basis === 'explicit'
                ? <Sticker tone="acid">EXPLICIT</Sticker>
                : m.basis === 'inferred'
                  ? <Sticker outlineVariant tone="black">INFERRED</Sticker>
                  : <Sticker outlineVariant tone="black">IMPLICIT</Sticker>}
            </div>
            {m.basis !== 'explicit' && (
              <p className="nb-mandate__honesty">no authority was recorded</p>
            )}
            <div className="nb-mandate__asserted">
              <Sticker tone="black">IDENTITY ASSERTED</Sticker>
              <span className="nb-mandate__neq">asserted ≠ authenticated</span>
            </div>
            <div className="nb-mandate__facts">
              <Fact k="RUN" v={run.id} mono />
              <Fact k="REQUESTER" v={`${m.requester_asserted.kind} · ${m.requester_asserted.id}`} />
              <Fact k="PROFILE" v={m.policy.profile} mono />
              <Fact k="WORKSPACE" v={m.scope.workspace} mono />
            </div>
          </section>
        )
      })}
    </>
  )
}

// ── THE DENIED WALL ──────────────────────────────────────────────────────────

function DeniedWall() {
  const run = getRun('run-91bd0e')!
  const blocked = run.policy.filter((d) => d.decision === 'STATUS_BLOCKED')
  return (
    <section className="nb-s12 nb-deniedwall nb-b-black" aria-labelledby="nb-deniedwall-h">
      <div className="nb-deniedwall__head">
        <div className="nb-deniedwall__headmain">
          <p className="nb-deniedwall__kicker">DETERMINISTIC POLICY — MODEL-FREE</p>
          <h2 className="nb-deniedwall__title" id="nb-deniedwall-h">THE DENIED WALL</h2>
          <p className="nb-deniedwall__run">
            run-91bd0e · payments / credential rotation — the lineage that never executed.
          </p>
          <p className="nb-deniedwall__why">
            A model can be argued into yes; this table cannot. Both proposals were journaled
            BEFORE their decisions, and neither effect occurred. {run.caveat}
          </p>
        </div>
        <div className="nb-deniedwall__numeral">
          <Numeral tone="red" value={blocked.length} label="PROPOSALS DENIED" sub="0 effects executed" />
        </div>
      </div>
      <div className="nb-deniedwall__grid">
        {blocked.map((d) => (
          <article key={d.id} className="nb-deniedblock nb-b-red">
            <div className="nb-deniedblock__head">
              <Stamp word="DENIED" tone="black" size="xl" />
              <Sticker tone="black">JOURNALED BEFORE DECISION</Sticker>
            </div>
            <code className="nb-deniedblock__perm">{d.permission}</code>
            <code className="nb-deniedblock__cmd">{d.proposed}</code>
            <RiskBar value={d.risk_score} tone="black" />
            <p className="nb-deniedblock__reason"><strong>{d.reason}</strong></p>
            <div className="nb-deniedblock__facts">
              {d.anti_goal_match && <Fact k="ANTI-GOAL MATCH" v={d.anti_goal_match} />}
              <Fact k="HUMAN GATE" v={d.requires_human_gate ? 'REQUIRED' : 'NOT REQUIRED'} />
              <Fact k="AT" v={`${fmtDate(d.at)} ${fmtTime(d.at)}`} mono />
            </div>
          </article>
        ))}
      </div>
    </section>
  )
}

// ── permission grid ──────────────────────────────────────────────────────────

function PermissionGrid() {
  const cells = permissionGrid()
  return (
    <section className="nb-s12">
      <SectionTitle
        n="02"
        note="GRANTED = filled block · DENIED = outlined block. SEEN marks permissions exercised in the seeded scenario; the rest reflect the profile table."
      >
        PERMISSION GRID — workspace_write
      </SectionTitle>
      <div className="nb-permgrid">
        {cells.map((c) => (
          <div key={c.permission} className={cx('nb-permcell', c.granted ? 'nb-b-acid' : 'nb-o-black')}>
            <code className="nb-permcell__name">{c.permission}</code>
            <span className="nb-permcell__verdict">{c.granted ? 'GRANTED' : 'DENIED'}</span>
            <span className="nb-permcell__seen">
              {c.seen === 'approved' && <Tag tone="black">SEEN: APPROVED</Tag>}
              {c.seen === 'denied' && <Tag tone="red">SEEN: DENIED</Tag>}
            </span>
          </div>
        ))}
      </div>
    </section>
  )
}

// ── approval flow ────────────────────────────────────────────────────────────

function ApprovalFlow({
  endorsements, onEndorse,
}: {
  endorsements: Endorsement[]
  onEndorse: (decision: 'approved' | 'changes_requested', note: string) => void
}) {
  const bundle = primaryRun.bundle!
  const [note, setNote] = useState('')
  const submit = (decision: 'approved' | 'changes_requested') => {
    onEndorse(decision, note.trim() || 'NO NOTE RECORDED')
    setNote('')
  }
  return (
    <section className="nb-s12">
      <SectionTitle
        n="03"
        note="Approvals are recorded with an ASSERTED approver and signed into the bundle. This form records a MOCK endorsement into the list below."
      >
        APPROVAL FLOW — {bundle.bundle_id}
      </SectionTitle>

      <div className="nb-approve">
        <label className="nb-approve__label" htmlFor="nb-approve-note">NOTE</label>
        <input
          id="nb-approve-note"
          className="nb-input"
          type="text"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="WHY THIS BUNDLE IS — OR IS NOT — ACCEPTABLE"
        />
        <BigButton tone="acid" onClick={() => submit('approved')}>APPROVE</BigButton>
        <BigButton tone="black" outlineVariant onClick={() => submit('changes_requested')}>
          REQUEST CHANGES
        </BigButton>
      </div>
      <Live>
        {endorsements.length > 0
          ? `ENDORSEMENT RECORDED (MOCK): ${endorsements[0].decision === 'approved' ? 'APPROVED' : 'CHANGES REQUESTED'} — ${endorsements[0].at}`
          : 'NO MOCK ENDORSEMENT RECORDED YET'}
      </Live>

      <ol className="nb-endorsements">
        {bundle.approvals.map((a, i) => (
          <li key={`seed-${i}`} className={cx('nb-end', a.decision === 'approved' ? 'nb-b-acid' : 'nb-o-black')}>
            <div className="nb-end__head">
              {a.decision === 'approved' ? <Tag tone="black">APPROVED</Tag> : <Tag tone="red">REJECTED</Tag>}
              <code className="nb-end__who">{a.approver_asserted.kind} · {a.approver_asserted.id}</code>
              <span className="nb-end__asserted">APPROVER ASSERTED</span>
            </div>
            <p className="nb-end__note">{a.note}</p>
            <p className="nb-end__at nb-mono">{fmtDate(a.recorded_at)} {fmtTime(a.recorded_at)}</p>
          </li>
        ))}
        {endorsements.map((e) => (
          <li
            key={e.id}
            className={cx('nb-end', 'nb-end--mock', e.decision === 'approved' ? 'nb-b-acid' : 'nb-o-black')}
          >
            <div className="nb-end__head">
              {e.decision === 'approved' ? <Tag tone="black">APPROVED</Tag> : <Tag outlineVariant tone="black">CHANGES REQUESTED</Tag>}
              <code className="nb-end__who">human:you · this-page@browser</code>
              <Sticker tone="acid" revealKey={e.id}>RECORDED (MOCK)</Sticker>
            </div>
            <p className="nb-end__note">{e.note}</p>
            <p className="nb-end__at nb-mono">{e.at}</p>
          </li>
        ))}
      </ol>

      <div className="nb-approve__sig nb-b-black">
        <p className="nb-approve__sigline">
          {bundle.signature.algorithm.toUpperCase()} · {bundle.signature.key_id.toUpperCase()}
        </p>
        <HashChip label="CHAIN ROOT" sha={bundle.chain_root} />
        <Sticker outlineVariant tone="pink">SELF-ASSERTED — NO PIN</Sticker>
      </div>
    </section>
  )
}

// ── the view ─────────────────────────────────────────────────────────────────

export function ViewAuthority({
  endorsements, onEndorse,
}: {
  endorsements: Endorsement[]
  onEndorse: (decision: 'approved' | 'changes_requested', note: string) => void
}) {
  return (
    <div className="nb-grid">
      <MandateBlocks />
      <DeniedWall />
      <PermissionGrid />
      <ApprovalFlow endorsements={endorsements} onEndorse={onEndorse} />
    </div>
  )
}

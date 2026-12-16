import { Suspense, useState } from 'react'
import { Link } from 'react-router-dom'
import { CONCEPTS, type ConceptMeta } from '../concepts/registry'
import { PRODUCT, RUNS, DESIGN_LAB } from '../data/scenario'
import './gallery.css'

function Tile({ meta }: { meta: ConceptMeta }) {
  const TileImpl = meta.previewTile
  return (
    <Suspense fallback={<div className="g-tile g-tile--loading" />}>
      <TileImpl />
    </Suspense>
  )
}

function BriefDrawer({ meta, open, onClose }: { meta: ConceptMeta; open: boolean; onClose: () => void }) {
  if (!open) return null
  return (
    <div className="g-drawer-backdrop" onClick={onClose} role="presentation">
      <aside
        className="g-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={`Design brief — ${meta.name}`}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="g-drawer__head">
          <div>
            <p className="g-drawer__kicker">Exhibit {meta.num} · {meta.studio}</p>
            <h2 className="g-drawer__title">{meta.name}</h2>
          </div>
          <button className="g-drawer__close" onClick={onClose} aria-label="Close brief">
            Close
          </button>
        </header>

        <p className="g-drawer__philosophy">{meta.philosophy}</p>
        <p className="g-drawer__brief">{meta.brief}</p>

        <section className="g-drawer__section">
          <h3>Moodboard</h3>
          <div className="g-swatches">
            {meta.palette.map((p) => (
              <div key={p.hex} className="g-swatch">
                <span className="g-swatch__chip" style={{ background: p.hex }} />
                <span className="g-swatch__name">{p.name}</span>
                <span className="g-swatch__hex">{p.hex}</span>
              </div>
            ))}
          </div>
          <p className="g-drawer__type"><strong>Type.</strong> {meta.typeSystem}</p>
        </section>

        <section className="g-drawer__section">
          <h3>System dimensions</h3>
          <dl className="g-dims">
            {(
              [
                ['Navigation', meta.dimensions.navigation],
                ['Information architecture', meta.dimensions.informationArchitecture],
                ['Layout', meta.dimensions.layout],
                ['Typography', meta.dimensions.typography],
                ['Color', meta.dimensions.color],
                ['Surfaces', meta.dimensions.surfaces],
                ['Data visualization', meta.dimensions.dataVisualization],
                ['Density', meta.dimensions.density],
                ['Motion', meta.dimensions.motion],
                ['Interaction', meta.dimensions.interaction],
              ] as [string, string][]
            ).map(([k, v]) => (
              <div className="g-dim" key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="g-drawer__section">
          <h3>Research lineage</h3>
          <ul className="g-refs">
            {meta.references.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </section>

        <Link className="g-drawer__enter" to={`/design-lab/${meta.slug}`}>
          Open the prototype →
        </Link>
      </aside>
    </div>
  )
}

function ConceptCard({ meta }: { meta: ConceptMeta }) {
  const [briefOpen, setBriefOpen] = useState(false)
  return (
    <article className="g-card" data-num={meta.num}>
      <div className="g-card__tile">
        <Tile meta={meta} />
      </div>
      <div className="g-card__body">
        <p className="g-card__studio"><span className="g-card__num" aria-hidden>{meta.num}</span> {meta.studio}</p>
        <h2 className="g-card__name">
          <Link to={`/design-lab/${meta.slug}`}>{meta.name}</Link>
        </h2>
        <p className="g-card__philosophy">{meta.philosophy}</p>
        <div className="g-card__palette" aria-hidden>
          {meta.palette.map((p) => (
            <span key={p.hex} style={{ background: p.hex }} title={`${p.name} ${p.hex}`} />
          ))}
        </div>
        <div className="g-card__actions">
          <Link className="g-card__open" to={`/design-lab/${meta.slug}`}>
            Open prototype
          </Link>
          <button className="g-card__brief" onClick={() => setBriefOpen(true)}>
            Design brief
          </button>
        </div>
      </div>
      <BriefDrawer meta={meta} open={briefOpen} onClose={() => setBriefOpen(false)} />
    </article>
  )
}

const SCENARIOS = [
  { key: 'primary', label: 'Primary — mandated run, verified evidence', hint: 'The full honest loop: mandate → policy → sandbox → T2 calls → T1 sweep → diff & tests → attested bundle → verification.' },
  { key: 'denied', label: 'Denied — deterministic policy refuses', hint: 'An exfiltration-shaped proposal is journaled before its decision and denied. No model is consulted.' },
  { key: 'interrupted', label: 'Interrupted — crash, reconciliation, rollback', hint: 'Memory-killed mid-write; the boot sweep reconciles drift and authors compensation as a new lineage.' },
  { key: 'incomplete', label: 'Incomplete — evidence with named gaps', hint: 'The bundle is graded INCOMPLETE: an unobserved subtree, an asserted test, a truncated transcript.' },
  { key: 'unknown', label: 'Unknown — outcome parked for a human', hint: 'SIGKILL mid-run, workspace changed. Unknown is not failure; nothing re-runs; a human decides.' },
]

export default function Gallery() {
  return (
    <div className="g-page">
      <header className="g-header">
        <div className="g-header__bar">
          <span className="g-header__mark" aria-hidden />
          <span className="g-header__crumb">PAA · Design Exploration</span>
          <Link to="/design-lab/compare" className="g-header__compare">
            Compare all twenty →
          </Link>
        </div>
        <div className="g-hero">
          <p className="g-hero__kicker">The {PRODUCT.name} Design Lab</p>
          <h1 className="g-hero__title">Twenty studios imagine one runtime.</h1>
          <p className="g-hero__lede">
            {PRODUCT.name} is a local-first, event-sourced runtime for authority, evidence and recoverable
            agent work — <em>{PRODUCT.tagline}</em> This lab is a deliberately independent
            re-imagination of its interface: twenty fully working concepts, each with its own design
            system, information architecture and interaction philosophy — including two additions the
            second wave asked for directly: a conversational chat interface (11) and a calm ambient
            agent (12). None of them derives from an
            existing PAA interface — there is no existing web interface to derive from. They share
            only the product truth underneath: the same five scenarios, the same honest vocabulary,
            the same seeded data.
          </p>
          <div className="g-hero__meta">
            <span>{CONCEPTS.length} concepts</span>
            <span>{RUNS.length} shared scenarios</span>
            <span>Mock data only — no runtime connected</span>
          </div>
        </div>
      </header>

      <section className="g-scenarios" aria-label="The shared scenarios">
        <h2 className="g-scenarios__title">What every concept must prove</h2>
        <p className="g-scenarios__lede">
          Open any exhibit and you can trace the same five situations. The concepts differ in how
          they organize, frame and narrate them — not in what the product does.
        </p>
        <ol className="g-scenarios__list">
          {SCENARIOS.map((s, i) => (
            <li key={s.key}>
              <span className="g-scenarios__n">{String(i + 1).padStart(2, '0')}</span>
              <div>
                <strong>{s.label}</strong>
                <span>{s.hint}</span>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <main className="g-grid" aria-label="Concept gallery">
        {CONCEPTS.map((meta) => (
          <ConceptCard key={meta.slug} meta={meta} />
        ))}
      </main>

      <footer className="g-footer">
        <p>{DESIGN_LAB.note}</p>
        <p>
          Research manifest and design directions live in <code>docs/design-exploration/</code> in the
          repository. Feature branch: <code>feat/paa-web-gui-design-exploration</code>.
        </p>
      </footer>
    </div>
  )
}

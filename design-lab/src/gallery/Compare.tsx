import { Link } from 'react-router-dom'
import { CONCEPTS, DIMENSION_KEYS } from '../concepts/registry'
import './gallery.css'

export default function Compare() {
  return (
    <div className="g-page">
      <header className="g-header">
        <div className="g-header__bar">
          <span className="g-header__mark" aria-hidden />
          <span className="g-header__crumb">PAA · Design Exploration</span>
          <Link to="/design-lab" className="g-header__compare">
            ← Back to the gallery
          </Link>
        </div>
        <div className="g-hero">
          <p className="g-hero__kicker">Comparison</p>
          <h1 className="g-hero__title">One product, twenty design philosophies.</h1>
          <p className="g-hero__lede">
            The diversity test is structural, not cosmetic. Read any row left to right: the same
            product constraint is answered by twenty different navigation models, layout systems,
            typographic voices and motion languages. If two columns agree on a dimension, that is a
            coincidence of the product, not a shared template — every concept was briefed and built
            against its own system.
          </p>
        </div>
      </header>

      <main className="g-compare">
        <div className="g-compare__scroll" role="region" aria-label="Comparison matrix" tabIndex={0}>
          <table className="g-compare__table">
            <thead>
              <tr>
                <th scope="col" className="g-compare__corner">
                  <span className="g-visually-hidden">Dimension</span>
                </th>
                {CONCEPTS.map((c) => (
                  <th key={c.slug} scope="col" className="g-compare__th">
                    <span className="g-compare__num">{c.num}</span>
                    <Link to={`/design-lab/${c.slug}`} className="g-compare__name">
                      {c.name}
                    </Link>
                    <span className="g-compare__studio">{c.studio}</span>
                    <span className="g-compare__palette" aria-hidden>
                      {c.palette.map((p) => (
                        <i key={p.hex} style={{ background: p.hex }} />
                      ))}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {DIMENSION_KEYS.map(({ key, label }, idx) => (
                <tr key={key} className={idx % 2 === 1 ? 'g-compare__alt' : undefined}>
                  <th scope="row" className="g-compare__rowhead">
                    {label}
                  </th>
                  {CONCEPTS.map((c) => (
                    <td key={c.slug} className="g-compare__td">
                      {c.dimensions[key]}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="g-compare__hint" aria-hidden="true">
          The matrix scrolls horizontally — all twenty columns continue past the edge.
        </p>

        <section className="g-compare__guide">
          <h2>How to judge them</h2>
          <ol>
            <li>
              <strong>Open the same scenario in two concepts.</strong> Find <code>run-91bd0e</code>{' '}
              (the denied exfiltration attempt) in the cockpit, then in the dossier. One pins it to
              a stream; the other footnotes it in a chapter. Both must tell you: journaled before
              the decision, denied by rule, no model consulted.
            </li>
            <li>
              <strong>Check the honesty floor.</strong> Every concept must distinguish Mediated (T2)
              from Observed (T1) from Asserted; every signature must read “self-asserted”, never
              “trusted”; the unknown outcome must never be colored as failure.
            </li>
            <li>
              <strong>Resize it.</strong> Every concept is intentional at 1440 and at 390 — not
              scaled down, rethought.
            </li>
            <li>
              <strong>Watch it move.</strong> Each motion language is distinct — precision fades,
              telemetry pulses, page turns, mechanical snaps, depth transitions, poster snaps,
              signal flow, quiet fades, phosphor streams, soft springs; then the second wave: message
              rises and seal stamps, slow breathing presence, tile pops, paper folds, holo sweeps and
              radar locks, slow growth, soft presses, tram glides, gooey morphs, and 8-bit steps.
            </li>
          </ol>
        </section>
      </main>

      <footer className="g-footer">
        <p>All prototypes render the same seeded mock scenario from <code>src/data/scenario.ts</code>.</p>
      </footer>
    </div>
  )
}

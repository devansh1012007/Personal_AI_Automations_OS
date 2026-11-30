"""The docs site: a rendered view of the in-tree documentation, nothing else.

The in-tree markdown (``docs/``, ``README.md``, ``AGENTS.md``) is the source
of truth, and the conventions lock (:mod:`paa.docsgraph`, asserted over by
:mod:`tests.conventions.test_docs_references`) keeps its citations honest.
This package is the layout layer the polish roadmap (§3) calls for: a static
generator that reads the in-tree markdown and the citation graph and renders
HTML pages — never a second copy of any content, and never any prose of its
own.

Two boundaries, both mechanical:

* **content**: every sentence on a rendered page comes from the in-tree docs
  verbatim; the site's own strings are labels and markup only
  (:mod:`paa.docssite.layout`), and the render gate asserts it;
* **artefacts**: the output directory is generated, never committed — the
  source of truth stays in-tree, always.

The door is ``python -m paa.docssite`` — render with ``--out``, or run the
same gate the CI test runs with ``--check``.
"""

from __future__ import annotations

from paa.docssite.render import Page, RenderOptions, RenderResult, render_site, write_site

__all__ = [
    "Page",
    "RenderOptions",
    "RenderResult",
    "render_site",
    "write_site",
]

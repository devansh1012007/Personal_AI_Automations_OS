"""The layout layer: markup, styles, labels — and no prose, by construction.

Every string in this file is either structure (HTML, CSS) or a short label.
The boundary the roadmap draws — "the site layer never contains prose" — is
enforced mechanically by the render gate: it walks this file's string
literals and fails on any sentence-shaped one (a run of natural-language
words, or sentence punctuation), and it proves that the fixed text a rendered
page carries is drawn from this file alone.

If a page needs words this file does not have, the words belong in a
document under ``docs/`` — content lives in the tree, layout lives here.
"""

from __future__ import annotations

import html

#: The site's own name — a label, not a sentence.
SITE_NAME = "paa"

#: The generated index page.
LABEL_INDEX = "Index"

#: The two pages the roadmap names as the site's justification: the
#: compatibility matrix (``docs/modules/authoring.md``'s table) and the ADR
#: index (``docs/adr/README.md``'s table).
LABEL_MATRIX = "Compatibility matrix"
LABEL_ADR_INDEX = "ADR index"

#: The per-page link to the page's in-tree source file.
LABEL_SOURCE = "Source"

#: Section labels for the corpus groups the index page renders.
LABEL_ROOT_FILES = "root"

_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — {site_name}</title>
<style>
{css}
</style>
</head>
<body>
<nav class="nav">
<div class="nav-inner">
<a class="nav-home" href="{home}">{site_name}</a>
{nav_links}
</div>
</nav>
<main class="main">
<header class="page-head">
<h1 class="page-title">{title}</h1>
{source_link}
</header>
<article class="page-body">
{body}
</article>
</main>
</body>
</html>
"""

_CSS = """
:root {
  color-scheme: light dark;
  --ink: #1b1f24;
  --ink-soft: #5b6470;
  --line: #d9dee4;
  --paper: #ffffff;
  --accent: #0b5cad;
  --paper-soft: #f4f6f8;
}
@media (prefers-color-scheme: dark) {
  :root {
    --ink: #d7dce2;
    --ink-soft: #98a2ad;
    --line: #3a4048;
    --paper: #14171b;
    --accent: #7cb3ec;
    --paper-soft: #1d2126;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  color: var(--ink);
  background: var(--paper);
  line-height: 1.6;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.nav {
  border-bottom: 1px solid var(--line);
  background: var(--paper-soft);
}
.nav-inner {
  max-width: 64rem;
  margin: 0 auto;
  padding: 0.4rem 1rem;
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem 0.9rem;
  align-items: baseline;
}
.nav-home { font-weight: 650; }
.nav a { color: var(--ink-soft); }
.nav a:hover { color: var(--accent); }
.main {
  max-width: 64rem;
  margin: 0 auto;
  padding: 1.4rem 1rem 4rem;
}
.page-head {
  display: flex;
  align-items: baseline;
  gap: 1rem;
  border-bottom: 1px solid var(--line);
  margin-bottom: 1.2rem;
}
.page-title { margin: 0; font-size: 1.55rem; }
.source-link { color: var(--ink-soft); font-size: 0.85rem; white-space: nowrap; }
.page-body h1 { font-size: 1.35rem; }
.page-body h2 { border-bottom: 1px solid var(--line); padding-bottom: 0.2rem; }
.page-body img { max-width: 100%; }
.page-body table {
  border-collapse: collapse;
  display: block;
  overflow-x: auto;
  max-width: 100%;
}
.page-body th, .page-body td {
  border: 1px solid var(--line);
  padding: 0.3rem 0.6rem;
  text-align: left;
  vertical-align: top;
}
.page-body th { background: var(--paper-soft); }
.page-body code {
  font-family: ui-monospace, "Cascadia Code", Menlo, Consolas, monospace;
  font-size: 0.9em;
  background: var(--paper-soft);
  border-radius: 3px;
  padding: 0.08em 0.3em;
}
.page-body pre {
  background: var(--paper-soft);
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 0.8rem 1rem;
  overflow-x: auto;
}
.page-body pre code { background: none; padding: 0; }
.page-body blockquote {
  border-left: 3px solid var(--line);
  margin-left: 0;
  padding-left: 1rem;
  color: var(--ink-soft);
}
a.citation { border-bottom: 1px dotted var(--accent); }
a.citation code { background: none; color: var(--accent); padding: 0; }
.index-groups { list-style: none; padding: 0; }
.index-groups > li { margin: 1rem 0; }
.index-group-label {
  font-weight: 650;
  border-bottom: 1px solid var(--line);
}
.index-pages { list-style: none; padding: 0.2rem 0 0 0; }
.index-pages li { margin: 0.15rem 0; }
"""


def page(title: str, body: str, nav_links: str, home: str, source_link: str) -> str:
    """Wrap a rendered body in the site's page skeleton.

    :param title: the page title — content-derived (a document's own heading)
        or a label from this module.
    :param body: the rendered HTML of the page's content.
    :param nav_links: the rendered navigation anchors.
    :param home: the href of the site's index page.
    :param source_link: the rendered anchor to the page's in-tree source, or
        the empty string for generated pages.
    :return: the full HTML document.
    """
    return _HTML.format(
        title=title,
        css=_CSS,
        nav_links=nav_links,
        home=home,
        site_name=SITE_NAME,
        source_link=source_link,
        body=body,
    )


def anchor(href: str, text: str, css_class: str = "") -> str:
    """One navigation anchor.

    :param href: the link target, already URL-encoded.
    :param text: the anchor text — a label or content-derived name. Escaped
        here, so callers pass raw text (a document title with ``&`` or ``<``
        is safe); there is no need to escape at the call site, and doing so
        double-escapes.
    :param css_class: an optional class name.
    :return: the ``<a>`` element.
    """
    class_attr = f' class="{css_class}"' if css_class else ""
    return f'<a{class_attr} href="{href}">{html.escape(text)}</a>'

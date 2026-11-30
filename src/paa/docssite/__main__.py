"""The site's terminal door — render to a directory, or run the gate.

``python -m paa.docssite --out site/`` renders the site (the in-tree
markdown laid out as HTML pages; the output directory is generated, never
committed). ``python -m paa.docssite --check`` runs the same four gates the
suite runs — :func:`paa.docssite.render_gate.run_gates` is the one implementation
both call — and prints one evidence line per gate.

Exit codes: 0 the render or the gate held; 1 a gate refused (named); 2
usage. The door never writes when ``--check`` is given.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from paa.docssite.render import render_site, write_site
from paa.docssite.render_gate import run_gates

#: The default output directory, relative to the working directory. The
#: name is git-ignored; the source of truth stays in-tree, always.
DEFAULT_OUT = Path("site")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m paa.docssite",
        description=(
            "Render the docs site: a layout view of the in-tree markdown, "
            "never a second copy. --check runs the render gates instead."
        ),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help=f"Write the rendered site to this directory (default: {DEFAULT_OUT}).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "Run the render gates (defects, determinism, citation links, "
            "the no-prose boundary) and exit 0/1 — nothing is written."
        ),
    )
    args = parser.parse_args(argv)

    if args.check:
        held, lines = run_gates()
        print("docs site render gate" + ("" if held else " — REFUSED"))
        for line in lines:
            print(f"  {line}")
        return 0 if held else 1

    out = args.out if args.out is not None else DEFAULT_OUT
    result = render_site()
    write_site(result, out)
    print(f"wrote {len(result.pages)} pages to {out}")
    if result.defects:
        for defect in result.defects[:10]:
            print(f"  defect: {defect}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

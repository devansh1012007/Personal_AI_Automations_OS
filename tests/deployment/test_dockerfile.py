"""Static lock on the base Dockerfile's wheelhouse groups (issue #58).

The base image's install list is derived from ``pyproject.toml`` metadata
by the ``groups = (...)`` tuple in the wheelhouse stage's heredoc
(``Dockerfile:65``): the tuple names the extras the *server* image
installs. Commit ``ecfa3b29`` added ``tui`` to it — the "Textual/TUI works
in the default container" half of issue #58 — but no test pinned that: a
"simplification" of the tuple would pass review and only surface as
``paa chat`` refusing at its Textual probe in a freshly built image,
which is exactly the observed-today note the issue was filed about.

The ``embeddings`` extra's deliberate **absence** from the tuple is the
other half of its contract: the base image stays torch-free
(``Dockerfile:27-31``, ADR-0042), a property CI's embed-image job asserts
on a real build — this module is the static half of the same contract, so
the tuple and the CI job cannot drift apart. No docker is needed or
invoked (the same shape as ``tests/deployment/test_dockerfile_embed.py``).
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "Dockerfile"


def _groups() -> tuple[str, ...]:
    text = DOCKERFILE.read_text(encoding="utf-8")
    match = re.search(r"^groups = \(([^)]*)\)$", text, re.M)
    assert match is not None, "the base Dockerfile carries no wheelhouse groups tuple"
    return tuple(part.strip().strip("\"'") for part in match.group(1).split(","))


def test_the_wheelhouse_groups_include_the_tui_extra() -> None:
    """The default image carries Textual: ``tui`` is in the groups tuple.

    The fail-first pin for the TUI half of issue #58: without ``tui`` in
    the tuple, a fresh image refuses ``paa chat`` at the Textual probe
    with the "install the [tui] extra" refusal — the exact experience the
    issue was filed to fix. Commit ``ecfa3b29`` added it; this test is
    what keeps it from silently regressing.
    """
    assert "tui" in _groups(), (
        f"the base Dockerfile's wheelhouse groups are {_groups()!r} — the "
        "tui extra must be installed in the default image (issue #58)"
    )


def test_the_wheelhouse_groups_exclude_the_embeddings_extra() -> None:
    """The base image stays torch-free: ``embeddings`` is not in the tuple.

    The heavyweight embeddings extra belongs to the derived image
    (ADR-0042), and CI's embed-image job asserts the property by building
    the base image and importing ``sentence_transformers`` — which must
    fail. This is the static half: the tuple cannot name the extra the CI
    job refuses to find.
    """
    assert "embeddings" not in _groups(), (
        f"the base Dockerfile's wheelhouse groups are {_groups()!r} — the "
        "embeddings extra belongs to the derived image only (ADR-0042: the "
        "base stays torch-free)"
    )

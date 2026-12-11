"""The attestation suite needs the asymmetric signing backend.

``paa[attest]`` supplies ``cryptography``; a minimal install can still import
every attest module (the optional import is function-local), but it cannot
produce or verify a real Ed25519 bundle. Skip the directory at collection,
the same way ``tests/api`` and the live storage suites skip for their extras:
a skipped dependency is a missing dependency, not a green result.

Invocation constraint (documented remedy): this skip executes at pytest
config-parse time in *this* conftest, and a ``Skipped`` raised there is a
``BaseException`` nothing catches on a short-circuited run — so
``pytest tests/attest`` on a minimal install dies with a raw skip traceback
instead of reporting ``1 skipped``. The supported invocation is the repo's
whole-run entry point (``pytest`` from the root, or ``pytest tests/``), where
the skip is surfaced cleanly. A crash-free direct-invocation story needs a
``collect_ignore`` seam coordinated in the parent ``tests/conftest.py``
across the ``tests/api`` and ``tests/tui`` sibling conftests, or per-module
``pytest.importorskip`` calls in each attest test file — coordination across
three suites' files, not a change this conftest can make alone.
"""

from __future__ import annotations

import pytest

pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")

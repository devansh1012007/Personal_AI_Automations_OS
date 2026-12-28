"""The record demo proves the tamper refusal before publishing it (issue #369).

``scripts/record_demo.py`` used to copy the run dir to ``tampered-example``,
write ``flipped-byte-refusal.txt``, and only then assert
``flip.returncode != 0``. A ``paa record verify`` that unexpectedly exited 0
on the tampered record fired the assert *after* the demo directory had been
published half-built — ``flipped-byte-refusal.txt`` claiming a refusal that
did not happen. The tamper leg is now staged outside the demo and the refusal
asserted before any tamper-leg file is written into ``DEMO``. This lock holds
the script to that shape: the moment a publish crawls back above the assert,
the old failure mode has returned.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_SCRIPT = REPO_ROOT / "scripts" / "record_demo.py"


def _tree() -> ast.Module:
    """The demo script's AST, parsed once per test."""
    return ast.parse(DEMO_SCRIPT.read_text(encoding="utf-8"))


def _is_demo_join(node: ast.AST, name: str) -> bool:
    """True for the ``DEMO / name`` expressions — the demo's publish paths."""
    return (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Div)
        and isinstance(node.left, ast.Name)
        and node.left.id == "DEMO"
        and isinstance(node.right, ast.Constant)
        and node.right.value == name
    )


def _refusal_asserts(tree: ast.Module) -> list[ast.Assert]:
    """The ``assert flip.returncode != 0`` statements — the refusal proof."""
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assert)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Attribute)
        and node.test.left.attr == "returncode"
        and isinstance(node.test.left.value, ast.Name)
        and node.test.left.value.id == "flip"
        and len(node.test.ops) == 1
        and isinstance(node.test.ops[0], ast.NotEq)
        and len(node.test.comparators) == 1
        and isinstance(node.test.comparators[0], ast.Constant)
        and node.test.comparators[0].value == 0
    ]


def _tamper_leg_publishes(tree: ast.Module) -> list[ast.Call]:
    """The writes that publish the tamper leg into the demo directory.

    Two calls, and only these: the run-dir copy into
    ``DEMO / "tampered-example"`` and the refusal write on
    ``DEMO / "flipped-byte-refusal.txt"``. Staged writes under a temp dir
    (``tampered / "record.jsonl"`` …) are deliberately not ``DEMO`` joins and
    do not match.
    """
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and (
            (
                node.func.attr == "copytree"
                and len(node.args) >= 2
                and _is_demo_join(node.args[1], "tampered-example")
            )
            or (
                node.func.attr == "write_text"
                and _is_demo_join(node.func.value, "flipped-byte-refusal.txt")
            )
        )
    ]


def test_the_refusal_is_asserted_exactly_once() -> None:
    """The demo still proves the flipped-byte refusal (the assert exists)."""
    assert len(_refusal_asserts(_tree())) == 1, (
        "the demo must assert `flip.returncode != 0` exactly once — a demo "
        "that no longer proves the tamper refusal is not a demo"
    )


def test_both_tamper_leg_publishes_exist() -> None:
    """Both halves of the tamper leg are still published into the demo."""
    assert len(_tamper_leg_publishes(_tree())) == 2, (
        "the tamper leg must publish exactly the tampered-example copy and "
        "flipped-byte-refusal.txt — a missing half is a half-built demo"
    )


def test_the_refusal_is_proven_before_any_tamper_leg_file_is_published() -> None:
    """The refusal assert precedes both tamper-leg writes into DEMO.

    Issue #369's exact failure mode: ``paa record verify`` exiting 0 on the
    tampered record used to fire the assert only after ``tampered-example/``
    and ``flipped-byte-refusal.txt`` were already written — a published
    refusal that did not happen. The writes must stay below the assert.
    """
    refusal = _refusal_asserts(_tree())
    assert refusal, "no refusal assert found — nothing to order against"
    for publish in _tamper_leg_publishes(_tree()):
        assert publish.lineno > refusal[0].lineno, (
            f"scripts/record_demo.py publishes a tamper-leg file at line "
            f"{publish.lineno} before asserting the refusal at line "
            f"{refusal[0].lineno} — the assert must fire first so an "
            "unexpected green verify aborts with nothing half-built "
            "(issue #369)"
        )

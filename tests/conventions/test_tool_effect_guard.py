"""The tool-effect guard: a mutating built-in with no classification fails CI.

The plan's sentence this file enforces (P-107): *"enumerate every tool flagged
mutating and assert each attaches an effect or is explicitly classified
irreversible."* Before this guard, nothing connected the two axes that
sentence joins — mutation *classification* is a set of string globs
(:data:`paa.coder.permissions.DEFAULT_MUTATING_TOOLS`, plus the three runtime
names in :data:`paa.coder.agent.MUTATING_RUNTIME_TOOLS`), while effect
*attachment* is code in each tool's producer. A tool named unluckily escapes
the globs and mutates silently; a tool named luckily is refused in PLAN mode
but still attaches no effect, and ``paa rollback`` is blind to it either way.
The classification registry :mod:`paa.effect_classification` is the
declarative bridge — one row per mutating built-in naming its outcome — and
this file is the lock that keeps the bridge complete: **a mutating tool with
no registry row fails the suite, its name in the message.**

The guard's teeth, and why they are real
-----------------------------------------

The invariant test below could pass vacuously (an empty catalogue, a matcher
that matches nothing). Two properties keep it honest:

* **the enumeration is the real catalogue** — the ``name`` class attribute of
  every tool class in the five factories
  (:func:`paa.coder.agent.build_work_tools`' parts, read statically; no
  Runtime is constructed), so a 16th tool with a mutating name lands in the
  enumeration the moment its class exists;
* **the deliberate-add self-test** — a synthetic catalogue carrying
  ``danger_delete_many`` (matches the ``*delete*`` glob) and
  ``test_rocket_launch`` (a runtime-tuple spelling) must be exactly what
  :func:`paa.effect_classification.unclassified_mutating_tools` reports.
  Detection is demonstrated, not assumed: the guard fails on a deliberately
  unclassified mutating tool, which is the plan's acceptance for the
  non-tautology guarantee.

A registry row can also over-claim. ``deferred`` is the registry's word for
a tracked gap (the facade door today), and the landed coverage matrix
promises a deferred row **cannot silence this guard**: a deferred row keyed
by a tool name would let a mutating tool sit in ``DEFERRED_CLASSIFICATIONS``
instead of ``TOOL_EFFECT_DECISIONS`` — so the guard refuses any deferred row
whose key names a mutating-classified (or catalogue) tool. The escape hatch
that would defeat the lock is itself locked.

The boundary the guard cannot see (F-008, binding)
---------------------------------------------------

The guard asserts the **default** mutating set over the **built-in**
catalogue only. A host passing ``ToolPermissionPolicy(mutating_tools=...)``
**replaces** the default outright (``permissions.py:242``), so a custom-set
host's mutating universe is invisible here: such a host must extend the
registry or re-assert coverage itself — the same honesty rule
``coder/pipeline.py``'s in-place clamp states for the three runtime names.
The coverage matrix in ``docs/modules/effects.md`` carries this caveat, and
the guard asserts the matrix and the registry cannot drift apart (every
registry row appears in the matrix; every mutating name the matrix claims
carries a row), so the docs cannot quietly out-run the code either.
"""

from __future__ import annotations

import importlib
from fnmatch import fnmatch
from pathlib import Path

import pytest

import paa.effect_classification as effect_classification
from paa.coder.agent import MUTATING_RUNTIME_TOOLS
from paa.coder.permissions import DEFAULT_MUTATING_TOOLS
from paa.effect_classification import (
    DEFERRED_CLASSIFICATIONS,
    TOOL_EFFECT_DECISIONS,
    unclassified_mutating_tools,
)

#: The five factories whose composition is the built-in catalogue
#: (``fs_read`` + ``fs_write`` + ``shell`` + ``git`` + ``runtime`` — exactly
#: :func:`paa.coder.agent.build_work_tools`' parts, read statically; no
#: Runtime is constructed).
_FACTORY_MODULES: tuple[str, ...] = (
    "fs_read_tools",
    "fs_write_tools",
    "shell_tools",
    "git_tools",
    "runtime_tools",
)


def _factory_catalogue() -> tuple[str, ...]:
    """The built-in catalogue, **derived** from the five factories' classes.

    Every class *defined in* a factory module that exposes a string
    ``name`` class attribute is a tool the loop can build — so the census
    grows the moment a 21st tool class lands in any factory (R-W2-005:
    the frozen static tuple let a new class escape the guard entirely;
    this derivation is the catalogue, not a snapshot of it). Imports and
    helper classes without a ``name`` stay out: the filter is
    ``__module__``-exact, and the base classes carry only annotations.
    """
    names: list[str] = []
    for module_name in _FACTORY_MODULES:
        module = importlib.import_module(f"paa.coder.{module_name}")
        for attr in sorted(vars(module)):
            cls = getattr(module, attr)
            if (
                isinstance(cls, type)
                and cls.__module__ == module.__name__
                and isinstance(getattr(cls, "name", None), str)
            ):
                names.append(cls.name)
    return tuple(names)


#: The census the tests below guard over. Derived once at import (the
#: census test pins its shape); re-derivable at run time (the growth test
#: plants a class and re-derives). The census it should produce: 20
#: names, 9 mutating-classified, 11 read-only.
_BUILTIN_CATALOGUE: tuple[str, ...] = _factory_catalogue()

_MATRIX_PATH = Path(__file__).resolve().parents[2] / "docs" / "modules" / "effects.md"
_MATRIX_HEADING = "## What the undo machinery can do — the coverage matrix"


def _is_mutating(name: str) -> bool:
    """The default-set classification, spelled once for the whole file."""
    return any(fnmatch(name, pat) for pat in DEFAULT_MUTATING_TOOLS) or (
        name in MUTATING_RUNTIME_TOOLS
    )


def test_the_census_is_what_the_factories_build() -> None:
    """The derived enumeration is the 20-name catalogue the spec counts.

    A guard over a shrunk or duplicated enumeration is a false green. This
    pins the census itself — 20 unique names, the five factories' sizes
    (3 + 3 + 1 + 4 + 9) — so a tool class renamed or dropped moves this
    number and the failure names the size that moved.
    """
    assert len(_BUILTIN_CATALOGUE) == 20, _BUILTIN_CATALOGUE
    assert len(set(_BUILTIN_CATALOGUE)) == 20, _BUILTIN_CATALOGUE
    assert _BUILTIN_CATALOGUE.count("bash") == 1
    assert sum(1 for name in _BUILTIN_CATALOGUE if _is_mutating(name)) == 9
    assert sum(1 for name in _BUILTIN_CATALOGUE if not _is_mutating(name)) == 11


def test_a_twenty_first_tool_class_joins_the_census_and_fails_the_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-W2-005's acceptance: a 21st tool class must fail the guard.

    The census is *derived* from the five factory modules, not frozen —
    so a new tool class landing in a factory joins the enumeration the
    moment its class exists, exactly as a real commit would leave it
    (the class is planted into ``fs_write_tools``' namespace with the
    factory's own ``__module__``). A mutating name with no registry row
    then fails the invariant above naming the tool — the frozen static
    tuple let this class escape with zero guard contact, which is the
    exact silent-escape class P-107 exists to kill, one commit later.
    """
    import paa.coder.fs_write_tools as fs_write_tools

    planted = type(
        "_DangerDeleteMany",
        (),
        {"name": "danger_delete_many", "__module__": fs_write_tools.__name__},
    )
    monkeypatch.setattr(fs_write_tools, "_DangerDeleteMany", planted, raising=False)
    catalogue = _factory_catalogue()
    assert "danger_delete_many" in catalogue  # the derivation grew
    assert len(catalogue) == 21
    # ...and the guard fails on it, by name — the P-107 invariant over the
    # grown catalogue.
    assert unclassified_mutating_tools(catalogue) == ["danger_delete_many"]


def test_every_mutating_builtin_has_a_decision() -> None:
    """The P-107 invariant: every mutating built-in carries a registry row.

    This is the failure a future tool lands with: a 16th factory entry
    whose name matches a default mutating glob (or joins the runtime
    tuple) but whose author added no row — the exact drift that made
    rollback blind. The failure message must name the tool(s), because
    the fix is a row, not a grep.
    """
    unclassified = unclassified_mutating_tools(_BUILTIN_CATALOGUE)
    assert not unclassified, (
        "mutating built-in tool(s) with no effect classification: "
        f"{unclassified} — every name matching a default mutating glob "
        "(or in MUTATING_RUNTIME_TOOLS) needs a row in "
        "paa.effect_classification.TOOL_EFFECT_DECISIONS naming its "
        "outcome: effect (which producer) | coarse | irreversible (which "
        "reason). A mutating tool that mints nothing is the false-green "
        "defect class this guard exists to kill."
    )


def test_every_registry_row_is_a_mutating_name() -> None:
    """The registry carries rows for mutating names only.

    The inverse of the invariant above: a row keyed by a read-only name
    (or a name the default set never classifies) is over-broadening — it
    pads the map so the completeness check passes while carrying no
    information, and it makes the docs↔registry parity below count noise
    as coverage. A row must justify its existence by being required.
    """
    extra = sorted(
        name for name in TOOL_EFFECT_DECISIONS if not _is_mutating(name)
    )
    assert not extra, (
        f"registry rows for non-mutating name(s): {extra} — the registry "
        "covers the default mutating set; read-only tools decide nothing "
        "and need no row (guard them in the over-broadening test below)"
    )


def test_read_only_builtins_are_not_required_to_decide() -> None:
    """Read-only builtins appear nowhere in the registry.

    Guards the other direction of over-broadening: someone "fixing" a
    future guard failure by adding rows for read-only tools would make
    the map lie about the mutating universe it is the record of. The 11
    read-only names must stay outside the map — they are exactly the
    names the invariant test above does not ask about.
    """
    read_only = sorted(
        name for name in _BUILTIN_CATALOGUE if not _is_mutating(name)
    )
    present = sorted(name for name in read_only if name in TOOL_EFFECT_DECISIONS)
    assert not present, (
        f"read-only tool(s) carrying registry rows: {present} — a read-only "
        "tool attaches no effect and reverses nothing; a row for it would "
        "misstate the mutating universe the registry records"
    )


def test_a_deliberately_added_unclassified_mutating_tool_is_detected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The non-tautology guarantee: detection is demonstrated, not assumed.

    The scenario is the full lifecycle of a future mutating tool, both
    spellings of "new". ``danger_delete_many`` matches the ``*delete*``
    glob — a filesystem-shaped name that is plan-refused from the default
    set alone. ``test_rocket_launch`` matches no glob, so its author does
    what ``agent.py``'s docstring instructs ("a new mutating tool that
    escapes this tuple becomes plan-mode-exempt by accident; add it
    here") and adds it to ``MUTATING_RUNTIME_TOOLS`` — the tuple is patched
    exactly as that author's commit would leave it. Both plants land in a
    synthetic catalogue beside the real 20 names, and the guard must
    report exactly those two, or its matcher has a hole the real
    catalogue cannot expose today.
    """
    planted = ["danger_delete_many", "test_rocket_launch"]
    monkeypatch.setattr(
        effect_classification,
        "MUTATING_RUNTIME_TOOLS",
        (*MUTATING_RUNTIME_TOOLS, "test_rocket_launch"),
    )
    synthetic = [*_BUILTIN_CATALOGUE, *planted, "read_only_plant"]
    assert unclassified_mutating_tools(synthetic) == planted
    # The read-only plant stays silent — the matcher does not over-report.
    assert "read_only_plant" not in unclassified_mutating_tools(synthetic)


def test_deferred_rows_cannot_silence_the_guard() -> None:
    """A ``deferred`` row keyed by a tool name is refused.

    ``DEFERRED_CLASSIFICATIONS`` is the registry's honest word for tracked
    gaps whose subject is a *surface* (a door, a wiring ticket) — the
    facade tool-loop door today. Keying a row there by a tool name would
    buy silence for a mutating tool without a decision: the completeness
    test reads ``TOOL_EFFECT_DECISIONS`` only. So the guard refuses the
    purchase — a deferred key that names a mutating-classified name, or
    any name the built-in catalogue actually builds, fails here.
    """
    bad = sorted(
        key
        for key in DEFERRED_CLASSIFICATIONS
        if _is_mutating(key) or key in _BUILTIN_CATALOGUE
    )
    assert not bad, (
        f"DEFERRED_CLASSIFICATIONS key(s) naming a tool: {bad} — deferred "
        "rows classify surfaces (doors, wiring tickets), never tool "
        "names; a mutating tool's row belongs in TOOL_EFFECT_DECISIONS or "
        "the guard above is being silenced"
    )


def _matrix_section() -> str:
    """The coverage-matrix section of ``docs/modules/effects.md``.

    The section runs from its heading to the next heading of the same or
    higher level — the tables and prose the docs↔registry parity tests
    read. Missing file or missing heading is a collection-time failure a
    test below reports with the document named.
    """
    text = _MATRIX_PATH.read_text(encoding="utf-8")
    start = text.find(_MATRIX_HEADING)
    assert start >= 0, (
        f"the coverage-matrix heading is gone from {_MATRIX_PATH}: "
        f"{_MATRIX_HEADING!r}"
    )
    body = text[start:]
    end = body.find("\n## ", len(_MATRIX_HEADING))
    return body if end < 0 else body[:end]


def test_the_matrix_covers_every_registry_row() -> None:
    """Docs↔registry parity: every registry row appears in the matrix.

    The README's landed prose says the matrix is "derived row-for-row from
    the classification registry". This is that sentence as a lock: a
    registry row added (or renamed) without its matrix row makes the docs
    understate the catalogue — the reader-facing form of the false green.
    The failure names the row(s) so the fix is a docs row, not a hunt.
    """
    section = _matrix_section()
    missing = sorted(
        name for name in TOOL_EFFECT_DECISIONS if f"`{name}`" not in section
    )
    assert not missing, (
        f"coverage-matrix row(s) missing for registry key(s): {missing} — "
        "docs/modules/effects.md's coverage matrix is derived row-for-row "
        "from paa.effect_classification.TOOL_EFFECT_DECISIONS; a registry "
        "row without its matrix row under-documents the mutating universe"
    )


def _matrix_surface_cells(section: str) -> list[str]:
    """The Surface column of every table row in the matrix section.

    The tables' first cell is where a row claims a tool or a surface —
    the columns to its right carry the producer's vocabulary (kinds,
    helper names, ``path:line`` citations), none of which is a tool
    claim. Restricting the reverse-parity scan to this column is what
    keeps it a claim check instead of a vocabulary check: a kind named
    ``file_write`` in a compensation column is not a tool named by the
    docs, a Surface cell naming ``delete_file`` is.
    """
    return [
        line.split("|")[1]
        for line in section.splitlines()
        if line.startswith("|") and line.count("|") >= 2
    ]


def test_the_matrix_claims_no_unregistered_mutating_tool() -> None:
    """The matrix's Surface cells claim no unregistered mutating tool.

    The reverse parity: a Surface cell claiming a mutating tool the
    registry has no row for over-documents coverage — the exact overclaim
    this whole task exists to prevent, caught from the docs side. Every
    backticked token in a Surface cell that the default set classifies
    mutating must carry a registry row.
    """
    claimed = sorted(
        {
            token.strip("`")
            for cell in _matrix_surface_cells(_matrix_section())
            for token in cell.split("`")[1::2]
            if _is_mutating(token.strip("`"))
        }
    )
    unregistered = [name for name in claimed if name not in TOOL_EFFECT_DECISIONS]
    assert not unregistered, (
        f"the matrix claims mutating tool(s) with no registry row: "
        f"{unregistered} — a docs row may only claim what "
        "TOOL_EFFECT_DECISIONS classifies; add the row or fix the claim"
    )


def test_the_guard_reports_names_not_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard's failure mode names the offending tool.

    An invariant that fails with a bare assertion or a count forces the
    next reader to grep for the drift; naming it is the fix-in-a-message
    this suite promises. The mutant a reviewer is most likely to make —
    a registry row deleted — is replayed in-place (the mapping with
    ``git_commit`` removed, the catalogue unchanged) and must surface
    that tool's name, exactly it, the same mutant the /tmp evidence runs
    against the file itself.
    """
    registry = dict(TOOL_EFFECT_DECISIONS)
    registry.pop("git_commit", None)
    monkeypatch.setattr(effect_classification, "TOOL_EFFECT_DECISIONS", registry)
    assert unclassified_mutating_tools(_BUILTIN_CATALOGUE) == ["git_commit"]

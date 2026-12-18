"""The tui collection guard exempts only modules that never import Textual.

``tests/tui/conftest.py`` skips the Textual-importing modules at collection
when the ``tui`` extra is absent, and collects the modules listed in its
``_TEXTUAL_FREE`` set on every install shape. That list is a promise with a
quiet failure mode: a module that reached ``paa.tui.chat`` or ``textual``
while staying listed would import cleanly on a dev machine, skip nothing —
and then silently VANISH from every minimal install's run, which is the
whole-directory skip the per-module guard exists to prevent, back in a form
no gate would notice.

So the exemption is locked against the tree, not against a copy:

* the list is read out of the conftest itself (a duplicated list here could
  drift from the list it claims to police);
* every listed file exists and imports neither ``textual`` nor the
  Textual-carrying first-party package (``paa.tui.chat``);
* every first-party module the listed file reaches — the transitive import
  closure over ``src/paa``, function-level imports included, because a
  ``from paa.tui.runner import ...`` inside a test body runs on the minimal
  shape too — satisfies the same check;
* the checker itself is exercised: a synthetic module that DOES reach
  ``paa.tui.chat`` is reported, so the lock cannot rot into a no-op.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
TUI_CONFTEST = REPO_ROOT / "tests" / "tui" / "conftest.py"

#: The names whose appearance in an import breaks a module's textual-free
#: promise: the framework itself, and the first-party package that imports it
#: at module scope (``paa.tui.chat.app``, ``.widgets``, ``.screens``, ...).
_FORBIDDEN_ROOTS = ("textual", "paa.tui.chat")


def _read_exempt_list() -> frozenset[str]:
    """The ``_TEXTUAL_FREE`` set, parsed out of the conftest's own AST.

    The conftest writes the set as ``frozenset({...})``, so both a literal
    collection and a ``frozenset``/``set`` call wrapping one are accepted.
    """
    tree = ast.parse(TUI_CONFTEST.read_text(encoding="utf-8"), filename=str(TUI_CONFTEST))
    for node in tree.body:
        if not (
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "_TEXTUAL_FREE"
                for target in node.targets
            )
        ):
            continue
        value = node.value
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id in ("frozenset", "set")
            and value.args
        ):
            value = value.args[0]
        if isinstance(value, (ast.List, ast.Set, ast.Tuple)):
            return frozenset(
                elt.value
                for elt in value.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            )
    raise AssertionError(
        "tests/tui/conftest.py no longer defines _TEXTUAL_FREE — the guard "
        "this lock polices is gone or renamed, and the list went with it"
    )


def _module_path(module: str) -> Path | None:
    """The source file a first-party module name resolves to, if any."""
    parts = module.split(".")
    file = SRC_ROOT.joinpath(*parts).with_suffix(".py")
    if file.is_file():
        return file
    package = SRC_ROOT.joinpath(*parts, "__init__.py")
    if package.is_file():
        return package
    return None


def _imported_modules(path: Path) -> set[str]:
    """Every module the file imports — module scope AND function bodies.

    A function-level ``from paa.tui.runner import build_panel_fields`` runs
    whenever the test calls it, so a textual dependency hiding there fails a
    minimal-shape run just as surely as a module-scope one fails collection.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
    return found


def _display(path: Path) -> str:
    """The path relative to the repo root when it is inside one."""
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _violations(seed: Path) -> list[str]:
    """The forbidden imports reachable from ``seed`` through first-party code.

    Returns one string per offending import, prefixed with the file that
    carries it — the conftest guard would silently drop the module from a
    minimal run, so the report names where the textual dependency entered.
    """
    seen: set[Path] = set()
    stack: list[Path] = [seed]
    violations: list[str] = []
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        for module in _imported_modules(current):
            root = module.split(".")[0]
            if module in _FORBIDDEN_ROOTS or any(
                module.startswith(f"{head}.") for head in _FORBIDDEN_ROOTS
            ):
                violations.append(f"{_display(current)} imports {module}")
            reached = _module_path(module) if root == "paa" else None
            if reached is not None:
                stack.append(reached)
    return sorted(set(violations))


def test_the_exemption_list_is_not_empty() -> None:
    """A guard with an empty exemption is the whole-directory skip again."""
    exempt = _read_exempt_list()
    assert exempt, (
        "tests/tui/conftest.py exempts nothing — every module under tests/tui "
        "would be dropped from an install without the tui extra, including "
        "the rich-only rendering suites that never import Textual"
    )


def test_every_exempt_module_exists() -> None:
    """The list names real test modules; a stale name guards nothing."""
    for name in sorted(_read_exempt_list()):
        path = REPO_ROOT / "tests" / "tui" / name
        assert path.is_file(), f"{name} is listed as textual-free but does not exist"


@pytest.mark.parametrize("name", sorted(_read_exempt_list()))
def test_exempt_module_is_transitively_textual_free(name: str) -> None:
    """The whole import closure of an exempt module stays off Textual."""
    violations = _violations(REPO_ROOT / "tests" / "tui" / name)
    assert not violations, (
        f"{name} is exempt from the tui-extra skip but reaches Textual: "
        f"{violations}. A minimal install would silently drop its tests — "
        "remove the import or the exemption."
    )


def test_the_checker_notices_a_textual_dependency(tmp_path: Path) -> None:
    """A module that reaches ``paa.tui.chat`` is reported, not waved through."""
    intruder = tmp_path / "intruder.py"
    intruder.write_text(
        "from paa.tui.chat.app import ChatApp\n"
        "from paa.tui.dashboard import render_status\n",
        encoding="utf-8",
    )
    violations = _violations(intruder)
    assert any("paa.tui.chat" in violation for violation in violations), violations
    # And the honest import adds no violation: the report is about chat,
    # not about every first-party module the seed happens to reach.
    assert not any("paa.tui.dashboard" in violation for violation in violations)

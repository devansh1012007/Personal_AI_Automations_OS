"""The documentation-reference lock: every ``path:line`` in the docs lands on something.

A ``path:line`` reference in a document is a **promise to a reader**: *"go
there and this is what you will find."* The promise is worthless if the line
has moved, and the failure is silent — a wrong reference reads exactly like a
right one, because the sentence around it was written when the reference was
true. Nothing in a test suite notices. The only thing that notices is a
reader who follows it, finds something else, and loses an hour.

This file is the lock that stops the promise rotting. It extracts every
``path:line`` reference from the markdown in scope and asserts three things
about each one:

* **the file exists** — and names exactly one file, so a reader can find it;
* **the line exists** — the cited line is not past the end of the file;
* **the cited line is not blank** — a blank line is almost always a wrong
  reference, because a reference is written to point at *something*. This is
  how ``cli/main.py:208`` and ``daemon.py:61`` were found: both cited a blank
  line, and the sentence around each was about a different line entirely.

It is a **lock**, not a report: it runs in the suite, so a stale reference
fails the build rather than waiting for the next reader to trip over it.

The scope, and why it is what it is
-----------------------------------

**In scope:** every markdown file under ``docs/``, plus ``README.md`` and
``AGENTS.md`` at the repository root. That is the documentation a reader is
sent to by the repository itself.

**Out of scope, with the reason stated here rather than left implicit:**

``docs/agent-ops/``
    This repository's own run trail — the working record of an operations
    run, not a description of the tree. A reference in it was true when the
    run wrote it and is allowed to have rotted since; the run that owns it
    would re-read it. ``BOARD.md`` moved here deliberately (ORCH decision F-002, option (c)).

``docs/plans/``
    A plan is a **dated proposal**, and it discusses references as *findings*
    rather than citing them — the plan for this very task quotes
    ``cli/main.py:208`` and ``daemon.py:61`` as the two blank-line
    references it found, which is the opposite of a citation. A plan also
    belongs to the run that wrote it, not to the task that sweeps the docs.

Both exclusions are **whole directories with a stated reason**, not a list of
documents that happen to fail. The lock still catches a reference that rots
inside its scope, and the test at the bottom of this file proves it: a
synthetic tree with a broken reference in it goes red.

What the lock cannot see
------------------------

A reference can be **wrong without being broken**: the line exists, it is not
blank, and it no longer holds what the sentence claims. This lock cannot see
that — only a reader can. The sweep that introduced it read every reference
it corrected and checked that the sentence and the code still agree, and the
count of those is in the report that introduced the lock. The lock covers
what is mechanically decidable; the reading is the other half, and it is
human work by nature.

Resolution
----------

A cited path is resolved against the repository root, in this order:

1. a path **containing a slash** is repository-relative (``src/paa/x.py``,
   ``tests/conventions/y.py``, ``docs/z.md``);
2. a path **containing a slash** that does not resolve at the root is also
   tried under ``src/paa/`` — the docs' standing shorthand for "a module in
   the package" (``ledger/store.py``, ``cli/main.py``);
3. a path **without a slash** is a file name: the root of the repository
   first (``README.md``, ``pyproject.toml``), and otherwise the unique file
   in the tree with that name.

Rule 3's "unique" is the point. A bare ``base.py`` names **eight** files in
this tree, and a reference that names eight possible files names no file at
all — a reader following it has to guess. The lock calls that a defect, and
the fix is to qualify the path.

Where the implementation lives
------------------------------

The extraction, the resolution and the scope constants are
:mod:`paa.docsgraph` — the citation graph as data, importable by the docs
site so the lock and the site render from **one** implementation and can
never disagree about what a citation is. This file imports the graph back
and holds the lock's own two things: the assertions, and the
:data:`PINNED_ANCHORS` table that pins load-bearing citations to their
content.
"""

from __future__ import annotations

from pathlib import Path

from paa.docsgraph import (
    EXCLUDED_DIRECTORIES,
    IGNORED_DIRECTORIES,
    REPO_ROOT,
    SCOPE_DIRECTORIES,
    SCOPE_FILES,
    Reference,
    _file_lines,
    _line_text,
    all_references,
    build_index,
    check_reference,
    find_references,
    reference_spans,
    resolve,
    scope_files,
)

#: Load-bearing citations pinned to their **content**, not just their
#: existence. The three checks above catch the mechanically decidable
#: defects; they cannot see a citation that is *wrong without being broken*
#: — the line exists, is not blank, and no longer holds what the sentence
#: claims. That blind spot is where the drift the 2026-11-28 review round
#: found lived (``runtime.py:209`` still named ``Runtime.run()`` long after
#: the method had moved twice). These pins close it for the citations a
#: reader is most likely to follow: the architecture doc's verified call
#: chains and the doors the module docs name.
#:
#: Each entry is ``(document, citation exactly as written in the document,
#: text that must appear on the cited line)``. A pin fails when the line
#: moves without the sentence being re-read — which is exactly the moment
#: the citation needs a human. A citation removed from its document fails
#: too ("the citation is gone; re-pin it"), so the table cannot rot into a
#: list of pins for citations nobody writes any more.
PINNED_ANCHORS: tuple[tuple[str, str, str], ...] = (
    # The architecture doc's Chain A: task submission and execution.
    ("docs/architecture/component-interactions.md", "runtime.py:737",
         "async def submit(",
    ),
    ("docs/architecture/component-interactions.md", "runtime.py:883",
         "async def run(",
    ),
    ("docs/architecture/component-interactions.md", "runtime.py:737",
         "async def submit(",
    ),
    ("docs/architecture/component-interactions.md", "runtime.py:883",
         "async def run(",
    ),
    ("docs/architecture/component-interactions.md", "runtime.py:737",
         "async def submit(",
    ),
    ("docs/architecture/component-interactions.md", "runtime.py:883",
         "async def run(",
    ),
    (
        "docs/architecture/component-interactions.md",
        "src/paa/agents/orchestrator.py:454",
        "async def submit(",
    ),
    (
        "docs/architecture/component-interactions.md",
        "src/paa/agents/orchestrator.py:808",
        "async def run(",
    ),
    ("docs/architecture/component-interactions.md", "ledger/store.py:145", "async def append("),
    ("docs/architecture/component-interactions.md", "ledger/replay.py:698", "async def project("),
    (
        "docs/architecture/component-interactions.md",
        "context_agents.py:457",
        "class PlannerContextBuilder",
    ),
    ("docs/architecture/component-interactions.md", "reasoning.py:109", "class StrategicPlanner"),
    ("docs/architecture/component-interactions.md", "policy.py:256", "async def handle("),
    # The doors the module docs name.
    ("docs/modules/daemon.md", "runtime.py:1424",
         "async def boot_recovery",
    ),
    ("docs/modules/ledger.md", "runtime.py:1465",
         "async def build(",
    ),
    ("docs/operations/deployment-and-runtime.md", "src/paa/runtime.py:1465",
         "async def build(",
    ),
    ("docs/modules/observability.md", "runtime.py:1202",
         "async def _persist_run_telemetry(",
    ),
    ("docs/modules/daemon.md", "runtime.py:1424",
         "async def boot_recovery",
    ),
    ("docs/modules/ledger.md", "runtime.py:1465",
         "async def build(",
    ),
    ("docs/operations/deployment-and-runtime.md", "src/paa/runtime.py:1465",
         "async def build(",
    ),
    ("docs/modules/observability.md", "runtime.py:1202",
         "async def _persist_run_telemetry(",
    ),
    # The extensibility re-audit's own evidence.
    (
        "docs/plans-and-audits/flexability-audit.md",
        "src/paa/runtime.py:737",
        "async def submit(",
    ),
    ("docs/plans-and-audits/flexability-audit.md", "src/paa/runtime.py:883",
         "async def run(",
    ),
    (
        "docs/plans-and-audits/flexability-audit.md",
        "src/paa/marketplace/installer.py:272",
        "_gate_smoke_test",
    ),
    # The worker-context chain the #82 honesty rework re-anchored. The two
    # sync merges on that branch shifted ``context_agents.py`` by +14 lines
    # and only the blank-line check caught three of the moved citations —
    # the rest rotted silently, the exact blind spot this table exists to
    # close (REV-82 B1/M1). Pinned here: the worker ``handle()``, the
    # ``compile_worker_packet`` call, and the hydration guard, so the next
    # merge that moves them fails a pin instead of shipping a lie.
    ("docs/data/data-lifecycle.md", "context_agents.py:529", "async def handle("),
    ("docs/modules/context.md", "context_agents.py:544", "compile_worker_packet"),
    (
        "docs/data/data-lifecycle.md",
        "context_agents.py:551",
        "if packet.vacant_slots:",
    ),
    # The MCP doc's token row (#375). The citation said ``cli/main.py:354`` —
    # the ``mandate refused`` print — and passed every existence check because
    # the line is non-blank: wrong without being broken, the exact blind spot
    # this table exists to close. Re-anchored to the row the doctor actually
    # renders and pinned, so the next line shift fails a pin instead of
    # shipping another silent lie.
    ("docs/interfaces/mcp-server.md", "cli/main.py:1129", "mcp token env"),
    # The security doc's trust-boundary citations (#374) — all five were
    # wrong without being broken. ``config.py:446`` landed in the
    # MemorySettings decay-key list while the loopback validator lives at
    # :1553; ``AGENTS.md:132`` (cited twice) landed in the LIKE-pattern/NUL
    # prose while the Docker topology sits at :241; ``AGENTS.md:97`` landed on
    # the "Storage is a polyglot" heading for an observability limitation that
    # ``tests/observability/`` has since retired — re-stated against
    # README's coverage row; ``base.py:661``/``:339`` landed in
    # bootstrap-key/exec_tmpfs comments while ``build_child_env`` and
    # ``_reject_ambient_env_smell`` sit at :799/:356. AGENTS.md is quoted by
    # line number and silently renumbers, so these are pinned rather than
    # trusted to keep their numbers.
    (
        "docs/security/security-model-and-trust-boundaries.md",
        "config.py:1665",
        "def _enforce_loopback",
    ),
    (
        "docs/security/security-model-and-trust-boundaries.md",
        "AGENTS.md:241",
        "only the ingestion API on `127.0.0.1:8787`",
    ),
    (
        "docs/security/security-model-and-trust-boundaries.md",
        "sandbox/base.py:799",
        "def build_child_env",
    ),
    (
        "docs/security/security-model-and-trust-boundaries.md",
        "sandbox/base.py:356",
        "def _reject_ambient_env_smell",
    ),
    (
        "docs/security/security-model-and-trust-boundaries.md",
        "README.md:266",
        "tests/observability",
    ),
    # The MCP doc's honest inventory (#373). The inventory said the skills
    # layer was "implemented but never constructed" — stale the moment the
    # chat surfaces wired it — and its base.py/mcp.py anchors had drifted
    # onto unrelated regions (build_child_env, the env-allowlist methods)
    # while still passing every existence check: wrong without being
    # broken, the exact blind spot this table exists to close. Re-anchored
    # to the current lines and pinned, so the next shift fails a pin instead
    # of shipping another silent lie: the registry the chat extension
    # surface constructs, the USA it dispatches through, the adapter the
    # mcp_server arm builds, the TUI panel's registry read, the sandbox
    # open() the MCP spawn rides, and the docker stdin one-shot the second
    # finding names.
    ("docs/MCP_AND_PLUGINS.md", "src/paa/chat/extensions.py:481", "SkillRegistry(db)"),
    (
        "docs/MCP_AND_PLUGINS.md",
        "src/paa/chat/extensions.py:1229",
        "adapter_for(contract.provider)(",
    ),
    (
        "docs/MCP_AND_PLUGINS.md",
        "src/paa/chat/extensions.py:1245",
        "return UnifiedSkillAdapter(",
    ),
    (
        "docs/MCP_AND_PLUGINS.md",
        "src/paa/tui/chat/console.py:359",
        "SkillRegistry(self._db).list_active()",
    ),
    ("docs/MCP_AND_PLUGINS.md", "src/paa/sandbox/base.py:987", "async def open("),
    (
        "docs/MCP_AND_PLUGINS.md",
        "src/paa/skills/adapters/mcp.py:317",
        "await sandbox.open(spec)",
    ),
    (
        "docs/MCP_AND_PLUGINS.md",
        "src/paa/sandbox/docker_backend.py:1668",
        "stdin=asyncio.subprocess.DEVNULL,",
    ),
)


def test_the_scope_is_the_graphs_scope() -> None:
    """The lock scans exactly the scope its docstring documents.

    The scope used to be defined in this file; it now lives in
    :mod:`paa.docsgraph` beside the extraction, so the docs site renders
    from the same corpus the lock asserts over. This pin keeps the lock's
    own docstring honest about what that scope is, and the scanner sanity
    check keeps the import the lock re-states meaningful.
    """
    assert SCOPE_DIRECTORIES == ("docs",)
    assert SCOPE_FILES == ("README.md", "AGENTS.md")
    assert set(EXCLUDED_DIRECTORIES) == {"docs/agent-ops", "docs/plans"}
    assert all(EXCLUDED_DIRECTORIES.values()), "an exclusion without a reason is a hole"
    assert ".git" in IGNORED_DIRECTORIES
    assert find_references("See `src/paa/thing.py:12`.") == [
        (1, "src/paa/thing.py", 12, 12, False)
    ]


def _violations(references: list[Reference], root: Path = REPO_ROOT) -> list[str]:
    index = build_index(root)
    return [
        defect
        for reference in references
        if (defect := check_reference(reference, root=root, index=index)) is not None
    ]


def test_every_reference_names_exactly_one_file() -> None:
    """Every cited path resolves to a file a reader can find.

    A path that names no file is a broken promise. A path that names several
    — a bare ``base.py``, which is eight files in this tree — is the same
    promise with the specifics left out, and a reader cannot follow it
    without guessing.
    """
    index = build_index()
    broken: list[str] = []
    for reference in all_references():
        candidates = resolve(reference.path, root=REPO_ROOT, index=index)
        if not candidates:
            broken.append(
                f"{reference.document}:{reference.document_line}: "
                f"{reference.quoted!r} — no such file"
            )
        elif len(candidates) > 1:
            names = ", ".join(c.relative_to(REPO_ROOT).as_posix() for c in candidates)
            broken.append(
                f"{reference.document}:{reference.document_line}: "
                f"{reference.quoted!r} — ambiguous ({names})"
            )
    assert not broken, "unresolvable references:\n" + "\n".join(broken)


def test_every_referenced_line_is_within_the_file() -> None:
    """No citation points past the end of the file it names."""
    index = build_index()
    broken: list[str] = []
    for reference in all_references():
        candidates = resolve(reference.path, root=REPO_ROOT, index=index)
        if len(candidates) != 1:
            continue
        target = candidates[0]
        total = len(_file_lines(str(target)))
        if reference.first > total or reference.last > total:
            broken.append(
                f"{reference.document}:{reference.document_line}: "
                f"{reference.quoted!r} — {target.relative_to(REPO_ROOT).as_posix()} "
                f"has {total} lines"
            )
    assert not broken, "citations past the end of their file:\n" + "\n".join(broken)


def test_every_referenced_line_is_not_blank() -> None:
    """No citation lands on a blank line.

    A reference is written to point at *something*. A blank line is the
    signature of a reference whose target has moved: the line the writer
    meant is still there, two lines up or two lines down, and the citation
    kept the number it had when the code was shorter.
    """
    index = build_index()
    broken: list[str] = []
    for reference in all_references():
        candidates = resolve(reference.path, root=REPO_ROOT, index=index)
        if len(candidates) != 1:
            continue
        target = candidates[0]
        total = len(_file_lines(str(target)))
        if reference.first > total or reference.last > total:
            continue
        if not _line_text(target, reference.first).strip():
            broken.append(
                f"{reference.document}:{reference.document_line}: "
                f"{reference.quoted!r} — the cited line of "
                f"{target.relative_to(REPO_ROOT).as_posix()} is blank"
            )
    assert not broken, "citations on a blank line:\n" + "\n".join(broken)


def test_the_lock_is_not_vacuous() -> None:
    """The lock finds references at all, and finds the ones it should.

    A lock that finds nothing passes. This asserts the corpus is non-empty,
    that the documented exclusions really are excluded, and that a known
    reference in a known document is among the ones found — so a change to
    the extraction cannot quietly turn the lock into a no-op.
    """
    references = all_references()
    assert len(references) > 500, f"the lock found only {len(references)} references"
    scanned = {path.relative_to(REPO_ROOT).as_posix() for path in scope_files()}
    assert "README.md" in scanned
    assert "AGENTS.md" in scanned
    documents = {reference.document for reference in references}
    assert not any(document.startswith("docs/agent-ops/") for document in documents)
    assert not any(document.startswith("docs/plans/") for document in documents)
    assert any(reference.path == "src/paa/runtime.py" for reference in references)
    assert any(reference.document == "docs/README.md" for reference in references)


def test_load_bearing_citations_are_pinned_to_their_content() -> None:
    """The citations a reader follows name what is actually on the line.

    The three existence checks above pass for a citation whose target moved
    and whose number now lands on a different non-blank line — the "wrong
    without being broken" case the lock's own docstring admits it cannot
    see. The pins close that hole for the load-bearing set: the architecture
    doc's call chains, the runtime doors the module docs name, and the
    re-audit's evidence. When one of these fails, the fix is to re-read the
    sentence and re-point (and re-pin) it — never to silence the pin.
    """
    broken: list[str] = []
    for document, quoted, expected in PINNED_ANCHORS:
        doc = REPO_ROOT / document
        if not doc.is_file():
            broken.append(f"{document}: the pinned document is gone")
            continue
        text = doc.read_text(encoding="utf-8")
        if quoted not in text:
            broken.append(f"{document}: {quoted!r} — the citation is gone; re-pin it")
            continue
        path, number = quoted.rsplit(":", 1)
        candidates = resolve(path)
        if len(candidates) != 1:
            broken.append(
                f"{document}: {quoted!r} — {path!r} does not name exactly one file"
            )
            continue
        line = _line_text(candidates[0], int(number))
        if expected not in line:
            broken.append(
                f"{document}: {quoted!r} — "
                f"{candidates[0].relative_to(REPO_ROOT).as_posix()} line {number} "
                f"no longer reads {expected!r}"
            )
    assert not broken, "load-bearing citations drifted:\n" + "\n".join(broken)


def test_the_pins_are_not_vacuous() -> None:
    """The pin table is non-empty and its documents are in the lock's scope."""
    assert len(PINNED_ANCHORS) >= 10
    documents = {document for document, _, _ in PINNED_ANCHORS}
    scanned = {path.relative_to(REPO_ROOT).as_posix() for path in scope_files()}
    assert documents <= scanned, documents - scanned


def test_the_lock_catches_a_broken_reference(tmp_path: Path) -> None:
    """A reference that rots inside the scope turns the lock red.

    The lock is only worth having if it fails. This builds a synthetic tree
    — the shape of a small repository, with a source file and a document that
    cites it — and breaks the citation three ways: the file is renamed, the
    line moves past the end of the file, and the cited line is blank. Each
    one has to be reported.
    """
    root = tmp_path / "repo"
    (root / "src" / "paa").mkdir(parents=True)
    (root / "src" / "paa" / "thing.py").write_text(
        "def thing():\n    return 1\n", encoding="utf-8"
    )
    (root / "docs").mkdir()
    (root / "docs" / "note.md").write_text(
        "See `src/paa/thing.py:2` for the thing.\n"
        "See `src/paa/missing.py:2` for the other thing.\n"
        "See `src/paa/thing.py:99` for the far thing.\n"
        "See `src/paa/thing.py:3` for the blank thing.\n",
        encoding="utf-8",
    )
    (root / "src" / "paa" / "thing.py").write_text(
        "def thing():\n    return 1\n\n", encoding="utf-8"
    )
    references = all_references(root)
    assert len(references) == 4, f"expected four references, found {len(references)}"
    defects = _violations(references, root=root)
    joined = "\n".join(defects)
    assert "no such file" in joined, joined
    assert "has 3 lines" in joined, joined
    assert "is blank" in joined, joined
    # The healthy reference is not reported.
    assert sum(1 for defect in defects if "thing.py:2" in defect) == 0, joined


class TestCrossLineCodeSpans:
    """A shorthand in the second half of a cross-line span is extracted.

    A backtick may close a span that opened on an earlier line (a code span
    in CommonMark may cross a soft line break), and :func:`reference_spans`
    promises the contract a reader's renderer delivers: text the renderer
    shows as code yields its citations. The tick that closes a carried span
    therefore registers the span's on-line tail — everything before it on
    the line — so a bare ``:NNN`` living in that tail participates in
    heading and continuation matching exactly like a same-line span.
    """

    def test_a_carried_span_tail_is_extracted(self) -> None:
        text = (
            "### `orchestrator.py` — Chief Orchestrator\n"
            "\n"
            "The field `required_permissions =\n"
            ":12` and more text.\n"
        )
        citations = reference_spans(text)
        continuations = [c for c in citations if c.continuation]
        assert len(continuations) == 1, citations
        citation = continuations[0]
        assert citation.path == "orchestrator.py"  # the heading's file
        assert citation.first == 12 and citation.last == 12
        assert citation.text == ":12"
        # The span columns cover the tail the renderer shows as code: from
        # the line's start to the closing backtick, backticks included.
        assert citation.code_span == (0, 4)
        assert citation.line == 4

    def test_a_same_line_span_after_a_carried_close_still_works(self) -> None:
        """The carried tick starts nothing on its line; the next pairing is fresh."""
        text = (
            "### `orchestrator.py` — Chief Orchestrator\n"
            "\n"
            "The field `required_permissions =\n"
            ":12` then `:13` then text.\n"
        )
        continuations = [c for c in reference_spans(text) if c.continuation]
        assert [(c.first, c.code_span) for c in continuations] == [
            (12, (0, 4)),
            (13, (10, 15)),
        ]

    def test_a_citation_inside_the_tail_reports_the_hosting_span(self) -> None:
        """A full citation in the carried tail is hosted by the carried span."""
        text = (
            "### `orchestrator.py` — Chief Orchestrator\n"
            "\n"
            "The field `required_permissions =\n"
            "see runtime.py:429` and text.\n"
        )
        citations = reference_spans(text)
        fulls = [c for c in citations if not c.continuation]
        assert len(fulls) == 1, citations
        assert fulls[0].path == "runtime.py"
        assert fulls[0].first == 429
        assert fulls[0].line == 4
        # Hosted by the carried tail: columns [0, closing-backtick end).
        assert fulls[0].code_span == (0, 19)

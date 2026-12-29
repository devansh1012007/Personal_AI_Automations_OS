"""The harness registry: named adapters, refused ambiguity (C7.4).

"Same tasks, N harnesses" needs the N to be *identities*, not flags: the
registry refuses a duplicate id because two harnesses answering to one
name would make every ledger row that cites the name ambiguous, and the
mediation mode is a closed vocabulary because the report labels mediation
from it. These tests pin both, plus the two scripted fixtures' own
contract: their scripts exist and their ids are what the matrix cites.
The module overview is pinned the derived way (issue #265): its rows come
from known_adapters() itself, so an adapter the overview forgot fails a
test instead of misleading a reader. The vendor launchers' version gate is
locked the structural way (issue #367): the scripts read a vendor banner
through the registry's one parser, never through a regex of their own.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from paa.evals import harnesses
from paa.evals.harnesses import (
    HarnessAdapter,
    get_adapter,
    known_adapters,
    register_adapter,
)
from paa.evals.tasks import EvalError, load_tasks, task_set_root


def _scratch_adapter(harness_id: str, mediation: str = "observed") -> HarnessAdapter:
    return HarnessAdapter(
        harness_id=harness_id,
        mediation=mediation,
        description="a scratch adapter for registry tests",
        command=lambda task, ws: ("true",),
        child_env=lambda task, ws: {},
    )


class TestTheRegistry:
    def test_the_builtins_resolve_by_name(self) -> None:
        # The two fakes' own resolutions; claude-code's row is pinned by
        # tests/evals/test_claude_code_adapter.py (T-006).
        recorded = get_adapter("recorded-fake")
        direct = get_adapter("scripted-direct")
        assert recorded.mediation == "mediated"
        assert recorded.uses_recorder is True
        assert direct.mediation == "observed"
        assert direct.uses_recorder is False

    def test_the_refusal_names_the_known_harnesses(self) -> None:
        # "codex" is deliberate: it is the spec's own candidate #2
        # (NEW_PRODUCT_SPEC.md:215), so the probe cannot silently rot into a
        # registered id — when a codex row lands, this test moves with it the
        # same way (T-006 moved it off "claude-code" for exactly that reason).
        with pytest.raises(EvalError, match=r"known harnesses:.*claude-code"):
            get_adapter("codex")

    def test_a_duplicate_id_is_refused_not_repointed(self) -> None:
        with pytest.raises(EvalError, match="already registered"):
            register_adapter(_scratch_adapter("recorded-fake"))

    def test_an_unregistered_scratch_adapter_comes_and_goes(self) -> None:
        # "Goes" is the half the rest of the session relies on: a plug-in
        # registers once at its own import and stays, but a TEST that
        # borrows the registry restores the row it added, so tests that
        # derive rows from known_adapters() (the module-overview lock
        # below) see exactly the shipped registry, not this scratch row.
        adapter = register_adapter(_scratch_adapter("scratch-adapter"))
        try:
            assert get_adapter("scratch-adapter") is adapter
        finally:
            del harnesses._REGISTRY["scratch-adapter"]

    def test_the_mediation_vocabulary_is_closed(self) -> None:
        with pytest.raises(EvalError, match="not one of"):
            _scratch_adapter("telepathic-harness", mediation="telepathic")


class TestTheShippedAdapters:
    def test_the_builtins_register_first_in_a_stable_order(self) -> None:
        # Built-ins register at import; a plug-in appends after. The
        # report's row order depends on the first two being the shipped
        # pair, in this order — that is the contract, not "nothing else
        # can ever register" (the registry exists so things can).
        ids = [a.harness_id for a in known_adapters()]
        assert ids[:2] == ["recorded-fake", "scripted-direct"]

    def test_every_shipped_adapter_names_a_script_that_exists(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The command factory runs inside the runner's refusal boundary,
        # so a missing script is a scored refusal — but the fixtures ship
        # with the package, and a regression that loses one should fail
        # here rather than as a mysterious failed row. Only the shipped
        # adapters are checked by name: a plug-in registered by an earlier
        # test in this session has its own contract, not this one. The
        # claude-code and opencode factories refuse a missing vendor binary
        # before either names its script, so the seam gets an existing
        # stand-in file — the pin is about the script, not the vendor.
        bin_path = tmp_path / "vendor-bin"
        bin_path.write_bytes(b"#!/bin/sh\nexit 0\n")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(bin_path))
        tasks = load_tasks(task_set_root())
        root = task_set_root()
        for harness_id in ("recorded-fake", "scripted-direct", "claude-code", "opencode"):
            adapter = get_adapter(harness_id)
            for task in tasks:
                command = adapter.command(task, Path("/tmp/unused-ws"))
                script = Path(command[-1])
                assert script.is_file(), f"{adapter.harness_id} lost {script}"
                assert script.parent == root / "harnesses"

    def test_the_child_env_names_the_task_and_its_directory(self) -> None:
        task = load_tasks(task_set_root())[0]
        env = get_adapter("recorded-fake").child_env(task, Path("/tmp/unused-ws"))
        assert env["PAA_EVAL_TASK_ID"] == task.task_id
        assert env["PAA_EVAL_TASK_DIR"] == str(task.source_dir)


class TestTheHarnessBinSeam:
    """The bin seam crosses the adapter boundary absolute (#262)."""

    @pytest.mark.parametrize("harness_id", ["claude-code", "droid", "opencode"])
    def test_a_relative_bin_seam_is_resolved_absolute_before_forwarding(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness_id: str
    ) -> None:
        # A relative override validates from the parent cwd (where the
        # command factory checks it) but names a different file inside the
        # workspace jail (where the launcher re-reads it after the chdir) —
        # the boundary resolves it absolute BEFORE forwarding, so both
        # validations see the same file. The stub exists only in the parent
        # cwd, never in the workspace (#262's exact split).
        stub = tmp_path / "vendor-bin"
        stub.write_bytes(b"#!/bin/sh\nexit 0\n")
        workspace = tmp_path / "ws"
        workspace.mkdir()
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", "vendor-bin")
        assert not (workspace / "vendor-bin").exists()
        adapter = get_adapter(harness_id)
        task = load_tasks(task_set_root())[0]
        command = adapter.command(task, workspace)  # a file here: no refusal
        assert command
        forwarded = dict(adapter.child_env(task, workspace))["PAA_EVAL_HARNESS_BIN"]
        assert Path(forwarded).is_absolute()
        assert forwarded == str(stub.resolve())
        assert Path(forwarded).is_file()


class TestTheModuleOverview:
    """The overview is the registry's own contract text — derived, not hand-counted.

    The overview used to say "two adapters ship, one real row" while the
    registry below it registered five rows (issue #265), and nothing
    failed because no test derived the summary from the registry itself.
    This class does: every row known_adapters() returns must be named in
    the module docstring with its declared tier riding near the mention,
    so the next adapter lands in the overview the day it is registered,
    or this test fails instead of the overview lying to a reader.
    """

    #: How far after an adapter's mention its tier keyword may sit. The
    #: assertion is substring-plus-window, not a parsed grammar: the
    #: overview's wording can change without churning the assertion, but
    #: a row the overview forgot — or one named without its status
    #: keyword — fails loudly.
    TIER_WINDOW = 240

    def test_every_registered_adapter_is_named_with_its_tier(self) -> None:
        overview = harnesses.__doc__ or ""
        unmentioned: list[str] = []
        for adapter in known_adapters():
            tier = adapter.evidence_tier
            mention = re.compile(
                rf"{re.escape(adapter.harness_id)}.{{0,{self.TIER_WINDOW}}}"
                rf"\b{re.escape(tier)}\b",
                re.DOTALL,
            )
            if not mention.search(overview):
                unmentioned.append(f"{adapter.harness_id} ({tier})")
        assert not unmentioned, (
            "the module overview must name every registered adapter with "
            f"its tier; missing: {', '.join(unmentioned)} — update the "
            "overview when the registry grows (issue #265)"
        )


class TestTheOneVersionParser:
    """Issue #367: the vendor launchers carry no private version regex.

    The decision on a vendor banner and the refusal message that quotes it
    must name the same token, and the only way that holds by construction is
    one parser: each launcher imports ``parse_reported_version`` and none of
    them imports ``re``. The pre-#367 launchers each carried
    ``re.search(r"(\\d+)\\.(\\d+)\\.(\\d+)")`` -- byte-identical to the
    registry's pattern, so no behavioural test could tell the two apart;
    this lock reads the modules' imports instead and fails on that shape.
    """

    #: The repository data scripts a vendor binary is launched through.
    #: ``droid`` is included: its probe had the same shape under another
    #: name (``_STUB_VERSION_RE``), which the issue named too.
    LAUNCHERS = ("claude_code.py", "droid.py", "opencode.py")

    def test_each_launcher_imports_the_shared_parser_and_no_regex(self) -> None:
        for name in self.LAUNCHERS:
            path = task_set_root() / "harnesses" / name
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            regex_modules: set[str] = set()
            parsed_through: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    regex_modules.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module is not None:
                    if node.module == "paa.evals.harnesses":
                        parsed_through.update(alias.name for alias in node.names)
                    else:
                        regex_modules.add(node.module.split(".")[0])
            assert "parse_reported_version" in parsed_through, (
                f"{name} must quote the registry parser's own token"
            )
            assert "re" not in regex_modules, (
                f"{name} compiles or searches a regex of its own; a version "
                "is read through paa.evals.harnesses (one parser, no drift)"
            )

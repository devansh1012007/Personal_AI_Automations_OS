"""The harness registry: named adapters, refused ambiguity (C7.4).

"Same tasks, N harnesses" needs the N to be *identities*, not flags: the
registry refuses a duplicate id because two harnesses answering to one
name would make every ledger row that cites the name ambiguous, and the
mediation mode is a closed vocabulary because the report labels mediation
from it. These tests pin both, plus the two shipped adapters' own
contract: their scripts exist and their ids are what the matrix cites.
"""

from __future__ import annotations

from pathlib import Path

import pytest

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
        adapter = register_adapter(_scratch_adapter("scratch-adapter"))
        assert get_adapter("scratch-adapter") is adapter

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

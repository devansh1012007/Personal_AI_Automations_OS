"""The ``paa rollback`` verb, driven through Typer's CliRunner (C9.2; the
dry-run default is P-105).

The service's own behaviour is pinned by ``tests/effects``; what these
tests pin is the **door**: the exit contract the operator's shell sees
— since the dry-run default: 0 = the plan has actionable compensations
(``--yes``: at least one executed this run) / 1 = nothing actionable
(unknown scope, no effects, all already compensated, only irreversibles
or unreversed drift) / 2 = usage — the ``--json`` machine surface (with
its additive ``mode`` key), and the refusal wording. The seeding writes
real effect rows into the isolated home's real ledger and real cold-lake
store — the same files the CLI's own ``Runtime`` then opens — so the
verb is exercised end-to-end over the same substrates a deployment
uses, not over fakes.

Help assertions read through ``_plain()`` (ANSI stripped, line breaks
removed): the runner's Rich-styled help folds long tokens across lines
— the measured W8-CI2/C13 class, fourth instance — and the assertions
are about content, not rendering.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()

#: Rich escape sequences, stripped before content assertions (the
#: ``tests/coder/test_agent.py`` precedent).
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(output: str) -> str:
    """Rendered CLI output as content: no escape sequences, no line breaks."""
    return _ANSI.sub("", output).replace("\r", "").replace("\n", "")


def _invoke(args: list[str]) -> Any:
    """Run the CLI with structlog captured, so stdout is the command's alone.

    Under the runner the runtime's structlog renderers print into the
    same redirected stdout the assertions read — a JSON report would
    arrive prefixed by log lines. ``capture_logs`` is the suite's own
    convention for exactly this; the rollback path logs nothing it
    depends on, so capturing is safe.
    """
    import structlog

    with structlog.testing.capture_logs():
        return runner.invoke(app, args)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every rollback CLI test gets a throwaway home + offline echo provider."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    from paa.config import reset_settings_cache

    reset_settings_cache()


def _seed_file_scope(workspace: Path) -> uuid.UUID:
    """Journal one modification + one creation into the home's own ledger.

    Writes through the real ``CallJournal`` against the database and the
    cold-lake store the CLI's runtime will open — the prior bytes must
    land in *that* store, because the rollback fetches them through the
    store it builds itself. Returns the scope lineage's id.
    """
    workspace.mkdir(parents=True, exist_ok=True)

    async def _seed() -> uuid.UUID:
        from paa.config import get_settings
        from paa.effects.files import capture_prior
        from paa.effects.spec import EffectKind, EffectSpec
        from paa.ledger.store import LedgerStore
        from paa.pipelines.journal import CallJournal
        from paa.storage.coldlake import get_blob_store
        from paa.storage.relational import get_database

        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            blobs = get_blob_store(settings.storage)
            run_id = uuid.uuid4()
            journal = CallJournal(ledger, run_id, blob_store=blobs)
            await journal.run_started("demo.writer", "1.0.0")

            # A modification: prior bytes exist, so compensating restores.
            (workspace / "notes.txt").write_bytes(b"prior notes")
            restore = capture_prior(workspace, "notes.txt", blobs)
            await journal.call_proposed(1, "fs.write", {"path": "notes.txt"})
            (workspace / "notes.txt").write_bytes(b"scope's notes")
            await journal.call_completed(
                1,
                "fs.write",
                {"written": "notes.txt"},
                effect=EffectSpec.for_call(run_id, 1, EffectKind.FILE_EDIT, restore),
            )

            # A creation: no prior bytes, so compensating removes.
            (workspace / "out").mkdir(exist_ok=True)
            remove = capture_prior(workspace, "out/created.txt", blobs)
            await journal.call_proposed(2, "fs.write", {"path": "out/created.txt"})
            (workspace / "out" / "created.txt").write_bytes(b"created by scope")
            await journal.call_completed(
                2,
                "fs.write",
                {"written": "out/created.txt"},
                effect=EffectSpec.for_call(run_id, 2, EffectKind.FILE_WRITE, remove),
            )
            return run_id
        finally:
            await db.close()

    return asyncio.run(_seed())


def _seed_irreversible_scope() -> uuid.UUID:
    """Journal one external call recorded as the irreversible marker."""

    async def _seed() -> uuid.UUID:
        from paa.config import get_settings
        from paa.effects.spec import EffectKind, EffectSpec
        from paa.ledger.store import LedgerStore
        from paa.pipelines.journal import CallJournal
        from paa.storage.relational import get_database

        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            run_id = uuid.uuid4()
            journal = CallJournal(ledger, run_id)
            await journal.run_started("demo.mailer", "1.0.0")
            await journal.call_proposed(1, "mail.send", {"to": "world"})
            effect = EffectSpec.for_call(run_id, 1, EffectKind.IRREVERSIBLE)
            await journal.call_completed(1, "mail.send", {"sent": True}, effect=effect)
            return run_id
        finally:
            await db.close()

    return asyncio.run(_seed())


def _seed_big_file_scope(workspace: Path) -> uuid.UUID:
    """Journal one modification whose CURRENT state exceeds the 1 MiB cap.

    The scope's own prior was small (captured under the cap), but its
    mutation leaves the file big — the state the rollback walk's OWN
    compensation capture would have to read. The R-W2-001 fix: the walk
    records its own effect irreversible instead of failing the
    compensation, so the plan's ``would_compensate`` and the executed
    walk's ``compensated`` finally agree on the same scope.
    """

    async def _seed() -> uuid.UUID:
        from paa.config import get_settings
        from paa.effects.files import capture_prior
        from paa.effects.spec import EffectKind, EffectSpec
        from paa.ledger.store import LedgerStore
        from paa.pipelines.journal import CallJournal
        from paa.storage.coldlake import get_blob_store
        from paa.storage.relational import get_database

        workspace.mkdir(parents=True, exist_ok=True)
        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            blobs = get_blob_store(settings.storage)
            run_id = uuid.uuid4()
            journal = CallJournal(ledger, run_id, blob_store=blobs)
            await journal.run_started("demo.bigwriter", "1.0.0")
            (workspace / "big.txt").write_bytes(b"tiny prior")
            restore = capture_prior(workspace, "big.txt", blobs)
            await journal.call_proposed(1, "fs.write", {"path": "big.txt"})
            (workspace / "big.txt").write_bytes(b"x" * (1_048_576 + 5))
            await journal.call_completed(
                1,
                "fs.write",
                {"written": "big.txt"},
                effect=EffectSpec.for_call(run_id, 1, EffectKind.FILE_EDIT, restore),
            )
            return run_id
        finally:
            await db.close()

    return asyncio.run(_seed())


def _seed_drift_scope() -> uuid.UUID:
    """Journal one coarse ``workspace_drift`` effect (the D1-A kind).

    The manifest blob need not exist for the *plan* to describe the
    effect — the plan reads the ledger's records, never the blob store's
    contents, which is exactly why a plan can be honest without touching
    anything. The 64-hex placeholders are well-formed digests, which is
    all the compensation's invariant table demands.
    """

    async def _seed() -> uuid.UUID:
        from paa.config import get_settings
        from paa.effects.spec import (
            CompensationAction,
            CompensationSpec,
            EffectKind,
            EffectSpec,
        )
        from paa.ledger.store import LedgerStore
        from paa.pipelines.journal import CallJournal
        from paa.storage.relational import get_database

        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            run_id = uuid.uuid4()
            journal = CallJournal(ledger, run_id)
            await journal.run_started("demo.shell", "1.0.0")
            await journal.call_proposed(1, "bash.run", {"cmd": "make all"})
            effect = EffectSpec.for_call(
                run_id,
                1,
                EffectKind.WORKSPACE_DRIFT,
                CompensationSpec(
                    action=CompensationAction.RESTORE_SNAPSHOT,
                    path=None,
                    manifest_ref="a" * 64,
                    manifest_hash="b" * 64,
                ),
            )
            await journal.call_completed(1, "bash.run", {"drift": 3}, effect=effect)
            return run_id
        finally:
            await db.close()

    return asyncio.run(_seed())


def _seed_effect_free_scope() -> uuid.UUID:
    """Journal one run whose calls carry no effects at all."""

    async def _seed() -> uuid.UUID:
        from paa.config import get_settings
        from paa.ledger.store import LedgerStore
        from paa.pipelines.journal import CallJournal
        from paa.storage.relational import get_database

        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            run_id = uuid.uuid4()
            journal = CallJournal(ledger, run_id)
            await journal.run_started("demo.plain", "1.0.0")
            await journal.call_proposed(1, "fs.read", {"path": "x"})
            await journal.call_completed(1, "fs.read", {"read": "x"})
            return run_id
        finally:
            await db.close()

    return asyncio.run(_seed())


def _seed_real_drift_scope(workspace: Path, home: Path) -> uuid.UUID:
    """Journal one coarse ``workspace_drift`` effect with REAL restore material.

    Unlike ``_seed_drift_scope``'s well-formed placeholder digests (enough
    for the *plan*), the manifest blob and the pre-call mirror tree exist
    exactly as the shell capture would have left them — the two halves
    ``apply_snapshot_compensation`` needs to actually restore a tree: the
    home's cold-lake store holds the pre-call manifest document, and the
    pre-call tree is mirrored at ``workspace_backup_dir(home, effect_id)``.
    Returns the scope lineage's id.
    """

    async def _seed() -> uuid.UUID:
        from paa.config import get_settings
        from paa.effects.files import workspace_backup_dir
        from paa.effects.spec import (
            CompensationAction,
            CompensationSpec,
            EffectKind,
            EffectSpec,
            effect_id_for,
        )
        from paa.ledger.events import canonical_json
        from paa.ledger.store import LedgerStore
        from paa.pipelines.journal import CallJournal
        from paa.storage.coldlake import get_blob_store
        from paa.storage.relational import get_database
        from paa.validation.workspace import WorkspaceSnapshot

        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "kept.txt").write_bytes(b"pre-call\n")
        (workspace / "src").mkdir()
        (workspace / "src" / "mod.py").write_bytes(b"print('pre')\n")

        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            blobs = get_blob_store(settings.storage)
            run_id = uuid.uuid4()
            snapshot = WorkspaceSnapshot.capture(workspace)
            document = canonical_json(
                {"entries": dict(snapshot.entries), "manifest_hash": snapshot.manifest_hash}
            ).encode("utf-8")
            descriptor = blobs.put(document)
            effect_id = effect_id_for(run_id, 1)
            snapshot.backup(workspace_backup_dir(home, effect_id))

            journal = CallJournal(ledger, run_id, blob_store=blobs)
            await journal.run_started("demo.shell", "1.0.0")
            await journal.call_proposed(1, "bash.run", {"cmd": "make a mess"})
            effect = EffectSpec.for_call(
                run_id,
                1,
                EffectKind.WORKSPACE_DRIFT,
                CompensationSpec(
                    action=CompensationAction.RESTORE_SNAPSHOT,
                    path=None,
                    manifest_ref=str(descriptor.sha256),
                    manifest_hash=snapshot.manifest_hash,
                ),
            )
            await journal.call_completed(1, "bash.run", {"drift": 2}, effect=effect)
            return run_id
        finally:
            await db.close()

    return asyncio.run(_seed())


def _seed_mixed_scope(workspace: Path, home: Path) -> uuid.UUID:
    """Journal one file effect AND one drift effect on one scope.

    Call 1 is a file modification (its small prior is restorable per-file);
    call 2 is the shell drift whose pre-call manifest sees the *modified*
    tree. Under ``--coarse --yes`` the walk restores newest-first: the
    drift first (the whole tree to its pre-drift state, file included),
    then the file effect (to its own prior) — both classes, one walk.
    """

    async def _seed() -> uuid.UUID:
        from paa.config import get_settings
        from paa.effects.files import capture_prior, workspace_backup_dir
        from paa.effects.spec import (
            CompensationAction,
            CompensationSpec,
            EffectKind,
            EffectSpec,
            effect_id_for,
        )
        from paa.ledger.events import canonical_json
        from paa.ledger.store import LedgerStore
        from paa.pipelines.journal import CallJournal
        from paa.storage.coldlake import get_blob_store
        from paa.storage.relational import get_database
        from paa.validation.workspace import WorkspaceSnapshot

        workspace.mkdir(parents=True, exist_ok=True)
        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            blobs = get_blob_store(settings.storage)
            run_id = uuid.uuid4()
            journal = CallJournal(ledger, run_id, blob_store=blobs)
            await journal.run_started("demo.mixed", "1.0.0")

            # Call 1: a file modification with a small restorable prior.
            (workspace / "notes.txt").write_bytes(b"prior notes")
            restore = capture_prior(workspace, "notes.txt", blobs)
            await journal.call_proposed(1, "fs.write", {"path": "notes.txt"})
            (workspace / "notes.txt").write_bytes(b"scope's notes")
            await journal.call_completed(
                1,
                "fs.write",
                {"written": "notes.txt"},
                effect=EffectSpec.for_call(run_id, 1, EffectKind.FILE_EDIT, restore),
            )

            # Call 2: the shell drift, newest — its pre-call manifest sees
            # the modified tree, and its mirror is real restore material.
            snapshot = WorkspaceSnapshot.capture(workspace)
            document = canonical_json(
                {"entries": dict(snapshot.entries), "manifest_hash": snapshot.manifest_hash}
            ).encode("utf-8")
            descriptor = blobs.put(document)
            snapshot.backup(workspace_backup_dir(home, effect_id_for(run_id, 2)))
            await journal.call_proposed(2, "bash.run", {"cmd": "make a mess"})
            effect = EffectSpec.for_call(
                run_id,
                2,
                EffectKind.WORKSPACE_DRIFT,
                CompensationSpec(
                    action=CompensationAction.RESTORE_SNAPSHOT,
                    path=None,
                    manifest_ref=str(descriptor.sha256),
                    manifest_hash=snapshot.manifest_hash,
                ),
            )
            await journal.call_completed(2, "bash.run", {"drift": 2}, effect=effect)
            return run_id
        finally:
            await db.close()

    return asyncio.run(_seed())


def _total_ledger_rows() -> int:
    """Every row in the isolated home's ledger, across all lineages.

    The dry-run contract's oracle: a plan must not append anything —
    not to the scope's correlation, and not to a fresh rollback lineage
    (which is what today's executed walk mints, even on a no-op).
    """

    async def _count() -> int:
        from paa.config import get_settings
        from paa.ledger.store import LedgerStore
        from paa.storage.relational import get_database

        settings = get_settings()
        settings.ensure_directories()
        db = get_database(settings)
        await db.connect()
        try:
            rows = await LedgerStore(db).events_since(
                datetime(1970, 1, 1, tzinfo=UTC), limit=10_000
            )
            assert len(rows) < 10_000, "the row-count oracle saturated its scan"
            return len(rows)
        finally:
            await db.close()

    return asyncio.run(_count())


class TestTheHelp:
    def test_the_verb_names_its_flags(self) -> None:
        result = _invoke(["rollback", "--help"])

        assert result.exit_code == 0
        plain = _plain(result.stdout)
        assert "--workspace" in plain
        assert "--json" in plain
        assert "--yes" in plain
        assert "--coarse" in plain

    def test_the_top_level_help_lists_rollback(self) -> None:
        result = _invoke(["--help"])

        assert result.exit_code == 0
        assert "rollback" in _plain(result.stdout)


class TestUsageErrors:
    def test_a_scope_that_is_not_an_id_exits_two(self) -> None:
        """A scope that cannot name a lineage is a usage error, not a miss.

        The check runs before the runtime is built — a validation that
        happens after it has already paid for the thing it was meant to
        prevent (the ``tests/coder/test_agent.py`` rule).
        """
        result = _invoke(["rollback", "not-a-uuid"])

        assert result.exit_code == 2
        assert "not a task or lineage id" in result.stdout

    def test_compensable_effects_without_a_workspace_refuse(self, tmp_path: Path) -> None:
        scope = _seed_file_scope(tmp_path / "ws")

        result = _invoke(["rollback", str(scope)])

        # The named refusal is a usage error: the operator can act on it
        # by naming the jail their effects live under.
        assert result.exit_code == 2
        assert "rollback refused" in result.stdout
        assert "--workspace" in result.stdout


class TestNotFound:
    def test_an_unknown_scope_exits_one(self) -> None:
        result = _invoke(["rollback", str(uuid.uuid4())])

        assert result.exit_code == 1
        assert "no such task or lineage" in result.stdout


class TestTheWalk:
    def test_file_effects_are_settled_and_reported(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)

        result = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--yes"]
        )

        assert result.exit_code == 0
        # The world: the modification's prior bytes are back, the
        # creation is gone — nothing the scope did to files survives.
        assert (ws / "notes.txt").read_bytes() == b"prior notes"
        assert not (ws / "out" / "created.txt").exists()
        plain = _plain(result.stdout)
        assert "2 compensated, 0 already, 0 irreversible, 0 failed" in plain
        assert "rollback lineage" in plain

    def test_a_second_run_is_an_honest_no_op(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)
        first = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--yes"]
        )
        assert first.exit_code == 0

        second = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--yes"]
        )

        # Nothing rolled back THIS run: exit 1, every effect reported as
        # already settled — the CLI maps the report, it does not restate
        # it. Read through --json because the human table *truncates* the
        # status cell (Rich's ellipsis overflow), and the assertion is
        # about the vocabulary, not the rendering.
        assert second.exit_code == 1
        report: dict[str, Any] = json.loads(second.stdout)
        assert report["summary"] == {
            "effects": 2,
            "compensated": 0,
            "already_compensated": 2,
            "irreversible": 0,
            "failed": 0,
            "unreversed": 0,
        }
        assert {entry["status"] for entry in report["entries"]} == {
            "already_compensated"
        }
        # The workspace is untouched by the second run.
        assert (ws / "notes.txt").read_bytes() == b"prior notes"
        assert not (ws / "out" / "created.txt").exists()

    def test_a_plain_table_plan_of_an_already_compensated_scope(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """TREV P3: the plain-table plan path for the settled case — the
        table's ``already_compensated`` status word and the exit-1 counts
        line. The settled re-plan was exercised only in JSON before (the
        80-column table truncates the status cell); at a wide console the
        word renders whole and the counts line states the no-op."""
        monkeypatch.setenv("COLUMNS", "200")
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)
        executed = _invoke(["rollback", str(scope), "--workspace", str(ws), "--yes"])
        assert executed.exit_code == 0

        result = _invoke(["rollback", str(scope), "--workspace", str(ws)])

        assert result.exit_code == 1
        plain = _plain(result.stdout)
        assert "already_compensated" in plain
        assert "0 would compensate, 2 already, 0 irreversible, 0 unreversed" in plain
        assert "dry run" in plain
        # And the settled world stands: the re-plan touched nothing.
        assert (ws / "notes.txt").read_bytes() == b"prior notes"
        assert not (ws / "out" / "created.txt").exists()

    def test_the_json_report_is_machine_readable(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)

        result = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--yes"]
        )

        assert result.exit_code == 0
        report: dict[str, Any] = json.loads(result.stdout)
        # The additive mode key (P-105): an executed report names its mode,
        # every pre-existing key unchanged.
        assert report["mode"] == "execute"
        assert report["scope"] == str(scope)
        assert report["summary"] == {
            "effects": 2,
            "compensated": 2,
            "already_compensated": 0,
            "irreversible": 0,
            "failed": 0,
            "unreversed": 0,
        }
        assert {entry["status"] for entry in report["entries"]} == {"compensated"}
        # The irreversible contract travels in the JSON too: an owner
        # call is named for every entry, so a report consumer never has
        # to guess which journalled call an effect rode.
        for entry in report["entries"]:
            assert entry["owner_call"].endswith(("/call:1", "/call:2"))

    def test_the_plan_and_the_walk_agree_on_an_over_cap_current_state(
        self, tmp_path: Path
    ) -> None:
        """R-W2-001 at the door: a scope whose current state exceeds the
        1 MiB capture cap — the plan and the executed walk must AGREE
        (the review's CAP4 divergence: plan ``would_compensate``/exit 0
        while the walk ``failed``/exit 1 overstated what --yes could do)."""
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_big_file_scope(ws)

        plan = _invoke(["rollback", str(scope), "--workspace", str(ws), "--json"])
        assert plan.exit_code == 0
        planned = json.loads(plan.stdout)
        assert planned["summary"]["would_compensate"] == 1

        executed = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--yes"]
        )
        assert executed.exit_code == 0
        report = json.loads(executed.stdout)
        assert report["summary"] == {
            "effects": 1,
            "compensated": 1,
            "already_compensated": 0,
            "irreversible": 0,
            "failed": 0,
            "unreversed": 0,
        }
        # The small prior is back — the walk did not fail the compensation
        # of an effect that was honest when minted.
        assert (ws / "big.txt").read_bytes() == b"tiny prior"


class TestIrreversibleBoundary:
    def test_an_irreversible_only_scope_rolls_back_nothing_and_says_so(
        self, tmp_path: Path
    ) -> None:
        scope = _seed_irreversible_scope()

        result = _invoke(["rollback", str(scope), "--json"])

        # Nothing was compensable, so nothing rolled back: exit 1, with
        # the irreversible effect reported rather than "fixed" — a
        # report that overstated recovery would be worse than none.
        # The detail and owner call are asserted through --json: the
        # human table truncates long cells, and this contract is about
        # the words, not the rendering.
        assert result.exit_code == 1
        report: dict[str, Any] = json.loads(result.stdout)
        assert report["summary"]["irreversible"] == 1
        (entry,) = report["entries"]
        assert entry["status"] == "irreversible"
        assert entry["owner_call"] == f"{scope}/call:1"
        assert "no compensation exists" in entry["detail"]


class TestThePlan:
    """The dry-run default (P-105): a bare ``paa rollback`` prints the
    plan and touches nothing — no files, no ledger rows, no lineage."""

    def test_a_bare_rollback_prints_the_plan_and_mutates_nothing(
        self, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)
        rows_before = _total_ledger_rows()

        result = _invoke(["rollback", str(scope), "--workspace", str(ws)])

        # The plan is actionable, so the shell still sees "found work": 0.
        assert result.exit_code == 0
        plain = _plain(result.stdout)
        assert "would compensate" in plain
        assert "dry run" in plain
        # Nothing mutated: the scope's edits are still on disk — the
        # pre-fix verb restored them on first contact (the RED below).
        assert (ws / "notes.txt").read_bytes() == b"scope's notes"
        assert (ws / "out" / "created.txt").read_bytes() == b"created by scope"
        # ...and nothing was written: not to the scope, not to a rollback
        # lineage. A no-op rollback used to mint a lineage; a plan mints
        # nothing by construction.
        assert _total_ledger_rows() == rows_before

    def test_the_json_plan_carries_mode_and_statuses(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)

        result = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json"]
        )

        assert result.exit_code == 0
        report: dict[str, Any] = json.loads(result.stdout)
        assert report["mode"] == "plan"
        # Nothing was minted, and the report says so with an explicit
        # null rather than inventing a lineage id.
        assert report["rollback_lineage"] is None
        assert report["scope"] == str(scope)
        assert report["summary"] == {
            "effects": 2,
            "would_compensate": 2,
            "already_compensated": 0,
            "irreversible": 0,
            "unreversed": 0,
        }
        # Newest-first: the walk's order is the ledger's replay order —
        # the creation (seq 2) is reported before the edit (seq 1).
        from paa.effects.spec import effect_id_for

        assert report["entries"][0]["effect_id"] == effect_id_for(scope, 2)
        assert report["entries"][0]["status"] == "would_compensate"
        assert "remove out/created.txt" in report["entries"][0]["detail"]
        assert report["entries"][1]["effect_id"] == effect_id_for(scope, 1)
        assert report["entries"][1]["status"] == "would_compensate"
        for entry in report["entries"]:
            assert entry["owner_call"].endswith(("/call:1", "/call:2"))

    def test_an_effect_free_scope_plans_nothing_and_mints_nothing(self) -> None:
        scope = _seed_effect_free_scope()
        rows_before = _total_ledger_rows()

        result = _invoke(["rollback", str(scope)])

        # Exit 1 (nothing actionable), the honest line, and — the
        # improvement over the executed walk — no rollback lineage minted
        # for the nothing that was found.
        assert result.exit_code == 1
        assert "no effects recorded" in result.stdout
        assert _total_ledger_rows() == rows_before

    def test_a_plan_of_only_irreversibles_mints_no_lineage(self) -> None:
        scope = _seed_irreversible_scope()
        rows_before = _total_ledger_rows()

        result = _invoke(["rollback", str(scope)])

        assert result.exit_code == 1
        assert _total_ledger_rows() == rows_before

    def test_yes_preserves_the_executed_contract(self, tmp_path: Path) -> None:
        """``--yes`` is today's verb, byte-for-byte: the walk executes,
        the world changes, the summary line and exit code are the ones
        the pre-dry-run pins wrote."""
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)

        result = _invoke(["rollback", str(scope), "--workspace", str(ws), "--yes"])

        assert result.exit_code == 0
        assert (ws / "notes.txt").read_bytes() == b"prior notes"
        assert not (ws / "out" / "created.txt").exists()
        plain = _plain(result.stdout)
        assert "2 compensated, 0 already, 0 irreversible, 0 failed" in plain
        assert "rollback lineage" in plain

    def test_the_plan_maps_one_to_one_onto_what_yes_then_reports(
        self, tmp_path: Path
    ) -> None:
        """The property that makes the plan honest: every
        ``would_compensate`` row becomes a ``compensated`` row under
        ``--yes`` (minus ``failed``, which only execution can reveal),
        and a re-planned scope reads as already settled."""
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)

        plan = _invoke(["rollback", str(scope), "--workspace", str(ws), "--json"])
        assert plan.exit_code == 0
        planned: dict[str, Any] = json.loads(plan.stdout)
        assert all(e["status"] == "would_compensate" for e in planned["entries"])

        executed = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--yes"]
        )
        assert executed.exit_code == 0
        report: dict[str, Any] = json.loads(executed.stdout)
        assert [e["effect_id"] for e in report["entries"]] == [
            e["effect_id"] for e in planned["entries"]
        ]
        assert [e["status"] for e in report["entries"]] == ["compensated", "compensated"]

        replanned = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json"]
        )
        assert replanned.exit_code == 1
        re_report: dict[str, Any] = json.loads(replanned.stdout)
        assert re_report["summary"] == {
            "effects": 2,
            "would_compensate": 0,
            "already_compensated": 2,
            "irreversible": 0,
            "unreversed": 0,
        }

    def test_the_verb_still_refuses_an_unknown_scope_with_exit_one(self) -> None:
        result = _invoke(["rollback", str(uuid.uuid4())])

        assert result.exit_code == 1
        assert "no such task or lineage" in result.stdout

    def test_a_saturated_registry_scan_is_a_named_refusal_exit_two(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A plan must never be built on a truncated read: when the
        registry's compensated-set scan saturates (``_SCAN_LIMIT``, pinned
        down to 1 here so one seeded effect-bearing row saturates it), the
        plan refuses by name — exit 2 — instead of understating the work."""
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)
        monkeypatch.setattr("paa.effects.registry._SCAN_LIMIT", 1, raising=True)

        result = _invoke(["rollback", str(scope), "--workspace", str(ws), "--json"])

        assert result.exit_code == 2
        assert "rollback refused" in result.stdout
        assert "saturated" in result.stdout


class TestTheCoarseFlag:
    """``--coarse`` (D1-A): the plan half is landed — the drift restore
    joins the plan when flagged, and is reported unreversed (with the
    rerun hint) without it."""

    def test_a_bare_plan_reports_drift_as_unreversed_with_the_hint(self) -> None:
        scope = _seed_drift_scope()

        result = _invoke(["rollback", str(scope), "--json"])

        assert result.exit_code == 1
        report: dict[str, Any] = json.loads(result.stdout)
        assert report["mode"] == "plan"
        assert report["summary"]["unreversed"] == 1
        (entry,) = report["entries"]
        assert entry["status"] == "unreversed"
        assert entry["kind"] == "workspace_drift"
        assert "--coarse" in entry["detail"]

    def test_coarse_joins_the_drift_restore_into_the_plan(self, tmp_path: Path) -> None:
        scope = _seed_drift_scope()
        ws = tmp_path / "ws"
        ws.mkdir()

        result = _invoke(
            ["rollback", str(scope), "--coarse", "--workspace", str(ws), "--json"]
        )

        assert result.exit_code == 0
        report: dict[str, Any] = json.loads(result.stdout)
        assert report["summary"] == {
            "effects": 1,
            "would_compensate": 1,
            "already_compensated": 0,
            "irreversible": 0,
            "unreversed": 0,
        }
        (entry,) = report["entries"]
        assert entry["status"] == "would_compensate"
        assert "restore_snapshot" in entry["detail"]

    def test_coarse_plan_refuses_without_a_workspace(self) -> None:
        """With ``--coarse`` the plan promises a whole-tree restore —
        which the jail cannot run without the root, so the plan says so
        up front instead of promising what it cannot execute."""
        scope = _seed_drift_scope()

        result = _invoke(["rollback", str(scope), "--coarse"])

        assert result.exit_code == 2
        assert "rollback refused" in result.stdout
        assert "--workspace" in result.stdout

    def test_coarse_with_yes_executes_the_drift_restore(self, tmp_path: Path) -> None:
        """The coarse EXECUTION leg, landed (T-IMPR-2 / R-W2-007 moot): the
        restore runs INSIDE the one rollback walk — newest-first, sharing
        the exactly-once oracle — instead of the named refusal this test
        used to pin. The tree is actually restored (a true restore, not
        an overlay: the extraneous file the shell added is gone), the
        walk's own effect on the rollback lineage is the honest
        ``irreversible`` marker (a whole-tree restore carries no per-file
        compensation), and the exit is 0 — one compensation executed."""
        ws = tmp_path / "ws"
        ws.mkdir()
        home = Path(os.environ["PAA_HOME"])
        scope = _seed_real_drift_scope(ws, home)
        # The post-drift world the shell left behind.
        (ws / "extraneous.txt").write_bytes(b"added by the shell\n")
        (ws / "src" / "mod.py").write_bytes(b"print('mutated')\n")

        result = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--coarse", "--yes"]
        )

        assert result.exit_code == 0
        report: dict[str, Any] = json.loads(result.stdout)
        assert report["summary"] == {
            "effects": 1,
            "compensated": 1,
            "already_compensated": 0,
            "irreversible": 0,
            "failed": 0,
            "unreversed": 0,
        }
        (entry,) = report["entries"]
        assert entry["status"] == "compensated"
        assert "restored_snapshot" in entry["detail"]
        assert "irreversible" in entry["detail"]
        # The tree is the pre-call snapshot: the mutation undone, the
        # extraneous file removed (remove_extraneous).
        assert (ws / "kept.txt").read_bytes() == b"pre-call\n"
        assert (ws / "src" / "mod.py").read_bytes() == b"print('pre')\n"
        assert not (ws / "extraneous.txt").exists()

        # A second run is the honest no-op: the drift is settled now.
        second = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--coarse", "--yes"]
        )
        assert second.exit_code == 1
        second_report: dict[str, Any] = json.loads(second.stdout)
        assert second_report["summary"]["already_compensated"] == 1

    def test_a_mixed_scope_restores_both_newest_first_under_coarse_yes(
        self, tmp_path: Path
    ) -> None:
        """TREV-01's P2 mixed-scope pin, riding the landed coarse leg: a
        scope holding BOTH a file effect and a drift effect restores BOTH
        under ``--coarse --yes`` — in the ONE walk, newest-first: the
        drift (call 2) restores the whole tree to its pre-drift state
        first, then the file effect (call 1) restores its own prior. The
        walk's own effects prove the interleaving actually happened in
        one lineage: two compensates rows, the drift first."""
        ws = tmp_path / "ws"
        ws.mkdir()
        home = Path(os.environ["PAA_HOME"])
        scope = _seed_mixed_scope(ws, home)
        # The post-drift world: the shell grew a file after call 2.
        (ws / "made.txt").write_bytes(b"shell output\n")

        result = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--coarse", "--yes"]
        )

        assert result.exit_code == 0
        report: dict[str, Any] = json.loads(result.stdout)
        assert report["summary"] == {
            "effects": 2,
            "compensated": 2,
            "already_compensated": 0,
            "irreversible": 0,
            "failed": 0,
            "unreversed": 0,
        }
        # Newest-first: the drift (call 2) walked before the file (call 1).
        assert [entry["kind"] for entry in report["entries"]] == [
            "workspace_drift",
            "file_edit",
        ]
        # Both classes restored: the extraneous shell file is gone AND the
        # file effect's own prior is back.
        assert not (ws / "made.txt").exists()
        assert (ws / "notes.txt").read_bytes() == b"prior notes"

    def test_coarse_with_yes_on_a_per_file_scope_executes_the_file_effects(
        self, tmp_path: Path
    ) -> None:
        """The additive semantics, pinned from the execution side: ``--coarse``
        ADDS the coarse restore to the walk (``--coarse --yes`` = plain
        ``--yes`` plus the drift restores, interleaved) — a scope with only
        file effects settles them exactly as plain ``--yes`` does. The old
        refusal-door pin asserted nothing executes; the leg it refused to
        guess at is now landed and the two-layer truth is: per-file under
        ``--yes``, drift under ``--coarse --yes``, both in one walk."""
        ws = tmp_path / "ws"
        ws.mkdir()
        scope = _seed_file_scope(ws)
        result = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--yes"]
        )
        # A fresh seed, settled under the coarse flag: the same two file
        # effects, no drift in the scope for it to add — additive means
        # "exactly what plain --yes would have settled", nothing withheld.
        ws2 = tmp_path / "ws2"
        scope2 = _seed_file_scope(ws2)
        coarse = _invoke(
            ["rollback", str(scope2), "--workspace", str(ws2), "--json", "--coarse", "--yes"]
        )

        assert result.exit_code == 0
        assert coarse.exit_code == 0
        coarse_report: dict[str, Any] = json.loads(coarse.stdout)
        assert coarse_report["summary"]["compensated"] == 2
        assert (ws2 / "notes.txt").read_bytes() == b"prior notes"
        assert not (ws2 / "out" / "created.txt").exists()

    def test_plain_yes_reports_the_drift_unreversed_exactly_as_before(
        self, tmp_path: Path
    ) -> None:
        """The other half of the two-layer truth, now pinned from execution:
        plain ``--yes`` (no ``--coarse``) does NOT execute the drift
        restore — the effect is reported ``unreversed`` with the rerun
        hint, the tree is untouched, exit 1. The coarse authorization is
        the operator's to give; the walk never assumes it."""
        ws = tmp_path / "ws"
        ws.mkdir()
        home = Path(os.environ["PAA_HOME"])
        scope = _seed_real_drift_scope(ws, home)
        (ws / "extraneous.txt").write_bytes(b"added by the shell\n")

        result = _invoke(
            ["rollback", str(scope), "--workspace", str(ws), "--json", "--yes"]
        )

        assert result.exit_code == 1
        report: dict[str, Any] = json.loads(result.stdout)
        assert report["summary"]["unreversed"] == 1
        (entry,) = report["entries"]
        assert entry["status"] == "unreversed"
        assert "--coarse" in entry["detail"]
        # Nothing was restored: the drift's world stands.
        assert (ws / "extraneous.txt").read_bytes() == b"added by the shell\n"

    def test_an_unknown_scope_with_coarse_and_yes_exits_one(
        self, tmp_path: Path
    ) -> None:
        """R-W2-007, moot and pinned: with the coarse-refusal door removed,
        an unknown scope under ``--coarse --yes`` meets the existence
        check — "no such task or lineage", exit 1 — not a coarse-shaped
        refusal about a scope that has nothing to do with coarse."""
        result = _invoke(
            ["rollback", str(uuid.uuid4()), "--coarse", "--yes"]
        )

        assert result.exit_code == 1
        assert "no such task or lineage" in result.stdout

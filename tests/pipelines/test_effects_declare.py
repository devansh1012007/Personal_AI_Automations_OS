"""The declared-effects validator — the ONE door both completion doors import.

The contract under test (P-104, Option A): a child may declare what it did
to its workspace; the host validates the declaration fail-closed and mints
every effect itself. The validator is the single path from a declaration to
a minted :class:`~paa.effects.spec.EffectSpec`, so both doors
(:mod:`paa.pipelines.sandboxed`, :mod:`paa.pipelines.rpc_host`) refuse the
same malformed declare with the same named reason — a validator that drifts
between doors is a jail that holds on one transport and not the other.

The path rules mirror ``paa.effects.spec``'s data-level validation
(spec.py:125-161) because the minted compensation must survive that
module's own construction invariants; the jail rules delegate to
``paa.sandbox.base`` because that is the containment the rollback executor
enforces at compensation time.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from paa.effects.spec import (
    CompensationAction,
    CompensationSpec,
    EffectKind,
    effect_id_for,
)
from paa.ledger.store import LedgerStore
from paa.pipelines.effects_declare import (
    MAX_DECLARE_ENTRIES,
    DeclaredEffect,
    DeclaredEffectRefused,
    _validate_declared_path,
    mint_declared_effect,
    parse_declared_effects,
    plan_declared_effects,
    validate_against_jail,
)
from paa.pipelines.journal import CallJournal


def _entries(*entries: dict[str, str]) -> list[dict[str, str]]:
    return list(entries)


class TestParseDeclaredEffects:
    """Shape and bound: the declare is data, and the vocabulary is closed."""

    def test_an_absent_declare_reads_as_no_declare(self) -> None:
        assert parse_declared_effects(None) == ()

    def test_an_empty_list_reads_as_no_declare(self) -> None:
        assert parse_declared_effects([]) == ()

    def test_a_well_formed_declare_parses(self) -> None:
        declared = parse_declared_effects(
            _entries(
                {"path": "out/report.txt", "action": "created"},
                {"path": "state/state.json", "action": "modified"},
            )
        )
        assert declared == (
            DeclaredEffect(path="out/report.txt", action="created"),
            DeclaredEffect(path="state/state.json", action="modified"),
        )

    def test_a_non_list_declare_is_refused_by_name(self) -> None:
        for raw in ("created", {"path": "x", "action": "created"}, 7):
            with pytest.raises(DeclaredEffectRefused, match="must be a list"):
                parse_declared_effects(raw)

    def test_an_oversized_declare_is_refused_at_the_bound(self) -> None:
        entries = [
            {"path": f"f{i}.txt", "action": "created"}
            for i in range(MAX_DECLARE_ENTRIES + 1)
        ]
        with pytest.raises(
            DeclaredEffectRefused, match=f"exceed the {MAX_DECLARE_ENTRIES}-entry bound"
        ):
            parse_declared_effects(entries)

    def test_a_declare_at_the_bound_parses(self) -> None:
        entries = [{"path": f"f{i}.txt", "action": "created"} for i in range(MAX_DECLARE_ENTRIES)]
        assert len(parse_declared_effects(entries)) == MAX_DECLARE_ENTRIES

    def test_a_non_dict_entry_is_refused(self) -> None:
        with pytest.raises(DeclaredEffectRefused, match="exactly 'path' and 'action'"):
            parse_declared_effects(["out/x.txt"])

    def test_an_entry_with_missing_fields_is_refused(self) -> None:
        with pytest.raises(DeclaredEffectRefused, match="exactly 'path' and 'action'"):
            parse_declared_effects([{"path": "out/x.txt"}])
        with pytest.raises(DeclaredEffectRefused, match="exactly 'path' and 'action'"):
            parse_declared_effects([{"action": "created"}])

    def test_an_entry_with_extra_fields_is_refused(self) -> None:
        with pytest.raises(DeclaredEffectRefused, match="exactly 'path' and 'action'"):
            parse_declared_effects(
                [{"path": "out/x.txt", "action": "created", "compensation": {"action": "remove"}}]
            )

    def test_a_non_string_path_is_refused(self) -> None:
        with pytest.raises(DeclaredEffectRefused, match="exactly 'path' and 'action'"):
            parse_declared_effects([{"path": 3, "action": "created"}])

    def test_an_unknown_action_is_refused_by_name(self) -> None:
        with pytest.raises(DeclaredEffectRefused, match="'created' or 'modified'"):
            parse_declared_effects([{"path": "out/x.txt", "action": "deleted"}])


class TestPathDataRules:
    """CompensationSpec-grade rules, mirrored from spec.py:125-161."""

    @pytest.mark.parametrize(
        ("path", "match"),
        [
            ("", "must not be empty"),
            ("a" * 1025, "exceeds 1024 chars"),
            ("a\\b.txt", "must be posix"),
            ("out/x\x00.txt", "NUL"),
            ("../outside.txt", "escapes the workspace jail"),
            ("./inside.txt", "escapes the workspace jail"),
            ("out//x.txt", "escapes the workspace jail"),
            ("out/x/", "escapes the workspace jail"),
            ("/etc/passwd", "escapes the workspace jail"),
            ("\\etc/passwd", "escapes the workspace jail"),
            ("C:temp/x.txt", "escapes the workspace jail"),
        ],
    )
    def test_a_path_that_cannot_be_compensated_is_refused(self, path: str, match: str) -> None:
        with pytest.raises(DeclaredEffectRefused, match=match):
            parse_declared_effects([{"path": path, "action": "created"}])

    def test_a_1024_char_path_parses(self) -> None:
        path = "d/" + "x" * 1022
        assert len(path) == 1024
        assert parse_declared_effects([{"path": path, "action": "created"}])


class TestParseLayerEscapeRules:
    """R-W1-108: the parse layer's escape classes pinned directly, no jail.

    ``_validate_declared_path`` is the *data-level* half of the jail — it
    must refuse the escape-shaped classes before any filesystem exists.
    The parametrized table above drives it through
    ``parse_declared_effects`` (list + entry shape in the way); this class
    calls the path rule itself, so the parse layer's own promise is
    asserted without any jail involvement and the two defense layers stay
    independently pinned.

    Redundancy map (stated, because it is deliberate defense in depth):
    the drive-letter and backslash-led classes are attributed to the
    escape-shaped rule *by reason category* (a later posix rule would say
    "must be posix" — that mismatch is what the recovery-era ordering fix
    pins); the absolute-path class is re-caught by the traversal-parts
    rule with the same category, so its refusal is doubly redundant — the
    pin keeps the parse layer's refusal visible even so.
    """

    @pytest.mark.parametrize(
        "path",
        [
            "/etc/passwd",
            "\\etc/passwd",
            "C:temp/x.txt",
            "../outside.txt",
            "./inside.txt",
            "out//x.txt",
            "out/x/",
        ],
    )
    def test_the_parse_layer_itself_refuses_escape_shaped_paths(self, path: str) -> None:
        with pytest.raises(DeclaredEffectRefused, match="escapes the workspace jail"):
            _validate_declared_path(path)

    def test_the_drive_letter_class_is_refused_by_the_escape_rule(self) -> None:
        # Uniquely attributed: no other parse rule fires for this shape
        # (no backslash, no empty/./.. part), so the refusal's category
        # IS the escape rule's — removing it leaves this input unrefused.
        with pytest.raises(DeclaredEffectRefused, match="escapes the workspace jail") as exc:
            _validate_declared_path("C:temp/x.txt")
        assert exc.value.reason == "path escapes the workspace jail"


class TestAgainstJail:
    """The workspace jail: both sides resolved, symlink collapse refuses."""

    async def test_an_in_jail_path_passes_without_existing(self, tmp_path: Path) -> None:
        declared = parse_declared_effects([{"path": "made/later.txt", "action": "created"}])
        validate_against_jail(declared, tmp_path)  # no raise; existence is not v1's claim to check

    async def test_a_missing_workspace_root_refuses_by_name(self, tmp_path: Path) -> None:
        declared = parse_declared_effects([{"path": "x.txt", "action": "created"}])
        with pytest.raises(DeclaredEffectRefused, match="workspace root is missing"):
            validate_against_jail(declared, tmp_path / "nope")

    async def test_the_scratch_premise_refuses_every_declare(self) -> None:
        declared = parse_declared_effects([{"path": "x.txt", "action": "created"}])
        with pytest.raises(DeclaredEffectRefused, match="no caller-named workspace"):
            validate_against_jail(declared, None)

    async def test_a_jail_escape_surviving_parse_refuses(
        self, tmp_path: Path
    ) -> None:
        # A path that parses clean but resolves outside: an in-jail name
        # that is itself a symlink is the case the data rules cannot see.
        outside = tmp_path.parent / f"outside-{uuid.uuid4().hex[:6]}"
        outside.mkdir()
        jail = tmp_path / "jail"
        jail.mkdir()
        (jail / "link").symlink_to(outside)
        declared = parse_declared_effects([{"path": "link", "action": "created"}])
        with pytest.raises(DeclaredEffectRefused, match="escapes the workspace jail"):
            validate_against_jail(declared, jail)

    async def test_a_duplicate_declared_path_refuses(self, tmp_path: Path) -> None:
        declared = parse_declared_effects(
            _entries(
                {"path": "x.txt", "action": "created"},
                {"path": "x.txt", "action": "modified"},
            )
        )
        with pytest.raises(DeclaredEffectRefused, match="duplicate declared path"):
            validate_against_jail(declared, tmp_path)


class TestMinting:
    """The host mints; the child never supplies ids or owners."""

    def test_a_created_declaration_mints_a_compensable_file_write(self, tmp_path: Path) -> None:
        run_id = uuid.uuid4()
        declared = parse_declared_effects([{"path": "out/x.txt", "action": "created"}])
        validate_against_jail(declared, tmp_path)
        spec = mint_declared_effect(declared[0], run_id, 1)
        assert spec.kind is EffectKind.FILE_WRITE
        assert spec.owner.lineage == str(run_id)
        assert spec.owner.seq == 1
        assert spec.effect_id == effect_id_for(run_id, 1)
        assert spec.compensation is not None
        assert spec.compensation.action is CompensationAction.REMOVE
        assert spec.compensation.path == "out/x.txt"
        assert spec.compensation.prior_sha256 is None  # remove records no prior content

    def test_a_modified_declaration_mints_an_honest_irreversible(self, tmp_path: Path) -> None:
        run_id = uuid.uuid4()
        declared = parse_declared_effects([{"path": "state.json", "action": "modified"}])
        validate_against_jail(declared, tmp_path)
        spec = mint_declared_effect(declared[0], run_id, 3)
        assert spec.kind is EffectKind.IRREVERSIBLE
        assert spec.compensation is None  # no prior bytes: nothing honest to restore
        assert spec.owner.seq == 3

    def test_the_compensation_survives_the_spec_construction_invariants(
        self, tmp_path: Path
    ) -> None:
        # The validator's rules exist so the minted compensation survives
        # CompensationSpec's own __post_init__ — the drift tripwire.
        declared = parse_declared_effects([{"path": "out/x.txt", "action": "created"}])
        validate_against_jail(declared, tmp_path)
        spec = mint_declared_effect(declared[0], uuid.uuid4(), 1)
        rebuilt = CompensationSpec(
            spec.compensation.action,
            spec.compensation.path,
            spec.compensation.prior_sha256,
            spec.compensation.prior_bytes_ref,
        )
        assert rebuilt.to_payload() == spec.compensation.to_payload()

    async def test_a_declare_riding_the_wrong_call_aborts(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The owner-must-be-call invariant, end-to-end through the mint path.

        A minted effect carried by a call row that is not its owner aborts
        before anything is appended (journal.py:395-401) — the regression
        guard that keeps the doors' minted specs honest even if a future
        change mints for the wrong seq.
        """
        from paa.pipelines.effects_declare import DECLARE_METHOD

        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        declared = parse_declared_effects([{"path": "out/x.txt", "action": "created"}])
        validate_against_jail(declared, tmp_path)
        spec = mint_declared_effect(declared[0], run_id, 1)
        with pytest.raises(ValueError, match="owner must be the call it rides"):
            await journal.call_completed(
                2, DECLARE_METHOD, {"status": "completed", "declared": 1}, effect=spec
            )


class TestPlanning:
    """The one-shot door's plan: deterministic seqs, all-or-nothing."""

    async def test_the_plan_is_empty_without_a_declare(self, tmp_path: Path) -> None:
        plan = plan_declared_effects(
            None, workspace=tmp_path, run_id=uuid.uuid4(), first_seq=1
        )
        assert plan == []

    async def test_the_plan_mints_deterministic_seqs(self, tmp_path: Path) -> None:
        run_id = uuid.uuid4()
        plan = plan_declared_effects(
            _entries(
                {"path": "a.txt", "action": "created"},
                {"path": "b.txt", "action": "modified"},
            ),
            workspace=tmp_path,
            run_id=run_id,
            first_seq=1,
        )
        assert [planned.seq for planned in plan] == [1, 2]
        assert plan[0].spec.kind is EffectKind.FILE_WRITE
        assert plan[1].spec.kind is EffectKind.IRREVERSIBLE
        assert plan[0].spec.effect_id == effect_id_for(run_id, 1)
        assert plan[1].spec.effect_id == effect_id_for(run_id, 2)
        assert plan[0].declared.to_param() == {"path": "a.txt", "action": "created"}

    async def test_one_bad_entry_refuses_the_whole_plan(self, tmp_path: Path) -> None:
        with pytest.raises(DeclaredEffectRefused, match="escapes the workspace jail"):
            plan_declared_effects(
                _entries(
                    {"path": "good.txt", "action": "created"},
                    {"path": "/etc/passwd", "action": "created"},
                ),
                workspace=tmp_path,
                run_id=uuid.uuid4(),
                first_seq=1,
            )

    async def test_the_scratch_premise_refuses_the_whole_plan(self) -> None:
        with pytest.raises(DeclaredEffectRefused, match="no caller-named workspace"):
            plan_declared_effects(
                _entries({"path": "x.txt", "action": "created"}),
                workspace=None,
                run_id=uuid.uuid4(),
                first_seq=1,
            )


class TestRefusalShape:
    """The refusal names a category and never echoes the declared path."""

    def test_the_message_is_bounded_and_path_free(self) -> None:
        path = "secret-" + "x" * 300 + ".txt"
        refused = DeclaredEffectRefused("path escapes the workspace jail", path=path)
        assert refused.message.startswith("declared effect refused (")
        assert path not in refused.message
        assert refused.declared_path == path  # diagnostics carry it; payloads never do
        assert len(refused.message) < 200  # the journal's reason budget

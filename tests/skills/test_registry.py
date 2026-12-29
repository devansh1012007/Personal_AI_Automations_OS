"""SkillRegistry over the real hot_serving_skill_registry table."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from structlog.testing import capture_logs

from paa.core.errors import StorageError
from paa.core.types import Permission
from paa.skills.contracts import SkillContract, SkillInvocation
from paa.skills.registry import SkillRegistry
from paa.storage.relational.database import Database


def _events(logs: list[dict[str, Any]], event: str) -> list[dict[str, Any]]:
    """The captured structlog entries carrying ``event``."""
    return [entry for entry in logs if entry.get("event") == event]


def _contract(
    name: str = "deploy-pipeline",
    *,
    version: str = "1.0.0",
    provider: str = "native",
    description: str | None = None,
    reliability: float = 1.0,
    permissions: tuple[str, ...] = (),
    risk_profile: float = 0.3,
    invocation: SkillInvocation | None = None,
    input_schema: dict[str, Any] | None = None,
    output_schema: dict[str, Any] | None = None,
    source_uri: str | None = None,
    source_checksum: str | None = None,
    signature: str | None = None,
) -> SkillContract:
    return SkillContract(
        skill_name=name,
        provider=provider,  # type: ignore[arg-type]
        version=version,
        description=description or f"A skill named {name} that does a useful thing well.",
        input_schema=input_schema if input_schema is not None else {"type": "object"},
        output_schema=output_schema if output_schema is not None else {"type": "object"},
        risk_profile=risk_profile,
        required_permissions=permissions,  # type: ignore[arg-type]
        reliability_weight=reliability,
        invocation=invocation or SkillInvocation(kind="native_callable", target=name),
        source_uri=source_uri,
        source_checksum=source_checksum,
        signature=signature,
    )


class TestRegister:
    async def test_register_then_get(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract())
        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert got.skill_name == "deploy-pipeline"
        assert got.version == "1.0.0"

    async def test_register_is_idempotent_on_name_and_version(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract())
        # Push the reliability weight, then re-register the identical contract:
        # idempotent registration must NOT reset learned state.
        await registry.update_reliability("deploy-pipeline", -0.4)
        await registry.register(_contract())
        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert got.reliability_weight == pytest.approx(0.6)
        rows = await db.fetch_all("SELECT id FROM hot_serving_skill_registry")
        assert len(rows) == 1

    async def test_register_new_version_upgrades_in_place(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(version="1.0.0"))
        await registry.register(
            _contract(version="2.0.0", description="A much improved deploy pipeline skill.")
        )
        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert got.version == "2.0.0"
        assert got.description == "A much improved deploy pipeline skill."
        rows = await db.fetch_all("SELECT id FROM hot_serving_skill_registry")
        assert len(rows) == 1  # UNIQUE on skill_name: one row, upgraded

    async def test_register_reactivates_a_deactivated_skill(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract())
        await registry.deactivate("deploy-pipeline")
        assert await registry.get("deploy-pipeline") is None
        await registry.register(_contract())
        assert await registry.get("deploy-pipeline") is not None

    async def test_permissions_round_trip(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(
            _contract(permissions=(Permission.SANDBOX_RUN.value, Permission.NET_EGRESS.value))
        )
        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert set(got.required_permissions) == {Permission.SANDBOX_RUN, Permission.NET_EGRESS}

    async def test_register_same_version_with_changed_content_updates_row(
        self, db: Database
    ) -> None:
        registry = SkillRegistry(db)
        initial = _contract(
            version="0.1.0",
            provider="marketplace",
            description="Initial marketplace skill contract version zero.",
            risk_profile=0.2,
            permissions=(Permission.SANDBOX_RUN.value,),
            invocation=SkillInvocation(kind="native_callable", target="old-target"),
            source_uri="file:///tmp/stage-v1",
            source_checksum="sha256:" + "a" * 64,
            signature="sig-v1",
        )
        await registry.register(initial)
        before = await db.fetch_one(
            "SELECT id, installed_at FROM hot_serving_skill_registry WHERE skill_name = ?",
            ("deploy-pipeline",),
        )
        assert before is not None

        updated = _contract(
            version="0.1.0",
            provider="marketplace",
            description="Restaged marketplace skill contract with new bytes.",
            risk_profile=0.8,
            permissions=(Permission.SANDBOX_RUN.value, Permission.NET_EGRESS.value),
            invocation=SkillInvocation(kind="native_callable", target="new-target"),
            source_uri="file:///tmp/stage-v2",
            source_checksum="sha256:" + "b" * 64,
            signature="sig-v2",
        )
        await registry.register(updated)

        after = await db.fetch_one(
            "SELECT id, installed_at FROM hot_serving_skill_registry WHERE skill_name = ?",
            ("deploy-pipeline",),
        )
        assert after is not None
        assert after["id"] == before["id"]
        assert after["installed_at"] == before["installed_at"]

        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert got.version == "0.1.0"
        assert got.description == updated.description
        assert got.risk_profile == pytest.approx(0.8)
        assert got.required_permissions == (Permission.SANDBOX_RUN, Permission.NET_EGRESS)
        assert got.invocation == updated.invocation
        assert got.source_uri == "file:///tmp/stage-v2"
        assert got.source_checksum == "sha256:" + "b" * 64
        assert got.signature == "sig-v2"

    @pytest.mark.parametrize(
        ("field", "kwargs"),
        [
            ("provider", {"provider": "marketplace"}),
            ("description", {"description": "A completely updated skill description string."}),
            (
                "input_schema",
                {"input_schema": {"type": "object", "properties": {"x": {"type": "integer"}}}},
            ),
            (
                "output_schema",
                {"output_schema": {"type": "object", "properties": {"y": {"type": "string"}}}},
            ),
            ("risk_profile", {"risk_profile": 0.9}),
            ("required_permissions", {"permissions": (Permission.NET_EGRESS.value,)}),
            (
                "invocation",
                {"invocation": SkillInvocation(kind="native_callable", target="renamed-target")},
            ),
            ("source_uri", {"source_uri": "file:///tmp/new-stage"}),
            ("source_checksum", {"source_checksum": "sha256:" + "c" * 64}),
            ("signature", {"signature": "new-signature"}),
        ],
    )
    async def test_register_same_version_detects_each_content_field_change(
        self, db: Database, field: str, kwargs: dict[str, Any]
    ) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(version="1.0.0"))
        await registry.update_reliability("deploy-pipeline", -0.3)

        updated = _contract(version="1.0.0", **kwargs)
        await registry.register(updated)

        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert getattr(got, field) == getattr(updated, field)
        assert got.reliability_weight == pytest.approx(1.0)

    async def test_register_same_version_schema_key_order_is_idempotent(
        self, db: Database
    ) -> None:
        registry = SkillRegistry(db)
        schema_a = {
            "type": "object",
            "properties": {"alpha": {"type": "string"}, "beta": {"type": "integer"}},
        }
        schema_b = {
            "properties": {"beta": {"type": "integer"}, "alpha": {"type": "string"}},
            "type": "object",
        }
        await registry.register(_contract(input_schema=schema_a))
        await registry.update_reliability("deploy-pipeline", -0.6)

        await registry.register(_contract(input_schema=schema_b))
        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert got.reliability_weight == pytest.approx(0.4)

    async def test_register_same_version_heals_corrupt_stored_row(self, db: Database) -> None:
        registry = SkillRegistry(db)
        original = _contract(version="1.0.0")
        await registry.register(original)
        await db.execute(
            "UPDATE hot_serving_skill_registry SET invocation = ? WHERE skill_name = ?",
            ('{"kind": "invalid_kind"}', "deploy-pipeline"),
        )
        assert await registry.get("deploy-pipeline") is None

        await registry.register(original)
        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert got.invocation == original.invocation

    async def test_register_unchanged_same_version_returns_the_stored_contract(
        self, db: Database
    ) -> None:
        """The unchanged path writes nothing, so the object it hands back is the
        row's: the re-registered contract carries the default weight while the
        registry kept its learned one, and a returned weight the registry will
        not serve is a contract that lies about itself."""
        registry = SkillRegistry(db)
        await registry.register(_contract())
        await registry.update_reliability("deploy-pipeline", -0.4)

        returned = await registry.register(_contract())

        assert returned.reliability_weight == pytest.approx(0.6)

    async def test_content_replaced_is_logged_only_after_the_write(self, db: Database) -> None:
        """``content_replaced`` reports a write, not an attempt at one: a rewrite
        the store refuses must leave no event behind, because an operator reading
        it would reconcile the row against a replacement that never happened."""
        registry = SkillRegistry(db)
        await registry.register(_contract())
        restaged = _contract(description="A completely updated skill description string.")

        await db.execute(
            "CREATE TRIGGER refuse_rewrite BEFORE UPDATE OF provider "
            "ON hot_serving_skill_registry "
            "BEGIN SELECT RAISE(ABORT, 'registry rewrite refused'); END"
        )
        with (
            capture_logs() as logs,
            pytest.raises(StorageError, match="registry rewrite refused"),
        ):
            await registry.register(restaged)
        assert _events(logs, "skills.registry.content_replaced") == [], logs
        stored = await registry.get("deploy-pipeline")
        assert stored is not None
        assert stored.description != restaged.description

        await db.execute("DROP TRIGGER refuse_rewrite")
        with capture_logs() as logs:
            await registry.register(restaged)
        assert _events(logs, "skills.registry.content_replaced") != [], logs


class TestGetAndList:
    async def test_get_absent_returns_none(self, db: Database) -> None:
        assert await SkillRegistry(db).get("nope") is None

    async def test_get_hides_inactive_by_default(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract())
        await registry.deactivate("deploy-pipeline")
        assert await registry.get("deploy-pipeline") is None
        assert await registry.get("deploy-pipeline", include_inactive=True) is not None

    async def test_list_active_excludes_deactivated(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(name="alpha-skill"))
        await registry.register(_contract(name="beta-skill"))
        await registry.deactivate("alpha-skill")
        active = await registry.list_active()
        assert [c.skill_name for c in active] == ["beta-skill"]


class TestSearch:
    async def test_empty_intent_returns_nothing(self, db: Database) -> None:
        assert await SkillRegistry(db).search("   ") == []

    async def test_trigram_fallback_ranks_by_similarity(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(
            _contract(name="summarise-email", description="Summarise an email inbox into a digest.")
        )
        await registry.register(
            _contract(name="deploy-service", description="Deploy a service to production safely.")
        )
        results = await registry.search("summarise email")
        assert results
        assert results[0].skill_name == "summarise-email"

    async def test_trigram_fallback_finds_by_description_substring(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(
            _contract(name="widget-tool", description="Rotates a widget through the given angle.")
        )
        results = await registry.search("rotate")
        assert any(c.skill_name == "widget-tool" for c in results)

    async def test_search_excludes_inactive(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(
            _contract(name="summarise-email", description="Summarise an email inbox into a digest.")
        )
        await registry.deactivate("summarise-email")
        assert await registry.search("summarise email") == []

    async def test_semantic_search_uses_vector_store(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(name="alpha-skill"))
        await registry.register(_contract(name="beta-skill"))

        class FakeStore:
            async def search(self, intent: str, *, limit: int) -> list[str]:
                return ["beta-skill", "ghost-skill"]  # ghost is a stale index entry

        results = await registry.search("anything", vector_store=FakeStore())
        # The stale name resolves to nothing and is silently dropped.
        assert [c.skill_name for c in results] == ["beta-skill"]


class TestReliabilityAndDeactivate:
    async def test_deactivate_returns_true_once(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract())
        assert await registry.deactivate("deploy-pipeline") is True
        assert await registry.deactivate("deploy-pipeline") is False

    async def test_update_reliability_clamps_to_unit_interval(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(reliability=0.9))
        assert await registry.update_reliability("deploy-pipeline", 0.5) == pytest.approx(1.0)
        assert await registry.update_reliability("deploy-pipeline", -5.0) == pytest.approx(0.0)

    async def test_update_reliability_persists(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(reliability=0.5))
        await registry.update_reliability("deploy-pipeline", 0.2)
        got = await registry.get("deploy-pipeline")
        assert got is not None
        assert got.reliability_weight == pytest.approx(0.7)

    async def test_update_reliability_absent_skill_does_not_raise(self, db: Database) -> None:
        assert await SkillRegistry(db).update_reliability("ghost", 0.1) == 0.0


class TestLiteralIntentSearch:
    """Discovery searches for the text the caller wrote, not for a pattern.

    Fallback recall is a ``LIKE`` prefilter followed by a trigram re-rank, and
    a ``LIKE`` pattern is the one place where a value silently changes the
    meaning of a query: ``%`` matches any run of characters and ``_`` matches
    any one of them. An intent is text, so an intent carrying one of those
    characters is that text and not a pattern.

    A wrong prefilter is worse here than a noisy answer, because the
    prefilter decides *which rows are ranked at all*. A wildcard always
    matches something, and a match suppresses the full trigram pass — so the
    skills the caller actually asked about, the ones whose names merely
    resemble the intent, were dropped rather than ranked. And a pattern that
    matches nothing at all widens into a scan of every active skill, which is
    the opposite of what a prefilter is for.

    Each test registers a decoy that the old wildcard behaviour swept in, so
    a regression cannot hide behind an assertion that only checks the happy
    path.
    """

    async def test_a_percent_in_an_intent_is_not_a_wildcard(self, db: Database) -> None:
        registry = SkillRegistry(db)
        for name in ("alpha", "beta", "gamma"):
            await registry.register(_contract(name=name))

        results = await registry.search("alpha%")

        # The literal intent matches nothing by substring, so the documented
        # fallback ranks the whole active set — rather than handing back the
        # subset the wildcard used to select.
        assert [c.skill_name for c in results] == ["alpha", "beta", "gamma"]

    async def test_an_underscore_in_an_intent_is_matched_literally(
        self, db: Database
    ) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(name="alpha_beta"))
        await registry.register(_contract(name="alpha-beta"))

        results = await registry.search("alpha_beta")

        # "alpha-beta" is a different skill from "alpha_beta", and the intent
        # named the second one.
        assert [c.skill_name for c in results] == ["alpha_beta"]

    async def test_a_nul_byte_does_not_widen_the_prefilter_to_every_skill(
        self, db: Database
    ) -> None:
        registry = SkillRegistry(db)
        for name in ("alpha", "beta", "gamma"):
            await registry.register(_contract(name=name))

        results = await registry.search("\x00alpha")

        # SQLite reads a LIKE pattern through the C string API, so a NUL
        # *ends* it: the pattern degrades to a bare "%" and matches everything.
        assert [c.skill_name for c in results] == ["alpha"]

    async def test_a_misspelled_intent_is_not_silently_dropped(self, db: Database) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(name="alpha-beta"))
        await registry.register(_contract(name="unrelated-tool"))

        results = await registry.search("alpha_beta")

        names = [c.skill_name for c in results]
        # The intent matches nothing by substring — the caller wrote an
        # underscore where the skill has a hyphen — and the full trigram pass
        # the docstring promises still runs, so the skill that was meant is
        # ranked rather than dropped, and the whole active set is ranked
        # rather than the subset a match would have selected.
        assert "alpha-beta" in names
        assert names == ["alpha-beta", "unrelated-tool"]

    async def test_an_intent_with_nothing_to_search_for_skips_the_prefilter(
        self, db: Database
    ) -> None:
        """An intent that was nothing but NUL bytes has no pattern to build.

        A pattern of ``"%%"`` would match every active skill, and there is
        no LIKE pattern that matches nothing instead, so the prefilter is
        skipped and the documented fallback does the work: the whole active
        set, ranked by trigram similarity.

        The assertion is about the *query*, not the result, and it has to
        be: the wildcard path and the fallback path return the same list, so
        a result-based assertion here would pass either way and would guard
        nothing. What must not happen is the prefilter being issued at all —
        it is the statement that would match everything.
        """
        queries: list[str] = []
        original = db.fetch_all

        async def recording_fetch_all(sql: str, params: Sequence[Any] = ()) -> list[Any]:
            queries.append(sql)
            return await original(sql, params)

        db.fetch_all = recording_fetch_all  # type: ignore[method-assign]

        registry = SkillRegistry(db)
        for name in ("alpha", "beta", "gamma"):
            await registry.register(_contract(name=name))

        results = await registry.search("\x00")

        assert [c.skill_name for c in results] == ["alpha", "beta", "gamma"]
        assert not [sql for sql in queries if "LIKE" in sql], (
            "the prefilter was issued; a match-everything pattern must never "
            "reach the database"
        )

    async def test_a_skill_whose_name_contains_an_underscore_is_retrievable(
        self, db: Database
    ) -> None:
        registry = SkillRegistry(db)
        await registry.register(_contract(name="rotate_widget"))
        await registry.register(_contract(name="rotate-widget"))

        results = await registry.search("rotate_widget")

        # "rotate-widget" is the decoy the old wildcard behaviour swept in:
        # its underscore matched any one character.
        assert [c.skill_name for c in results] == ["rotate_widget"]

    async def test_a_skill_whose_description_contains_a_percent_is_retrievable(
        self, db: Database
    ) -> None:
        registry = SkillRegistry(db)
        await registry.register(
            _contract(name="scale-up", description="Scales the fleet to 100% capacity.")
        )
        await registry.register(
            _contract(name="other-tool", description="Handles 100 requests per second.")
        )

        results = await registry.search("100%")

        # "other-tool" is the decoy: the old pattern matched its "100" too.
        assert [c.skill_name for c in results] == ["scale-up"]

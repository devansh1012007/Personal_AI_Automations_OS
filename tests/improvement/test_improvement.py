"""Self-improvement: optimizer, reflection (with the div-by-zero fix), meta, distillation."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import numpy as np
import pytest

from paa.improvement.distillation import SkillDistiller, generalize_arguments
from paa.improvement.meta import PrototypicalClassifier
from paa.improvement.optimizer import (
    RunMetrics,
    WeightOptimizer,
    optimize_tool_ranking_weights,
    performance_score,
    update_weight,
)
from paa.improvement.reflection import DomainFriction, operational_friction
from paa.storage.relational.database import Database, to_iso, utc_now


class TestPerformanceScore:
    def test_perfect_run_scores_one(self) -> None:
        assert performance_score(succeeded=True, user_corrected=False, latency_seconds=0.0) == 1.0

    def test_worst_run_scores_low(self) -> None:
        s = performance_score(succeeded=False, user_corrected=True, latency_seconds=60.0)
        assert s == 0.0

    def test_correction_lowers_score(self) -> None:
        clean = performance_score(succeeded=True, user_corrected=False, latency_seconds=1.0)
        corrected = performance_score(succeeded=True, user_corrected=True, latency_seconds=1.0)
        assert corrected < clean


class TestWeightUpdate:
    def test_ewma_moves_toward_score(self) -> None:
        # A run scoring 1.0 should raise a 0.5 weight.
        assert update_weight(0.5, 1.0, alpha=0.5) == 0.75

    def test_weight_never_hits_zero(self) -> None:
        w = 0.5
        for _ in range(100):
            w = update_weight(w, 0.0, alpha=0.5)  # relentless failure
        assert w >= 0.01, "a weight of 0 makes a skill permanently unrankable"

    def test_weight_capped_at_one(self) -> None:
        w = 0.9
        for _ in range(100):
            w = update_weight(w, 1.0, alpha=0.5)
        assert w <= 1.0

    def test_corrected_run_yields_lower_weight_than_clean(self) -> None:
        clean = optimize_tool_ranking_weights(
            [RunMetrics("s", succeeded=True, user_corrected=False, latency_seconds=1.0)]
        )
        dirty = optimize_tool_ranking_weights(
            [RunMetrics("s", succeeded=True, user_corrected=True, latency_seconds=1.0)]
        )
        assert dirty["s"] < clean["s"]

    def test_invalid_alpha_rejected(self) -> None:
        with pytest.raises(ValueError, match=r"\[0,1\]"):
            update_weight(0.5, 1.0, alpha=2.0)


class TestWeightOptimizerPersistence:
    async def test_optimize_from_history_persists(self, db: Database) -> None:
        now = to_iso(utc_now())
        for exit_code in (0, 0, 1):
            await db.execute(
                "INSERT INTO hot_serving_execution_runs "
                "(trace_id, correlation_id, agent_role, modality, permission_mode, "
                " started_at, ended_at, exit_code, duration_ms, skill_name) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), str(uuid.uuid4()), "worker", "COMPLEX", "AUTO",
                 now, now, exit_code, 1200, "google_search"),
            )
        weights = await WeightOptimizer(db).optimize_from_history()
        assert "google_search" in weights
        stored = await db.fetch_value(
            "SELECT reliability FROM improvement_skill_weights WHERE skill_name = ?",
            ("google_search",),
        )
        assert stored is not None

    async def test_unfinished_runs_are_never_scored(self, db: Database) -> None:
        """A run still in flight (``ended_at`` NULL, ``exit_code`` NULL) is not
        a failure — ``RunStore.start()`` inserts the row with ``exit_code``
        NULL and only ``finish()`` fills it, so scoring it folds a phantom
        failure (with the maximum latency credit) into the EWMA every pass.
        The window query applies the same ``ended_at IS NOT NULL`` guard
        ``skill_stats`` and ``prune`` already apply."""
        now = to_iso(utc_now())
        # Two finished runs for the skill that must be scored (one success).
        for exit_code in (0, 1):
            await db.execute(
                "INSERT INTO hot_serving_execution_runs "
                "(trace_id, correlation_id, agent_role, modality, permission_mode, "
                " started_at, ended_at, exit_code, duration_ms, skill_name) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), str(uuid.uuid4()), "worker", "COMPLEX", "AUTO",
                 now, now, exit_code, 1200, "finished_skill"),
            )
        # An unfinished run for a skill that has no completed run at all.
        await db.execute(
            "INSERT INTO hot_serving_execution_runs "
            "(trace_id, correlation_id, agent_role, modality, permission_mode, "
            " started_at, exit_code, duration_ms, skill_name) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), str(uuid.uuid4()), "worker", "COMPLEX", "AUTO",
             now, None, None, "unfinished_skill"),
        )
        weights = await WeightOptimizer(db).optimize_from_history()
        assert "unfinished_skill" not in weights
        assert "finished_skill" in weights
        stored = await db.fetch_value(
            "SELECT reliability FROM improvement_skill_weights WHERE skill_name = ?",
            ("unfinished_skill",),
        )
        assert stored is None


class TestOperationalFriction:
    def test_known_value(self) -> None:
        # 2 corrections * 1.5 + 1 rollback * 3.0 = 6.0 over 3 successes = 2.0
        assert operational_friction(2, 1, 3) == 2.0

    def test_zero_successes_does_not_divide_by_zero(self) -> None:
        """The fix (ADR-0016): a domain that only ever failed must score high,
        not crash or vanish."""
        score = operational_friction(4, 2, 0)  # 4*1.5 + 2*3.0 = 12.0 / max(0,1) = 12.0
        assert score == 12.0

    def test_clean_domain_scores_zero(self) -> None:
        assert operational_friction(0, 0, 10) == 0.0

    def test_negative_counts_rejected(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            operational_friction(-1, 0, 1)


class TestReflectionEngine:
    async def test_high_friction_domain_flagged_and_playbook_written(
        self, ledger, tmp_path
    ) -> None:
        from paa.core.types import EventType, new_correlation_id
        from paa.improvement.reflection import ReflectionEngine
        from paa.ledger.events import LedgerEvent

        cid = new_correlation_id()
        await ledger.append(
            LedgerEvent.create(
                cid, EventType.TASK_REQUESTED, payload={"request": {"goal": "deploy the service"}}
            )
        )
        await ledger.append(LedgerEvent.create(cid, EventType.USER_CORRECTION))
        await ledger.append(
            LedgerEvent.create(cid, EventType.STATE_ROLLBACK_TRIGGERED, discriminator="r1")
        )

        engine = ReflectionEngine(ledger, vault_path=tmp_path)
        report = await engine.run_weekly()

        assert report.high_friction_domains
        assert report.rules_written
        playbook = (tmp_path / "playbooks.md").read_text(encoding="utf-8")
        assert "Anti-pattern" in playbook

    async def test_playbook_preserves_human_text(self, ledger, tmp_path) -> None:
        from paa.core.types import EventType, new_correlation_id
        from paa.improvement.reflection import ReflectionEngine
        from paa.ledger.events import LedgerEvent

        (tmp_path / "playbooks.md").write_text(
            "# Playbooks\n\nMy own note: always run pytest.\n", encoding="utf-8"
        )
        cid = new_correlation_id()
        await ledger.append(
            LedgerEvent.create(
                cid, EventType.TASK_REQUESTED, payload={"request": {"goal": "docker deploy"}}
            )
        )
        for i in range(3):
            await ledger.append(
                LedgerEvent.create(cid, EventType.USER_CORRECTION, discriminator=f"c{i}")
            )

        await ReflectionEngine(ledger, vault_path=tmp_path).run_weekly()
        final = (tmp_path / "playbooks.md").read_text(encoding="utf-8")
        assert "always run pytest" in final, "human text was clobbered"


class TestPrototypicalClassifier:
    def _emb(self, seed: float, dim: int = 16) -> np.ndarray:
        rng = np.random.default_rng(int(seed * 1000))
        return rng.standard_normal(dim).astype(np.float32)

    def test_classifies_held_out_exemplar(self) -> None:
        # Two well-separated clusters.
        base_a = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        base_b = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
        clf = PrototypicalClassifier()
        clf.fit(
            [("a", base_a + 0.01), ("a", base_a - 0.01), ("b", base_b + 0.01), ("b", base_b - 0.01)]
        )
        assert clf.classify(base_a + 0.02).label == "a"
        assert clf.classify(base_b - 0.02).label == "b"

    def test_abstains_when_nothing_is_close(self) -> None:
        clf = PrototypicalClassifier(min_confidence=0.9)
        clf.fit([("a", np.array([1.0, 0.0], dtype=np.float32))])
        # Orthogonal query -> low similarity -> unknown, not a wrong guess.
        result = clf.classify(np.array([0.0, 1.0], dtype=np.float32))
        assert result.label == "unknown"

    def test_add_exemplar_shifts_prototype(self) -> None:
        clf = PrototypicalClassifier()
        clf.add_exemplar("a", np.array([1.0, 0.0], dtype=np.float32))
        clf.add_exemplar("a", np.array([0.0, 1.0], dtype=np.float32))
        # Prototype is now the mean direction; a diagonal query classifies as a.
        assert clf.classify(np.array([1.0, 1.0], dtype=np.float32)).label == "a"

    def test_incremental_updates_match_fit_on_identical_data(self) -> None:
        """``add_exemplar`` one at a time is ``fit`` on the same exemplars.

        The prototype update is a running mean, and a running mean computed
        one exemplar at a time is the same mean computed all at once:
        folding the same exemplars in one by one must land on the same
        vector fitting them in one batch does. "Learn from few, keep
        learning" is only honest if the incremental path is the same
        learner, not an approximation that drifts as exemplars arrive.
        """
        rng = np.random.default_rng(7)
        exemplars = [
            ("a", rng.standard_normal(8).astype(np.float32)) for _ in range(5)
        ] + [
            ("b", rng.standard_normal(8).astype(np.float32)) for _ in range(4)
        ]

        batch = PrototypicalClassifier()
        batch.fit(exemplars)

        incremental = PrototypicalClassifier()
        for label, emb in exemplars:
            incremental.add_exemplar(label, emb)

        assert incremental.labels == batch.labels == ["a", "b"]
        for label in ("a", "b"):
            inc = incremental._prototypes[label]
            batched = batch._prototypes[label]
            assert inc.exemplar_count == batched.exemplar_count
            np.testing.assert_allclose(
                inc.vector, batched.vector, rtol=1e-5, atol=1e-6
            )
            # The un-normalised running mean is what the next incremental
            # update continues from — the fit prototype's own mean.
            np.testing.assert_allclose(
                inc.mean, batched.mean, rtol=1e-5, atol=1e-6
            )

    def test_streamed_updates_stay_equal_to_fit_over_long_history(self) -> None:
        """A long interleaved stream is still exactly the batch fit.

        The finding's repro is the adversarial case: orthogonal unit
        vectors ``[u1, u2, u1]``, one folded in at a time, must land on
        the normalised mean of all three — the old update-from-unit-
        vector path missed it by 0.058 per component, the running mean
        matches within 1e-6. The long-stream half proves the same holds
        over a 15-exemplar history in interleaved arrival order with
        early repeats: streamed updates on the identical multiset are
        the batch prototype, per class.
        """
        # The finding's own repro.
        u1 = np.array([1.0, 0.0], dtype=np.float32)
        u2 = np.array([0.0, 1.0], dtype=np.float32)
        repro = [("a", u1), ("a", u2), ("a", u1)]
        batch = PrototypicalClassifier()
        batch.fit(repro)
        streamed = PrototypicalClassifier()
        for label, emb in repro:
            streamed.add_exemplar(label, emb)
        np.testing.assert_allclose(
            streamed._prototypes["a"].vector, batch._prototypes["a"].vector, atol=1e-6
        )

        # A long stream: interleaved arrival order, early repeats.
        rng = np.random.default_rng(11)
        a_pool = [rng.standard_normal(8).astype(np.float32) for _ in range(4)]
        b_pool = [rng.standard_normal(8).astype(np.float32) for _ in range(3)]
        c_pool = [rng.standard_normal(8).astype(np.float32) for _ in range(3)]
        stream: list[tuple[str, np.ndarray]] = [
            ("a", a_pool[0]),
            ("b", b_pool[0]),
            ("a", a_pool[1]),
            ("a", a_pool[0]),  # early repeat
            ("c", c_pool[0]),
            ("b", b_pool[1]),
            ("a", a_pool[2]),
            ("c", c_pool[1]),
            ("b", b_pool[0]),  # early repeat
            ("a", a_pool[3]),
            ("a", a_pool[1]),  # repeat
            ("c", c_pool[2]),
            ("b", b_pool[2]),
            ("a", a_pool[2]),  # repeat
            ("a", a_pool[3]),  # repeat
        ]
        batched = PrototypicalClassifier()
        batched.fit(stream)
        incremental = PrototypicalClassifier()
        for label, emb in stream:
            incremental.add_exemplar(label, emb)
        assert incremental.labels == batched.labels == ["a", "b", "c"]
        counts = {"a": 8, "b": 4, "c": 3}
        for label in ("a", "b", "c"):
            inc = incremental._prototypes[label]
            batched_proto = batched._prototypes[label]
            assert inc.exemplar_count == batched_proto.exemplar_count == counts[label]
            np.testing.assert_allclose(
                inc.vector, batched_proto.vector, rtol=1e-5, atol=1e-6
            )

    def test_empty_classifier_returns_unknown(self) -> None:
        result = PrototypicalClassifier().classify(np.array([1.0], dtype=np.float32))
        assert result.label == "unknown"


class TestReflectionWindow:
    """The analysis window the report attests is the window it tallied."""

    async def _seed(self, ledger, *, domain_request: dict | None = None) -> Any:
        from paa.core.types import EventType, new_correlation_id
        from paa.ledger.events import LedgerEvent

        cid = new_correlation_id()
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.TASK_REQUESTED,
                payload={"request": domain_request or {"goal": "deploy the service"}},
            )
        )
        await ledger.append(LedgerEvent.create(cid, EventType.USER_CORRECTION))
        await ledger.append(
            LedgerEvent.create(cid, EventType.STATE_ROLLBACK_TRIGGERED, discriminator="r1")
        )
        return cid

    async def test_until_bounds_the_tallied_events(self, ledger) -> None:
        """Events recorded after ``until`` are not tallied into a window that
        attests ``window_end=until`` — the report's label bounds the data."""
        from datetime import UTC, datetime

        from paa.improvement.reflection import ReflectionEngine

        first_cid = await self._seed(ledger)
        # A second, later task: inside the window it is tallied; past the
        # window it is not. ``until`` is the midpoint of the gap between the
        # two tasks' events — strictly separating them, whatever the clock.
        later_cid = await self._seed(ledger)
        first_last = max(
            e.recorded_at for e in await ledger.read_correlation(first_cid)
        )
        later_first = min(
            e.recorded_at for e in await ledger.read_correlation(later_cid)
        )
        until = first_last + (later_first - first_last) / 2
        report = await ReflectionEngine(ledger).analyze_window(
            since=datetime(2026, 1, 1, tzinfo=UTC), until=until
        )
        assert report.window_end == until
        deploy = next(d for d in report.domains if d.domain == "deploy")
        # One correction + one rollback in the bounded window (friction 4.5),
        # not two of each (the second task's events sit past ``until``).
        assert (deploy.corrections, deploy.rollbacks) == (1, 1)

    async def test_a_truncated_scan_is_reported(self, ledger, monkeypatch) -> None:
        """A scan that hit its event cap says so instead of reading as complete."""
        import paa.improvement.reflection as reflection

        await self._seed(ledger)
        monkeypatch.setattr(reflection, "_ANALYSIS_EVENT_LIMIT", 2)
        report = await reflection.ReflectionEngine(ledger).analyze_window(
            since=utc_now() - timedelta(days=7)
        )
        assert report.truncated is True

    async def test_an_untruncated_scan_reports_no_truncation(self, ledger) -> None:
        from paa.improvement.reflection import ReflectionEngine

        report = await ReflectionEngine(ledger).analyze_window(
            since=utc_now() - timedelta(days=7)
        )
        assert report.truncated is False

    async def test_a_capped_scan_tallies_the_newest_events(self, ledger, monkeypatch) -> None:
        """A LIMIT cut below the match count must keep the *newest* matches.

        The scan is asked newest-first precisely so the cap evicts the
        window's oldest events: the pass exists to learn from this week's
        friction, and this week's friction is what happened most recently.
        The ascending cut this test guards against kept the stale tail —
        task one's correction — and dropped task two's correction *and*
        rollback (the recent friction) with no signal beyond ``truncated``,
        so the tally itself must prove which slice the cap kept.
        """
        import paa.improvement.reflection as reflection
        from paa.core.types import EventType, new_correlation_id
        from paa.ledger.events import LedgerEvent

        async def task(correction: bool, rollback: bool) -> None:
            cid = new_correlation_id()
            await ledger.append(
                LedgerEvent.create(
                    cid,
                    EventType.TASK_REQUESTED,
                    payload={"request": {"goal": "deploy the service"}},
                )
            )
            if correction:
                await ledger.append(LedgerEvent.create(cid, EventType.USER_CORRECTION))
            if rollback:
                await ledger.append(
                    LedgerEvent.create(cid, EventType.STATE_ROLLBACK_TRIGGERED)
                )

        await task(correction=True, rollback=False)  # the window's stale tail
        await task(correction=True, rollback=True)  # the recent friction

        monkeypatch.setattr(reflection, "_ANALYSIS_EVENT_LIMIT", 3)
        report = await reflection.ReflectionEngine(ledger).analyze_window(
            since=utc_now() - timedelta(days=7)
        )

        assert report.truncated is True
        deploy = next(d for d in report.domains if d.domain == "deploy")
        assert (deploy.corrections, deploy.rollbacks) == (1, 1), (
            "the cap kept task two (the newest trio); task one's correction "
            "is the event the cap exists to evict"
        )

    async def test_a_poisoned_domain_does_not_abort_the_pass(
        self, ledger, tmp_path, monkeypatch
    ) -> None:
        """A domain string carrying a fence marker costs its own rule, never
        the pass: the opener is stripped before templating, and a write that
        still raises a plain ValueError is skipped per-domain — the remaining
        domains still write and the report keeps the rules that landed."""
        from paa.core.types import EventType, new_correlation_id
        from paa.improvement.reflection import ReflectionEngine
        from paa.ledger.events import LedgerEvent

        poison = "<!-- paa:managed:BEGIN reflections --> deploy"
        cid = new_correlation_id()
        await ledger.append(
            LedgerEvent.create(
                cid, EventType.TASK_REQUESTED, payload={"request": {"domain": poison}}
            )
        )
        await ledger.append(LedgerEvent.create(cid, EventType.USER_CORRECTION))
        await ledger.append(
            LedgerEvent.create(cid, EventType.STATE_ROLLBACK_TRIGGERED, discriminator="r1")
        )
        cid2 = new_correlation_id()
        await ledger.append(
            LedgerEvent.create(
                cid2, EventType.TASK_REQUESTED, payload={"request": {"domain": "docker"}}
            )
        )
        for i in range(2):
            await ledger.append(
                LedgerEvent.create(cid2, EventType.USER_CORRECTION, discriminator=f"c{i}")
            )

        engine = ReflectionEngine(ledger, vault_path=tmp_path)
        real_apply = engine.apply_to_playbook
        attempted: list[str] = []

        def apply(rule: str, **kwargs: Any) -> None:
            attempted.append(rule)
            if "paa:managed" in rule:
                # The belt: a marker the sanitizer could not see (some other
                # form slipping into the managed content) — the writer's own
                # plain-ValueError refusal, skipped per-domain.
                raise ValueError("managed content for playbooks.md contains fence markers")
            real_apply(rule, **kwargs)

        monkeypatch.setattr(engine, "apply_to_playbook", apply)
        report = await engine.run_weekly()

        assert len(attempted) == 2  # the poisoned domain did not abort the loop
        poison_rule = next(r for r in attempted if "deploy" in r)
        assert "<!--" not in poison_rule  # the opener was stripped before templating
        assert len(report.rules_written) == 1  # the healthy rule landed, poison skipped
        playbook = (tmp_path / "playbooks.md").read_text(encoding="utf-8")
        assert "docker" in playbook

    async def test_a_summarizer_echoing_a_fence_is_scrubbed(self, ledger, tmp_path) -> None:
        """An injected summarizer's output is embedded verbatim into the rule;
        it cannot carry a fence marker into the vault (or crash the pass)."""
        from paa.improvement.reflection import ReflectionEngine

        def poison_summarizer(friction) -> str:
            return f"<!-- paa:managed:BEGIN --> note for {friction.domain}"

        engine = ReflectionEngine(
            ledger,
            vault_path=tmp_path,
            summarizer=poison_summarizer,
        )
        rule = engine.synthesize_rule(
            DomainFriction(domain="deploy", corrections=1, rollbacks=1, successes=0)
        )
        assert "<!--" not in rule
        engine.apply_to_playbook(rule)  # the fence writer accepts it (no ValueError)
        playbook = (tmp_path / "playbooks.md").read_text(encoding="utf-8")
        assert "note for deploy" in playbook


class TestDistillation:
    def test_generalize_strips_filenames_and_literals(self) -> None:
        g = generalize_arguments({"cmd": ["refactor", "src/auth.py"], "msg": "'hello world'"})
        assert "<FILE>" in g["cmd"][1]
        assert "<STR>" in g["msg"]

    async def test_no_tester_configured_refuses_to_register(self, db: Database) -> None:
        """With no sandbox tester (the constructor default) the verification
        step cannot run — and an unverified recipe is never written: the
        module's own invariant, which the None path used to bypass entirely
        (the recipe landed in the registry active, unsmoke-tested)."""
        d = SkillDistiller(db)
        recipe = d.distil(capability_class="X", tool_sequence=[{"tool": "t"}])
        assert await d.verify_and_register(recipe) is False
        assert await db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_skill_registry WHERE skill_name = ?",
            (recipe.recipe_name,),
        ) == 0

    def test_should_skip_simple_and_toolless(self, db: Database) -> None:
        d = SkillDistiller(db)
        assert d.should_distil(modality="SIMPLE", tool_call_count=5) is False
        assert d.should_distil(modality="COMPLEX", tool_call_count=0) is False
        assert d.should_distil(modality="COMPLEX", tool_call_count=3) is True

    async def test_recipe_registered_only_after_passing_smoke_test(self, db: Database) -> None:
        class PassTester:
            async def smoke_test(self, recipe):
                return True

        class FailTester:
            async def smoke_test(self, recipe):
                return False

        d_ok = SkillDistiller(db, sandbox_tester=PassTester())
        recipe = d_ok.distil(
            capability_class="CODE_REFACTORING",
            tool_sequence=[{"tool": "ast_parse"}, {"tool": "diff_compile"}],
        )
        assert await d_ok.verify_and_register(recipe) is True
        assert await db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_skill_registry WHERE skill_name = ?",
            (recipe.recipe_name,),
        ) == 1

        d_bad = SkillDistiller(db, sandbox_tester=FailTester())
        bad = d_bad.distil(capability_class="X", tool_sequence=[{"tool": "t"}])
        assert await d_bad.verify_and_register(bad) is False
        assert await db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_skill_registry WHERE skill_name = ?",
            (bad.recipe_name,),
        ) == 0

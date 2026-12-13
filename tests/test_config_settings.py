"""Settings surface for the integration-fix flags (PLAN:integration-fix:P14).

Every flag the plan names in §E/§K is declared once, on ``Settings``, as a
pydantic sub-model with the plan default — no hardcoded default elsewhere.
This file pins three things per flag:

* the default equals the plan rollout value (§K / §E);
* the ``PAA_<SUB>__<FIELD>`` environment override round-trips (nested
  delimiter ``__``; the coding specialist is nested one level deeper so
  the pilot and the gated specialists stay symmetric);
* an invalid value fails validation at load time instead of degrading
  silently at use.

It also pins the T13 edge set: ``EDGE_TYPES`` must equal the ADR-0043
table exactly, so adding or removing a graph edge without updating the
ADR fails the build.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from paa.config import (
    AllocatorSettings,
    CodingSettings,
    CostGateSettings,
    ReflectionSettings,
    Settings,
    SpecialistsSettings,
    TierSettings,
    VaultSyncSettings,
    get_settings,
    reset_settings_cache,
)
from paa.core.types import PermissionMode
from paa.storage.graph.base import EDGE_TYPES

# The ADR-0043 table: RFC §7.3's eleven plus MUTATES (RFC §1.3) = 12.
# Must stay byte-identical to docs/adr/0043-graph-edge-count-reconciliation.md
# and to src/paa/storage/graph/base.py EDGE_TYPES.
EXPECTED_EDGE_TYPES = frozenset(
    {
        "DEPENDS_ON",
        "PART_OF",
        "DERIVED_FROM",
        "INVOLVES",
        "BLOCKS",
        "CAUSES",
        "SUPPORTS",
        "CONTRADICTS",
        "REFERS_TO",
        "TRIGGERED_BY",
        "SIMILAR_TO",
        "MUTATES",
    }
)


class TestP014Defaults:
    """Each default equals the plan's §E/§K rollout value."""

    def test_allocator_defaults(self, paa_home: Path) -> None:
        s = Settings()
        assert s.allocator.enabled is False
        assert s.allocator.max_results == 5

    def test_tier_defaults(self, paa_home: Path) -> None:
        assert Settings().tier.dry_run is True

    def test_cost_gate_defaults(self, paa_home: Path) -> None:
        s = Settings()
        assert s.cost_gate.enabled is False
        assert s.cost_gate.threshold == 1.0

    def test_vault_sync_defaults(self, paa_home: Path) -> None:
        assert Settings().vault_sync.enabled is False

    def test_specialists_coding_defaults_nested(self, paa_home: Path) -> None:
        s = Settings()
        assert isinstance(s.specialists, SpecialistsSettings)
        assert isinstance(s.specialists.coding, CodingSettings)
        assert s.specialists.coding.enabled is False

    def test_reflection_defaults(self, paa_home: Path) -> None:
        # Plan P13 names the flag but no default; the conservative opt-in
        # value (False) is the documented choice (ADR/ReflectionSettings).
        assert Settings().reflection.enabled is False

    def test_drain_default(self, paa_home: Path) -> None:
        # Plan P07 names the Setting but no default; 100 is the current
        # drain batch size (ADR-0036), so unset == today's throughput.
        assert Settings().memory.drain_max_per_second == 100

    def test_submodel_types(self, paa_home: Path) -> None:
        s = Settings()
        assert isinstance(s.allocator, AllocatorSettings)
        assert isinstance(s.tier, TierSettings)
        assert isinstance(s.cost_gate, CostGateSettings)
        assert isinstance(s.vault_sync, VaultSyncSettings)
        assert isinstance(s.reflection, ReflectionSettings)

    def test_new_names_in_all(self) -> None:
        import paa.config as config

        for name in (
            "AllocatorSettings",
            "CodingSettings",
            "CostGateSettings",
            "ReflectionSettings",
            "SpecialistsSettings",
            "TierSettings",
            "VaultSyncSettings",
        ):
            assert name in config.__all__


class TestP014EnvOverrides:
    """``PAA_<SUB>__<FIELD>`` round-trips for every new flag."""

    @pytest.mark.parametrize(
        ("env_name", "raw_value", "expected"),
        [
            # Each raw value is the opposite of the flag's default, so a
            # pass proves the override was read (a default that already
            # matched would pass without reading anything).
            ("PAA_ALLOCATOR__ENABLED", "true", True),
            ("PAA_TIER__DRY_RUN", "false", False),
            ("PAA_COST_GATE__ENABLED", "true", True),
            ("PAA_VAULT_SYNC__ENABLED", "true", True),
            ("PAA_SPECIALISTS__CODING__ENABLED", "true", True),
            ("PAA_REFLECTION__ENABLED", "true", True),
        ],
    )
    def test_boolean_overrides(
        self,
        paa_home: Path,
        monkeypatch: pytest.MonkeyPatch,
        env_name: str,
        raw_value: str,
        expected: bool,
    ) -> None:
        monkeypatch.setenv(env_name, raw_value)
        reset_settings_cache()
        try:
            s = Settings()
        finally:
            reset_settings_cache()
        actual = {
            "PAA_ALLOCATOR__ENABLED": s.allocator.enabled,
            "PAA_TIER__DRY_RUN": s.tier.dry_run,
            "PAA_COST_GATE__ENABLED": s.cost_gate.enabled,
            "PAA_VAULT_SYNC__ENABLED": s.vault_sync.enabled,
            "PAA_SPECIALISTS__CODING__ENABLED": s.specialists.coding.enabled,
            "PAA_REFLECTION__ENABLED": s.reflection.enabled,
        }[env_name]
        assert actual is expected

    def test_allocator_max_results_override(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_ALLOCATOR__MAX_RESULTS", "3")
        reset_settings_cache()
        try:
            assert Settings().allocator.max_results == 3
        finally:
            reset_settings_cache()

    def test_cost_gate_threshold_override(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_COST_GATE__THRESHOLD", "0.5")
        reset_settings_cache()
        try:
            assert Settings().cost_gate.threshold == 0.5
        finally:
            reset_settings_cache()

    def test_drain_max_per_second_override(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_MEMORY__DRAIN_MAX_PER_SECOND", "20")
        reset_settings_cache()
        try:
            assert Settings().memory.drain_max_per_second == 20
        finally:
            reset_settings_cache()

    def test_get_settings_picks_up_env_after_cache_reset(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # get_settings() is lru_cached: mutation without a reset stays stale.
        assert get_settings().tier.dry_run is True
        monkeypatch.setenv("PAA_TIER__DRY_RUN", "false")
        assert get_settings().tier.dry_run is True
        reset_settings_cache()
        try:
            assert get_settings().tier.dry_run is False
        finally:
            reset_settings_cache()


class TestP014InvalidValues:
    """Hostile values fail validation at load, not silently at use."""

    @pytest.mark.parametrize(
        ("env_name", "bad_value"),
        [
            ("PAA_ALLOCATOR__MAX_RESULTS", "0"),
            ("PAA_ALLOCATOR__MAX_RESULTS", "-1"),
            ("PAA_ALLOCATOR__MAX_RESULTS", "not-a-number"),
            ("PAA_COST_GATE__THRESHOLD", "0"),
            ("PAA_COST_GATE__THRESHOLD", "-0.5"),
            ("PAA_COST_GATE__THRESHOLD", "not-a-number"),
            ("PAA_MEMORY__DRAIN_MAX_PER_SECOND", "0"),
            ("PAA_MEMORY__DRAIN_MAX_PER_SECOND", "-5"),
            ("PAA_ALLOCATOR__ENABLED", "not-a-bool"),
        ],
    )
    def test_invalid_value_raises(
        self,
        paa_home: Path,
        monkeypatch: pytest.MonkeyPatch,
        env_name: str,
        bad_value: str,
    ) -> None:
        monkeypatch.setenv(env_name, bad_value)
        reset_settings_cache()
        try:
            with pytest.raises(ValidationError):
                Settings()
        finally:
            reset_settings_cache()


class TestT13EdgeTypes:
    """T13: EDGE_TYPES equals the ADR-0043 table, exactly."""

    def test_edge_types_equal_adr0043_table(self) -> None:
        assert EDGE_TYPES == EXPECTED_EDGE_TYPES

    def test_edge_types_count_is_twelve(self) -> None:
        # 11 RFC §7.3 + MUTATES (RFC §1.3). The plan's "9 extra edges" is a
        # documented phantom (ADR-0043) — neither 11 nor 12.
        assert len(EDGE_TYPES) == 12

    def test_mutates_is_the_non_rfc73_member(self) -> None:
        assert "MUTATES" in EDGE_TYPES
        assert EXPECTED_EDGE_TYPES - {"MUTATES"} == {
            "DEPENDS_ON",
            "PART_OF",
            "DERIVED_FROM",
            "INVOLVES",
            "BLOCKS",
            "CAUSES",
            "SUPPORTS",
            "CONTRADICTS",
            "REFERS_TO",
            "TRIGGERED_BY",
            "SIMILAR_TO",
        }


class TestPaaHomeNormalisation:
    """``PAA_HOME`` reaches the ``home`` field the way ``_default_home`` reads it.

    The default factory expands ``~`` and resolves the path; pydantic-settings
    handed the env/`.env` string straight to the field instead — no
    expansion, no resolution, and an empty value treated as a value. Two
    consequences, both silent:

    * ``PAA_HOME=~/paa`` written in `.env` (or set by systemd, neither of
      which expands a tilde) re-rooted every storage path onto a literal
      ``~`` directory under the CWD;
    * an empty ``PAA_HOME=`` put the ledger in the CWD itself, and
      ``_propagate_home`` — comparing the raw value against the normalised
      default — then rewrote the *correct* storage defaults onto the raw
      path.

    The contract pinned here: whatever reaches ``home`` is already the path
    it will be used as, and ``KEY=`` means the same as an absent key.
    """

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("~/paa-from-env", None),  # resolved against Path.home() below
            ("", (Path.home() / ".paa").resolve()),
        ],
        ids=["tilde-is-expanded", "empty-means-unset"],
    )
    def test_env_values_are_normalised(
        self,
        monkeypatch: pytest.MonkeyPatch,
        raw: str,
        expected: Path | None,
    ) -> None:
        monkeypatch.setenv("PAA_HOME", raw)
        reset_settings_cache()
        try:
            s = Settings(_env_file=None)
        finally:
            reset_settings_cache()
        want = expected if expected is not None else (Path.home() / "paa-from-env").resolve()
        assert s.home == want
        # The storage defaults must agree with the home the field carries —
        # the propagate step must never re-root them onto anything else.
        assert s.storage.sqlite_path == s.home / "state" / "paa.db"
        assert s.storage.cold_lake_path == s.home / "cold_lake"

    def test_a_relative_env_value_is_resolved(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("PAA_HOME", "relative-home")
        monkeypatch.chdir(tmp_path)
        reset_settings_cache()
        try:
            s = Settings(_env_file=None)
        finally:
            reset_settings_cache()
        assert s.home == (tmp_path / "relative-home").resolve()
        assert s.storage.sqlite_path == s.home / "state" / "paa.db"

    def test_dotenv_home_is_normalised_too(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The `.env` file is the documented source; it must not bypass the rule.

        python-dotenv does no tilde expansion, so this is the exact source
        the bug shipped through: the value arrived raw, and the storage paths
        followed the raw string while ``_default_home()`` — consulted for the
        comparison — saw the expanded one.
        """
        monkeypatch.delenv("PAA_HOME", raising=False)
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".env").write_text("PAA_HOME=~/paa-from-dotenv\n", encoding="utf-8")
        reset_settings_cache()
        try:
            s = Settings()
        finally:
            reset_settings_cache()
        assert s.home == (Path.home() / "paa-from-dotenv").resolve()
        assert s.storage.sqlite_path == s.home / "state" / "paa.db"

    def test_programmatic_tilde_home_is_expanded(self) -> None:
        s = Settings(_env_file=None, home="~/paa-kwarg")
        assert s.home == (Path.home() / "paa-kwarg").resolve()

    def test_an_absolute_env_value_is_kept(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        absolute = str(tmp_path / "paa-abs")
        monkeypatch.setenv("PAA_HOME", absolute)
        reset_settings_cache()
        try:
            s = Settings(_env_file=None)
        finally:
            reset_settings_cache()
        assert s.home == (tmp_path / "paa-abs").resolve()
        assert s.storage.sqlite_path == s.home / "state" / "paa.db"


class TestDeadMemoryKnobs:
    """The maintenance/reinforcement knobs are dead, and they say so.

    ``use_count_reinforcement``, ``decay_sweep_interval_hours`` and
    ``curation_window_start_hour`` are read nowhere: the daemon's maintenance
    loop owns the cadence, and the importance index's δ is fixed at the call
    layer. An operator who set ``PAA_MEMORY__DECAY_SWEEP_INTERVAL_HOURS``
    believed the daemon's interval was configured while nothing read it. The
    honest treatment is the one ``decay_lambda`` already gets — the field
    keeps parsing, an explicit set warns at load, and the warning names where
    the behaviour actually lives.
    """

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("use_count_reinforcement", 0.5),
            ("decay_sweep_interval_hours", 24),
            ("curation_window_start_hour", 5),
        ],
    )
    def test_an_explicit_set_warns_and_is_ignored(
        self, paa_home: Path, field: str, value: float
    ) -> None:
        with pytest.warns(DeprecationWarning, match="deprecated and ignored"):
            Settings(_env_file=None, memory={field: value})

    def test_the_default_deployment_stays_silent(self, paa_home: Path) -> None:
        import warnings as _warnings

        with _warnings.catch_warnings(record=True) as seen:
            _warnings.simplefilter("always")
            Settings(_env_file=None)
        deprecations = [w for w in seen if issubclass(w.category, DeprecationWarning)]
        assert deprecations == [], [str(w.message) for w in deprecations]



class TestPolicyProfileSettings:
    """T-005: the profile field, the conflict validator, the strict vocabulary.

    ``PAA_POLICY__PROFILE`` becomes real (the investigator's UNKNOWN is
    resolved: with the field present, an unknown value fails ``Settings()``
    at load instead of silently no-oping through ``extra="ignore"``), and a
    profile that implies one mode cannot coexist with an operator-set
    different mode — the conflict is refused at load, never
    precedence-resolved, because profile-selected and operator-selected
    modes can be incomparable (READ_ONLY's grants vs LOCKDOWN's air-gap).
    """

    def test_profile_default_is_none(self, paa_home: Path) -> None:
        s = Settings(_env_file=None)
        assert s.policy.profile is None
        # None is *absent*, never the string "none" — a fake vocabulary
        # member is how NPS:252 violations are born.
        assert s.policy.mode is PermissionMode.ASK

    def test_profile_env_round_trips(self, paa_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from paa.ledger.profiles import PolicyProfile

        monkeypatch.setenv("PAA_POLICY__PROFILE", "read_only")
        reset_settings_cache()
        try:
            s = Settings()
            assert s.policy.profile is PolicyProfile.READ_ONLY
        finally:
            reset_settings_cache()

    def test_profile_with_matching_mode_parses(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Setting the profile's own mode is redundant but consistent."""
        from paa.ledger.profiles import PolicyProfile

        monkeypatch.setenv("PAA_POLICY__PROFILE", "read_only")
        monkeypatch.setenv("PAA_POLICY__MODE", "READ_ONLY")
        reset_settings_cache()
        try:
            s = Settings()
            assert s.policy.profile is PolicyProfile.READ_ONLY
            assert s.policy.mode is PermissionMode.READ_ONLY
        finally:
            reset_settings_cache()

    @pytest.mark.parametrize(
        ("profile", "mode"),
        [
            ("read_only", "LOCKDOWN"),
            ("read_only", "SAFE"),
            ("workspace_write", "LOCKDOWN"),
            ("ci_verify_only", "ASK"),
            ("ask_on_sensitive", "READ_ONLY"),
        ],
    )
    def test_policy_profile_conflicting_mode_refused(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch, profile: str, mode: str
    ) -> None:
        """The conflict is a load-time refusal with the D1.4 message."""
        monkeypatch.setenv("PAA_POLICY__PROFILE", profile)
        monkeypatch.setenv("PAA_POLICY__MODE", mode)
        reset_settings_cache()
        try:
            with pytest.raises(ValidationError) as excinfo:
                Settings()
        finally:
            reset_settings_cache()
        message = str(excinfo.value)
        assert "selects permission mode" in message
        assert "conflicts with it" in message
        assert "PAA_POLICY__MODE" in message

    @pytest.mark.parametrize(
        "hostile", ["nonsense", "READ_ONLY", " read_only", "read-only", ""]
    )
    def test_unknown_profile_value_refused_at_settings(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch, hostile: str
    ) -> None:
        """The config door refuses, fail-closed (NPS:252)."""
        monkeypatch.setenv("PAA_POLICY__PROFILE", hostile)
        reset_settings_cache()
        try:
            with pytest.raises(ValidationError):
                Settings()
        finally:
            reset_settings_cache()


class TestPolicyProfileImpliesItsMode:
    """Profile-only configuration binds the mode; explicit conflict refuses.

    The design record's validator sketch refused *any* mode mismatch, but
    ``mode`` has a default (ASK): profile-only configuration would then
    always be refused, making ``PAA_POLICY__PROFILE`` unusable alone (the
    CLI's ``paa profile set`` prints only the profile line). The decidable
    rule — and what this file pins — is ``model_fields_set``: a mode the
    operator actually set must match or the load is refused; the untouched
    default is not a choice, and the profile's mode is assigned.
    """

    @pytest.mark.parametrize(
        ("profile", "expected_mode"),
        [
            ("read_only", PermissionMode.READ_ONLY),
            ("workspace_write", PermissionMode.SAFE),
            ("ask_on_sensitive", PermissionMode.ASK),
            ("ci_verify_only", PermissionMode.LOCKDOWN),
        ],
    )
    def test_profile_only_binds_its_mode(
        self,
        paa_home: Path,
        monkeypatch: pytest.MonkeyPatch,
        profile: str,
        expected_mode: PermissionMode,
    ) -> None:
        monkeypatch.setenv("PAA_POLICY__PROFILE", profile)
        monkeypatch.delenv("PAA_POLICY__MODE", raising=False)
        reset_settings_cache()
        try:
            s = Settings()
            assert s.policy.mode is expected_mode
        finally:
            reset_settings_cache()

    def test_an_explicit_untouched_default_is_not_an_operator_choice(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Programmatic PolicySettings(profile=...) binds the mode too."""
        from paa.ledger.profiles import PolicyProfile

        s = Settings(_env_file=None, policy={"profile": "read_only"})
        assert s.policy.profile is PolicyProfile.READ_ONLY
        assert s.policy.mode is PermissionMode.READ_ONLY

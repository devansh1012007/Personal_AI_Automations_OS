"""The real harness rows — vendor facts verified, not assumed (ADR-0060).

What is pinned here
-------------------
* the registry holds the three real rows beside the three fakes (two
  offline fixtures plus ``fake-recorded``, the suite's T3-capped row whose
  proof is the recorder integration test), and every real row carries its
  verification marker (``verified``/``verified_at``), its version range in
  the evals grammar, its tier cap and non-empty bypass paths;
* each row's argv is exactly the flags its verified facts declare, and its
  env allowlist is names-only, reserved-free, and exactly the declared
  names — CLI-help-documented for claude-code and codex, and for opencode
  the four OS-convention XDG vendor state roots the row deliberately
  forwards;
* ``require_verified=True`` refuses an unverified row with the named
  refusal ``HARNESS_FACTS_UNVERIFIED`` — and the fakes, whose facts are
  repo-owned, pass the same gate;
* the version-range grammar the rows declare is byte-identical to the
  evals adapter's (one grammar, no drift).
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest

from paa.evals.harnesses import parse_version_range
from paa.sandbox.base import RESERVED_CHILD_ENV
from paa.thread import harness as harness_module
from paa.thread.errors import ThreadError
from paa.thread.harness import (
    BindingContext,
    HarnessBinding,
    get_binding,
    known_harnesses,
)

_CONTEXT = BindingContext(
    workspace=Path("/tmp/ws"),
    thread_id="11111111-2222-3333-4444-555555555555",
    segment_id="seg-1",
)

_REAL_ROWS = ("claude-code", "codex", "opencode")
_FAKE_ROWS = ("fake-alpha", "fake-beta", "fake-recorded")


def _stub_argv(context: BindingContext) -> tuple[str, ...]:
    return ("x",)


def _binding(name: str) -> HarnessBinding:
    return get_binding(name)


class TestTheRealRowsExist:
    def test_the_registry_holds_three_real_rows_beside_the_fakes(self) -> None:
        assert set(known_harnesses()) == set(_REAL_ROWS + _FAKE_ROWS)

    def test_the_recorded_row_is_the_one_cap_above_t1(self) -> None:
        # The repo-owned T3 row (INV-07, ADR-0060 §5): its cap is backed by
        # the adapter's recorder integration test
        # (tests/agents/test_command_adapter_recorder.py), which re-proves
        # it every run of the suite — every other shipped row caps at T1.
        recorded = _binding("fake-recorded")
        assert recorded.evidence_tier_cap == "T3"
        assert recorded.verified is True  # repo-owned facts, suite-verified
        assert recorded.verified_at is None  # the verification is continuous
        for name in _REAL_ROWS:
            assert _binding(name).evidence_tier_cap == "T1"
        for name in ("fake-alpha", "fake-beta"):
            assert _binding(name).evidence_tier_cap == "T1"

    def test_a_genuinely_unknown_name_still_refuses_naming_everything(self) -> None:
        with pytest.raises(ThreadError, match="unknown harness") as excinfo:
            get_binding("cursor-agent")
        for name in _REAL_ROWS + _FAKE_ROWS:
            assert name in str(excinfo.value)

    @pytest.mark.parametrize("name", _REAL_ROWS)
    def test_every_real_row_carries_its_verification_marker(self, name: str) -> None:
        binding = _binding(name)
        assert binding.verified is True
        assert binding.verified_at is not None
        assert binding.version_range  # a vendor row pins the version it was verified against
        parse_version_range(binding.version_range)  # the grammar holds (raises otherwise)
        assert binding.evidence_tier_cap == "T1"  # command bindings observe; T2 needs proof
        assert binding.known_bypass_paths  # disclosed, not hidden
        assert binding.host_path_argv is True  # the vendor binary is a host install


class TestArgvMatchesTheVerifiedFacts:
    @pytest.mark.skipif(
        shutil.which("claude") is None,
        reason="needs the installed claude binary the row was verified against",
    )
    def test_claude_code_argv_is_the_verified_one_shot(self) -> None:
        argv = _binding("claude-code").command_for(_CONTEXT)
        assert argv[0] == shutil.which("claude")
        assert "--print" in argv
        assert argv[argv.index("--output-format") + 1] == "json"
        assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
        assert argv[-1]  # the one-shot brief is the trailing prompt

    @pytest.mark.skipif(
        shutil.which("codex") is None,
        reason="needs the installed codex binary the row was verified against",
    )
    def test_codex_argv_is_the_verified_exec(self) -> None:
        argv = _binding("codex").command_for(_CONTEXT)
        assert argv[0] == shutil.which("codex")
        assert argv[1] == "exec"
        assert "--json" in argv
        assert "--skip-git-repo-check" in argv
        assert argv[argv.index("-s") + 1] == "workspace-write"
        assert argv[argv.index("-C") + 1] == str(_CONTEXT.workspace)
        assert argv[-1]  # the one-shot brief is the trailing prompt

    @pytest.mark.skipif(
        shutil.which("opencode") is None,
        reason="needs the installed opencode binary the row was verified against",
    )
    def test_opencode_argv_is_the_verified_run(self) -> None:
        argv = _binding("opencode").command_for(_CONTEXT)
        assert argv[0] == shutil.which("opencode")
        assert argv[1] == "run"
        assert argv[argv.index("--format") + 1] == "json"
        assert argv[-1]  # the one-shot brief is the trailing prompt

    def test_a_row_whose_binary_is_absent_refuses_at_the_boundary(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The loud refusal is testable without the binary: an empty PATH
        makes the resolution fail the way an uninstalled CLI would, and the
        binding refuses instead of building an argv that cannot start."""
        monkeypatch.setenv("PATH", "")
        with pytest.raises(ThreadError, match="not on the operator PATH"):
            _binding("claude-code").command_for(_CONTEXT)


class TestTheBindingCarriesTheTaskBrief:
    """The delegated task rides the trailing prompt slot the rows were
    verified with (a delegated command child runs the task it was actually
    delegated); a thread segment — no task brief — keeps the TASK.md
    one-shot contract, unchanged."""

    def test_a_delegated_task_is_the_trailing_prompt(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(harness_module, "_vendor_bin", lambda name: f"/bin/{name}")
        delegated = BindingContext(
            workspace=Path("/tmp/ws"),
            thread_id="t",
            segment_id="s",
            task_prompt="refactor the parser module",
        )
        for name in _REAL_ROWS:
            argv = _binding(name).command_for(delegated)
            assert argv[-1] == "refactor the parser module"

    def test_a_thread_segment_keeps_the_one_shot_task_md_brief(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(harness_module, "_vendor_bin", lambda name: f"/bin/{name}")
        for name in _REAL_ROWS:
            argv = _binding(name).command_for(_CONTEXT)
            assert argv[-1] == harness_module._ONE_SHOT_PROMPT

    def test_an_oversized_task_brief_refuses_at_the_context(self) -> None:
        # A brief is a work order, not a transcript: bounded at the context,
        # so an oversized payload fails at the boundary instead of riding a
        # vendor argv.
        with pytest.raises(ThreadError, match="task brief"):
            BindingContext(
                workspace=Path("/tmp/ws"),
                thread_id="t",
                segment_id="s",
                task_prompt="x" * 4001,
            )


class TestEnvFacts:
    @pytest.mark.parametrize("name", _REAL_ROWS + _FAKE_ROWS)
    def test_every_row_carries_the_thread_markers(self, name: str) -> None:
        env = _binding(name).env_for(_CONTEXT)
        assert env["PAA_THREAD_ID"] == _CONTEXT.thread_id
        assert env["PAA_THREAD_SEGMENT"] == _CONTEXT.segment_id

    def test_the_allowlists_are_exactly_the_verified_names(self) -> None:
        """Names-only, per row: the one auth var claude's help names; the
        pair codex's login help names; for opencode the four XDG state
        roots — the OS-convention vendor state directories the row
        deliberately allowlists, not names the CLI's help documents —
        whose model credentials still ride its own provider store."""
        assert _binding("claude-code").env_allowlist == ("ANTHROPIC_API_KEY",)
        assert _binding("codex").env_allowlist == ("OPENAI_API_KEY", "CODEX_HOME")
        assert _binding("opencode").env_allowlist == (
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
            "XDG_CACHE_HOME",
        )
        assert _binding("fake-alpha").env_allowlist == ()

    def test_codex_env_forwards_only_declared_host_values(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        codex_home = tmp_path / "codex-profile"
        monkeypatch.setenv("CODEX_HOME", str(codex_home))
        monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
        monkeypatch.setenv("GITHUB_TOKEN", "must-not-cross")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "must-not-cross")

        env = _binding("codex").env_for(_CONTEXT)

        assert env["CODEX_HOME"] == str(codex_home)
        assert env["OPENAI_API_KEY"] == "test-openai-key"
        assert "GITHUB_TOKEN" not in env
        assert "AWS_SECRET_ACCESS_KEY" not in env
        assert "HOME" not in env
        assert "PATH" not in env

    def test_blank_allowlisted_secrets_are_not_forwarded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENAI_API_KEY", "   ")

        env = _binding("codex").env_for(_CONTEXT)

        assert "OPENAI_API_KEY" not in env

    def test_codex_home_defaults_to_the_operator_profile(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
        monkeypatch.delenv("CODEX_HOME", raising=False)

        env = _binding("codex").env_for(_CONTEXT)

        assert env["CODEX_HOME"] == str(tmp_path / ".codex")

    def test_opencode_gets_the_host_xdg_roots_without_ambient_inheritance(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
        config_home = tmp_path / "custom-config"
        data_home = tmp_path / "custom-data"
        monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
        monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
        monkeypatch.delenv("XDG_STATE_HOME", raising=False)
        monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
        monkeypatch.setenv("GITHUB_TOKEN", "must-not-cross")

        env = _binding("opencode").env_for(_CONTEXT)

        assert env["XDG_CONFIG_HOME"] == str(config_home)
        assert env["XDG_DATA_HOME"] == str(data_home)
        assert env["XDG_STATE_HOME"] == str(tmp_path / ".local" / "state")
        assert env["XDG_CACHE_HOME"] == str(tmp_path / ".cache")
        assert "GITHUB_TOKEN" not in env
        assert "HOME" not in env
        assert "PATH" not in env

    def test_relative_vendor_state_roots_refuse_instead_of_resolving_in_workspace(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("CODEX_HOME", "relative/.codex")

        with pytest.raises(ThreadError, match="must be an absolute path"):
            _binding("codex").env_for(_CONTEXT)

    @pytest.mark.parametrize("name", _REAL_ROWS + _FAKE_ROWS)
    def test_allowlist_entries_are_bare_names_outside_the_reserved_set(
        self, name: str
    ) -> None:
        for entry in _binding(name).env_allowlist:
            assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entry), entry
            assert entry not in RESERVED_CHILD_ENV


class TestTheLaunchTimeVerificationGate:
    def test_require_verified_refuses_a_row_with_no_verification_marker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        unverified = HarnessBinding(
            name="assumed-vendor",
            description="a row whose facts are still ASSUMED",
            argv_factory=lambda context: ("assumed-vendor",),
        )
        monkeypatch.setitem(harness_module._REGISTRY, unverified.name, unverified)
        with pytest.raises(ThreadError, match="HARNESS_FACTS_UNVERIFIED") as excinfo:
            get_binding("assumed-vendor", require_verified=True)
        assert excinfo.value.details["verified"] is False
        # The default gate stays open: fetching an unverified row is allowed;
        # the refusal is the caller's explicit choice.
        assert get_binding("assumed-vendor").verified is False

    def test_every_shipped_row_passes_the_gate(self) -> None:
        for name in known_harnesses():
            assert get_binding(name, require_verified=True).name == name

    def test_the_gate_is_also_reachable_on_the_binding_itself(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        unverified = HarnessBinding(
            name="assumed-vendor",
            description="a row whose facts are still ASSUMED",
            argv_factory=lambda context: ("assumed-vendor",),
        )
        monkeypatch.setitem(harness_module._REGISTRY, unverified.name, unverified)
        with pytest.raises(ThreadError, match="HARNESS_FACTS_UNVERIFIED"):
            harness_module.get_binding("assumed-vendor").ensure_facts_verified()


class TestConstructionRefusals:
    def _row(self, **overrides: object) -> HarnessBinding:
        """A minimal valid row, overridden per test."""
        fields: dict[str, object] = {
            "name": "x",
            "description": "a hand-built row",
            "argv_factory": _stub_argv,
        }
        fields.update(overrides)
        return HarnessBinding(**fields)  # type: ignore[arg-type]

    def test_an_unknown_tier_cap_is_refused(self) -> None:
        with pytest.raises(ThreadError, match="evidence tier cap"):
            self._row(evidence_tier_cap="T9")

    def test_a_malformed_version_range_is_refused(self) -> None:
        with pytest.raises(ThreadError, match="comparator"):
            self._row(version_range="=2.1.333")

    def test_a_non_name_env_entry_is_refused(self) -> None:
        with pytest.raises(ThreadError, match="bare"):
            self._row(env_allowlist=("ANTHROPIC_API_KEY=x",))

    def test_a_reserved_env_name_is_refused(self) -> None:
        with pytest.raises(ThreadError, match="reserved child-env"):
            self._row(env_allowlist=("PATH",))

    def test_a_verification_date_without_a_claim_is_refused(self) -> None:
        with pytest.raises(ThreadError, match="without a verification claim"):
            self._row(verified=False, verified_at="2026-12-18")


class TestTheFakesStillWork:
    def test_the_fakes_keep_their_argv_and_markers(self) -> None:
        argv = _binding("fake-alpha").command_for(_CONTEXT)
        assert argv[0] == sys.executable
        assert Path(argv[1]).name == "fake_alpha.py"
        assert _binding("fake-alpha").verified is True  # repo-owned facts, suite-verified
        assert _binding("fake-alpha").verified_at is None  # the verification is continuous
        assert _binding("fake-alpha").version_range == ""  # no vendor version to claim

    def test_the_fakes_pass_the_verification_gate(self) -> None:
        get_binding("fake-alpha", require_verified=True)
        get_binding("fake-beta", require_verified=True)
        get_binding("fake-recorded", require_verified=True)

    def test_the_fakes_declare_no_bypasses_and_no_env_needs(self) -> None:
        """Offline fixtures: no network surface, nothing to forward."""
        for name in _FAKE_ROWS:
            binding = _binding(name)
            assert binding.known_bypass_paths == ()
            assert binding.env_allowlist == ()


class TestTheVersionGrammarDoesNotDrift:
    def test_the_rows_grammar_is_the_evals_adapter_grammar(self) -> None:
        """Two regexes for one grammar would drift; the pin makes the drift
        a test failure instead of a silent divergence."""
        from paa.evals import harnesses as evals_harnesses

        assert (
            harness_module._VERSION_COMPARATOR_RE.pattern
            == evals_harnesses._VERSION_COMPARATOR_RE.pattern
        )

    def test_the_declared_ranges_pin_the_verified_versions(self) -> None:
        assert parse_version_range(_binding("claude-code").version_range) == (
            ("==", 2, 1, 333),
        )
        assert parse_version_range(_binding("codex").version_range) == (
            ("==", 0, 179, 0),
        )
        assert parse_version_range(_binding("opencode").version_range) == (
            ("==", 1, 19, 6),
        )

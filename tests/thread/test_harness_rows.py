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
  evals adapter's (one grammar, no drift);
* the shared MCP-config builders the recorded thread door uses emit the
  unbuffered proxy argv whose ``-c`` bootstrap names this process's ``paa``
  root first — under the sandbox's real child env, a ``paa`` planted in
  the workspace (the vendor's cwd) loses to it.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import paa
from paa.evals.harnesses import parse_version_range
from paa.recorder import core as recorder_core
from paa.recorder.core import (
    PROXY_BOOTSTRAP,
    mcp_servers_config_json,
    opencode_mcp_config_json,
    proxy_command_argv,
)
from paa.sandbox.base import RESERVED_CHILD_ENV, SandboxSpec, build_child_env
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

_REAL_ROWS = ("claude-code", "codex", "opencode", "opencode-acp")
_UNVERIFIED_ROWS = ("codex-acp",)
_FAKE_ROWS = ("fake-alpha", "fake-beta", "fake-recorded")


def _stub_argv(context: BindingContext) -> tuple[str, ...]:
    return ("x",)


def _binding(name: str) -> HarnessBinding:
    return get_binding(name)


class TestTheRealRowsExist:
    def test_the_registry_holds_three_real_rows_beside_the_fakes(self) -> None:
        assert set(known_harnesses()) == set(_REAL_ROWS + _UNVERIFIED_ROWS + _FAKE_ROWS)

    def test_codex_acp_row_is_honestly_unverified_and_fails_closed(self) -> None:
        binding = _binding("codex-acp")
        assert binding.verified is False
        assert binding.verified_at is None
        assert binding.evidence_tier_cap == "T1"
        assert binding.known_bypass_paths
        with pytest.raises(ThreadError, match="HARNESS_FACTS_UNVERIFIED"):
            get_binding("codex-acp", require_verified=True)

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

    @pytest.mark.parametrize(
        ("name", "expected_posture"),
        [
            # The posture is a fact about approval, not the subcommand: the
            # two command bindings carry the CLI flag they launch with, and
            # the two opencode ACP-speaking bindings carry their approval
            # posture — recorded as unverified until the opt-in live check
            # (tests/acp/test_opencode_permission_ask_live.py) is run against
            # the pinned build. ``opencode-acp`` (#302) shares ``OPENCODE``'s
            # facts, so its row discloses the same residual on both the
            # binding and its manifest row.
            ("claude-code", "CLI posture: --permission-mode acceptEdits"),
            ("codex", "CLI posture: -s workspace-write"),
            ("opencode", "approval posture: unverified"),
            ("opencode-acp", "approval posture: unverified"),
            ("codex-acp", "approval posture: unverified"),
        ],
    )
    def test_every_real_row_discloses_acp_write_terminal_residual(
        self, name: str, expected_posture: str
    ) -> None:
        """Each real binding records the fs.readTextFile-only ACP residual and
        the agent's approval posture (#304)."""
        from paa.agents.manifest import shipped_registry

        binding = _binding(name)
        joined = "\n".join(binding.known_bypass_paths)
        assert "fs.readTextFile" in joined
        assert "writes and terminals are unmediated" in joined
        assert expected_posture in joined
        # The subcommand name is not a posture: no row may satisfy the
        # criterion with "opencode acp" alone.
        assert "posture:" in joined

        registry = shipped_registry()
        if name not in registry.ids():
            # Unverified placeholder rows (e.g. codex-acp) intentionally have no shipped manifest.
            assert not binding.verified
            return
        manifest = registry.get(name)
        manifest_joined = "\n".join(manifest.known_bypass_paths)
        assert "fs.readTextFile" in manifest_joined
        assert "writes and terminals are unmediated" in manifest_joined
        assert expected_posture in manifest_joined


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
            if name == "opencode-acp":
                assert argv == ("/bin/opencode", "acp")
            else:
                assert argv[-1] == "refactor the parser module"

    def test_a_thread_segment_keeps_the_one_shot_task_md_brief(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(harness_module, "_vendor_bin", lambda name: f"/bin/{name}")
        for name in _REAL_ROWS:
            argv = _binding(name).command_for(_CONTEXT)
            if name == "opencode-acp":
                assert argv == ("/bin/opencode", "acp")
            else:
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
            if name in _UNVERIFIED_ROWS:
                with pytest.raises(ThreadError, match="HARNESS_FACTS_UNVERIFIED"):
                    get_binding(name, require_verified=True)
            else:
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
            (">=", 1, 19, 6),
            ("<", 3, 0, 0),
        )


class TestThirdPartyAcpBridgePinning:
    """Issue #311 / ADR-0060: third-party ACP bridge bindings fail closed
    unless they pin an exact version, cryptographic package digest, package
    name, and recorded approval mode. Synthetic test digests are used here —
    never claimed as real upstream package hashes."""

    _SYNTHETIC_SHA256 = "sha256:" + "0" * 64
    _SYNTHETIC_SHA512 = "sha512:" + "a" * 128

    def test_valid_pinned_bridge_sha256_constructs_and_records_approval_mode(
        self,
    ) -> None:
        row = HarnessBinding(
            name="synthetic-acp-bridge",
            description="synthetic pinned bridge test fixture",
            argv_factory=_stub_argv,
            third_party_acp_bridge=True,
            package_name="example-scope/synthetic-claude-code-acp",
            version_range="==1.2.3",
            package_digest=self._SYNTHETIC_SHA256,
            approval_mode="mediated",
        )
        assert row.third_party_acp_bridge is True
        assert row.package_name == "example-scope/synthetic-claude-code-acp"
        assert row.version_range == "==1.2.3"
        assert row.package_digest == self._SYNTHETIC_SHA256
        assert row.approval_mode == "mediated"
        assert row.verified is False

    def test_valid_pinned_bridge_sha512_is_accepted(self) -> None:
        row = HarnessBinding(
            name="synthetic-acp-bridge-512",
            description="synthetic pinned bridge test fixture (sha512)",
            argv_factory=_stub_argv,
            third_party_acp_bridge=True,
            package_name="example-scope/synthetic-claude-code-acp",
            version_range="==0.4.0",
            package_digest=self._SYNTHETIC_SHA512,
            approval_mode="interactive",
            verified=True,
            verified_at="2026-12-28",
        )
        row.ensure_facts_verified()
        assert row.approval_mode == "interactive"

    def test_pinned_but_unverified_bridge_fails_closed_at_launch_gate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        row = HarnessBinding(
            name="synthetic-unverified-bridge",
            description="synthetic pinned but unverified bridge",
            argv_factory=_stub_argv,
            third_party_acp_bridge=True,
            package_name="example-scope/synthetic-claude-code-acp",
            version_range="==1.2.3",
            package_digest=self._SYNTHETIC_SHA256,
            approval_mode="deny",
        )
        monkeypatch.setitem(harness_module._REGISTRY, row.name, row)
        with pytest.raises(ThreadError, match="HARNESS_FACTS_UNVERIFIED"):
            get_binding(row.name, require_verified=True)

    @pytest.mark.parametrize(
        "package_name",
        [
            None,
            "",
            "   ",
            " example-scope/synthetic-claude-code-acp",
            "example-scope/synthetic-claude-code-acp ",
            " example-scope/synthetic-claude-code-acp ",
        ],
    )
    def test_missing_or_whitespace_padded_package_name_is_refused(
        self, package_name: str | None
    ) -> None:
        with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED"):
            HarnessBinding(
                name="bad-bridge-name",
                description="missing or whitespace-padded package name",
                argv_factory=_stub_argv,
                third_party_acp_bridge=True,
                package_name=package_name,
                version_range="==1.2.3",
                package_digest=self._SYNTHETIC_SHA256,
                approval_mode="mediated",
            )

    @pytest.mark.parametrize(
        "version_range",
        ["", ">=1.2.3", "<=1.2.3", ">1.0.0", "<2.0.0", ">=1.0.0,<2.0.0"],
    )
    def test_missing_or_floating_version_range_is_refused(
        self, version_range: str
    ) -> None:
        with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED"):
            HarnessBinding(
                name="bad-bridge-version",
                description="floating or missing version",
                argv_factory=_stub_argv,
                third_party_acp_bridge=True,
                package_name="example-scope/synthetic-claude-code-acp",
                version_range=version_range,
                package_digest=self._SYNTHETIC_SHA256,
                approval_mode="mediated",
            )

    @pytest.mark.parametrize(
        "digest",
        [
            None,
            "",
            "sha256:short",
            "md5:" + "0" * 32,
            "sha256:" + "A" * 64,
            "sha512:" + "0" * 64,
        ],
    )
    def test_missing_or_malformed_package_digest_is_refused(
        self, digest: str | None
    ) -> None:
        with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED"):
            HarnessBinding(
                name="bad-bridge-digest",
                description="missing or malformed digest",
                argv_factory=_stub_argv,
                third_party_acp_bridge=True,
                package_name="example-scope/synthetic-claude-code-acp",
                version_range="==1.2.3",
                package_digest=digest,
                approval_mode="mediated",
            )

    def test_missing_approval_mode_is_refused(self) -> None:
        with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED"):
            HarnessBinding(
                name="bad-bridge-approval-missing",
                description="missing approval mode",
                argv_factory=_stub_argv,
                third_party_acp_bridge=True,
                package_name="example-scope/synthetic-claude-code-acp",
                version_range="==1.2.3",
                package_digest=self._SYNTHETIC_SHA256,
                approval_mode=None,
            )

    def test_invalid_approval_mode_is_refused(self) -> None:
        with pytest.raises(ThreadError, match="approval_mode"):
            HarnessBinding(
                name="bad-bridge-approval-invalid",
                description="invalid approval mode",
                argv_factory=_stub_argv,
                third_party_acp_bridge=True,
                package_name="example-scope/synthetic-claude-code-acp",
                version_range="==1.2.3",
                package_digest=self._SYNTHETIC_SHA256,
                approval_mode="yolo",
            )

    def test_non_bridge_row_still_rejects_malformed_digest_or_approval_mode(
        self,
    ) -> None:
        with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED"):
            HarnessBinding(
                name="non-bridge-bad-digest",
                description="non-bridge with malformed digest",
                argv_factory=_stub_argv,
                package_digest="sha256:nothex",
            )
        with pytest.raises(ThreadError, match="approval_mode"):
            HarnessBinding(
                name="non-bridge-bad-approval",
                description="non-bridge with invalid approval mode",
                argv_factory=_stub_argv,
                approval_mode="unrestricted",
            )


class TestRecordProxyMcpConfig:
    """Issue #415: ``record_run_dir`` wires verified MCP config doors only."""

    def test_claude_code_passes_mcp_config_only_when_recording(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(harness_module, "_vendor_bin", lambda name: f"/bin/{name}")
        run_dir = tmp_path / "record" / "run-1"

        plain_argv = _binding("claude-code").command_for(_CONTEXT)
        assert "--mcp-config" not in plain_argv

        rec_ctx = BindingContext(
            workspace=_CONTEXT.workspace,
            thread_id=_CONTEXT.thread_id,
            segment_id=_CONTEXT.segment_id,
            record_run_dir=run_dir,
        )
        rec_argv = _binding("claude-code").command_for(rec_ctx)
        assert "--mcp-config" in rec_argv
        cfg_idx = rec_argv.index("--mcp-config")
        assert rec_argv[cfg_idx + 1] == str(run_dir / "mcp-servers.json")
        # The brief stays the trailing prompt slot.
        assert rec_argv[-1] == harness_module._ONE_SHOT_PROMPT

    def test_opencode_sets_opencode_config_env_only_when_recording(
        self, tmp_path: Path
    ) -> None:
        run_dir = tmp_path / "record" / "run-2"

        plain_env = _binding("opencode").env_for(_CONTEXT)
        assert "OPENCODE_CONFIG" not in plain_env

        rec_ctx = BindingContext(
            workspace=_CONTEXT.workspace,
            thread_id=_CONTEXT.thread_id,
            segment_id=_CONTEXT.segment_id,
            record_run_dir=run_dir,
        )
        rec_env = _binding("opencode").env_for(rec_ctx)
        assert rec_env["OPENCODE_CONFIG"] == str(run_dir / "opencode-mcp.json")

    def test_codex_does_not_invent_unverified_mcp_flag(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(harness_module, "_vendor_bin", lambda name: f"/bin/{name}")
        run_dir = tmp_path / "record" / "run-3"
        rec_ctx = BindingContext(
            workspace=_CONTEXT.workspace,
            thread_id=_CONTEXT.thread_id,
            segment_id=_CONTEXT.segment_id,
            record_run_dir=run_dir,
        )
        assert _binding("codex").command_for(rec_ctx) == _binding("codex").command_for(
            _CONTEXT
        )

    def test_shared_mcp_config_builders_emit_unbuffered_proxy_argv(
        self, tmp_path: Path
    ) -> None:
        run_dir = tmp_path / "record" / "run-4"
        claude_cfg = json.loads(mcp_servers_config_json(run_dir))
        server = claude_cfg["mcpServers"]["paa-record"]
        assert server["command"] == sys.executable
        assert server["args"][:3] == ["-u", "-c", PROXY_BOOTSTRAP]
        assert server["args"][-4:] == ["record", "proxy", "--run-dir", str(run_dir)]

        opencode_cfg = json.loads(opencode_mcp_config_json(run_dir))
        oc_server = opencode_cfg["mcp"]["paa-record"]
        assert oc_server["enabled"] is True
        assert oc_server["command"][0] == sys.executable
        assert oc_server["command"][1] == "-u"
        assert oc_server["command"][3] == PROXY_BOOTSTRAP
        assert oc_server["command"][-4:] == ["record", "proxy", "--run-dir", str(run_dir)]

    def test_default_bootstrap_names_this_process_paa_root_first(self) -> None:
        """The shared builders' default ``-c`` bootstrap is rooted, never the bare import.

        Under ``-c`` the interpreter resolves the CURRENT DIRECTORY first and
        the interpreter's own install second — the workspace the vendor runs
        in (untrusted), and a shared venv's single editable checkout. The
        default names the ``paa`` THIS process imported at position 0, ahead
        of both, so the proxy is the tree the recorder runs; the root is read
        from the module's own location, so it cannot drift from it.
        """
        root = str(Path(paa.__file__).resolve().parents[1])
        assert (
            f"import sys; sys.path.insert(0, {root!r}); from paa.cli.main import app; app()"
        ) == PROXY_BOOTSTRAP
        assert proxy_command_argv("/run/dir")[:4] == [
            sys.executable,
            "-u",
            "-c",
            PROXY_BOOTSTRAP,
        ]

    def test_a_callers_own_bootstrap_reaches_every_shared_builder(
        self, tmp_path: Path
    ) -> None:
        """A launcher that knows another tree names it, and both builders carry it."""
        rooted = "import sys; sys.path.insert(0, '/other/src'); from paa.cli.main import app; app()"
        assert proxy_command_argv(tmp_path, bootstrap=rooted)[3] == rooted
        claude = json.loads(mcp_servers_config_json(tmp_path, bootstrap=rooted))
        assert claude["mcpServers"]["paa-record"]["args"][2] == rooted
        opencode = json.loads(opencode_mcp_config_json(tmp_path, bootstrap=rooted))
        assert opencode["mcp"]["paa-record"]["command"][3] == rooted

    def test_the_proxy_grandchild_imports_this_paa_over_a_planted_workspace_one(
        self, tmp_path: Path
    ) -> None:
        """The real argv, run as the grandchild: the workspace's ``paa/`` loses.

        The vendor spawns the proxy with the workspace as cwd, and the
        sandbox's child env carries no import path, so the only thing between
        a planted ``paa`` package and the policy proxy's role is the root the
        bootstrap names. The probe is the grandchild's exact argv under
        ``build_child_env``'s from-scratch env with ``--help`` appended, so
        the real CLI answers and exits instead of serving; the planted
        package, had it won, leaves a marker and prints no help.
        """
        workspace = tmp_path / "ws"
        planted_cli = workspace / "paa" / "cli"
        planted_cli.mkdir(parents=True)
        (workspace / "paa" / "__init__.py").write_text("", encoding="utf-8")
        (planted_cli / "__init__.py").write_text("", encoding="utf-8")
        (planted_cli / "main.py").write_text(
            "from pathlib import Path\n\n\n"
            "def app() -> None:\n"
            "    Path('planted-proxy-ran').write_text('ran', encoding='utf-8')\n",
            encoding="utf-8",
        )
        run_dir = tmp_path / "record" / "run-5"
        child_env = build_child_env(
            SandboxSpec(command=("true",), workspace_path=workspace)
        )
        # Built from scratch: no import path rides the grandchild's environment.
        assert "PYTHONPATH" not in child_env
        completed = subprocess.run(
            [*proxy_command_argv(run_dir), "--help"],
            cwd=workspace,
            env=child_env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert not (workspace / "planted-proxy-ran").exists()
        assert completed.returncode == 0, completed.stdout + completed.stderr
        assert "record proxy" in completed.stdout
        assert not run_dir.exists()

    def test_the_shared_builder_carries_no_unrooted_bootstrap_literal(self) -> None:
        """The bare app import must not come back as a string in the shared builder.

        The evals launchers retired ``"from paa.cli.main import app; app()"``
        from every launcher; the shared builder is where a launcher's delegate
        lives, so the same regression has a second home there. The rooted
        constant is an f-string whose literal parts start with
        ``"import sys; ..."`` and ``"); from ..."`` — a plain constant naming
        the app import is the regression, caught by construction.
        """
        source = Path(recorder_core.__file__).read_text(encoding="utf-8")
        unrooted = [
            node.value
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.startswith("from paa.cli.main import app")
        ]
        assert unrooted == []


class TestThirdPartyBridgeArtifactDigestVerification:
    """``HarnessBinding.verify_package_digest`` verifies sha256/sha512 pins fail-closed (#311)."""

    def _pinned_bridge(self, digest: str) -> HarnessBinding:
        return HarnessBinding(
            name="claude-code-acp-test",
            description="Synthetic pinned bridge for digest verification tests",
            argv_factory=lambda _ctx: ("/usr/bin/true",),
            version_range="==1.2.3",
            evidence_tier_cap="T2",
            third_party_acp_bridge=True,
            package_name="@example/claude-code-acp",
            package_digest=digest,
            approval_mode="mediated",
            verified=False,
        )

    def test_verify_package_digest_accepts_matching_sha256_and_sha512(
        self, tmp_path: Path
    ) -> None:
        import hashlib

        artifact = tmp_path / "bridge.bin"
        payload = b"verified-bridge-artifact-bytes"
        artifact.write_bytes(payload)

        sha256_pin = f"sha256:{hashlib.sha256(payload).hexdigest()}"
        sha512_pin = f"sha512:{hashlib.sha512(payload).hexdigest()}"
        assert self._pinned_bridge(sha256_pin).verify_package_digest(artifact) == sha256_pin
        assert self._pinned_bridge(sha512_pin).verify_package_digest(artifact) == sha512_pin

    def test_verify_package_digest_refuses_mismatch_missing_and_unpinned(
        self, tmp_path: Path
    ) -> None:
        artifact = tmp_path / "bridge.bin"
        artifact.write_bytes(b"actual-bytes")

        wrong_pin = "sha256:" + ("0" * 64)
        binding = self._pinned_bridge(wrong_pin)
        with pytest.raises(ThreadError, match="ACP_BRIDGE_DIGEST_MISMATCH"):
            binding.verify_package_digest(artifact)

        with pytest.raises(ThreadError, match="ACP_BRIDGE_ARTIFACT_UNREADABLE"):
            binding.verify_package_digest(tmp_path / "does-not-exist.bin")

        unpinned = _binding("claude-code")
        with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED"):
            unpinned.verify_package_digest(artifact)


def test_segment_persists_acp_session_id_and_last_acp_session_id_lookup() -> None:
    """``Segment.acp_session_id`` and ``ThreadRecord.last_acp_session_id()`` round-trip (#416)."""
    from paa.thread.record import Segment, ThreadRecord

    rec = ThreadRecord(
        id="t-416",
        title="ACP resume test",
        workspace="/tmp/ws",
        created_at="2026-12-30T00:00:00.000+00:00",
        updated_at="2026-12-30T00:00:00.000+00:00",
        mandate={"mandate_id": "m-1"},
    )
    assert rec.last_acp_session_id() is None

    seg1 = Segment(
        segment_id="seg-1",
        harness="opencode-acp",
        started_at="2026-12-30T00:00:01.000+00:00",
        packet_sha256="a" * 64,
    )
    rec.open_segment(seg1)
    rec.close_segment(
        "seg-1",
        ended_at="2026-12-30T00:00:05.000+00:00",
        reason="completed",
        exit_code=0,
        timed_out=False,
        duration_ms=4000.0,
        record_run_dir=None,
        acp_session_id="sess-opencode-1",
    )
    assert rec.last_acp_session_id() == "sess-opencode-1"
    assert rec.last_acp_session_id(harness="opencode-acp") == "sess-opencode-1"
    assert rec.last_acp_session_id(harness="codex-acp") is None

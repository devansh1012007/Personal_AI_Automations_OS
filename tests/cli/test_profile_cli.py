"""The ``paa profile`` verb doors (T-005, D1.7).

Three verbs over one vocabulary, on the print-don't-write contract ``paa
mode`` set: ``list`` renders the shipped set (a golden — the four names and
their order are the contract), ``show`` resolves one profile (or the
configured one) to its enforcement facts, and ``set`` prints the env line.
Unknown labels refuse with the exact two-line refusal and exit 1.
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()

#: The exact refusal lines (D1.7 — binding, byte-parallel to the mode verb).
_UNKNOWN_LINES = [
    "unknown profile 'nonsense'",
    "one of: read_only, workspace_write, ask_on_sensitive, ci_verify_only",
]


class TestProfileList:
    def test_profile_list_names_four(self) -> None:
        result = runner.invoke(app, ["profile", "list"])
        assert result.exit_code == 0
        for name in ("read_only", "workspace_write", "ask_on_sensitive", "ci_verify_only"):
            assert name in result.stdout, name
        # The order is the spec's order (NEW_PRODUCT_SPEC.md:245-249).
        assert result.stdout.index("read_only") < result.stdout.index("workspace_write")
        assert result.stdout.index("workspace_write") < result.stdout.index(
            "ask_on_sensitive"
        )
        assert result.stdout.index("ask_on_sensitive") < result.stdout.index(
            "ci_verify_only"
        )

    def test_profile_list_shows_digests(self) -> None:
        result = runner.invoke(app, ["profile", "list"])
        assert result.exit_code == 0
        # A 12-hex digest prefix per row — the content address is visible
        # where the name is, not buried in a show verb.
        import re

        assert len(re.findall(r"[0-9a-f]{12}", result.stdout)) == 4


class TestProfileShow:
    def test_profile_show_resolves_read_only(self) -> None:
        result = runner.invoke(app, ["profile", "show", "read_only"])
        assert result.exit_code == 0
        # The enforcement facts, named (D1.7): implied mode, grants, the
        # recorder mapping, the sandbox posture, version and digest.
        assert "READ_ONLY" in result.stdout
        assert "PERM_SANDBOX_RUN" in result.stdout
        assert "PERM_SECRET_READ" in result.stdout
        assert "plan" in result.stdout
        assert "paa-profile/1" in result.stdout
        assert "allow_network" in result.stdout

    def test_profile_show_ci_verify_only_names_the_refusal(self) -> None:
        result = runner.invoke(app, ["profile", "show", "ci_verify_only"])
        assert result.exit_code == 0
        # D1.9(iv): the show verb is honest — no harness, no execution.
        assert "no harness" in result.stdout
        assert "agent execution refused" in result.stdout

    def test_profile_show_prints_none_when_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from paa.config import reset_settings_cache

        monkeypatch.delenv("PAA_POLICY__PROFILE", raising=False)
        monkeypatch.delenv("PAA_POLICY__MODE", raising=False)
        reset_settings_cache()
        try:
            result = runner.invoke(app, ["profile", "show"])
        finally:
            reset_settings_cache()
        assert result.exit_code == 0
        assert "none (mode-only)" in result.stdout

    def test_profile_show_unknown_exits_1(self) -> None:
        result = runner.invoke(app, ["profile", "show", "nonsense"])
        assert result.exit_code == 1
        for line in _UNKNOWN_LINES:
            assert line in result.stdout, line

    @pytest.mark.parametrize(
        "hostile", ["READ_ONLY", " read_only", "read-only", "../read_only", ""]
    )
    def test_profile_show_refuses_hostile_shapes(self, hostile: str) -> None:
        """No normalization at the CLI door either (NPS:252)."""
        result = runner.invoke(app, ["profile", "show", hostile])
        assert result.exit_code == 1, hostile
        assert "unknown profile" in result.stdout


class TestProfileSet:
    def test_profile_set_prints_env_line(self) -> None:
        result = runner.invoke(app, ["profile", "set", "read_only"])
        assert result.exit_code == 0
        assert "PAA_POLICY__PROFILE=read_only" in result.stdout
        # Print-don't-write: the verb mutates no .env (the mode verb's rule).

    def test_profile_set_unknown_exits_1(self) -> None:
        result = runner.invoke(app, ["profile", "set", "nonsense"])
        assert result.exit_code == 1
        for line in _UNKNOWN_LINES:
            assert line in result.stdout, line


class TestTheDoctorRow:
    @pytest.mark.slow
    def test_doctor_row_shows_profile(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The configured posture is visible beside the permission mode."""
        from paa.config import reset_settings_cache

        monkeypatch.setenv("PAA_POLICY__PROFILE", "read_only")
        monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
        monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "dryrun")
        reset_settings_cache()
        try:
            result = runner.invoke(app, ["doctor"])
        finally:
            reset_settings_cache()
        assert result.exit_code == 0
        assert "policy profile" in result.stdout
        assert "read_only" in result.stdout


class TestTheRecordDoorRefusal:
    def test_record_run_refuses_ci_verify_only(self) -> None:
        """``paa record run --profile ci_verify_only`` refuses (D1.9 iii).

        Mediating a harness wrap is agent execution; the profile's only
        activity is bundle and policy verification (``paa verify``).
        """
        result = runner.invoke(
            app, ["record", "run", "--profile", "ci_verify_only", "--", "true"]
        )
        assert result.exit_code == 1
        assert "profile ci_verify_only refuses agent execution" in result.stdout
        assert "paa verify" in result.stdout

    def test_record_run_refuses_unknown_profile(self) -> None:
        result = runner.invoke(
            app, ["record", "run", "--profile", "nonsense", "--", "true"]
        )
        assert result.exit_code == 1
        assert "unknown profile" in result.stdout

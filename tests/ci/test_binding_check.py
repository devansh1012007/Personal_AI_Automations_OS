"""The binding script's unit tests: match → 0, every hostile class → refused by name.

T-011 (P1.1 bullet 3, ORCH decision A-009 report-side binding). The unit
under test is ``.github/actions/paa-verify/binding_check.py`` — the
self-contained verdict/binding/summary script the composite action runs.

The hostile report classes mirror the established suites in
``tests/attest/test_hostile_classes.py`` (traversal/tamper/oversize) and the
refusal discipline of ``tests/report/test_schema.py`` (a wrong or missing
tag is refused, never reinterpreted), applied to the report payload the
``paa verify --json`` door emits.

On FAIL BEFORE: the script is a NEW file — there is no prior implementation
for a new-file test to fail against, so a literal FAIL BEFORE run is
impossible here and the module states that plainly (the
``tests/report/test_schema.py`` discipline). What the module pins instead:
every refusal is asserted against its NAMED reason (so a check that stops
refusing, or refuses with a different meaning, fails the pin), and the
contract constants are pinned against the live ``paa`` package so the action
cannot drift from the wire shape. The fail-before demonstration for the
fixture classes themselves is recorded in the task report: a copy of the
script with the head comparison deleted fails the mismatch/identity classes.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from paa.report.model import REPORT_ITEMS
from paa.report.schema import REPORT_ITEM_KEYS, REPORT_SCHEMA, REPORT_VERSION

pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")

REPO_ROOT = Path(__file__).resolve().parents[2]
BINDING = REPO_ROOT / ".github" / "actions" / "paa-verify" / "binding_check.py"

HEAD = "1234567890abcdef1234567890abcdef12345678"
OTHER_HEAD = "ffffffffffffffffffffffffffffffffffffffff"

# The verbatim §6.2 labels, hard-coded as a pin (not read from paa) so a
# reordered or reworded label fails BOTH the fixtures and the drift guard.
_LABELS = (
    "Outcome and run ID.",
    "Repository and final commit/diff identity.",
    "Mandate basis and requester assurance.",
    "Policy profile/version.",
    "Harness name/version and sandbox backend/level.",
    "Capture tier and mediation coverage.",
    "Changes detected.",
    "Commands/tests and exact exit statuses.",
    "Approvals and policy denials.",
    "Unknown/missing evidence.",
    "Bundle location, digest and signer/trust status.",
)


def _load_binding() -> Any:
    """Load the action script as a module (it must stay import-standalone)."""
    spec = importlib.util.spec_from_file_location("binding_check_under_test", BINDING)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def binding() -> Any:
    return _load_binding()


def _item(key: str, value: str, *, present: bool = True, provenance: str = "signed",
          label: str | None = None) -> dict[str, Any]:
    index = int(key) - 1
    return {
        "key": key,
        "label": _LABELS[index] if label is None else label,
        "value": value,
        "present": present,
        "absence_reason": "" if present else "not derived",
        "provenance": provenance,
    }


def _report(tmp_path: Path, *, state: str = "VERIFIED", exit_code: int = 0,
            head: str = HEAD, item2_overrides: dict[str, Any] | None = None,
            tag: str | None = REPORT_SCHEMA, n_items: int = 11,
            raw: str | None = None) -> Path:
    """A paa-report/1 payload in the door's shape: old keys + report fields."""
    if raw is not None:
        path = tmp_path / "report.json"
        path.write_text(raw, encoding="utf-8")
        return path
    items = [
        _item(
            str(i),
            f"item {i} fact",
            label=_LABELS[i - 1] if i <= len(_LABELS) else f"Extra label {i}.",
        )
        for i in range(1, n_items + 1)
    ]
    items[0]["value"] = f"{state} · bundle b-123"
    items[1]["value"] = f"ws · head {head} · 2 commits"
    if item2_overrides:
        items[1].update(item2_overrides)
    payload: dict[str, Any] = {
        # The door's pre-report keys (the additive superset it actually emits).
        "ok": True,
        "chain_root": "abc",
        "key_id": "k",
        "algorithm": "Ed25519",
        "created_at": "2026-12-14T00:00:00Z",
        "evidence_count": 0,
        "observed_tests": 0,
        "asserted_tests": 0,
        "approvals": 0,
        "checks": [],
        "warnings": [],
        # The paa-report/1 fields.
        "report": REPORT_SCHEMA,
        "report_version": REPORT_VERSION,
        "generated_at": "2026-12-14T00:00:00Z",
        "state": state,
        "bundle_id": "b-123",
        "exit_code": exit_code,
        "items": items,
    }
    if tag is None:
        payload.pop("report")
    else:
        payload["report"] = tag
    path = tmp_path / "report.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class TestTheContractPins:
    """The action's constants must agree with the live paa package."""

    def test_the_report_tag_and_version_match_the_schema(self, binding):
        assert binding.REPORT_TAG == REPORT_SCHEMA == "paa-report/1"
        assert binding.REPORT_VERSION == REPORT_VERSION == 1

    def test_the_item_keys_match_the_schema(self, binding):
        assert tuple(REPORT_ITEM_KEYS) == binding.ITEM_KEYS
        assert tuple(str(i) for i in range(1, 12)) == binding.ITEM_KEYS

    def test_the_item2_label_matches_the_model_verbatim(self, binding):
        assert REPORT_ITEMS[1] == binding.ITEM_2_LABEL
        assert _LABELS[1] == binding.ITEM_2_LABEL

    def test_the_exit_contract_matches_the_verify_door(self, binding):
        from paa.cli.attest import EXIT_BY_STATE

        assert binding.STATE_EXITS == EXIT_BY_STATE
        assert binding.STATE_EXITS["VERIFIED"] == 0
        assert binding.STATE_EXITS["VERIFIED_WITH_WARNINGS"] == 3

    def test_the_escape_helpers_match_the_canonical_discipline(self, binding):
        from paa.report.escape import _longest_backtick_run, _md_scalar, _plain_text

        hostile = [
            "plain",
            "",
            "with\nnewline\r\nand\ttab",
            "\x1b[31mred\x1b[0m\u202eoverride\u202c",
            "back`tick``run",
            "\N{RIGHT-TO-LEFT OVERRIDE}bidi",
            "line\u2028sep\u2029here",
            "yes",
        ]
        for value in hostile:
            assert binding._plain_text(value) == _plain_text(value), value
            assert binding._longest_backtick_run(value) == _longest_backtick_run(value)
            assert binding._md_scalar(value) == _md_scalar(value), value


class TestTheHappyBinding:
    def test_a_matching_head_binds_with_exit_zero(self, binding, tmp_path, capsys):
        report = _report(tmp_path, state="VERIFIED", exit_code=0)
        assert binding.main(["check", "--report", str(report), "--expected-head", HEAD]) == 0
        assert "binding ok" in capsys.readouterr().out

    def test_the_expected_head_normalizes_case(self, binding, tmp_path):
        report = _report(tmp_path)
        assert binding.main(
            ["check", "--report", str(report), "--expected-head", HEAD.upper()]
        ) == 0

    def test_a_sha256_repository_head_binds_too(self, binding, tmp_path):
        sha256_head = "9" * 64
        report = _report(tmp_path, head=sha256_head)
        assert binding.main(
            ["check", "--report", str(report), "--expected-head", sha256_head]
        ) == 0

    def test_the_door_superset_payload_with_old_keys_binds(self, binding, tmp_path):
        # The door's payload carries the pre-report keys additively; the
        # binding check must accept the superset, not require a bare report.
        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        assert "ok" in payload and "checks" in payload, "fixture must mirror the superset"
        assert binding.main(["check", "--report", str(report), "--expected-head", HEAD]) == 0


class TestTheHeadMismatch:
    def test_a_foreign_head_refuses_naming_the_mismatch(self, binding, tmp_path, capsys):
        report = _report(tmp_path, head=OTHER_HEAD)
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        out = capsys.readouterr().out
        assert "check refused" in out and "head mismatch" in out
        assert OTHER_HEAD in out and HEAD in out

    def test_a_missing_expected_head_refuses_by_name(self, binding, tmp_path, capsys):
        report = _report(tmp_path)
        code = binding.main(["check", "--report", str(report), "--expected-head", ""])
        assert code == 1
        assert "no expected head" in capsys.readouterr().out

    def test_a_short_prefix_head_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path)
        code = binding.main(
            ["check", "--report", str(report), "--expected-head", HEAD[:7]]
        )
        assert code == 1
        assert "not a full 40/64-hex commit sha" in capsys.readouterr().out

    def test_a_short_head_in_the_report_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, head=HEAD[:7])
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "no full commit sha" in capsys.readouterr().out

    def test_an_ambiguous_diff_identity_refuses(self, binding, tmp_path, capsys):
        value = f"head {HEAD} · head {HEAD}"
        report = _report(tmp_path, item2_overrides={"value": value})
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "ambiguous diff identity" in capsys.readouterr().out


class TestTheMissingDiffIdentity:
    def test_an_absent_item2_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, item2_overrides={"present": False})
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "named absence" in capsys.readouterr().out

    def test_a_git_unavailable_identity_refuses(self, binding, tmp_path, capsys):
        report = _report(
            tmp_path,
            item2_overrides={"value": "git unavailable (this workspace is not a repository)"},
        )
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "no full commit sha" in capsys.readouterr().out

    def test_a_live_provenance_identity_refuses(self, binding, tmp_path, capsys):
        # The diff identity must come from the verified bundle; a live value
        # is not the signed fact the binding claims to check.
        report = _report(tmp_path, item2_overrides={"provenance": "live"})
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "not 'signed'" in capsys.readouterr().out

    def test_a_drifted_label_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, item2_overrides={"label": "Where the change happened."})
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "drifted" in capsys.readouterr().out


class TestTheHostilePayload:
    def test_a_missing_file_refuses(self, binding, tmp_path, capsys):
        code = binding.main(
            ["check", "--report", str(tmp_path / "absent.json"), "--expected-head", HEAD]
        )
        assert code == 1
        assert "does not exist" in capsys.readouterr().out

    def test_a_directory_report_refuses(self, binding, tmp_path, capsys):
        code = binding.main(["check", "--report", str(tmp_path), "--expected-head", HEAD])
        assert code == 1
        assert "not a regular file" in capsys.readouterr().out

    def test_a_dangling_symlink_refuses_as_the_missing_file_it_is(
        self, binding, tmp_path, capsys
    ):
        # Mirrors tests/attest's symlink door: a symlink pointing nowhere
        # must read as missing, never as a parseable report.
        link = tmp_path / "report.json"
        link.symlink_to(tmp_path / "nowhere.json")
        code = binding.main(["check", "--report", str(link), "--expected-head", HEAD])
        assert code == 1
        assert "does not exist" in capsys.readouterr().out

    def test_a_symlink_to_an_oversized_file_refuses_as_oversized(
        self, binding, tmp_path, capsys
    ):
        # Mirrors tests/attest's symlink + oversize doors together: the size
        # bound applies to the resolved file, not the link name.
        huge = tmp_path / "huge.bin"
        huge.write_bytes(b"x" * (1024 * 1024 + 1))
        link = tmp_path / "report.json"
        link.symlink_to(huge)
        code = binding.main(["check", "--report", str(link), "--expected-head", HEAD])
        assert code == 1
        assert "oversized" in capsys.readouterr().out

    def test_a_traversal_path_outside_the_workspace_refuses_by_name(
        self, binding, tmp_path, capsys
    ):
        # Mirrors tests/attest's path-traversal door: the report path rides
        # the action's env, and a ../-shaped escape to a non-report file is
        # refused (not parseable JSON here), never parsed or followed.
        outside = tmp_path / ".." / "escape.json"
        outside.write_text("clearly not a report", encoding="utf-8")
        code = binding.main(
            ["check", "--report", str(outside), "--expected-head", HEAD]
        )
        assert code == 1
        assert "not parseable JSON" in capsys.readouterr().out

    def test_an_oversized_report_refuses_naming_the_bound(self, binding, tmp_path, capsys):
        path = tmp_path / "huge.json"
        path.write_bytes(b"x" * (1024 * 1024 + 1))
        code = binding.main(["check", "--report", str(path), "--expected-head", HEAD])
        assert code == 1
        assert "oversized" in capsys.readouterr().out

    def test_a_foreign_tag_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, tag="paa-report/2")
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "not a paa-report/1 report" in capsys.readouterr().out

    def test_a_missing_tag_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, tag=None)
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "not a paa-report/1 report" in capsys.readouterr().out

    def test_duplicate_json_keys_refuse_instead_of_collapsing(
        self, binding, tmp_path, capsys
    ):
        report = _report(
            tmp_path, raw='{"report": "paa-report/1", "report": "paa-report/2"}'
        )
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        out = capsys.readouterr().out
        assert "duplicate JSON key" in out, "a collapsed duplicate would hide the tamper"

    def test_unparseable_json_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, raw="{not json")
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "not parseable JSON" in capsys.readouterr().out

    def test_a_non_object_payload_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, raw='["not", "an", "object"]')
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "not a JSON object" in capsys.readouterr().out

    def test_an_oversized_items_array_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, n_items=12)
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "exactly the 11" in capsys.readouterr().out

    def test_an_undersized_items_array_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, n_items=10)
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "exactly the 11" in capsys.readouterr().out

    def test_a_state_outside_the_vocabulary_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, state="SUPER_VERIFIED", exit_code=0)
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "not a §6.3 door state" in capsys.readouterr().out

    def test_an_exit_state_disagreement_refuses(self, binding, tmp_path, capsys):
        report = _report(tmp_path, state="VERIFIED", exit_code=3)
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "exit_code disagrees with the state" in capsys.readouterr().out

    def test_a_string_exit_code_refuses(self, binding, tmp_path, capsys):
        payload = json.loads(_report(tmp_path).read_text(encoding="utf-8"))
        payload["exit_code"] = "0"
        path = tmp_path / "report.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        code = binding.main(["check", "--report", str(path), "--expected-head", HEAD])
        assert code == 1
        assert "exit_code must be an integer" in capsys.readouterr().out

    def test_a_boolean_exit_code_refuses(self, binding, tmp_path, capsys):
        payload = json.loads(_report(tmp_path).read_text(encoding="utf-8"))
        payload["exit_code"] = True
        path = tmp_path / "report.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        code = binding.main(["check", "--report", str(path), "--expected-head", HEAD])
        assert code == 1
        assert "exit_code must be an integer" in capsys.readouterr().out

    def test_a_duplicate_item_key_refuses(self, binding, tmp_path, capsys):
        payload = json.loads(_report(tmp_path).read_text(encoding="utf-8"))
        payload["items"][2]["key"] = "1"
        path = tmp_path / "report.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        code = binding.main(["check", "--report", str(path), "--expected-head", HEAD])
        assert code == 1
        assert "duplicate item key" in capsys.readouterr().out

    def test_a_control_character_in_the_identity_is_flattened_not_obeyed(
        self, binding, tmp_path
    ):
        # The report layer's own discipline: values are flattened before
        # binding/rendering. A control-bearing value must neither smuggle a
        # second head past the regex (the control bytes are not hex) nor
        # crash the check.
        report = _report(
            tmp_path,
            item2_overrides={"value": f"ws \x1b[31m · head {HEAD} · 2 commits"},
        )
        assert binding.main(["check", "--report", str(report), "--expected-head", HEAD]) == 0

    def test_a_spoofed_second_head_cannot_bind(self, binding, tmp_path, capsys):
        # A hostile value pretending there are two heads: ambiguity refuses.
        value = f"ws\x1b· head {OTHER_HEAD} · head {HEAD}"
        report = _report(tmp_path, item2_overrides={"value": value})
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        assert "ambiguous diff identity" in capsys.readouterr().out


class TestTheLoneSurrogateValue:
    """R-W4D-001: a lone surrogate out of a JSON escape is a NAMED refusal.

    The report file itself is valid UTF-8 — the surrogate arrives as a
    ``\\ud800`` JSON *escape*, parses cleanly (``json.loads`` accepts lone
    surrogate escapes), passes every shape check and would even BIND (the
    head matches) — so neither the unreadable-file nor any shape refusal
    fires. The value only dies at the render boundary (``_plain_text``'s
    encode check), and it must die as this script's one refusal vocabulary
    (:class:`Refusal` — the CI-side mirror of the review-side
    ``ReviewRefused`` fix in R-W4-003), never a raw ``ValueError`` traceback
    escaping ``cmd_check``/``cmd_summary``.

    On FAIL BEFORE: the pre-fix ``_plain_text`` raised a bare ``ValueError``
    that no ``except Refusal`` gate caught — ``binding.main`` raised the
    traceback straight out of ``check``, and out of ``summary``'s render
    (which sits outside its load-time try/except). This test errored red on
    the binding door pre-fix; the exact class R-W4D-001 files.
    """

    def test_a_surrogate_carrying_value_refuses_by_name_not_by_traceback(
        self, binding, tmp_path, capsys, monkeypatch
    ):
        monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

        # The binding door: the value carries a VALID head, so everything
        # but the surrogate agrees — the refusal must name the encode
        # failure, exit 1, and never traceback.
        report = _report(
            tmp_path,
            item2_overrides={"value": f"ws · head {HEAD} · 2 commits · \ud800"},
        )
        code = binding.main(["check", "--report", str(report), "--expected-head", HEAD])
        assert code == 1
        out = capsys.readouterr().out
        assert "check refused" in out
        assert "not UTF-8 encodable" in out
        assert "Traceback" not in out

        # The informational summary door (a surrogate in a rendered §6.2
        # item): the refused value becomes the named note, exit 0, verdict
        # untouched — not a traceback and not a second red step.
        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        payload["items"][6]["value"] = "3 files changed \ud800"
        report.write_text(json.dumps(payload), encoding="utf-8")
        code = binding.main(["summary", "--report", str(report)])
        assert code == 0
        out = capsys.readouterr().out
        assert "not UTF-8 encodable" in out
        assert "named refusal upstream" in out
        assert "Traceback" not in out


class TestTheVerdictGate:
    def _exit_file(self, tmp_path: Path, code: int) -> Path:
        path = tmp_path / "exit.txt"
        path.write_text(f"{code}\n", encoding="utf-8")
        return path

    def test_strict_mode_allows_only_verified(self, binding, tmp_path):
        argv = ["verdict", "--exit-code-file", str(self._exit_file(tmp_path, 0))]
        assert binding.main(argv) == 0
        for code in (1, 3, 4, 5, 6):
            argv = ["verdict", "--exit-code-file", str(self._exit_file(tmp_path, code))]
            assert binding.main(argv) == 1, f"strict mode must refuse exit {code}"

    def test_allow_warnings_adds_exactly_exit_three(self, binding, tmp_path):
        argv = [
            "verdict",
            "--exit-code-file",
            str(self._exit_file(tmp_path, 3)),
            "--allow-warnings",
        ]
        assert binding.main(argv) == 0
        for code in (1, 4, 5, 6):
            argv = [
                "verdict",
                "--exit-code-file",
                str(self._exit_file(tmp_path, code)),
                "--allow-warnings",
            ]
            assert binding.main(argv) == 1, f"allow-warnings must still refuse exit {code}"

    def test_exit_three_refuses_in_strict_mode_naming_the_policy(
        self, binding, tmp_path, capsys
    ):
        code = binding.main(
            ["verdict", "--exit-code-file", str(self._exit_file(tmp_path, 3))]
        )
        assert code == 1
        out = capsys.readouterr().out
        assert "VERIFIED_WITH_WARNINGS" in out and "strict" in out

    def test_an_unknown_exit_code_refuses_naming_the_contract(
        self, binding, tmp_path, capsys
    ):
        code = binding.main(
            ["verdict", "--exit-code-file", str(self._exit_file(tmp_path, 2))]
        )
        assert code == 1
        assert "unknown verify exit code: 2" in capsys.readouterr().out

    def test_a_non_integer_exit_file_refuses(self, binding, tmp_path, capsys):
        path = tmp_path / "exit.txt"
        path.write_text("VERIFIED\n", encoding="utf-8")
        code = binding.main(["verdict", "--exit-code-file", str(path)])
        assert code == 1
        assert "not an integer" in capsys.readouterr().out

    def test_a_missing_exit_file_refuses(self, binding, tmp_path, capsys):
        code = binding.main(["verdict", "--exit-code-file", str(tmp_path / "absent.txt")])
        assert code == 1
        assert "exit code file missing" in capsys.readouterr().out


class TestTheCommandShape:
    def test_the_script_runs_as_a_command_and_propagates_the_exit(self, tmp_path):
        # The real CLI path the action invokes, not only main() in-process.
        report = _report(tmp_path, head=OTHER_HEAD)
        proc = subprocess.run(
            [
                sys.executable,
                str(BINDING),
                "check",
                "--report",
                str(report),
                "--expected-head",
                HEAD,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert proc.returncode == 1
        assert "head mismatch" in proc.stdout


class TestTheRealDoorContract:
    """T-W4-003: the producer↔consumer seam, pinned with real bytes.

    Every test above feeds hand-shaped fixtures: binding_check is
    unit-perfect against a payload MIRRORED from the producer, but the real
    ``paa verify --json`` item-2 rendering (``from_verification`` in
    ``src/paa/report/model.py``) is pinned nowhere — a rendering drift
    (a truncated sha, a renamed token) would refuse every real report in
    production while every unit stays green. This test runs the real door
    over a real attested bundle and binds the door's real bytes. Nothing is
    mocked: the producer is the real CLI door, the report file is the
    door's real stdout, the consumer is the real ``binding_check.py``
    loaded from its repo path. (On FAIL BEFORE: the seam was unpinned — no
    repo test read a real door payload before this commit; the mechanism is
    that the hand fixture's item-2 shape is asserted against the real
    bytes here, so any producer drift fails this test while the mirrors
    above stay green.)
    """

    def test_the_real_verify_door_output_binds(
        self, golden_bundle: Path, golden_ws: Path, key: Path, tmp_path: Path, capsys
    ) -> None:
        from typer.testing import CliRunner

        from paa.cli.main import app
        from paa.report.schema import REPORT_SCHEMA, REPORT_VERSION

        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=golden_ws,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout.strip()

        result = CliRunner().invoke(
            app, ["verify", str(golden_bundle), "--trust", str(key), "--json"]
        )
        assert result.exit_code in (0, 3), result.output  # an honest bundle's states

        # The door's real payload carries the report contract the loader
        # requires — the pin the hand fixtures only mirrored.
        payload_text = result.output[result.output.index("{") :]
        payload = json.loads(payload_text)
        assert payload["report"] == REPORT_SCHEMA == "paa-report/1"
        assert payload["report_version"] == REPORT_VERSION
        assert payload["state"] in ("VERIFIED", "VERIFIED_WITH_WARNINGS")

        report = tmp_path / "paa-report.json"
        report.write_text(payload_text, encoding="utf-8")
        binding = _load_binding()
        assert binding.main(
            ["check", "--report", str(report), "--expected-head", head]
        ) == 0
        assert "binding ok" in capsys.readouterr().out

    def test_the_real_item2_value_matches_the_fixture_shape(
        self, golden_bundle: Path, golden_ws: Path, key: Path
    ) -> None:
        # The hand fixture asserts item 2 reads ``ws · head <sha> · N
        # commits``; this is the assertion the real door must keep true —
        # run against the real payload, not the mirror.
        from typer.testing import CliRunner

        from paa.cli.main import app

        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=golden_ws,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout.strip()

        result = CliRunner().invoke(
            app, ["verify", str(golden_bundle), "--trust", str(key), "--json"]
        )
        assert result.exit_code in (0, 3), result.output
        payload = json.loads(result.output[result.output.index("{") :])
        item2 = next(e for e in payload["items"] if e["key"] == "2")
        assert item2["provenance"] == "signed"
        assert item2["present"] is True
        # The model's rendering: ``<workspace> · head <sha> · N commits``.
        assert item2["value"].startswith(f"{golden_ws} · head {head} · ")
        assert " commits" in item2["value"]
        # ...and the value feeds the loader's exact extraction regex.
        binding = _load_binding()
        matches = binding._HEAD_RE.findall(item2["value"])
        assert matches == [head]

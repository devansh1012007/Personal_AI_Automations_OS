"""The repository policy file (T-013, P1.2): strict loader, named refusals, ceiling.

What this file pins (NEW_PRODUCT_SPEC.md:294-307 verbatim constraints):

* the golden load: the full nine-group example loads into an immutable
  policy, field by field, and digests deterministically;
* every refusal class named by the brief, each refusing *with the offending
  token in the message*: missing vs broken file, unreadable/undecodable,
  invalid TOML, wrong/missing version, unknown key (top-level and nested),
  unsupported capability, type mismatch, traversal-shaped exclusion,
  duplicate/shadowed harness;
* the authority ceiling: every accepted vocabulary is pinned to the runtime
  fact that bounds it (imported here, not re-declared), and a policy
  demanding a capability the runtime lacks is refused — never ignored;
* fail-before evidence: §11 of the task report records the permissive-loader
  run in which the refusal classes below failed.

The golden example is the documented example (ADR-0057 carries it verbatim);
no ``.paa/policy.toml`` is committed at the repository root.
"""

from __future__ import annotations

import os
import textwrap
from dataclasses import replace
from pathlib import Path

import pytest

from paa.core.errors import PaaError
from paa.core.types import Permission
from paa.ledger.repo_policy import (
    CAPTURE_BYTES_CEILING,
    CAPTURE_BYTES_FLOOR,
    MAX_POLICY_FILE_BYTES,
    MAX_TRUST_ROOTS,
    REPO_POLICY_VERSION,
    RUNTIME_EVIDENCE_TIER,
    SUPPORTED_CAPTURE_TIERS,
    SUPPORTED_HARNESS_MODES,
    RepoPolicy,
    RepoPolicyMissing,
    RepoPolicyRefusal,
    RepoPolicyViolation,
    discover_repo_policy,
    enforce_run_boundary,
    exclusion_matcher,
    harness_identity,
    load_repo_policy,
    repo_policy_binding,
    repo_policy_digest,
    repo_policy_payload,
    required_command_argv,
    select_repo_policy,
)

#: The documented example (ADR-0057 §Example, verbatim): all nine P1.2
#: declaration groups (NEW_PRODUCT_SPEC.md:297-305), every value inside a
#: runtime fact. This is a *fixture*, not a committed policy — the repo does
#: not enforce a policy file on itself.
GOLDEN_POLICY_TOML = """\
# .paa/policy.toml — the documented repository policy example (P1.2).
# NOT committed at a repository root: a repo-enforcing policy file changes
# the repository's own runtime semantics (ADR-0057). Copy it, review every
# value, own every line.

policy_version = "paa-repo-policy/1"

[[harness]]
identity = "claude"
versions = ["*"]
mode = "plan"

[[harness]]
identity = "codex"
versions = ["*"]

[capture]
tier = "T1"

[trust]
roots = ["fixture-signer-key-not-a-real-secret"]

[tests]
required = ["pytest tests/ledger -q"]

[exclusions]
paths = ["dist/", "coverage/", "*.pem"]

[approvals]
required = true
permissions = ["PERM_SCHEMA_MIGRATE"]

[budgets]
max_capture_bytes = 8388608

[retention]
export = "manual"
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "policy.toml"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def _golden(tmp_path: Path) -> Path:
    return _write(tmp_path, GOLDEN_POLICY_TOML)


def _group(toml_block: str) -> str:
    """The golden example with one declaration group replaced by ``toml_block``.

    The block's first line is the group header to find (``[capture]``,
    ``[[harness]]``, ...); everything from that header to the next group
    header is replaced, the rest of the golden is kept intact.
    """
    header = toml_block.splitlines()[0].split(" ")[0]
    lines = GOLDEN_POLICY_TOML.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(header))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
    return "\n".join(lines[:start] + toml_block.splitlines() + lines[end:])


#: A minimal-but-complete valid document, section by section — the building
#: block for "drop one group" cases and for tight refusal shapes.
_MINIMAL_SECTIONS: dict[str, str] = {
    "policy_version": 'policy_version = "paa-repo-policy/1"\n',
    "harness": "[[harness]]\nidentity = 'claude'\nversions = ['*']\n",
    "capture": "[capture]\ntier = 'T1'\n",
    "trust": "[trust]\nroots = ['fixture-signer-key']\n",
    "tests": "[tests]\nrequired = ['pytest -q']\n",
    "exclusions": "[exclusions]\npaths = ['dist/']\n",
    "approvals": "[approvals]\nrequired = true\n",
    "budgets": "[budgets]\nmax_capture_bytes = 8388608\n",
    "retention": "[retention]\nexport = 'manual'\n",
}


def _minimal_without(group: str) -> str:
    return "\n".join(text for key, text in _MINIMAL_SECTIONS.items() if key != group)


class TestTheGoldenLoad:
    def test_the_full_example_loads_field_by_field(self, tmp_path: Path) -> None:
        """All nine P1.2 groups load into exactly this immutable object."""
        policy = load_repo_policy(_golden(tmp_path))
        assert policy.policy_version == "paa-repo-policy/1"
        assert [rule.identity for rule in policy.harness] == ["claude", "codex"]
        assert policy.harness[0].versions == ("*",)
        assert policy.harness[0].mode == "plan"
        assert policy.harness[1].mode is None
        assert policy.capture_tier == "T1"
        assert policy.trust_root == "fixture-signer-key-not-a-real-secret"
        assert policy.required_commands == ("pytest tests/ledger -q",)
        assert policy.exclusions == ("dist/", "coverage/", "*.pem")
        assert policy.approvals_required is True
        assert policy.gated_permissions == frozenset({Permission.SCHEMA_MIGRATE})
        assert policy.max_capture_bytes == CAPTURE_BYTES_CEILING
        assert policy.retention_export == "manual"

    def test_the_minimal_document_also_loads(self, tmp_path: Path) -> None:
        policy = load_repo_policy(_write(tmp_path, _minimal_without("")))
        assert policy.capture_tier == "T1"
        assert policy.gated_permissions == frozenset()

    def test_the_policy_object_is_immutable(self, tmp_path: Path) -> None:
        policy = load_repo_policy(_golden(tmp_path))
        with pytest.raises(AttributeError):
            policy.capture_tier = "T2"  # type: ignore[misc]
        with pytest.raises(AttributeError):
            policy.gated_permissions.add(Permission.NET_EGRESS)  # type: ignore[attr-defined]

    def test_the_digest_is_deterministic(self, tmp_path: Path) -> None:
        first = load_repo_policy(_golden(tmp_path))
        second = load_repo_policy(_golden(tmp_path))
        assert repo_policy_digest(first) == repo_policy_digest(second)
        assert repo_policy_payload(first) == repo_policy_payload(second)
        assert set(repo_policy_payload(first)) == {
            "v",
            "policy_version",
            "source",
            "harness",
            "capture_tier",
            "trust_root",
            "required_commands",
            "exclusions",
            "approvals_required",
            "gated_permissions",
            "max_capture_bytes",
            "retention_export",
        }


class TestTheGoldenDigestIsPinned:
    """The digest hex and the exact payload construction are pinned (T-W5-002).

    The payload includes the policy's source *path*, so the golden is pinned
    at a fixed path via ``dataclasses.replace``: the digest is a
    content-and-origin identity, not a pure content address (R-W5-004), and
    any silent change to payload construction — key set, ``v``, ordering,
    the ``sorted()`` on ``gated_permissions`` — breaks this pin on purpose.
    """

    _FIXED_SOURCE = "/paa/fixture/policy.toml"
    _GOLDEN_DIGEST = "eb942fbf3a126ec4d757abc6fcf3f0294d857209ae82c4c40a8f94ac82204c23"

    def test_the_digest_value_is_pinned(self, tmp_path: Path) -> None:
        policy = load_repo_policy(_golden(tmp_path))
        pinned = replace(policy, source=Path(self._FIXED_SOURCE))
        assert repo_policy_digest(pinned) == self._GOLDEN_DIGEST
        assert repo_policy_payload(pinned) == {
            "v": 1,
            "policy_version": "paa-repo-policy/1",
            "source": self._FIXED_SOURCE,
            "harness": [
                {"identity": "claude", "versions": ["*"], "mode": "plan"},
                {"identity": "codex", "versions": ["*"], "mode": None},
            ],
            "capture_tier": "T1",
            "trust_root": "fixture-signer-key-not-a-real-secret",
            "required_commands": ["pytest tests/ledger -q"],
            "exclusions": ["dist/", "coverage/", "*.pem"],
            "approvals_required": True,
            "gated_permissions": ["PERM_SCHEMA_MIGRATE"],
            "max_capture_bytes": 8388608,
            "retention_export": "manual",
        }


class TestMissingVsBroken:
    """'No policy file' and 'broken policy file' are distinct refusals."""

    def test_missing_file_is_a_named_absence(self, tmp_path: Path) -> None:
        path = tmp_path / "absent.toml"
        with pytest.raises(RepoPolicyMissing) as excinfo:
            load_repo_policy(path)
        assert str(path) in str(excinfo.value)
        assert excinfo.value.details["kind"] == "missing"

    def test_a_directory_is_missing_not_broken(self, tmp_path: Path) -> None:
        with pytest.raises(RepoPolicyMissing):
            load_repo_policy(tmp_path)

    def test_broken_file_is_refused_not_missing(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "policy_version = ")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert excinfo.value.details["kind"] == "refused"
        assert "invalid TOML" in excinfo.value.reasons[0]

    def test_both_refusals_are_paa_errors(self, tmp_path: Path) -> None:
        assert issubclass(RepoPolicyMissing, PaaError)
        assert issubclass(RepoPolicyRefusal, PaaError)
        with pytest.raises(PaaError):
            load_repo_policy(tmp_path / "nope.toml")


class TestUnreadableAndUndecodable:
    def test_invalid_utf8_is_refused_as_undecodable(self, tmp_path: Path) -> None:
        path = tmp_path / "policy.toml"
        path.write_bytes(b"policy_version = '\xff\xfe'\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert "invalid TOML" in excinfo.value.reasons[0]

    @pytest.mark.skipif(
        hasattr(os, "geteuid") and os.geteuid() == 0,
        reason="the unreadable-file case needs a non-root runner (root reads anyway)",
    )
    def test_unreadable_file_is_refused(self, tmp_path: Path) -> None:
        path = _golden(tmp_path)
        path.chmod(0o000)
        try:
            with pytest.raises(RepoPolicyRefusal) as excinfo:
                load_repo_policy(path)
            assert "unreadable" in excinfo.value.reasons[0]
        finally:
            path.chmod(0o644)


class TestVersionGating:
    @pytest.mark.parametrize(
        "text",
        [
            "",
            "[capture]\ntier = 'T1'\n",
            "policy_version = 'paa-repo-policy/2'\n",
            "policy_version = 1\n",
            "policy_version = 'PAA-REPO-POLICY/1'\n",
        ],
        ids=["empty", "no-version", "future-version", "int-version", "case-shift"],
    )
    def test_wrong_or_missing_version_refused(self, tmp_path: Path, text: str) -> None:
        path = _write(tmp_path, text)
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("policy_version" in reason for reason in excinfo.value.reasons)
        # A wrong version is refused *with the supported constant named*; a
        # missing one refuses with the key's name — naming a constant to an
        # operator who declared nothing would teach nothing.
        if "policy_version" in text:
            assert any(REPO_POLICY_VERSION in reason for reason in excinfo.value.reasons)


class TestUnknownKeysRefusedByName:
    def test_unknown_top_level_key_is_named(self, tmp_path: Path) -> None:
        path = _write(tmp_path, GOLDEN_POLICY_TOML + "\n[hallucinated]\nkey = 1\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert "unknown top-level key(s): hallucinated" in excinfo.value.reasons

    def test_unicode_unknown_key_is_named_verbatim(self, tmp_path: Path) -> None:
        """No mojibake, no ASCII slicing: the key arrives exactly as declared."""
        path = _write(tmp_path, GOLDEN_POLICY_TOML + '\n["h\u00e4llucinated"]\nkey = 1\n')
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert "unknown top-level key(s): h\u00e4llucinated" in excinfo.value.reasons

    @pytest.mark.parametrize(
        ("toml_block", "needle"),
        [
            ("[budgets]\nmax_capture_bytes = 1\nmax_tokens = 9\n", "max_tokens"),
            ("[capture]\ntier = 'T1'\nmin_tier = 'T0'\n", "min_tier"),
            ("[retention]\nexport = 'manual'\nauto_delete = true\n", "auto_delete"),
            ("[trust]\nroots = ['k']\ncas = ['root']\n", "cas"),
            ("[[harness]]\nidentity = 'x'\nnetwork = true\n", "network"),
            ("[approvals]\nrequired = true\nwaive_after = 1\n", "waive_after"),
            ("[tests]\nrequired = ['x']\noptional = ['y']\n", "optional"),
            ("[exclusions]\npaths = []\nglobs = []\n", "globs"),
        ],
        ids=["budgets", "capture", "retention", "trust", "harness", "approvals", "tests", "excl"],
    )
    def test_unknown_nested_key_is_named(
        self, tmp_path: Path, toml_block: str, needle: str
    ) -> None:
        path = _write(tmp_path, _group(toml_block))
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(needle in reason for reason in excinfo.value.reasons)


class TestTheAuthorityCeiling:
    """'The file cannot grant more authority than the runtime possesses.'

    Every case below demands a capability the runtime lacks; each refusal
    names the demanded capability and the runtime fact that bounds it.
    """

    @pytest.mark.parametrize(
        ("toml_block", "needle"),
        [
            ("[capture]\ntier = 'T2'\n", "tier 'T2'"),
            ("[capture]\ntier = 'T0'\n", "tier 'T0'"),
            ("[capture]\ntier = 'live'\n", "tier 'live'"),
            ("[retention]\nexport = 'auto'\n", "export 'auto'"),
            ("[retention]\nexport = 'sync'\n", "export 'sync'"),
            ("[approvals]\nrequired = false\n", "cannot waive"),
            ("[budgets]\nmax_capture_bytes = 999999999\n", "capture ceiling"),
            ("[budgets]\nmax_capture_bytes = 100\n", "own floor"),
        ],
        ids=[
            "tier-T2",
            "tier-T0",
            "tier-live",
            "export-auto",
            "export-sync",
            "waive-approvals",
            "budget-over",
            "budget-under",
        ],
    )
    def test_demanding_more_than_the_runtime_refuses(
        self, tmp_path: Path, toml_block: str, needle: str
    ) -> None:
        path = _write(tmp_path, _group(toml_block))
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(needle in reason for reason in excinfo.value.reasons)

    def test_bypass_harness_mode_refused(self, tmp_path: Path) -> None:
        """The recorder possesses 'bypass'; PAA's profile layer never grants it.

        A repo policy file demanding it would elevate the harness above the
        profile layer's ceiling — the loader cannot be used to reach it.
        """
        path = _write(
            tmp_path,
            "[[harness]]\nidentity = 'claude'\nmode = 'bypass'\nversions = ['*']\n",
        )
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(
            "bypass" in reason and "profile layer" in reason for reason in excinfo.value.reasons
        )

    def test_pinned_harness_version_refused(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "[[harness]]\nidentity = 'claude'\nversions = ['1.2.3']\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("versions: ['1.2.3']" in reason for reason in excinfo.value.reasons)

    def test_multiple_trust_roots_refused(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "[trust]\nroots = ['key-a', 'key-b']\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(
            "2 roots" in reason and "one signer key" in reason for reason in excinfo.value.reasons
        )

    def test_unknown_permission_token_refused(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path,
            "[approvals]\nrequired = true\npermissions = ['PERM_LAUNCH_MISSILES']\n",
        )
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("PERM_LAUNCH_MISSILES" in reason for reason in excinfo.value.reasons)

    def test_accepted_vocabularies_are_runtime_facts(self) -> None:
        """The ceiling constants are pinned to the owning subsystems' truths.

        Re-declaring the facts here would let them drift; importing them
        makes any upstream change fail this file until the ceiling decision
        is made on purpose.
        """
        from paa.config import SandboxSettings
        from paa.observe.bundle import EVIDENCE_TIER
        from paa.recorder.core import POLICY_MODES

        assert SUPPORTED_CAPTURE_TIERS == (EVIDENCE_TIER,)
        assert EVIDENCE_TIER == "T1"
        assert set(POLICY_MODES) >= SUPPORTED_HARNESS_MODES
        assert "bypass" not in SUPPORTED_HARNESS_MODES
        assert MAX_TRUST_ROOTS == 1
        capture_field = SandboxSettings.model_fields["max_capture_bytes"]
        assert CAPTURE_BYTES_CEILING == capture_field.default == 8 * 1024 * 1024
        assert capture_field.metadata[0].ge == CAPTURE_BYTES_FLOOR  # type: ignore[union-attr]


class TestHarnessVersionsStance:
    """The ``versions`` allow-list stance is pinned (T-W5-004 / R-W5-003).

    Chosen stance: an empty versions list is *refused*, like every other
    empty declaration in this loader — it grants nothing yet declares an
    allow-list. Duplicate entries are refused like duplicate identities.
    A future flip in either direction must be a deliberate decision, not a
    silent side effect of a refactor.
    """

    def test_empty_versions_allow_list_refused(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "[[harness]]\nidentity = 'claude'\nversions = []\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(
            "empty allow-list" in reason and "grants nothing" in reason
            for reason in excinfo.value.reasons
        )

    def test_duplicate_wildcard_versions_refused(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "[[harness]]\nidentity = 'claude'\nversions = ['*', '*']\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(
            "duplicate version" in reason and "'*'" in reason
            for reason in excinfo.value.reasons
        )


class TestHostileFileBounds:
    """Hostile *files* — not just hostile values — refuse by name, never crash.

    The parse boundary converts every tomllib escape path — including the
    raw ``RecursionError`` a pathological nesting depth raises (T-W5-001 /
    R-W5-001) — into the named refusal vocabulary, and the read itself is
    bounded by :data:`MAX_POLICY_FILE_BYTES` before a byte is buffered
    (T-W5-005 / R-W5-007).
    """

    def test_deep_nesting_bomb_refused_not_crashed(self, tmp_path: Path) -> None:
        """100k-deep TOML array: a named refusal, never a raw traceback."""
        path = tmp_path / "policy.toml"
        path.write_text("x = " + "[" * 100_000 + "]" * 100_000, encoding="utf-8")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("too deeply nested" in reason for reason in excinfo.value.reasons)

    def test_oversized_policy_refused_before_parse(self, tmp_path: Path) -> None:
        """A valid-but-oversized policy is refused on size, never parsed."""
        padding = ("# padding line " + "x" * 64 + "\n") * 14_000
        path = _write(tmp_path, padding + GOLDEN_POLICY_TOML)
        assert path.stat().st_size > MAX_POLICY_FILE_BYTES
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        reason = excinfo.value.reasons[0]
        assert "MAX_POLICY_FILE_BYTES" in reason
        assert str(MAX_POLICY_FILE_BYTES) in reason
        assert "invalid TOML" not in reason

    def test_utf8_bom_refused(self, tmp_path: Path) -> None:
        """Pins tomllib's no-BOM stance against a later BOM-stripping patch."""
        path = tmp_path / "policy.toml"
        path.write_bytes(b"\xef\xbb\xbf" + GOLDEN_POLICY_TOML.encode("utf-8"))
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("invalid TOML" in reason for reason in excinfo.value.reasons)

    def test_comment_only_file_refused(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "# nothing\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert "missing required key: policy_version" in excinfo.value.reasons


class TestTypeMismatches:
    @pytest.mark.parametrize(
        ("toml_block", "needle"),
        [
            ("[capture]\ntier = 1\n", "tier must be a string (got int)"),
            ("[trust]\nroots = 'key'\n", "roots must be a list of strings (got str)"),
            ("[tests]\nrequired = 'pytest'\n", "required must be a list of strings (got str)"),
            ("[exclusions]\npaths = [1, 2]\n", "paths must be a list of strings (got list)"),
            ("[approvals]\nrequired = 'yes'\n", "required must be literal true"),
            (
                "[approvals]\nrequired = true\npermissions = 'all'\n",
                "permissions must be a list of strings (got str)",
            ),
            (
                "[budgets]\nmax_capture_bytes = '8MiB'\n",
                "max_capture_bytes must be an integer (got str)",
            ),
            (
                "[budgets]\nmax_capture_bytes = true\n",
                "max_capture_bytes must be an integer (got bool)",
            ),
            (
                "[budgets]\nmax_capture_bytes = 8388608.0\n",
                "max_capture_bytes must be an integer (got float)",
            ),
            (
                "[budgets]\nmax_capture_bytes = 1979-05-27T07:32:00Z\n",
                "max_capture_bytes must be an integer (got datetime)",
            ),
            ("[retention]\nexport = 1\n", "export must be a string (got int)"),
            ("[[harness]]\nidentity = 7\n", "identity must be a non-empty string"),
            ("[[harness]]\nidentity = 'claude'\nmode = 1\n", "mode must be a string (got int)"),
        ],
        ids=[
            "tier-int",
            "roots-str",
            "required-str",
            "paths-ints",
            "required-str-bool",
            "permissions-str",
            "budget-str",
            "budget-bool",
            "budget-float",
            "budget-datetime",
            "export-int",
            "identity-int",
            "mode-int",
        ],
    )
    def test_type_mismatch_refused(self, tmp_path: Path, toml_block: str, needle: str) -> None:
        path = _write(tmp_path, _group(toml_block))
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(needle in reason for reason in excinfo.value.reasons)


class TestTraversalShapes:
    @pytest.mark.parametrize(
        "path_value",
        [
            "../secrets",
            "../../etc/passwd",
            "/etc/passwd",
            "C:\\evil",
            "~/.ssh/id_rsa",
            "dist/../../vault",
            "..\\windows\\system32",
            "a/b/../../../x",
        ],
    )
    def test_traversal_shaped_exclusion_refused(self, tmp_path: Path, path_value: str) -> None:
        path = _write(tmp_path, f"[exclusions]\npaths = ['{path_value}']\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        # The refusal renders the path with repr(), so a backslash arrives
        # doubled — match that rendering, not the raw literal.
        needle = path_value.replace("\\", "\\\\")
        assert any(
            "traversal-shaped" in reason and needle in reason
            for reason in excinfo.value.reasons
        )

    def test_toml_escapes_do_not_smuggle_traversal(self, tmp_path: Path) -> None:
        path = _write(tmp_path, '[exclusions]\npaths = ["..\\\\..\\\\vault"]\n')
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("traversal-shaped" in reason for reason in excinfo.value.reasons)

    def test_blank_and_empty_exclusions_refused(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "[exclusions]\npaths = ['']\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("empty/blank" in reason for reason in excinfo.value.reasons)


class TestDuplicateAndShadowing:
    def test_duplicate_harness_identity_refused(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path,
            "[[harness]]\nidentity = 'claude'\nversions = ['*']\n\n"
            "[[harness]]\nidentity = 'claude'\nversions = ['*']\n",
        )
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any(
            "duplicate [harness] identity: 'claude'" in reason
            for reason in excinfo.value.reasons
        )

    def test_harness_as_single_table_refused(self, tmp_path: Path) -> None:
        path = _write(tmp_path, "[harness]\nidentity = 'claude'\n")
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("array of tables" in reason for reason in excinfo.value.reasons)

    def test_duplicate_toml_table_is_invalid_toml(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path,
            "[budgets]\nmax_capture_bytes = 8388608\n[budgets]\nmax_capture_bytes = 4096\n",
        )
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert any("invalid TOML" in reason for reason in excinfo.value.reasons)


class TestAllNineGroupsRequired:
    @pytest.mark.parametrize(
        "group",
        [
            "harness",
            "capture",
            "trust",
            "tests",
            "exclusions",
            "approvals",
            "budgets",
            "retention",
        ],
    )
    def test_missing_group_refused_by_name(self, tmp_path: Path, group: str) -> None:
        path = _write(tmp_path, _minimal_without(group))
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        assert f"missing required declaration group: [{group}]" in excinfo.value.reasons

    def test_refusals_aggregate_every_problem_in_one_pass(self, tmp_path: Path) -> None:
        """One load names the unknown key AND the bad tier AND the bad budget."""
        path = _write(
            tmp_path,
            "policy_version = 'paa-repo-policy/1'\n"
            "hallucinated = 1\n"
            "[capture]\ntier = 'T9'\n"
            "[budgets]\nmax_capture_bytes = 2\n",
        )
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            load_repo_policy(path)
        reasons = excinfo.value.reasons
        assert len(reasons) >= 9  # unknown key + 6 missing groups + tier + budget
        assert any("hallucinated" in r for r in reasons)
        assert any("tier 'T9'" in r for r in reasons)
        assert any("own floor" in r for r in reasons)


# ---------------------------------------------------------------------------
# The runtime wiring (issue #110): discovery, the run-boundary door, the
# binding block, the exclusion predicate, the required-command split.
# ---------------------------------------------------------------------------


class TestTheRuntimeWiring:
    """The parser becomes an end-to-end repository policy: the helpers the
    run boundary, the recorder and the verifier consume are pinned here —
    every refusal still named, nothing silently ignored."""

    def test_discovery_finds_the_conventional_path(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / ".paa").mkdir()
        (ws / ".paa" / "policy.toml").write_text(GOLDEN_POLICY_TOML, encoding="utf-8")
        policy = discover_repo_policy(ws)
        assert policy is not None
        assert policy.capture_tier == "T1"
        assert policy.source == (ws / ".paa" / "policy.toml").resolve()

    def test_discovery_of_an_absent_policy_is_none_not_an_error(
        self, tmp_path: Path
    ) -> None:
        """The acceptance line: an absent policy (implicitly discovered)
        is a named absence — the run continues unencumbered."""
        ws = tmp_path / "ws"
        ws.mkdir()
        assert discover_repo_policy(ws) is None

    def test_discovery_walks_up_to_a_parent_repository(self, tmp_path: Path) -> None:
        """A workspace inside a governed repository discovers the policy at
        the repository root: a policy declares what a *repository* allows,
        and the workspace an operator points a run at may be nested."""
        repo = tmp_path / "repo"
        ws = repo / "packages" / "ws"
        ws.mkdir(parents=True)
        (repo / ".paa").mkdir()
        (repo / ".paa" / "policy.toml").write_text(GOLDEN_POLICY_TOML, encoding="utf-8")
        policy = discover_repo_policy(ws)
        assert policy is not None
        assert policy.source == (repo / ".paa" / "policy.toml").resolve()

    def test_discovery_does_not_walk_past_the_limit(self, tmp_path: Path) -> None:
        """A ``.paa/`` above the walk-up limit is somebody else's tree: the
        bound exists so discovery can never enforce a foreign declaration.
        The boundary itself is pinned from both sides — a policy exactly at
        the walk's last reach (four ancestors up) is found, one level
        farther is not."""
        from paa.ledger.repo_policy import DISCOVERY_WALKUP_LIMIT

        (tmp_path / ".paa").mkdir()
        (tmp_path / ".paa" / "policy.toml").write_text(GOLDEN_POLICY_TOML, encoding="utf-8")

        def _nested(levels: int) -> Path:
            current = tmp_path
            for _ in range(levels):
                current = current / "nested"
                current.mkdir(exist_ok=True)
            return current

        # The walk checks the workspace and (DISCOVERY_WALKUP_LIMIT - 1)
        # ancestors — five directories in all, so the last level examined
        # is (limit - 1) ancestors up.
        at_reach = _nested(DISCOVERY_WALKUP_LIMIT - 1)
        assert discover_repo_policy(at_reach) is not None
        beyond = _nested(DISCOVERY_WALKUP_LIMIT)
        assert discover_repo_policy(beyond) is None

    def test_a_broken_nearest_declaration_never_skips_to_a_farther_one(
        self, tmp_path: Path
    ) -> None:
        """The nearest declaration is the governing one: a broken file at
        the workspace refuses the run — the walk never falls through to a
        valid ancestor's policy, which would be silent degradation."""
        repo = tmp_path / "repo"
        ws = repo / "ws"
        ws.mkdir(parents=True)
        (repo / ".paa").mkdir()
        (repo / ".paa" / "policy.toml").write_text(GOLDEN_POLICY_TOML, encoding="utf-8")
        (ws / ".paa").mkdir()
        (ws / ".paa" / "policy.toml").write_text("not toml at all", encoding="utf-8")
        with pytest.raises(RepoPolicyRefusal):
            discover_repo_policy(ws)

    def test_discovery_of_a_broken_policy_refuses_fail_closed(
        self, tmp_path: Path
    ) -> None:
        """A governed tree whose declaration is broken never silently
        degrades to ungoverned."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / ".paa").mkdir()
        (ws / ".paa" / "policy.toml").write_text("not toml at all", encoding="utf-8")
        with pytest.raises(RepoPolicyRefusal):
            discover_repo_policy(ws)

    def test_explicit_selection_of_a_missing_file_is_a_refusal(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(RepoPolicyMissing) as excinfo:
            select_repo_policy(tmp_path / "nope.toml")
        assert "no repository policy file" in excinfo.value.message

    def test_explicit_selection_loads_the_named_file(self, tmp_path: Path) -> None:
        path = _write(tmp_path, _minimal_without(""))
        policy = select_repo_policy(path)
        assert policy.capture_tier == "T1"

    def test_the_runtime_tier_mirror_is_the_observe_facts(self) -> None:
        """RUNTIME_EVIDENCE_TIER is pinned to the observe bundle's own
        constant so the mirrored literal cannot drift from the fact."""
        from paa.observe.bundle import EVIDENCE_TIER

        assert RUNTIME_EVIDENCE_TIER == EVIDENCE_TIER

    def test_harness_identity_is_the_basename_of_argv0(self) -> None:
        assert harness_identity(("claude", "--flag")) == "claude"
        assert harness_identity(("/usr/local/bin/claude",)) == "claude"
        assert harness_identity(("./bin/codex", "--x")) == "codex"

    def test_the_binding_block_is_source_plus_canonical_digest(
        self, tmp_path: Path
    ) -> None:
        policy = load_repo_policy(_golden(tmp_path))
        binding = repo_policy_binding(policy)
        assert binding == {
            "source": str(policy.source),
            "digest": repo_policy_digest(policy),
        }

    def test_the_exclusion_matcher_dir_prefix_and_glob(self) -> None:
        excluded = exclusion_matcher(("dist/", "coverage/", "*.pem"))
        assert excluded("dist/wheel.whl")
        assert excluded("dist")
        assert excluded("nested/dist/build.bin") is False  # prefix, not substring
        assert excluded("coverage/html/index.html")
        assert excluded("keys/server.pem")
        assert excluded("keys/server.crt") is False
        assert excluded("distillery/thing") is False  # "dist/" is not "disti…"

    def test_the_exclusion_matcher_with_no_exclusions_excludes_nothing(
        self,
    ) -> None:
        excluded = exclusion_matcher(())
        assert excluded("anything/at/all") is False

    def test_required_command_argv_splits_the_way_a_shell_would(
        self, tmp_path: Path
    ) -> None:
        policy = load_repo_policy(_golden(tmp_path))
        assert required_command_argv(policy, "pytest tests/ledger -q") == (
            "pytest",
            "tests/ledger",
            "-q",
        )

    def test_required_command_argv_refuses_unsplittable_declarations(
        self, tmp_path: Path
    ) -> None:
        policy = load_repo_policy(_golden(tmp_path))
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            required_command_argv(policy, "echo 'unbalanced")
        assert "not splittable" in excinfo.value.reasons[0]

    def test_required_command_argv_refuses_blank_splits(self, tmp_path: Path) -> None:
        policy = load_repo_policy(_golden(tmp_path))
        with pytest.raises(RepoPolicyRefusal) as excinfo:
            required_command_argv(policy, "   ")
        assert "empty or blank argv" in excinfo.value.reasons[0]


class TestTheRunBoundaryDoor:
    """enforce_run_boundary is the door every governed run enters: the
    harness identity, the pinned mode, the capture tier, the bypass
    refusal — every violation named, collected in one pass."""

    def _policy(self, tmp_path: Path) -> RepoPolicy:
        return load_repo_policy(_golden(tmp_path))

    def test_the_golden_policy_admits_the_declared_harness(self, tmp_path: Path) -> None:
        rule = enforce_run_boundary(
            self._policy(tmp_path),
            identity="claude",
            recorder_mode="plan",
        )
        assert rule.identity == "claude"
        assert rule.mode == "plan"

    def test_an_undeclared_harness_is_refused_by_name(self, tmp_path: Path) -> None:
        with pytest.raises(RepoPolicyViolation) as excinfo:
            enforce_run_boundary(
                self._policy(tmp_path),
                identity="gemini",
                recorder_mode="plan",
            )
        assert any("'gemini'" in reason for reason in excinfo.value.reasons)

    def test_a_mode_conflict_is_refused_by_name(self, tmp_path: Path) -> None:
        """The policy pins mode 'plan' for claude; a run resolved to 'ask'
        is a conflict, refused with both modes named."""
        with pytest.raises(RepoPolicyViolation) as excinfo:
            enforce_run_boundary(
                self._policy(tmp_path),
                identity="claude",
                recorder_mode="ask",
            )
        assert any("'plan'" in r and "'ask'" in r for r in excinfo.value.reasons)

    def test_a_rule_without_a_mode_leaves_the_mode_to_the_operator(
        self, tmp_path: Path
    ) -> None:
        """codex declares no mode: the operator's --mode/--profile governs,
        bounded by the profile layer as before."""
        enforce_run_boundary(
            self._policy(tmp_path), identity="codex", recorder_mode="accept_edits"
        )

    def test_a_tier_mismatch_is_refused_by_name(self, tmp_path: Path) -> None:
        """The authority ceiling at the run door: a policy object whose
        tier is not the runtime's own T1 is refused even though the loader
        (which would have refused the file) is not in the path."""
        policy = replace(self._policy(tmp_path), capture_tier="T2")
        with pytest.raises(RepoPolicyViolation) as excinfo:
            enforce_run_boundary(
                policy,
                identity="claude",
                recorder_mode="plan",
                evidence_tier="T1",
            )
        assert any("T2" in r and "T1" in r for r in excinfo.value.reasons)

    def test_a_mode_the_profile_layer_never_grants_is_refused_at_the_door(
        self, tmp_path: Path
    ) -> None:
        """Defense in depth for the ceiling: 'bypass' is possessed by the
        recorder but granted by no profile, so the door refuses it even if
        a crafted policy object reaches it without the loader's gate."""
        policy = replace(
            self._policy(tmp_path),
            harness=(replace(self._policy(tmp_path).harness[0], mode="bypass"),),
        )
        with pytest.raises(RepoPolicyViolation) as excinfo:
            enforce_run_boundary(
                policy,
                identity="claude",
                recorder_mode="bypass",
            )
        assert any("profile layer" in r for r in excinfo.value.reasons)

    def test_bypass_mode_is_refused_under_any_policy_in_force(
        self, tmp_path: Path
    ) -> None:
        """[approvals] required=true (the only loadable value) means a
        policy-governed run cannot waive its human gates with bypass."""
        with pytest.raises(RepoPolicyViolation) as excinfo:
            enforce_run_boundary(
                self._policy(tmp_path),
                identity="codex",
                recorder_mode="bypass",
            )
        assert any("--mode bypass" in r for r in excinfo.value.reasons)

    def test_a_malformed_required_command_refuses_the_run_up_front(
        self, tmp_path: Path
    ) -> None:
        policy = replace(
            self._policy(tmp_path),
            required_commands=("echo 'unbalanced",),
        )
        with pytest.raises(RepoPolicyViolation) as excinfo:
            enforce_run_boundary(
                policy,
                identity="claude",
                recorder_mode="plan",
            )
        assert any("unbalanced" in r for r in excinfo.value.reasons)

    def test_every_reason_is_collected_in_one_pass(self, tmp_path: Path) -> None:
        policy = replace(
            self._policy(tmp_path),
            harness=(),
        )
        with pytest.raises(RepoPolicyViolation) as excinfo:
            enforce_run_boundary(
                policy,
                identity="claude",
                recorder_mode="bypass",
            )
        reasons = excinfo.value.reasons
        assert len(reasons) == 2  # undeclared identity + the bypass waiver
        assert excinfo.value.details["kind"] == "run_violation"

    def test_the_violation_is_a_paa_error_so_doors_fail_closed(self) -> None:
        assert issubclass(RepoPolicyViolation, PaaError)

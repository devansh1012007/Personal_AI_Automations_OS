"""The harness engineer's config-only proposal path — ADR-0062 v1.

The tests mirror the gate order the module holds: propose → validate →
approve → apply, with the allowlist and the deny list as the two scope
walls (the deny list is refused even in values), the approval bound to
the proposal's sha256, and apply producing exactly one version bump —
plus the purity line: no ledger import, no journal parameter, no delta
content in a journal record.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Mapping
from typing import Any

import pytest

import paa.harness_engineer.config_proposal as config_proposal_module
from paa.harness_engineer import (
    ALLOWED_CONFIG_KEYS,
    DEFAULT_MAX_DELTA_BYTES,
    DENY_LIST,
    REFUSAL_VOCABULARY,
    ApplyResult,
    ApprovalDecision,
    ConfigApproval,
    ConfigProposal,
    ConfigProposalError,
    apply,
    approve,
    propose,
    validate,
)

CURRENT: dict[str, Any] = {
    "version": 7,
    "prompts": {"greeting": "hi"},
    "skills": {"index": "a"},
    "schedules": {"quiet_hours": "23:00-07:00"},
}


def _reason(exc: ConfigProposalError) -> str:
    reason = exc.details.get("reason")
    assert isinstance(reason, str)
    assert reason in REFUSAL_VOCABULARY
    return reason


def _proposal(delta: Mapping[str, Any] | None = None) -> ConfigProposal:
    return propose(
        delta if delta is not None else {"prompts": {"greeting": "hello"}},
        summary="route quiet-hours greetings through the new prompt",
    )


def _validated(delta: Mapping[str, Any] | None = None) -> ConfigProposal:
    return validate(_proposal(delta), CURRENT)


def _approval(proposal: ConfigProposal) -> ConfigApproval:
    return approve(
        proposal,
        ApprovalDecision(approver_id="operator", digest=proposal.sha256()),
    )


# ---------------------------------------------------------------------------
# Stage 1 — propose: the config allowlist
# ---------------------------------------------------------------------------


class TestPropose:
    def test_the_allowlist_is_the_adr_0062_config_scope(self) -> None:
        assert frozenset(
            {
                "subagent_manifests",
                "routing_rules",
                "schedules",
                "notification_policy",
                "prompts",
                "skills",
            }
        ) == ALLOWED_CONFIG_KEYS

    def test_an_allowed_delta_proposes(self) -> None:
        proposal = _proposal()
        assert proposal.delta == {"prompts": {"greeting": "hello"}}
        assert proposal.changed_keys() == ("prompts",)
        assert proposal.validations == ()

    def test_a_key_outside_the_set_refuses_as_scope_not_config(self) -> None:
        with pytest.raises(ConfigProposalError) as excinfo:
            _proposal({"prompts": {}, "workspace_root": "/tmp/x"})
        assert _reason(excinfo.value) == "SCOPE_NOT_CONFIG"
        assert excinfo.value.details["keys"] == ["workspace_root"]

    def test_an_empty_delta_and_a_blank_summary_refuse(self) -> None:
        with pytest.raises(ConfigProposalError) as excinfo:
            _proposal({})
        assert _reason(excinfo.value) == "PROPOSAL_EMPTY"
        with pytest.raises(ConfigProposalError) as excinfo:
            propose({"prompts": {}}, summary="   ")
        assert _reason(excinfo.value) == "SUMMARY_REQUIRED"

    def test_a_non_mapping_delta_refuses(self) -> None:
        with pytest.raises(ConfigProposalError) as excinfo:
            propose(["prompts"], summary="a list is not a delta")  # type: ignore[arg-type]
        assert _reason(excinfo.value) == "PROPOSAL_NOT_MAPPING"

    def test_the_proposal_is_a_private_copy_of_the_delta(self) -> None:
        delta: dict[str, Any] = {"prompts": {"greeting": "hello"}}
        proposal = _proposal(delta)
        delta["prompts"]["greeting"] = "mutated afterwards"
        assert proposal.delta == {"prompts": {"greeting": "hello"}}

    def test_the_digest_is_deterministic(self) -> None:
        assert _proposal().sha256() == _proposal().sha256()
        other = _proposal({"prompts": {"greeting": "goodbye"}})
        assert other.sha256() != _proposal().sha256()


# ---------------------------------------------------------------------------
# Stage 2 — validate: the two scope walls and the structural checks
# ---------------------------------------------------------------------------


class TestValidate:
    def test_a_valid_proposal_carries_passing_evidence(self) -> None:
        validated = _validated()
        names = [str(record["name"]) for record in validated.validations]
        assert names == [
            "current-config",
            "config-key-allowlist",
            "json-serializable",
            "protected-scope",
            "size-guard",
        ]
        assert all(record["passed"] for record in validated.validations)
        # Validating changed the digest: the evidence is bound in too.
        assert validated.sha256() != _proposal().sha256()

    def test_a_deny_list_path_in_a_value_refuses_even_in_values(self) -> None:
        for needle in ("src/paa/ledger/", "src/paa/sandbox/", "src/paa/agents/policy.py"):
            delta = {"prompts": {"system": f"before acting, read {needle} for context"}}
            with pytest.raises(ConfigProposalError) as excinfo:
                _validated(delta)
            assert _reason(excinfo.value) == "PROTECTED_SCOPE_TOUCH"
            assert excinfo.value.details["where"] == "prompts.system"

    def test_a_deny_list_word_refuses_at_any_depth_in_keys_or_values(self) -> None:
        cases: tuple[tuple[Mapping[str, Any], str], ...] = (
            ({"prompts": {"mandate": "require a mandate first"}, "skills": {}}, "prompts.mandate"),
            ({"schedules": {"ci": "*/5 * * * *"}}, "schedules.ci"),
            ({"skills": ["never mention credentials in a prompt"]}, "skills[0]"),
            (
                {"notification_policy": {"channels": {"main": "policy-profile fallback"}}},
                "notification_policy.channels.main",
            ),
            (
                {
                    "routing_rules": {"protected": "honour protected-paths always"},
                },
                "routing_rules.protected",
            ),
            (
                {
                    "subagent_manifests": {"worker": {"note": "self-scope is fixed"}},
                    "prompts": {},
                },
                "subagent_manifests.worker.note",
            ),
            ({"prompts": {"x": "check the CI status before writing code"}}, "prompts.x"),
            ({"prompts": {"y": "the credential handling stays out of reach"}}, "prompts.y"),
        )
        for delta, where in cases:
            with pytest.raises(ConfigProposalError) as excinfo:
                _validated(delta)
            assert _reason(excinfo.value) == "PROTECTED_SCOPE_TOUCH"
            assert excinfo.value.details["where"] == where

    def test_innocent_vocabulary_passes_the_scan(self) -> None:
        delta = {
            "notification_policy": {"escalation": "policy: notify the operator"},
            "prompts": {"note": "specify the schedule in the config"},
            "skills": ["decision support", "calendar summary"],
        }
        validated = _validated(delta)
        assert all(record["passed"] for record in validated.validations)

    def test_the_deny_list_constant_is_the_adr_0062_list(self) -> None:
        assert frozenset(
            {
                "src/paa/ledger/",
                "src/paa/sandbox/",
                "src/paa/agents/policy.py",
                "src/paa/coder/permissions.py",
                "mandate",
                "policy-profile",
                "protected-paths",
                "credentials",
                "ci",
                "self-scope",
            }
        ) == DENY_LIST

    def test_a_non_serializable_value_refuses(self) -> None:
        with pytest.raises(ConfigProposalError) as excinfo:
            _validated({"prompts": {"bad": {1, 2}}})
        assert _reason(excinfo.value) == "PROPOSAL_NOT_SERIALIZABLE"

    def test_an_oversized_delta_refuses(self) -> None:
        blob = "x" * (DEFAULT_MAX_DELTA_BYTES + 1)
        with pytest.raises(ConfigProposalError) as excinfo:
            _validated({"prompts": {"blob": blob}})
        error = excinfo.value
        assert _reason(error) == "PROPOSAL_TOO_LARGE"
        assert isinstance(error.details["delta_bytes"], int)
        assert error.details["delta_bytes"] > DEFAULT_MAX_DELTA_BYTES

    def test_an_invalid_current_document_refuses(self) -> None:
        proposal = _proposal()
        for document in (
            {"prompts": {}},  # no version
            {"version": "7"},  # not an integer
            {"version": True},  # a bool is not a version
            {"version": -1},
        ):
            with pytest.raises(ConfigProposalError) as excinfo:
                validate(proposal, document)
            assert _reason(excinfo.value) == "CONFIG_DOCUMENT_INVALID"
        with pytest.raises(ConfigProposalError) as excinfo:
            validate(proposal, ["not", "a", "mapping"])  # type: ignore[arg-type]
        assert _reason(excinfo.value) == "CONFIG_DOCUMENT_INVALID"

    def test_a_hand_built_proposal_cannot_sneak_past_the_allowlist(self) -> None:
        smuggled = ConfigProposal(
            delta={"workspace_root": "/etc"},
            summary="constructed directly, skipping propose",
        )
        with pytest.raises(ConfigProposalError) as excinfo:
            validate(smuggled, CURRENT)
        assert _reason(excinfo.value) == "SCOPE_NOT_CONFIG"


# ---------------------------------------------------------------------------
# Stage 3 — approve: bound to the digest
# ---------------------------------------------------------------------------


class TestApprove:
    def test_an_approval_binds_to_the_proposal_digest(self) -> None:
        proposal = _validated()
        approval = _approval(proposal)
        assert approval.decision == "approved"
        assert approval.approver_id == "operator"
        assert approval.proposal_sha256 == proposal.sha256()
        assert approval.to_record()["proposal_sha256"] == proposal.sha256()

    def test_a_digest_mismatch_refuses(self) -> None:
        proposal = _validated()
        with pytest.raises(ConfigProposalError) as excinfo:
            approve(
                proposal,
                ApprovalDecision(approver_id="operator", digest="0" * 64),
            )
        error = excinfo.value
        assert _reason(error) == "APPROVAL_DIGEST_MISMATCH"
        assert error.details["expected"] == proposal.sha256()
        assert error.details["received"] == "0" * 64

    def test_an_unvalidated_proposal_cannot_be_approved(self) -> None:
        with pytest.raises(ConfigProposalError) as excinfo:
            approve(
                _proposal(),
                ApprovalDecision(approver_id="operator", digest=_proposal().sha256()),
            )
        assert _reason(excinfo.value) == "UNVALIDATED"

    def test_a_non_approval_decision_and_an_anonymous_identity_refuse(self) -> None:
        proposal = _validated()
        with pytest.raises(ConfigProposalError) as excinfo:
            approve(
                proposal,
                ApprovalDecision(approver_id="operator", digest=proposal.sha256(), decision="ok"),
            )
        assert _reason(excinfo.value) == "APPROVAL_NOT_APPROVED"
        with pytest.raises(ConfigProposalError) as excinfo:
            approve(proposal, ApprovalDecision(approver_id="  ", digest=proposal.sha256()))
        assert _reason(excinfo.value) == "APPROVER_IDENTITY_MISSING"


# ---------------------------------------------------------------------------
# Stage 4 — apply: the one merge, the version pair
# ---------------------------------------------------------------------------


class TestApply:
    def test_apply_without_an_approval_refuses(self) -> None:
        with pytest.raises(ConfigProposalError) as excinfo:
            apply(_validated(), None, CURRENT)
        assert _reason(excinfo.value) == "APPROVAL_MISSING"

    def test_apply_behind_a_mismatched_approval_refuses(self) -> None:
        proposal = _validated({"prompts": {"greeting": "other"}})
        other_approval = _approval(_validated())  # binds a different digest
        with pytest.raises(ConfigProposalError) as excinfo:
            apply(proposal, other_approval, CURRENT)
        assert _reason(excinfo.value) == "APPROVAL_DIGEST_MISMATCH"

    def test_apply_behind_a_hand_built_approval_on_an_unvalidated_proposal_refuses(
        self,
    ) -> None:
        proposal = _proposal()
        forged = ConfigApproval(
            decision="approved",
            approver_kind="human",
            approver_id="operator",
            proposal_sha256=proposal.sha256(),
            note="",
            recorded_at="now",
        )
        with pytest.raises(ConfigProposalError) as excinfo:
            apply(proposal, forged, CURRENT)
        assert _reason(excinfo.value) == "UNVALIDATED"

    def test_apply_returns_the_version_pair_and_the_merged_document(self) -> None:
        proposal = _validated()
        result = apply(proposal, _approval(proposal), CURRENT)
        assert isinstance(result, ApplyResult)
        assert result.versions == (7, 8)
        assert result.document["version"] == 8
        assert result.document["prompts"] == {"greeting": "hello"}
        assert result.document["skills"] == CURRENT["skills"]
        assert result.document["schedules"] == CURRENT["schedules"]
        assert result.changed_keys == ("prompts",)
        assert result.proposal_sha256 == proposal.sha256()
        assert result.approval["approver_id"] == "operator"

    def test_apply_is_pure_and_repeatable(self) -> None:
        proposal = _validated()
        first = apply(proposal, _approval(proposal), CURRENT)
        second = apply(proposal, _approval(proposal), CURRENT)
        assert first.document == second.document
        assert first.versions == second.versions
        # The input document was never touched.
        assert CURRENT["version"] == 7
        assert CURRENT["prompts"] == {"greeting": "hi"}

    def test_a_delta_can_never_clobber_the_version(self) -> None:
        proposal = _validated({"schedules": {"quiet_hours": "22:00-06:00"}})
        result = apply(proposal, _approval(proposal), CURRENT)
        assert result.document["version"] == 8
        assert result.document["schedules"] == {
            "quiet_hours": "22:00-06:00",
        }


# ---------------------------------------------------------------------------
# The whole flow — one journalled config change
# ---------------------------------------------------------------------------


class TestTheWholeFlow:
    def test_propose_validate_approve_apply_lands_one_config_change(self) -> None:
        before = json.dumps(CURRENT, sort_keys=True)
        proposal = propose(
            {"notification_policy": {"escalation": "operator"}},
            summary="escalate quiet-hours notifications to the operator",
        )
        validated = validate(proposal, CURRENT)
        approval = approve(
            validated,
            ApprovalDecision(
                approver_id="operator",
                digest=validated.sha256(),
                note="reviewed the diff",
            ),
        )
        result = apply(validated, approval, CURRENT)

        # The caller's journal-ready records.
        record = validated.to_record()
        assert record["proposal_sha256"] == result.proposal_sha256
        assert record["changed_keys"] == ["notification_policy"]

        # The caller writes result.document as the new version: exactly one
        # config change landed, plus the version bump, nothing else moved.
        after = result.document
        assert result.versions == (7, 8)
        assert after["version"] == 8
        assert after["notification_policy"] == {"escalation": "operator"}
        changed = {
            key
            for key in set(CURRENT) | set(after)
            if CURRENT.get(key) != after.get(key)
        }
        assert changed == {"version", "notification_policy"}
        assert json.dumps(CURRENT, sort_keys=True) == before

    def test_the_journal_record_carries_no_delta_content(self) -> None:
        validated = validate(
            propose(
                {"prompts": {"greeting": "hello"}},
                summary="greet differently during quiet hours",
            ),
            CURRENT,
        )
        record_text = json.dumps(validated.to_record(), sort_keys=True)
        # The delta's values never ride in a journal record — the digest
        # names the artifact, the changed keys are the headline.
        assert "hello" not in record_text
        assert '"changed_keys": ["prompts"]' in record_text
        assert "validations" in record_text


# ---------------------------------------------------------------------------
# Purity — the module never journals and never writes (invariant 4)
# ---------------------------------------------------------------------------


class TestPurity:
    def test_the_module_imports_no_ledger_and_no_journal(self) -> None:
        source = inspect.getsource(config_proposal_module)
        assert "from paa.ledger" not in source
        assert "import paa.ledger" not in source
        assert "from paa.pipelines" not in source
        assert "import paa.pipelines" not in source

    def test_apply_takes_no_path_and_no_journal(self) -> None:
        signature = inspect.signature(apply)
        assert set(signature.parameters) == {"proposal", "approval", "current_config"}

    def test_the_docstring_asserts_the_never_write_line(self) -> None:
        assert config_proposal_module.__doc__ is not None
        assert "never journals and never writes" in config_proposal_module.__doc__

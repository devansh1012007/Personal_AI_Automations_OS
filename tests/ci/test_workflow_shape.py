"""The workflow/action shape lock: the fail-closed surface, as raw text.

T-011 (P1.1). The repository pins no yaml library (pyproject.toml carries
none), so these are the house structural-grep assertions over the raw files —
the pattern ``tests/deployment/test_version_axes.py`` set for ``ci.yml``.

On FAIL BEFORE: every file under test is NEW (the workflow, the composite
action and its binding script did not exist before T-011 — the only prior
"Action" was the commented template in the interface doc), so a literal
fail-before run is impossible for the shape tests and the module states that
plainly, the same discipline ``tests/report/test_schema.py`` declares for its
own new-file pins. The tests below instead HARD-CODE the contract's own
literals — the trigger names, the permission floor, the digest pins, the
door name — so any drift (a trigger added, a permission widened, an
unpinned action, a second paa door, a merge/deploy capability) fails the
lock. The assertions that CAN (and did) fail before their fixes: the
interface-doc one (the old commented template, unpinned
``pip install -e ".[attest]"``, violates it by construction) and the
trusted-gate pins (``TestTheTrustedGate``): the pre-fix workflow ran the
verify step from the PR-authored merge-ref checkout, which the trusted-
checkout pin refuses by name.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "bundle-verify.yml"
ACTION = REPO_ROOT / ".github" / "actions" / "paa-verify" / "action.yml"
ACTION_README = REPO_ROOT / ".github" / "actions" / "paa-verify" / "README.md"
BINDING = REPO_ROOT / ".github" / "actions" / "paa-verify" / "binding_check.py"
INTERFACE_DOC = REPO_ROOT / "docs" / "interfaces" / "attested-bundle-spec.md"
CI = REPO_ROOT / ".github" / "workflows" / "ci.yml"

# The trusted-checkout directory the workflow verifies FROM (R-W4-002): the
# composite action that owns the verdict machinery is run out of this
# checkout of the trusted ref, never out of the PR-authored merge ref.
TRUSTED_CHECKOUT_DIR = "paa-verify-trusted"
TRUSTED_ACTION_USES = f"uses: ./{TRUSTED_CHECKOUT_DIR}/.github/actions/paa-verify"

# Capability tokens chosen precisely enough that prose in these files can
# never carry them: each names an ACTION (a trigger, an API scope, a merge
# or deploy command, a wrong door), not a topic. The files' own prose says
# "no merge/deploy capability" — which matches none of these tokens.
FORBIDDEN_TOKENS = (
    "pull_request_target",     # the fork-PR trust grant that must not exist
    "gh pr merge",             # an automatic merge
    "git merge",               # an automatic merge
    "auto-merge",              # the PR setting that enables one
    "deploy-pages",            # the pages deploy surface
    "actions/deploy",          # any deploy action
    "gh release",              # a release publish
    "paa record verify",       # the door with NO §6.3 exit contract
    "contents: write",         # a widened permission floor
    "pull-requests: write",
    "issues: write",
    "actions/upload-artifact", # posting anything is not this action's job
)


def _workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _action_text() -> str:
    return ACTION.read_text(encoding="utf-8")


def _uses_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip().startswith("uses:")]


def _code_text(path: Path) -> str:
    """The file with full-line comments dropped.

    The capability tokens below name ACTIONS, and the files' prose discusses
    them ("no `pull_request_target` anywhere") — a discussion is inert, a
    live line is not. Only full-line comments are stripped: a token that
    rides a live line (a run script, a uses ref, a permission) still fails
    the lock.
    """
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines()
             if not ln.lstrip().startswith("#")]
    return "\n".join(lines)


class TestTheWorkflowTriggers:
    def test_the_on_block_names_exactly_the_two_allowed_triggers(self):
        text = _workflow_text()
        match = re.search(r'^"on":\n((?:[ \t]+.*\n|\n)+)', text, re.M)
        assert match is not None, 'the workflow must carry a quoted "on": block'
        block = match.group(1)
        triggers = set(re.findall(r"^  ([a-z_]+):", block, re.M))
        assert triggers == {"pull_request", "workflow_dispatch"}, (
            f"the triggers must be exactly pull_request + workflow_dispatch, got {triggers}"
        )

    def test_no_pull_request_target_anywhere(self):
        assert "pull_request_target" not in _code_text(WORKFLOW)
        assert "pull_request_target" not in _code_text(ACTION)

    def test_the_on_key_is_quoted(self):
        # The house convention (ci.yml): YAML 1.1 parses a bare `on:` as True.
        assert '"on":' in _workflow_text()


class TestThePermissionFloor:
    def test_contents_read_is_declared(self):
        text = _workflow_text()
        match = re.search(r"^permissions:\n  contents: read\s*$", text, re.M)
        assert match is not None, "the workflow must declare permissions: contents: read"

    def test_no_permission_goes_wider(self):
        for path in (WORKFLOW, ACTION):
            code = _code_text(path)
            for token in ("contents: write", "pull-requests: write", "issues: write"):
                assert token not in code, f"{path.name}: {token}"


class TestNoMergeOrDeployCapability:
    def test_no_forbidden_capability_token_in_either_file(self):
        # The action's README is in the loop too (R-W4-005): the raw
        # orchestrator guard greps all of .github/, so a verbatim capability
        # token must not ride in prose any more than in a live line.
        for path in (WORKFLOW, ACTION, ACTION_README):
            code = _code_text(path)
            for token in FORBIDDEN_TOKENS:
                assert token not in code, f"forbidden capability token in {path.name}: {token!r}"


class TestTheVerifyDoor:
    def test_the_action_runs_the_paa_verify_json_door_with_trust(self):
        text = _action_text()
        assert "paa verify" in text, "the action must consume the paa verify door"
        assert "--json" in text, "the report payload the binding check parses"
        assert "--trust" in text, "the trust pin must reach the door"

    def test_no_record_verify_door_anywhere(self):
        assert "paa record" not in _code_text(ACTION)
        assert "paa record" not in _code_text(WORKFLOW)


class TestThePins:
    def test_every_third_party_action_is_pinned_by_digest(self):
        for text in (_workflow_text(), _action_text()):
            for line in _uses_lines(text):
                ref = line.split("uses:", 1)[1].strip()
                if ref.startswith("./"):
                    continue  # the local composite action is the repo's own code
                assert re.search(r"@[0-9a-f]{40}(?:\s|$)", ref), f"unpinned action: {ref!r}"

    def test_the_digests_match_the_house_convention(self):
        # The workflow carries the checkout/setup-python pins; the composite
        # action itself has no third-party uses (run steps only).
        ci = CI.read_text(encoding="utf-8")
        house = {
            action: re.search(rf"uses: {re.escape(action)}@([0-9a-f]{{40}})", ci).group(1)
            for action in ("actions/checkout", "actions/setup-python")
        }
        workflow = _workflow_text()
        for action, digest in house.items():
            assert f"{action}@{digest}" in workflow, f"{action} must pin {digest[:12]}…"
        assert not _uses_lines(_action_text()), (
            "the composite action must not introduce another action dependency"
        )

    def test_the_paa_pin_default_is_a_tagged_release_not_a_mutable_ref(self):
        text = _action_text()
        match = re.search(
            r'^  paa_pin:\n(?:.*\n)*?    default: "([^"]+)"$', text, re.M
        )
        assert match is not None, "paa_pin must declare a default"
        default = match.group(1)
        assert default != "main"
        assert re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", default), (
            f"the default pin must be a tagged release, got {default!r}"
        )


class TestTheStrictDefaultIsFailClosed:
    """T-W4-002: the fail-closed DEFAULT is pinned at the call level.

    The unit tests pin binding_check's strict behaviour, but the DEFAULT
    lives in three yaml lines the units never read: the workflow's
    ``strict:`` fallback at the ``uses:`` call, the ``workflow_dispatch``
    input default, and the composite action's input default. Flipping any
    one of them to ``false`` greens exit 3 (VERIFIED_WITH_WARNINGS) —
    precisely the T1-only capture §6.3's non-zero exit exists to prevent —
    on every run, with no test failing. These pins make that flip fail the
    lock. On FAIL BEFORE: the class is a new-file pin against files that
    already carry the honest defaults; the failure mechanism is the
    mutation, demonstrated in the task report [RAN: fallback flipped to
    'false' → test_the_strict_fallback_is_fail_closed_at_the_uses_call
    failed; action default flipped → test_the_action_strict_input_
    defaults_to_true failed; both reverted].
    """

    def test_the_strict_fallback_is_fail_closed_at_the_uses_call(self):
        text = _workflow_text()
        assert "strict: ${{ inputs.strict || 'true' }}" in text, (
            "the workflow must pin the strict fallback to 'true' verbatim: "
            "a flipped fallback greens exit 3 on every pull_request"
        )
        assert "|| 'false'" not in text, "a loosened fallback must not appear"

    def test_the_dispatch_strict_input_defaults_to_true(self):
        text = _workflow_text()
        match = re.search(
            r'^      strict:\n(?:.*\n)*?        default: "([^"]+)"$', text, re.M
        )
        assert match is not None, "workflow_dispatch must declare a strict input default"
        assert match.group(1) == "true", (
            f"the dispatch input default must be fail-closed, got {match.group(1)!r}"
        )

    def test_the_action_strict_input_defaults_to_true(self):
        text = _action_text()
        match = re.search(
            r'^  strict:\n(?:.*\n)*?    default: "([^"]+)"$', text, re.M
        )
        assert match is not None, "the action must declare a strict input default"
        assert match.group(1) == "true", (
            f"the action input default must be fail-closed, got {match.group(1)!r}"
        )


class TestTheActionSurface:
    def test_the_action_is_a_composite_action_with_the_five_inputs(self):
        text = _action_text()
        assert "using: \"composite\"" in text
        for name in ("bundle", "signer_public_key_b64", "expected_head", "paa_pin", "strict"):
            assert re.search(rf"^  {name}:\n", text, re.M), f"missing input: {name}"

    def test_the_binding_script_is_the_action_verdict_brain(self):
        text = _action_text()
        for invocation in (
            'binding_check.py" verdict',
            'binding_check.py" check',
            'binding_check.py" summary',
        ):
            assert invocation in text, f"the action must run: {invocation}"

    def test_the_binding_script_imports_only_the_stdlib(self):
        text = BINDING.read_text(encoding="utf-8")
        imports = re.findall(r"^(?:import|from) ([a-zA-Z_][a-zA-Z0-9_.]*)", text, re.M)
        allowed = {"__future__", "argparse", "json", "os", "re", "sys", "unicodedata", "pathlib"}
        foreign = {name.split(".")[0] for name in imports} - allowed
        assert not foreign, f"the binding script must stay self-contained, imports: {foreign}"


class TestTheForkPullRequestShape:
    def test_the_only_secret_is_the_documented_trust_material(self):
        text = _workflow_text()
        secrets = re.findall(r"secrets\.([A-Z0-9_]+)", text)
        assert secrets == ["ATTEST_SIGNER_PUBLIC_KEY_B64"], (
            f"the pull_request path must carry only the trust material, got {secrets}"
        )
        # ...and it is wired into the action's trust input under the
        # documented name, so an empty value hits the named refusal.
        assert "signer_public_key_b64: ${{ secrets.ATTEST_SIGNER_PUBLIC_KEY_B64 }}" in text

    def test_the_expected_head_is_the_pr_head_or_the_dispatch_sha(self):
        assert (
            "expected_head: ${{ github.event.pull_request.head.sha || github.sha }}"
            in _workflow_text()
        ), "the binding must compare the PR head, not the merge ref's github.sha"

    def test_the_workflow_uses_the_local_composite_action(self):
        # The composite action still comes from this repository — but out of
        # the trusted checkout, never the PR-authored merge-ref root
        # (TestTheTrustedGate pins both directions; R-W4-002).
        assert "uses: ./paa-verify-trusted/.github/actions/paa-verify" in _workflow_text()


class TestTheTrustedGate:
    """R-W4-002: on ``pull_request`` the merge-ref checkout is PR-authored,
    so the gates must execute from a trusted checkout, not the PR's.

    On FAIL BEFORE: this class failed against the shipped pre-fix workflow —
    the verify step ran ``uses: ./.github/actions/paa-verify``, which GitHub
    resolves from the PR-authored merge-ref checkout, and no trusted
    checkout step existed. [RAN: pytest tests/ci/test_workflow_shape.py
    ::TestTheTrustedGate → 3 failed, before any workflow edit landed.]
    """

    def test_the_verifier_action_runs_from_the_trusted_checkout(self):
        text = _workflow_text()
        assert TRUSTED_ACTION_USES in text, (
            "the verify step must run the composite action out of the "
            f"{TRUSTED_CHECKOUT_DIR}/ checkout of the trusted ref"
        )
        # ...and the PR-authored merge-ref copy must never execute: a hostile
        # PR rewriting its own action.yml/binding_check.py stays inert.
        assert "uses: ./.github/actions/paa-verify" not in text, (
            "the merge-ref action copy must not be the one that executes"
        )

    def test_the_trusted_checkout_is_a_second_pinned_checkout_of_the_base_ref(
        self,
    ):
        text = _workflow_text()
        # The trusted ref: the event-time tip of the pull_request target
        # branch (base-repo history, authored by writers only) — falling back
        # to the dispatched commit on workflow_dispatch.
        assert "ref: ${{ github.event.pull_request.base.sha || github.sha }}" in text
        assert f"path: {TRUSTED_CHECKOUT_DIR}" in text
        assert "persist-credentials: false" in text
        # Full history so the base sha is reachable on a fork pull_request.
        assert "fetch-depth: 0" in text

    def test_the_trusted_checkout_holds_the_real_action_files(self):
        # The trusted directory only gates if it IS a checkout: the action
        # files it runs must be referenced through it and it must exist in
        # the repository at .github/actions/paa-verify (the checkout of the
        # trusted ref reproduces that path under the subdirectory).
        assert (ACTION.parent / "action.yml").is_file()
        assert BINDING.is_file()
        assert f"{TRUSTED_CHECKOUT_DIR}/.github/actions/paa-verify" in _workflow_text()


class TestTheInterfaceDoc:
    def test_the_real_action_reference_replaced_the_commented_template(self):
        doc = INTERFACE_DOC.read_text(encoding="utf-8")
        assert ".github/actions/paa-verify/action.yml" in doc, (
            "the interface doc must reference the real composite action"
        )
        assert '.github/actions/paa-verify/binding_check.py' in doc
        # The old template's unpinned install shape is gone (it contradicted
        # P1.1 bullet 1); this is the one assertion above that can fail
        # before the fix, since the template predates this task.
        assert 'pip install -e ".[attest]"' not in doc, (
            "the unpinned editable install template must not come back"
        )
        assert "verify-attestation.yml" not in doc, (
            "the old workflow_dispatch-only template name is replaced"
        )

    def test_the_exit_code_table_survives(self):
        # The W1R §6.3 exit table in the same doc is the contract this
        # action consumes; replacing the template must not have touched it.
        doc = INTERFACE_DOC.read_text(encoding="utf-8")
        assert "The exit-code contract (§6.3)" in doc
        assert "VERIFIED_WITH_WARNINGS" in doc
        assert "POLICY_REJECTED" in doc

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

import os
import re
import subprocess
from pathlib import Path

import pytest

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

TRUSTED_WF = REPO_ROOT / ".github" / "workflows" / "bundle-verify-required.yml"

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
)
# The composite action and its README additionally must not ship the
# artifact posting surface: uploading is the WORKFLOW's delivery job
# (P4-2 wired it into bundle-verify.yml by name); the action judges
# bundles, it does not deliver them.
ACTION_FORBIDDEN_TOKENS = (
    *FORBIDDEN_TOKENS,
    "actions/upload-artifact",  # the action must not upload anything
)


def _workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _trusted_wf_text() -> str:
    return TRUSTED_WF.read_text(encoding="utf-8")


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
        for path in (WORKFLOW, ACTION, TRUSTED_WF):
            code = _code_text(path)
            for token in ("contents: write", "pull-requests: write", "issues: write"):
                assert token not in code, f"{path.name}: {token}"


class TestNoMergeOrDeployCapability:
    def test_no_forbidden_capability_token_in_any_gate_file(self):
        # The action's README is in the loop too (R-W4-005): the raw
        # orchestrator guard greps all of .github/, so a verbatim capability
        # token must not ride in prose any more than in a live line.
        # P4-2 scope amendment, stated: `actions/upload-artifact` is
        # forbidden in the composite action and its README (the action
        # judges, it does not deliver) and is ALLOWED — by name, digest-
        # pinned — in the two workflow files, whose delivery job it became
        # in P4-2. The other tokens stay forbidden everywhere.
        for path in (WORKFLOW, TRUSTED_WF):
            code = _code_text(path)
            for token in FORBIDDEN_TOKENS:
                assert token not in code, f"forbidden capability token in {path.name}: {token!r}"
        for path in (ACTION, ACTION_README):
            code = _code_text(path)
            for token in ACTION_FORBIDDEN_TOKENS:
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
        for text in (_workflow_text(), _action_text(), _trusted_wf_text()):
            for line in _uses_lines(text):
                ref = line.split("uses:", 1)[1].strip()
                if ref.startswith("./"):
                    continue  # the local composite action is the repo's own code
                assert re.search(r"@[0-9a-f]{40}(?:\s|$)", ref), f"unpinned action: {ref!r}"

    def test_the_digests_match_the_house_convention(self):
        # The workflows carry the checkout/setup-python pins; the composite
        # action itself has no third-party uses (run steps only).
        ci = CI.read_text(encoding="utf-8")
        house = {
            action: re.search(rf"uses: {re.escape(action)}@([0-9a-f]{{40}})", ci).group(1)
            for action in ("actions/checkout", "actions/setup-python")
        }
        workflow = _workflow_text()
        for action, digest in house.items():
            assert f"{action}@{digest}" in workflow, f"{action} must pin {digest[:12]}…"
        # The trusted workflow reuses the same checkout digest (the one
        # trusted checkout of the default branch); the artifact pair is
        # digest-pinned by the global pin test and additionally asserted
        # per side so a tag-pinned regression fails with the file named:
        # upload on the delivery workflow, download on the trusted gate.
        trusted = _trusted_wf_text()
        assert f"actions/checkout@{house['actions/checkout']}" in trusted
        for artifact_action, body in (
            ("actions/upload-artifact", workflow),
            ("actions/download-artifact", trusted),
        ):
            assert re.search(
                rf"uses: {re.escape(artifact_action)}@[0-9a-f]{{40}}", body
            ), f"{artifact_action} must stay digest-pinned where it is used"
        assert not _uses_lines(_action_text()), (
            "the composite action must not introduce another action dependency"
        )

    def test_the_paa_pin_default_is_an_immutable_pin_not_a_mutable_ref(self):
        text = _action_text()
        match = re.search(
            r'^  paa_pin:\n(?:.*\n)*?    default: "([^"]+)"$', text, re.M
        )
        assert match is not None, "paa_pin must declare a default"
        default = match.group(1)
        assert default != "main"
        # P4-1 hardened the default: the pinned release must carry the
        # verifier-side --expect-head door, so the default moved from the
        # v4.2.0 tag to the 40-hex commit digest that introduced it — the
        # stronger pin the action docs themselves name. A tag remains a
        # valid INPUT (the resolve step accepts both shapes); the DEFAULT
        # is the digest now, and a mutable ref fails the lock as before.
        assert re.fullmatch(r"[0-9a-f]{40}", default), (
            f"the P4 default pin must be the 40-hex digest that carries "
            f"--expect-head, got {default!r}"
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
        # The trusted ref: the live head of the base repository's default
        # branch on pull_request (matching bundle-verify-required.yml so aged
        # PRs never grade against a stale event-time base.sha, and staying
        # outside PR-author control) — falling back to the dispatched commit
        # on workflow_dispatch.
        assert (
            "ref: ${{ github.event_name == 'pull_request' "
            "&& github.event.repository.default_branch || github.sha }}"
        ) in text
        assert "github.event.pull_request.base.sha" not in _code_text(WORKFLOW)
        assert f"path: {TRUSTED_CHECKOUT_DIR}" in text
        assert "persist-credentials: false" in text
        # fetch-depth 0 predates #366 (the event-time base.sha needed it); kept.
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

    def test_the_trusted_ref_prose_names_the_live_default_branch_head(self):
        # #366 moved the trusted checkout from the event-time
        # `pull_request.base.sha` to the default branch's live head. The two
        # documents that state where the trust boundary lives must describe
        # the mechanism the workflow runs, not the one the issue retired.
        for path in (INTERFACE_DOC, ACTION_README):
            doc = path.read_text(encoding="utf-8")
            where = str(path.relative_to(REPO_ROOT))
            assert "event-time tip" not in doc, (
                f"{where} still describes the pre-#366 trusted ref"
            )
            assert "the live head of the base repository's default branch" in doc, (
                f"{where} must name the trusted ref the workflow checks out"
            )


class TestTheNamedSkipVocabulary:
    """A-010 (live CI evidence: run 49365261397, job 151923072878).

    The shipped pull_request path failed raw in two real cases. (1) BOOTSTRAP:
    the trusted checkout is the live head of the base repository's default branch,
    so the pull request that INTRODUCES the action cannot run it -- its base
    predates it and GitHub dies with "Can't find 'action.yml' ... under
    'paa-verify-trusted/.github/actions/paa-verify'". (2) EVERY ordinary PR of
    this bundle-less repo carries no attested-bundle/ in its tree, and the
    shipped design failed it closed -- a check that is ALWAYS red is a
    dishonest signal (alarm fatigue), not a strict one. The fix: a detection
    step BEFORE the verify step checks the trusted gate file and the bundle
    path, and gates the verify step on both; each absent condition on
    pull_request is a NAMED, loud skip (step name + $GITHUB_STEP_SUMMARY line
    + job log line, never silent); a present bundle still gets the FULL
    fail-closed strict verification; workflow_dispatch never skips (missing
    bundle there stays the action's red refusal).

    On FAIL BEFORE: the detection step, its outputs and its notes are NEW
    (they did not exist in the shipped workflow), so this class fails against
    the pre-fix file by construction. [RAN: pytest
    tests/ci/test_workflow_shape.py::TestTheNamedSkipVocabulary against a
    temporary hand-revert of the workflow to its pre-A-010 state → 2 failed /
    1 error (the extraction anchor itself absent) of 3 collected structural
    tests; the pre-fix file and quoted output are in the task report; the
    revert was undone before commit.] The executed runs below are the
    fail-before for the EXECUTED half: against the pre-fix workflow there was
    no block to extract at all.
    """

    STEP = "detect the trusted gate and the bundle (named-skip vocabulary, A-010)"
    VERIFY_IF = (
        "if: steps.detect.outputs.gate_present == 'true' "
        "&& steps.detect.outputs.bundle_present == 'true'"
    )
    GATE_NOTE = (
        "named skip: the trusted paa-verify gate is not on the base ref yet "
        "-- introduced by this branch; it enforces from the next pull "
        "request after merge"
    )
    BUNDLE_NOTE = (
        "named skip: no attested bundle at $PAA_BUNDLE_PATH -- the gate "
        "enforces when a producer commits one; workflow_dispatch enforces "
        "fail-closed"
    )

    # ------------------------------------------------------------------
    # Structural pins (the raw-file lock the module is)
    # ------------------------------------------------------------------

    def test_the_detection_step_precedes_and_gates_the_verify_step(self):
        text = _workflow_text()
        detect_idx = text.index(f"- name: {self.STEP}")
        uses_idx = text.index(TRUSTED_ACTION_USES)
        assert detect_idx < uses_idx, "the detection step must run BEFORE the verify step"
        assert self.VERIFY_IF in text, (
            "the verify step must be gated on BOTH detect outputs "
            "(gate-present AND bundle-present)"
        )

    def test_the_detection_step_checks_the_gate_file_and_the_bundle_path(self):
        block = self._detect_block()
        assert 'gate_file="paa-verify-trusted/.github/actions/paa-verify/action.yml"' in block
        assert '[ ! -f "$gate_file" ]' in block
        assert '[ ! -e "$PAA_BUNDLE_PATH" ]' in block
        # outputs ride GITHUB_OUTPUT, never shell interpolation of inputs
        # (the injection-safe env shape the action's own gates pin).
        assert "gate_present=" in block and "bundle_present=" in block
        assert "$GITHUB_OUTPUT" in block
        assert "${{ inputs." not in block and "${{ secrets." not in block

    def test_each_skip_case_writes_a_loud_named_line_to_log_and_summary(self):
        block = self._detect_block()
        for note in (self.GATE_NOTE, self.BUNDLE_NOTE):
            assert note in block, f"missing named-skip note: {note!r}"
        # loud = job log (echo) AND $GITHUB_STEP_SUMMARY, for each case
        assert block.count('echo "$note"') == 2
        assert block.count('>> "$GITHUB_STEP_SUMMARY"') == 2

    def test_a_present_bundle_still_gets_the_full_fail_closed_verification(self):
        text = _workflow_text()
        assert TRUSTED_ACTION_USES in text, "the verify step still runs the trusted gate"
        assert "strict: ${{ inputs.strict || 'true' }}" in text, (
            "a present bundle keeps the byte-identical strict fail-closed call"
        )
        assert "bundle: ${{ inputs.bundle || 'attested-bundle' }}" in text

    # ------------------------------------------------------------------
    # Executed pins (the block runs under bash, the way the runner would)
    # ------------------------------------------------------------------

    def _detect_block(self) -> str:
        # The extraction helper lives in test_action_steps (it anchors the
        # ACTION's gates); the import is deferred because that module imports
        # this one's ACTION constant -- a module-level import here would be a
        # cycle. Same helper, same structural contract.
        from tests.ci.test_action_steps import _step_run_block

        return _step_run_block(_workflow_text(), self.STEP)

    def _run_detect(
        self, tmp_path: Path, *, event: str, gate: bool, bundle: bool
    ) -> subprocess.CompletedProcess[str]:
        workspace = tmp_path / "ws"
        gate_dir = workspace / "paa-verify-trusted" / ".github" / "actions" / "paa-verify"
        gate_dir.mkdir(parents=True)
        if gate:
            (gate_dir / "action.yml").write_text("name: 'paa-verify'\n", encoding="utf-8")
        if bundle:
            (workspace / "attested-bundle").mkdir()
        summary = tmp_path / "step-summary.md"
        outputs = tmp_path / "github-output.txt"
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "GITHUB_EVENT_NAME": event,
            "PAA_BUNDLE_PATH": "attested-bundle",
            "GITHUB_STEP_SUMMARY": str(summary),
            "GITHUB_OUTPUT": str(outputs),
        }
        script = tmp_path / "detect.sh"
        script.write_text(self._detect_block(), encoding="utf-8")
        proc = subprocess.run(
            ["bash", str(script)],
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        proc.summary_text = summary.read_text(encoding="utf-8") if summary.exists() else ""
        proc.outputs_text = outputs.read_text(encoding="utf-8") if outputs.exists() else ""
        return proc

    def test_bootstrap_pr_skips_by_name_with_summary_and_log_lines(self, tmp_path):
        # The live-run shape (run 49365261397): the introducing PR's base
        # predates the action. The gate is absent, the skip is named -- and
        # the step still exits 0, because a named skip is not a failure.
        proc = self._run_detect(tmp_path, event="pull_request", gate=False, bundle=False)
        assert proc.returncode == 0, proc.stdout
        assert self.GATE_NOTE in proc.stdout, "the job log must carry the named skip"
        # the block's $PAA_BUNDLE_PATH expands: the log/summary name the RESOLVED path
        assert "no attested bundle at attested-bundle" in proc.stdout
        assert self.GATE_NOTE in proc.summary_text, "the step summary must name it"
        assert "no attested bundle at attested-bundle" in proc.summary_text
        assert "gate_present=false" in proc.outputs_text
        assert "bundle_present=false" in proc.outputs_text

    def test_bundleless_pr_skips_by_name_keeping_the_full_verify_arm(self, tmp_path):
        # The every-ordinary-PR shape: gate present, no bundle in the tree.
        proc = self._run_detect(tmp_path, event="pull_request", gate=True, bundle=False)
        assert proc.returncode == 0, proc.stdout
        assert self.GATE_NOTE not in proc.stdout
        assert "no attested bundle at attested-bundle" in proc.stdout
        assert "no attested bundle at attested-bundle" in proc.summary_text
        assert "gate_present=true" in proc.outputs_text
        assert "bundle_present=false" in proc.outputs_text

    def test_a_present_bundle_and_gate_set_both_outputs_true(self, tmp_path):
        proc = self._run_detect(tmp_path, event="pull_request", gate=True, bundle=True)
        assert proc.returncode == 0, proc.stdout
        assert "named skip" not in proc.stdout
        assert "named skip" not in proc.summary_text
        assert "gate_present=true" in proc.outputs_text
        assert "bundle_present=true" in proc.outputs_text

    def test_workflow_dispatch_never_skips_fail_closed_is_unchanged(self, tmp_path):
        # The dispatch contract (A-010): nothing is skipped, so a missing
        # bundle stays the action's red refusal -- the shipped shape. The
        # detection block forces BOTH outputs present on a non-pull_request
        # event even though the gate and the bundle are absent here.
        proc = self._run_detect(tmp_path, event="workflow_dispatch", gate=False, bundle=False)
        assert proc.returncode == 0, proc.stdout
        assert "named skip" not in proc.stdout
        assert "named skip" not in proc.summary_text
        assert "gate_present=true" in proc.outputs_text
        assert "bundle_present=true" in proc.outputs_text
        # ...and the fail-closed arm the dispatch falls through to is still
        # the action's own refusal gate, untouched (T-W4-002's posture).
        assert "refuse a missing bundle (fail closed)" in _action_text()


class TestTheTrustedWorkflowRunGate:
    """P4-2/P4-3: the workflow_run gate a pull request cannot author.

    On FAIL BEFORE: the file did not exist at BASE, so this whole class is
    RED there by construction (the reader raises FileNotFoundError); the
    trusted-gate properties below are the new-file pins, the same
    discipline the module docstring declares for the original T-011
    shape lock. The properties are the plan's P4-2/P4-3 items:

      * trigger authenticity -- the workflow_run trigger means GitHub runs
        THIS file from the default branch, never the PR's merge ref;
      * no checkout of untrusted refs (the only checkout is the default
        branch; no pull_request context anywhere in the file);
      * artifact provenance -- the delivery is consumed BY RUN ID from
        the triggering run, never by a path the PR names;
      * least privilege -- exactly contents: read, actions: read,
        checks: write, each named per capability;
      * required-check reporting -- the posted check run's name and its
        fail-closed conclusion mapping, stated literally;
      * the upload counterpart in bundle-verify.yml -- gated on the
        detection step's bundle_present, digest-pinned, error on no
        files;
      * the P4-1 door wiring -- the composite action passes
        --expect-head to the verify door.
    """

    def test_the_trigger_is_workflow_run_on_the_bundle_verify_workflow(self):
        text = _trusted_wf_text()
        assert '"on":' in text, "the house convention: the on key is quoted"
        match = re.search(r'^"on":\n((?:[ \t]+.*\n|\n)+)', text, re.M)
        assert match is not None
        block = match.group(1)
        triggers = set(re.findall(r"^  ([a-z_]+):", block, re.M))
        assert triggers == {"workflow_run"}, (
            f"the trusted gate must trigger on workflow_run ONLY (that is "
            f"the authenticity property), got {triggers}"
        )
        assert 'workflows: ["bundle-verify"]' in block
        assert "- completed" in block

    def test_no_pull_request_context_reaches_the_trusted_file(self):
        # The trusted file never reads pull_request event context: the
        # delivery facts come from the workflow_run payload. A
        # pull_request-shaped reference here would mean PR-authored data
        # entering the trusted verdict path.
        code = _code_text(TRUSTED_WF)
        assert "pull_request." not in code
        assert "github.event.pull_request" not in code

    def test_the_single_checkout_is_the_default_branch(self):
        text = _trusted_wf_text()
        checkouts = [
            line for line in _uses_lines(text)
            if line.startswith("uses: actions/checkout")
        ]
        assert len(checkouts) == 1, (
            "the trusted gate checks out exactly once (the default branch, "
            "the trusted gate code) -- never PR content"
        )
        # no ref input on the checkout: the workflow_run default ref IS
        # the default branch commit; a ref: wired to event data would be
        # the untrusted-checkout regression this gate exists to refuse.
        after = text.split("uses: actions/checkout", 1)[1]
        step_body = after.split("- name:", 1)[0]
        assert "ref:" not in step_body
        assert "persist-credentials: false" in step_body

    def test_the_delivery_is_consumed_by_run_id_not_by_pr_path(self):
        text = _trusted_wf_text()
        assert "run-id: ${{ github.event.workflow_run.id }}" in text, (
            "the artifact must be consumed by the triggering run's id"
        )
        assert "name: attested-bundle" in text
        # The bundle handed to the verifier is the fixed downloaded path,
        # not any value the PR chose.
        assert "bundle: attested-bundle" in text

    def test_permissions_are_exactly_the_three_named_scopes(self):
        text = _trusted_wf_text()
        match = re.search(
            r"^permissions:\n((?:  [a-z-]+: (?:read|write)\n)+)", text, re.M
        )
        assert match is not None, "the trusted gate must declare permissions"
        scopes = dict(
            re.findall(r"^  ([a-z-]+): (read|write)$", match.group(1), re.M)
        )
        assert scopes == {
            "contents": "read",
            "actions": "read",
            "checks": "write",
        }, f"least privilege is the three named scopes, got {scopes}"

    def test_the_expected_head_is_the_delivery_runs_head(self):
        text = _trusted_wf_text()
        assert (
            "expected_head: ${{ github.event.workflow_run.head_sha }}" in text
        ), "the binding must target the sha the delivery run tested"

    def test_the_check_run_is_posted_with_the_required_context_name(self):
        text = _trusted_wf_text()
        assert '"bundle-verify (trusted)"' in text, (
            "the posted check run carries the required-check context name"
        )
        assert "check-runs" in text, "the posting is the repository's own API"

    def test_the_conclusion_mapping_is_fail_closed(self):
        # The mapping literals, pinned: absent-honest -> neutral (the
        # A-010 named-skip vocabulary), absent-broken -> failure, verify
        # refusal -> failure, success -> success. A loosened mapping
        # fails the lock with the branch named.
        text = _trusted_wf_text()
        assert 'conclusion="neutral"' in text
        assert 'conclusion="failure"' in text
        assert 'conclusion="success"' in text
        assert '"absent-broken" ]; then' in text.replace("elif [", "if [")
        assert "the delivery run did not complete" in text
        assert "never verified" in text
        assert "no attested bundle delivered" in text

    def test_the_discard_filter_names_the_pull_request_events_only(self):
        text = _trusted_wf_text()
        assert "github.event.workflow_run.event == 'pull_request'" in text
        assert "github.event.workflow_run.conclusion != 'cancelled'" in text

    def test_the_upload_step_is_gated_on_the_detection_output(self):
        text = _workflow_text()
        match = re.search(
            r"- name: upload the bundle for the trusted workflow_run gate \(P4-2\)\n"
            r"(.*?)(?=\n      - name: )",
            text,
            re.S,
        )
        assert match is not None, "the delivery upload step must exist"
        body = match.group(1)
        assert "steps.detect.outputs.bundle_present == 'true'" in body, (
            "the upload must be gated on the detection step's output"
        )
        assert "github.event_name == 'pull_request'" in body, (
            "only the pull_request path delivers"
        )
        assert "if-no-files-found: error" in body
        assert "name: attested-bundle" in body

    def test_the_action_passes_the_expect_head_door(self):
        # P4-1 wiring: the composite action's verify step binds the door
        # itself, not only the report-side binding_check.
        text = _action_text()
        assert '--expect-head "$PAA_EXPECTED_HEAD"' in text, (
            "the verify door must receive the expected head (A-009's "
            "verifier-side half)"
        )
        assert "PAA_EXPECTED_HEAD: ${{ inputs.expected_head }}" in text

    def test_the_only_secret_is_the_trust_material(self):
        text = _trusted_wf_text()
        secrets = re.findall(r"secrets\.([A-Z0-9_]+)", text)
        assert secrets == ["ATTEST_SIGNER_PUBLIC_KEY_B64"], (
            f"the trusted gate carries only the trust material, got {secrets}"
        )


def _workflow_jobs(text: str) -> dict[str, str]:
    """Extract top-level job blocks under ``jobs:`` using 2-space YAML indentation.

    Fail-closed. Under ``jobs:``, every non-blank, non-comment line indented by
    exactly two spaces is a job header (a block scalar is indented deeper than
    its key), so a header the pattern does not recognise raises rather than
    being skipped: a silently dropped job is a job whose missing
    ``timeout-minutes`` nobody checks.
    """
    match = re.search(r"^jobs:\s*(?:#.*)?\n((?:(?:[ \t]+.*|#.*)?\n)*)", text, re.M)
    if match is None:
        return {}
    block = match.group(1)
    jobs: dict[str, str] = {}
    current_id: str | None = None
    current_lines: list[str] = []
    for line in block.splitlines():
        stripped = line.lstrip(" ")
        indented_exactly_two = line.startswith("  ") and not line.startswith("   ")
        is_header_line = (
            indented_exactly_two and bool(stripped) and not stripped.startswith("#")
        )
        if is_header_line:
            job_header = re.match(r"^  ([A-Za-z0-9_-]+):\s*(?:#.*)?$", line)
            if job_header is None:
                raise AssertionError(
                    f"unrecognised job header under jobs: {line!r} — a job the "
                    "timeout lock cannot name is a job it cannot check"
                )
            if current_id is not None:
                jobs[current_id] = "\n".join(current_lines)
            current_id = job_header.group(1)
            current_lines = []
        elif current_id is not None:
            current_lines.append(line)
    if current_id is not None:
        jobs[current_id] = "\n".join(current_lines)
    return jobs


def _job_timeout_minutes(body: str) -> int | None:
    """The job-level ``timeout-minutes`` of one job body, or ``None`` if it declares none.

    Four spaces of indentation is the job level. A step's own ``timeout-minutes``
    sits deeper and must not stand in for it.
    """
    timeout_match = re.search(r"^    timeout-minutes:\s*(\d+)\s*(?:#.*)?$", body, re.M)
    return int(timeout_match.group(1)) if timeout_match is not None else None


class TestWorkflowJobTimeouts:
    """Every job across ``.github/workflows/*.{yml,yaml}`` declares ``timeout-minutes``."""

    def test_every_workflow_job_declares_timeout_minutes(self):
        workflows_dir = REPO_ROOT / ".github" / "workflows"
        workflows = sorted(
            p for pattern in ("*.yml", "*.yaml") for p in workflows_dir.glob(pattern)
        )
        assert workflows, "expected at least one workflow file"
        missing: list[str] = []
        seen_jobs = 0
        for wf in workflows:
            jobs = _workflow_jobs(wf.read_text(encoding="utf-8"))
            assert jobs, f"{wf.name}: failed to parse any jobs under jobs:"
            for job_id, body in jobs.items():
                seen_jobs += 1
                minutes = _job_timeout_minutes(body)
                if minutes is None or minutes <= 0:
                    missing.append(f"{wf.name}:{job_id}")
        assert seen_jobs > 0
        assert not missing, (
            "workflow jobs with no positive timeout-minutes (GitHub's default is "
            f"360 minutes): {missing}"
        )


_SYNTHETIC_WORKFLOW = """\
name: synthetic

jobs:
  # a comment at column 0 inside the block must not end it
  alpha:  # a trailing comment on the header must still start the job
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: sleep 1
        timeout-minutes: 1

  beta:
    runs-on: ubuntu-latest
    steps:
      - run: sleep 1
        timeout-minutes: 1
"""


class TestTheJobParserIsFailClosed:
    """The timeout lock is only as complete as ``_workflow_jobs``: no job drops silently."""

    def test_a_trailing_comment_on_a_header_still_starts_its_job(self):
        assert list(_workflow_jobs(_SYNTHETIC_WORKFLOW)) == ["alpha", "beta"]

    def test_a_step_timeout_does_not_stand_in_for_the_job_one(self):
        jobs = _workflow_jobs(_SYNTHETIC_WORKFLOW)
        assert _job_timeout_minutes(jobs["alpha"]) == 5
        assert _job_timeout_minutes(jobs["beta"]) is None

    def test_an_unrecognised_job_header_raises_instead_of_dropping_the_job(self):
        text = (
            "jobs:\n"
            "  ok-job_1:\n"
            "    uses: ./.github/workflows/reusable.yml\n"
            "  not.a.job.id:\n"
            "    uses: ./.github/workflows/reusable.yml\n"
        )
        with pytest.raises(AssertionError, match="not\\.a\\.job\\.id"):
            _workflow_jobs(text)


DEPLOY_WF = REPO_ROOT / ".github" / "workflows" / "deploy.yml"


class TestDeployDockerBuildRetry:
    """Issue #359: deploy.yml image builds must carry the retry() loop.

    ci.yml's embed-image job wraps both ``docker build`` invocations in a
    5-attempt ``retry()`` loop with growing backoff to cover transient
    base-image pull failures. deploy.yml builds the same two Dockerfiles and
    must follow the exact same convention.
    """

    BUILD_STEPS = (
        "build the base runtime image",
        "build the embed image",
    )

    def test_every_deploy_docker_build_step_is_wrapped_in_retry(self):
        from tests.ci.test_action_steps import _step_run_block

        text = DEPLOY_WF.read_text(encoding="utf-8")
        for step_name in self.BUILD_STEPS:
            block = _step_run_block(text, step_name)
            assert "retry()" in block, (
                f"deploy.yml step {step_name!r} must define retry()"
            )
            assert 'if [ "$attempt" -ge 5 ]; then' in block, (
                f"deploy.yml step {step_name!r} must retry up to 5 attempts"
            )
            assert "sleep $((attempt * 10))" in block, (
                f"deploy.yml step {step_name!r} must use growing backoff"
            )
            assert re.search(r"^\s*retry docker build\b", block, re.M), (
                f"deploy.yml step {step_name!r} must invoke 'retry docker build'"
            )
            assert not re.search(r"^\s*docker build\b", block, re.M), (
                f"deploy.yml step {step_name!r} must not call bare 'docker build'"
            )

    def test_no_bare_docker_build_anywhere_in_deploy_workflow(self):
        code = _code_text(DEPLOY_WF)
        build_lines = [
            line.strip()
            for line in code.splitlines()
            if re.search(r"\bdocker\s+build\b", line)
        ]
        assert build_lines, "expected docker build invocations in deploy.yml"
        bare = [
            line for line in build_lines
            if not re.search(r"\bretry\s+docker\s+build\b", line)
        ]
        assert not bare, (
            f"deploy.yml contains bare 'docker build' invocation(s) without retry: {bare}"
        )

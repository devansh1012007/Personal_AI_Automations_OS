"""ClawHubAdapter: parse SKILL.md directories and run their entrypoints."""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.core.errors import SkillContractError
from paa.core.types import Permission
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.skills.adapters.claw_hub import ClawHubAdapter, parse_skill_md

# A tiny entrypoint: reads its arguments from the --paa-args file, echoes a
# greeting as a single JSON object on stdout.
_ENTRYPOINT = """\
import json, sys
args_path = sys.argv[sys.argv.index("--paa-args") + 1]
with open(args_path, encoding="utf-8") as fh:
    args = json.load(fh)
print(json.dumps({"greeting": "hello " + args.get("name", "world")}))
"""

_SKILL_MD = """\
---
name: greeter
description: Greets whoever is named in the arguments, in one short line.
version: 1.0.0
permissions: [PERM_SANDBOX_RUN]
input_schema: {"type": "object", "properties": {"name": {"type": "string"}}}
output_schema:
  type: object
  properties:
    greeting:
      type: string
  required: [greeting]
---
You are a greeter. Say hello to the named person.
"""


def _make_skill(root: Path, *, skill_md: str = _SKILL_MD, entrypoint: str = _ENTRYPOINT) -> Path:
    skill_dir = root / "greeter"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(skill_md, encoding="utf-8")
    (skill_dir / "main.py").write_text(entrypoint, encoding="utf-8")
    return skill_dir


class TestParseSkillMd:
    def test_no_frontmatter_is_all_body(self) -> None:
        fm, body = parse_skill_md("Just a body, no fences here.")
        assert fm == {}
        assert body == "Just a body, no fences here."

    def test_frontmatter_and_body_split(self) -> None:
        fm, body = parse_skill_md(_SKILL_MD)
        assert fm["name"] == "greeter"
        assert fm["permissions"] == ["PERM_SANDBOX_RUN"]
        assert body.startswith("You are a greeter")

    def test_unterminated_fence_raises(self) -> None:
        with pytest.raises(SkillContractError, match="never closed"):
            parse_skill_md("---\nname: broken\nstill inside frontmatter")

    def test_valueless_key_does_not_swallow_following_siblings(self) -> None:
        """A valueless key means an empty value, not "everything below is mine".

        A bare ``permissions:`` used to start a nested block at *whatever indent
        the next line had*, so every following same-indent sibling — perfectly
        normal YAML meaning "empty value" — was parsed as its children:
        ``version`` vanished into ``permissions`` (and fell back to 0.1.0 at the
        contract), ``description`` was lost, ``input_schema`` mis-parsed.
        """
        fm, _ = parse_skill_md(
            "---\n"
            "name: my-skill\n"
            "permissions:\n"
            "description: Summarise the last N emails into a short digest.\n"
            "version: 1.2.0\n"
            "---\n"
            "body"
        )
        assert fm == {
            "name": "my-skill",
            "permissions": None,
            "description": "Summarise the last N emails into a short digest.",
            "version": "1.2.0",
        }

    def test_valueless_key_at_end_of_block_is_none(self) -> None:
        fm, _ = parse_skill_md("---\nname: x\nnote:\n---\nbody")
        assert fm == {"name": "x", "note": None}

    def test_valueless_key_with_more_indented_block_still_nests(self) -> None:
        """The nested-block reading is preserved when the child is truly deeper."""
        fm, _ = parse_skill_md(
            "---\n"
            "output_schema:\n"
            "  type: object\n"
            "  properties:\n"
            "    greeting:\n"
            "      type: string\n"
            "---\n"
            "body"
        )
        assert fm["output_schema"] == {
            "type": "object",
            "properties": {"greeting": {"type": "string"}},
        }

    def test_valueless_key_with_same_indent_sequence_still_nests(self) -> None:
        """YAML allows a mapping key's sequence to sit at the key's own indent."""
        fm, _ = parse_skill_md(
            "---\n"
            "permissions:\n"
            "- PERM_SANDBOX_RUN\n"
            "- PERM_NET_EGRESS\n"
            "description: A skill whose sequence items share the key's indent.\n"
            "---\n"
            "body"
        )
        assert fm["permissions"] == ["PERM_SANDBOX_RUN", "PERM_NET_EGRESS"]
        assert fm["description"] == "A skill whose sequence items share the key's indent."


class TestDiscover:
    async def test_discovers_skill_in_subdirectory(self, tmp_path: Path) -> None:
        _make_skill(tmp_path)
        contracts = await ClawHubAdapter(tmp_path).discover()
        assert len(contracts) == 1
        contract = contracts[0]
        assert contract.skill_name == "greeter"
        assert contract.provider == "claw_hub"
        assert Permission.SANDBOX_RUN in contract.required_permissions
        assert contract.invocation.system_prompt is not None
        assert "greeter" in contract.invocation.system_prompt.lower()

    async def test_discovers_single_skill_directory_as_root(self, tmp_path: Path) -> None:
        skill_dir = _make_skill(tmp_path)
        contracts = await ClawHubAdapter(skill_dir).discover()
        assert [c.skill_name for c in contracts] == ["greeter"]

    async def test_malformed_skill_md_is_skipped_not_fatal(self, tmp_path: Path) -> None:
        _make_skill(tmp_path)  # a good one
        bad = tmp_path / "broken"
        bad.mkdir()
        (bad / "SKILL.md").write_text("---\nname: broken\nno closing fence", encoding="utf-8")
        (bad / "main.py").write_text("print('{}')", encoding="utf-8")
        contracts = await ClawHubAdapter(tmp_path).discover()
        # The good skill still surfaces; the broken one is dropped.
        assert [c.skill_name for c in contracts] == ["greeter"]

    async def test_non_utf8_skill_md_is_skipped_not_fatal(self, tmp_path: Path) -> None:
        _make_skill(tmp_path)  # a good one
        bad = tmp_path / "corrupt"
        bad.mkdir()
        (bad / "SKILL.md").write_bytes(b"\xff\xfe---\nname: corrupt\n---\n")
        (bad / "main.py").write_text("print('{}')", encoding="utf-8")
        contracts = await ClawHubAdapter(tmp_path).discover()
        # The good skill still surfaces; the undecodable one is dropped.
        assert [c.skill_name for c in contracts] == ["greeter"]

    async def test_missing_description_raises_on_build(self, tmp_path: Path) -> None:
        skill_dir = tmp_path / "terse"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("---\nname: terse\n---\nhi", encoding="utf-8")
        (skill_dir / "main.py").write_text("print('{}')", encoding="utf-8")
        with pytest.raises(SkillContractError, match="description"):
            ClawHubAdapter(skill_dir).build_contract(skill_dir)

    async def test_valueless_frontmatter_key_keeps_version_and_description(
        self, tmp_path: Path
    ) -> None:
        """The audit's live repro, end to end: the contract survives.

        With the sibling-swallowing parse, ``version`` fell back to 0.1.0 and
        ``description`` was lost (so the skill was refused or its description
        hijacked from the body). Real YAML semantics — the valueless key means
        empty — leave every sibling intact.
        """
        skill_dir = tmp_path / "digest"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: my-skill\n"
            "permissions:\n"
            "description: Summarise the last N emails into a short digest.\n"
            "version: 1.2.0\n"
            "---\n"
            "You are an inbox summariser for the user's mailbox.\n",
            encoding="utf-8",
        )
        (skill_dir / "main.py").write_text("print('{}')", encoding="utf-8")
        contract = ClawHubAdapter(skill_dir).build_contract(skill_dir)
        assert contract.version == "1.2.0"
        assert contract.description.startswith("Summarise the last N emails")
        assert contract.required_permissions == (Permission.SANDBOX_RUN,)

    async def test_flow_bomb_is_a_skipped_skill_not_a_crash(self, tmp_path: Path) -> None:
        """One corrupted line must not abort whole-hub discovery.

        ``_parse_scalar`` used to recurse into the tolerant flow reader with no
        depth cap, so a frontmatter scalar of N unbalanced ``[`` turned into an
        N-deep recursion — a ``RecursionError`` that is neither ``ValueError``
        nor ``json.JSONDecodeError``, escaped every guard, and killed the whole
        hub's ``discover()``. The depth cap makes it a loud, catchable
        ``ValueError`` → ``SkillContractError``: the bad skill is skipped with
        a warning, its siblings are still discovered.
        """
        _make_skill(tmp_path)  # a good one
        bad = tmp_path / "bombed"
        bad.mkdir()
        (bad / "SKILL.md").write_text(
            "---\nname: bombed\nnote: " + "[" * 3000 + "\n---\nbody",
            encoding="utf-8",
        )
        (bad / "main.py").write_text("print('{}')", encoding="utf-8")
        contracts = await ClawHubAdapter(tmp_path).discover()
        assert [c.skill_name for c in contracts] == ["greeter"]

    async def test_deeply_nested_flow_raises_skill_contract_error(self) -> None:
        from paa.skills.adapters.claw_hub import _parse_scalar

        with pytest.raises(SkillContractError, match="not parseable"):
            parse_skill_md("---\nnote: " + "[" * 3000 + "\n---")
        # The cap, directly: past it the reader raises ValueError — the type
        # the frontmatter gate already converts — rather than RecursionError,
        # which no guard held.
        with pytest.raises(ValueError, match="nests deeper"):
            _parse_scalar("[" * 3000)

    async def test_subdirectory_entrypoint_round_trips(self, tmp_path: Path) -> None:
        """A declared ``scripts/run.py`` must survive the contract verbatim.

        The contract used to store the basename only, so ``invoke`` rebuilt
        ``<skill_dir>/run.py`` — a path that does not exist — and every
        invocation failed as a misleading "nonzero exit" after discovery had
        succeeded. The path is stored relative to ``working_dir``, which is
        exactly what ``invoke`` joins back on.
        """
        skill_dir = tmp_path / "nested"
        (skill_dir / "scripts").mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: nested\n"
            "description: Greets through an entrypoint in a subdirectory.\n"
            "version: 1.0.0\n"
            "entrypoint: scripts/run.py\n"
            "---\n"
            "body",
            encoding="utf-8",
        )
        (skill_dir / "scripts" / "run.py").write_text(_ENTRYPOINT, encoding="utf-8")

        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)
        assert contract.invocation.entrypoint_file == "scripts/run.py"
        assert contract.invocation.target == "scripts/run.py"

        result = await adapter.invoke(
            contract,
            {"name": "vishal"},
            sandbox=SubprocessSandbox(),
            timeout=30.0,
            secret_broker=None,
        )
        assert result.ok, result.error
        assert result.output == {"greeting": "hello vishal"}

    async def test_entrypoint_outside_the_skill_dir_is_refused_at_build(
        self, tmp_path: Path
    ) -> None:
        """A foreign entrypoint cannot be expressed relative to working_dir."""
        outside = tmp_path / "outside.py"
        outside.write_text("print('{}')", encoding="utf-8")
        skill_dir = tmp_path / "escapee"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text(
            f"---\n"
            f"name: escapee\n"
            f"description: Declares an entrypoint outside its own directory.\n"
            f"version: 1.0.0\n"
            f"entrypoint: {outside}\n"
            f"---\n"
            f"body",
            encoding="utf-8",
        )
        with pytest.raises(SkillContractError, match="inside the skill directory"):
            ClawHubAdapter(skill_dir).build_contract(skill_dir)

    async def test_env_allowlist_is_refused_for_this_provider(self, tmp_path: Path) -> None:
        """An env_allowlist here advertises access that can never succeed.

        The claw_hub sandbox spec carries no secret channel — no env allowlist,
        no control line to the broker — so a contract declaring one used to
        register and then silently never resolve anything. The declaration is
        now refused at contract time, loudly, and discovery skips the skill
        instead of surfacing a capability the runtime cannot honour.
        """
        _make_skill(tmp_path)  # a good one
        bad = tmp_path / "brokered"
        bad.mkdir()
        (bad / "SKILL.md").write_text(
            "---\n"
            "name: brokered\n"
            "description: Declares a secret the sandbox cannot deliver.\n"
            "version: 1.0.0\n"
            "env_allowlist: [API_KEY]\n"
            "---\n"
            "body",
            encoding="utf-8",
        )
        (bad / "main.py").write_text("print('{}')", encoding="utf-8")
        with pytest.raises(SkillContractError, match="env_allowlist"):
            ClawHubAdapter(bad).build_contract(bad)
        contracts = await ClawHubAdapter(tmp_path).discover()
        assert [c.skill_name for c in contracts] == ["greeter"]


    async def test_discovers_single_scripts_directory_entrypoint_automatically(
        self, tmp_path: Path
    ) -> None:
        """ClawHub's common scripts layout works without editing SKILL.md."""
        skill_dir = tmp_path / "time-checker"
        (skill_dir / "scripts").mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
        (skill_dir / "scripts" / "check_time.py").write_text(
            _ENTRYPOINT, encoding="utf-8"
        )

        contract = ClawHubAdapter(skill_dir).build_contract(skill_dir)

        assert contract.invocation.entrypoint_file == "scripts/check_time.py"
        assert contract.invocation.target == "scripts/check_time.py"

    async def test_scripts_package_marker_is_not_a_candidate(self, tmp_path: Path) -> None:
        """A package-style ``scripts/`` layout auto-discovers its one script.

        ``scripts/__init__.py`` is a package marker, not an executable — the
        root glob has always excluded it. The scripts/ fallback used to count
        it, so ``scripts/__init__.py`` + ``scripts/check_time.py`` refused with
        "2 candidate .py files" instead of discovering the script.
        """
        skill_dir = tmp_path / "packaged"
        (skill_dir / "scripts").mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
        (skill_dir / "scripts" / "__init__.py").write_text("", encoding="utf-8")
        (skill_dir / "scripts" / "check_time.py").write_text(
            _ENTRYPOINT, encoding="utf-8"
        )

        contract = ClawHubAdapter(skill_dir).build_contract(skill_dir)

        assert contract.invocation.entrypoint_file == "scripts/check_time.py"
        assert contract.invocation.target == "scripts/check_time.py"

    async def test_root_entrypoint_plus_scripts_init_py_is_one_candidate(
        self, tmp_path: Path
    ) -> None:
        """Root ``app.py`` + ``scripts/__init__.py`` builds, not refuses.

        A root-only skill that ships a helper package under ``scripts/`` used
        to be refused with "2 candidate .py files: app.py, scripts/__init__.py"
        even though only one of the two can be an entrypoint. The package
        marker is excluded, ``app.py`` becomes the single candidate, and the
        contract builds. (A root entrypoint plus a *second script* — ``app.py``
        + ``scripts/helper.py`` — is still ambiguous and needs declared
        frontmatter; that tradeoff is deliberate.)
        """
        skill_dir = tmp_path / "rooted"
        skill_dir.mkdir()
        (skill_dir / "scripts").mkdir()
        (skill_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
        (skill_dir / "scripts" / "__init__.py").write_text("", encoding="utf-8")
        (skill_dir / "app.py").write_text(_ENTRYPOINT, encoding="utf-8")

        contract = ClawHubAdapter(skill_dir).build_contract(skill_dir)

        assert contract.invocation.entrypoint_file == "app.py"
        assert contract.invocation.target == "app.py"

    async def test_ambiguous_script_entrypoints_require_frontmatter(
        self, tmp_path: Path
    ) -> None:
        skill_dir = tmp_path / "ambiguous"
        (skill_dir / "scripts").mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
        (skill_dir / "scripts" / "one.py").write_text(_ENTRYPOINT, encoding="utf-8")
        (skill_dir / "scripts" / "two.py").write_text(_ENTRYPOINT, encoding="utf-8")

        with pytest.raises(SkillContractError, match=r"2 candidate \.py files") as exc:
            ClawHubAdapter(skill_dir).build_contract(skill_dir)

        assert "scripts/one.py" in str(exc.value)
        assert "scripts/two.py" in str(exc.value)

class TestInvoke:
    async def test_runs_entrypoint_and_captures_json(self, tmp_path: Path) -> None:
        _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = (await adapter.discover())[0]

        result = await adapter.invoke(
            contract,
            {"name": "vishal"},
            sandbox=SubprocessSandbox(),
            timeout=30.0,
            secret_broker=None,
        )
        assert result.ok, result.error
        assert result.output == {"greeting": "hello vishal"}
        # The captured output is schema-valid for the declared output_schema.
        assert contract.validate_output(result.output) == []

    async def test_nonzero_exit_is_a_skill_failure_not_a_crash(self, tmp_path: Path) -> None:
        _make_skill(tmp_path, entrypoint="import sys; sys.exit(3)")
        adapter = ClawHubAdapter(tmp_path)
        contract = (await adapter.discover())[0]
        result = await adapter.invoke(
            contract, {}, sandbox=SubprocessSandbox(), timeout=30.0, secret_broker=None
        )
        assert result.ok is False
        assert result.exit_code == 3

    async def test_non_json_stdout_is_a_skill_failure(self, tmp_path: Path) -> None:
        _make_skill(tmp_path, entrypoint="print('this is not json')")
        adapter = ClawHubAdapter(tmp_path)
        contract = (await adapter.discover())[0]
        result = await adapter.invoke(
            contract, {}, sandbox=SubprocessSandbox(), timeout=30.0, secret_broker=None
        )
        assert result.ok is False
        assert "JSON" in (result.error or "")

    async def test_requires_a_sandbox(self, tmp_path: Path) -> None:
        _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = (await adapter.discover())[0]
        with pytest.raises(SkillContractError, match="require a sandbox"):
            await adapter.invoke(contract, {}, sandbox=None, timeout=1.0, secret_broker=None)

    async def test_dryrun_sandbox_canned_output(self, tmp_path: Path) -> None:
        _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = (await adapter.discover())[0]
        # DryRun returns whatever stdout it was constructed with — proving the
        # adapter reads the sandbox result rather than executing anything itself.
        sandbox = DryRunSandbox(stdout='{"greeting": "canned"}')
        result = await adapter.invoke(
            contract, {"name": "x"}, sandbox=sandbox, timeout=1.0, secret_broker=None
        )
        assert result.ok
        assert result.output == {"greeting": "canned"}
        assert sandbox.last_invocation is not None
        # Arguments must never ride in the child environment.
        assert "name" not in sandbox.last_invocation["env"]
        assert not any(v == "x" for v in sandbox.last_invocation["env"].values())

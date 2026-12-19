"""The marketplace adapter — the fourth modality, wired (PLAN:marketplace-adapter).

What this suite pins, each against the behaviour the plan promised:

* **selection** — ``discover`` walks the installed layout
  ``installed/<name>/<version>/`` and picks the highest *semver* per
  skill; lexical order would pick ``1.9.0`` over ``1.10.0``, so the
  ordering key is the numeric triple.
* **provenance re-stamp** — a discovered contract carries
  ``provider="marketplace"`` (the value the contract vocabulary and the
  schema CHECK always admitted; until now nothing produced it) and the
  staged ``source_uri``, both re-validated through
  :meth:`SkillContract.parse` — the round trip the activation flow's
  name rule already used, so a corrupt tree still refuses loudly.
* **layout-name rule** — the staged *name* segment wins over the
  SKILL.md's own name when they disagree, mirroring
  ``ChatExtensionSurface._activate_staged``'s rule (the dir-name
  fallback would otherwise register under the *version* segment).
* **tolerance** — one broken staging (no SKILL.md, or unparseable) is
  skipped with a warning, never hides its siblings; a missing root
  fails off to ``[]`` (a fresh ``PAA_HOME`` has no ``installed/``).
* **delegation** — ``invoke`` runs the staged entrypoint under the real
  ``SubprocessSandbox`` with the claw mount contract (read-only skill
  dir, ``--paa-args`` JSON delivery), which is the same mechanic the
  installer's smoke gate pinned.
* **end-to-end dispatch** — a marketplace contract registered in a real
  ``SkillRegistry`` and dispatched through the USA authorizes, invokes,
  schema-validates and adjusts reliability like every other provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.core.types import PermissionMode
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.skills.adapters.marketplace import MarketplaceAdapter
from paa.skills.contracts import SkillContract
from paa.skills.registry import SkillRegistry
from paa.skills.usa import UnifiedSkillAdapter
from paa.storage.relational.database import Database

_ENTRYPOINT = """\
import json, sys

args = {}
argv = sys.argv[1:]
for i, a in enumerate(argv):
    if a == "--paa-args" and i + 1 < len(argv):
        with open(argv[i + 1], encoding="utf-8") as fh:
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


def _stage(
    installed_root: Path,
    name: str,
    version: str,
    *,
    skill_md: str = _SKILL_MD,
    entrypoint: str = _ENTRYPOINT,
) -> Path:
    """Write one staged package directory: ``installed/<name>/<version>/``."""
    staged = installed_root / name / version
    staged.mkdir(parents=True, exist_ok=True)
    (staged / "SKILL.md").write_text(skill_md, encoding="utf-8")
    (staged / "main.py").write_text(entrypoint, encoding="utf-8")
    return staged


@pytest.fixture
def installed_root(tmp_path: Path) -> Path:
    root = tmp_path / "home" / "skills" / "installed"
    root.mkdir(parents=True)
    return root


class TestDiscover:
    async def test_latest_semver_wins_over_lexical(self, installed_root: Path) -> None:
        _stage(installed_root, "greeter", "1.9.0")
        _stage(installed_root, "greeter", "1.10.0")
        adapter = MarketplaceAdapter(installed_root)
        contracts = await adapter.discover()
        assert [c.skill_name for c in contracts] == ["greeter"]
        assert contracts[0].version == "1.10.0"

    async def test_stable_release_outranks_its_prerelease(self, installed_root: Path) -> None:
        _stage(installed_root, "greeter", "1.0.0-rc.1")
        _stage(installed_root, "greeter", "1.0.0")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        assert contract.version == "1.0.0"

    async def test_prerelease_numeric_identifiers_compare_numerically(
        self, installed_root: Path
    ) -> None:
        _stage(installed_root, "greeter", "1.0.0-alpha.2")
        _stage(installed_root, "greeter", "1.0.0-alpha.10")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        assert contract.version == "1.0.0-alpha.10"

    async def test_contract_carries_marketplace_provider_and_source_uri(
        self, installed_root: Path
    ) -> None:
        staged = _stage(installed_root, "greeter", "1.0.0")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        assert contract.provider == "marketplace"
        assert contract.source_uri == staged.resolve().as_uri()
        # The provenance label is registry-legal end to end: the same
        # round trip activation uses (parse) accepts it, and the DB CHECK
        # admits the value.
        round_tripped = SkillContract.parse(contract.model_dump())
        assert round_tripped.provider == "marketplace"

    async def test_layout_name_segment_wins_over_skill_md_name(self, installed_root: Path) -> None:
        _stage(installed_root, "installed-name", "2.0.0")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        assert contract.skill_name == "installed-name"

    async def test_broken_staging_is_skipped_not_fatal(self, installed_root: Path) -> None:
        _stage(installed_root, "greeter", "1.0.0")
        broken = installed_root / "broken" / "1.0.0"
        broken.mkdir(parents=True)
        (broken / "main.py").write_text(_ENTRYPOINT, encoding="utf-8")  # no SKILL.md
        adapter = MarketplaceAdapter(installed_root)
        contracts = await adapter.discover()
        assert [c.skill_name for c in contracts] == ["greeter"]

    async def test_missing_root_fails_off_to_empty(self, tmp_path: Path) -> None:
        adapter = MarketplaceAdapter(tmp_path / "no" / "such" / "root")
        assert await adapter.discover() == []

    async def test_scratch_dirs_are_not_staged_packages(self, installed_root: Path) -> None:
        _stage(installed_root, "greeter", "1.0.0")
        # The claw invoke's writable workspaces land dot-prefixed beside the
        # staged tree; discovery must not mistake one for a package.
        scratch = installed_root / ".paa_run_deadbeef"
        scratch.mkdir()
        (scratch / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        assert contract.skill_name == "greeter"


class TestInvoke:
    async def test_invoke_runs_staged_entrypoint_under_sandbox(self, installed_root: Path) -> None:
        _stage(installed_root, "greeter", "1.0.0")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        result = await adapter.invoke(
            contract,
            {"name": "marketplace"},
            sandbox=SubprocessSandbox(),
            timeout=30.0,
        )
        assert result.ok, result.error
        assert result.output == {"greeting": "hello marketplace"}
        assert result.exit_code == 0

    async def test_invoke_without_sandbox_refuses(self, installed_root: Path) -> None:
        _stage(installed_root, "greeter", "1.0.0")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        with pytest.raises(Exception, match="sandbox"):
            await adapter.invoke(contract, {}, sandbox=None, timeout=None)


class TestDispatchThroughUSA:
    async def test_marketplace_contract_dispatches_end_to_end(
        self, installed_root: Path, db: Database
    ) -> None:
        """The gap this plan closed: a marketplace contract dispatches.

        Registers the discovered contract in a real ``SkillRegistry``, hands
        the USA the adapter, and asserts the full state machine: authorize
        (SANDBOX_RUN granted under AUTO), invoke under the real sandbox,
        schema-validate the JSON output, and adjust reliability upward.
        """
        _stage(installed_root, "greeter", "1.0.0")
        adapter = MarketplaceAdapter(installed_root)
        (contract,) = await adapter.discover()
        registry = SkillRegistry(db)
        await registry.register(contract)
        usa = UnifiedSkillAdapter(registry, [adapter])

        result = await usa.dispatch(
            "greeter",
            {"name": "usa"},
            mode=PermissionMode.AUTO,
            sandbox=SubprocessSandbox(),
        )
        assert result.ok, result.error
        assert result.output_valid
        assert result.output == {"greeting": "hello usa"}
        assert result.adapter == "marketplace"

        stored = await registry.get("greeter")
        assert stored is not None
        assert stored.provider == "marketplace"
        # Discovered contracts start at the 1.0 default (claw discovery never
        # sets reliability_weight), and the registry clamps nudges to [0, 1],
        # so a clean run keeps the ceiling: the clamp, not a lost signal.
        assert stored.reliability_weight == pytest.approx(1.0)


class TestRegistryIntegration:
    def test_builtin_factory_resolves(self) -> None:
        from paa.skills.adapters.registry import adapter_for

        factory = adapter_for("marketplace")
        assert factory is MarketplaceAdapter
        instance = factory("/tmp/no-such-installed-root")
        assert instance.provider == "marketplace"

    def test_duplicate_registration_still_refuses(self) -> None:
        from paa.core.errors import PaaError
        from paa.skills.adapters.registry import register_adapter

        with pytest.raises(PaaError, match="already registered"):
            register_adapter("marketplace", lambda *a: None)  # type: ignore[arg-type,return-value]

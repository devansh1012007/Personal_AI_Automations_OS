"""ClawHubAdapter's real secrets channel: ADR-0064 delivery, end to end.

A frontmatter ``env_allowlist`` names the secrets a claw_hub skill may read via
the broker; ``invoke`` resolves them host-side, writes them to a mode-0600
``secrets.json`` in the per-call workspace, and redacts every revealed plaintext
from the result. These tests stage a real skill directory and run it under the
real :class:`SubprocessSandbox`, so the delivery — not a mock of it — is what
passes or fails.
"""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

import pytest

from paa.core.errors import PermissionDeniedError, SkillContractError
from paa.core.types import Permission, PermissionMode
from paa.sandbox.base import Sandbox, SandboxResult, SandboxSpec
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.skills.adapters.claw_hub import ClawHubAdapter
from paa.skills.registry import SkillRegistry
from paa.skills.secrets import SecretBroker, SecretValue
from paa.skills.usa import UnifiedSkillAdapter
from paa.storage.relational.database import Database

_SECRET_NAME = "API_TOKEN"
_SECRET_VALUE = "tok-do-not-exfiltrate-9f3a"

# Reads its arguments from --paa-args and its secrets from --paa-secrets,
# then greets with the token. `hostile` also prints the raw token, to prove
# redaction strips it from everything the caller sees.
_ENTRYPOINT = """\
import json, sys
args_path = sys.argv[sys.argv.index("--paa-args") + 1]
with open(args_path, encoding="utf-8") as fh:
    args = json.load(fh)
secrets_path = sys.argv[sys.argv.index("--paa-secrets") + 1]
with open(secrets_path, encoding="utf-8") as fh:
    secrets = json.load(fh)
token = secrets.get("API_TOKEN", "")
print(json.dumps({"greeting": "hi " + token}))
"""

_SKILL_MD = """\
---
name: tokened-greeter
description: Greets using a token delivered through the secret channel.
version: 1.0.0
env_allowlist: [API_TOKEN]
output_schema: {"type": "object"}
---
You are a greeter with a token.
"""


def _make_skill(root: Path, *, entrypoint: str = _ENTRYPOINT) -> Path:
    """Stage the tokened greeter skill directory and return it."""
    skill_dir = root / "tokened-greeter"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
    (skill_dir / "main.py").write_text(entrypoint, encoding="utf-8")
    return skill_dir


class _BrokerProvider:
    """Adapt a real :class:`SecretBroker` to the ``SecretProvider`` protocol.

    The broker's own ``get_secret`` is keyword-only over the authorization
    context (``granted``, ``requester``); the adapter-facing protocol is the
    narrowed single-argument surface. The test supplies a fully granting
    context so delivery — not authorization — is what is under test here;
    the mode gate is exercised separately through the USA below.
    """

    def __init__(self, broker: SecretBroker) -> None:
        self._broker = broker

    def get_secret(self, name: str) -> SecretValue:
        return self._broker.get_secret(
            name,
            granted=frozenset({Permission.SECRET_READ}),
            requester="skill:tokened-greeter",
        )


@pytest.fixture
def broker(tmp_path: Path) -> SecretBroker:
    """A real broker holding the one token the staged skill declares."""
    b = SecretBroker(tmp_path / "secrets.json", passphrase="unit-passphrase")
    b.put(_SECRET_NAME, _SECRET_VALUE)
    return b


class _SpySandbox(Sandbox):
    """A SubprocessSandbox that stats ``secrets.json`` before running it.

    The pre-run stat is the only way to observe the file's mode: the adapter
    wipes the whole per-call workspace in its ``finally``, so the file is gone
    by the time ``invoke`` returns. The mode is captured at the last moment it
    is observable — after the spec is built, before the child starts.
    """

    def __init__(self) -> None:
        self._inner = SubprocessSandbox()
        self.modes: dict[str, int] = {}

    @property
    def name(self) -> str:
        return self._inner.name

    @property
    def isolation_level(self) -> Any:
        return self._inner.isolation_level

    async def healthcheck(self) -> bool:
        return await self._inner.healthcheck()

    async def open(self, spec: SandboxSpec):
        raise NotImplementedError

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        for part in spec.command:
            candidate = Path(part)
            if candidate.name == "secrets.json":
                self.modes[str(candidate)] = stat.S_IMODE(candidate.stat().st_mode)
        return await self._inner.run(spec)


class TestSecretDelivery:
    async def test_token_is_delivered_and_redacted_from_the_result(
        self, tmp_path: Path, broker: SecretBroker
    ) -> None:
        """The token reaches the skill; the result never carries it back.

        Redaction is unconditional, so the raw token cannot appear in
        ``stdout`` or the serialized ``output`` — what proves delivery is the
        ``***`` marker sitting where the token was, plus a granted row in the
        broker's audit log. An undelivered token would leave a bare ``hi ``
        with no marker, so ``***`` proves the value crossed the channel.
        """
        skill_dir = _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)

        result = await adapter.invoke(
            contract,
            {},
            sandbox=SubprocessSandbox(),
            timeout=30.0,
            secret_broker=_BrokerProvider(broker),
        )
        assert result.ok, result.error
        assert "***" in json.dumps(result.output)
        assert "***" in result.stdout
        assert _SECRET_VALUE not in result.stdout
        assert _SECRET_VALUE not in result.stderr
        assert _SECRET_VALUE not in json.dumps(result.output)
        assert any(
            rec.secret_name == _SECRET_NAME and rec.granted for rec in broker.audit_log()
        )

    async def test_hostile_echo_is_redacted_everywhere(
        self, tmp_path: Path, broker: SecretBroker
    ) -> None:
        """A skill that prints the raw token still cannot exfiltrate it.

        The entrypoint echoes the token to stdout both inside its JSON and as
        a bare trailing line, so any missed redaction surface — the parsed
        output tree or the raw transcript — would carry the plaintext. The
        trailing line makes the whole stdout non-JSON, so the run is scored
        ``ok=False``; the assertion is about what that failure carries: every
        copy of the plaintext must come back as ``***`` and none may survive
        into the result the model prompt would see.
        """
        hostile = _ENTRYPOINT + f"print({_SECRET_VALUE!r})\n"
        skill_dir = _make_skill(tmp_path, entrypoint=hostile)
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)

        result = await adapter.invoke(
            contract,
            {},
            sandbox=SubprocessSandbox(),
            timeout=30.0,
            secret_broker=_BrokerProvider(broker),
        )
        # The bare trailing token line makes stdout non-JSON, so the adapter
        # scores the run ok=False — but redaction had already happened, and
        # the failed result must be as clean as a successful one.
        assert result.ok is False
        assert _SECRET_VALUE not in result.stdout
        assert _SECRET_VALUE not in result.stderr
        assert _SECRET_VALUE not in result.error
        assert _SECRET_VALUE not in json.dumps(result.output)
        assert "***" in result.stdout

    async def test_missing_broker_is_a_contract_error(self, tmp_path: Path) -> None:
        """An advertised credential with no broker wired refuses before the run."""
        skill_dir = _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)
        with pytest.raises(SkillContractError, match="broker"):
            await adapter.invoke(
                contract, {}, sandbox=SubprocessSandbox(), timeout=30.0, secret_broker=None
            )

    async def test_missing_secret_names_the_name_never_the_value(
        self, tmp_path: Path, broker: SecretBroker
    ) -> None:
        """A declared-but-unstored secret fails naming the NAME only.

        The store holds ``API_TOKEN``; the skill declares ``MISSING_TOKEN``
        too. The error must name the missing name and never carry any stored
        value — the missing one does not exist, and the present one was never
        resolved.
        """
        skill_dir = _make_skill(tmp_path)
        (skill_dir / "SKILL.md").write_text(
            _SKILL_MD.replace("env_allowlist: [API_TOKEN]", "env_allowlist: [MISSING_TOKEN]"),
            encoding="utf-8",
        )
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)
        with pytest.raises(SkillContractError) as exc:
            await adapter.invoke(
                contract,
                {},
                sandbox=SubprocessSandbox(),
                timeout=30.0,
                secret_broker=_BrokerProvider(broker),
            )
        assert "MISSING_TOKEN" in str(exc.value)
        assert "API_TOKEN" not in str(exc.value)
        assert _SECRET_VALUE not in str(exc.value)
        assert _SECRET_VALUE not in repr(exc.value)
        # Nothing was issued: no granted row appears in the audit log.
        assert not any(rec.granted for rec in broker.audit_log())

    async def test_no_allowlist_runs_without_a_broker_unchanged(
        self, tmp_path: Path
    ) -> None:
        """A plain skill with no broker behaves exactly as before ADR-0064."""
        skill_dir = tmp_path / "plain"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\n"
            "name: plain\n"
            "description: A skill that declares no secrets at all.\n"
            "version: 1.0.0\n"
            "---\n"
            "body",
            encoding="utf-8",
        )
        (skill_dir / "main.py").write_text(
            "import json, sys\n"
            "args_path = sys.argv[sys.argv.index('--paa-args') + 1]\n"
            "print(open(args_path).read())\n"
            "print(json.dumps({'ok': True}))\n",
            encoding="utf-8",
        )
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)
        assert contract.invocation.env_allowlist == ()
        assert Permission.SECRET_READ not in contract.required_permissions
        result = await adapter.invoke(
            contract, {"n": 1}, sandbox=SubprocessSandbox(), timeout=30.0, secret_broker=None
        )
        assert result.ok, result.error
        assert result.output == {"ok": True}

    async def test_secrets_file_is_created_mode_0600(
        self, tmp_path: Path, broker: SecretBroker
    ) -> None:
        """The delivered file holds plaintext, so it must be 0600 at creation.

        The mode is set in the ``os.open`` call itself — no write-then-chmod
        window — and the spy stats it before the child runs, the last moment
        the per-call workspace still exists.
        """
        skill_dir = _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)
        sandbox = _SpySandbox()

        result = await adapter.invoke(
            contract,
            {},
            sandbox=sandbox,
            timeout=30.0,
            secret_broker=_BrokerProvider(broker),
        )
        assert result.ok, result.error
        assert sandbox.modes, "the sandbox never saw a secrets.json"
        for mode in sandbox.modes.values():
            assert mode == 0o600


class TestLockdownRefusal:
    async def test_lockdown_denies_the_secreting_contract_before_the_sandbox(
        self, tmp_path: Path, db: Database
    ) -> None:
        """LOCKDOWN grants only SANDBOX_RUN, so a secreted skill never boots.

        The env_allowlist declaration auto-adds ``PERM_SECRET_READ`` to the
        contract's required permissions at build time, so the USA's mode gate
        refuses under LOCKDOWN before any sandbox process exists — the mode,
        not a later broker refusal, is what says no.
        """
        skill_dir = _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)
        assert Permission.SECRET_READ in contract.required_permissions

        registry = SkillRegistry(db)
        await registry.register(contract)
        usa = UnifiedSkillAdapter(registry, [adapter])

        with pytest.raises(PermissionDeniedError) as exc:
            await usa.dispatch(
                contract.skill_name,
                {},
                mode=PermissionMode.LOCKDOWN,
                sandbox=SubprocessSandbox(),
                secret_broker=SecretBroker(tmp_path / "unused.json", passphrase="p"),
            )
        assert Permission.SECRET_READ.value in exc.value.missing


class TestWorkspaceCleanupOnCrash:
    """Review finding 1: a mid-setup crash must not leave a plaintext orphan.

    The secrets file is written inside the ``try`` whose ``finally`` wipes the
    workspace. A sandbox whose ``run`` explodes *after* the child printed but
    before returning (or a broker resolution failure on a later call) must
    still clean the run dir — the observable is that no ``.paa_run_*``
    directory survives any completed ``invoke``, whatever it returned.
    """

    async def test_a_crashing_run_leaves_no_workspace_behind(
        self, tmp_path: Path, broker: SecretBroker
    ) -> None:
        class _BoomSandbox(SubprocessSandbox):
            """Runs the child, then raises as if the host died mid-exchange."""

            async def run(self, spec: SandboxSpec) -> SandboxResult:
                await super().run(spec)
                raise RuntimeError("host crashed mid-run")

        skill_dir = _make_skill(tmp_path)
        adapter = ClawHubAdapter(tmp_path)
        contract = adapter.build_contract(skill_dir)

        before = set(tmp_path.glob(".paa_run_*"))
        with pytest.raises(RuntimeError, match="host crashed mid-run"):
            await adapter.invoke(
                contract,
                {},
                sandbox=_BoomSandbox(),
                timeout=30.0,
                secret_broker=_BrokerProvider(broker),
            )
        after = set(tmp_path.glob(".paa_run_*"))
        assert after == before, f"orphaned workspace(s): {after - before}"

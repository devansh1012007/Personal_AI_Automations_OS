"""UnifiedSkillAdapter: the RFC §8.2 state machine, end to end.

Covers the native fast path through discovery -> authorization -> invoke ->
secret proxy -> output validation -> reliability adjustment, with a real
SkillRegistry (the ``db`` fixture) and a real SecretBroker.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import structlog

from paa.core.errors import PermissionDeniedError, SkillContractError
from paa.core.types import Permission, PermissionMode
from paa.skills.adapters.native import NativeAdapter, NativeCallable
from paa.skills.contracts import SkillContract, SkillInvocation
from paa.skills.registry import SkillRegistry
from paa.skills.secrets import SecretBroker
from paa.skills.usa import UnifiedSkillAdapter
from paa.storage.relational.database import Database

_SECRET_NAME = "API_KEY"
_SECRET_VALUE = "s3cr3t-token-do-not-log"


def _native_contract(
    name: str,
    *,
    output_schema: dict[str, Any] | None = None,
    permissions: tuple[str, ...] = (),
    reliability: float = 0.5,
    risk: float = 0.2,
) -> SkillContract:
    return SkillContract(
        skill_name=name,
        provider="native",
        version="1.0.0",
        description=f"A native skill called {name} used to exercise the state machine.",
        input_schema={"type": "object"},
        output_schema=output_schema or {"type": "object"},
        risk_profile=risk,
        required_permissions=permissions,  # type: ignore[arg-type]
        reliability_weight=reliability,
        invocation=SkillInvocation(kind="native_callable", target=name),
    )


async def _register(
    registry: SkillRegistry,
    adapter: NativeAdapter,
    contract: SkillContract,
    fn: NativeCallable,
) -> None:
    await registry.register(contract)
    adapter.register(contract, fn)


@pytest.fixture
def broker(tmp_path: Path) -> SecretBroker:
    b = SecretBroker(tmp_path / "secrets.json", passphrase="unit-test-passphrase")
    b.put(_SECRET_NAME, _SECRET_VALUE)
    return b


@pytest.fixture
def wired(db: Database) -> tuple[UnifiedSkillAdapter, SkillRegistry, NativeAdapter]:
    registry = SkillRegistry(db)
    native = NativeAdapter()
    usa = UnifiedSkillAdapter(registry, [native])
    return usa, registry, native


class TestEndToEnd:
    async def test_success_raises_reliability(self, wired) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "good-skill",
            output_schema={"type": "object", "properties": {"result": {"type": "string"}},
                           "required": ["result"]},
        )
        await _register(registry, native, contract, lambda args: {"result": "done"})

        result = await usa.dispatch("good-skill", {}, mode=PermissionMode.AUTO)
        assert result.ok
        assert result.output_valid
        assert result.output == {"result": "done"}
        assert result.adapter == "native"

        stored = await registry.get("good-skill")
        assert stored is not None
        assert stored.reliability_weight == pytest.approx(0.55)  # 0.5 + up

    async def test_malformed_output_lowers_reliability(self, wired) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "sloppy-skill",
            output_schema={"type": "object", "properties": {"result": {"type": "string"}},
                           "required": ["result"]},
        )
        # Returns an int where the schema demands a string.
        await _register(registry, native, contract, lambda args: {"result": 123})

        result = await usa.dispatch("sloppy-skill", {}, mode=PermissionMode.AUTO)
        assert result.ok  # the mechanism ran...
        assert result.output_valid is False  # ...but its output is not believable
        assert result.schema_errors

        stored = await registry.get("sloppy-skill")
        assert stored is not None
        assert stored.reliability_weight == pytest.approx(0.40)  # 0.5 - down

    async def test_unsupported_keyword_in_output_schema_is_refused(
        self, wired
    ) -> None:
        """A ``$ref`` the subset cannot honour is refused, never ignored.

        The schema gate's rule (RFC §13, docs/adr/0028) is that a blocking
        keyword it cannot honour — ``$ref`` above all — is refused rather
        than validated as though the constraint were satisfied: a silently
        dropped ``$ref`` is a constraint the author believed was enforced
        and never was. Skill output must reach that same refusal through the
        adapter — the gate's ``validate_tool_output`` front door — instead of
        a bypassing ``check`` that scores the output as valid. The skill here
        returns an int where the referenced sub-schema demands a string, so
        the only green outcome is the refusal arriving: output invalid, the
        error naming ``$ref``, and reliability adjusted as for any other
        unbelievable output.
        """
        usa, registry, native = wired
        contract = _native_contract(
            "ref-skill",
            output_schema={
                "type": "object",
                "properties": {"payload": {"$ref": "#/$defs/payload"}},
                "$defs": {"payload": {"type": "string"}},
            },
        )
        await _register(registry, native, contract, lambda args: {"payload": 123})

        result = await usa.dispatch("ref-skill", {}, mode=PermissionMode.AUTO)
        assert result.ok  # the mechanism ran...
        assert result.output_valid is False  # ...but the gate refused its schema
        assert any("$ref" in error for error in result.schema_errors)

        stored = await registry.get("ref-skill")
        assert stored is not None
        assert stored.reliability_weight == pytest.approx(0.40)  # 0.5 - down

    async def test_crash_lowers_reliability_and_returns(self, wired) -> None:
        usa, registry, native = wired
        contract = _native_contract("boom-skill")

        def _boom(args: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("kaboom")

        await _register(registry, native, contract, _boom)
        result = await usa.dispatch("boom-skill", {}, mode=PermissionMode.AUTO)
        assert result.ok is False
        assert result.output_valid is False
        stored = await registry.get("boom-skill")
        assert stored is not None
        assert stored.reliability_weight == pytest.approx(0.40)

    async def test_unknown_skill_raises(self, wired) -> None:
        usa, _registry, _native = wired
        with pytest.raises(SkillContractError, match="unknown or inactive"):
            await usa.dispatch("ghost", {}, mode=PermissionMode.AUTO)

    async def test_bad_arguments_raise_before_execution(self, wired) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "picky-skill",
            output_schema={"type": "object"},
        )
        contract = contract.model_copy(
            update={"input_schema": {"type": "object", "required": ["n"]}}
        )
        calls: list[dict[str, Any]] = []

        def _record(args: dict[str, Any]) -> dict[str, Any]:
            calls.append(args)
            return {}

        await _register(registry, native, contract, _record)
        with pytest.raises(SkillContractError, match="input_schema"):
            await usa.dispatch("picky-skill", {}, mode=PermissionMode.AUTO)
        assert calls == []  # never executed


class TestSecurityAuthorization:
    async def test_permission_exceeding_mode_is_hard_stop(self, wired) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "egress-skill", permissions=(Permission.NET_EGRESS.value,)
        )
        await _register(registry, native, contract, lambda args: {})

        with pytest.raises(PermissionDeniedError) as exc:
            await usa.dispatch("egress-skill", {}, mode=PermissionMode.LOCKDOWN)
        assert Permission.NET_EGRESS.value in exc.value.missing

    async def test_permission_granted_in_mode_proceeds(self, wired) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "egress-skill", permissions=(Permission.NET_EGRESS.value,)
        )
        await _register(registry, native, contract, lambda args: {})
        result = await usa.dispatch("egress-skill", {}, mode=PermissionMode.AUTO)
        assert result.ok


class TestSecretProxy:
    async def test_secret_reaches_skill_when_granted(self, wired, broker: SecretBroker) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "reader-skill",
            output_schema={"type": "object", "properties": {"matched": {"type": "boolean"}}},
            permissions=(Permission.SECRET_READ.value,),
        )

        def _reader(args: dict[str, Any], *, get_secret: Any) -> dict[str, Any]:
            secret = get_secret(_SECRET_NAME)
            # Prove the real value was obtained without ever returning it.
            return {"matched": secret.reveal() == _SECRET_VALUE}

        await _register(registry, native, contract, _reader)
        result = await usa.dispatch(
            "reader-skill", {}, mode=PermissionMode.AUTO, secret_broker=broker
        )
        assert result.ok
        assert result.output == {"matched": True}

    async def test_secret_skill_refused_without_permission(
        self, wired, broker: SecretBroker
    ) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "reader-skill", permissions=(Permission.SECRET_READ.value,)
        )
        await _register(registry, native, contract, lambda args, *, get_secret: {})
        # LOCKDOWN does not grant SECRET_READ -> refused before the sandbox boots.
        with pytest.raises(PermissionDeniedError):
            await usa.dispatch(
                "reader-skill", {}, mode=PermissionMode.LOCKDOWN, secret_broker=broker
            )

    async def test_secret_value_never_appears_in_logs(
        self, wired, broker: SecretBroker
    ) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "reader-skill",
            output_schema={"type": "object", "properties": {"matched": {"type": "boolean"}}},
            permissions=(Permission.SECRET_READ.value,),
        )

        def _reader(args: dict[str, Any], *, get_secret: Any) -> dict[str, Any]:
            secret = get_secret(_SECRET_NAME)
            return {"matched": secret.reveal() == _SECRET_VALUE}

        await _register(registry, native, contract, _reader)

        with structlog.testing.capture_logs() as captured:
            result = await usa.dispatch(
                "reader-skill", {}, mode=PermissionMode.AUTO, secret_broker=broker
            )
        assert result.ok
        blob = repr(captured)
        assert _SECRET_VALUE not in blob
        # The audit trail records the access by name, proving it did happen.
        assert any(rec.secret_name == _SECRET_NAME and rec.granted for rec in broker.audit_log())

    async def test_secret_value_never_in_exception_text(
        self, wired, broker: SecretBroker
    ) -> None:
        usa, registry, native = wired
        contract = _native_contract(
            "reader-skill", permissions=(Permission.SECRET_READ.value,)
        )
        await _register(registry, native, contract, lambda args, *, get_secret: {})
        try:
            await usa.dispatch(
                "reader-skill", {}, mode=PermissionMode.LOCKDOWN, secret_broker=broker
            )
        except PermissionDeniedError as exc:
            assert _SECRET_VALUE not in str(exc)
            assert _SECRET_VALUE not in repr(exc)

    async def test_undeclared_secret_read_is_refused_at_the_proxy(
        self, wired, broker: SecretBroker
    ) -> None:
        """Omitting ``SECRET_READ`` withholds secrets instead of granting them.

        The proxy is bound with the mode's grants *narrowed by the contract's
        own declaration*. Before the fix the mode's full grant set rode in, so
        a skill whose manifest said nothing about secrets could read every
        stored credential under any mode that grants ``SECRET_READ`` (five of
        six do) — and declaring the permission was a liability (it alone
        tripped a LOCKDOWN refusal) with no benefit. Now the omission is the
        lock: the resolver refuses before the broker opens the record, the
        audit trail shows a denial rather than an issuance, and the dispatch
        comes back as a scored ``ok=False`` sample with the value never moved.
        """
        usa, registry, native = wired
        contract = _native_contract("undeclared-reader")  # permissions=()

        def _reader(args: dict[str, Any], *, get_secret: Any) -> dict[str, Any]:
            secret = get_secret(_SECRET_NAME)
            return {"matched": secret.reveal() == _SECRET_VALUE}

        await _register(registry, native, contract, _reader)
        result = await usa.dispatch(
            "undeclared-reader", {}, mode=PermissionMode.AUTO, secret_broker=broker
        )
        assert result.ok is False
        assert "PermissionDeniedError" in (result.error or "")
        assert _SECRET_VALUE not in (result.error or "")
        # The broker saw the refusal, not an issuance.
        assert any(
            rec.secret_name == _SECRET_NAME and not rec.granted
            for rec in broker.audit_log()
        )
        assert not any(
            rec.secret_name == _SECRET_NAME and rec.granted
            for rec in broker.audit_log()
        )

    async def test_declared_secret_read_still_resolves(
        self, wired, broker: SecretBroker
    ) -> None:
        """The declaration gate narrows nothing away from a compliant skill."""
        usa, registry, native = wired
        contract = _native_contract(
            "declared-reader",
            output_schema={"type": "object", "properties": {"matched": {"type": "boolean"}}},
            permissions=(Permission.SECRET_READ.value,),
        )

        def _reader(args: dict[str, Any], *, get_secret: Any) -> dict[str, Any]:
            return {"matched": get_secret(_SECRET_NAME).reveal() == _SECRET_VALUE}

        await _register(registry, native, contract, _reader)
        result = await usa.dispatch(
            "declared-reader", {}, mode=PermissionMode.AUTO, secret_broker=broker
        )
        assert result.ok
        assert result.output == {"matched": True}

    async def test_env_allowlist_scopes_the_names_a_skill_may_resolve(
        self, wired, broker: SecretBroker
    ) -> None:
        """A declared ``env_allowlist`` is the per-skill name scope.

        The contract declares ``SECRET_READ`` and names one secret; the proxy
        must resolve that name and refuse any other — the broker never sees a
        name outside the allowlist, so one declared grant cannot be used as a
        proxy for the whole store.
        """
        usa, registry, native = wired

        def _reader(args: dict[str, Any], *, get_secret: Any) -> dict[str, Any]:
            return {"got": get_secret(_SECRET_NAME).reveal() == _SECRET_VALUE}

        scoped = _native_contract(
            "scoped-reader",
            output_schema={"type": "object", "properties": {"got": {"type": "boolean"}}},
            permissions=(Permission.SECRET_READ.value,),
        )
        scoped = scoped.model_copy(
            update={
                "invocation": scoped.invocation.model_copy(
                    update={"env_allowlist": (_SECRET_NAME,)}
                )
            }
        )
        await _register(registry, native, scoped, _reader)
        result = await usa.dispatch(
            "scoped-reader", {}, mode=PermissionMode.AUTO, secret_broker=broker
        )
        assert result.ok
        assert result.output == {"got": True}

        # The same skill asking for a name outside its allowlist is refused,
        # even though the mode grants SECRET_READ and the skill declared it.
        def _greedy(args: dict[str, Any], *, get_secret: Any) -> dict[str, Any]:
            return {"got": get_secret("OTHER_KEY").reveal() == "x"}

        await _register(registry, native, scoped, _greedy)
        result = await usa.dispatch(
            "scoped-reader", {}, mode=PermissionMode.AUTO, secret_broker=broker
        )
        assert result.ok is False
        assert "env_allowlist" in (result.error or "")
        # The refused name never reached the broker: no audit row for it.
        assert not any(rec.secret_name == "OTHER_KEY" for rec in broker.audit_log())

    async def test_input_schema_keywords_registration_blesses_are_enforced(
        self, wired
    ) -> None:
        """Dispatch honours the keywords registration shape-checks.

        ``multipleOf`` passes the registration shape check (the shared table
        blesses it) and used to be silently dropped at step 2 — ``3`` reached a
        skill whose contract demanded an even ``n``, with zero signal. The
        refusal now fires before execution, and a satisfying argument runs.
        """
        usa, registry, native = wired
        contract = _native_contract("picky-even")
        contract = contract.model_copy(
            update={
                "input_schema": {
                    "type": "object",
                    "properties": {"n": {"type": "integer", "multipleOf": 2}},
                    "required": ["n"],
                }
            }
        )
        calls: list[dict[str, Any]] = []

        def _record(args: dict[str, Any]) -> dict[str, Any]:
            calls.append(args)
            return {}

        await _register(registry, native, contract, _record)
        with pytest.raises(SkillContractError, match="input_schema"):
            await usa.dispatch("picky-even", {"n": 3}, mode=PermissionMode.AUTO)
        assert calls == []  # never executed
        result = await usa.dispatch("picky-even", {"n": 4}, mode=PermissionMode.AUTO)
        assert result.ok
        assert calls == [{"n": 4}]


class _ReliabilitySpy(SkillRegistry):
    """A registry that records every ``update_reliability`` call it receives."""

    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.calls: list[tuple[str, float]] = []

    async def update_reliability(self, name: str, delta: float) -> float:
        self.calls.append((name, delta))
        return await super().update_reliability(name, delta)


class _InvokeSpy(NativeAdapter):
    """A native adapter that records every ``invoke`` it receives."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    async def invoke(
        self, contract: SkillContract, arguments: dict[str, Any], **kwargs: Any
    ) -> Any:
        self.calls.append(contract.skill_name)
        return await super().invoke(contract, arguments, **kwargs)


class TestAlwaysGateRiskThreshold:
    """USA step 3.5 (issue #104): the always-gate threshold is enforced at
    dispatch — before the adapter is resolved, before anything runs, and
    before the skill's reliability is touched."""

    async def test_native_risk_profile_1_under_auto_is_refused_before_invoke(
        self, db: Database
    ) -> None:
        """A 1.0-risk native skill is refused in AUTO — the permissive mode.

        The refusal names the identity and the derivation (declared risk vs
        threshold, ``source=deterministic_rule``); the adapter is never
        invoked and the skill is never scored, because a refusal before
        execution raises rather than returns a sample.
        """
        registry = _ReliabilitySpy(db)
        native = _InvokeSpy()
        usa = UnifiedSkillAdapter(registry, [native])
        await _register(
            registry, native, _native_contract("over-gate", risk=1.0), lambda args: {}
        )

        with pytest.raises(PermissionDeniedError, match="always-gate") as exc:
            await usa.dispatch("over-gate", {}, mode=PermissionMode.AUTO)

        missing = exc.value.missing[0]
        assert "risk profile 1.00 >= always-gate threshold 0.90" in missing
        assert "skill=over-gate" in missing
        assert "version=1.0.0" in missing
        assert "declared=1.00" in missing
        assert "source=deterministic_rule" in missing
        assert native.calls == []
        assert registry.calls == []

    @pytest.mark.parametrize("mode", [PermissionMode.AUTO, PermissionMode.ASK])
    async def test_low_risk_still_dispatches_without_a_callback(
        self, db: Database, mode: PermissionMode
    ) -> None:
        """A 0.2-risk skill passes the default gate exactly as before."""
        registry = _ReliabilitySpy(db)
        native = _InvokeSpy()
        usa = UnifiedSkillAdapter(registry, [native])
        await _register(
            registry,
            native,
            _native_contract("gate-clean"),
            lambda args: {"ran": True},
        )

        result = await usa.dispatch("gate-clean", {}, mode=mode)
        assert result.ok
        assert native.calls == ["gate-clean"]
        assert [(name, round(delta, 4)) for name, delta in registry.calls] == [
            ("gate-clean", 0.05)
        ]

    async def test_gate_callback_false_denies_and_true_approves(
        self, db: Database
    ) -> None:
        """The approval seam: a bound callback answers the gate, either way.

        The callback receives the contract and the verdict (effective risk,
        threshold) — enough to record a human decision against the same
        derivation the refusal carries — and only fires at or above the
        threshold.
        """
        registry = _ReliabilitySpy(db)
        native = _InvokeSpy()
        await _register(
            registry,
            native,
            _native_contract("over-gate", risk=1.0),
            lambda args: {"ran": True},
        )
        seen: list[tuple[str, Any, Any]] = []

        async def deny(contract: SkillContract, verdict: Any) -> bool:
            seen.append((contract.skill_name, verdict.effective_risk, verdict.threshold))
            return False

        usa = UnifiedSkillAdapter(registry, [native], gate_callback=deny)
        with pytest.raises(PermissionDeniedError, match="always-gate"):
            await usa.dispatch("over-gate", {}, mode=PermissionMode.AUTO)
        assert seen == [("over-gate", pytest.approx(1.0), pytest.approx(0.90))]
        assert native.calls == []

        async def approve(contract: SkillContract, verdict: Any) -> bool:
            seen.append((contract.skill_name, verdict.effective_risk, verdict.threshold))
            return True

        usa = UnifiedSkillAdapter(registry, [native], gate_callback=approve)
        result = await usa.dispatch("over-gate", {}, mode=PermissionMode.AUTO)
        assert result.ok
        assert seen[-1] == ("over-gate", pytest.approx(1.0), pytest.approx(0.90))
        assert native.calls == ["over-gate"]

    async def test_gate_callback_is_not_consulted_below_the_threshold(
        self, db: Database
    ) -> None:
        """A callback bound but a skill beneath the gate: never consulted."""
        registry = _ReliabilitySpy(db)
        native = _InvokeSpy()
        await _register(
            registry,
            native,
            _native_contract("gate-clean"),
            lambda args: {"ran": True},
        )

        async def veto(contract: SkillContract, verdict: Any) -> bool:
            raise AssertionError("the gate must not consult a callback below the threshold")

        usa = UnifiedSkillAdapter(registry, [native], gate_callback=veto)
        result = await usa.dispatch("gate-clean", {}, mode=PermissionMode.AUTO)
        assert result.ok
        assert native.calls == ["gate-clean"]

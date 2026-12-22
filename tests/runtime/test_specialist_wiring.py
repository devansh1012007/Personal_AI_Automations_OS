"""The composition-root wiring: an installed specialist actually dispatches.

The pin this whole task exists for: ``Runtime.build`` (the composition root
every edge shares — CLI, API, daemon, chat, ACP, MCP, coder, TUI, wizard)
now feeds ``ChiefOrchestrator`` the registry-backed package-trust boundary
and the manifest rows installed packages project to, so dispatch gate 10
answers from the installer's own durable evidence instead of refusing
``UNTRUSTED_PACKAGE`` on principle. Before this wiring, the boundary was
``None`` and a package-bound row could not dispatch at all — the red state
these tests fail on is exactly that current behavior, which is why they
fail first for the right reason.

The install is real: a real ``SpecialistInstaller`` with a real SQLite
database, a real Ed25519 key pair and the scripted human-approver seam the
marketplace suite already established, driven at composition-root level
(the operator CLI door is a deferred decision, D-001). Minimal installs
SKIP honestly for the same reason the installer suite does — without
``cryptography`` there is no trusted lane and no row to wire.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "cryptography",
    reason="wiring a real install needs the trusted Ed25519 lane "
    "(the attest extra)",
)

from tests.marketplace.test_specialist_installer import (
    _NAME,
    _VERSION,
    _human_approver,
    _package,
    _trust_key,
)

from paa.agents.dispatch import (
    PACKAGE_REVOKED,
    DispatchMandate,
    DispatchRefusal,
    DispatchTask,
    dispatch,
)
from paa.config import Settings, reset_settings_cache
from paa.core.types import PermissionMode, PolicyProfile
from paa.marketplace.signing import generate_keypair
from paa.marketplace.specialist_installer import (
    SpecialistInstaller,
    _bare_digest,
)
from paa.marketplace.specialist_registry import (
    SpecialistInstallRegistry,
    StagedTreeDigests,
)
from paa.marketplace.specialist_runtime import RegistryPackageTrustBoundary
from paa.runtime import Runtime
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner


class _SilentModel:
    """The leanest ``ModelLike``: the wiring tests never drive a task, so a
    model call arriving here would mean the wiring changed the boot path."""

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        raise AssertionError("the specialist wiring tests must not reach a model")


async def _install_one(tmp_path: Path, home: Path) -> Any:
    """One real install into the database the runtime will boot on."""
    db_path = home / "state" / "paa.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = Database(db_path)
    await db.connect()
    try:
        kp = generate_keypair()
        await _trust_key(db, kp.public_b64)
        installer = SpecialistInstaller(
            db,
            scanner=AstSecurityScanner(),
            sandbox=SubprocessSandbox(),
            home=home,
            approver=_human_approver(),
        )
        report = await installer.install(_package(kp.private_b64, kp.public_b64))
    finally:
        await db.close()
    assert report.installed, report.reason
    return report


async def _build(home: Path, monkeypatch: pytest.MonkeyPatch) -> Runtime:
    """The leanest runtime over the home the install landed in."""
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    return await Runtime.build(
        settings,
        model_adapter=_SilentModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )


@pytest.fixture
async def wired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Runtime, Any]]:
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    report = await _install_one(tmp_path, home)
    rt = await _build(home, monkeypatch)
    try:
        yield rt, report
    finally:
        await rt.close()
        reset_settings_cache()


class TestTheBoundaryIsRegistryBacked:
    async def test_the_orchestrator_holds_the_registry_backed_boundary(
        self, wired: tuple[Runtime, Any]
    ) -> None:
        rt, report = wired
        boundary = rt.orchestrator._package_trust_boundary
        assert isinstance(boundary, RegistryPackageTrustBoundary)
        assert isinstance(boundary.registry, SpecialistInstallRegistry)
        # The registry answers the install a *different* connection wrote —
        # the installer's Database, not the runtime's own.
        bare = _bare_digest(report.package_digest)
        record = boundary.registry.record_for_package(bare)
        assert record is not None
        assert record.manifest_id == _NAME

    async def test_the_manifest_row_is_registered_with_the_package_binding(
        self, wired: tuple[Runtime, Any]
    ) -> None:
        rt, report = wired
        registry = rt.orchestrator._subagent_registry
        row = registry.get(_NAME)
        assert row.source_package_digest == _bare_digest(report.package_digest)
        assert row.source_package_version == _VERSION
        # The shipped rows are untouched — the wiring added beside them,
        # never instead of them.
        assert "worker" in registry.ids()

    async def test_the_staged_artifact_verifies_through_the_production_boundary(
        self, wired: tuple[Runtime, Any]
    ) -> None:
        rt, report = wired
        boundary = rt.orchestrator._package_trust_boundary
        record = boundary.registry.record_for_package(
            _bare_digest(report.package_digest)
        )
        assert record is not None
        digests = StagedTreeDigests()
        assert (
            digests.implementation_digest(
                record.install_root, record.declaration.implementation_entrypoint
            )
            == record.declaration.content_digest
        )


class TestTheDispatch:
    def _dispatch(self, rt: Runtime) -> Any:
        return dispatch(
            DispatchTask(task_id="w-1", required_capabilities=frozenset({"echo"})),
            rt.orchestrator._subagent_registry,
            DispatchMandate(
                policy=PolicyProfile.WORKSPACE_WRITE,
                allowed_write_scope=frozenset(),
                budget_remaining=5,
            ),
            package_trust=rt.orchestrator._package_trust_boundary,
        )

    async def test_a_dispatch_of_the_installed_manifest_id_assigns(
        self, wired: tuple[Runtime, Any]
    ) -> None:
        rt, _ = wired
        decision = self._dispatch(rt)
        # The red state this test existed to remove: with no boundary wired,
        # the same dispatch refused UNTRUSTED_PACKAGE.
        assert not isinstance(decision, DispatchRefusal)
        assert decision.manifest_id == _NAME
        assert any("check 10" in reason for reason in decision.reasons)

    async def test_a_revoked_package_refuses_new_dispatches(
        self, wired: tuple[Runtime, Any]
    ) -> None:
        rt, report = wired
        boundary = rt.orchestrator._package_trust_boundary
        bare = _bare_digest(report.package_digest)
        boundary.registry.record_revocation(bare, "operator key rotation")
        decision = self._dispatch(rt)
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == PACKAGE_REVOKED


class TestTheBootSweepAndDegrade:
    async def test_a_crash_orphan_is_reclaimed_at_boot(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = tmp_path / "paa_home"
        home.mkdir(parents=True, exist_ok=True)
        await _install_one(tmp_path, home)
        orphan = home / "specialists" / "installed" / "ghost" / "1.0.0"
        orphan.mkdir(parents=True)
        (orphan / "main.py").write_bytes(b"orphaned\n")
        rt = await _build(home, monkeypatch)
        try:
            # Runtime.build itself ran the C6 sweep — the orphan a crash
            # between staging and row-commit would leave is gone.
            assert not orphan.exists()
        finally:
            await rt.close()
            reset_settings_cache()

    async def test_the_boot_survives_a_hostile_tree(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = tmp_path / "paa_home"
        home.mkdir(parents=True, exist_ok=True)
        hostile = home / "specialists" / "installed" / "..%2f..%2fescape"
        hostile.mkdir(parents=True, exist_ok=True)
        (hostile / "1.0.0" / "x.py").parent.mkdir(exist_ok=True)
        (hostile / "1.0.0" / "x.py").write_bytes(b"hostile\n")
        # A hostile-named orphan under the layout's own shape: boot never
        # raises, and the sweep's reach ended inside the installed root.
        rt = await _build(home, monkeypatch)
        try:
            assert not (hostile / "1.0.0").exists()
            assert tmp_path.is_dir()
        finally:
            await rt.close()
            reset_settings_cache()

    async def test_a_boot_with_no_installs_wires_the_boundary_anyway(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = tmp_path / "paa_home"
        home.mkdir(parents=True, exist_ok=True)
        rt = await _build(home, monkeypatch)
        try:
            assert isinstance(
                rt.orchestrator._package_trust_boundary,
                RegistryPackageTrustBoundary,
            )
            # And an unbound shipped row still dispatches as documented.
            decision = dispatch(
                DispatchTask(
                    task_id="w-2", required_capabilities=frozenset({"refactor"})
                ),
                rt.orchestrator._subagent_registry,
                DispatchMandate(
                    policy=PolicyProfile.WORKSPACE_WRITE,
                    allowed_write_scope=frozenset({"workspace"}),
                    budget_remaining=5,
                ),
            )
            assert not isinstance(decision, DispatchRefusal)
        finally:
            await rt.close()
            reset_settings_cache()

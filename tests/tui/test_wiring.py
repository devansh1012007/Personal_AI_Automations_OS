"""ChatWiring composition: the extension seam (C8.4) and the snapshot KPIs.

The wiring is the one place a chat surface is built, so it is the one place
the extension surface must be wired: without it, a capability installed or
activated through the app's own Loop Console is dead in the chat that
installed it — ``@use-skill`` renders as plain text with no hint why —
while the same activation is live on the ``paa acp`` door (MEDIUM
cross-A12). The quarantine KPI is pinned separately: it is a COUNT(*) now,
not a ``len()`` over a LIMIT-100 fetch (MEDIUM W3-A25).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

from paa.chat.loop import EchoChatModel
from paa.config import ChatSettings, ContextSettings
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.storage.relational.database import Database, to_iso, utc_now
from paa.tui.chat.wiring import ChatWiring


def _runtime(ledger: LedgerStore, db: Database, home: Path, **extra: Any) -> Any:
    """The runtime surface ``from_runtime`` composes from (the CLI shape).

    ``chat`` and ``models`` ride along since issue #56: a bare
    ``from_runtime`` derives the model attribution from exactly those two
    slots, so the fake must carry them the way a real ``Runtime`` does.
    """
    settings = SimpleNamespace(
        home=home,
        policy=SimpleNamespace(
            mode=PermissionMode.ASK,
            # The real PolicySettings carries the dispatch risk gate's
            # always-gate profile (config.py:494, default 0.90); the fake
            # mirrors it so _extension_surface reads the same shape the CLI
            # runtime provides (#104).
            always_gate_risk_profile=0.90,
        ),
        context=None,
        storage=None,
        chat=ChatSettings(),
        models=SimpleNamespace(local_provider="echo"),
    )
    for key, value in extra.items():
        setattr(settings, key, value)
    return SimpleNamespace(
        ledger=ledger,
        db=db,
        memory_creator=MemoryCreator(db),
        settings=settings,
        sandbox=None,
    )


class TestExtensionSurfaceWiring:
    async def test_from_runtime_wires_the_extension_surface(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """The TUI/ACP chat door sees the installed capabilities (MEDIUM)."""
        wiring = ChatWiring.from_runtime(
            _runtime(ledger, db, paa_home), settings=ChatSettings()
        )
        from paa.chat.extensions import ChatExtensionSurface

        assert isinstance(wiring.extensions, ChatExtensionSurface)
        assert wiring.service._extensions is wiring.extensions

    async def test_with_model_reuses_the_surface(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """/model must not silently drop the capability catalogue."""
        wiring = ChatWiring.from_runtime(
            _runtime(ledger, db, paa_home), settings=ChatSettings()
        )
        switched = wiring.with_model("echo")
        assert switched.extensions is wiring.extensions
        assert switched.service._extensions is wiring.extensions

    async def test_with_model_keeps_the_runtime_context_ceiling(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """A /model switch changes the model, nothing else (LOW L-1 row 576).

        The service rebuild already carried ``context_settings``, but the
        returned wiring dropped the field — so the *second* switch read
        ``None`` off the wiring and handed the new service the process-wide
        settings, silently swapping the turn token ceiling mid-session.
        """
        ceiling = ContextSettings(token_ceiling=2048)
        wiring = ChatWiring.from_runtime(
            _runtime(ledger, db, paa_home, context=ceiling), settings=ChatSettings()
        )
        assert wiring.service._context_settings is ceiling

        once = wiring.with_model("echo")
        assert once.context_settings is ceiling
        assert once.service._context_settings is ceiling

        twice = once.with_model("echo")
        assert twice.context_settings is ceiling
        assert twice.service._context_settings is ceiling

    async def test_from_parts_default_and_explicit(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            home=paa_home,
            model=EchoChatModel(),
        )
        assert wiring.extensions is None
        assert wiring.service._extensions is None

        surface = object()
        wired = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            home=paa_home,
            model=EchoChatModel(),
            extensions=surface,  # type: ignore[arg-type]
        )
        assert wired.extensions is surface
        assert wired.service._extensions is surface

    async def test_extension_surface_degrades_to_none(
        self,
        paa_home: Path,
        db: Database,
        ledger: LedgerStore,
        monkeypatch: Any,
    ) -> None:
        """A substrate without the extension stack degrades; boot never raises.

        ``_extension_surface`` swallows the construction failure itself and
        reports ``None``; the wiring's side of the contract is that the
        degrade flows through to a service whose turns stay exactly what
        they always were.
        """
        monkeypatch.setattr("paa.tui.chat.wiring._extension_surface", lambda rt: None)
        wiring = ChatWiring.from_runtime(
            _runtime(ledger, db, paa_home), settings=ChatSettings()
        )
        assert wiring.extensions is None
        assert wiring.service._extensions is None


class TestQuarantineKpi:
    async def _snapshot_kpis(self, db: Database, ledger: LedgerStore) -> str:
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
        )
        kpis, _funnel, _curator, _facts = await wiring.memory_snapshot()
        return kpis

    async def test_open_conflicts_are_counted_in_sql_not_len_of_a_page(
        self, db: Database, ledger: LedgerStore
    ) -> None:
        """110 open conflicts report 110 — never the LIMIT-100 page length."""
        for _ in range(110):
            await db.execute(
                "INSERT INTO hot_serving_unresolved_buffer "
                "(id, entity_id, predicate, incumbent_fact, challenger_fact, "
                "conflict_score, correlation_id, detected_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(uuid.uuid4()),
                    "entity",
                    "predicate",
                    "{}",
                    "{}",
                    0.9,
                    None,
                    to_iso(utc_now()),
                ),
            )
        kpis = await self._snapshot_kpis(db, ledger)
        assert "quarantine 110" in kpis

    async def test_resolved_conflicts_do_not_count(
        self, db: Database, ledger: LedgerStore
    ) -> None:
        moment = datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)
        await db.execute(
            "INSERT INTO hot_serving_unresolved_buffer "
            "(id, entity_id, predicate, incumbent_fact, challenger_fact, "
            "conflict_score, correlation_id, detected_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("open-one", "entity", "predicate", "{}", "{}", 0.9, None, to_iso(moment)),
        )
        await db.execute(
            "INSERT INTO hot_serving_unresolved_buffer "
            "(id, entity_id, predicate, incumbent_fact, challenger_fact, "
            "conflict_score, correlation_id, detected_at, resolved_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "resolved-one",
                "entity",
                "predicate",
                "{}",
                "{}",
                0.9,
                None,
                to_iso(moment),
                to_iso(moment),
            ),
        )
        kpis = await self._snapshot_kpis(db, ledger)
        assert "quarantine 1" in kpis



class TestCuratorDegradeRedaction:
    async def test_a_settings_failure_is_logged_redacted(
        self,
        db: Database,
        ledger: LedgerStore,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The curator line's degrade redacts like its twin (LOW L-1 row 577).

        ``_build_signals``' degrade scrubbed its exception text before the
        structured log because a failure can quote the env values it choked
        on; the curator line's twin degrade logged the raw text. Both land
        in PAA_HOME/logs/runtime.log, so both must go through ``redact``.
        """
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
        )

        def _boom() -> Any:
            raise RuntimeError("tier.dry_run refused: api_key=sk-abcdef123456")

        monkeypatch.setattr("paa.config.get_settings", _boom)
        with capture_logs() as events:
            _kpis, _funnel, curator, _facts = await wiring.memory_snapshot()

        # Degrade-never-raise holds: the line renders with the default flag.
        assert "dry_run=True" in curator
        logged = [
            e for e in events if e.get("event") == "chat_tui.tier_settings_unavailable"
        ]
        assert logged, "the degrade must still be logged"
        error = str(logged[0].get("error", ""))
        assert "sk-abcdef123456" not in error
        assert "***REDACTED***" in error


class TestModelSourceAttribution:
    """The wiring carries *where the model choice came from* (issue #56).

    ``/model`` and the headers attribute the current model to a source
    instead of showing a bare name; the wiring is the value those surfaces
    read, so its three construction paths pin the attribution contract.
    """

    async def test_from_runtime_derives_the_default_echo_source(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """Nothing configured anywhere: the wiring says so honestly."""
        wiring = ChatWiring.from_runtime(
            _runtime(ledger, db, paa_home), settings=ChatSettings()
        )
        assert wiring.model_source == "default-echo"

    async def test_from_runtime_derives_an_adopted_provider(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """Chat untouched + a configured models layer: chat adopted it."""
        runtime = _runtime(ledger, db, paa_home)
        runtime.settings.models = SimpleNamespace(local_provider="ollama")
        wiring = ChatWiring.from_runtime(runtime, settings=ChatSettings())
        assert wiring.model_source == "models-local-provider"
        assert wiring.settings.model == "ollama"

    async def test_from_runtime_passes_an_explicit_source_through(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """The CLI path states the resolver's source; no re-derivation."""
        runtime = _runtime(ledger, db, paa_home)
        # A models layer that would derive something *else* proves the
        # explicit value wins without a re-resolve.
        runtime.settings.models = SimpleNamespace(local_provider="ollama")
        wiring = ChatWiring.from_runtime(
            runtime, settings=ChatSettings(), model_source="cli-flag"
        )
        assert wiring.model_source == "cli-flag"

    async def test_from_parts_defaults_to_untracked(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """``None`` (the from_parts default) means "not tracked"."""
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
        )
        assert wiring.model_source is None

    async def test_from_parts_accepts_an_explicit_source(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
            model_source="chat-env",
        )
        assert wiring.model_source == "chat-env"

    async def test_with_model_stamps_in_session(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """A /model switch is the operator's in-session choice.

        The stamp must overwrite whatever boot-time source the wiring
        carried — the switch *changed* the provenance — and survive a
        second switch unchanged.
        """
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
            model_source="cli-flag",
        )
        switched = wiring.with_model("echo")
        assert switched.model_source == "in-session"

        twice = switched.with_model("echo")
        assert twice.model_source == "in-session"

    async def test_with_model_stamps_in_session_over_an_untracked_wiring(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """A /model switch is tracked even on a wiring built without one."""
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
        )
        assert wiring.model_source is None
        switched = wiring.with_model("echo")
        assert switched.model_source == "in-session"


class TestWithNaming:
    """``ChatWiring.with_naming`` — the /naming switch (#62, ADR-0064).

    The ``/model`` switch's shape, with the one difference the method's own
    docstring states: the model seam is handed to the rebuilt service as-is,
    so a naming switch neither resets the breaker nor rebuilds a provider
    a ``/model`` choice just resolved.
    """

    def _wiring(self, ledger: LedgerStore, db: Database) -> ChatWiring:
        return ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
        )

    async def test_the_switch_rebuilds_settings_and_service(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        wiring = self._wiring(ledger, db)
        switched = wiring.with_naming("auto")
        assert switched.settings.session_naming == "auto"
        assert switched.service.settings.session_naming == "auto"
        assert wiring.settings.session_naming == "manual"  # the original is untouched
        # The model seam is handed over, not rebuilt: the same wrapper.
        assert switched.resilient is wiring.resilient

    async def test_the_switch_keeps_the_model_source(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """A naming switch is not a model choice: the attribution stays."""
        wiring = ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            model=EchoChatModel(),
            model_source="chat-env",
        )
        assert wiring.with_naming("auto").model_source == "chat-env"

    async def test_the_switch_refuses_an_unknown_mode(
        self, paa_home: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """``model_copy(update=...)`` skips validation; the switch does not."""
        wiring = self._wiring(ledger, db)
        with pytest.raises(ValueError, match="unknown naming mode"):
            wiring.with_naming("banana")

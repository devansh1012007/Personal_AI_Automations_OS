"""The chat extension surface — C8.4, SPEC 2 Wave 8.

The one flow this module owns: a capability the runtime did not ship
becomes a capability a chat turn can use, and every step of that is
gated, sandboxed and journalled::

    discover  (a Claw-Hub/OpenClaw-shaped directory — a hub of
     |        ``SKILL.md`` skill directories, or the personal skills
     |        dir under ``PAA_HOME/skills/personal`` — read through
     |        :class:`~paa.skills.adapters.claw_hub.ClawHubAdapter`)
     v
    install   (the five-gate installer, unmodified in its order:
     |        SIGNATURE, CONTENT_HASH, AST_SCAN, PERMISSIONS,
     |        SMOKE_TEST — the smoke gate runs the staged entrypoint
     |        under the sandbox for real; a package that fails any
     |        gate leaves zero trace: no marketplace row, no staged
     |        files, no registry row)
     v
    activate  (the contract — rebuilt against the *staged* bytes, not
     |        the source directory — is registered in the skills
     |        registry, which is what makes it live; a skill that
     |        declares ``kind: coding`` in its SKILL.md frontmatter
     |        selects its coding loop here through the pipeline
     |        registry: :data:`~paa.pipelines.registry.CODING_FALLBACK_PIPELINE`
     |        when no external harness is attached)
     v
    chat      (the capability surfaces in the chat turn's prompt as a
              ``[capabilities]`` section; the model — or the user, the
              convention is plain text — requests one with the
              ``@use-skill`` directive :func:`paa.chat.loop.parse_skill_directive`
              defines; the dispatch crosses policy (the USA's
              permission check fires before any sandbox boots), the
              sandbox (the adapter's own containment), and the coder
              journal (``TOOL_CALL_*`` rows on a fresh per-call lineage,
              the same shape ``paa mcp serve`` gives its mediated calls))

MCP tools enter the same surface one level up: an MCP server is not
files this runtime can gate, so its tools arrive through the existing
:class:`~paa.skills.adapters.mcp.McpServerAdapter` — whose own
discovery already enforces ``manifest ∩ mandate ∩ policy`` and refuses
to run without a sandbox — and activate straight into the registry.
From there a chat turn cannot tell a Claw-Hub skill from an MCP tool:
both are rows in the capability catalogue, both dispatch through the
USA, both journal their calls.

The ledger record is the ADR-0046 pattern instantiated for this
surface: ``EXTENSION_INSTALLED`` / ``EXTENSION_REFUSED`` /
``EXTENSION_ACTIVATED`` on one fresh lineage per install action (see
``core/types.py`` for the payload contracts). Nothing here writes state
the ledger cannot explain: the marketplace row and the staged files
land only after all five gates pass, and the skills-registry row is the
activation's own effect.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import shutil
import uuid
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from paa.core.errors import PaaError, PermissionDeniedError, SkillContractError
from paa.core.types import EventType, Permission, PermissionMode
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.marketplace.installer import InstallReport
from paa.marketplace.package import PackageError, PackageManifest, SkillPackage
from paa.marketplace.signing import SignatureState, signing_is_secure, verify
from paa.pipelines.registry import (
    CODING_FALLBACK_PIPELINE,
    PipelineRegistry,
    RegisteredPipeline,
    select,
)
from paa.skills.adapters.base import SkillAdapter
from paa.skills.adapters.native import NativeAdapter, NativeCallable
from paa.skills.adapters.registry import adapter_for
from paa.skills.contracts import SEMVER_PATTERN, SkillContract, SkillResult
from paa.skills.registry import SkillRegistry
from paa.skills.usa import UnifiedSkillAdapter
from paa.storage.relational.base import RelationalBackend

if TYPE_CHECKING:
    from paa.runtime import Runtime
    from paa.sandbox.base import IsolationLevel, Sandbox
    from paa.validation.ast_scanner import AstSecurityScanner

__all__ = [
    "Activation",
    "ChatExtensionSurface",
    "DiscoveredSkill",
    "ExtensionInstallReport",
    "ExtensionJournal",
    "render_capability_lines",
    "render_skill_result",
    "resolve_coding_pipeline",
]

log = structlog.get_logger(__name__)

#: The personal skills directory, relative to ``PAA_HOME``: the
#: operator-authored drop zone, the same convention ``~/.claude/skills``
#: established. Discovered with the same Claw-Hub adapter because an
#: OpenClaw skill directory *is* the format it reads.
PERSONAL_DIR_NAME = "personal"

#: Where a skill's gated bytes are staged after all five gates pass:
#: ``PAA_HOME/skills/installed/<skill_name>/<version>/``. Staging the
#: *package's* bytes (not a re-copy of the source directory) is what
#: makes "what the smoke test ran" and "what is installed" the same
#: files.
INSTALLED_DIR_NAME = "installed"

#: The source labels used in events and the marketplace ``publisher``
#: column. Closed vocabulary on purpose: an event payload's ``source``
#: is a classifier, not free text.
SOURCE_CLAW_HUB = "claw_hub"
SOURCE_PERSONAL = "personal"
SOURCE_MCP = "mcp_server"

#: The one SKILL.md frontmatter key the activation reads beyond what the
#: contract already carries: ``kind: coding`` declares that the skill
#: needs a coding loop, which the activation then selects through the
#: pipeline registry (C8.3's re-scope made the fallback's name the
#: machine-readable answer to "which loop when no harness is attached").
_CODING_KIND = "coding"

#: Bound on a refusal reason carried into an event payload. Same budget
#: as the chat journal's, for the same reason: a longer reason carries
#: risk, not information.
_MAX_REASON_CHARS = 200

#: Bound on the rendered skill result a chat turn feeds back to the
#: model. A tool result is context, not a document: the model needs
#: enough to answer, and an unbounded result would silently blow the
#: turn's token budget from below.
_MAX_RESULT_CHARS = 4000


# ---------------------------------------------------------------------------
# The extension journal (ADR-0046 pattern)
# ---------------------------------------------------------------------------


class ExtensionJournal:
    """Append the extension event vocabulary to one install's lineage.

    One instance per install action; the surface mints both. ``attempt``
    is always 0 and the discriminators name the fact and the package, so
    a redelivered append dedupes through the store's own transaction
    while an install and its activation stay distinct rows.
    """

    def __init__(self, ledger: LedgerStore, lineage: uuid.UUID) -> None:
        self._ledger = ledger
        self._lineage = lineage

    @property
    def lineage(self) -> uuid.UUID:
        return self._lineage

    def _append(
        self, event_type: EventType, payload: dict[str, Any], discriminator: str
    ) -> Awaitable[LedgerEvent]:
        return self._ledger.append(
            LedgerEvent.create(
                self._lineage,
                event_type,
                session_id=self._lineage,
                attempt=0,
                discriminator=discriminator,
                payload=payload,
            )
        )

    async def installed(
        self,
        *,
        package_name: str,
        version: str,
        source: str,
        content_hash: str,
        gates: Sequence[str],
        signature_state: str,
    ) -> LedgerEvent:
        """Append EXTENSION_INSTALLED — all five gates passed, bytes staged."""
        payload: dict[str, Any] = {
            "v": 1,
            "lineage": str(self._lineage),
            "package_name": package_name,
            "version": version,
            "kind": "skill",
            "source": source,
            "content_hash": content_hash,
            "gates": list(gates),
            "signature_state": signature_state,
        }
        return await self._append(
            EventType.EXTENSION_INSTALLED,
            payload,
            f"install:{package_name}:{version}",
        )

    async def refused(
        self,
        *,
        package_name: str,
        version: str,
        source: str,
        gate: str,
        reason: str | None,
    ) -> LedgerEvent:
        """Append EXTENSION_REFUSED — a gate refused; nothing else landed."""
        payload: dict[str, Any] = {
            "v": 1,
            "lineage": str(self._lineage),
            "package_name": package_name,
            "version": version,
            "kind": "skill",
            "source": source,
            "gate": gate,
            "reason": (reason or "refused")[:_MAX_REASON_CHARS],
        }
        return await self._append(
            EventType.EXTENSION_REFUSED,
            payload,
            f"refused:{package_name}:{gate}",
        )

    async def activated(
        self,
        *,
        skill_name: str,
        version: str,
        provider: str,
        source: str,
        pipeline: str | None,
    ) -> LedgerEvent:
        """Append EXTENSION_ACTIVATED — the capability is live for chat.

        ``pipeline`` is the coding loop a ``kind: coding`` skill's
        activation selected through the pipeline registry (``None`` both
        for skills that need no loop and for a loop an attached external
        harness replaces — the fallback is selected only when it would
        actually run).
        """
        payload: dict[str, Any] = {
            "v": 1,
            "lineage": str(self._lineage),
            "skill_name": skill_name,
            "version": version,
            "provider": provider,
            "source": source,
            "pipeline": pipeline,
        }
        return await self._append(
            EventType.EXTENSION_ACTIVATED,
            payload,
            f"activate:{skill_name}:{version}",
        )


# ---------------------------------------------------------------------------
# Shapes the flow passes between its steps
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DiscoveredSkill:
    """One skill a source offered: its contract, its directory, its extras.

    ``frontmatter`` carries the keys the contract does not — ``kind``
    today — parsed by the same reader the adapter used, so the flow and
    the adapter can never disagree about what the SKILL.md said.
    """

    contract: SkillContract
    skill_dir: Path
    source: str
    frontmatter: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Activation:
    """One capability made live: what was activated, and its coding loop."""

    skill_name: str
    version: str
    provider: str
    source: str
    pipeline: str | None
    lineage: uuid.UUID


@dataclass(frozen=True, slots=True)
class ExtensionInstallReport:
    """The caller-facing outcome of one install through the extension flow.

    Wraps the installer's own :class:`InstallReport` (the five gates'
    verdict) with what this flow added around it: the activation, when
    the install passed, and the lineage the events landed on either way.
    """

    install: InstallReport
    source: str
    skill_dir: Path
    activation: Activation | None = None
    lineage: uuid.UUID | None = None

    @property
    def installed(self) -> bool:
        return self.install.installed

    @property
    def skill_name(self) -> str:
        return self.install.package_name


# ---------------------------------------------------------------------------
# Rendering helpers (the chat-facing half)
# ---------------------------------------------------------------------------


def render_capability_lines(contracts: Sequence[SkillContract]) -> list[str]:
    """One prompt line per capability: ``name v<version> — description``.

    Deterministic and ordered by name, so a replayed turn renders the
    same section byte-for-byte. The description is capped so a chatty
    contract cannot dominate the prompt.
    """
    lines: list[str] = []
    for contract in sorted(contracts, key=lambda c: c.skill_name):
        stripped = contract.description.strip()
        description = stripped.splitlines()[0] if stripped else ""
        if len(description) > 120:
            description = description[:119] + "…"
        lines.append(f"{contract.skill_name} v{contract.version} — {description}")
    return lines


def render_skill_result(skill_name: str, result: SkillResult) -> str:
    """Render one dispatch outcome as the text the model reads back.

    The rendering keeps the *outcome* honest — a failed skill says it
    failed, with its error, rather than a fabricated empty success —
    and bounds the text so a large output cannot silently blow the
    turn's context budget from below.
    """
    if result.ok:
        body = _json_or_repr(result.output)
        text = f"{skill_name} ok: {body}"
    else:
        error = result.error or "skill failed"
        text = f"{skill_name} failed: {error}"
    if len(text) > _MAX_RESULT_CHARS:
        text = text[: _MAX_RESULT_CHARS - 1] + "…"
    return text


def _json_or_repr(value: Any) -> str:
    """The JSON rendering of ``value``, or its repr when JSON cannot take it.

    The one guarded serialisation for the surface: a successful skill's
    output can carry values the JSON encoder refuses (a pydantic
    ``dict[str, Any]`` happily preserves a ``datetime`` or a ``set``),
    and both places that turn an output into text — the prompt rendering
    and the ledger's result digest — must survive that, not crash the
    turn after the call itself succeeded.
    """
    try:
        return json.dumps(value, sort_keys=True)
    except (TypeError, ValueError):
        return repr(value)


# ---------------------------------------------------------------------------
# The coding-loop resolution (where CODING_FALLBACK_PIPELINE is consumed)
# ---------------------------------------------------------------------------


def resolve_coding_pipeline(
    registry: PipelineRegistry, *, harness_attached: bool
) -> RegisteredPipeline | None:
    """The coding loop a ``kind: coding`` extension selects at activation.

    The C8.3 position, made operational: the coder tool loop is the
    *fallback* — selected explicitly, by name, through the same
    :func:`~paa.pipelines.registry.select` every explicit selection
    uses — and only when **no external harness is attached**. A harness
    (``paa record`` mediating one, ``paa thread`` binding one) is the
    coding loop; selecting the fallback beside it would be a second
    loop nobody asked for, so an attached harness returns ``None`` and
    the activation records that honestly instead.

    Selection is never scored and never defaulted: the fallback's name
    is passed explicitly, the registry validates it is registered, and a
    registry that did not carry it would refuse here — at activation,
    before a turn ever depends on it.
    """
    if harness_attached:
        return None
    return select(CODING_FALLBACK_PIPELINE, registry=registry)


# ---------------------------------------------------------------------------
# The surface
# ---------------------------------------------------------------------------


class ChatExtensionSurface:
    """Discovery, the five-gate install, activation, and the dispatch door.

    Constructed with the pieces a runtime already owns — the ledger, the
    relational backend, the sandbox backend, the AST scanner, the
    permission mode — and wired into :class:`~paa.chat.service.ChatService`
    as its optional ``extensions``. The service turns the surface into
    per-turn grants: the capability catalogue the prompt renders and the
    dispatcher the facade mints. Nothing here reaches a model; every
    decision the surface makes (gates, policy, selection) is
    deterministic, per the spec's own rule.
    """

    def __init__(
        self,
        *,
        ledger: LedgerStore,
        db: RelationalBackend,
        home: Path | str | None = None,
        sandbox: Sandbox | None = None,
        scanner: AstSecurityScanner | None = None,
        permission_mode: PermissionMode = PermissionMode.ASK,
        allow_unverified: bool = False,
        mandate_permissions: frozenset[Permission] | None = None,
        harness_attached: bool = False,
        always_gate_risk_profile: float = 0.90,
        runtime: Runtime | None = None,
        tools_enabled: bool = False, allow_weak_isolation: bool = False,
    ) -> None:
        from paa.marketplace.installer import PackageInstaller

        self._ledger = ledger
        self._db = db
        self._home = Path(home) if home is not None else _default_home()
        self._sandbox, self._allow_weak_isolation = sandbox, allow_weak_isolation
        self._permission_mode = permission_mode
        self._mandate_permissions = mandate_permissions
        self._harness_attached = harness_attached
        # The always-gate threshold every dispatch this surface mints gates
        # on (usa.py step 3.5). Default mirrors
        # PolicySettings.always_gate_risk_profile; hosts that own settings
        # pass the configured value through.
        self._always_gate_risk_profile = always_gate_risk_profile
        # The built-in read-only catalogue (issue #64, M2): the native
        # provider's adapter holds the callables, and the registration is
        # lazy (the first catalogue read or dispatch that could use them)
        # because the registry write is async and the wiring that builds
        # this surface is not. ``tools_enabled`` is the operator's opt-in
        # (ChatSettings, default off); without the runtime there is nothing
        # to build the catalogue from, so the flag alone is inert.
        self._native = NativeAdapter()
        self._builtin_runtime = runtime if tools_enabled else None
        self._builtin_tools_done = False
        # The signature gate's own rule, passed through unchanged: a
        # local skill directory is unsigned, and installing one is an
        # explicit opt-in the operator makes — never a default this
        # surface quietly applies for them.
        self._installer = PackageInstaller(
            db,
            scanner=scanner,
            sandbox=sandbox,
            allow_unverified=allow_unverified, allow_weak_isolation=allow_weak_isolation,
        )
        self._registry = SkillRegistry(db)
        # One adapter instance for discovery and claw_hub invocation:
        # invoke reads the contract's working_dir, so a single stateless
        # adapter serves every installed skill directory. The class that
        # serves the name comes from the adapter registry — the name→factory
        # mapping is the open surface (adapters/registry.py) — while the
        # root it is handed stays this surface's own configuration.
        self._claw = adapter_for("claw_hub")(self._home)
        # PLAN:marketplace-adapter:C04 — the marketplace twin, bound to the
        # staged-bytes root. Like the claw instance it is stateless at
        # invoke time (the contract carries the skill directory), so one
        # instance serves every installed skill the five-gate flow staged.
        self._marketplace = adapter_for("marketplace")(self.installed_root)

    # -- locations ---------------------------------------------------------

    @property
    def personal_dir(self) -> Path:
        """``PAA_HOME/skills/personal`` — the operator's drop zone."""
        return self._home / "skills" / PERSONAL_DIR_NAME

    @property
    def installed_root(self) -> Path:
        """``PAA_HOME/skills/installed`` — where gated bytes are staged."""
        return self._home / "skills" / INSTALLED_DIR_NAME

    def staged_dir(self, skill_name: str, version: str) -> Path:
        """The staged location for one ``(skill, version)``.

        A dot-only name is refused before any path is built: the contract's
        own name pattern keeps dots (it is validated for filesystem use),
        but ``.`` and ``..`` are *path segments*, not names — staged under
        them the bytes would land outside ``installed/`` (or collapse onto
        one shared directory), defeating the layout this module documents.
        """
        if skill_name in (".", ".."):
            raise SkillContractError(
                "skill name must not be a dot-only path segment"
            )
        return self.installed_root / skill_name / version

    # -- discovery -----------------------------------------------------------

    async def discover(
        self, source: Path | str | None = None, *, personal: bool = False
    ) -> list[DiscoveredSkill]:
        """Enumerate the skills a source offers, without installing anything.

        ``personal=True`` reads the personal skills dir; otherwise
        ``source`` names a Claw-Hub/OpenClaw-shaped directory (a hub of
        skill subdirectories or a single skill directory — the layout
        ``claw pull`` produces). Discovery is read-only: the adapter
        builds contracts, this method keeps the directories and the
        frontmatter keys the contract does not carry, and nothing is
        registered, staged or journalled.
        """
        if personal:
            root, label = self.personal_dir, SOURCE_PERSONAL
        else:
            if source is None:
                raise PaaError(
                    "discovery needs a source directory, or personal=True for "
                    "the personal skills dir"
                )
            root, label = Path(source), SOURCE_CLAW_HUB
        # Kind-driven through the registry: 'claw_hub' names the directory
        # format being read (the same name the contracts carry), so the
        # factory that serves it is the registry's word, not this file's
        # import list.
        adapter = adapter_for("claw_hub")(root)
        contracts = await adapter.discover()
        found: list[DiscoveredSkill] = []
        for contract in contracts:
            skill_dir = Path(contract.invocation.working_dir or root)
            found.append(
                DiscoveredSkill(
                    contract=contract,
                    skill_dir=skill_dir,
                    source=label,
                    frontmatter=_read_frontmatter(skill_dir),
                )
            )
        return found

    # -- install: the five gates ---------------------------------------------

    async def install(
        self,
        skill: DiscoveredSkill,
        *,
        mode: PermissionMode | None = None,
        activate: bool = True,
    ) -> ExtensionInstallReport:
        """Install one discovered skill through all five gates.

        The gates run over an **in-memory** package built from the skill
        directory — the installer's smoke gate stages its own throwaway
        copy — so a refusal leaves zero trace by construction: no
        marketplace row, no staged files, no registry row. Only after
        the installer reports success are the *gated bytes* staged under
        ``PAA_HOME/skills/installed/<name>/<version>/`` and the contract
        rebuilt against that directory, which is what makes "what the
        smoke test ran" and "what a chat turn executes" the same files.

        ``activate=True`` (the default) registers the rebuilt contract
        immediately — the row's own flow is discover → install →
        activate — and returns the :class:`Activation` on the report.
        """
        effective_mode = mode if mode is not None else self._permission_mode
        lineage = uuid.uuid4()
        journal = ExtensionJournal(self._ledger, lineage)

        contract = skill.contract
        manifest = PackageManifest(
            package_name=contract.skill_name,
            version=contract.version,
            kind="skill",
            publisher=skill.source,
            description=contract.description[:500],
            required_permissions=[p.value for p in contract.required_permissions],
            entrypoints=[contract.invocation.entrypoint_file or "main.py"],
        )
        package = SkillPackage.from_directory(skill.skill_dir, manifest=manifest)

        report = await self._installer.install(package, mode=effective_mode)
        if not report.installed:
            await journal.refused(
                package_name=contract.skill_name,
                version=contract.version,
                source=skill.source,
                gate=report.refused_at.value if report.refused_at is not None else "unknown",
                reason=report.reason,
            )
            return ExtensionInstallReport(
                install=report,
                source=skill.source,
                skill_dir=skill.skill_dir,
                lineage=lineage,
            )

        staged = self._stage(package)
        await journal.installed(
            package_name=contract.skill_name,
            version=contract.version,
            source=skill.source,
            content_hash=package.manifest.content_hash,
            gates=[gate.value for gate in report.passed_gates],
            signature_state=report.signature_state.value,
        )

        if not activate:
            return ExtensionInstallReport(
                install=report,
                source=skill.source,
                skill_dir=skill.skill_dir,
                lineage=lineage,
            )
        activation = await self._activate_staged(
            staged, source=skill.source, frontmatter=skill.frontmatter, lineage=lineage
        )
        return ExtensionInstallReport(
            install=report,
            source=skill.source,
            skill_dir=skill.skill_dir,
            activation=activation,
            lineage=lineage,
        )

    def _stage(self, package: SkillPackage) -> Path:
        """Write the gated bytes to their installed location.

        The bytes written are the package's — the same bytes the content
        hash attests and the smoke test executed — never a re-copy of
        the source directory, which could have changed since. An
        existing staging (a re-install of the same version) is
        overwritten: the gates just re-verified these bytes, and the
        registry's ``register`` replaces a same-version row on content change.
        """
        target = self.staged_dir(package.manifest.package_name, package.manifest.version)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        for name, data in package.files.items():
            out = target / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        return target

    # -- activation -----------------------------------------------------------

    async def activate(self, skill_name: str) -> Activation:
        """Activate an installed skill by name — the row, or the staged bytes.

        Two honest cases, because the install flow has two landing states:
        an *activated* install left a registry row (this method
        re-registers it — a new audit fact on a fresh lineage, not a
        dedupe hit against the install's activation), and a
        ``--no-activate`` install left only the staged bytes under
        ``skills/installed/<name>/<version>/`` — the gates passed, the
        marketplace row exists, but no chat capability was registered.
        The second case rebuilds the contract from the staged directory
        the same way the install's own activation did, so "activate
        later by name" activates the same bytes the smoke gate ran.

        A name matching neither is the refusal it always was.
        """
        contract = await self._registry.get(skill_name, include_inactive=True)
        if contract is not None:
            working_dir = contract.invocation.working_dir
            frontmatter = _read_frontmatter(Path(working_dir)) if working_dir else {}
            return await self._activate_contract(
                contract,
                source=_source_of(contract),
                frontmatter=frontmatter,
                lineage=uuid.uuid4(),
            )
        staged = self._latest_staged(skill_name)
        if staged is not None:
            return await self._activate_staged(
                staged,
                source=SOURCE_CLAW_HUB,
                frontmatter=_read_frontmatter(staged),
                lineage=uuid.uuid4(),
            )
        raise SkillContractError(
            "no installed skill by that name", skill_name=skill_name
        )

    def _latest_staged(self, skill_name: str) -> Path | None:
        """The newest staged version of a name, or ``None``.

        The staged layout is ``installed/<name>/<version>/``; a name with
        several versions activates the highest, on the same "newest wins"
        reading an upgrade path wants. A name directory with no version
        children is not a skill and reads as absent.
        """
        if skill_name in (".", ".."):
            # The write side refuses these (staged_dir); the read side reads
            # them as absent — a dot-only name is never a staged skill, and
            # ``installed/..`` would scan outside the staging root.
            return None
        name_root = self.installed_root / skill_name
        if name_root.is_symlink() or not name_root.is_dir():
            return None
        root_resolved = self.installed_root.resolve()
        versions = [
            child
            for child in name_root.iterdir()
            if child.is_dir()
            and not child.is_symlink()
            and child.resolve().is_relative_to(root_resolved)
        ]
        if not versions:
            return None
        return max(versions, key=_staged_version_key)

    async def _verify_staged(self, staged: Path) -> str:
        """Re-verify a staged marketplace directory against its recorded install row.

        Issue #312: ``install --no-activate`` runs the five gates and records the
        package's ``manifest``, ``content_hash``, and ``signature_state`` in
        ``marketplace_packages``. Activating later must prove the staged bytes
        still match that exact digest (and that any ``valid`` signature/key trust
        still holds) rather than minting a fresh checksum over tampered files.
        """
        package_name = staged.parent.name
        version = staged.name
        files = _read_staged_files(staged)

        row = await self._db.fetch_one(
            "SELECT manifest, content_hash, signature, publisher_key, signature_state "
            "FROM marketplace_packages WHERE package_name = ? AND version = ?",
            (package_name, version),
        )
        if row is None:
            raise SkillContractError(
                "no marketplace record for staged skill",
                skill_name=package_name,
                version=version,
            )

        raw_manifest = row["manifest"]
        if not isinstance(raw_manifest, str) or not raw_manifest.strip():
            raise SkillContractError(
                "marketplace record has a missing or malformed manifest",
                skill_name=package_name,
                version=version,
            )
        try:
            manifest = PackageManifest.from_json(raw_manifest)
        except (PackageError, ValueError, TypeError) as exc:
            raise SkillContractError(
                f"marketplace record manifest is invalid: {exc}",
                skill_name=package_name,
                version=version,
            ) from exc

        if manifest.package_name != package_name or manifest.version != version:
            raise SkillContractError(
                "marketplace manifest identity does not match staged path",
                skill_name=package_name,
                version=version,
            )

        stored_hash = str(row["content_hash"] or "")
        if not stored_hash or not hmac.compare_digest(stored_hash, manifest.content_hash):
            raise SkillContractError(
                "marketplace record content_hash disagrees with manifest",
                skill_name=package_name,
                version=version,
            )

        raw_sig_state = str(row["signature_state"] or "")
        try:
            sig_state = SignatureState(raw_sig_state)
        except ValueError as exc:
            raise SkillContractError(
                f"marketplace record has unknown signature_state {raw_sig_state!r}",
                skill_name=package_name,
                version=version,
            ) from exc

        if sig_state is SignatureState.INVALID:
            raise SkillContractError(
                "marketplace record has an invalid signature state",
                skill_name=package_name,
                version=version,
            )
        if sig_state is SignatureState.UNTRUSTED_KEY:
            sig = str(row["signature"] or "")
            pub_key = str(row["publisher_key"] or "")
            if (
                manifest.signature != sig
                or manifest.publisher_key != pub_key
            ):
                raise SkillContractError(
                    "marketplace record signature fields disagree with manifest",
                    skill_name=package_name,
                    version=version,
                )
            raise SkillContractError(
                "marketplace package is signed by an untrusted key",
                skill_name=package_name,
                version=version,
            )
        # Note: SignatureState.UNVERIFIED is permitted here so that the
        # explicit two-step flow ``install --allow-unverified --no-activate``
        # followed by ``paa skills activate`` continues to work; the bytes
        # are still bound to the recorded manifest digest below.
        if sig_state is SignatureState.VALID:
            sig = str(row["signature"] or "")
            pub_key = str(row["publisher_key"] or "")
            if (
                not signing_is_secure()
                or not sig
                or not pub_key
                or manifest.signature != sig
                or manifest.publisher_key != pub_key
                or not verify(manifest.signing_bytes(), sig, pub_key)
            ):
                raise SkillContractError(
                    "marketplace record signature no longer verifies",
                    skill_name=package_name,
                    version=version,
                )
            trusted = await self._db.fetch_one(
                "SELECT key_id FROM marketplace_trusted_keys "
                "WHERE public_key = ? AND revoked_at IS NULL",
                (pub_key,),
            )
            if trusted is None:
                raise SkillContractError(
                    "marketplace publisher key is no longer trusted",
                    skill_name=package_name,
                    version=version,
                )

        if not SkillPackage(manifest, files).verify_content_hash():
            raise SkillContractError(
                "staged skill bytes do not match recorded marketplace content_hash",
                skill_name=package_name,
                version=version,
            )
        return stored_hash

    async def _activate_staged(
        self,
        staged: Path,
        *,
        source: str,
        frontmatter: Mapping[str, Any],
        lineage: uuid.UUID,
    ) -> Activation:
        """Register the contract rebuilt against the verified staged directory."""
        verified_hash = await self._verify_staged(staged)
        # Kind-driven through the registry, like every other adapter choice
        # here: the staged bytes are claw_hub format, and the factory for
        # that name is looked up, not imported by class.
        adapter = adapter_for("claw_hub")(staged)
        contract = adapter.build_contract(staged)
        contract = SkillContract.parse(
            {
                **contract.model_dump(),
                "skill_name": staged.parent.name,
                "version": staged.name,
                "provider": "marketplace",
                "source_checksum": verified_hash,
                "source_uri": staged.resolve().as_uri(),
            }
        )
        return await self._activate_contract(
            contract, source=source, frontmatter=frontmatter, lineage=lineage
        )

    async def _activate_contract(
        self,
        contract: SkillContract,
        *,
        source: str,
        frontmatter: Mapping[str, Any],
        lineage: uuid.UUID,
    ) -> Activation:
        """Register one contract and journal its activation."""
        await self._registry.register(contract)
        pipeline: str | None = None
        if str(frontmatter.get("kind") or "") == _CODING_KIND:
            resolved = resolve_coding_pipeline(
                self._pipeline_registry(), harness_attached=self._harness_attached
            )
            pipeline = resolved.name if resolved is not None else None
        journal = ExtensionJournal(self._ledger, lineage)
        await journal.activated(
            skill_name=contract.skill_name,
            version=contract.version,
            provider=contract.provider,
            source=source,
            pipeline=pipeline,
        )
        return Activation(
            skill_name=contract.skill_name,
            version=contract.version,
            provider=contract.provider,
            source=source,
            pipeline=pipeline,
            lineage=lineage,
        )

    def _pipeline_registry(self) -> PipelineRegistry:
        """The pipeline registry this surface selects coding loops through.

        Built per call: the local directory can change under a
        long-lived surface, and a selection made against a stale
        registry is a selection the operator never made.
        """
        return PipelineRegistry(local_dir=self._home / "pipelines")

    # -- MCP tools as chat capabilities ---------------------------------------

    async def install_mcp_server(
        self,
        server_command: Sequence[str],
        *,
        version: str = "0.1.0",
    ) -> list[Activation]:
        """Expose a self-hosted MCP server's tools as chat capabilities.

        An MCP server is not a file package this runtime can gate, so it
        does not ride the five-gate installer; it rides the existing
        adapter's own enforcement instead — discovery refuses to run
        without a sandbox, the tool allowlist is
        ``manifest ∩ mandate ∩ policy``, and every invocation is
        journalled on its own lineage by the adapter itself. What this
        method adds is the *activation*: each granted tool becomes a
        registry row (a chat capability) with an EXTENSION_ACTIVATED
        record, on one shared lineage for the server's set.
        """
        if self._sandbox is None:
            raise SkillContractError(
                "installing an MCP server as a chat capability requires a "
                "sandbox; none was provided",
            )
        # Kind-driven through the registry: 'mcp_server' is the modality
        # this method exists to install, and the factory that serves it is
        # the registry's word. The arguments stay here because they are the
        # caller's configuration, which no registry could know.
        adapter = adapter_for("mcp_server")(
            list(server_command),
            version=version,
            sandbox=self._sandbox,
            permission_mode=self._permission_mode,
            mandate_permissions=self._mandate_permissions,
            ledger=self._ledger,
        )
        contracts = await adapter.discover()
        if not contracts:
            log.warning("chat.extensions.mcp_no_granted_tools", command=server_command[0])
            return []
        lineage = uuid.uuid4()
        return [
            await self._activate_contract(
                contract, source=SOURCE_MCP, frontmatter={}, lineage=lineage
            )
            for contract in contracts
        ]

    # -- native (first-party) callables as chat capabilities ---------------

    async def register_native_skill(self, contract: SkillContract, fn: NativeCallable) -> None:
        """Register one first-party callable as a dispatchable chat capability.

        The two halves of a native capability: the adapter table binding
        (:meth:`NativeAdapter.register` — the callable the ``native``
        provider dispatches to, in-process) and the skills-registry row
        (the catalogue line the prompt renders and the contract the USA
        resolves at dispatch time). No ``EXTENSION_ACTIVATED`` row: unlike
        every other provider, a native callable is *first-party code
        shipped with the runtime*, not a package the five gates cleared —
        the registry row is the live state, and every dispatch journals
        its own ``TOOL_CALL_*`` rows through the same door as any skill.

        A name an operator-installed capability already holds is
        **refused** (:class:`~paa.core.errors.SkillContractError`): the
        registry is keyed by name alone, so a blind register would
        silently replace the installed skill's row with a first-party
        one. The operator's install wins over a shipped catalogue by
        precedence, loudly.
        """
        existing = await self._registry.get(contract.skill_name, include_inactive=True)
        if existing is not None and existing.provider != "native":
            raise SkillContractError(
                "a capability installed through the gates already holds this name",
                skill_name=contract.skill_name,
            )
        self._native.register(contract, fn)
        await self._registry.register(contract)

    async def _ensure_builtin_tools(self) -> None:
        """Register the built-in read-only catalogue once, if it was enabled.

        Degrade-never-raise (the chat surface's own posture): a failed
        registration is logged once and the flag still flips — the
        catalogue then simply lacks the built-ins, which is exactly the
        no-tools posture rather than a broken turn.
        """
        if self._builtin_tools_done or self._builtin_runtime is None:
            return
        self._builtin_tools_done = True
        from paa.chat.native_tools import register_builtin_tools

        try:
            await register_builtin_tools(self, self._builtin_runtime)
        except Exception as exc:  # degrade, never raise (the chat surface's own posture)
            log.warning(
                "chat.builtin_tools_registration_failed",
                error=str(exc)[:200],
            )

    # -- the catalogue and the dispatch door ------------------------------------

    async def capability_catalogue(self) -> list[SkillContract]:
        """The active skills a chat turn may use, filtered by policy.

        Only what a turn could actually dispatch is surfaced — the same
        rule the MCP adapter states for discovery — so a capability the
        active mode would refuse never reaches a prompt. Ordered by
        name; the prompt render is a pure function of this list. With
        ``tools_enabled`` set, the built-in read-only catalogue registers
        here, lazily, before the list is read (issue #64, M2).

        A ``native`` row is offered only when this surface's own adapter
        actually holds its callable. The registry is persistent state:
        rows a previous ``tools_enabled`` session wrote survive the
        flag being lowered, and without this leg they would keep the
        ``[capabilities]`` section advertising first-party tools a
        flag-off session can only dispatch into ``no native callable
        registered`` failures. The adapter table is the truth a native
        row is dispatchable *here*; a stale row reads as "not offered",
        and a dispatch typed against it still fails honestly on the
        adapter's own refusal.
        """
        await self._ensure_builtin_tools()
        granted = self._grants()
        active = await self._registry.list_active()
        bound = {contract.skill_name for contract in await self._native.discover()}
        return [
            contract
            for contract in active
            if not contract.missing_permissions(granted)
            and (contract.provider != "native" or contract.skill_name in bound)
        ]

    async def dispatch_skill(
        self,
        skill_name: str,
        arguments: Mapping[str, Any],
        *,
        session_id: uuid.UUID,
    ) -> SkillResult:
        """Run one skill for one chat turn: policy, sandbox, coder journal.

        The dispatch is the USA's own pipeline — arguments validated
        against the contract's input schema, the permission check fired
        *before* any sandbox boots, the adapter invoked under
        containment, the output validated against the output schema —
        wrapped in the coder journal's ADR-0046 order on a fresh
        per-call lineage, the same shape ``paa mcp serve`` gives its
        mediated tool calls. A policy refusal is journalled
        ``TOOL_CALL_DENIED`` and re-raised; a crash is journalled
        ``TOOL_CALL_FAILED`` and re-raised; only a completed call
        returns.

        The permission check is ``manifest ∩ mandate ∩ policy`` — the
        same three legs the MCP adapter enforces at invoke time — so a
        mandate configured for this surface binds every provider the
        catalogue serves, not only the ones whose discovery filtered by
        it. A skill hidden from the prompt by its mandate cannot be
        dispatched by name either.
        """
        from paa.coder.journal import LedgerToolJournal, args_preview_redacted, args_sha256_of
        from paa.coder.loop import ToolCtx
        from paa.sandbox.base import IsolationLevel

        contract = await self._registry.get(skill_name)
        if contract is None:
            # The built-ins register lazily; a directive typed directly by
            # the user (no catalogue round first) still needs them resolved.
            await self._ensure_builtin_tools()
            contract = await self._registry.get(skill_name)
        if contract is None:
            raise SkillContractError(
                "skill is unknown or inactive", skill_name=skill_name
            )

        lineage = uuid.uuid4()
        isolation = (
            self._sandbox.isolation_level
            if self._sandbox is not None
            else IsolationLevel.NONE
        )
        ctx = ToolCtx(
            session_id=str(session_id),
            call_id=uuid.uuid4().hex,
            tool=skill_name,
            args_sha256=args_sha256_of(dict(arguments)),
            args_preview_redacted=args_preview_redacted(skill_name, dict(arguments)),
            isolation_level=isolation,
        )
        journal = LedgerToolJournal(self._ledger, lineage)
        await journal.before(ctx)  # TOOL_CALL_PROPOSED — before gate and effect

        usa = self._usa_for(contract)
        try:
            # The mandate leg, at the dispatch door — the same intersection
            # the catalogue filtered by and the MCP adapter enforces at
            # invoke: the USA's gate sees only the mode, so without this
            # check a claw_hub skill the mandate excludes (hidden from the
            # prompt) would still execute when invoked by name. Inside the
            # refusal boundary so the denial is journalled, like every
            # other pre-execution refusal this door raises.
            _enforce_dispatch_gates(
                contract=contract, grants=self._grants(),
                mode=self._permission_mode,
                isolation=isolation,
                allow_weak=self._allow_weak_isolation,
            )
            result = await usa.dispatch(
                skill_name,
                dict(arguments),
                mode=self._permission_mode,
                sandbox=self._sandbox,
                correlation_id=str(lineage),
            )
        except PaaError as exc:
            # A refusal before execution (unknown skill, invalid args,
            # permission denied): DENIED, then the refusal propagates.
            await journal.denied(ctx, str(exc)[:_MAX_REASON_CHARS])
            raise
        except Exception:
            await journal.after(ctx, ok=False, result_sha=None)
            raise
        if result.ok and result.output_valid:
            await journal.after(ctx, ok=True, result_sha=_output_digest(result.output))
        else:
            await journal.after(ctx, ok=False, result_sha=None)
            if result.ok:
                # ``ok`` but ``output_valid=False``: the skill exited fine and
                # returned garbage. The ledger row above already says the call
                # failed, so the returned result must say the same — otherwise
                # the audit record and the conversation disagree, and the model
                # reads a success the ledger denies.
                result = result.model_copy(
                    update={
                        "ok": False,
                        "error": result.error
                        or "the skill's output failed the output gate",
                    }
                )
        return result

    async def dispatch_skill_text(
        self,
        skill_name: str,
        arguments: Mapping[str, Any],
        *,
        session_id: uuid.UUID,
    ) -> str:
        """:func:`dispatch_skill`, rendered for the prompt (:func:`render_skill_result`)."""
        result = await self.dispatch_skill(skill_name, arguments, session_id=session_id)
        return render_skill_result(skill_name, result)

    def _usa_for(self, contract: SkillContract) -> UnifiedSkillAdapter:
        """A USA bound to the adapter this contract's provider needs.

        Built per dispatch, because ``mcp_server`` contracts each carry
        their own server command — a single provider→adapter map cannot
        serve two servers, and pretending it could would dispatch one
        server's tool to another's process. The USA itself is stateless;
        construction is a dict build. Which *factory* serves a provider is
        the adapter registry's word (``adapter_for`` — the open surface),
        while the arguments each modality needs stay here, because the
        constructors genuinely differ: an MCP server's command rides the
        contract, the claw_hub adapter is the shared root-bound instance
        built at construction, the marketplace adapter is the same
        shape bound to the staged-bytes root (PLAN:marketplace-adapter:C04),
        and ``native`` is the surface's own adapter instance — one table
        of the first-party callables registered on it, so the dispatch
        stays in-process exactly the adapter documents.
        """
        adapter: SkillAdapter | None = None
        if contract.provider == "mcp_server":
            adapter = adapter_for(contract.provider)(
                list(contract.invocation.server_command),
                sandbox=self._sandbox,
                permission_mode=self._permission_mode,
                mandate_permissions=self._mandate_permissions,
                ledger=self._ledger,
            )
        elif contract.provider == "claw_hub":
            adapter = self._claw
        elif contract.provider == "marketplace":
            adapter = self._marketplace
        elif contract.provider == "native":
            # The surface's own adapter: one instance holds every
            # first-party callable registered on it, so unlike the
            # mcp_server arm there is nothing per-contract to construct.
            adapter = self._native
        return UnifiedSkillAdapter(
            self._registry,
            [adapter] if adapter else [],
            always_gate_risk_profile=self._always_gate_risk_profile,
            allow_weak_isolation=self._allow_weak_isolation,
        )

    def _grants(self) -> frozenset[Permission]:
        """The ``mandate ∩ policy`` legs, tighten-only (the adapter's rule)."""
        granted = self._permission_mode.granted
        if self._mandate_permissions is not None:
            granted &= self._mandate_permissions
        return granted


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _default_home() -> Path:
    """``PAA_HOME`` from settings — the same root everything else uses."""
    from paa.config import get_settings

    return get_settings().home


def _read_frontmatter(skill_dir: Path) -> dict[str, Any]:
    """The SKILL.md frontmatter of a directory, or an empty mapping.

    Read through the adapter's own parser so the contract and the flow
    agree on what the file said. A missing or malformed file yields
    ``{}`` rather than raising: by the time this runs the adapter has
    already built a contract from the same file, so a failure here is a
    directory that changed underneath the flow — the flow carries on
    with no extension keys rather than dying mid-install.
    """
    # Not an adapter_for site, on purpose: the registry's table is name →
    # adapter *factory*, and parse_skill_md is the parser the claw_hub
    # format publishes beside its class — a format detail every directory
    # this flow reads shares, not a dispatchable modality with a door of
    # its own. Imported at this its only use, like PackageInstaller in
    # __init__, so the top import list names no adapter class by name.
    from paa.skills.adapters.claw_hub import parse_skill_md

    skill_file = skill_dir / "SKILL.md"
    try:
        frontmatter, _ = parse_skill_md(skill_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, PaaError):
        # ``UnicodeDecodeError`` is a ValueError, not an OSError — without
        # it a present-but-not-UTF-8 SKILL.md escapes the total-``{}``
        # contract this helper documents and crashes the caller.
        return {}
    return frontmatter if isinstance(frontmatter, dict) else {}


def _read_staged_files(staged: Path) -> dict[str, bytes]:
    """Read all regular files under ``staged``, refusing any symlink."""
    if staged.is_symlink() or not staged.is_dir():
        raise SkillContractError(
            "staged skill path is not a real directory",
            path=str(staged),
        )
    files: dict[str, bytes] = {}
    for path in sorted(staged.rglob("*")):
        if path.is_symlink():
            raise SkillContractError(
                "staged skill directory contains a symlink",
                path=str(path),
            )
        if path.is_file():
            files[path.relative_to(staged).as_posix()] = path.read_bytes()
    return files


def _source_of(contract: SkillContract) -> str:
    """The closed-vocabulary source label for a contract's provider."""
    if contract.provider == "mcp_server":
        return SOURCE_MCP
    return SOURCE_CLAW_HUB


def _output_digest(output: Any) -> str:
    """The result digest the ledger row carries, over the output's JSON.

    Guarded the same way :func:`render_skill_result` guards its body: an
    output the JSON encoder cannot take is hashed through its repr, so a
    successful call whose payload carries a non-JSON value still gets a
    completed TOOL_CALL row — not a crash between ``before`` and
    ``after`` that leaves the row outcome-less.
    """
    return hashlib.sha256(_json_or_repr(output).encode("utf-8")).hexdigest()


#: A staged version directory's name is a semver string
#: (:data:`~paa.skills.contracts.SEMVER_PATTERN`); ordering them by name is
#: not version order — ``"9.0.0" > "10.0.0"`` and ``"1.0.0" < "1.0.0-rc1"``
#: as strings — so "newest wins" must parse before it compares.
_SEMVER_DIR_RE = re.compile(SEMVER_PATTERN)


def _staged_version_key(path: Path) -> tuple[int, int, int, int, tuple[Any, ...]]:
    """A version-order sort key for a staged version directory name.

    Parses ``MAJOR.MINOR.PATCH[-prerelease]`` the way the contract's own
    ``version_tuple`` orders: numerically on the core triple, a release
    above any pre-release of the same core (semver.org rule 4), and
    pre-release identifiers dot-separated, numeric before alphanumeric
    (rule 11). A directory name that is not a version at all sorts below
    every parseable version, deterministically by name — out-of-contract
    names never win "newest" by accident.
    """
    match = _SEMVER_DIR_RE.fullmatch(path.name)
    if match is None:
        return (-1, -1, -1, 0, (path.name,))
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    prerelease = match.group(4)
    if prerelease is None:
        return (major, minor, patch, 1, ())
    tokens = tuple(
        (0, int(token), "") if token.isdigit() else (1, 0, token)
        for token in prerelease.split(".")
    )
    return (major, minor, patch, 0, tokens)


def _enforce_dispatch_gates(
    *,
    contract: SkillContract,
    grants: frozenset[Permission],
    mode: PermissionMode,
    isolation: IsolationLevel,
    allow_weak: bool,
) -> None:
    """Enforce mandate permissions and real containment before USA dispatch (#313)."""
    missing = contract.missing_permissions(grants)
    if missing:
        raise PermissionDeniedError(
            missing=[p.value for p in missing],
            mode=mode.value,
        )
    if contract.provider != "native" and not isolation.is_real_containment:
        level_name = isolation.name.lower()
        if not allow_weak:
            raise PermissionDeniedError(
                missing=[
                    f"REAL_CONTAINMENT_REQUIRED: third-party skill {contract.skill_name!r} "
                    f"(provider={contract.provider}) requires real containment "
                    f"(NAMESPACE or better), got {level_name}"
                ],
                mode=mode.value,
            )
        log.warning(
            "chat.extensions.weak_isolation_opt_in",
            skill=contract.skill_name,
            provider=contract.provider,
            isolation_level=level_name,
        )

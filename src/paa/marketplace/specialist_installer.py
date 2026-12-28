"""The specialist installer — the five gates, plus the §7.3 specialist tail.

A ``specialist`` .paapkg is implementation code with a trust claim attached,
so it installs through the marketplace's existing gate order, in order —
with the delegation split stated exactly (see "Ownership boundaries"
below: signature and content hash are this module's own, stricter gates;
the AST and permission gates run the shared installer's gate bodies; the
smoke gate is a parallel implementation of the shared smoke contract):

    signature   (this module's own gate, stricter than the shared
     |          installer's: Ed25519 under a trusted publisher key only;
     |          §7.1 is explicit that the HMAC fallback is not proof of
     |          publisher identity, so an insecure backend refuses — fail
     |          closed, with no unsigned-install opt-in on this path)
     v
    content hash (this module's own gate: the manifest's signed content
     |          hash, then the closed declaration's own ``content_digest``
     |          over the same bytes)
     v
    declaration (the closed §7.2 contract —
     |          :class:`~paa.marketplace.specialist_package.
     |          SpecialistDeclaration.parse` — plus identity cross-checks
     |          and every archive member through the existing path rules)
     v
    compatibility (declaration schema version, runtime/ABI range,
     |          ``requires_paa`` floor on the facade axis, dependency pins
     |          checked against the installed environment *honestly* — a
     |          pin that cannot be verified in-process is operator-attested
     |          or refused, never passed silently)
     v
    the gates   (the AST scan and permissions run the shared installer's
     |          own gate bodies — the ``_gate_ast``/``_gate_permissions``
     |          methods of :class:`~paa.marketplace.installer.
     |          PackageInstaller`, called on an instance this module
     |          constructs: the same code every other kind runs, though
     |          reached through its private seams — a named coupling)
     v
    smoke       (a parallel implementation of the shared smoke contract,
     |          not the shared gate body: staged in isolation,
     |          wall-clocked under the sandbox; the v1 pass bar is honest
     |          and narrow — the declared entrypoint resolves in the
     |          staged tree and exits 0 under containment within the
     |          budget; behavioural conformance is wave 7)
     v
    harness     (the declared harness kind and mediation mode must be
     |          expressible by the runtime — the known harness kinds and
     |          mediation modes; deeper conformance is wave 7)
     v
    routing     (trusted routing needs recorded Gate 2 evaluation evidence
     |          at or above ADR-0059's 95% threshold on the declaration's
     |          own corpus version; this installer *accepts* recorded
     |          evidence — it never runs a corpus, that is wave 7. Without
     |          qualifying evidence the capability installs as an UNPROVEN
     |          CLAIM, never trusted-routing eligible; a request for
     |          trusted routing without evidence refuses)
     v
    review      (the human boundary for new publisher trust or an
     |          elevated ask — refuse-by-default, approver-kind human
     |          where the review is required, never model-decided)
     v
    register    (one row, written once, only after every gate passed:
     |          package digest, manifest digest, signer identity and the
     |          full gate-evidence list, into the specialist evidence
     |          table this module owns)

The closing rule of §7.2 is the installer's constitution: the package
metadata is a **request** for authority, never the authority. Every gate
here records the request and checks it against something the *host*
holds — a trusted key row, the running runtime, the operator's mandate,
the operator's Gate 2 record, a human's decision. Nothing on the
declaration side grants anything.

Ownership boundaries, stated exactly:

* the five existing gates split three ways, and the split is the honesty:
  the AST and permission gates are *delegated* — they run the shared
  installer's own gate bodies (its ``_gate_ast``/``_gate_permissions``
  methods, on the PackageInstaller instance this module constructs), so
  they cannot drift from the gates every other kind runs; the signature
  and content-hash gates are this module's own, because the specialist
  flow is stricter (no unsigned opt-in, plus the declaration digest); and
  the smoke gate is a parallel reimplementation of the shared smoke
  contract — same pass bar (staged, contained, exit 0 in budget), this
  module's own body;
* the ``marketplace_packages`` row (and its SQL ``kind`` CHECK) is not
  this flow's registry: specialist installs register in their own
  evidence table (:data:`SPECIALIST_REGISTRY_TABLE`), whose shape is
  defined here, in the module that owns the evidence. Growing the shared
  table's CHECK is a storage-migration decision this wave does not own;
* failed installation leaves zero trace — no row, no staged directory —
  and an update is a NEW content-addressed version: a re-offer of an
  existing ``(name, version)`` under a different digest refuses rather
  than mutate what a stable identity already attests.

v1 deferrals (each named where it bites): no ledger event vocabulary for
specialist installs (the evidence rides the registry row); harness
bindings for the external kinds are resolved at dispatch, not at install;
the smoke gate proves resolution-and-exit-0, not behavioural conformance;
and the replacement transaction is crash-recoverable — registration holds a
per-package ``flock`` lock and writes an atomic transaction marker
(``.<version>.tx.json``) across ``prepared -> backup_moved ->
staging_promoted -> db_committed``, so boot reconciliation distinguishes
live installs from crashed ones and restores or finalizes using digest
verification against the registry row rather than trusting hidden
directory names alone.
"""

from __future__ import annotations

import enum
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import sys
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import structlog

from paa.core.types import PermissionMode
from paa.improve.gate import DECISION_APPROVED, DECISION_REJECTED, HumanDecision
from paa.marketplace.installer import PackageInstaller, _unsafe_member_reason
from paa.marketplace.package import SPECIALIST_KIND, SkillPackage
from paa.marketplace.signing import SignatureState, signing_is_secure, verify
from paa.marketplace.specialist_package import (
    MANIFEST_SCHEMA_VERSION,
    MEDIATION_MODES,
    TRUSTED_SIGNATURE_ALGORITHM,
    InstallGateEvidence,
    SpecialistDeclaration,
)
from paa.marketplace.specialist_runtime import SpecialistInstallRecord
from paa.sandbox.base import IsolationLevel
from paa.storage.relational.base import RelationalBackend

__all__ = [
    "REVIEW_ARTIFACT_NAME",
    "ROUTING_TRUST_THRESHOLD",
    "SPECIALIST_REGISTRY_TABLE",
    "RoutingEvidence",
    "SpecialistCapabilityReview",
    "SpecialistInstallOutcome",
    "SpecialistInstallReport",
    "SpecialistInstaller",
    "SpecialistRefusal",
    "SpecialistReviewApprover",
    "specialist_review_refusal",
]

log = structlog.get_logger(__name__)

#: The evidence row's home. One table, owned by this module: the shared
#: ``marketplace_packages`` table's ``kind`` CHECK is a storage-migration
#: decision this wave does not own, and a specialist's registry row carries
#: fields that table has no columns for (manifest digest, signer key id,
#: the gate-evidence list), so the shape is defined here instead — additively,
#: beside the shared table, never instead of it for the other kinds.
SPECIALIST_REGISTRY_TABLE = "marketplace_specialist_packages"

#: The DDL for the evidence row. Plain ``TEXT`` columns and one UNIQUE
#: constraint, so the same statement serves both relational engines; the
#: JSON columns are typed by the code that reads them, not by the schema.
_SPECIALIST_REGISTRY_DDL = (
    f"CREATE TABLE IF NOT EXISTS {SPECIALIST_REGISTRY_TABLE} ("
    " id TEXT PRIMARY KEY,"
    " package_name TEXT NOT NULL,"
    " version TEXT NOT NULL,"
    " package_digest TEXT,"
    " content_digest TEXT NOT NULL,"
    " manifest_digest TEXT NOT NULL,"
    " publisher_key_id TEXT NOT NULL,"
    " publisher_key TEXT NOT NULL,"
    " signature TEXT NOT NULL,"
    " signature_state TEXT NOT NULL,"
    " routing_status TEXT NOT NULL,"
    " declaration TEXT NOT NULL,"
    " gate_evidence TEXT NOT NULL,"
    " install_evidence TEXT NOT NULL,"
    " installed_at TEXT NOT NULL,"
    " CONSTRAINT uq_specialist_pkg UNIQUE (package_name, version)"
    ")"
)

#: The archive member that carries the closed declaration.
_DECLARATION_MEMBER = "specialist.json"

#: The largest declaration the loader will read. A declaration is metadata:
#: a megabyte is already a catalogue rather than a declaration.
_MAX_DECLARATION_BYTES = 1024 * 1024

#: The most characters of package-derived text (a member name, a field
#: value, a remote-style fragment) a refusal reason may quote. Package
#: bytes are the publisher's word, and a reason is the project's own.
_MAX_FRAGMENT_CHARS = 64

#: The most characters of a refusal reason carried into evidence detail —
#: the same budget every journal reason in this tree uses.
_MAX_REASON_CHARS = 200

#: ADR-0059 §3: routing to a capability is trusted only at the operator's
#: Gate 2, on the routing eval's deterministic assertions, at 95%.
ROUTING_TRUST_THRESHOLD: Final = 0.95

#: The routing statuses a row can record. ``trusted`` only after Gate 2
#: evidence at/above threshold; ``unproven_claim`` is the honest default —
#: an installed capability nobody has evaluated is a claim, and the row
#: says so.
ROUTING_TRUSTED = "trusted"
ROUTING_UNPROVEN = "unproven_claim"

#: The install-review artifact staged beside the bytes: the human's
#: recorded decision travels with the bytes it cleared (the same rule as
#: the pipeline flow's ``capability-review.json``).
REVIEW_ARTIFACT_NAME = "specialist-install.json"

#: The smoke gate's wall-clock budget, passed to the sandbox — the same
#: default the shared installer uses.
_SMOKE_TIMEOUT_SECONDS = 20.0

#: The installed tree under ``PAA_HOME``: ``specialists/installed/
#: <name>/<version>/`` — the content-addressed layout the pipeline flow
#: established, scanned shape for the runtime loader (§7.4, wave 7).
_INSTALLED_SUBPATH = ("specialists", "installed")

#: Schema identifier for the per-package replacement transaction marker
#: written by :meth:`SpecialistInstaller._register` and consumed by
#: :meth:`~paa.marketplace.specialist_registry.SpecialistInstallRegistry.reconcile_staging`.
TX_MARKER_SCHEMA: Final = "specialist-install-tx/1"

#: Persistent lock directory under ``installed_root`` holding per-package
#: ``flock`` files. Kept outside ``installed/<name>/`` so failed first
#: installs leave the package directory completely empty.
_LOCK_DIR_NAME: Final = ".locks"

#: Filename suffix for the per-version transaction marker sibling.
_TX_MARKER_SUFFIX: Final = ".tx.json"

#: A dependency pin this installer can verify in-process: an exact
#: ``==`` pin on a dotted-numeric version. Anything else (ranges, extras,
#: markers) cannot be checked without a specifier library, and is honest
#: about that instead of guessing.
_VERIFIABLE_PIN = re.compile(r"^==(\d+(?:\.\d+)*)$")

#: An entrypoint the smoke gate can verify in v1: a Python file, because
#: the AST gate scans exactly the ``*.py`` sources, and a Python that the
#: scan did not read is a Python that never runs (the shared installer's
#: own coverage rule, restated).
_SMOKE_ENTRYPOINT_SUFFIX = ".py"


class SpecialistRefusal(str, enum.Enum):
    """The closed refusal vocabulary. Each code names one way a specialist
    install can fail, so a caller (and a test) matches on the code, never
    on prose."""

    SIGNING_INSECURE = "SPECIALIST_SIGNING_INSECURE"
    SIGNATURE_MISSING = "SPECIALIST_SIGNATURE_MISSING"
    SIGNATURE_INVALID = "SPECIALIST_SIGNATURE_INVALID"
    SIGNER_UNTRUSTED = "SPECIALIST_SIGNER_UNTRUSTED"
    DIGEST_MISMATCH = "SPECIALIST_DIGEST_MISMATCH"
    IDENTITY_MISMATCH = "SPECIALIST_IDENTITY_MISMATCH"
    DECLARATION_INVALID = "SPECIALIST_DECLARATION_INVALID"
    MEMBER_UNSAFE = "SPECIALIST_MEMBER_UNSAFE"
    ENTRYPOINT_MISSING = "SPECIALIST_ENTRYPOINT_MISSING"
    DIGEST_CONFLICT = "SPECIALIST_DIGEST_CONFLICT"
    SCHEMA_VERSION_UNSUPPORTED = "SPECIALIST_SCHEMA_VERSION_UNSUPPORTED"
    RUNTIME_UNSUPPORTED = "SPECIALIST_RUNTIME_UNSUPPORTED"
    REQUIRES_PAA_EXCLUDED = "SPECIALIST_REQUIRES_PAA_EXCLUDED"
    DEPENDENCY_UNSATISFIED = "SPECIALIST_DEPENDENCY_UNSATISFIED"
    DEPENDENCY_UNVERIFIED = "SPECIALIST_DEPENDENCY_UNVERIFIED"
    AST_REFUSED = "SPECIALIST_AST_REFUSED"
    PERMISSION_OVERBROAD = "SPECIALIST_PERMISSION_OVERBROAD"
    SMOKE_FAILED = "SPECIALIST_SMOKE_FAILED"
    HARNESS_UNKNOWN = "SPECIALIST_HARNESS_UNKNOWN"
    ROUTING_UNPROVEN = "SPECIALIST_ROUTING_UNPROVEN"
    REVIEW_REFUSED = "SPECIALIST_REVIEW_REFUSED"
    REVIEW_NOT_HUMAN = "SPECIALIST_REVIEW_NOT_HUMAN"
    STAGE_FAILED = "SPECIALIST_STAGE_FAILED"


class SpecialistInstallOutcome(str, enum.Enum):
    INSTALLED = "installed"
    REFUSED = "refused"


#: The decision seam (the pipeline flow's ``ReviewApprover`` pattern):
#: something that can rule on a specialist review. The host owns what it
#: is — a human at a terminal, a scripted answer in a test — and the flow
#: only ever calls it. A model is never wired here.
SpecialistReviewApprover = Callable[
    ["SpecialistCapabilityReview"], Awaitable[HumanDecision]
]

#: An injectable monotonic read, for tests that want to observe (or
#: bound) the smoke gate's wall time without sleeping.
Clock = Callable[[], float]


@dataclass(frozen=True, slots=True)
class RoutingEvidence:
    """Recorded Gate 2 evaluation evidence, presented to the installer.

    The installer **accepts** evidence; it never runs a corpus (that is
    wave 7). The fields are exactly what §7.3 step 8 judges: which corpus,
    what score, and whose Gate 2 decision carried it. Anything less — no
    evidence, a foreign corpus, a non-human approver — is not evidence,
    and the trusted lane refuses rather than grade it.
    """

    corpus_version: str
    score: float
    approver_kind: str
    approver_id: str
    note: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.score, bool) or not 0.0 <= self.score <= 1.0:
            raise ValueError("RoutingEvidence.score must be within [0.0, 1.0]")
        if not self.corpus_version.strip():
            raise ValueError("RoutingEvidence.corpus_version must be non-empty")
        if not self.approver_kind.strip() or not self.approver_id.strip():
            raise ValueError(
                "RoutingEvidence needs a non-empty approver kind and id — "
                "evidence without a recorded decider is not Gate 2 evidence"
            )


@dataclass(frozen=True, slots=True)
class SpecialistCapabilityReview:
    """The deterministic artifact a human rules on: the specialist's ask,
    in full (the C8.1 human-gate pattern, instantiated for §7.3 step 9).

    Every field is derived from the gated bytes and the declaration —
    nothing is a model's opinion. The ask is recorded even where the
    mandate check refused it: a human reviewing an over-broad package
    should see *what it asked for*, and the gate verdict beside it.
    """

    package_name: str
    version: str
    content_digest: str
    manifest_digest: str
    publisher_key_id: str
    harness_kind: str
    mediation_mode: str
    evidence_tier_cap: str
    write_scope: tuple[str, ...]
    env_allowlist: tuple[str, ...]
    required_permissions: tuple[str, ...]
    declared_capabilities: tuple[str, ...]
    limits: Mapping[str, Any]
    resume_policy: str
    idempotency_semantics: str
    routing_status: str
    trusted_routing: bool
    review_required: bool

    def to_json(self, decision: HumanDecision) -> dict[str, Any]:
        """The artifact as it is staged (and as the registry row reads)."""
        return {
            "package_name": self.package_name,
            "version": self.version,
            "content_digest": self.content_digest,
            "manifest_digest": self.manifest_digest,
            "publisher_key_id": self.publisher_key_id,
            "harness_kind": self.harness_kind,
            "mediation_mode": self.mediation_mode,
            "evidence_tier_cap": self.evidence_tier_cap,
            "write_scope": list(self.write_scope),
            "env_allowlist": list(self.env_allowlist),
            "required_permissions": list(self.required_permissions),
            "declared_capabilities": list(self.declared_capabilities),
            "limits": dict(self.limits),
            "resume_policy": self.resume_policy,
            "idempotency_semantics": self.idempotency_semantics,
            "routing_status": self.routing_status,
            "trusted_routing": self.trusted_routing,
            "review_required": self.review_required,
            "decision": decision.to_json(),
        }


@dataclass(slots=True)
class SpecialistInstallReport:
    """The caller-facing outcome of one specialist install attempt.

    ``gate_evidence`` is the §7.3 record the registry row persists: one
    :class:`~paa.marketplace.specialist_package.InstallGateEvidence` per
    gate that ran, in flow order — on a refusal, every gate up to and
    including the one that refused. A fresh install regenerates the whole
    list; no evidence ever survives from a previous attempt.
    """

    outcome: SpecialistInstallOutcome
    package_name: str
    version: str
    passed_gates: list[str] = field(default_factory=list)
    gate_evidence: list[InstallGateEvidence] = field(default_factory=list)
    refusal_code: SpecialistRefusal | None = None
    refused_at: str | None = None
    reason: str | None = None
    signature_state: SignatureState = SignatureState.UNVERIFIED
    content_digest: str = ""
    manifest_digest: str = ""
    routing_status: str = ROUTING_UNPROVEN
    review: SpecialistCapabilityReview | None = None
    decision: HumanDecision | None = None
    staged: Path | None = None
    # The join fields the §7.4 runtime's record projects from (additive,
    # set during the flow; meaningful on a clean install only):
    declaration: SpecialistDeclaration | None = None
    package_digest: str = ""

    @property
    def installed(self) -> bool:
        return self.outcome is SpecialistInstallOutcome.INSTALLED


async def specialist_review_refusal(review: SpecialistCapabilityReview) -> HumanDecision:
    """The absent-approver answer: refuse, naming the absence.

    The default when a host wires no decision seam. An install that
    cannot ask must not silently install — a gate decided by nobody is
    the one thing worse than a gate decided by a model.
    """
    return HumanDecision(
        decision=DECISION_REJECTED,
        approver_kind="installer",
        approver_id="unwired-specialist-review",
        note=f"no approver was wired; the specialist install of {review.package_name} "
        "refuses by default",
    )


class SpecialistInstaller:
    """Runs the marketplace's five gates in their existing order (delegated
    or own, per the module docstring's ownership split), then the specialist tail.

    Constructed with the pieces a runtime already owns (the relational
    backend, the AST scanner, the sandbox, the permission mode) plus the
    inputs the *operator* owns: the host mandate (what the declaration's
    ask may be checked against), the recorded Gate 2 routing evidence,
    whether trusted routing is requested, whether dependency pins may be
    operator-attested when they cannot be verified in-process, and the
    review approver seam. Nothing here reaches a model.
    """

    def __init__(
        self,
        db: RelationalBackend,
        *,
        scanner: Any = None,
        sandbox: Any = None,
        home: Path | str | None = None,
        permission_mode: PermissionMode = PermissionMode.ASK,
        mandate_permissions: frozenset[str] = frozenset(),
        routing_evidence: RoutingEvidence | None = None,
        trusted_routing: bool = False,
        allow_external_dependency_attestation: bool = False,
        approver: SpecialistReviewApprover | None = None,
        smoke_timeout_s: float = _SMOKE_TIMEOUT_SECONDS,
        clock: Clock | None = None,
    ) -> None:
        self._db = db
        # The AST and permission gates run through a real PackageInstaller
        # so those gate bodies are literally the same code every other
        # kind runs — this flow delegates them and restates nothing it
        # delegates (its signature/content-hash gates and the smoke gate
        # are its own; see the module docstring's ownership split). The
        # shared installer's signature gate is not used (the specialist's
        # is stricter: no unsigned opt-in, fail closed on the HMAC
        # fallback) and its registration is not used (the specialist row
        # lives in this module's own evidence table); only the gate
        # *methods* — private seams, a named coupling — are.
        self._gates = PackageInstaller(db, scanner=scanner, sandbox=None,
                                       allow_unverified=False)
        self._sandbox = sandbox
        self._home = Path(home) if home is not None else _default_home()
        self._permission_mode = permission_mode
        self._mandate = mandate_permissions
        self._routing_evidence = routing_evidence
        self._trusted_routing = trusted_routing
        self._dependency_attestation = allow_external_dependency_attestation
        self._approver = approver
        self._smoke_timeout_s = smoke_timeout_s
        self._clock: Clock = clock if clock is not None else _monotonic

    # -- locations -----------------------------------------------------------

    @property
    def installed_root(self) -> Path:
        """``PAA_HOME/specialists/installed`` — where gated bytes are staged."""
        root = self._home
        for part in _INSTALLED_SUBPATH:
            root = root / part
        return root

    def staged_dir(self, name: str, version: str) -> Path:
        """The staged location for one content-addressed ``(name, version)``."""
        return self.installed_root / name / version

    # -- the flow --------------------------------------------------------------

    async def install(self, package: SkillPackage) -> SpecialistInstallReport:
        """Run every gate. Register only on a clean pass; leave no trace on refusal."""
        m = package.manifest
        report = SpecialistInstallReport(
            outcome=SpecialistInstallOutcome.REFUSED, package_name=m.package_name,
            version=m.version,
        )
        # The package digest is the framing the runtime resolves by (the
        # signed manifest's own version-prefixed content hash); recorded
        # up front so even a refusal report can name what was offered.
        report.package_digest = m.content_hash

        def refuse(
            code: SpecialistRefusal, gate: str, reason: str
        ) -> SpecialistInstallReport:
            report.outcome = SpecialistInstallOutcome.REFUSED
            report.refusal_code = code
            report.refused_at = gate
            report.reason = reason[:_MAX_REASON_CHARS]
            report.gate_evidence.append(
                InstallGateEvidence(gate=gate, passed=False, detail=report.reason or "")
            )
            log.warning(
                "specialist.refused",
                package=report.package_name,
                gate=gate,
                code=code.value,
            )
            return report

        # The kind is the routing decision: an archive that does not declare
        # the specialist kind never enters this flow (the marketplace's kind
        # set routes it). Checked before gate 1, where the report is still
        # name-only.
        if m.kind != SPECIALIST_KIND:
            return refuse(
                SpecialistRefusal.IDENTITY_MISMATCH,
                "declaration",
                f"package manifest kind is {m.kind[:_MAX_FRAGMENT_CHARS]!r}, "
                f"not {SPECIALIST_KIND!r}",
            )

        # -- gate 1: signature + trusted publisher key (§7.3.1, §7.1) ----------
        gate = "signature"
        if not signing_is_secure():
            # §7.1, verbatim in spirit: HMAC is symmetric — anyone who can
            # verify can forge — so it is never proof of publisher identity,
            # and a specialist (implementation code with a trust claim)
            # installs only fail closed. There is no unsigned-install opt-in
            # on this path.
            return refuse(
                SpecialistRefusal.SIGNING_INSECURE,
                gate,
                "the signing backend is the insecure dev fallback; HMAC is not "
                "proof of publisher identity, and trusted specialist "
                "installation fails closed (§7.1)",
            )
        if not m.signature or not m.publisher_key:
            return refuse(
                SpecialistRefusal.SIGNATURE_MISSING,
                gate,
                "the package is unsigned; a specialist package installs only "
                "with a trusted Ed25519 signature",
            )
        if not verify(m.signing_bytes(), m.signature, m.publisher_key):
            report.signature_state = SignatureState.INVALID
            return refuse(
                SpecialistRefusal.SIGNATURE_INVALID,
                gate,
                "signature is invalid — content or metadata was altered",
            )
        key_row = await self._db.fetch_one(
            "SELECT key_id FROM marketplace_trusted_keys "
            "WHERE public_key = ? AND revoked_at IS NULL",
            (m.publisher_key,),
        )
        if key_row is None:
            report.signature_state = SignatureState.UNTRUSTED_KEY
            return refuse(
                SpecialistRefusal.SIGNER_UNTRUSTED,
                gate,
                "signature is valid but the publisher key is not trusted — an "
                "unknown signer is a refusal, not an opt-in, on this path",
            )
        trusted_key_id = str(key_row["key_id"])
        report.signature_state = SignatureState.VALID
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail=f"{TRUSTED_SIGNATURE_ALGORITHM} signature verified under "
                f"trusted key {trusted_key_id[:_MAX_FRAGMENT_CHARS]}",
                digests={"content_hash": m.content_hash},
            )
        )

        # -- gate 2: content hash + package identity (§7.3.2) -------------------
        gate = "content_hash"
        if not package.verify_content_hash():
            return refuse(
                SpecialistRefusal.DIGEST_MISMATCH,
                gate,
                "content hash does not match manifest — the payload was "
                "altered after signing",
            )
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail="manifest content hash verified over the archive bytes",
                digests={"content_hash": m.content_hash},
            )
        )

        # -- gate 3: the closed declaration, identity, archive members --------
        gate = "declaration"
        # The evidence table exists before any gate reads it: the digest
        # conflict check below is a gate-order read, not a registration
        # step, and the DDL is idempotent CREATE IF NOT EXISTS.
        await self._ensure_registry_table()
        parsed = self._read_declaration(package)
        if parsed.refusal is not None or parsed.declaration is None:
            assert parsed.refusal is not None
            return refuse(parsed.refusal, gate, parsed.reason)
        declaration = parsed.declaration
        manifest_digest = parsed.manifest_digest
        report.content_digest = declaration.content_digest
        report.manifest_digest = manifest_digest
        report.declaration = declaration
        if (
            m.package_name != declaration.package_name
            or m.version != declaration.package_version
        ):
            return refuse(
                SpecialistRefusal.IDENTITY_MISMATCH,
                gate,
                f"the manifest names {m.package_name!r} v{m.version!r} but the "
                f"declaration names {declaration.package_name!r} v"
                f"{declaration.package_version!r}",
            )
        if declaration.publisher_key_id != trusted_key_id:
            return refuse(
                SpecialistRefusal.IDENTITY_MISMATCH,
                gate,
                f"the declaration names publisher key id "
                f"{declaration.publisher_key_id[:_MAX_FRAGMENT_CHARS]!r} but the "
                f"trusted key registered for the signing key is "
                f"{trusted_key_id[:_MAX_FRAGMENT_CHARS]!r}",
            )
        if not declaration.trusted_signature:
            return refuse(
                SpecialistRefusal.SIGNING_INSECURE,
                gate,
                f"the declaration's signature_algorithm is "
                f"{declaration.signature_algorithm!r}; only "
                f"{TRUSTED_SIGNATURE_ALGORITHM!r} is trusted (§7.1)",
            )
        for name in package.files:
            if (why := _unsafe_member_reason(name)) is not None:
                return refuse(
                    SpecialistRefusal.MEMBER_UNSAFE,
                    gate,
                    f"unsafe path in package: {name[:_MAX_FRAGMENT_CHARS]!r} ({why})",
                )
        if declaration.implementation_entrypoint not in package.files:
            return refuse(
                SpecialistRefusal.ENTRYPOINT_MISSING,
                gate,
                "the declared implementation entrypoint "
                f"{declaration.implementation_entrypoint[:_MAX_FRAGMENT_CHARS]!r} "
                "is not in the package",
            )
        if await self._digest_conflict(declaration, manifest_digest):
            return refuse(
                SpecialistRefusal.DIGEST_CONFLICT,
                gate,
                f"{declaration.package_name} v{declaration.package_version} is already "
                "registered under a different digest (content or declaration) — "
                "updates are NEW content-addressed versions; a stable identity is "
                "never mutated or re-attested in place",
            )
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail="closed declaration parsed; identity, publisher key id "
                "and every archive member verified",
                digests={
                    "content_digest": declaration.content_digest,
                    "manifest_digest": manifest_digest,
                },
            )
        )

        # -- gate 4: runtime/SDK/manifest compatibility + dependency pins -----
        gate = "compatibility"
        if declaration.manifest_schema_version != MANIFEST_SCHEMA_VERSION:
            return refuse(
                SpecialistRefusal.SCHEMA_VERSION_UNSUPPORTED,
                gate,
                f"declaration schema {declaration.manifest_schema_version!r} is "
                f"not this runtime's {MANIFEST_SCHEMA_VERSION!r}",
            )
        if (problem := _runtime_range_refusal(declaration.runtime_range)) is not None:
            return refuse(SpecialistRefusal.RUNTIME_UNSUPPORTED, gate, problem)
        if (problem := _requires_paa_refusal(declaration.requires_paa)) is not None:
            return refuse(SpecialistRefusal.REQUIRES_PAA_EXCLUDED, gate, problem)
        pin_code, pin_detail = await self._check_dependency_pins(declaration)
        if pin_code is not None:
            return refuse(pin_code, gate, pin_detail)
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail=pin_detail,
                digests={"manifest_digest": manifest_digest},
            )
        )

        # -- gate 5a: the AST scan, delegated unchanged ------------------------
        gate = "ast_scan"
        if (finding := self._gates._gate_ast(package)) is not None:
            return refuse(SpecialistRefusal.AST_REFUSED, gate, finding)
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail="the marketplace AST gate ran unchanged",
            )
        )

        # -- gate 5b: permissions — the shared gate, then the mandate ---------
        gate = "permissions"
        if (
            missing := self._gates._gate_permissions(package, self._permission_mode)
        ) is not None:
            return refuse(SpecialistRefusal.PERMISSION_OVERBROAD, gate, missing)
        # §7.2's closing rule, as a gate: the declaration's ask is a REQUEST.
        # It is recorded here in full — and anything beyond the host mandate
        # is over-broad, however politely the package phrases it.
        requested = (
            declaration.write_scope
            | declaration.env_allowlist
            | declaration.required_permissions
        )
        beyond = sorted(requested - self._mandate)
        if beyond:
            return refuse(
                SpecialistRefusal.PERMISSION_OVERBROAD,
                gate,
                "the declaration requests authority beyond the host mandate: "
                f"{beyond} — metadata is a request, the mandate is the grant "
                "(§7.2)",
            )
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail="declared ask recorded in full: write_scope="
                f"{sorted(declaration.write_scope)}, env_allowlist="
                f"{sorted(declaration.env_allowlist)}, required_permissions="
                f"{sorted(declaration.required_permissions)}; all within the "
                "host mandate",
            )
        )

        # -- gate 6: stage in isolation + the bounded smoke test --------------
        gate = "smoke_test"
        smoke_reason, smoke_detail = await self._gate_smoke(package, declaration)
        if smoke_reason is not None:
            return refuse(SpecialistRefusal.SMOKE_FAILED, gate, smoke_reason)
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(gate=gate, passed=True, detail=smoke_detail)
        )

        # -- gate 7: harness + mediation expressibility ------------------------
        gate = "harness_conformance"
        harness_problem, harness_detail = _harness_problem(declaration)
        if harness_problem is not None:
            return refuse(SpecialistRefusal.HARNESS_UNKNOWN, gate, harness_problem)
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail=harness_detail,
                digests={"manifest_digest": manifest_digest},
            )
        )

        # -- gate 8: routing evaluation evidence (§7.3.8, ADR-0059) -----------
        gate = "routing_evidence"
        routing_status, routing_detail = self._judge_routing(declaration)
        if routing_status is None:
            return refuse(SpecialistRefusal.ROUTING_UNPROVEN, gate, routing_detail)
        report.routing_status = routing_status
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail=routing_detail,
                digests={"manifest_digest": manifest_digest},
            )
        )

        # -- gate 9: the human review boundary (§7.3.9) ------------------------
        gate = "capability_review"
        # New publisher trust is a review trigger in its own right: a key
        # that has never installed a specialist before is freshly trusted
        # by the store gate 1 consulted, so its first package routes
        # through a human even when the ask itself is not elevated.
        new_publisher = await self._publisher_is_new(trusted_key_id)
        review_required = (
            self._trusted_routing or self._elevated_ask(declaration) or new_publisher
        )
        review = SpecialistCapabilityReview(
            package_name=declaration.package_name,
            version=declaration.package_version,
            content_digest=declaration.content_digest,
            manifest_digest=manifest_digest,
            publisher_key_id=declaration.publisher_key_id,
            harness_kind=declaration.harness_kind,
            mediation_mode=declaration.mediation_mode,
            evidence_tier_cap=declaration.evidence_tier_cap,
            write_scope=tuple(sorted(declaration.write_scope)),
            env_allowlist=tuple(sorted(declaration.env_allowlist)),
            required_permissions=tuple(sorted(declaration.required_permissions)),
            declared_capabilities=tuple(sorted(declaration.declared_capabilities)),
            limits=_limits_of(declaration),
            resume_policy=declaration.resume_policy,
            idempotency_semantics=declaration.idempotency_semantics,
            routing_status=routing_status,
            trusted_routing=self._trusted_routing,
            review_required=review_required,
        )
        approver = self._approver if self._approver is not None else specialist_review_refusal
        decision = await approver(review)
        report.review = review
        report.decision = decision
        if decision.decision != DECISION_APPROVED:
            return refuse(
                SpecialistRefusal.REVIEW_REFUSED,
                gate,
                f"the specialist install review was refused by "
                f"{decision.approver_kind}:{decision.approver_id}",
            )
        if review_required and decision.approver_kind != "human":
            return refuse(
                SpecialistRefusal.REVIEW_NOT_HUMAN,
                gate,
                "this install's ask (trusted routing, an elevated "
                "capability, or first-ever publisher trust) requires a "
                "human decision; the recorded approver kind is "
                f"{decision.approver_kind!r}",
            )
        report.passed_gates.append(gate)
        report.gate_evidence.append(
            InstallGateEvidence(
                gate=gate,
                passed=True,
                detail=f"approved by {decision.approver_kind}:"
                f"{decision.approver_id}"
                + (" (human required and recorded)" if review_required else ""),
            )
        )

        # -- step 10: stage + register, atomically, after every gate ----------
        staged, stage_reason = await self._register(package, declaration, report, decision)
        if staged is None:
            return refuse(SpecialistRefusal.STAGE_FAILED, "register", stage_reason)
        report.outcome = SpecialistInstallOutcome.INSTALLED
        report.staged = staged
        log.info(
            "specialist.installed",
            package=declaration.package_name,
            version=declaration.package_version,
            routing=routing_status,
        )
        return report

    def install_record(self, report: SpecialistInstallReport) -> SpecialistInstallRecord:
        """The §7.4 install-registry record a clean install projects to.

        This is the installer↔runtime join, stated as code: the row this
        flow persisted (:meth:`_register`) and the record the §7.4
        runtime resolves by are ONE fact, so the projection is a method
        on the installer that produced the report, and the runtime's
        :class:`~paa.marketplace.specialist_runtime.
        SpecialistInstallRecord` is built from the report's own fields —
        the parsed declaration, the package digest the runtime resolves
        and revokes by (the signed manifest's version-prefixed content
        hash, verbatim — the framing is the installer's and the runtime
        never parses it), the staged install root, the publisher
        identity and the full gate-evidence list. Raises
        :class:`ValueError` for anything but a clean install: a refused
        install produced no record to project.
        """
        if (
            not report.installed
            or report.declaration is None
            or report.staged is None
        ):
            raise ValueError(
                "install_record needs a clean SpecialistInstallReport — "
                "a refused install produced no record"
            )
        return SpecialistInstallRecord(
            package_digest=report.package_digest,
            declaration=report.declaration,
            install_root=str(report.staged),
            publisher_key_id=report.declaration.publisher_key_id,
            signature_algorithm=report.declaration.signature_algorithm,
            gate_evidence=tuple(report.gate_evidence),
        )

    # -- the declaration gate's reader ---------------------------------------

    def _read_declaration(self, package: SkillPackage) -> _Parsed:
        """The closed declaration out of the archive, plus its digest.

        Every parse failure comes back as the named refusal code plus a
        bounded reason — the archive never chooses the exception type.
        The declaration's own ``content_digest`` is checked against the
        computed archive digest here — the digest framing is the package
        kit's v2 content hash, and the digest covers the payload minus
        the declaration member (see the comment at the check) — so a
        declaration whose digest lies about its payload is a
        ``DIGEST_MISMATCH``, not a later surprise.
        """
        if _DECLARATION_MEMBER not in package.files:
            return _Parsed(
                refusal=SpecialistRefusal.DECLARATION_INVALID,
                reason=f"the package has no {_DECLARATION_MEMBER}",
            )
        raw = package.files[_DECLARATION_MEMBER]
        if len(raw) > _MAX_DECLARATION_BYTES:
            return _Parsed(
                refusal=SpecialistRefusal.DECLARATION_INVALID,
                reason=(
                    f"the declaration is larger than this loader reads "
                    f"({len(raw)} bytes)"
                ),
            )
        try:
            text = raw.decode("utf-8")
            data = json.loads(text)
        except (UnicodeDecodeError, ValueError, RecursionError):
            return _Parsed(
                refusal=SpecialistRefusal.DECLARATION_INVALID,
                reason="the declaration is not valid UTF-8 JSON",
            )
        if not isinstance(data, dict):
            return _Parsed(
                refusal=SpecialistRefusal.DECLARATION_INVALID,
                reason="the declaration is not a JSON object",
            )
        try:
            declaration = SpecialistDeclaration.parse(data)
        except ValueError as exc:
            return _Parsed(
                refusal=SpecialistRefusal.DECLARATION_INVALID,
                reason=(
                    "the declaration is off contract: "
                    f"{str(exc)[:_MAX_REASON_CHARS]}"
                ),
            )
        # The declaration's digest covers the archive payload EXCLUDING the
        # declaration member itself: a digest over bytes that carry it would
        # be self-referential, and therefore unforgable in both directions —
        # no publisher could produce it, and no verifier could recompute it.
        # The payload framing is the package kit's own v2 content hash, so
        # the declared digest is computed exactly the way the signed
        # manifest's is, over the members that remain.
        payload = {
            name: data
            for name, data in package.files.items()
            if name != _DECLARATION_MEMBER
        }
        computed = _payload_digest(payload)
        if computed != declaration.content_digest:
            return _Parsed(
                refusal=SpecialistRefusal.DIGEST_MISMATCH,
                reason=(
                    "the declaration's content_digest does not match the "
                    f"archive (declared {declaration.content_digest[:12]}…, "
                    f"computed {computed[:12]}…)"
                ),
            )
        return _Parsed(
            declaration=declaration,
            manifest_digest=hashlib.sha256(declaration.canonical()).hexdigest(),
        )

    async def _ensure_registry_table(self) -> None:
        """Idempotent DDL for the evidence row's table.

        Run before the gates that read the table (the digest conflict
        check) and again inside registration — ``CREATE TABLE IF NOT
        EXISTS`` is a no-op the second time, and the statement's shape is
        the module constant, never caller-supplied.
        """
        await self._db.execute(_SPECIALIST_REGISTRY_DDL)

    async def _digest_conflict(
        self, declaration: SpecialistDeclaration, manifest_digest: str
    ) -> bool:
        """Whether the ``(name, version)`` is registered under another digest.

        An update is a NEW content-addressed version. A re-offer of an
        existing identity under different bytes would either mutate what
        the stable digest attests or silently shadow it — both refused;
        the same digest re-offered is an idempotent reinstall.

        The conflict covers BOTH digests, not only the payload's content
        digest: the declaration digest (sha256 over the closed contract's
        canonical form, computed at the declaration gate) binds the
        authority-asking fields — an ``eval_min_score`` lowered or an
        ``evidence_tier_cap`` widened changes the contract while the
        implementation bytes stay identical, so a content-digest-only
        comparison would wave a mutated declaration through behind a
        stable ``(name, version)``. ANY difference with the existing row
        is a conflict; only a byte-identical re-offer passes.
        """
        row = await self._db.fetch_one(
            # The table name is this module's own constant, spelled out in
            # the SQL literal: the statement has no interpolated parts.
            "SELECT content_digest, manifest_digest FROM "
            "marketplace_specialist_packages "
            "WHERE package_name = ? AND version = ?",
            (declaration.package_name, declaration.package_version),
        )
        if row is None:
            return False
        return (
            str(row["content_digest"]) != declaration.content_digest
            or str(row["manifest_digest"]) != manifest_digest
        )

    # -- the compatibility gate's dependency half ------------------------------

    async def _check_dependency_pins(
        self, declaration: SpecialistDeclaration
    ) -> tuple[SpecialistRefusal | None, str]:
        """Every pin, checked against the installed environment, honestly.

        ``(None, detail)`` means the gate passes and ``detail`` is the
        evidence line; ``(refusal_code, reason)`` is the named refusal.
        An exact ``==`` pin on an installed distribution is *verified
        in-process*. A pin that cannot be verified in-process — a
        range-shaped spec, a distribution this environment does not
        expose — is never passed silently: the operator either attested
        external verification (recorded per pin in the evidence) or the
        gate refuses.
        """
        verified: list[str] = []
        attested: list[str] = []
        for name in sorted(declaration.dependency_pins):
            spec = declaration.dependency_pins[name]
            pin = _VERIFIABLE_PIN.match(spec)
            installed = _installed_version(name)
            if pin is None or installed is None:
                # Not verifiable in-process: honest recording or refusal.
                if not self._dependency_attestation:
                    why = (
                        f"pin {name} {spec!r} names a specifier shape this "
                        "installer cannot verify in-process"
                        if pin is None
                        else f"pin {name} {spec!r} names a distribution this "
                        "environment does not expose"
                    )
                    return (
                        SpecialistRefusal.DEPENDENCY_UNVERIFIED,
                        why
                        + "; pass allow_external_dependency_attestation to "
                        "record it operator-verified-external",
                    )
                attested.append(f"{name} {spec} (operator-verified-external)")
                continue
            wanted = _version_tuple(pin.group(1))
            installed_tuple = _version_tuple(installed)
            if installed_tuple is None:
                return (
                    SpecialistRefusal.DEPENDENCY_UNVERIFIED,
                    f"pin {name} {spec!r}: the installed version "
                    f"{installed[:_MAX_FRAGMENT_CHARS]!r} is not a comparable "
                    "dotted-numeric version, so the pin cannot be verified "
                    "in-process",
                )
            if wanted is None or _padded(installed_tuple) != _padded(wanted):
                return (
                    SpecialistRefusal.DEPENDENCY_UNSATISFIED,
                    f"pin {name} {spec!r} is not satisfied: the environment "
                    f"has {installed}",
                )
            verified.append(f"{name}=={installed}")
        if verified or attested:
            detail = f"dependency pins: verified in-process [{', '.join(verified)}]"
            if attested:
                detail += f"; operator-verified-external [{', '.join(attested)}]"
        else:
            detail = "dependency pins: none declared"
        return None, detail

    # -- the smoke gate ---------------------------------------------------------

    async def _gate_smoke(
        self, package: SkillPackage, declaration: SpecialistDeclaration
    ) -> tuple[str | None, str]:
        """Stage in isolation and run the bounded v1 smoke contract.

        Returns ``(None, detail)`` on a pass — ``detail`` is the evidence
        line — or ``(reason, "")`` on a refusal. The v1 contract, stated
        honestly: the declared entrypoint resolves inside the staged tree,
        is a ``*.py`` source the AST gate actually scanned, and exits 0
        under containment within the wall-clock budget. It does NOT prove
        behavioural conformance with the SubagentManifest contract — that
        is the runtime loader's and wave 7's work — and the evidence line
        says so. A sandbox that is missing, unhealthy or reports no
        containment refuses (fail closed), exactly as the shared
        installer's smoke gate does. This is THIS MODULE'S OWN
        implementation of that contract — the shared gate's body is not
        called (see the module docstring's ownership split); parity is by
        contract, not by code.
        """
        if self._sandbox is None:
            return (
                "the smoke gate has no sandbox — a gate that cannot run "
                "refuses (fail closed), it does not pass",
                "",
            )
        try:
            healthy = await self._sandbox.healthcheck()
        except Exception:
            healthy = False
        if not healthy:
            return (
                "the sandbox failed its health check — the smoke gate "
                "refuses (fail closed), it does not pass",
                "",
            )
        entrypoint = declaration.implementation_entrypoint
        if not entrypoint.endswith(_SMOKE_ENTRYPOINT_SUFFIX):
            return (
                f"the declared entrypoint {entrypoint!r} is not a *.py "
                "source; the v1 smoke contract can only verify an entrypoint "
                "the AST gate scanned, so it refuses (fail closed)",
                "",
            )
        scanned = package.python_sources()
        if entrypoint not in scanned:
            return (
                f"the declared entrypoint {entrypoint!r} was not covered by "
                "the AST scan; refusing before it can run unscanned",
                "",
            )

        import tempfile

        from paa.sandbox.base import SandboxSpec

        with tempfile.TemporaryDirectory(prefix="paa-specialist-smoke-") as scratch:
            stage = Path(scratch) / "package"
            stage.mkdir()
            for name, data in package.files.items():
                target = stage / name
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                except OSError as exc:
                    return (
                        f"package member {name[:_MAX_FRAGMENT_CHARS]!r} cannot "
                        f"be staged ({type(exc).__name__})",
                        "",
                    )
            entry_path = stage / entrypoint
            if not entry_path.resolve().is_relative_to(stage.resolve()):
                # Belt over the string rules: the staged entrypoint must
                # resolve inside the staging root before it becomes argv.
                return (
                    f"the declared entrypoint "
                    f"{entrypoint[:_MAX_FRAGMENT_CHARS]!r} resolves outside "
                    "the staged package",
                    "",
                )
            spec = SandboxSpec(
                command=(self._sandbox.python_interpreter(), str(entry_path)),
                workspace_path=Path(scratch),
                read_only_mounts=(stage.resolve(),),
                timeout_seconds=self._smoke_timeout_s,
            )
            started = self._clock()
            try:
                result = await self._sandbox.run(spec)
            except Exception as exc:
                return (
                    f"smoke test could not run under the sandbox: "
                    f"{type(exc).__name__}",
                    "",
                )
            elapsed = self._clock() - started
            if elapsed > self._smoke_timeout_s * 2:
                # The sandbox owns the wall clock; this is the belt that
                # catches a backend that does not honour it.
                return (
                    f"smoke test exceeded its wall-clock budget "
                    f"({elapsed:.1f}s > {self._smoke_timeout_s:.1f}s x2)",
                    "",
                )

        if not result.ok:
            reason = result.killed_reason or (
                "timeout" if result.timed_out else "nonzero exit"
            )
            return (f"smoke test failed ({reason})", "")
        if result.isolation_level is IsolationLevel.NONE:
            return (
                "the sandbox reports no containment (isolation_level=NONE) — "
                "the smoke gate refuses (fail closed), it does not pass",
                "",
            )
        return (
            None,
            f"v1 smoke: entrypoint {entrypoint} exited 0 under containment "
            f"in {elapsed:.2f}s (resolution + bounded self-check only; "
            "behavioural conformance is wave 7)",
        )

    # -- routing -----------------------------------------------------------------

    def _judge_routing(
        self, declaration: SpecialistDeclaration
    ) -> tuple[str | None, str]:
        """§7.3 step 8. ``(None, reason)`` refuses the trusted lane.

        The chosen policy, stated: **the install proceeds as an unproven
        claim** when no qualifying evidence is presented and trusted
        routing was not requested — the capability is real (every other
        gate passed) but its routing expertise is a claim, and the row
        says so; **the install refuses** when trusted routing was
        requested without qualifying evidence, because granting the
        trusted lane on nothing is exactly the lie ADR-0059 §3 forbids.
        The installer accepts recorded evidence; it never runs a corpus.
        """
        evidence = self._routing_evidence
        if not self._trusted_routing:
            detail = (
                "unproven claim — installed without trusted routing; the "
                "declared capability is not eligible for trusted routing "
                "(ADR-0059 §3)"
            )
            if evidence is not None:
                floor = max(declaration.eval_min_score, ROUTING_TRUST_THRESHOLD)
                presented = (
                    f"; presented evidence ({evidence.score:.2f} on corpus "
                    f"{evidence.corpus_version})"
                )
                if evidence.score < floor:
                    detail += presented + f" is below the trusted floor {floor:.2f}"
                else:
                    detail += (
                        presented
                        + " is held untrusted because trusted routing was "
                        "not requested"
                    )
            return ROUTING_UNPROVEN, detail
        if evidence is None:
            return None, (
                "trusted routing was requested but no Gate 2 evaluation "
                "evidence was presented — a capability nobody has evaluated "
                "is a claim, and a claim cannot take the trusted lane"
            )
        if evidence.corpus_version != declaration.eval_corpus_version:
            return None, (
                f"the presented evidence is for corpus "
                f"{evidence.corpus_version!r} but the declaration declares "
                f"{declaration.eval_corpus_version!r} — evidence for another "
                "corpus is not evidence for this capability"
            )
        if evidence.approver_kind != "human":
            return None, (
                "Gate 2 is the operator's decision; the presented evidence "
                f"records approver kind {evidence.approver_kind!r}"
            )
        floor = max(declaration.eval_min_score, ROUTING_TRUST_THRESHOLD)
        if evidence.score < floor:
            return None, (
                f"the presented score {evidence.score:.2f} is below the "
                f"trusted floor {floor:.2f} (ADR-0059 threshold "
                f"{ROUTING_TRUST_THRESHOLD:.2f}, declaration minimum "
                f"{declaration.eval_min_score:.2f}) — below-threshold "
                "routing cannot mark the capability trusted"
            )
        return ROUTING_TRUSTED, (
            f"trusted: Gate 2 evidence {evidence.score:.2f} on declared "
            f"corpus {evidence.corpus_version}, approved by human:"
            f"{evidence.approver_id}"
        )

    def _elevated_ask(self, declaration: SpecialistDeclaration) -> bool:
        """Whether the declaration's ask is *elevated* — more than run
        code, touch nothing. An elevated ask (write scope, environment
        variables, permissions beyond the run itself, an evidence tier cap
        above observed) is exactly what §7.3 step 9 routes through a
        human."""
        return bool(
            declaration.write_scope
            or declaration.env_allowlist
            or declaration.required_permissions
            or declaration.evidence_tier_cap != "T1"
        )

    async def _publisher_is_new(self, trusted_key_id: str) -> bool:
        """Whether this install is the key's *first-ever* specialist install
        — the new-publisher-trust trigger §7.3.9 routes through a human.

        Gate 1 already refused an untrusted key, so the trust store
        (:mod:`paa.marketplace.signing` consults the
        ``marketplace_trusted_keys`` rows :meth:`PackageInstaller.trust_key`
        writes) holds this key by the time this check runs. "New publisher
        trust" is therefore observable as install history: a key with no
        prior row in this module's evidence table was trusted freshly for
        this very offer, and its first package gets the human boundary no
        matter how modest its ask. A key with any prior install row is
        known — the human decided on it once already.
        """
        row = await self._db.fetch_one(
            # The table name is this module's own constant, spelled out in
            # the SQL literal: the statement has no interpolated parts.
            "SELECT 1 FROM marketplace_specialist_packages "
            "WHERE publisher_key_id = ? LIMIT 1",
            (trusted_key_id,),
        )
        return row is None

    # -- registration ---------------------------------------------------------

    async def _register(
        self,
        package: SkillPackage,
        declaration: SpecialistDeclaration,
        report: SpecialistInstallReport,
        decision: HumanDecision,
    ) -> tuple[Path | None, str]:
        """Stage the gated bytes, atomically swap them in, then write the evidence row.

        The live directory is never used as a build directory. A per-package
        non-blocking ``flock`` lock guards the replacement so boot recovery
        can distinguish a live installer from a crashed one. A unique sibling
        staging tree is completed first; an atomic transaction marker
        (``.<version>.tx.json``) records each transition (``prepared`` ->
        ``backup_moved`` -> ``staging_promoted`` -> ``db_committed``) before
        cleanup. If the registry write fails with an ordinary exception, the
        new tree is removed and the incumbent backup is restored. Once the
        registry row has committed, the filesystem is never rolled back: the
        promoted tree is the one the row attests, so a failure to record the
        commit in the marker is logged and the committed target is returned
        (a marker that cannot be removed stays behind for boot reconciliation
        to finalize against the row's digest). If the process crashes at any
        boundary, boot reconciliation uses the lock and digest checks against
        the registry row to restore or finalize.
        """
        target = self.staged_dir(declaration.package_name, declaration.package_version)
        tx_id = uuid.uuid4().hex
        staging = target.with_name(f".{target.name}.staging-{tx_id}")
        backup = target.with_name(f".{target.name}.backup-{tx_id}")
        marker = _tx_marker_path(
            self.installed_root, declaration.package_name, declaration.package_version
        )
        try:
            lock_fd = _try_package_lock(
                self.installed_root, declaration.package_name, declaration.package_version
            )
        except OSError as exc:
            # The lock file lives under the installed root, so an unwritable
            # or full root (or a filesystem without flock) surfaces here,
            # before any byte is staged. Keep that inside this method's
            # refusal contract: the caller handles a ``(None, reason)``
            # answer, it does not catch a raw ``OSError``.
            return (
                None,
                f"registration failed ({type(exc).__name__}); the package lock "
                f"could not be acquired: {exc}",
            )
        if lock_fd is None:
            return (
                None,
                "another install for this package version is already in progress",
            )
        backup_moved = False
        staging_installed = False
        tx_payload: dict[str, Any] = {
            "schema": TX_MARKER_SCHEMA,
            "package_name": declaration.package_name,
            "version": declaration.package_version,
            "tx_id": tx_id,
            "phase": "prepared",
            "staging_dir": staging.name,
            "backup_dir": None,
            "staged_content_digest": declaration.content_digest,
            "staged_manifest_digest": report.manifest_digest,
        }
        # The row's evidence list includes the registration record itself,
        # so the persisted artifact is the complete flow, not a prefix of it.
        register_evidence = InstallGateEvidence(
            gate="register",
            passed=True,
            detail="registered content-addressed version "
            f"{declaration.package_name} v{declaration.package_version}",
            digests={
                "content_digest": declaration.content_digest,
                "manifest_digest": report.manifest_digest,
            },
        )
        persisted_evidence = [
            _evidence_dict(e) for e in [*report.gate_evidence, register_evidence]
        ]
        install_evidence = {
            "review": report.review.to_json(decision) if report.review else {},
            "gate_evidence": persisted_evidence,
        }
        import shutil

        try:
            try:
                from paa.storage.relational.database import to_iso, utc_now

                target.parent.mkdir(parents=True, exist_ok=True)
                staging.mkdir()
                for name, data in package.files.items():
                    member = staging / name
                    member.parent.mkdir(parents=True, exist_ok=True)
                    member.write_bytes(data)
                (staging / REVIEW_ARTIFACT_NAME).write_text(
                    json.dumps(install_evidence, indent=2, sort_keys=True),
                    encoding="utf-8",
                )
                await self._ensure_registry_table()
                replacing = target.exists()
                if replacing:
                    tx_payload["backup_dir"] = backup.name
                _write_tx_marker(marker, tx_payload)
                if replacing:
                    target.replace(backup)
                    backup_moved = True
                    tx_payload["phase"] = "backup_moved"
                    _write_tx_marker(marker, tx_payload)
                staging.replace(target)
                staging_installed = True
                tx_payload["phase"] = "staging_promoted"
                _write_tx_marker(marker, tx_payload)
                affected_rows = await self._db.execute(
                    # The table name is this module's own constant, spelled out
                    # in the SQL literal: the statement has no interpolated parts.
                    #
                    # The conflict arm never mutates a differing row: the update
                    # runs only when the incumbent's content digest, declaration
                    # digest AND publisher key id all match this offer's (the
                    # belt behind the declaration gate's digest-conflict refusal
                    # — defense in depth, so no code path, not even one that
                    # skips the gate, can re-attest a stable identity in place).
                    # On any mismatch the row is left exactly as it was.
                    "INSERT INTO marketplace_specialist_packages "
                    "(id, package_name, version, package_digest, content_digest, "
                    " manifest_digest, publisher_key_id, publisher_key, signature, "
                    " signature_state, routing_status, declaration, gate_evidence, "
                    " install_evidence, installed_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(package_name, version) DO UPDATE SET "
                    "  package_digest = excluded.package_digest, "
                    "  content_digest = excluded.content_digest, "
                    "  manifest_digest = excluded.manifest_digest, "
                    "  publisher_key_id = excluded.publisher_key_id, "
                    "  publisher_key = excluded.publisher_key, "
                    "  signature = excluded.signature, "
                    "  signature_state = excluded.signature_state, "
                    "  routing_status = excluded.routing_status, "
                    "  declaration = excluded.declaration, "
                    "  gate_evidence = excluded.gate_evidence, "
                    "  install_evidence = excluded.install_evidence, "
                    "  installed_at = excluded.installed_at "
                    "WHERE marketplace_specialist_packages.content_digest = "
                    " excluded.content_digest "
                    "AND marketplace_specialist_packages.manifest_digest = "
                    " excluded.manifest_digest "
                    "AND marketplace_specialist_packages.publisher_key_id = "
                    " excluded.publisher_key_id",
                    (
                        str(uuid.uuid4()),
                        declaration.package_name,
                        declaration.package_version,
                        _bare_digest(report.package_digest),
                        declaration.content_digest,
                        report.manifest_digest,
                        declaration.publisher_key_id,
                        package.manifest.publisher_key,
                        package.manifest.signature,
                        report.signature_state.value,
                        report.routing_status,
                        declaration.canonical().decode("utf-8"),
                        json.dumps(persisted_evidence, sort_keys=True),
                        json.dumps(install_evidence, sort_keys=True),
                        to_iso(utc_now()),
                    ),
                )
                if affected_rows != 1:
                    # SQLite's conditional ON CONFLICT update reports zero rows
                    # when another writer has claimed this stable package
                    # identity with different bytes or publisher metadata. It
                    # does not raise, so treat it as a failed registration and
                    # let the filesystem rollback restore the incumbent.
                    raise RuntimeError(
                        "the registry row changed during registration; "
                        "the existing package identity was not updated"
                    )
            except Exception as exc:
                shutil.rmtree(staging, ignore_errors=True)
                if staging_installed:
                    shutil.rmtree(target, ignore_errors=True)
                if backup_moved and backup.exists():
                    try:
                        backup.replace(target)
                    except OSError as rollback_exc:
                        return (
                            None,
                            f"registration failed ({type(exc).__name__}); the previous "
                            f"install is preserved at {backup.name}, but automatic "
                            f"restore failed ({type(rollback_exc).__name__})",
                        )
                _remove_tx_marker(marker)
                return (
                    None,
                    f"registration failed ({type(exc).__name__}); the attempt left "
                    "no staged executable and any incumbent was restored",
                )
            # The registry row is committed: the rollback above is behind us
            # and the promoted target is the tree the row attests. A failure
            # to record the commit in the marker (ENOSPC on fsync, a
            # permission change, EIO) must not undo a committed install, so
            # it is logged and the committed target is returned. If the
            # marker cannot be removed below either, it stays at
            # ``staging_promoted`` for ``reconcile_staging`` to finalize
            # against the row's digest.
            tx_payload["phase"] = "db_committed"
            try:
                _write_tx_marker(marker, tx_payload)
            except Exception as exc:
                log.warning(
                    "specialist_installer.tx_commit_marker_failed",
                    package=declaration.package_name,
                    version=declaration.package_version,
                    error=f"{type(exc).__name__}: {exc}",
                )
            if backup_moved:
                shutil.rmtree(backup, ignore_errors=True)
            _remove_tx_marker(marker)
            report.gate_evidence.append(register_evidence)
            return target, ""
        finally:
            _release_package_lock(lock_fd)


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------


def _tx_lock_path(installed_root: Path, package_name: str, version: str) -> Path:
    """Persistent lock file path for one ``(package_name, version)``.

    Stored under ``installed_root/.locks/`` with a hashed filename so
    ``installed/<name>/`` stays clean and package names cannot introduce
    path traversal. Never unlinked so ``flock`` semantics stay bound to a
    stable inode.
    """
    key = hashlib.sha256(f"{package_name}\0{version}".encode()).hexdigest()
    return installed_root / _LOCK_DIR_NAME / f"{key}.lock"


def _tx_marker_path(installed_root: Path, package_name: str, version: str) -> Path:
    """Sibling transaction marker path for one ``(package_name, version)``."""
    return installed_root / package_name / f".{version}{_TX_MARKER_SUFFIX}"


def _try_package_lock(
    installed_root: Path, package_name: str, version: str
) -> int | None:
    """Acquire a non-blocking exclusive file lock for ``(package_name, version)``.

    Uses ``fcntl.flock`` on POSIX and ``msvcrt.locking`` on Windows so
    importing this module never fails with ``ModuleNotFoundError`` on
    non-POSIX platforms. Returns the open file descriptor on success, or
    ``None`` if another process currently holds the lock.
    """
    lock_path = _tx_lock_path(installed_root, package_name, version)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(fd)
            return None
        return fd
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    except OSError:
        os.close(fd)
        raise
    return fd


def _release_package_lock(fd: int) -> None:
    """Release and close a file descriptor returned by :func:`_try_package_lock`."""
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _write_tx_marker(path: Path, payload: Mapping[str, Any]) -> None:
    """Atomically write the replacement transaction marker via temp + replace."""
    tmp = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")
    data = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _remove_tx_marker(path: Path) -> None:
    """Remove a transaction marker if present."""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        log.warning(
            "specialist_installer.tx_marker_remove_failed",
            path=str(path),
            error=str(exc),
        )


def _payload_digest(files: dict[str, bytes]) -> str:
    """The bare sha256 hex of the payload's v2-framed content digest.

    The package kit's hash carries its framing version as a ``v2:`` prefix;
    the frozen declaration's digest shape is bare ``[0-9a-f]{64}``, so the
    prefix is stripped before comparison — the framing stays stated in the
    hash itself, the declaration records just the digest.
    """
    digest = SkillPackage.hash_files(files)
    _, _, bare = digest.partition(":")
    return bare or digest


def _bare_digest(package_digest: str) -> str:
    """The .paapkg content hash with its framing prefix stripped.

    ``hash_files`` carries its framing version as a ``v2:`` prefix; the
    manifest layer's ``source_package_digest`` is validated to the bare
    ``[0-9a-f]{64}`` §7.2 shape, and that bare string is the consultation
    key dispatch gate 10 and the revocation store share — so the evidence
    row persists the digest in the one spelling the read side consults
    with. An archive hashed under the prefix-less v1 framing is already
    bare and passes through.
    """
    _, _, bare = package_digest.partition(":")
    return bare or package_digest


def _monotonic() -> float:
    import time

    return time.monotonic()


def _default_home() -> Path:
    """``PAA_HOME`` from settings — the same root everything else uses."""
    from paa.config import get_settings

    return get_settings().home


def _evidence_dict(evidence: InstallGateEvidence) -> dict[str, Any]:
    """One evidence entry as the JSON the registry row persists."""
    return {
        "gate": evidence.gate,
        "passed": evidence.passed,
        "detail": evidence.detail,
        "digests": dict(evidence.digests),
    }


def _limits_of(declaration: SpecialistDeclaration) -> dict[str, Any]:
    """The declaration's limit requests, with their enforcement authorities
    (§7.2): the review a human sees is the request plus who would actually
    enforce each limit — never a silently-assumed PAA enforcement."""
    return {
        "wall_clock_limit_s": declaration.wall_clock_limit_s,
        "concurrency_cap": declaration.concurrency_cap,
        "token_budget": declaration.token_budget,
        "spend_ceiling_usd": declaration.spend_ceiling_usd,
        "limit_enforcement": dict(declaration.limit_enforcement),
    }


def _version_tuple(text: str) -> tuple[int, ...] | None:
    """A dotted numeric version as a tuple, or ``None`` when it is not one."""
    parts = text.strip().split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _padded(version: tuple[int, ...]) -> tuple[int, ...]:
    """The three-component form an exact-pin comparison happens on."""
    return version + (0,) * (3 - len(version)) if len(version) < 3 else version[:3]


def _installed_version(name: str) -> str | None:
    """The installed distribution's version, or ``None`` when this process
    cannot see one. ``None`` is honest: it means "not verifiable here",
    never "satisfied"."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _runtime_range_refusal(range_text: str) -> str | None:
    """The named refusal when the declaration's ``runtime_range`` excludes
    the running Python — or ``None`` when it is satisfied.

    The clause grammar and the padding semantics are the pipelines
    runtime-range conventions (``_parse_runtime_range``), imported rather
    than restated; the axis is the running interpreter's version, because
    the field names the runtime/ABI the implementation ships for. An
    unparseable range is a refusal in itself — a range nobody can compare
    is a contract nobody can honour.
    """
    from paa.pipelines.registry import _parse_runtime_range

    quoted = repr(range_text[:_MAX_FRAGMENT_CHARS])
    running = _leading_numeric(platform.python_version())
    try:
        clauses = _parse_runtime_range(range_text)
    except ValueError:
        return f"runtime_range {quoted} is not a parseable range"
    for op, bound in clauses:
        if op == "==":
            if running[: len(bound)] != bound:
                return f"runtime_range {quoted} excludes the running runtime"
            continue
        left = running + (0,) * max(0, len(bound) - len(running))
        right = bound + (0,) * max(0, len(running) - len(bound))
        if (
            (op == ">=" and left < right)
            or (op == "<=" and left > right)
            or (op == ">" and left <= right)
            or (op == "<" and left >= right)
        ):
            return f"runtime_range {quoted} excludes the running runtime"
    return None


def _requires_paa_refusal(requires_paa: str) -> str | None:
    """The ``requires_paa`` floor, on the facade axis, via the existing
    helper the pipeline install flow uses — one comparison, both kinds."""
    from paa.pipelines.base import FACADE_RUNTIME_VERSION
    from paa.pipelines.packages import compatibility_refusal

    return compatibility_refusal(requires_paa, FACADE_RUNTIME_VERSION)


def _leading_numeric(text: str) -> tuple[int, ...]:
    """The leading numeric dot-parts of a version string."""
    parts: list[int] = []
    for part in text.strip().split("."):
        if not part.isdigit():
            break
        parts.append(int(part))
    return tuple(parts)


def _harness_problem(declaration: SpecialistDeclaration) -> tuple[str | None, str]:
    """§7.3 step 7: the declared harness kind and mediation mode must be
    expressible by this runtime. Deeper conformance (does the
    implementation actually speak the harness's protocol?) is the runtime
    loader's and wave 7's work; this gate refuses a package whose
    vocabulary the runtime cannot even name. Returns ``(None, detail)``
    on a pass — ``detail`` is the evidence line."""
    from paa.agents.manifest import EXTERNAL_HARNESS_KINDS, HARNESS_KINDS

    if declaration.harness_kind not in HARNESS_KINDS:
        return (
            f"harness_kind {declaration.harness_kind!r} is not one the "
            f"runtime can express ({sorted(HARNESS_KINDS)})",
            "",
        )
    if declaration.mediation_mode not in MEDIATION_MODES:
        return (
            f"mediation_mode {declaration.mediation_mode!r} is not one the "
            f"runtime can express ({sorted(MEDIATION_MODES)})",
            "",
        )
    detail = (
        f"harness_kind={declaration.harness_kind!r}, "
        f"mediation_mode={declaration.mediation_mode!r} are expressible by "
        "the runtime"
        + (
            " (external harness binding is resolved at registration/dispatch, "
            "wave 7 — the package contract carries no binding id)"
            if declaration.harness_kind in EXTERNAL_HARNESS_KINDS
            else ""
        )
    )
    return None, detail


@dataclass(frozen=True, slots=True)
class _Parsed:
    """The declaration gate's outcome: the parsed declaration plus its
    manifest digest, or the named refusal and its bounded reason."""

    declaration: SpecialistDeclaration | None = None
    refusal: SpecialistRefusal | None = None
    reason: str = ""
    manifest_digest: str = ""

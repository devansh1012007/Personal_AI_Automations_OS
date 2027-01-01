"""Runtime configuration.

Every tunable constant that appears as a magic number in the RFC lives here
with its RFC section cited, so the maths in ``docs/architecture/overview.md``
and the behaviour of the code cannot drift apart silently.

Configuration precedence: explicit kwargs > environment (``PAA_*``) >
``.env`` file > defaults.
"""

from __future__ import annotations

import contextlib
import math
import os
import stat
import tempfile
import warnings
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from paa.core.types import AMBIENT_CHANNELS, ComplexityModality, PermissionMode

if TYPE_CHECKING:
    # Annotation-only: the runtime import lives at the bottom of this module
    # (see the note there) — config must not import the ledger eagerly.
    from paa.ledger.profiles import PolicyProfile

__all__ = [
    "AllocatorSettings",
    "AmbientSettings",
    "ChatSettings",
    "CodingSettings",
    "ContextSettings",
    "CostGateSettings",
    "EffectsSettings",
    "MCPSettings",
    "MemorySettings",
    "ModelSettings",
    "PolicySettings",
    "ReflectionSettings",
    "RetentionSettings",
    "SandboxSettings",
    "Settings",
    "SpecialistsSettings",
    "StorageSettings",
    "TelegramChannelSettings",
    "TierSettings",
    "VaultSyncSettings",
    "dotenv_value",
    "get_settings",
    "reset_dotenv_cache",
    "reset_settings_cache",
    "resolved_env_or_dotenv",
]

Probability = Annotated[float, Field(ge=0.0, le=1.0)]


def _default_home() -> Path:
    """Root for all runtime state.

    Honours ``PAA_HOME``; otherwise ``~/.paa``. Deliberately outside the repo so
    that a ``git clean`` never destroys the ledger.
    """
    if env := os.environ.get("PAA_HOME"):
        return Path(env).expanduser().resolve()
    return (Path.home() / ".paa").resolve()


# ---------------------------------------------------------------------------


class StorageSettings(BaseModel):
    """Polyglot storage substrate locations and backend selection.

    SPEC DEVIATION (docs/adr/0001-0005): the RFC specifies PostgreSQL, a Qdrant
    server, Redis and MinIO — roughly 4-6 GB of resident memory before any work
    happens, all via Docker. The target machine has ~3.5 GB free and no Docker.
    Each substrate therefore defaults to an embedded engine with the same
    logical contract; the server-backed variants remain selectable.
    """

    backend_relational: Literal["sqlite", "postgres"] = "sqlite"
    backend_vector: Literal["auto", "qdrant_local", "qdrant_server", "numpy"] = "auto"
    backend_graph: Literal["auto", "kuzu", "sqlite"] = "auto"
    backend_queue: Literal["sqlite", "redis"] = "sqlite"

    #: Cold-lake object substrate. ``filesystem`` is the content-addressed local
    #: store (ADR-0004, the laptop default); ``s3`` is an S3-compatible server
    #: (ADR-0019, ADR-0026). Both are content-addressed and verify sha256 on
    #: read, so they are interchangeable behind one factory.
    #:
    #: ``minio`` is accepted as an alias for ``s3``. The RFC named MinIO
    #: specifically, and a deployment written against it should keep working —
    #: but the substrate is the S3 *protocol*, and the server behind it is a
    #: choice, not a contract. MinIO's community distribution is archived
    #: upstream and its registry path now answers 401 for anonymous pulls, so
    #: naming one vendor in the selector made a setting that could not be
    #: satisfied on a stock host.
    backend_coldlake: Literal["filesystem", "s3", "minio"] = "filesystem"

    sqlite_path: Path = Field(default_factory=lambda: _default_home() / "state" / "paa.db")
    postgres_dsn: str | None = None

    qdrant_path: Path = Field(default_factory=lambda: _default_home() / "state" / "qdrant")
    qdrant_url: str | None = None
    #: SPEC DEVIATION (docs/adr/0002): the server-mode API key is read from
    #: this named environment variable at construction, never stored in
    #: config or the ledger — the same indirection S3 credentials
    #: (``s3_access_key_env``) and the model keys use.
    qdrant_api_key_env: str = "PAA_QDRANT_API_KEY"
    # S105: this is the *name* of an environment variable, not a secret value.
    #: Client timeout for the Qdrant server. Matches the backend
    #: constructor's own default (30.0), so a bare config and a direct
    #: ``QdrantVectorStore(url=...)`` construction agree on the wire.
    qdrant_timeout_seconds: float = Field(default=30.0, gt=0)

    kuzu_path: Path = Field(default_factory=lambda: _default_home() / "state" / "graph")

    #: Content-addressed blob store. Replaces MinIO on the laptop (ADR-0004).
    cold_lake_path: Path = Field(default_factory=lambda: _default_home() / "cold_lake")

    #: S3 endpoint for ``backend_coldlake == "s3"`` (ADR-0019, ADR-0026), e.g.
    #: ``http://seaweedfs:8333`` inside Docker. ``None`` on the laptop topology.
    #:
    #: The field is named for the *protocol*, not for a server: the client is
    #: the S3 API, and which server answers is the deployment's business. The
    #: legacy ``minio_*`` names still work — see the alias validator below.
    s3_endpoint: str | None = None
    s3_bucket: str = "paa-cold-lake"
    #: TLS to the object store. Compose runs the object store on the internal
    #: network, so the in-cluster hop defaults to plaintext there; a public S3
    #: must set True.
    s3_secure: bool = False
    #: SPEC DEVIATION (docs/adr/0019): credentials are read from these named
    #: environment variables at construction, never stored in config or the
    #: ledger — the same indirection ModelSettings uses for API keys.
    s3_access_key_env: str = "PAA_S3_ACCESS_KEY"
    # S105: this is the *name* of an environment variable, not a secret value.
    s3_secret_key_env: str = "PAA_S3_SECRET_KEY"

    redis_url: str = "redis://127.0.0.1:6379/0"

    #: Markdown control layer — the human-editable strategic memory (RFC §9).
    vault_path: Path = Field(default_factory=lambda: _default_home() / "vault")

    #: Host workspaces that sandboxes mutate via patches.
    workspace_root: Path = Field(default_factory=lambda: _default_home() / "workspaces")

    #: zstd level for cold-lake payloads. 3 is the speed/ratio knee; the lake is
    #: write-heavy and read-rare, so we do not pay for higher levels.
    zstd_level: int = Field(default=3, ge=1, le=22)

    #: SQLite busy timeout. Generous because the curator holds long write
    #: transactions during nightly consolidation.
    sqlite_busy_timeout_ms: int = Field(default=10_000, ge=100)

    def all_paths(self) -> list[Path]:
        """Directories that must exist before the runtime boots."""
        return [
            self.sqlite_path.parent,
            self.qdrant_path,
            self.kuzu_path.parent,
            self.cold_lake_path,
            self.vault_path,
            self.workspace_root,
        ]

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_minio_names(cls, data: Any) -> Any:
        """Accept the pre-ADR-0026 ``minio_*`` names, and normalise them.

        The object substrate is S3, and the server behind it is the
        deployment's choice — so the *fields* are named for the protocol.
        A deployment written against the earlier names should keep working
        without editing its ``.env``, so the legacy spellings are read and
        mapped here rather than being broken.

        The legacy name wins only when the new one is absent: an operator
        who has both set is asking for two different things, and the
        explicit new name is the one they meant.
        """
        if not isinstance(data, dict):
            return data
        legacy = {
            "minio_endpoint": "s3_endpoint",
            "minio_bucket": "s3_bucket",
            "minio_secure": "s3_secure",
            "minio_access_key_env": "s3_access_key_env",
            "minio_secret_key_env": "s3_secret_key_env",
        }
        for old, new in legacy.items():
            if old in data:
                if new not in data or data[new] is None:
                    data[new] = data.pop(old)
                else:
                    data.pop(old)
        if data.get("backend_coldlake") == "minio":
            data["backend_coldlake"] = "s3"
        return data


class EffectsSettings(BaseModel):
    """The effect ledger's capture-side honest limits (P-106).

    The capture that makes ``paa rollback`` honest (``capture_prior`` —
    the prior bytes it stores are what a restore is verified against)
    is a hot path for every effect-producing mutation, so its envelope
    is configured here rather than left to whatever a workspace happens
    to contain.
    """

    #: Per-file capture cap, in bytes. A prior state larger than this is
    #: *refused before reading* (a named refusal, never a silent drop):
    #: under a rollback-required posture the mutation is refused; under
    #: any other posture the effect is recorded as ``irreversible`` with
    #: the named reason. Default 1 MiB (1_048_576), sized from the P-106
    #: investigation's measurements — a 1 MB capture costs ≈13.3 ms and
    #: the plan's own overhead assumption ("under 10% on files up to
    #: 1 MB") already accepts that scale, so the cap bounds the
    #: unbounded read at exactly the size the budget had accepted.
    #: It is a *field*, not a bare environment read, so that it appears
    #: in the settings schema, in ``paa doctor``, and in the deployment
    #: guide's configuration table (this module's field rule).
    max_capture_bytes: int = Field(default=1_048_576, gt=0)


class ContextSettings(BaseModel):
    """Bounded-context construction. RFC §5."""

    #: Hard ceiling on the planner's context packet (RFC §5, DoD item 3).
    token_ceiling: int = Field(default=1500, ge=128)

    #: Worker packets are tighter — the worker needs paths and primitives, not
    #: narrative (RFC §2.1 agent 5).
    worker_token_ceiling: int = Field(default=1000, ge=64)

    #: Semantic matches below this cosine similarity are discarded outright.
    relevance_floor: Probability = 0.75

    #: Relational facts below this confidence never enter the candidate pool.
    confidence_floor: Probability = 0.70

    #: Facts at or above this importance survive pruning even when they do not
    #: resolve a required slot — these are the system invariants.
    invariant_importance: Probability = 0.85

    #: Slot-fill ratio at or above which the planner may run unassisted.
    density_proceed: Probability = 0.85

    #: Below ``density_proceed`` but at or above this, trigger background
    #: hydration from the cold lake and retry.
    density_hydrate: Probability = 0.40

    #: Characters per token for the cheap estimator. 4.0 is the standard
    #: English approximation; the real tokenizer is used when available.
    chars_per_token: float = Field(default=4.0, gt=0)

    @model_validator(mode="after")
    def _check_density_ordering(self) -> ContextSettings:
        if self.density_hydrate >= self.density_proceed:
            raise ValueError("density_hydrate must be strictly below density_proceed")
        return self


class MemorySettings(BaseModel):
    """Decay, pruning and contradiction handling. RFC §4."""

    #: Confidence below which a fact is evicted from hot serving and
    #: compressed into a one-line cold-lake summary (RFC §4.2).
    #:
    #: This is an *override*, not the default eviction threshold: the sweep
    #: compares effective confidence against each domain's ``prune_floor``
    #: in the ``DOMAINS`` matrix (``memory/domains.py``) unless the operator
    #: sets this field explicitly. Unset, the default value below is inert
    #: — a deployment that never sets it sees exactly the per-domain
    #: eviction set. Setting it explicitly (including to ``0.15`` itself)
    #: replaces every mutable domain's floor for the sweep; see
    #: :meth:`explicit_prune_floor` and ``DecaySweeper``.
    prune_confidence_floor: Probability = 0.15

    #: Contradiction score at or above which both records are quarantined and a
    #: human tie-break is demanded (RFC §4.2).
    contradiction_threshold: Probability = 0.75

    #: Confidence both records are degraded to on quarantine.
    contradiction_degraded_confidence: Probability = 0.20

    #: Per-domain decay coefficients λ in ``C(t) = C0 · e^(-λt)``, t in days
    #: (RFC §4.1 matrix). Domains absent here do not decay.
    #:
    #: .. deprecated::
    #:    Kept only so existing ``PAA_MEMORY__DECAY_LAMBDA`` / ``.env``
    #:    entries keep parsing; the value is ignored. The sole source of λ
    #:    is :func:`paa.memory.domains.domain_policy` (the ``DOMAINS``
    #:    matrix). Setting this field explicitly emits a
    #:    :class:`DeprecationWarning` at load time; unknown domain keys are
    #:    dropped with a :class:`UserWarning` rather than failing the load
    #:    (warn-and-ignore).
    decay_lambda: dict[str, float] = Field(
        default_factory=lambda: {
            "long_term_distilled": 0.001,
            "semantic": 0.002,
            "reflection": 0.002,
            "relationship": 0.004,
            "temporal": 0.01,
            "tool": 0.05,
            "operational": 1.0,
        }
    )

    #: Graph edges below this weight are severed during curation.
    relationship_prune_floor: Probability = 0.10

    #: Reinforcement multiplier δ in the importance index (RFC §15.12).
    #:
    #: .. deprecated::
    #:    Read nowhere: the importance index's δ is fixed at the call layer
    #:    (``paa.memory.decay``). Kept only so existing ``PAA_MEMORY__*`` /
    #:    ``.env`` entries keep parsing; setting it explicitly emits a
    #:    :class:`DeprecationWarning` at load time.
    use_count_reinforcement: float = Field(default=0.01, ge=0.0)

    #: How often the decay sweep runs.
    #:
    #: .. deprecated::
    #:    Read nowhere: the decay/curation cadence is the daemon maintenance
    #:    loop's own ``maintenance_interval`` (6h default). Kept only so
    #:    existing entries keep parsing; setting it explicitly emits a
    #:    :class:`DeprecationWarning` at load time.
    decay_sweep_interval_hours: int = Field(default=6, ge=1)

    #: Nightly curation window (local time), and its hard wall-clock cap.
    #:
    #: .. deprecated::
    #:    ``curation_window_start_hour`` is read nowhere: curation runs on the
    #:    daemon's maintenance cadence, not a local-time window. Kept only so
    #:    existing entries keep parsing; setting it explicitly emits a
    #:    :class:`DeprecationWarning` at load time. (``curation_max_runtime_hours``
    #:    below is still live.)
    curation_window_start_hour: int = Field(default=2, ge=0, le=23)
    curation_max_runtime_hours: float = Field(default=2.0, gt=0)

    #: LLM-backed fact extractor model. Empty means the rule-based extractor
    #: is used (deterministic, zero cost, no network); set to a registry name
    #: (e.g. an OpenRouter model) to opt in to LLM fact extraction. The model
    #: is resolved through the router's ``model_adapter``; no vendor is
    #: hardcoded.
    extraction_model: str = ""

    #: Rate cap on the pending-embedding drain (PLAN:integration-fix:P07,
    #: ADR-0036): how many facts ``drain_pending_embeddings`` may embed per
    #: second. Declared here (the memory domain owns the drain) and enforced
    #: by the P07 wiring in ``memory/creator.py`` — this setting is the
    #: declaration, not the throttle itself.
    #:
    #: The plan names the setting but no default. ``100`` is the current
    #: batch size (``drain_pending_embeddings(limit=100)``) at the daemon's
    #: ~1 Hz drain cadence, so a deployment that never sets the field sees
    #: exactly today's throughput; the cap only bites when the cadence or
    #: batch size grows. Must be positive: a zero or negative rate would
    #: wedge the backlog rather than throttle it.
    drain_max_per_second: int = Field(default=100, ge=1)

    def explicit_prune_floor(self) -> float | None:
        """Return the operator-set eviction floor, or ``None`` when unset.

        The ``0.15`` default is deliberately inert: the sweep uses each
        domain's own ``prune_floor`` from the ``DOMAINS`` matrix unless this
        returns a value. Explicitness is detected via ``model_fields_set``,
        so setting the field to ``0.15`` by hand still counts as an override
        (it differs from every per-domain floor it replaces) while a
        deployment that never touches the field sees no change at all. Both
        environment (``PAA_MEMORY__PRUNE_CONFIDENCE_FLOOR``) and kwargs
        populate ``model_fields_set``, so the distinction holds however the
        operator set it.
        """
        if "prune_confidence_floor" not in self.model_fields_set:
            return None
        return self.prune_confidence_floor

    @model_validator(mode="after")
    def _warn_deprecated_decay_lambda(self) -> MemorySettings:
        """Deprecation + unknown-key hygiene for ``decay_lambda``.

        warn-on-use via ``model_fields_set`` (unset is silent, so default
        deployments see nothing). Unknown domain keys are warn-and-ignore:
        dropped with a :class:`UserWarning`, never a load failure, so a
        stale or mistyped ``.env`` entry cannot take the runtime down and a
        known key alongside a bad one still loads.
        """
        if "decay_lambda" not in self.model_fields_set:
            return self
        warnings.warn(
            "MemorySettings.decay_lambda is deprecated and ignored; per-domain "
            "decay coefficients live in paa.memory.domains.domain_policy (the "
            "DOMAINS matrix) and are the sole source. The field is kept only so "
            "existing PAA_MEMORY__DECAY_LAMBDA / .env entries keep parsing.",
            DeprecationWarning,
            stacklevel=1,  # level 2 lands in pydantic internals (R-W3-001)
        )
        # Delayed import: a module-level import of paa.memory.domains would
        # execute the memory package __init__, which imports curator ->
        # config, and cycle. By validation time both modules are loaded.
        from paa.memory.domains import MemoryDomain

        known = {d.value for d in MemoryDomain}
        unknown = sorted(k for k in self.decay_lambda if k not in known)
        if unknown:
            warnings.warn(
                f"MemorySettings.decay_lambda: unknown domain key(s) {unknown} "
                "dropped (warn-and-ignore); known keys are unaffected.",
                UserWarning,
                stacklevel=1,  # same attribution fix as above (R-W3-001)
            )
            self.decay_lambda = {k: v for k, v in self.decay_lambda.items() if k in known}
        return self

    @model_validator(mode="after")
    def _warn_unwired_memory_knobs(self) -> MemorySettings:
        """Mark the dead maintenance/reinforcement knobs deprecated-and-ignored.

        Three fields here are read by nothing: the daemon's maintenance loop
        owns the decay/curation cadence itself (a hardcoded 6h
        ``maintenance_interval``), and the importance index's reinforcement
        δ is fixed at the call layer. Setting any of them therefore has zero
        effect — an operator who set ``PAA_MEMORY__DECAY_SWEEP_INTERVAL_HOURS``
        believed the daemon's interval was configured while it was not. The
        ``decay_lambda`` validator above handles the same situation with the
        honest treatment, and this is that treatment applied to these: the
        fields keep parsing so existing ``PAA_MEMORY__*`` / ``.env`` entries
        keep loading, but an explicit set now says out loud that the value is
        ignored and where the behaviour actually lives. Unset (the default)
        stays silent.
        """
        unwired = sorted(
            name
            for name in (
                "use_count_reinforcement",
                "decay_sweep_interval_hours",
                "curation_window_start_hour",
            )
            if name in self.model_fields_set
        )
        if not unwired:
            return self
        warnings.warn(
            f"MemorySettings field(s) {unwired} are deprecated and ignored: "
            "nothing reads them. The decay/curation cadence is the daemon "
            "maintenance loop's own interval (6h default), the curation "
            "window hour is not wired, and the importance index's "
            "reinforcement delta is fixed at the call layer. The fields are "
            "kept only so existing PAA_MEMORY__* / .env entries keep parsing.",
            DeprecationWarning,
            stacklevel=1,  # level 2 lands in pydantic internals (R-W3-001)
        )
        return self


class PolicySettings(BaseModel):
    """Risk gating. RFC §9, §2.1 agent 4."""

    mode: PermissionMode = PermissionMode.ASK

    #: The P0.4 policy profile (ADR-0056) — a reviewed bundle of posture
    #: choices over the mode taxonomy. ``None`` = no profile (today's
    #: behavior, bit for bit): the field is *absent*, never a fake
    #: vocabulary member. A set profile **implies** its mode: an operator
    #: mode that conflicts with it is refused at load by the validator
    #: below, never precedence-resolved (profile-selected and
    #: operator-selected modes can be incomparable — READ_ONLY's grants are
    #: neither a subset nor a superset of LOCKDOWN's air-gap). Unknown
    #: values fail enum validation here, fail-closed: the env var is real,
    #: not an ``extra="ignore"`` no-op. Set via PAA_POLICY__PROFILE.
    profile: PolicyProfile | None = None

    #: Cosine similarity against an anti-goal at or above which the task is
    #: killed outright (RFC §2.1 agent 4).
    anti_goal_threshold: Probability = 0.82

    #: Confidence a plan must reach for AUTO mode to skip the human gate
    #: (RFC §9.1).
    auto_confidence_floor: Probability = 0.80

    #: Skills at or above this risk profile always demand a human gate,
    #: regardless of mode. Belt-and-braces over the permission matrix.
    always_gate_risk_profile: Probability = 0.90

    #: Policy evaluation must stay under this to keep the hot path responsive
    #: (RFC §2.1 agent 4 budget). Breaches are logged, not fatal.
    latency_budget_ms: float = Field(default=50.0, gt=0)

    #: Refuse every non-explicit mandate: an implicit runtime grant is not
    #: enough authority to proceed. Default false so legacy call sites keep
    #: working; forced true under LOCKDOWN (see ledger/mandate.py). Set via
    #: PAA_POLICY__REQUIRE_EXPLICIT_MANDATE.
    require_explicit_mandate: bool = False

    @model_validator(mode="after")
    def _profile_implies_its_mode(self) -> PolicySettings:
        """Bind the profile's mode; refuse an operator mode that conflicts.

        Three cases (the profile IS the resolution — no consumer ever needs
        a "profile overrides mode" branch):

        * profile set, mode not explicitly given (``PAA_POLICY__PROFILE``
        alone): the mode field's *default* is not an operator choice, so the
        profile's mode is assigned — "profile implies its mode".
        * profile set, mode explicitly set to the profile's own mode:
        redundant but consistent — allowed.
        * profile set, mode explicitly set to anything else: refused. The
        two postures can be incomparable (READ_ONLY's grants are neither a
        subset nor a superset of LOCKDOWN's air-gap), "the stricter one
        wins" is not well-defined, and letting a profile silently override
        an explicit LOCKDOWN would be a widening path. The distinction that
        makes this decidable is ``model_fields_set``: an env/init-provided
        mode is an operator choice, the field default is not.
        """
        if self.profile is not None:
            implied = PROFILE_SPECS[self.profile].mode
            if self.mode is not implied:
                if "mode" in self.model_fields_set:
                    raise ValueError(
                        f"policy profile {self.profile.value!r} selects permission mode "
                        f"{implied.value}; configured mode "
                        f"{self.mode.value} conflicts with it — unset PAA_POLICY__MODE "
                        f"or choose the matching profile"
                    )
                # Not an operator choice — the field default. The profile
                # implies its mode; assign it (mutation in an after-validator
                # is the documented way a derived value is bound).
                self.mode = implied
        return self


class SandboxSettings(BaseModel):
    """Containment. RFC §13, §14.

    SPEC DEVIATION (docs/adr/0006): gVisor (``runsc``) is a Linux user-space
    kernel and does not exist on Windows. The backend is pluggable; the
    Windows default combines a workspace jail, Job Object memory/CPU caps, a
    severed network path and a mandatory AST pre-scan. That is materially
    weaker than gVisor's syscall interception and is documented as such.
    """

    backend: Literal["auto", "subprocess", "wsl", "docker", "dryrun"] = "auto"

    #: OCI runtime the docker backend requests via ``--runtime`` (RFC §13). The
    #: default ``runc`` is stock namespaces; ``runsc`` selects gVisor's syscall
    #: interception (ADR-0019), the RFC's actual containment requirement, and is
    #: only honoured when the daemon reports a ``runsc`` runtime is registered.
    #: A string, not a Literal, so a site can name a bespoke runtime (e.g.
    #: ``kata-runtime``) without a code change.
    container_runtime: str = "runc"

    #: Wall-clock kill switch when the modality does not pin one.
    default_timeout_seconds: float = Field(default=30.0, gt=0)

    #: The wall-clock budget on the **container's start**, on the container
    #: backend only.
    #:
    #: A modality profile's timeout is a budget on the step's **work**, and
    #: the two are enforced **separately** (ADR-0031). The start is the
    #: daemon's work — creating the container, mounting the workspace,
    #: starting the process — and it is not the step's, so it does not come
    #: out of the step's budget.
    #:
    #: The two used to be *added together* and handed to a single timer,
    #: because ``docker run`` is one opaque call and the backend could not
    #: see where the start ended and the work began. The consequence was
    #: measured on this host: a step with a 0.25-second budget and a
    #: three-second workload ran for 3.6 seconds and was reported as
    #: ``timed_out=False``. The budget the caller set was not the budget
    #: the caller got.
    #:
    #: The start and the work are now observable separately, so this is a
    #: budget on its own: exceeding it is a **start** failure
    #: (``killed_reason="start_timeout"``), which is a host problem — a slow
    #: daemon, a missing image, a runtime that is not registered — and not a
    #: workload problem.
    #:
    #: Only the container backend spends it. The subprocess and WSL backends
    #: have no container start phase (a ``fork``/``exec`` is milliseconds, and
    #: the WSL2 VM's start happens in the cached health check, not per run),
    #: so they ignore it entirely and say so in their own report — the
    #: subprocess backend in both its ``preflight`` and its ``describe()``,
    #: the WSL backend in its ``describe()`` — rather than adding it to
    #: something.
    #:
    #: A value of ``0`` leaves the start no budget at all, which no real
    #: daemon can meet — the start needs a few hundred milliseconds even on a
    #: warm host — so it is a legitimate value only for a test that wants the
    #: start to fail.
    container_start_grace_seconds: float = Field(default=5.0, ge=0)

    #: SPEC DEVIATION (docs/adr/0009): the RFC's termination rule integrates
    #: memory over time (``∫MemoryUsage(t)dt > Ceiling``), which yields
    #: MB-seconds — dimensionally not a memory bound. We enforce peak RSS,
    #: which is what cgroups and Job Objects actually measure.
    enforce_peak_rss: bool = True

    #: Sampling period for the resource watchdog.
    watchdog_interval_seconds: float = Field(default=0.25, gt=0)

    #: Heartbeat cadence sandboxes emit to prove liveness (RFC §1.4).
    heartbeat_interval_seconds: float = Field(default=5.0, gt=0)

    #: Missed heartbeats before the host declares a worker dead.
    heartbeat_miss_tolerance: int = Field(default=3, ge=1)

    #: Deny network egress unless the skill holds ``PERM_NET_EGRESS``.
    default_deny_network: bool = True

    #: Maximum bytes captured from a sandbox's stdout/stderr, to stop a runaway
    #: process from exhausting host memory through the pipe.
    max_capture_bytes: int = Field(default=8 * 1024 * 1024, ge=4096)

    #: Nested delegation ceiling (RFC §2.2). Modality profiles may lower it.
    absolute_recursion_ceiling: int = Field(default=4, ge=0)

    #: Host↔container path translation for the Docker backend.
    #:
    #: The Docker daemon resolves a bind mount's source path against the
    #: **host** filesystem. When the runtime itself runs in a container, the
    #: path it knows is not the path the daemon must be given: a workspace at
    #: ``/data/workspaces/task-1`` inside the runtime is at
    #: ``<host>/workspaces/task-1`` on the host, and passing the former to
    #: ``docker run -v`` silently mounts a *different* directory — one the
    #: host creates, empty and root-owned.
    #:
    #: The format is comma-separated ``inside=host`` pairs, and the longest
    #: matching prefix wins. Empty means "the same path", which is the
    #: correct answer when the runtime is not containerised.
    #:
    #: It is a **string**, not a tuple of pairs, on purpose. pydantic-settings
    #: decodes a complex-typed field from an environment variable as JSON, so
    #: a tuple field would demand ``[["/data","/srv/paa/data"]]`` in the
    #: environment — and an operator who writes the obvious
    #: ``/data=/srv/paa/data`` would get a settings error at boot, with the
    #: container dying before it could print a diagnostic. ``NoDecode`` stops
    #: the JSON decode; the parsing happens here, where the error message can
    #: name the format.
    #:
    #: Example (this is what docker-compose.yml sets)::
    #:
    #:     PAA_SANDBOX__HOST_PATH_MAP="/data=/srv/paa/data"
    host_path_map: Annotated[str, NoDecode] = ""

    @property
    def host_path_pairs(self) -> tuple[tuple[str, str], ...]:
        """The parsed form of :attr:`host_path_map`.

        Strict: a malformed pair raises :class:`ValueError` naming the format
        and the offending text. It is strict because the alternative is
        *silent* degradation — a dropped pair means the Docker daemon is
        handed a path it does not recognise, and it answers by creating an
        empty, root-owned directory in its place. A wrong mount that fails
        loudly is strictly better than one that quietly mounts the wrong
        thing.

        The error is raised at the point of use, not at construction. The
        runtime must still boot on a misconfigured host: a container that
        dies during settings import cannot run ``paa doctor``, and the doctor
        is exactly the run that tells the operator what is wrong.
        :attr:`host_path_map_error` is the lenient view, for the diagnostic.
        """
        pairs: list[tuple[str, str]] = []
        for chunk in self.host_path_map.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            if "=" not in chunk:
                raise ValueError(
                    f"host_path_map entry {chunk!r} is not 'inside=host'. "
                    "Entries are comma-separated, e.g. "
                    "'/data=/srv/paa/data'"
                )
            inside, _, host = chunk.partition("=")
            inside = inside.strip()
            host = host.strip()
            # A trailing slash is noise, except on "/" itself — which is a
            # meaningful mapping ("everything under this root") and must not
            # be stripped into the empty string.
            if inside != "/":
                inside = inside.rstrip("/")
            if host != "/":
                host = host.rstrip("/")
            if not inside.startswith("/"):
                raise ValueError(
                    f"host_path_map entry {chunk!r} has a non-absolute "
                    f"'inside' path {inside!r}; it must be an absolute path "
                    "as the runtime sees it"
                )
            if not host.startswith("/"):
                raise ValueError(
                    f"host_path_map entry {chunk!r} has a non-absolute 'host' "
                    f"path {host!r}; it must be an absolute path on the "
                    "machine running the Docker daemon"
                )
            pairs.append((inside, host))
        return tuple(pairs)

    @property
    def host_path_map_error(self) -> str | None:
        """Why :attr:`host_path_map` cannot be parsed, or ``None``.

        The lenient counterpart to :attr:`host_path_pairs`: a diagnostic must
        be able to *report* a broken setting without raising on it.
        """
        if not self.host_path_map.strip():
            return None
        try:
            _ = self.host_path_pairs
        except ValueError as exc:
            return str(exc)
        return None

    #: The network a container with ``allow_network=True`` joins when the
    #: spec does not name one. Empty means the Docker daemon's default
    #: bridge, which has full host and internet reachability.
    #:
    #: The server topology does **not** set this: the tool layer chooses a
    #: network per plugin (the internal ``paa_tools`` for one that needs no
    #: egress, ``paa_tools_egress`` for one that does), and a value set
    #: globally would silently give every networked container the same
    #: reachability. Leaving it empty is the loud option — the backend logs
    #: that it is about to use the default bridge.
    default_container_network: str = ""


class ModelSettings(BaseModel):
    """Inference providers.

    SPEC DEVIATION (docs/adr/0007): the RFC pins vLLM + Llama-3-8B-Q8 at 85% of
    VRAM plus a concurrent Mistral-7B critic. vLLM publishes Linux-only wheels
    and requires CUDA/ROCm; the target machine is Windows with a 2 GB AMD iGPU.
    The runtime is therefore provider-agnostic and local-first with explicit,
    ledger-logged escalation.
    """

    #: Cheap local model for routing, classification and extraction.
    #:
    #: Any name in :mod:`paa.models.registry` is accepted (``ollama``,
    #: ``lmstudio``, ``llamacpp``, ``vllm``, ``tgwebui``, ``echo`` ...), so
    #: localhost inference is a one-word config change. The legacy values
    #: ``"ollama"``/``"llamacpp"``/``"echo"`` keep their exact previous
    #: behaviour and honour :attr:`local_base_url`; other registry names use
    #: their own loopback default unless :attr:`local_api_base` overrides it.
    local_provider: str = "ollama"
    local_model: str = "qwen2.5:3b-instruct"
    local_base_url: str = "http://127.0.0.1:11434"
    #: Base-URL override for a registry-selected local provider. ``None`` uses
    #: the provider's conventional localhost port.
    local_api_base: str | None = None

    #: Frontier model used only when a task escalates. Accepts any registry name
    #: (``anthropic``, ``gemini``, ``openai``, ``groq``, ``openrouter`` ...) or
    #: ``"none"`` to disable escalation entirely (air-gapped operation).
    escalation_provider: str = "anthropic"
    escalation_model: str = "claude-sonnet-5"
    #: The NAME of the environment variable the escalation credential is read
    #: from — never the key itself. An empty name names no variable, so it is
    #: refused here, at the configuration boundary, instead of threading
    #: ``""`` into a provider to surface as a refusal message that quotes an
    #: empty string.
    escalation_api_key_env: str = Field(default="ANTHROPIC_API_KEY", min_length=1)
    escalation_base_url: str | None = None
    #: Base-URL override for a registry-selected escalation provider. ``None``
    #: uses the platform's published endpoint.
    escalation_api_base: str | None = None

    #: Modalities at or above which escalation is permitted at all.
    escalate_at_or_above: ComplexityModality = ComplexityModality.COMPLEX

    #: Never escalate in these modes, whatever the modality says. LOCKDOWN is
    #: an air-gap promise; escalation is a network call.
    escalation_forbidden_modes: tuple[PermissionMode, ...] = (PermissionMode.LOCKDOWN,)

    #: Concurrent generative streams. 2 on constrained hardware (RFC §6.2).
    max_concurrent_streams: int = Field(default=2, ge=1)

    request_timeout_seconds: float = Field(default=120.0, gt=0)
    max_retries: int = Field(default=2, ge=0)
    #: Transport-level retries for *transient* failures — timeouts, connection
    #: errors and HTTP 408/429/5xx — before a provider is declared unavailable
    #: (SPEC DEVIATION (docs/adr/0021)). Deliberately a separate knob from
    #: :attr:`max_retries`, which is structured-output *repair* only: it re-asks
    #: after a malformed answer and never protects the request itself. Without
    #: this, one 429 or 5xx from a hosted gateway ends the whole run, and
    #: escalation policy can forbid the fallback that would have absorbed it.
    max_transport_retries: int = Field(default=2, ge=0)

    #: Opt-in wall-clock bound on ONE provider HTTP call — the wire request
    #: *and* the transport retries it is allowed to make inside it. ``None``
    #: (the default) leaves the behaviour exactly as it was: the loop's
    #: budget is ``request_timeout_seconds * (max_transport_retries + 1)``
    #: and httpx bounds each attempt per-read-chunk (ADR-0021). Setting it
    #: replaces that budget with a single hard deadline, so a provider that
    #: dribbles bytes — resetting httpx's read timer on every chunk — is cut
    #: anyway, the cut is retried within whatever deadline is left, and
    #: exhaustion raises a typed terminal failure (issue #136).
    #:
    #: It is opt-in on purpose and by the owner's decision: no default bound
    #: is introduced for deployments that did not ask for one. Environment
    #: spelling: ``PAA_MODELS__CALL_TIMEOUT_SECONDS``; ``paa agent
    #: --timeout`` maps onto this setting for that one invocation. Note the
    #: bound covers one ``_post_json``, not the whole logical turn — the
    #: structured-repair loop can still spend ``(max_retries + 1)`` times the
    #: knob, which is documented scope, not a bug.
    call_timeout_seconds: float | None = Field(default=None, gt=0)

    #: Embedding model. 384 dimensions matches the RFC's Qdrant collections.
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimensions: int = Field(default=384, ge=8)

    #: Fall back to a deterministic hash embedder when sentence-transformers is
    #: absent. Keeps the runtime testable without a 2 GB torch install; recall
    #: quality is materially worse, so it warns loudly at startup.
    allow_hash_embedder_fallback: bool = True

    # -- §8.1 controlled provider discovery ----------------------------------
    #:
    #: Additive knobs for :mod:`paa.models.discovery`, all default-off so the
    #: static registry table stays the whole world until an operator opens one
    #: of these doors. Discovery reads descriptor *metadata* only: it never
    #: imports package code, never crawls for Python modules, and never reads
    #: a credential value (§8.4 — secret names travel, values do not).
    #:
    #: Enabled-provider allowlist. Empty (the default) means the default
    #: policy: built-in registry rows are enabled and every externally
    #: discovered descriptor stays listed-but-disabled. Non-empty: an explicit
    #: allowlist of provider ids — anything not listed is
    #: ``disabled-by-allowlist``. Environment spelling (JSON list):
    #: ``PAA_MODELS__ENABLED_PROVIDERS='["ollama","echo"]'``.
    #:
    #: An entry that matches no discovered descriptor is **inert**: it enables
    #: nothing, and a non-empty allowlist still disables every built-in not
    #: listed in it — a typo in this list therefore turns providers *off*,
    #: never silently on. Discovery reports each unmatched entry as a
    #: diagnostic, so the typo is visible in the report rather than only in
    #: the absence of the provider.
    enabled_providers: tuple[str, ...] = ()

    #: Path to an operator-authored provider-descriptor JSON file (default off:
    #: empty string). Accepted shapes: one descriptor object, a list of them,
    #: or ``{"descriptors": [...]}``; each entry must declare
    #: ``"source": "operator-file"``. A malformed or missing file yields a
    #: bounded diagnostic and is skipped — it never breaks startup.
    provider_descriptors_file: str = ""

    #: Explicit allowlist of directories holding metadata-only package
    #: descriptors (default empty — nothing is scanned). Discovery reads
    #: ``*.descriptor.json`` files at the top level of each named directory,
    #: assigns each a ``package:<id>@<sha256(file bytes)>`` source, and never
    #: imports or executes anything found there (§8.1 prohibitions).
    provider_discovery_package_dirs: tuple[str, ...] = ()

    @field_validator("call_timeout_seconds")
    @classmethod
    def _finite_call_timeout(cls, value: float | None) -> float | None:
        """Refuse a non-finite bound — the daemon's only knob boundary.

        ``gt=0`` already refuses ``nan`` (no comparison with it is True),
        negatives and zero; ``inf`` — and spellings that overflow to it,
        like ``1e400`` — compares positive and passes it. An infinite
        deadline never expires, so the knob would announce itself as armed
        and cut nothing. The env spelling has no CLI flag to catch the typo
        first, so the field is where it is refused (the constructor of the
        HTTP providers refuses the same values at its own boundary).
        """
        if value is not None and not math.isfinite(value):
            raise ValueError(
                "call_timeout_seconds must be a finite number of seconds or None, "
                f"got {value}"
            )
        return value


class QueueSettings(BaseModel):
    """Backpressure and dispatch. RFC §6."""

    #: Depth at which the orchestrator degrades modality and sheds load.
    backpressure_depth: int = Field(default=10, ge=1)

    #: Depth at which non-essential ingestion is refused with HTTP 429.
    shed_load_depth: int = Field(default=50, ge=1)

    #: Delivery attempts before a message is parked in the dead-letter queue.
    max_delivery_attempts: int = Field(default=3, ge=1)

    #: How long a claimed-but-unacked message may sit before redelivery.
    visibility_timeout_seconds: float = Field(default=300.0, gt=0)

    #: Distributed lock TTL (RFC §1.4 ``lock:entity:*``).
    entity_lock_ttl_seconds: float = Field(default=60.0, gt=0)

    @model_validator(mode="after")
    def _check_depth_ordering(self) -> QueueSettings:
        if self.shed_load_depth <= self.backpressure_depth:
            raise ValueError("shed_load_depth must exceed backpressure_depth")
        return self


class ObservabilitySettings(BaseModel):
    """Tracing and metrics. RFC §10."""

    enabled: bool = True
    service_name: str = "paa-runtime"
    otlp_endpoint: str | None = None
    """When None, traces are recorded to the local ledger only — no egress."""

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = False
    #: Retain execution traces this long before the curator compresses them.
    trace_retention_days: int = Field(default=30, ge=1)


class AllocatorSettings(BaseModel):
    """Ledger-wired attention allocation. PLAN:integration-fix:P07, ADR-0036.

    The allocator consumes the ``workers:alloc`` stream and scores it with
    the ADR-0012 attention formula. Off by default (plan rollout §K): the
    gatherer ranks without it, so enabling is an operator choice, never a
    prerequisite.
    """

    #: Master switch for the allocator loop. ``False`` keeps today's
    #: gatherer-local ranking; ``True`` hands the controller the top
    #: ``max_results`` scored items per run.
    enabled: bool = False

    #: How many scored items the controller is notified about per run —
    #: top ``max_results`` by ADR-0012 score (plan P07: top 3-5). A zero
    #: would notify nobody, so the minimum is one.
    max_results: int = Field(default=5, ge=1)


class TierSettings(BaseModel):
    """T0-T4 retention tier layer. PLAN:integration-fix:P09, ADR-0037.

    Tier moves are ledger events before hot-row moves, so the layer is
    replayable; the sweep starts in dry-run (log only) until the first
    deleting tick is gated on the R3 snapshot-restore check.
    """

    #: When True (the default), the tier sweeper logs the moves it would
    #: make and writes nothing — no events, no row moves. The one-way
    #: column and the deterministic T2 backfill ship regardless; this flag
    #: gates only the deleting ticks.
    dry_run: bool = True


class RetentionSettings(BaseModel):
    """Data retention / compaction policy v1 (spec §6.2; INV-10's design).

    The one rule that out ranks every knob below: **the ledger is never
    pruned.** ``system_state_ledger`` is the source of truth and stays
    append-only — the tick reports a ledger census (events, bytes, oldest
    event) and deletes nothing. Every other domain is bounded by a knob here
    and swept by :class:`paa.retention.sweeper.RetentionSweeper` on the
    daemon's maintenance loop (after curation, outside its lock — retention
    never touches ``hot_serving_active_facts``).

    Per-domain defaults, stated once (the spec §6.2 exit criterion):

    * **ledger** — never deleted (above); archival is ``paa ledger export``
      plus INV-09's backup/restore, an operator action, not a sweep.
    * **cold-lake blobs** — GC is gated by a reference census and ships
      ``off``; a blob referenced by ``cold_lake_signals``,
      ``cold_lake_artifacts_archive`` (either ``blob_uri`` or
      ``sha256_checksum`` — the digest *is* the address) or a blobbed ledger
      payload stub is never a candidate. The census is a superset of what
      ``paa backup import`` verifies, so a GC pass cannot leave a future
      backup unrestorable.
    * **indexes** (vector/graph) — the curator's floors and ``retain_only``
      own them; no knob here duplicates theirs.
    * **queues + leases** — done/dead row retention below; lease reaping
      stays where it is (every dispatch cycle + boot).
    * **WAL / DB** — ``vacuum_interval_hours`` schedules
      ``integrity_check`` *then* ``vacuum`` (never inside a transaction;
      a failed integrity check blocks the vacuum, fail-closed).
    * **TUI / local state** — v1 decision: no knob. ``runtime.log``
      rotation needs ``cli/chat.py`` (outside this wave's write-set);
      shipping an unwired knob would repeat the dead-knob finding
      ``trace_retention_days`` already is (INV-10 F-4).
    * **workspace / thread artifacts** — v1 decision: no knob, no deletion.
      Workspaces can be the operator's only copy of results (INV-10 F-8);
      only the drift-mirror GC (M9) runs, unchanged.
    * **evidence bundles / CI artifacts** — content-addressed and
      operator-pathed; no in-repo accumulation to bound (INV-10 M14).

    The tick's first run in a daemon's lifetime is a dry-run preview even
    when ``dry_run`` is off (the curator's first-tick discipline); this
    class-level ``dry_run`` keeps the whole feature report-only until the
    operator opts in.
    """

    #: Master switch. ``False`` (or a daemon that never runs a maintenance
    #: tick) is exactly today's behaviour: nothing is archived, deleted or
    #: vacuumed by this subsystem.
    enabled: bool = True

    #: Report-only until flipped. The default is deliberately the safe
    #: direction (INV-10: "off = today's behaviour, exactly"); a deployment
    #: that wants its done-queue rows actually deleted says so once, in env
    #: (``PAA_RETENTION__DRY_RUN=0``), after reading a dry-run report.
    dry_run: bool = True

    #: Finished execution-run traces (``hot_serving_execution_runs``) older
    #: than this are purged by the sweep (unfinished runs are never purged —
    #: an ancient in-flight row is evidence of an unresolved crash; enforced
    #: inside ``RunsStore.purge_older_than``). This knob is the enforcer the
    #: pre-existing ``ObservabilitySettings.trace_retention_days`` never had
    #: (INV-10 F-4's dead-knob finding); the value matches its default.
    execution_runs_retention_days: int = Field(default=30, ge=1)

    #: ``queue_messages`` rows in ``done`` state older than this are deleted
    #: by the sweep, in bounded batches with one observable log line per
    #: sweep. Done rows are invisible to ``depth()``/backpressure, so
    #: deleting them changes no dispatch behaviour — only the unbounded
    #: growth (INV-10 F-1).
    queue_done_retention_days: int = Field(default=7, ge=1)

    #: Dead-letter rows are evidence of work the runtime gave up on, so they
    #: outlive done rows; each removed id is logged at WARNING before the
    #: delete (the log line is the audit trail — INV-10's rule).
    queue_dead_retention_days: int = Field(default=30, ge=1)

    #: Recovery marks per *terminal* lineage to keep (newest K by
    #: ``state_version``). Marks of open lineages are live restore material
    #: and are never touched; a terminal lineage's older marks are dead
    #: weight (INV-10 F-3).
    recovery_marks_retention_per_correlation: int = Field(default=3, ge=1)

    #: Hours between ``integrity_check`` + ``VACUUM`` passes. The check runs
    #: first and a failed check blocks the vacuum (fail-closed: reclaiming
    #: space in a corrupt file destroys the evidence). The cadence is stamped
    #: in ``<PAA_HOME>/retention_vacuum.json`` — file-based like the
    #: reflection marker, because no retention EventType exists and inventing
    #: one for bookkeeping is exactly what ADR-0008 warns against.
    vacuum_interval_hours: int = Field(default=24, ge=1)

    #: Cold-lake blob GC posture. ``off``: no blob census, no blob deletion
    #: (v1 default) — the crash-orphan staging ``.part`` sweep still runs on
    #: wet ticks (``clear_staging`` runs before this knob is consulted; the
    #: junk it removes is by definition abandoned, not policy-relevant).
    #: ``dry-run``: census + report, no deletion. ``on``: census,
    #: double-checked reference gate, deletion. Enumeration is
    #: filesystem-CAS only (``iter_blobs``); an S3 cold lake reports
    #: unsupported and skips rather than pretending.
    cold_lake_gc: Literal["off", "dry-run", "on"] = "off"


class CostGateSettings(BaseModel):
    """Advisory memory-cost gate. PLAN:integration-fix:P08, ADR-0040.

    The curator emits a deprecation *suggestion* when the advisory total
    cost at or above the threshold; it never auto-deletes (the
    never-auto-resolve invariant), so this gate cannot hide a fact — the
    fact stays in the hot set either way.
    """

    #: Master switch for the advisory suggestion. ``False`` (the default)
    #: means the curator never computes or logs the suggestion.
    enabled: bool = False

    #: Cost scale at or above which a suggestion is emitted. Positive:
    #: a zero or negative threshold would suggest on every tick.
    threshold: float = Field(default=1.0, gt=0)


class CostSettings(BaseModel):
    """The per-token price table the recorder's spend ceiling estimates with (P2-4).

    A cost ceiling on a mandate is only as honest as its estimate, and the
    estimate here is a **floor**, not a bill: it is computed from the token
    usage providers report, at the two prices below, and nothing else.
    Three consequences are stated once here and hold everywhere the ceiling
    is enforced:

    * **Default zero means estimation is off.** With both prices at their
      zero default no estimate is computed at all — a ceiling set against a
      zero price table simply never trips, and the run's record says so
      (``cost_estimation_active: false`` in the proxy's close event) rather
      than pretending to have checked.
    * **External CLIs still report nothing.** A harness that never surfaces
      its provider usage contributes no samples; its recorded spend stays
      zero. The ceiling then never trips on usage PAA cannot see — the
      estimate is a floor over *reported* usage, never the whole bill.
    * **Prices are stamped into the run's summary at spawn time** (the same
      single-source-of-truth rule the policy follows), so the ceiling's
      currency basis is pinned by the record: the proxy serving the run
      re-derives the estimate from the summary, never from a config file
      that may have changed since spawn.

    The prices are **per million tokens**, the unit every provider's own
    price sheet quotes, so an operator copies numbers straight off the
    sheet without a mental division.
    """

    #: USD per 1M prompt (input) tokens. ``0.0`` — the default — means no
    #: estimate is contributed from the prompt side.
    prompt_usd_per_mtok: float = Field(default=0.0, ge=0)

    #: USD per 1M completion (output) tokens. ``0.0`` — the default — means
    #: no estimate is contributed from the completion side.
    completion_usd_per_mtok: float = Field(default=0.0, ge=0)

    @property
    def estimation_enabled(self) -> bool:
        """Whether any price is configured, i.e. whether estimates exist.

        A single positive price turns estimation on: the unpriced side
        contributes zero to the floor, which is exactly what "you did not
        price that side" means — an incomplete floor, not a fabricated one.
        """
        return self.prompt_usd_per_mtok > 0 or self.completion_usd_per_mtok > 0


class VaultSyncSettings(BaseModel):
    """Dual-vault sync. PLAN:integration-fix:P10, ADR-0038.

    Sync copies human-edited governance into the managed vault blocks under
    fence precedence. Off by default until one supervised manual sync has
    passed; a fence conflict is a named-path error, never a silent
    overwrite.
    """

    #: Master switch for vault sync. ``False`` (the default) leaves the
    #: vault files untouched by the runtime.
    enabled: bool = False


class CodingSettings(BaseModel):
    """The ``coding`` pilot specialist's toggle. ADR-0041.

    Only the coding pilot exists: research/writing/data-analysis/ops are
    gated behind the pilot's routing-precision gate, so there is exactly
    one nested toggle today. The nesting is deliberate — each gated
    specialist grows its own sub-model with the same shape
    (``PAA_SPECIALISTS__<NAME>__ENABLED``), instead of a flat field that
    has to be renamed when the second specialist ships.
    """

    #: Master switch for the coding specialist. ``False`` (the default)
    #: means delegation to the coding specialist is not registered.
    enabled: bool = False


class SpecialistsSettings(BaseModel):
    """Specialist agents. PLAN:integration-fix:P11, ADR-0041.

    Pilot-first: one specialist (``coding``) ships, the rest are gated.
    See :class:`CodingSettings` for why the pilot is a nested sub-model
    rather than a flat field.
    """

    coding: CodingSettings = Field(default_factory=CodingSettings)


class ReflectionSettings(BaseModel):
    """Weekly reflection wiring. PLAN:integration-fix:P13.

    The reflection engine analyzes the last 7 days of ledger history and
    writes anti-patterns into the playbook. The plan names this flag but
    no default; ``False`` (the conservative, opt-in value) means a
    deployment that never sets the field sees no new daemon loop and no
    playbook writes, matching the rollout rule that every new loop is
    operator-enabled first.
    """

    #: Master switch for the scheduled weekly reflection. ``False`` (the
    #: default) leaves ``run_weekly`` callable manually only.
    enabled: bool = False


class MCPSettings(BaseModel):
    """The MCP server surface (``paa mcp serve``, SPEC 2 §3.1 C4.5).

    The server is stdio-only: it is spawned by the MCP client (Claude Code,
    Codex, Cursor, OpenCode) and speaks JSON-RPC 2.0 over stdin/stdout, so
    there is no socket, no bind address, and nothing for the loopback rule
    (:attr:`Settings.allow_non_loopback`) to widen. If a TCP serve mode is
    ever added, it must mirror that validator — bind 127.0.0.1 only and
    refuse anything else unless the operator overrides deliberately.
    """

    #: The NAME of the environment variable holding the MCP token — never the
    #: token itself. Config stores names of secrets, never values (the same
    #: indirection :attr:`StorageSettings.s3_secret_key_env` and
    #: :attr:`ModelSettings.escalation_api_key_env` use): the server reads the
    #: variable named here at startup, and when it holds a non-empty value
    #: every client must present that token in its ``initialize`` params
    #: before any tool executes. Unset, the server runs unauthenticated over
    #: the spawn pipe — the client it was spawned by is the only writer.
    #:
    #: S105: this is the *name* of an environment variable, not a secret value.
    token_env: str = "PAA_MCP_TOKEN"

    #: The chat session id that session-less tool calls fall back to
    #: (``memory_remember`` is session-scoped by contract; the memory reads
    #: journal their consults onto a session lineage when one resolves).
    #: ``None`` (the default) means session-less calls behave session-less:
    #: consults land on their own lineage and ``memory_remember`` refuses
    #: until the caller names a session.
    default_session: str | None = None


def _parse_hhmm(value: str) -> tuple[int, int]:
    """Parse a strict ``HH:MM`` wall-clock row.

    Config-local (not imported from the ambient scheduler — config must not
    import the layer it configures) so the validator can fail a mistyped
    digest time or quiet-hours edge at load time with the offending value
    named, instead of a scheduler that silently never ticks.
    """
    parts = value.split(":")
    if len(parts) != 2 or not all(
        p.isascii() and p.isdigit() and len(p) == 2 for p in parts
    ):
        raise ValueError(f"{value!r} is not an HH:MM wall-clock time")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise ValueError(f"{value!r} is not an HH:MM wall-clock time")
    return hour, minute


class TelegramChannelSettings(BaseModel):
    """The telegram channel's config rows (ADR-0061 §2, §6).

    Both fields are explicit config rows: an absent token leaves the whole
    channel unconfigured, and the adapter never touches the network —
    ``poll()`` returns nothing and ``send()`` refuses, by design.
    """

    #: The bot token's VALUE, not an env-var name. The task surface for the
    #: ambient channel is a single row an operator fills from their bot
    #: father; it is set via ``PAA_AMBIENT__TELEGRAM__BOT_TOKEN`` and is
    #: never logged, never journalled, never shown by ``paa doctor``. Empty
    #: (the default) means the channel is unconfigured and offline.
    #:
    #: S105: the default is the empty string — there is no secret here, only
    #: the slot an operator fills (config.py carries the S105 exemption for
    #: exactly this class of field name).
    bot_token: str = ""

    #: The telegram user ids (as strings) the intake guard admits. This is
    #: the config allowlist of ADR-0061 §2: a sender the API authenticated
    #: but this list does not contain is refused as unknown, and the message
    #: surfaces in the digest — never as a task. Empty means nobody is
    #: admitted: the channel can poll, but every trigger it produces is
    #: refused until the operator names a sender here.
    allowed_sender_ids: tuple[str, ...] = ()

    #: The chat id outbound notifications go to. Outbound is unconfigured
    #: without it even when the token is set: a bot that can hear the
    #: operator is not yet a bot that may speak to them (ADR-0061 §5,
    #: outbound restraint — v1 speaks only notifications and drafts).
    operator_chat_id: str = ""


class AmbientTriggerRuleSettings(BaseModel):
    """One explicit ambient trigger rule config row (ADR-0061 §6).

    Config-side mirror of :class:`paa.ambient.intake.TriggerRule`.
    Nothing runs unattended until the operator declares a row here and
    enables the module; an invalid channel or empty identity fails closed
    at config load time.
    """

    rule_id: str
    channel: str
    mandate_template_ref: str
    sender: str | None = None
    requires_approval: bool = False

    @model_validator(mode="after")
    def _check_rule_fields(self) -> AmbientTriggerRuleSettings:
        if not self.rule_id.strip() or not self.mandate_template_ref.strip():
            raise ValueError(
                "a trigger rule names itself and its mandate template: an "
                "unnamed rule cannot be refused by name or audited"
            )
        if self.sender is not None and not self.sender.strip():
            raise ValueError(
                "a trigger rule sender filter must be non-empty or None "
                "(wildcard); whitespace-only senders cannot match safely"
            )
        if self.channel not in AMBIENT_CHANNELS:
            raise ValueError(
                f"unknown ambient channel {self.channel!r}; the vocabulary "
                f"is {sorted(AMBIENT_CHANNELS)}"
            )
        return self


class AmbientSettings(BaseModel):
    """The ambient intake layer's posture (ADR-0061).

    The ambient layer (schedules, channel messages, file/git watchers) is
    the producer decision D-1 deferred, and the most hostile input PAA will
    ever hold. Its defaults are therefore all-off: nothing runs unattended
    until ``enabled`` is explicitly True and each trigger is an explicit
    config row. The digest is the default outbound; push is reserved for
    the blocked-on-you, failure and needs-approval cases, each individually
    config-gated, all subject to quiet hours.
    """

    #: Master switch. ``False`` (the default) means nothing ambient runs:
    #: no trigger is admitted, no digest tick is scheduled, and every push
    #: is suppressed — the intake guard's fail-closed first gate.
    enabled: bool = False

    #: Per-channel config rows. Only telegram ships rows in v1; the other
    #: channels (file-watch, git-watch, api) have no allowlist yet and so
    #: admit nobody — the operator enables them by adding rows, not by
    #: flipping a global.
    telegram: TelegramChannelSettings = Field(
        default_factory=TelegramChannelSettings
    )

    #: Explicit trigger rules (ADR-0061 §6: nothing runs until it is a
    #: config row). Empty by default so even an enabled module with an
    #: allowlisted sender refuses every trigger with
    #: ``refused_no_matching_rule`` until the operator declares a rule here.
    rules: tuple[AmbientTriggerRuleSettings, ...] = ()

    #: Wall-clock times (``HH:MM``) the digest goes out. Default twice
    #: daily, morning and evening; the scheduler computes the next tick
    #: from these. An empty tuple disables the digest tick entirely (push,
    #: if enabled, still runs on its own cases).
    digest_times: tuple[str, ...] = ("07:30", "19:30")

    #: The three push cases of ADR-0061 §6. Each defaults True — the digest
    #: is the *default* outbound, push is reserved for exactly these — and
    #: each is individually switchable, because "blocked on you" and "you
    #: must approve" are the two cases a silent runtime is worse than a
    #: buzzing one.
    push_blocked_on_operator: bool = True
    push_failure: bool = True
    push_needs_approval: bool = True

    #: Quiet hours, ``HH:MM`` start and end. A start > end wraps midnight
    #: (the shipped default: 22:00-07:00); start == end disables the
    #: window. During quiet hours ``should_push`` refuses every case —
    #: the digest absorbs what push would have said.
    quiet_hours_start: str = "22:00"
    quiet_hours_end: str = "07:00"

    @model_validator(mode="after")
    def _check_wall_clock_times(self) -> AmbientSettings:
        """Every ``HH:MM`` row parses, fail-closed at load time.

        A mistyped digest time or quiet-hours edge must die at boot with a
        named field, not surface as a scheduler that silently never ticks
        or a quiet window that is never quiet.
        """
        for field in (
            *self.digest_times,
            self.quiet_hours_start,
            self.quiet_hours_end,
        ):
            _parse_hhmm(field)
        return self

    @model_validator(mode="after")
    def _check_unique_rule_ids(self) -> AmbientSettings:
        """Reject duplicate ``rule_id`` values so audit attribution stays unambiguous."""
        seen: set[str] = set()
        for rule in self.rules:
            if rule.rule_id in seen:
                raise ValueError(
                    f"duplicate ambient trigger rule_id {rule.rule_id!r}; "
                    "every rule must have a unique identity for auditing"
                )
            seen.add(rule.rule_id)
        return self


class ChatSettings(BaseModel):
    """The chat surface (SPEC 2 §3.1 C4.1-C4.3). Offline-first by default.

    ``model`` names a *registry row* (:func:`paa.models.registry.resolve_spec`),
    not a vendor: the default ``"echo"`` resolves to the deterministic offline
    provider, so a chat deployment demos with no network, no key and no local
    model server. Every other registry name (ollama, openai-compatible,
    anthropic, ...) works through the same seam and needs whatever credential
    its row names.
    """

    #: Registry provider name backing chat turns. ``"echo"`` is offline and
    #: deterministic; it is the default so tests and the offline demo need no
    #: network (SPEC 2 §3.2 "Offline-first").
    model: str = "echo"

    #: Whether ``/model save`` may persist the current model into the CWD
    #: ``.env`` as ``PAA_CHAT__MODEL``. Default off: rewriting a config file
    #: is the operator's word, not a side effect of a slash command — flip it
    #: on deliberately (env or ``.env``) and the save door stops refusing.
    save_model_choice: bool = False

    #: Whether the chat surfaces offer the task-tools door (#306): a narrow,
    #: bearer-authenticated HTTP client for the ingestion API the CLI uses
    #: (submit parked-for-approval, status, thread harness swap, agent
    #: steering message). Default off — the door is an operator opt-in, and
    #: a chat boot without it is exactly the chat that always was.
    task_tools_enabled: bool = False

    #: The door's base URL. ``None`` (the default) derives it from the flat
    #: API bind ``api_host`` / ``api_port`` (127.0.0.1:8787) — the address
    #: ``paa serve`` actually listens on — so the default needs no operator
    #: input; an explicit value wins for a non-default topology. It must be
    #: an absolute ``http(s)`` URL (checked below), and — because the API's
    #: bearer token travels to whatever host it names — a non-loopback host
    #: is refused unless ``PAA_ALLOW_NON_LOOPBACK=1`` (``Settings._enforce_loopback``,
    #: the rule the API bind itself is held to).
    api_base_url: str | None = None

    #: The persisted palette the TUI doors boot through (issue #61):
    #: ``PAA_CHAT__THEME`` names a builtin (default, high-contrast, light,
    #: dracula, paper, solarized-dark) or a ``PAA_HOME/themes/<name>.toml``
    #: override, and a ``paa chat`` start with no ``--theme`` flag resolves
    #: it exactly like the flag (a typo is still the loader's named
    #: refusal). ``None`` (the default) boots the shipped default palette;
    #: ``--theme <name>`` wins over the key, the ``--model`` precedence
    #: shape.
    theme: str | None = None

    #: Whether ``/theme save`` may persist the current palette into the CWD
    #: ``.env`` as ``PAA_CHAT__THEME``. Default off for the same reason as
    #: :attr:`save_model_choice`: rewriting a config file is the operator's
    #: word — flip it on deliberately and the save door stops refusing.
    save_theme_choice: bool = False

    #: Hard token ceiling for the chat context bundle (C4.3). ``None`` (the
    #: default) resolves from the context engine's existing planner ceiling
    #: (:attr:`ContextSettings.token_ceiling`) at use time, so the chat
    #: surface inherits the runtime's one budget line instead of growing a
    #: second one that can drift. An explicit value wins for a deployment
    #: that wants chat tighter (or looser) than the task planner.
    token_budget: int | None = Field(default=None, ge=1)

    #: Cross-session episodic reads. ``False`` (the default) makes a
    #: session's raw turns visible only inside that session; semantic facts
    #: are global either way, with the originating session stamped in their
    #: provenance. ``True`` lifts the episodic fence deliberately (the
    #: operator's word, not a default) — a refusal is recorded on the
    #: ``MEMORY_RECALL_CONSULTED`` payload either way, so the ledger shows
    #: the fence worked.
    cross_session_episodic: bool = False

    #: Whether a chat turn may call tools through the ``@use-skill`` door:
    #: it gates the built-in read-only catalogue (ledger/memory reads
    #: registered as ``native`` provider skills). Default off — the same
    #: opt-in posture every risky feature in this tree ships with
    #: (``allow_unverified``, ``cross_session_episodic``). The coder work
    #: catalogue (file edits, shell, git) is a separate door (issue #64):
    #: it opens only when the operator binds ``--workspace``, and every
    #: call then sits behind the coder permission policy (mode, approvals)
    #: and the sandbox — never this flag.
    #: Lifting it changes the turn's prompt (the ``[capabilities]`` section
    #: gains lines) and nothing else — the dispatch itself already crosses
    #: the USA's permission check, the risk gate and the coder journal.
    tools_enabled: bool = False
    #: Session naming mode (#62, ADR-0064). ``"manual"`` (the default):
    #: sessions carry a name only when the operator sets one (``/rename``,
    #: ``/new <name>``, ``paa chat --name``). ``"auto"``: after a session's
    #: first completed turn, a one-shot model call names it (the echo seam
    #: has no titling to give, so it takes the deterministic first-message
    #: fallback) — and an operator-set name always wins, because auto
    #: naming never runs on a lineage that already carries one. Env:
    #: ``PAA_CHAT__SESSION_NAMING``; in-session switch: ``/naming``.
    session_naming: Literal["manual", "auto"] = "manual"

    #: Stream reply deltas to the caller's callback. The ledger records the
    #: final reply either way; this only shapes the transport surface.
    streaming: bool = True

    #: How many of THIS session's most recent turns the bundle carries.
    last_k_turns: int = Field(default=6, ge=0)

    #: How many semantic facts a turn's recall may consult.
    recall_k: int = Field(default=5, ge=0)

    #: The persona slot's text. The first thing packed into every bundle and
    #: the first thing a small ceiling evicts.
    persona: str = "You are PAA, a local-first assistant with persistent memory."

    @field_validator("api_base_url")
    @classmethod
    def _api_base_url_is_http(cls, value: str | None) -> str | None:
        """An explicit door URL is an absolute ``http(s)`` URL, or unset.

        The door attaches the API bearer to every request it sends here, so
        the scheme is closed to the two that carry it. ``None`` is the
        derived default and is not checked.
        """
        if value is None:
            return value
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or parts.hostname is None:
            raise ValueError(
                "chat.api_base_url must be an absolute http(s) URL with a host"
            )
        return value


# ---------------------------------------------------------------------------

#: The hosts the API may bind — and the chat task-tools door may call —
#: without the ``PAA_ALLOW_NON_LOOPBACK=1`` override: IPv4 loopback, its
#: name, and IPv6 loopback (``urlsplit().hostname`` spells the IPv6 form the
#: same unbracketed way ``Settings.api_host`` does).
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset(
    {"127.0.0.1", "localhost", "::1"}
)


class Settings(BaseSettings):
    """Top-level runtime configuration."""

    model_config = SettingsConfigDict(
        env_prefix="PAA_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_default=True,
    )

    home: Path = Field(default_factory=_default_home)

    storage: StorageSettings = Field(default_factory=StorageSettings)
    effects: EffectsSettings = Field(default_factory=EffectsSettings)
    context: ContextSettings = Field(default_factory=ContextSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    policy: PolicySettings = Field(default_factory=PolicySettings)
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    models: ModelSettings = Field(default_factory=ModelSettings)
    queue: QueueSettings = Field(default_factory=QueueSettings)
    observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)
    allocator: AllocatorSettings = Field(default_factory=AllocatorSettings)
    tier: TierSettings = Field(default_factory=TierSettings)
    retention: RetentionSettings = Field(default_factory=RetentionSettings)
    cost_gate: CostGateSettings = Field(default_factory=CostGateSettings)

    #: The recorder's spend-ceiling price table (P2-4): per-million-token
    #: prices, default zero = estimation off. See :class:`CostSettings` for
    #: exactly what the estimate is and is not.
    cost: CostSettings = Field(default_factory=CostSettings)

    vault_sync: VaultSyncSettings = Field(default_factory=VaultSyncSettings)
    specialists: SpecialistsSettings = Field(default_factory=SpecialistsSettings)
    reflection: ReflectionSettings = Field(default_factory=ReflectionSettings)
    chat: ChatSettings = Field(default_factory=ChatSettings)
    mcp: MCPSettings = Field(default_factory=MCPSettings)

    #: The ambient intake layer (ADR-0061). Default-off: nothing runs
    #: unattended until the operator flips ``enabled`` and names triggers.
    ambient: AmbientSettings = Field(default_factory=AmbientSettings)

    #: Bind address for the ingestion API. Loopback only — the RFC's "no public
    #: edge ingestion" constraint is enforced here rather than documented.
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8787, ge=1, le=65535)

    #: Escape hatch for the loopback constraint.
    #:
    #: RFC §6 "Out of Scope" forbids public ingestion routes, and the default
    #: enforces that. But a containerised runtime *has* to bind something
    #: other than loopback: Docker publishes a port by rewriting the
    #: destination to the container's address, and a socket bound to the
    #: container's own loopback does not accept a packet addressed to that
    #: interface. The host-side binding stays loopback-only, so the escape
    #: hatch loosens the *container's* bind, not the host's exposure.
    #:
    #: It is a *field* rather than a bare environment variable read inside a
    #: validator, so that it appears in the settings schema, in ``paa doctor``,
    #: and in the deployment guide's configuration table — and so that the
    #: compose file's variable list can be checked against the schema, which
    #: is exactly the check that caught it being invisible.
    allow_non_loopback: bool = False

    #: Escape hatch for the unattended advisory-containment refusal (P2-1).
    #:
    #: ``backend="auto"`` degrades to the subprocess backend when no
    #: namespace-or-better backend is healthy — advisory containment (a
    #: workspace jail, same kernel, user and network stack as the host;
    #: ADR-0006). An *unattended* door (the ``paa serve`` daemon, a
    #: ``paa record run --unattended`` CI wrap) refuses that degrade unless
    #: this flag is set explicitly, because nobody is watching to see the
    #: warning. Environment spelling is exactly the plan's name:
    #: ``PAA_ALLOW_PROCESS_SANDBOX=1``. Interactive runs keep the warning and
    #: never hit the refusal.
    allow_process_sandbox: bool = False

    #: The ingestion API's bearer token (P2-5, D2). When set (env
    #: ``PAA_API_TOKEN``), the API's endpoints except /health require exactly this
    #: value in ``Authorization: Bearer <token>``; when unset, the app
    #: resolves the token from ``PAA_HOME/api-token`` at boot — reading it
    #: if present, generating and storing it (mode 0600) if not — because
    #: any local user can otherwise approve a gate on a loopback bind.
    #: Non-loopback binds refuse to start without the explicit env value
    #: (``_enforce_api_auth``, the loopback rule's sibling).
    api_token: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalise_home(cls, data: Any) -> Any:
        """Normalise ``home`` the way :func:`_default_home` does.

        pydantic-settings hands a ``PAA_HOME`` value from the environment or
        the CWD ``.env`` straight to the ``home`` field: no ``expanduser``, no
        ``resolve``, and an empty value is a *value* rather than an absent
        one. The default factory normalises; the env path did not — so
        ``PAA_HOME=~/paa`` (the ``.env`` file and systemd ``Environment=``,
        neither of which expands a tilde) re-rooted every storage path onto a
        literal ``~`` directory under the CWD, and an empty ``PAA_HOME=`` put
        the ledger in the CWD itself. ``_propagate_home`` then compounded it:
        comparing the raw value against the normalised default, it saw a
        mismatch and rewrote the *correct* storage defaults onto the raw
        path.

        The rule is one line: **whatever reaches the ``home`` field is
        already the path it will be used as.** An empty value means unset —
        the same contract :func:`dotenv_value` states, that ``KEY=`` is an
        absent key — and anything else is expanded and resolved exactly the
        way :func:`_default_home` resolves it, so the field and the defaults
        it is compared against are the same path by construction.
        """
        if not isinstance(data, dict) or "home" not in data:
            return data
        raw = data["home"]
        if not isinstance(raw, (str, Path)):
            return data  # let pydantic reject the wrong type, not this validator
        if isinstance(raw, str) and not raw.strip():
            data.pop("home")  # empty == unset: fall back to _default_home()
            return data
        data["home"] = Path(raw).expanduser().resolve()
        return data

    @model_validator(mode="after")
    def _enforce_loopback(self) -> Settings:
        """Refuse non-loopback binds unless explicitly overridden.

        A model validator rather than a field validator, because the check
        needs both ``api_host`` and ``allow_non_loopback`` — a field
        validator sees one field at a time and cannot ask its sibling.

        The chat task-tools door's explicit base URL (#306) is held to the
        same rule for the same reason: it is where that door sends the
        API's bearer token, so a URL that points off-host is a bind by
        another name. Only an *enabled* door is checked — a URL nothing
        sends to is inert, and refusing it would be noise on every chat
        boot that merely carries a stale value.
        """
        if self.api_host not in _LOOPBACK_HOSTS and not self.allow_non_loopback:
            raise ValueError(
                f"api_host {self.api_host!r} is not loopback. The runtime is "
                "single-user and local-first; set PAA_ALLOW_NON_LOOPBACK=1 to "
                "override deliberately."
            )
        door_url = self.chat.api_base_url
        if self.chat.task_tools_enabled and door_url is not None:
            host = urlsplit(door_url).hostname
            if host not in _LOOPBACK_HOSTS and not self.allow_non_loopback:
                raise ValueError(
                    f"chat.api_base_url {door_url!r} is not loopback: the "
                    "task-tools door would send the API bearer token off-host. "
                    "Point it at a loopback address, or set "
                    "PAA_ALLOW_NON_LOOPBACK=1 to override deliberately."
                )
        return self

    @model_validator(mode="after")
    def _enforce_api_auth(self) -> Settings:
        """A non-loopback bind requires the explicit API token (P2-5).

        The plan's rule, stated as a refusal rather than a warning: with
        ``PAA_ALLOW_NON_LOOPBACK=1`` the edge is reachable off-host, and a
        generated file token the operator never read is not authentication
        for that posture — the token must be the one they set, by name,
        ``PAA_API_TOKEN``.
        """
        if self.allow_non_loopback and not self.api_token:
            raise ValueError(
                "PAA_ALLOW_NON_LOOPBACK=1 refuses to start without PAA_API_TOKEN: "
                "a non-loopback edge must authenticate requests against a token "
                "the operator set explicitly, not a generated file token they "
                "never read"
            )
        return self

    @model_validator(mode="after")
    def _propagate_home(self) -> Settings:
        """Re-root storage paths when ``home`` is overridden.

        Sub-model defaults are computed at construction from ``PAA_HOME``, so a
        caller passing ``Settings(home=...)`` directly would otherwise get
        mismatched paths. Only untouched defaults are moved.
        """
        default_root = _default_home()
        if self.home == default_root:
            return self

        s = self.storage
        for field, relative in (
            ("sqlite_path", Path("state") / "paa.db"),
            ("qdrant_path", Path("state") / "qdrant"),
            ("kuzu_path", Path("state") / "graph"),
            ("cold_lake_path", Path("cold_lake")),
            ("vault_path", Path("vault")),
            ("workspace_root", Path("workspaces")),
        ):
            if getattr(s, field) == default_root / relative:
                object.__setattr__(s, field, self.home / relative)
        return self

    def ensure_directories(self) -> None:
        """Create every directory the runtime needs. Idempotent."""
        self.home.mkdir(parents=True, exist_ok=True)
        for path in self.storage.all_paths():
            path.mkdir(parents=True, exist_ok=True)


_DOTENV_CACHE: dict[str, str] | None = None


def dotenv_value(name: str) -> str | None:
    """Value of ``name`` in the ``.env`` of the current working directory.

    Deliberately does **not** write to ``os.environ``. pydantic-settings already
    reads that file for the ``PAA_*`` fields of :class:`Settings`; this covers
    the variables that are *not* ``Settings`` fields but are still configured
    there — chiefly each provider's API key, which
    :func:`paa.models.registry.build_provider` resolves by env-var name. Without
    it a credential placed in ``.env`` is read by config and silently ignored by
    the model layer, surfacing as a 401 from the provider instead of a
    configuration error.

    Mutating the environment instead would inject every ``PAA_*`` line into
    ``os.environ`` for the whole process, including test runs, so the file is
    parsed into a cache and consulted on demand.

    Values already exported in the environment are expected to win; the
    two-hop composition lives one function up (:func:`resolved_env_or_dotenv`).
    """
    global _DOTENV_CACHE
    if _DOTENV_CACHE is None:
        path = Path.cwd() / ".env"
        parsed = dotenv_values(path) if path.is_file() else {}
        # ``dotenv_values`` types unset keys as ``None``; drop them so the cache
        # stays ``dict[str, str]`` and ``KEY=`` means the same as an absent key.
        _DOTENV_CACHE = {k: v for k, v in parsed.items() if v}
    return _DOTENV_CACHE.get(name)


def resolved_env_or_dotenv(name: str) -> str | None:
    """Value of ``name`` from the environment, else the CWD ``.env``.

    The two hops every provider credential takes, stated once: an exported
    value wins, and ``./.env`` in the current working directory answers only
    when the environment does not (:func:`dotenv_value`, which never writes
    ``os.environ``). This is the recipe the model layer used to re-implement
    per site — the registry spec, the openai family, Anthropic and Gemini —
    and a recipe in five copies is five chances to disagree on the order, the
    empty-value contract, or the file to read; the disagreement is exactly
    what issue #144 was (a lookup that skipped the second hop and surfaced as
    the provider's own unexplained 401).

    An empty exported value counts as unset — the same contract
    :func:`dotenv_value` states for ``KEY=`` — so ``FOO=`` in the environment
    falls through to the ``.env`` hop rather than answering with ``""``.
    """
    return os.environ.get(name) or dotenv_value(name)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()


def reset_settings_cache() -> None:
    """Drop the cached singleton. Tests use this after mutating the environment."""
    get_settings.cache_clear()


def reset_dotenv_cache() -> None:
    """Forget the parsed ``.env``. Tests use this after changing directory."""
    global _DOTENV_CACHE
    _DOTENV_CACHE = None


# ---------------------------------------------------------------------------
# Chat-model resolution (issue #56): one documented precedence, one truth
# ---------------------------------------------------------------------------

#: The ``.env`` key ``/model save`` persists the chat model under.
CHAT_MODEL_ENV_KEY = "PAA_CHAT__MODEL"

#: The ``.env`` key ``/theme save`` persists the chat palette under (issue
#: #61) — the same writer, the same opt-in shape as the model key.
CHAT_THEME_ENV_KEY = "PAA_CHAT__THEME"

#: Where the effective chat model came from. ``"cli-flag"`` is ``paa chat
#: --model``; ``"chat-env"`` is an explicitly configured ``PAA_CHAT__MODEL``
#: (or an explicitly constructed ``ChatSettings(model=...)``);
#: ``"models-local-provider"`` is the runtime layer's provider, adopted
#: because chat itself was left at its default; ``"default-echo"`` is the
#: offline fallback nobody configured away.
ChatModelSource = Literal[
    "cli-flag", "chat-env", "models-local-provider", "default-echo"
]


def resolve_chat_model(
    cli_model: str | None,
    chat: ChatSettings,
    models: ModelSettings,
) -> tuple[str, ChatModelSource]:
    """Resolve the effective chat model and *which* configuration chose it.

    Issue #56: chat used to read only :attr:`ChatSettings.model` while the
    ``paa init`` wizard writes ``PAA_MODELS__LOCAL_PROVIDER`` — an operator's
    provider choice silently never reached chat. The documented precedence
    (highest first):

    1. ``cli_model`` — the ``paa chat --model`` flag wins over everything.
    2. An explicitly configured ``chat.model`` — detected via
       ``model_fields_set``, so an explicit ``PAA_CHAT__MODEL=echo`` keeps
       echo rather than being mistaken for "not configured".
    3. ``models.local_provider`` when it names a known, non-echo registry
       row — chat *adopts* the provider the wizard already configured.
    4. The ``"echo"`` default.

    Pure: no I/O, no mutation. The one warning case — an adopted
    ``local_provider`` the registry does not know — falls back to echo
    loudly (a :class:`UserWarning`, never a crash): boot must survive a
    typo in the runtime layer's slot, and the doctor / ``/model`` rows tell
    the same story to humans.
    """
    if cli_model is not None:
        return cli_model, "cli-flag"
    if chat.model != "echo" or "model" in chat.model_fields_set:
        return chat.model, "chat-env"
    provider = models.local_provider
    if provider == "echo":
        return "echo", "default-echo"
    from paa.models.registry import UnknownProviderError, resolve_spec

    try:
        resolve_spec(provider)
    except UnknownProviderError:
        warnings.warn(
            f"chat fell back to the offline echo model: "
            f"PAA_MODELS__LOCAL_PROVIDER names {provider!r}, which the model "
            "registry does not know. Fix that value, or pick a chat model "
            "with `paa chat --model` / PAA_CHAT__MODEL.",
            UserWarning,
            stacklevel=2,
        )
        return "echo", "default-echo"
    return provider, "models-local-provider"


def chat_model_source_label(source: str | None) -> str:
    """Human attribution for a chat-model source, for ``/model`` and doctor.

    ``None`` (a wiring built without source tracking) renders as ``""`` —
    the surfaces omit the parenthetical rather than invent an attribution.
    """
    if source is None:
        return ""
    return {
        "cli-flag": "from --model",
        "chat-env": "from PAA_CHAT__MODEL",
        "models-local-provider": "from PAA_MODELS__LOCAL_PROVIDER",
        "default-echo": "default; configure with paa init or --model",
        "in-session": "set in-session via /model",
    }.get(source, "")


def _format_env_line(key: str, value: str) -> str:
    """One ``KEY=value`` line, quoted exactly when dotenv would misread it.

    The same rule the init wizard applies: python-dotenv starts an inline
    comment at an unquoted `` #`` and ends the value at the newline, so a
    value carrying quotes, whitespace, ``#``, or CR/LF must be quoted (and
    escaped) to survive the round trip without injecting new lines.
    """
    if any(ch in value for ch in ('"', "#", " ", "'", "\n", "\r")):
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )
        return f'{key}="{escaped}"'
    return f"{key}={value}"


def _atomic_write_text(path: Path, text: str) -> None:
    """Atomically write ``text`` to ``path`` via fsync + os.replace.

    Preserves the existing file mode when updating an operator-managed file,
    and defaults to owner-only ``0o600`` when creating a new file (``.env``
    may carry credentials alongside configuration).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.is_file() else 0o600
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            fd = -1  # ownership transferred to the file object
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if fd >= 0:
            os.close(fd)
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()


def _validate_dotenv_key(key: str) -> None:
    """Reject strings that are not plausible dotenv variable names."""
    if not key or key.strip() != key or "=" in key or "\n" in key or "\r" in key:
        raise ValueError(f"not a dotenv key: {key!r}")


def set_env_key(
    path: Path,
    key: str,
    value: str,
    *,
    comment: str | None = None,
) -> None:
    """Set ``KEY=value`` in the dotenv file at ``path`` — update or append.

    ``/model save``'s writer (issue #56). The minimal honest contract: only
    ``key`` is touched, every other line (comments included) survives
    byte-for-byte, the write is atomic (a temp file in the same directory
    + :func:`os.replace`, so a crash mid-write cannot truncate the
    operator's ``.env``), and a file that does not exist yet is created
    with a one-line provenance comment.

    :param comment: Optional provenance comment line written when appending
        or creating a new file. Defaults to the legacy ``/model save`` label.
    :raises ValueError: when ``key`` is not a plausible dotenv key.
    :raises OSError: when the file (or its directory) is not writable.
    """
    _validate_dotenv_key(key)
    raw_comment = (
        "# written by `paa chat` (/model save)" if comment is None else comment.strip()
    )
    comment_line = raw_comment if raw_comment.startswith("#") else f"# {raw_comment}"
    line = _format_env_line(key, value)
    if path.is_file():
        body = path.read_text(encoding="utf-8")
        out: list[str] = []
        replaced = False
        for existing in body.splitlines():
            stripped = existing.strip()
            if (
                not replaced
                and stripped
                and not stripped.startswith("#")
                and stripped.split("=", 1)[0].strip() == key
            ):
                out.append(line)
                replaced = True
            else:
                out.append(existing)
        if not replaced:
            out.append("")
            out.append(comment_line)
            out.append(line)
        text = "\n".join(out)
        if not text.endswith("\n"):
            text += "\n"
    else:
        text = f"{comment_line}\n{line}\n"
    _atomic_write_text(path, text)


def unset_env_key(path: Path, key: str) -> bool:
    """Remove ``KEY=...`` entries from the dotenv file at ``path`` atomically.

    Preserves all comments and unrelated keys byte-for-byte. Uses the same
    ``fsync`` + :func:`os.replace` + ``0o600`` atomic write pattern as
    :func:`set_env_key`.

    :returns: ``True`` if at least one entry for ``key`` was removed, else
        ``False``.
    :raises ValueError: when ``key`` is not a plausible dotenv key.
    :raises OSError: when the file (or its directory) is not writable.
    """
    _validate_dotenv_key(key)
    if not path.is_file():
        return False
    body = path.read_text(encoding="utf-8")
    out: list[str] = []
    removed = False
    for existing in body.splitlines():
        stripped = existing.strip()
        if (
            stripped
            and not stripped.startswith("#")
            and stripped.split("=", 1)[0].strip() == key
        ):
            removed = True
            continue
        out.append(existing)
    if not removed:
        return False
    text = "\n".join(out)
    if text and not text.endswith("\n"):
        text += "\n"
    _atomic_write_text(path, text)
    return True


from collections.abc import Mapping  # noqa: E402


def set_env_keys(
    path: Path,
    updates: Mapping[str, str | None],
    *,
    comment: str | None = None,
) -> None:
    """Apply multiple dotenv additions, updates, and removals in one atomic write.

    For each ``(key, value)`` pair in ``updates``:
    - If ``value is not None``, update the first matching ``KEY=...`` line or
      append it under ``comment``.
    - If ``value is None``, remove every matching ``KEY=...`` line.

    All keys are validated before any file I/O occurs, and the resulting file
    contents are persisted with a single :func:`_atomic_write_text` call.
    """
    if not updates:
        return
    for key in updates:
        _validate_dotenv_key(key)

    raw_comment = (
        "# written by `paa chat` (/model save)" if comment is None else comment.strip()
    )
    comment_line = raw_comment if raw_comment.startswith("#") else f"# {raw_comment}"

    if path.is_file():
        body = path.read_text(encoding="utf-8")
        out: list[str] = []
        replaced: set[str] = set()
        changed = False
        for existing in body.splitlines():
            stripped = existing.strip()
            if stripped and not stripped.startswith("#"):
                existing_key = stripped.split("=", 1)[0].strip()
                if existing_key in updates:
                    target = updates[existing_key]
                    if target is None:
                        changed = True
                        continue
                    if existing_key not in replaced:
                        new_line = _format_env_line(existing_key, target)
                        out.append(new_line)
                        replaced.add(existing_key)
                        changed = True
                        continue
                    changed = True
                    continue
            out.append(existing)

        additions = [
            _format_env_line(key, value)
            for key, value in updates.items()
            if value is not None and key not in replaced
        ]
        if additions:
            out.append("")
            out.append(comment_line)
            out.extend(additions)
            changed = True

        if not changed:
            return
        text = "\n".join(out)
        if text and not text.endswith("\n"):
            text += "\n"
    else:
        additions = [
            _format_env_line(key, value)
            for key, value in updates.items()
            if value is not None
        ]
        if not additions:
            return
        text = "\n".join([comment_line, *additions]) + "\n"

    _atomic_write_text(path, text)


# ---------------------------------------------------------------------------
# The policy-profile vocabulary, imported at the BOTTOM of this module —
# deliberately not at the top. Importing anything under ``paa.ledger`` from
# the top of ``paa.config`` would close an import cycle: ``paa/ledger/
# __init__.py`` eagerly imports ``ledger.store``, which imports
# ``paa.storage.relational``, whose package ``__init__`` imports THIS module
# — and at that moment ``Settings`` does not exist yet. The house layering
# (ledger/mandate.py already imports config) is: ledger modules may import
# config; config imports the ledger only after every class above is defined.
# At this point a config-first import is past ``Settings``' definition, so
# the cycle's re-entry finds a complete-enough module; a ledger-first import
# finds ``paa.ledger`` already in sys.modules and skips the re-init. Pydantic
# resolves the ``PolicySettings.profile`` annotation (declared under
# TYPE_CHECKING above) from these module globals at the rebuild below.
# ---------------------------------------------------------------------------
from paa.ledger.profiles import PROFILE_SPECS, PolicyProfile  # noqa: E402

PolicySettings.model_rebuild()

globals()["PolicyProfile"] = PolicyProfile  # re-exported for type resolution

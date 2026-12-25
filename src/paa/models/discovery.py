"""Controlled provider discovery over the static registry (interop spec §8.1).

The static :data:`paa.models.registry.KNOWN_PROVIDERS` table stays the trusted
built-in baseline; this module is the *additive* discovery layer on top of it.
Discovery never replaces the table and never imports provider code it found on
disk (§8.1 closing prohibitions: no filesystem crawling for Python modules, no
execution of discovered code). It reads descriptor *metadata* first, attaches a
state to every discovered entry, and leaves activation of anything but the
built-in rows refused behind a named code.

**Where the built-in facts come from — the provenance mapping rule.** Every
:class:`~paa.models.provider_descriptor.FACT_KEYS` fact on a built-in descriptor
is derived from what the provider adapters demonstrably implement *today*, and
every one of them is ``statically-verified`` — provable by reading this
codebase — rather than ``declared`` (a claim this code cannot check):

* ``streaming`` — true for the adapters whose ``stream()`` parses an
  incremental wire format (openai-compatible SSE, ollama NDJSON); false for
  the rest, whose ``stream`` is the base default (one chunk after the full
  completion) and whose request bodies pin ``"stream": False``. The
  base-yield-one-chunk default keeps ``stream`` callable on every adapter —
  the fact says whether the chunks *arrive* incrementally, not whether the
  method answers.
* ``structured_output`` — true. Every adapter translates
  ``request.json_schema`` (openai ``response_format``, ollama ``format``,
  gemini ``responseSchema``, anthropic ``tools``/``tool_choice``, echo
  ``minimal_instance_for_schema``) and the base class validates-and-retries.
* ``tool_calling`` — false. No adapter accepts caller-supplied tool
  definitions; ``CompletionResponse`` carries ``tool_calls`` as typed
  data (Wave 6 §9.3: provider-requested invocations, never flattened;
  the
  anthropic ``tools`` attach is the *internal* structured-output mechanism,
  not an exposed surface).
* ``parallel_tool_calls`` — false. No request surface for it exists anywhere
  in the layer.
* ``usage_reported`` — true. Every adapter parses its provider's usage block.
* ``usage_prompt_trustworthy`` / ``usage_completion_trustworthy`` — true,
  except ``echo``: reported counts pass through verbatim, never estimated;
  echo fabricates chars/4 estimates and says so.
* ``usage_cost_trustworthy`` — false. No adapter surfaces a cost anywhere;
  the recorder estimates spend from tokens and that estimation is off by
  default.
* ``leaves_machine`` — ``not is_local``. A local row ships a loopback
  ``default_base_url``: the code path that answers "did this leave the
  machine?".

"Trustworthy" above means *surfaced faithfully as reported, never estimated or
dropped* — the runtime cannot vouch for the remote server's honesty, and does
not pretend to. What the table merely claims (context windows, rate limits,
pricing, extra modalities) is deliberately **absent** here: §8.2 forbids
advertising what cannot be proven, so ``context_window_tokens``,
``max_output_tokens``, ``rate_limit_facts`` and ``pricing`` stay unset.

**External sources.** Operator-file and package descriptors are parsed by the
frozen :meth:`ProviderDescriptor.parse` contract. A package file's own
``source`` claim is *overwritten* with ``package:<id>@<sha256(file bytes)>`` —
discovery assigns provenance from where the bytes were found, never from the
file's self-description (§8.1: a package's self-description is not proof). A
descriptor from a non-builtin source that claims ``statically-verified`` or
``live-probed`` facts, claims modalities beyond text, or contradicts its own
locality is marked :attr:`DiscoveryState.UNTRUSTED_SOURCE` with a bounded
diagnostic — listed, never trusted, never activated.

**v1 deferrals (honest):** live availability probing (determinism forbids
network I/O inside :meth:`ProviderDiscovery.discover`; callers inject probe
results instead), and real activation of package provider code (operator +
installer territory — the allowlist/policy seam exists here; the installer
gates live in :mod:`paa.marketplace.installer`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from functools import cache, lru_cache
from pathlib import Path
from typing import Any, Final

import httpx

from paa import __version__
from paa.config import ModelSettings
from paa.models.base import ModelProvider, redact
from paa.models.provider_descriptor import (
    TRUSTED_PROVENANCES,
    DescriptorProvenance,
    ProviderDescriptor,
)
from paa.models.registry import KNOWN_PROVIDERS, ProviderSpec, build_provider

__all__ = [
    "SUPPORTED_API_VERSIONS",
    "ActivationRefusal",
    "DiscoveryEntry",
    "DiscoveryReport",
    "DiscoveryState",
    "ProviderActivationError",
    "ProviderDiscovery",
    "baseline_descriptors",
    "builtin_descriptor",
    "descriptor_digest",
]

#: The wire protocols the adapters actually speak today, keyed by registry
#: ``kind``. A non-builtin descriptor claiming any other ``api_version`` is
#: :attr:`DiscoveryState.INCOMPATIBLE_VERSION` — not an error, a fact about
#: what this runtime could wire it to (which is: nothing, today).
_API_VERSION_BY_KIND: Final[dict[str, str]] = {
    "openai": "chat-completions.v1",
    "ollama": "ollama.v1",
    "anthropic": "anthropic.2023-06-01",
    "gemini": "gemini.v1beta",
    "echo": "echo.v1",
}

#: The protocol vocabulary non-builtin descriptors are checked against.
SUPPORTED_API_VERSIONS: Final[frozenset[str]] = frozenset(
    _API_VERSION_BY_KIND.values()
)

#: The date the built-in mapping below was last re-read against the adapters —
#: a real verification event (this commit), not a decoration.
_LAST_VERIFIED: Final = "2026-12-20"

#: Upper bound for one diagnostic string (§8.1 "a *bounded* diagnostic").
_DIAGNOSTIC_LIMIT: Final = 240

#: The modalities every adapter in this layer demonstrably serves. An external
#: descriptor claiming more is unverified self-description.
_SERVED_MODALITIES: Final[frozenset[str]] = frozenset({"text"})


def _bound(text: str, limit: int = _DIAGNOSTIC_LIMIT) -> str:
    """Clip a diagnostic to its bounded form. Diagnostics are data, not prose."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def descriptor_digest(descriptor: ProviderDescriptor) -> str:
    """``sha256`` over the descriptor's canonical form — the cache key unit.

    Discovery caches on this digest and nothing else: an operator-file edit or
    a package-dir change produces different bytes, a different digest, and a
    fresh parse without any timestamp bookkeeping (§8.1 "deterministic and
    cacheable").
    """
    return hashlib.sha256(descriptor.canonical()).hexdigest()


# ---------------------------------------------------------------------------
# The built-in baseline: the static table rendered as descriptors
# ---------------------------------------------------------------------------


def _capability_profile(spec: ProviderSpec) -> dict[str, bool]:
    """The nine §8.2 facts for one registry row, per the module table."""
    return {
        # Exactly the adapters that override ModelProvider.stream with an
        # incremental wire parse (see the module table): the openai-compatible
        # family reads SSE ``data:`` frames; the ollama adapter reads NDJSON.
        # Adding a streaming adapter means adding its kind here AND the
        # adapter's own stream() override — the fact is only provable when
        # both exist.
        "streaming": spec.kind in ("openai", "ollama"),
        "structured_output": True,
        "tool_calling": False,
        "parallel_tool_calls": False,
        "usage_reported": True,
        "usage_prompt_trustworthy": spec.kind != "echo",
        "usage_completion_trustworthy": spec.kind != "echo",
        "usage_cost_trustworthy": False,
        "leaves_machine": not spec.is_local,
    }


@cache
def _descriptor_for_spec(spec: ProviderSpec) -> ProviderDescriptor:
    """Render one registry row as a frozen descriptor.

    Built deliberately rather than through :meth:`ProviderDescriptor.parse`:
    the descriptor id grammar (§8.2) is narrower than the platform-native
    model spellings the table honestly carries (``qwen2.5:3b-instruct`` has a
    colon, ``openai/gpt-4o-mini`` a slash, ``meta-llama/Llama-3.3-70B`` upper
    case), and the identity test — "same default model as the row" — outranks
    grammar conformance for the *baseline*. External descriptors go through
    ``parse``; the table is the thing parse's grammar was written to describe,
    not to constrain.
    """
    provenance: dict[str, DescriptorProvenance] = {
        key: DescriptorProvenance.STATICALLY_VERIFIED
        for key in _capability_profile(spec)
    }
    return ProviderDescriptor(
        provider_id=spec.name,
        display_name=spec.name,
        implementation_version=__version__,
        api_version=_API_VERSION_BY_KIND[spec.kind],
        model_ids=(spec.default_model,),
        default_model=spec.default_model,
        locality="local" if spec.is_local else "hosted",
        input_modalities=frozenset(_SERVED_MODALITIES),
        output_modalities=frozenset(_SERVED_MODALITIES),
        capability_values=_capability_profile(spec),
        capability_provenance=provenance,
        source="builtin",
        # §8.2: credential requirements as secret NAMES, never values — the
        # row's ``api_key_env`` tuple is exactly that, and nothing here reads
        # the environment (§8.4).
        credential_secret_names=tuple(spec.api_key_env),
        last_verified=_LAST_VERIFIED,
    )


def builtin_descriptor(name: str) -> ProviderDescriptor | None:
    """The §8.2 descriptor for a built-in row, or ``None`` for an unknown name.

    Resolves aliases the way :func:`paa.models.registry.resolve_spec` does —
    ``descriptor_for("grok")`` and ``descriptor_for("xai")`` are the same
    descriptor, because they are the same row.
    """
    spec = KNOWN_PROVIDERS.get(name.strip().lower())
    return None if spec is None else _descriptor_for_spec(spec)


@lru_cache(maxsize=1)
def baseline_descriptors() -> tuple[ProviderDescriptor, ...]:
    """Every built-in descriptor, sorted by ``provider_id``. The trusted set."""
    canonical: dict[str, ProviderSpec] = {}
    for spec in KNOWN_PROVIDERS.values():
        canonical.setdefault(spec.name, spec)
    return tuple(_descriptor_for_spec(canonical[name]) for name in sorted(canonical))


# ---------------------------------------------------------------------------
# States, refusal codes and the report
# ---------------------------------------------------------------------------


class DiscoveryState(str, Enum):
    """The state machine every discovered entry lands in (§8.1 diagnostics)."""

    ENABLED = "enabled"
    DISABLED_BY_ALLOWLIST = "disabled-by-allowlist"
    UNTRUSTED_SOURCE = "untrusted-source"
    INCOMPATIBLE_VERSION = "incompatible-version"
    UNAVAILABLE = "unavailable"


class ActivationRefusal(str, Enum):
    """Named refusal codes :meth:`ProviderDiscovery.activate` fails with."""

    PROVIDER_UNKNOWN = "PROVIDER_UNKNOWN"
    PROVIDER_DISABLED_BY_ALLOWLIST = "PROVIDER_DISABLED_BY_ALLOWLIST"
    PROVIDER_UNTRUSTED_SOURCE = "PROVIDER_UNTRUSTED_SOURCE"
    PROVIDER_INCOMPATIBLE_VERSION = "PROVIDER_INCOMPATIBLE_VERSION"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_ACTIVATION_UNAPPROVED = "PROVIDER_ACTIVATION_UNAPPROVED"


class ProviderActivationError(ValueError):
    """Activation refused, with the named code and the provider it refused."""

    def __init__(self, code: ActivationRefusal, provider_id: str, detail: str) -> None:
        super().__init__(f"{code.value}: {provider_id}: {detail}")
        self.code = code
        self.provider_id = provider_id
        self.detail = detail


@dataclass(frozen=True, slots=True)
class DiscoveryEntry:
    """One discovered provider: its descriptor, state and bounded diagnostic."""

    provider_id: str
    descriptor: ProviderDescriptor
    state: DiscoveryState
    diagnostic: str = ""
    digest: str = ""


@dataclass(frozen=True, slots=True)
class DiscoveryReport:
    """A deterministic discovery snapshot: sorted entries plus diagnostics.

    ``cache_key`` is ``sha256`` over every entry's ``<descriptor digest>:<state>``
    token, sorted — a pure function of the discovered bytes and the policy
    inputs. Two calls that return the same key returned the same world, which
    is what makes discovery cacheable and what a determinism test pins.
    """

    entries: tuple[DiscoveryEntry, ...]
    diagnostics: tuple[str, ...]
    cache_key: str

    def entry(self, provider_id: str) -> DiscoveryEntry | None:
        """The entry for ``provider_id``, or ``None``. Built-ins win collisions."""
        for candidate in self.entries:
            if candidate.provider_id == provider_id:
                return candidate
        return None

    def enabled(self) -> tuple[DiscoveryEntry, ...]:
        """The enabled entries, in the report's (sorted) order."""
        return tuple(e for e in self.entries if e.state is DiscoveryState.ENABLED)

    def enabled_ids(self) -> tuple[str, ...]:
        """The enabled provider ids, sorted."""
        return tuple(e.provider_id for e in self.enabled())


# ---------------------------------------------------------------------------
# The discovery engine
# ---------------------------------------------------------------------------

_STATE_REFUSALS: Final[dict[DiscoveryState, ActivationRefusal]] = {
    DiscoveryState.DISABLED_BY_ALLOWLIST: ActivationRefusal.PROVIDER_DISABLED_BY_ALLOWLIST,
    DiscoveryState.UNTRUSTED_SOURCE: ActivationRefusal.PROVIDER_UNTRUSTED_SOURCE,
    DiscoveryState.INCOMPATIBLE_VERSION: ActivationRefusal.PROVIDER_INCOMPATIBLE_VERSION,
    DiscoveryState.UNAVAILABLE: ActivationRefusal.PROVIDER_UNAVAILABLE,
}

#: Bounded parse cache: file digest → parsed descriptor. A digest never maps to
#: two descriptors, so the cache cannot lie; the cap keeps an operator editing
#: files all day from growing it without bound.
_PARSE_CACHE: Final[dict[str, ProviderDescriptor]] = {}
_PARSE_CACHE_CAP: Final = 512


@dataclass(frozen=True, slots=True)
class _Snapshot:
    """The digest-addressed world one discovery run is built from.

    Everything is bytes or tuples of bytes so the whole snapshot is hashable
    and comparable — this *is* the cache key's material.
    """

    allowlist: tuple[str, ...]
    availability: tuple[tuple[str, bool], ...]
    operator_path: str
    operator_bytes: bytes | None
    operator_found: bool
    packages: tuple[
        tuple[str, bool, tuple[tuple[str, bytes | None], ...], tuple[str, ...]], ...
    ]


class ProviderDiscovery:
    """Controlled discovery over the static table (§8.1), as a pure function.

    Constructing one performs no I/O. :meth:`discover` reads only the operator
    file and the package-dir ``*.descriptor.json`` files the settings name —
    never the environment (§8.4: secret *names* travel through descriptors;
    values are read by the registry's pre-existing construction path at
    activation, which is :func:`paa.models.registry.build_provider`'s
    behaviour, not this module's). Results are deterministic: sorted entries,
    digest-keyed caching, no clock, no network.
    """

    def __init__(
        self,
        settings: ModelSettings | None = None,
        *,
        availability: Mapping[str, bool] | None = None,
    ) -> None:
        """Point discovery at the model settings and any caller-known probes.

        ``availability`` maps provider ids to caller-supplied health facts (the
        W5b seam): a ``False`` entry lands its provider in
        :attr:`DiscoveryState.UNAVAILABLE`. v1 discovery performs no live
        probing of its own — that is the documented deferral, and injecting the
        results keeps :meth:`discover` a pure function of its inputs.
        """
        self._settings = settings if settings is not None else ModelSettings()
        self._availability: dict[str, bool] = {
            key: bool(value) for key, value in (availability or {}).items()
        }
        self._cached_snapshot: _Snapshot | None = None
        self._cached_report: DiscoveryReport | None = None

    # -- public seam ---------------------------------------------------------

    def discover(self) -> DiscoveryReport:
        """Discover everything, with a state per entry and bounded diagnostics.

        The report is cached against a digest snapshot of its inputs; an
        operator-file edit or a package-dir change changes the bytes, the
        digest, and the next call rebuilds from scratch.
        """
        snapshot = self._read_snapshot()
        if self._cached_report is not None and snapshot == self._cached_snapshot:
            return self._cached_report
        report = self._build(snapshot)
        self._cached_snapshot = snapshot
        self._cached_report = report
        return report

    def entry(self, provider_id: str) -> DiscoveryEntry | None:
        """One discovered entry by id, or ``None``."""
        return self.discover().entry(provider_id)

    def enabled_ids(self) -> tuple[str, ...]:
        """The enabled provider ids of the current discovery state, sorted."""
        return self.discover().enabled_ids()

    def activatable(self, provider_id: str) -> bool:
        """Whether :meth:`activate` would succeed for ``provider_id``.

        Enabled *and* built-in: activation runs the registry's existing
        construction path, which exists only for table rows.
        """
        found = self.entry(provider_id)
        return (
            found is not None
            and found.state is DiscoveryState.ENABLED
            and found.descriptor.source == "builtin"
        )

    def activate(
        self,
        provider_id: str,
        *,
        model: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> ModelProvider:
        """Construct the provider, or refuse with a named code.

        Built-ins take the exact pre-existing path
        (:func:`paa.models.registry.build_provider` → adapter) — discovery
        adds policy around construction, never a second constructor. Anything
        else raises :class:`ProviderActivationError`: non-builtin sources with
        ``PROVIDER_ACTIVATION_UNAPPROVED`` (a metadata-only descriptor has no
        local implementation behind it; running package code is the installer's
        gated territory — the §8.1 seam exists here, the code execution
        deliberately does not, in v1), and every non-enabled state with its own
        code.

        :raises ProviderActivationError: with :class:`ActivationRefusal` ``.code``.
        """
        found = self.entry(provider_id)
        if found is None:
            raise ProviderActivationError(
                ActivationRefusal.PROVIDER_UNKNOWN,
                provider_id,
                "no descriptor with this id was discovered",
            )
        if found.state is not DiscoveryState.ENABLED:
            refusal = _STATE_REFUSALS[found.state]
            raise ProviderActivationError(
                refusal, provider_id, found.diagnostic or found.state.value
            )
        if found.descriptor.source != "builtin":
            raise ProviderActivationError(
                ActivationRefusal.PROVIDER_ACTIVATION_UNAPPROVED,
                provider_id,
                "v1 activates built-in registry rows only; package provider "
                "code is installer-gated territory (docs/plans §8.1) and "
                "operator-file descriptors carry no local implementation",
            )
        return build_provider(
            found.descriptor.provider_id,
            model=model,
            settings=self._settings,
            client=client,
        )

    # -- snapshot ------------------------------------------------------------

    def _read_snapshot(self) -> _Snapshot:
        """Digest the world: allowlist, availability, operator file, packages.

        Every external read is individually guarded — a missing file or an
        unreadable directory becomes ``None`` bytes plus a diagnostic at build
        time, never an exception out of :meth:`discover`.
        """
        allowlist = tuple(
            sorted({name.strip().lower() for name in self._settings.enabled_providers})
        )
        availability = tuple(sorted(self._availability.items()))

        operator_path = self._settings.provider_descriptors_file.strip()
        operator_bytes: bytes | None = None
        operator_found = False
        if operator_path:
            try:
                operator_bytes = Path(operator_path).read_bytes()
                operator_found = True
            except OSError:
                operator_bytes = None

        packages: list[
            tuple[str, bool, tuple[tuple[str, bytes | None], ...], tuple[str, ...]]
        ] = []
        for raw_dir in self._settings.provider_discovery_package_dirs:
            dir_path = Path(raw_dir)
            files: list[tuple[str, bytes | None]] = []
            escaped: list[str] = []
            found = dir_path.is_dir()
            if found:
                # Containment: the glob may follow symlinks out of the
                # configured directory, and a descriptor that points at
                # ``/etc/…`` or any other outside file would have its bytes
                # parsed as provider metadata. Resolve both sides to their
                # real paths and refuse anything that escapes: the file is
                # skipped unread (its bytes are never parsed), with a
                # diagnostic naming the escaping entry.
                real_dir = dir_path.resolve()
                for path in sorted(dir_path.glob("*.descriptor.json")):
                    if not path.resolve().is_relative_to(real_dir):
                        escaped.append(path.name)
                        continue
                    try:
                        files.append((path.name, path.read_bytes()))
                    except OSError:
                        files.append((path.name, None))
            packages.append((str(dir_path), found, tuple(files), tuple(escaped)))

        return _Snapshot(
            allowlist=allowlist,
            availability=availability,
            operator_path=operator_path,
            operator_bytes=operator_bytes,
            operator_found=operator_found,
            packages=tuple(packages),
        )

    # -- build ---------------------------------------------------------------

    def _build(self, snapshot: _Snapshot) -> DiscoveryReport:
        """Pure snapshot → report. No I/O past this point."""
        entries: list[DiscoveryEntry] = []
        diagnostics: list[str] = []

        allowlist: frozenset[str] | None = (
            frozenset(snapshot.allowlist) if snapshot.allowlist else None
        )

        for descriptor in baseline_descriptors():
            entries.append(self._entry_for(descriptor, allowlist))

        if snapshot.operator_path:
            self._load_operator_file(snapshot, entries, diagnostics)

        seen = {e.provider_id for e in entries}
        for dir_path, dir_found, files, escaped in snapshot.packages:
            if not dir_found:
                diagnostics.append(
                    _bound(f"package discovery dir {dir_path!r} does not exist")
                )
                continue
            for name in escaped:
                diagnostics.append(
                    _bound(
                        f"package descriptor {dir_path}/{name} resolves outside "
                        "the configured directory (symlink); skipped unread"
                    )
                )
            for name, data in files:
                if data is None:
                    diagnostics.append(
                        _bound(f"package descriptor {dir_path}/{name} could not be read")
                    )
                    continue
                parsed, problem = _parse_descriptor(
                    data, origin=f"{dir_path}/{name}"
                )
                if parsed is None:
                    diagnostics.append(_bound(problem or "unparseable descriptor"))
                    continue
                if parsed.provider_id in seen:
                    diagnostics.append(
                        _bound(
                            f"package descriptor {name}: provider_id "
                            f"{redact(parsed.provider_id)!r} is already "
                            "discovered; the earlier source wins"
                        )
                    )
                    continue
                seen.add(parsed.provider_id)
                entries.append(self._entry_for(parsed, allowlist))

        entries.sort(key=lambda e: e.provider_id)
        # An allowlist entry that matched nothing is a silent misconfiguration
        # otherwise: with a non-empty allowlist every unlisted built-in is
        # disabled, so a typo quietly turns providers off. Name the unmatched
        # entries so the typo is visible in the report (bounded, one line).
        if allowlist is not None:
            matched = {e.provider_id for e in entries}
            for entry_name in sorted(allowlist - matched):
                diagnostics.append(
                    _bound(
                        f"enabled_providers entry {entry_name!r} matched no "
                        "discovered descriptor; it enables nothing, and the "
                        "non-empty allowlist keeps every unlisted provider "
                        "disabled"
                    )
                )
        tokens = sorted(f"{e.digest}:{e.state.value}" for e in entries)
        cache_key = hashlib.sha256("\n".join(tokens).encode("utf-8")).hexdigest()
        return DiscoveryReport(
            entries=tuple(entries),
            diagnostics=tuple(diagnostics),
            cache_key=cache_key,
        )

    def _entry_for(
        self, descriptor: ProviderDescriptor, allowlist: frozenset[str] | None
    ) -> DiscoveryEntry:
        """Attach the §8.1 state machine to one descriptor. Pure."""
        state, diagnostic = self._state_for(descriptor, allowlist)
        return DiscoveryEntry(
            provider_id=descriptor.provider_id,
            descriptor=descriptor,
            state=state,
            diagnostic=diagnostic,
            digest=descriptor_digest(descriptor),
        )

    def _state_for(
        self, descriptor: ProviderDescriptor, allowlist: frozenset[str] | None
    ) -> tuple[DiscoveryState, str]:
        """Derive one entry's state. Trust gates run before operational ones."""
        violations = _honesty_violations(descriptor)
        if violations:
            return DiscoveryState.UNTRUSTED_SOURCE, _bound("; ".join(violations))
        if (
            descriptor.source != "builtin"
            and descriptor.api_version not in SUPPORTED_API_VERSIONS
        ):
            return DiscoveryState.INCOMPATIBLE_VERSION, _bound(
                f"api_version {redact(descriptor.api_version)!r} is not a "
                f"protocol the adapters speak: {sorted(SUPPORTED_API_VERSIONS)}"
            )
        if allowlist is None:
            # The default policy (settings leave the allowlist unset): built-ins
            # only, exactly as the spec's baseline promises.
            if descriptor.source != "builtin":
                return DiscoveryState.DISABLED_BY_ALLOWLIST, _bound(
                    "the default policy enables built-ins only; add this id to "
                    "models.enabled_providers to enable it"
                )
        elif descriptor.provider_id not in allowlist:
            return DiscoveryState.DISABLED_BY_ALLOWLIST, _bound(
                "not in the enabled-provider allowlist"
            )
        if self._availability.get(descriptor.provider_id) is False:
            return DiscoveryState.UNAVAILABLE, _bound(
                "unavailable per caller-supplied availability facts "
                "(v1 discovery performs no live probe)"
            )
        return DiscoveryState.ENABLED, ""

    def _load_operator_file(
        self,
        snapshot: _Snapshot,
        entries: list[DiscoveryEntry],
        diagnostics: list[str],
    ) -> None:
        """Parse the operator descriptor file; isolate every broken entry.

        Accepted shapes: one descriptor object, a JSON list of them, or
        ``{"descriptors": [...]}``. Each entry parses independently — one
        malformed entry is skipped with a diagnostic and never breaks the rest
        or startup (§8.1).
        """
        if snapshot.operator_bytes is None:
            diagnostics.append(
                _bound(
                    f"operator descriptor file {snapshot.operator_path!r} could "
                    "not be read"
                )
            )
            return
        origin = f"operator-file {snapshot.operator_path}"
        try:
            document = json.loads(snapshot.operator_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            diagnostics.append(_bound(f"{origin}: not valid JSON: {redact(str(exc))}"))
            return
        allowlist = self._allowlist_of(snapshot)
        if isinstance(document, dict) and isinstance(document.get("descriptors"), list):
            items: list[Any] = document["descriptors"]
        elif isinstance(document, list):
            items = document
        elif isinstance(document, dict):
            parsed, problem = _parse_raw(document, origin=origin)
            if parsed is None:
                diagnostics.append(_bound(problem or "unparseable descriptor"))
                return
            if parsed.provider_id in {e.provider_id for e in entries}:
                diagnostics.append(
                    _bound(
                        f"{origin}: provider_id "
                        f"{redact(parsed.provider_id)!r} is already "
                        "discovered; the static table or the earlier source wins"
                    )
                )
                return
            entries.append(self._entry_for(parsed, allowlist))
            return
        else:
            diagnostics.append(
                _bound(
                    f"{origin}: expected a descriptor, a list of them, or "
                    '{"descriptors": [...]}'
                )
            )
            return
        seen = {e.provider_id for e in entries}
        for index, item in enumerate(items):
            label = f"{origin}[{index}]"
            if not isinstance(item, dict):
                diagnostics.append(_bound(f"{label}: entry is not a JSON object"))
                continue
            parsed, problem = _parse_raw(item, origin=label)
            if parsed is None:
                diagnostics.append(_bound(problem or "unparseable entry"))
                continue
            if parsed.provider_id in seen:
                diagnostics.append(
                    _bound(
                        f"{label}: provider_id "
                        f"{redact(parsed.provider_id)!r} is already "
                        "discovered; the earlier source wins"
                    )
                )
                continue
            seen.add(parsed.provider_id)
            entries.append(self._entry_for(parsed, allowlist))

    def _allowlist_of(self, snapshot: _Snapshot) -> frozenset[str] | None:
        return frozenset(snapshot.allowlist) if snapshot.allowlist else None


# ---------------------------------------------------------------------------
# Honesty rules and external-descriptor parsing
# ---------------------------------------------------------------------------


def _honesty_violations(descriptor: ProviderDescriptor) -> list[str]:
    """Claims this runtime cannot prove, or that contradict themselves (§8.1/§8.2).

    A descriptor must not advertise stronger capabilities than its source can
    prove, must not claim a privacy class its own facts contradict, and must
    not claim modalities nothing in this layer can serve. Only the violations
    are listed here; the caller turns them into the
    :attr:`DiscoveryState.UNTRUSTED_SOURCE` state with a bounded diagnostic.

    The provenance scan covers **every** fact surface a descriptor carries:
    the provider-level ``capability_provenance`` *and* the per-model
    ``model_overrides``. An override claiming ``statically-verified`` from an
    external source is the same self-description the provider-level table
    cannot make — trusted_supports() would honour it, so the honesty gate must
    refuse it before routing ever reads it. Built-in descriptors are exempt:
    their overrides (if any) are derived from reading this codebase, which is
    the very proof ``statically-verified`` names.
    """
    violations: list[str] = []
    leaves = descriptor.capability_values.get("leaves_machine")
    if descriptor.locality == "local" and leaves is True:
        violations.append(
            "locality 'local' contradicts a true leaves_machine fact "
            "(a local provider's requests cannot leave the machine)"
        )
    if descriptor.locality != "local" and leaves is False:
        violations.append(
            f"locality {descriptor.locality!r} contradicts a false "
            "leaves_machine fact (a hosted provider's requests do)"
        )
    if descriptor.source != "builtin":
        claiming = sorted(
            {
                item.value
                for item in descriptor.capability_provenance.values()
                if item in TRUSTED_PROVENANCES
            }
            | {
                override.provenance.value
                for override in descriptor.model_overrides
                if override.provenance in TRUSTED_PROVENANCES
            }
        )
        if claiming:
            violations.append(
                f"claims {claiming} facts from source {descriptor.source!r}; "
                "self-description is not proof (§8.1)"
            )
        unverified = sorted(
            (descriptor.input_modalities | descriptor.output_modalities)
            - _SERVED_MODALITIES
        )
        if unverified:
            violations.append(
                f"claims modalities {unverified} that no adapter in this "
                "runtime can serve"
            )
    return violations


def _parse_descriptor(
    data: bytes, *, origin: str
) -> tuple[ProviderDescriptor | None, str | None]:
    """Parse one package descriptor file's bytes, digest-first, cache-by-digest.

    Returns ``(descriptor, None)`` or ``(None, diagnostic)``. The file's own
    ``source`` claim is overwritten with ``package:<id>@<sha256(bytes)>`` —
    provenance is assigned by the runtime from where the bytes were found,
    never trusted from inside them (§8.1).
    """
    digest = hashlib.sha256(data).hexdigest()
    cached = _PARSE_CACHE.get(digest)
    if cached is not None:
        return cached, None
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        # Positional JSON/decode errors carry line/column, not payload bytes;
        # still scrubbed for uniformity with the parse-error diagnostic, so
        # no exception text reaches a diagnostic unexamined.
        return None, f"{origin}: not valid JSON: {redact(str(exc))}"
    if not isinstance(raw, dict):
        return None, f"{origin}: expected a JSON object"
    return _parse_raw(raw, origin=origin, digest=digest, derive_package_source=True)


def _parse_raw(
    raw: dict[str, Any],
    *,
    origin: str,
    digest: str | None = None,
    derive_package_source: bool = False,
) -> tuple[ProviderDescriptor | None, str | None]:
    """Parse one raw descriptor mapping under the source rules.

    Source rules: a package file's ``source`` is overwritten with the derived
    ``package:<id>@<digest>``; an operator-file entry must declare exactly
    ``operator-file`` — a ``builtin`` claim is refused (the static table is the
    baseline and cannot be forged into it) and so is a ``package:...`` claim
    (this file's bytes are not that package's bytes, so the digest could not be
    verified).
    """
    if derive_package_source:
        name = raw.get("provider_id")
        if not isinstance(name, str) or not name:
            return None, f"{origin}: provider_id missing; cannot derive a source"
        if digest is None:  # pragma: no cover - internal call convention
            return None, f"{origin}: no digest for a package source"
        raw = dict(raw)
        raw["source"] = f"package:{name}@{digest}"
    else:
        declared = raw.get("source")
        if declared != "operator-file":
            # The raw ``declared`` value is NEVER interpolated: this branch
            # runs before ``ProviderDescriptor.parse`` has had its say, so
            # the payload's bytes have not been leak-scanned yet and a
            # source field carrying "Bearer sk-…" would echo straight into
            # the bounded diagnostic. The expected shapes are named, and the
            # payload is identified by digest only (§8.5 bullet 7: no
            # secret value in diagnostics, which are log-shaped surfaces).
            fingerprint = hashlib.sha256(
                str(declared).encode("utf-8", errors="replace")
            ).hexdigest()[:16]
            return None, (
                f"{origin}: source must be 'operator-file' (unexpected "
                f"source value, sha256[:16]={fingerprint}); 'builtin' is "
                "the static table's alone and a package source cannot be "
                "verified from these bytes"
            )
    try:
        descriptor = ProviderDescriptor.parse(raw)
    except ValueError as exc:
        # The exception text is scrubbed, never trusted: parse errors quote
        # the payload's own field names (``unknown field(s) ['<raw key>']``,
        # ``unknown fact '<raw key>'``), and this diagnostic is a log-shaped
        # surface — §8.5 bullet 7's rule applies to it exactly as to an
        # exception string. ``redact`` is the one shared scrubber for the
        # credential shapes; a key-named field a leak scan has not yet seen
        # (this parse refused, so the scan never ran) stops here.
        return None, f"{origin}: {redact(str(exc))}"
    if digest is not None and len(_PARSE_CACHE) >= _PARSE_CACHE_CAP:
        _PARSE_CACHE.clear()
    if digest is not None:
        _PARSE_CACHE[digest] = descriptor
    return descriptor, None

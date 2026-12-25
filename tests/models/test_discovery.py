"""Controlled discovery over the static table: honest metadata, gated activation.

The §8.1 properties this file pins, in the spec's own words:

* built-in names resolve **identically** through the descriptor seam —
  ``registry.descriptor_for`` is a read-only view of the same rows, never a
  second registry;
* a disabled third party's metadata is listed **without importing or
  executing its code** (a package dir whose ``.py`` would explode on import
  stays untouched);
* untrusted, incompatible, disabled and unavailable providers **cannot
  activate** — every refusal carries a named code;
* a provider cannot claim unverified privacy/usage/modality —
  self-described ``statically-verified`` facts and locality contradictions
  land in the ``untrusted-source`` state with a bounded diagnostic;
* a malformed operator entry is **isolated**: diagnostic plus skip, never an
  exception out of ``discover()``;
* discovery is **deterministic and cacheable** — two calls, identical digests,
  and a file edit invalidates through its ``sha256``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from paa.config import ModelSettings, Settings
from paa.models.discovery import (
    SUPPORTED_API_VERSIONS,
    ActivationRefusal,
    DiscoveryState,
    ProviderActivationError,
    ProviderDiscovery,
    baseline_descriptors,
    descriptor_digest,
)
from paa.models.echo_provider import EchoProvider
from paa.models.provider_descriptor import (
    TRUSTED_PROVENANCES,
    CapabilityOverride,
    DescriptorProvenance,
    ProviderDescriptor,
)
from paa.models.registry import KNOWN_PROVIDERS, descriptor_for, resolve_spec

_POISON_MODULE = """
raise RuntimeError("third-party provider code was imported by discovery")
"""


def _operator_raw(provider_id: str = "thirdpart", **overrides: Any) -> dict[str, Any]:
    """A valid operator-file descriptor: honest declared facts, hosted, text."""
    payload: dict[str, Any] = {
        "provider_id": provider_id,
        "display_name": "Third Party",
        "implementation_version": "0.1.0",
        "api_version": "chat-completions.v1",
        "model_ids": ["tp-mini"],
        "default_model": "tp-mini",
        "locality": "hosted",
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "capability_values": {"streaming": True, "usage_reported": True},
        "capability_provenance": {
            "streaming": "declared",
            "usage_reported": "declared",
        },
        "source": "operator-file",
    }
    payload.update(overrides)
    return payload


def _discovery(tmp_path: Path, **settings: Any) -> ProviderDiscovery:
    """A discovery engine pointed at explicit model settings."""
    return ProviderDiscovery(ModelSettings(**settings))


# ---------------------------------------------------------------------------
# The baseline: built-in names resolve identically
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(KNOWN_PROVIDERS))
def test_descriptor_for_resolves_every_known_provider(name: str) -> None:
    """Every KNOWN_PROVIDERS key (aliases included) yields its own row's sheet."""
    descriptor = descriptor_for(name)

    assert descriptor is not None
    spec = resolve_spec(name)
    assert descriptor.provider_id == spec.name
    assert descriptor.display_name == spec.name
    assert descriptor.model_ids == (spec.default_model,)
    assert descriptor.default_model == spec.default_model
    assert descriptor.locality == ("local" if spec.is_local else "hosted")
    assert descriptor.credential_secret_names == tuple(spec.api_key_env)
    assert descriptor.source == "builtin"
    assert descriptor.api_version in SUPPORTED_API_VERSIONS


def test_builtin_locality_facts_never_contradict_the_row() -> None:
    """``leaves_machine`` follows the tier everywhere; the contradiction the
    discovery honesty rules police cannot exist in the trusted baseline."""
    discovery = ProviderDiscovery()
    report = discovery.discover()

    for spec_name in {spec.name for spec in KNOWN_PROVIDERS.values()}:
        descriptor = descriptor_for(spec_name)
        assert descriptor is not None
        assert descriptor.leaves_machine is (not resolve_spec(spec_name).is_local)
        assert (
            descriptor.trusted_supports("leaves_machine")
            == descriptor.leaves_machine
        )
        assert report.entry(spec_name) is not None
        assert report.entry(spec_name).state is DiscoveryState.ENABLED


def test_builtin_facts_are_provable_not_declared() -> None:
    """§8.2 closing rule: the baseline advertises only what the adapters prove.

    The mapping table in ``discovery.py`` is enforced here: every fact is
    statically verified, streaming is advertised exactly for the adapters
    whose ``stream()`` parses an incremental wire format (openai-compatible
    SSE, ollama NDJSON) and for no others, tool calling is *not* advertised,
    structured output is, cost is never trustworthy, and echo's synthetic
    counts are not trustworthy usage.
    """
    streaming_kinds = frozenset({"openai", "ollama"})
    for descriptor in baseline_descriptors():
        assert set(descriptor.capability_provenance.values()) <= TRUSTED_PROVENANCES
        kind = resolve_spec(descriptor.provider_id).kind
        assert descriptor.trusted_supports("streaming") is (kind in streaming_kinds)
        assert descriptor.trusted_supports("tool_calling") is False
        assert descriptor.trusted_supports("parallel_tool_calls") is False
        assert descriptor.trusted_supports("usage_cost_trustworthy") is False
        assert descriptor.trusted_supports("structured_output") is True
        assert descriptor.trusted_supports("usage_reported") is True

    echo = descriptor_for("echo")
    assert echo is not None
    assert echo.trusted_supports("usage_prompt_trustworthy") is False
    assert echo.trusted_supports("usage_completion_trustworthy") is False
    hosted = descriptor_for("openai")
    assert hosted is not None
    assert hosted.trusted_supports("usage_prompt_trustworthy") is True


def test_default_discovery_enables_only_the_builtins() -> None:
    """Default settings: the table is the whole world, zero diagnostics."""
    report = ProviderDiscovery().discover()

    assert report.diagnostics == ()
    assert report.enabled_ids() == tuple(
        sorted({spec.name for spec in KNOWN_PROVIDERS.values()})
    )
    assert all(e.descriptor.source == "builtin" for e in report.entries)


def test_baseline_descriptors_are_sorted_and_stable() -> None:
    baseline = baseline_descriptors()

    assert [d.provider_id for d in baseline] == sorted(
        d.provider_id for d in baseline
    )
    assert all(isinstance(d, ProviderDescriptor) for d in baseline)
    assert descriptor_digest(baseline[0]) == descriptor_digest(
        descriptor_for(baseline[0].provider_id)
    )


# ---------------------------------------------------------------------------
# Determinism, caching and the allowlist
# ---------------------------------------------------------------------------


def test_discovery_is_deterministic_across_instances_and_calls() -> None:
    first = ProviderDiscovery().discover()
    again = ProviderDiscovery().discover()

    assert first.cache_key == again.cache_key
    assert first.entries == again.entries
    assert [e.digest for e in first.entries] == [e.digest for e in again.entries]
    # The cache key is a digest over the per-descriptor digests, not a clock.
    assert len(first.cache_key) == 64


def test_operator_file_edit_invalidates_through_the_digest(tmp_path: Path) -> None:
    path = tmp_path / "providers.json"
    path.write_text(json.dumps(_operator_raw()), encoding="utf-8")
    discovery = _discovery(tmp_path, provider_descriptors_file=str(path))

    before = discovery.discover()
    payload = _operator_raw(provider_id="thirdpart", display_name="Third Party v2")
    path.write_text(json.dumps(payload), encoding="utf-8")
    after = discovery.discover()

    assert before.cache_key != after.cache_key
    renamed = after.entry("thirdpart")
    assert renamed is not None
    assert renamed.descriptor.display_name == "Third Party v2"


def test_explicit_allowlist_disables_unlisted_builtins(tmp_path: Path) -> None:
    discovery = _discovery(tmp_path, enabled_providers=("Ollama",))

    report = discovery.discover()
    enabled = report.enabled_ids()
    assert enabled == ("ollama",)
    disabled = report.entry("openai")
    assert disabled is not None
    assert disabled.state is DiscoveryState.DISABLED_BY_ALLOWLIST
    assert disabled.diagnostic  # a bounded diagnostic names the reason
    assert len(disabled.diagnostic) <= 240
    assert discovery.activatable("openai") is False


def test_default_policy_lists_external_metadata_as_disabled(tmp_path: Path) -> None:
    """Defaults: a discovered third party is *listed*, never enabled."""
    package_dir = tmp_path / "pkgs"
    package_dir.mkdir()
    (package_dir / "thirdpart.descriptor.json").write_text(
        json.dumps(_operator_raw(source="builtin")),  # the claim is ignored
        encoding="utf-8",
    )
    report = _discovery(tmp_path, provider_discovery_package_dirs=(str(package_dir),)).discover()

    entry = report.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.DISABLED_BY_ALLOWLIST
    expected_digest = hashlib.sha256(
        (package_dir / "thirdpart.descriptor.json").read_bytes()
    ).hexdigest()
    assert entry.descriptor.source == f"package:thirdpart@{expected_digest}"
    assert report.diagnostics == ()


def test_allowlisted_external_entry_is_enabled_but_not_activatable(
    tmp_path: Path,
) -> None:
    package_dir = tmp_path / "pkgs"
    package_dir.mkdir()
    (package_dir / "thirdpart.descriptor.json").write_text(
        json.dumps(_operator_raw()), encoding="utf-8"
    )
    discovery = _discovery(
        tmp_path,
        provider_discovery_package_dirs=(str(package_dir),),
        enabled_providers=("thirdpart",),
    )

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.ENABLED
    assert discovery.activatable("thirdpart") is False
    with pytest.raises(ProviderActivationError) as refused:
        discovery.activate("thirdpart")
    assert refused.value.code is ActivationRefusal.PROVIDER_ACTIVATION_UNAPPROVED


# ---------------------------------------------------------------------------
# Package discovery never touches code
# ---------------------------------------------------------------------------


def test_package_metadata_is_listed_without_importing_its_code(tmp_path: Path) -> None:
    """§8.1 prohibition, proven: the dir holds code that explodes on import.

    Discovery reads the ``*.descriptor.json`` file and nothing else — the
    ``.py`` is never enumerated, imported or executed, and a non-descriptor
    file is invisible.
    """
    package_dir = tmp_path / "pkgs"
    package_dir.mkdir()
    (package_dir / "boom_provider.py").write_text(_POISON_MODULE, encoding="utf-8")
    (package_dir / "notes.txt").write_text("not a descriptor", encoding="utf-8")
    (package_dir / "thirdpart.descriptor.json").write_text(
        json.dumps(_operator_raw()), encoding="utf-8"
    )

    report = _discovery(
        tmp_path, provider_discovery_package_dirs=(str(package_dir),)
    ).discover()

    entry = report.entry("thirdpart")
    assert entry is not None  # metadata listed
    assert entry.state is DiscoveryState.DISABLED_BY_ALLOWLIST
    assert report.diagnostics == ()
    assert not any(name.startswith("boom") for name in sys.modules)


def test_package_digest_binding_survives_a_byte_flip(tmp_path: Path) -> None:
    package_dir = tmp_path / "pkgs"
    package_dir.mkdir()
    path = package_dir / "thirdpart.descriptor.json"
    path.write_text(json.dumps(_operator_raw()), encoding="utf-8")
    discovery = _discovery(
        tmp_path,
        provider_discovery_package_dirs=(str(package_dir),),
        enabled_providers=("thirdpart",),
    )
    first = discovery.entry("thirdpart")
    original_bytes = path.read_bytes()

    path.write_bytes(original_bytes + b"\n")
    second = discovery.entry("thirdpart")

    assert first is not None and second is not None
    assert first.digest != second.digest
    assert first.descriptor.source.endswith(
        "@" + hashlib.sha256(original_bytes).hexdigest()
    )
    assert second.descriptor.source.endswith(
        "@" + hashlib.sha256(path.read_bytes()).hexdigest()
    )


def test_broken_package_files_are_isolated_with_diagnostics(tmp_path: Path) -> None:
    package_dir = tmp_path / "pkgs"
    package_dir.mkdir()
    (package_dir / "broken.descriptor.json").write_text("{not json", encoding="utf-8")
    (package_dir / "invalid.descriptor.json").write_text(
        json.dumps({"provider_id": "nope"}), encoding="utf-8"
    )
    missing_dir = tmp_path / "absent"

    discovery = _discovery(
        tmp_path,
        provider_discovery_package_dirs=(str(package_dir), str(missing_dir)),
    )
    report = discovery.discover()

    assert report.diagnostics  # both broken files and the missing dir diagnosed
    assert len(report.diagnostics) == 3
    assert all(len(d) <= 240 for d in report.diagnostics)


def test_a_symlinked_descriptor_escaping_the_dir_is_skipped_unread(
    tmp_path: Path,
) -> None:
    """Glob follows symlinks; discovery must not follow them out of the dir.

    ``evil.descriptor.json`` → a file outside the configured package dir.
    The entry is skipped with a bounded diagnostic and the target's bytes
    are never parsed: a descriptor planted by symlink has no more claim to
    be package metadata than one written past the dir by path traversal.
    """
    package_dir = tmp_path / "pkgs"
    package_dir.mkdir()
    target = tmp_path / "target.descriptor.json"
    target.write_text(json.dumps(_operator_raw(provider_id="evil")), encoding="utf-8")
    (package_dir / "evil.descriptor.json").symlink_to(target)

    discovery = _discovery(
        tmp_path, provider_discovery_package_dirs=(str(package_dir),)
    )
    report = discovery.discover()

    assert report.entry("evil") is None  # the target's bytes never parsed
    assert any(
        "resolves outside" in d and "evil.descriptor.json" in d
        for d in report.diagnostics
    )
    assert all(len(d) <= 240 for d in report.diagnostics)


# ---------------------------------------------------------------------------
# Honesty rules: unverified claims are listed untrusted
# ---------------------------------------------------------------------------


def _operator_file(tmp_path: Path, payload: Any) -> str:
    path = tmp_path / "operators.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def test_unverified_provenance_claim_marks_the_source_untrusted(
    tmp_path: Path,
) -> None:
    """§8.1: self-description is not proof — a claimed statically-verified fact
    from an operator file puts the entry in ``untrusted-source``."""
    path = _operator_file(
        tmp_path,
        _operator_raw(
            capability_provenance={
                "streaming": "statically-verified",
                "usage_reported": "declared",
            },
        ),
    )
    discovery = _discovery(
        tmp_path, provider_descriptors_file=path, enabled_providers=("thirdpart",)
    )

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.UNTRUSTED_SOURCE
    assert "statically-verified" in entry.diagnostic
    with pytest.raises(ProviderActivationError) as refused:
        discovery.activate("thirdpart")
    assert refused.value.code is ActivationRefusal.PROVIDER_UNTRUSTED_SOURCE


def test_local_privacy_contradiction_marks_the_source_untrusted(
    tmp_path: Path,
) -> None:
    """A provider cannot claim local privacy while its facts say otherwise.

    The closed parse accepts the payload (it cannot know locality semantics);
    discovery is where the contradiction becomes a state and a diagnostic.
    """
    path = _operator_file(
        tmp_path,
        _operator_raw(
            locality="local",
            capability_values={"streaming": True, "leaves_machine": True},
            capability_provenance={"streaming": "declared", "leaves_machine": "declared"},
        ),
    )
    discovery = _discovery(tmp_path, provider_descriptors_file=path)

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.UNTRUSTED_SOURCE
    assert "leaves_machine" in entry.diagnostic


def test_hosted_privacy_contradiction_is_also_refused(tmp_path: Path) -> None:
    path = _operator_file(
        tmp_path,
        _operator_raw(
            capability_values={"streaming": True, "leaves_machine": False},
            capability_provenance={"streaming": "declared", "leaves_machine": "declared"},
        ),
    )
    discovery = _discovery(tmp_path, provider_descriptors_file=path)

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.UNTRUSTED_SOURCE


def test_a_trusted_override_provenance_is_a_smuggled_claim(tmp_path: Path) -> None:
    """The provider-level table is honest; the override table must be too.

    An all-``declared`` operator descriptor with one model override claiming
    ``statically-verified`` parses clean and ``trusted_supports`` honours the
    override — so before this gate existed the entry landed ENABLED and
    routing read the smuggled claim as proof. The honesty scan must cover
    ``model_overrides`` provenance, not just ``capability_provenance``.
    """
    smuggled = _operator_raw(
        model_overrides=[
            {
                "model_id": "tp-mini",
                "values": {"structured_output": True},
                "provenance": "statically-verified",
            }
        ],
    )
    path = _operator_file(tmp_path, smuggled)
    discovery = _discovery(
        tmp_path, provider_descriptors_file=path, enabled_providers=("thirdpart",)
    )

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.UNTRUSTED_SOURCE
    assert "statically-verified" in entry.diagnostic
    assert "model_overrides" not in entry.diagnostic  # names the claim, not the field
    with pytest.raises(ProviderActivationError) as refused:
        discovery.activate("thirdpart")
    assert refused.value.code is ActivationRefusal.PROVIDER_UNTRUSTED_SOURCE


def test_a_builtin_with_an_override_stays_enabled() -> None:
    """The exemption is the source, not the override shape.

    Built-in overrides are derived from reading this codebase — that is what
    ``statically-verified`` means — so a builtin descriptor carrying an
    override with trusted provenance is exactly the baseline's own honesty,
    never an external self-description. (No builtin row ships overrides
    today; the pin holds for the day one does.) The builtin descriptor is
    constructed directly, not parsed, so this exercises the honesty gate on
    the real baseline shape.
    """
    from paa.models.discovery import _honesty_violations
    from paa.models.registry import descriptor_for

    base = descriptor_for("ollama")
    assert base is not None
    with_override = dataclasses.replace(
        base,
        model_overrides=(
            CapabilityOverride(
                model_id=base.default_model,
                values={"structured_output": True},
                provenance=DescriptorProvenance.STATICALLY_VERIFIED,
            ),
        ),
    )
    assert _honesty_violations(with_override) == []
    report = ProviderDiscovery().discover()
    assert report.entry("ollama").state is DiscoveryState.ENABLED


def test_an_all_declared_override_stays_enabled_but_untrusted_facts(
    tmp_path: Path,
) -> None:
    """Only the trusted *claim* is the violation — declared facts are fine.

    An external descriptor whose facts are all ``declared`` (overrides
    included) is the honest self-description this layer accepts: listed and
    allowlist-enabled, with its declared facts never routing-eligible. The
    honesty gate refuses the smuggle, not the descriptor.
    """
    honest = _operator_raw(
        model_overrides=[
            {
                "model_id": "tp-mini",
                "values": {"structured_output": True},
                "provenance": "declared",
            }
        ],
    )
    path = _operator_file(tmp_path, honest)
    discovery = _discovery(
        tmp_path, provider_descriptors_file=path, enabled_providers=("thirdpart",)
    )

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.ENABLED
    assert entry.diagnostic == ""
    # The declared override parses and stays diagnosis-only, never proof.
    assert entry.descriptor.trusted_supports(
        "structured_output", "tp-mini"
    ) is False


def test_unverified_modality_claim_marks_the_source_untrusted(
    tmp_path: Path,
) -> None:
    path = _operator_file(
        tmp_path, _operator_raw(input_modalities=["text", "image"])
    )
    discovery = _discovery(
        tmp_path, provider_descriptors_file=path, enabled_providers=("thirdpart",)
    )

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.UNTRUSTED_SOURCE
    assert "image" in entry.diagnostic


def test_incompatible_api_version_marks_the_entry(tmp_path: Path) -> None:
    path = _operator_file(tmp_path, _operator_raw(api_version="grpc.v1"))
    discovery = _discovery(
        tmp_path, provider_descriptors_file=path, enabled_providers=("thirdpart",)
    )

    entry = discovery.entry("thirdpart")
    assert entry is not None
    assert entry.state is DiscoveryState.INCOMPATIBLE_VERSION
    with pytest.raises(ProviderActivationError) as refused:
        discovery.activate("thirdpart")
    assert refused.value.code is ActivationRefusal.PROVIDER_INCOMPATIBLE_VERSION


def test_builtin_claim_in_the_operator_file_is_refused(tmp_path: Path) -> None:
    """The static table cannot be forged into from outside: a ``builtin``
    source claim in an operator file is a diagnostic, not a baseline override."""
    path = _operator_file(
        tmp_path, _operator_raw(provider_id="ollama", source="builtin")
    )
    discovery = _discovery(tmp_path, provider_descriptors_file=path)

    report = discovery.discover()
    assert report.entry("ollama").descriptor.source == "builtin"
    assert report.entry("ollama").state is DiscoveryState.ENABLED
    assert any("source must be 'operator-file'" in d for d in report.diagnostics)


CANARY_SOURCE = "Bearer sk-canary-abcdef0123456789deadbeef"


def test_a_secret_shaped_source_field_never_reaches_the_diagnostic(
    tmp_path: Path,
) -> None:
    """Diagnostics never interpolate raw field values (§8.5 bullet 7).

    The source check runs BEFORE parse's leak scan gets a say, so echoing
    the declared value would quote "Bearer sk-…" straight into the bounded
    diagnostic — a log-shaped surface. The diagnostic names the expected
    shapes and a digest of what it saw instead; the canary must appear
    nowhere, not even in fragment.
    """
    path = _operator_file(tmp_path, _operator_raw(source=CANARY_SOURCE))
    discovery = _discovery(tmp_path, provider_descriptors_file=path)

    report = discovery.discover()
    assert report.entry("thirdpart") is None
    assert len(report.diagnostics) == 1
    diagnostic = report.diagnostics[0]
    assert "source must be 'operator-file'" in diagnostic
    assert "sk-" not in diagnostic
    assert "canary" not in diagnostic
    assert "Bearer" not in diagnostic
    assert "sha256" in diagnostic


def test_parse_error_diagnostics_scrub_key_shaped_field_names(
    tmp_path: Path,
) -> None:
    """A refused payload's own names cannot smuggle a value into a diagnostic.

    Parse errors quote the payload's field names (``unknown field(s)
    ['<raw key>']``), so a key-shaped unknown field would ride the
    exception text into the report. Discovery scrubs the exception text
    before interpolating it: the field NAME is gone, replaced by the
    shared redaction marker.
    """
    payload = _operator_raw()
    payload["sk-canary-abcdef0123456789deadbeef"] = "x"  # an unknown field
    path = _operator_file(tmp_path, payload)
    discovery = _discovery(tmp_path, provider_descriptors_file=path)

    report = discovery.discover()
    assert report.entry("thirdpart") is None
    joined = " ".join(report.diagnostics)
    assert "unknown field" in joined
    assert "sk-canary" not in joined
    assert "REDACTED" in joined


def test_operator_collision_with_a_builtin_yields_a_diagnostic(
    tmp_path: Path,
) -> None:
    path = _operator_file(
        tmp_path,
        [_operator_raw(provider_id="ollama"), _operator_raw(provider_id="thirdpart")],
    )
    discovery = _discovery(tmp_path, provider_descriptors_file=path)

    report = discovery.discover()
    assert report.entry("ollama").descriptor.source == "builtin"
    assert report.entry("thirdpart") is not None
    assert any("already discovered" in d for d in report.diagnostics)


# ---------------------------------------------------------------------------
# Broken operator files are isolated; startup never breaks
# ---------------------------------------------------------------------------


def test_malformed_operator_entries_are_isolated_with_diagnostics(
    tmp_path: Path,
) -> None:
    broken = _operator_raw(provider_id="broken")
    del broken["capability_provenance"]  # a value without provenance: parse error
    path = _operator_file(tmp_path, [_operator_raw(), broken])

    discovery = _discovery(tmp_path, provider_descriptors_file=path)
    report = discovery.discover()

    assert report.entry("thirdpart") is not None  # the good entry survived
    assert report.entry("broken") is None
    assert len(report.diagnostics) == 1
    assert "capability_provenance" in report.diagnostics[0]  # the parse reason


def test_missing_and_unreadable_operator_files_are_diagnostics(
    tmp_path: Path,
) -> None:
    missing = _discovery(tmp_path, provider_descriptors_file=str(tmp_path / "nope.json"))
    report = missing.discover()
    assert report.diagnostics
    assert all(e.descriptor.source == "builtin" for e in report.entries)

    nonsense = tmp_path / "nonsense.json"
    nonsense.write_text("42", encoding="utf-8")
    garbage = _discovery(tmp_path, provider_descriptors_file=str(nonsense))
    assert garbage.discover().diagnostics


# ---------------------------------------------------------------------------
# Activation: the state machine refuses by name
# ---------------------------------------------------------------------------


def test_activation_refuses_non_enabled_states_by_code(tmp_path: Path) -> None:
    unknown = _discovery(tmp_path)
    with pytest.raises(ProviderActivationError) as refused:
        unknown.activate("ghost")
    assert refused.value.code is ActivationRefusal.PROVIDER_UNKNOWN

    allowlisted = _discovery(tmp_path, enabled_providers=("ollama",))
    with pytest.raises(ProviderActivationError) as refused:
        allowlisted.activate("openai")
    assert refused.value.code is ActivationRefusal.PROVIDER_DISABLED_BY_ALLOWLIST

    untrusted = _discovery(
        tmp_path,
        provider_descriptors_file=_operator_file(
            tmp_path,
            _operator_raw(
                capability_provenance={
                    "streaming": "live-probed",
                    "usage_reported": "declared",
                },
            ),
        ),
        enabled_providers=("thirdpart",),
    )
    with pytest.raises(ProviderActivationError) as refused:
        untrusted.activate("thirdpart")
    assert refused.value.code is ActivationRefusal.PROVIDER_UNTRUSTED_SOURCE
    # The incompatible-version and unavailable codes have their own tests below.


def test_availability_facts_mark_an_entry_unavailable(tmp_path: Path) -> None:
    discovery = ProviderDiscovery(availability={"echo": False})

    entry = discovery.entry("echo")
    assert entry is not None
    assert entry.state is DiscoveryState.UNAVAILABLE
    assert entry.diagnostic
    assert discovery.activatable("echo") is False
    with pytest.raises(ProviderActivationError) as refused:
        discovery.activate("echo")
    assert refused.value.code is ActivationRefusal.PROVIDER_UNAVAILABLE


def test_activation_of_a_builtin_runs_the_existing_registry_path() -> None:
    discovery = ProviderDiscovery()

    assert discovery.activatable("echo") is True
    provider = discovery.activate("echo")
    assert isinstance(provider, EchoProvider)
    assert provider.name == "echo"


# ---------------------------------------------------------------------------
# Settings defaults: the doors are closed unless an operator opens them
# ---------------------------------------------------------------------------


def test_unknown_allowlist_names_disable_every_builtin_with_a_diagnostic(
    tmp_path: Path,
) -> None:
    """A typo in the allowlist is a visible misconfiguration, not a silent one.

    With a non-empty allowlist every unlisted built-in is disabled, so an
    entry that matches nothing would otherwise turn providers off with no
    trace. The report names the inert entry.
    """
    discovery = _discovery(tmp_path, enabled_providers=("nonexistent",))

    report = discovery.discover()
    assert report.enabled_ids() == ()
    assert all(
        e.state is DiscoveryState.DISABLED_BY_ALLOWLIST for e in report.entries
    )
    assert any("nonexistent" in d and "matched no discovered" in d
               for d in report.diagnostics)
    assert all(len(d) <= 240 for d in report.diagnostics)


def test_discovery_settings_default_off() -> None:
    models = ModelSettings()

    assert models.enabled_providers == ()
    assert models.provider_descriptors_file == ""
    assert models.provider_discovery_package_dirs == ()
    assert ProviderDiscovery(models).discover().cache_key == (
        ProviderDiscovery().discover().cache_key
    )


def test_full_settings_default_to_the_same_closed_doors(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, home=tmp_path)

    assert settings.models.enabled_providers == ()
    assert settings.models.provider_descriptors_file == ""
    assert settings.models.provider_discovery_package_dirs == ()

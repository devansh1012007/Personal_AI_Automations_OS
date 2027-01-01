"""Settings schema introspection and atomic ``.env`` persistence bridge.

Pure Python + Pydantic module (deliberately FastAPI-free) so both the HTTP
API and CLI/TUI callers can introspect ``paa.config.Settings`` dynamically,
preview diffs with full validation, persist changes atomically to ``.env``,
and reset individual keys without hardcoding a partial field list.
"""

from __future__ import annotations

import json
import os
import types
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Union, get_args, get_origin

from dotenv import dotenv_values
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo

from paa.config import (
    Settings,
    get_settings,
    reset_dotenv_cache,
    reset_settings_cache,
    set_env_keys,
    unset_env_key,
)

__all__ = [
    "TOPIC_DEFINITIONS",
    "SettingDiffItem",
    "SettingFieldSchema",
    "SettingsPatchApplyResponse",
    "SettingsPatchPreviewResponse",
    "SettingsSchemaResponse",
    "SettingsTopicSummary",
    "apply_settings_patch",
    "build_patched_settings",
    "get_settings_schema",
    "preview_settings_patch",
    "reset_setting_key",
]

TypeKind = Literal["bool", "int", "float", "str", "enum", "list", "dict", "secret", "path"]
ValueSource = Literal["env", "dotenv", "default"]

_MASKED_VALUE: Final[str] = "***"
_PERSIST_COMMENT: Final[str] = "# written by `paa chat` (/settings)"
_MARKER_KEYWORDS: Final[tuple[str, ...]] = ("api_key", "token", "secret", "password")

TOPIC_DEFINITIONS: Final[tuple[tuple[str, str], ...]] = (
    ("models_providers", "Models & Providers"),
    ("routing_budgets", "Routing & Budgets"),
    ("execution_sandboxing", "Execution & Sandboxing"),
    ("planner_subagents", "Planner & Sub-Agents"),
    ("workspace_git", "Workspace & Git"),
    ("memory_context", "Memory & Context"),
    ("api_server", "API Server"),
    ("auth_security", "Auth & Security"),
    ("mcp_tools", "MCP & Tools"),
    ("skills_plugins", "Skills & Plugins"),
    ("logging_observability", "Logging & Observability"),
    ("storage_ledger", "Storage & Ledger"),
    ("ui_tui", "UI & TUI"),
    ("experimental_deprecated", "Experimental & Deprecated"),
)

_TOPIC_LABELS: Final[dict[str, str]] = dict(TOPIC_DEFINITIONS)

_DEPRECATED_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "memory.decay_lambda",
        "memory.use_count_reinforcement",
        "memory.decay_sweep_interval_hours",
        "memory.curation_window_start_hour",
    }
)

_RESTART_REQUIRED_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "home",
        "api_host",
        "api_port",
        "allow_non_loopback",
        "api_token",
        "chat.api_base_url",
        "models.embedding_model",
        "models.embedding_dimensions",
        "models.allow_hash_embedder_fallback",
        "sandbox.backend",
        "observability.enabled",
        "observability.service_name",
        "observability.otlp_endpoint",
        "mcp.token_env",
    }
)

_HOT_RELOADABLE_STORAGE_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "storage.zstd_level",
    }
)


class SettingFieldSchema(BaseModel):
    """Schema metadata and current effective value for one leaf setting."""

    name: str
    env_var: str
    topic: str
    topic_label: str
    type_kind: TypeKind
    choices: list[str] = Field(default_factory=list)
    default_value: Any = None
    current_value: Any = None
    is_secret: bool = False
    is_set: bool = False
    description: str = ""
    deprecated: bool = False
    hot_reloadable: bool = True
    source: ValueSource = "default"
    constraints: dict[str, Any] = Field(default_factory=dict)


class SettingsTopicSummary(BaseModel):
    """Aggregate counts for one settings topic."""

    id: str
    label: str
    count: int
    modified_count: int


class SettingsSchemaResponse(BaseModel):
    """Complete dynamic schema snapshot for ``paa.config.Settings``."""

    topics: list[SettingsTopicSummary]
    fields: list[SettingFieldSchema]
    total_count: int
    env_file: str


class SettingDiffItem(BaseModel):
    """Single proposed setting change evaluated during patch preview."""

    name: str
    env_var: str
    old_value: Any = None
    new_value: Any = None
    hot_reloadable: bool = True
    valid: bool = True
    error: str | None = None


class SettingsPatchPreviewResponse(BaseModel):
    """Validation and diff preview result without touching disk."""

    valid: bool
    diffs: list[SettingDiffItem]
    errors: dict[str, str]
    requires_restart: list[str]


class SettingsPatchApplyResponse(BaseModel):
    """Result of validating and optionally persisting a settings patch."""

    applied: list[str]
    persisted: bool
    requires_restart: list[str]
    errors: dict[str, str]


@dataclass(frozen=True)
class _FieldDescriptor:
    name: str
    path: tuple[str, ...]
    env_var: str
    field_info: FieldInfo
    topic: str
    topic_label: str
    type_kind: TypeKind
    choices: tuple[str, ...]
    is_secret: bool
    deprecated: bool
    hot_reloadable: bool
    constraints: dict[str, Any]
    default_value: Any
    description: str


def _unwrap_annotation(annotation: Any) -> Any:
    """Strip ``Annotated`` and optional ``None`` unions from a type annotation."""
    current = annotation
    while True:
        origin = get_origin(current)
        if origin is Annotated:
            args = get_args(current)
            if args:
                current = args[0]
                continue
        if origin is Union or origin is types.UnionType:
            args = get_args(current)
            non_none = [arg for arg in args if arg is not type(None)]
            if len(non_none) == 1:
                current = non_none[0]
                continue
        return current


def _is_basemodel_class(tp: Any) -> bool:
    return isinstance(tp, type) and issubclass(tp, BaseModel)


_EXPLICIT_SECRET_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "storage.postgres_dsn",
        "storage.redis_url",
    }
)


def _is_secret_field(leaf_name: str, annotation: Any, *, dotted_name: str = "") -> bool:
    unwrapped = _unwrap_annotation(annotation)
    if unwrapped is SecretStr:
        return True
    if dotted_name in _EXPLICIT_SECRET_FIELDS:
        return True
    lowered = leaf_name.lower()
    if lowered.endswith("_env"):
        return False
    if unwrapped in (bool, int, float, Path):
        return False
    return any(marker in lowered for marker in _MARKER_KEYWORDS)


def _extract_choices(annotation: Any) -> list[str]:
    unwrapped = _unwrap_annotation(annotation)
    origin = get_origin(unwrapped)
    if origin is Literal:
        return [str(item) for item in get_args(unwrapped)]
    if isinstance(unwrapped, type) and issubclass(unwrapped, Enum):
        return [str(member.value) for member in unwrapped]
    return []


def _classify_type_kind(annotation: Any, *, is_secret: bool) -> tuple[TypeKind, list[str]]:
    if is_secret:
        return "secret", []
    unwrapped = _unwrap_annotation(annotation)
    choices = _extract_choices(unwrapped)
    if choices:
        return "enum", choices
    if unwrapped is bool:
        return "bool", []
    if unwrapped is int:
        return "int", []
    if unwrapped is float:
        return "float", []
    if unwrapped is Path:
        return "path", []
    origin = get_origin(unwrapped)
    if origin in (list, tuple, set, frozenset) or unwrapped in (list, tuple, set, frozenset):
        return "list", []
    if origin is dict or unwrapped is dict:
        return "dict", []
    return "str", []


def _extract_constraints(field_info: FieldInfo) -> dict[str, Any]:
    constraints: dict[str, Any] = {}
    for meta in field_info.metadata:
        for attr in ("ge", "gt", "le", "lt", "min_length", "max_length", "pattern", "multiple_of"):
            val = getattr(meta, attr, None)
            if val is not None:
                constraints[attr] = val
    return constraints


def _classify_topic(name: str, *, deprecated: bool) -> str:
    if deprecated:
        return "experimental_deprecated"
    if name.startswith("models."):
        return "models_providers"
    if name.startswith(("cost.", "cost_gate.", "allocator.", "queue.")):
        return "routing_budgets"
    if name.startswith("sandbox.") or name == "allow_process_sandbox":
        return "execution_sandboxing"
    if name.startswith(("specialists.", "reflection.")):
        return "planner_subagents"
    if name.startswith(("ambient.", "vault_sync.")) or name in {
        "storage.workspace_root",
        "storage.vault_path",
    }:
        return "workspace_git"
    if name.startswith(("memory.", "context.")):
        return "memory_context"
    if name in {"api_host", "api_port", "allow_non_loopback", "chat.api_base_url"}:
        return "api_server"
    if name == "api_token" or name.startswith("policy.") or name in {
        "storage.qdrant_api_key_env",
        "storage.s3_access_key_env",
        "storage.s3_secret_key_env",
    }:
        return "auth_security"
    if name.startswith("mcp."):
        return "mcp_tools"
    if name in {"chat.tools_enabled", "chat.task_tools_enabled"}:
        return "skills_plugins"
    if name.startswith("observability."):
        return "logging_observability"
    if name == "home" or name.startswith(("storage.", "effects.", "retention.", "tier.")):
        return "storage_ledger"
    if name.startswith("chat."):
        return "ui_tui"
    return "experimental_deprecated"


def _is_hot_reloadable(name: str) -> bool:
    if name in _RESTART_REQUIRED_FIELDS:
        return False
    return not (name.startswith("storage.") and name not in _HOT_RELOADABLE_STORAGE_FIELDS)


def _json_safe_value(value: Any) -> Any:
    if isinstance(value, SecretStr):
        return _MASKED_VALUE if value.get_secret_value() else None
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe_value(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _json_safe_value(v) for k, v in value.items()}
    return value


def _is_value_set(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, SecretStr):
        return bool(value.get_secret_value())
    if isinstance(value, str):
        return value != ""
    return True


def _mask_if_secret(value: Any, *, is_secret: bool) -> Any:
    if not is_secret:
        return _json_safe_value(value)
    return _MASKED_VALUE if _is_value_set(value) else None


def _get_field_default(field_info: FieldInfo) -> Any:
    if field_info.is_required():
        return None
    if field_info.default_factory is not None:
        try:
            factory: Any = field_info.default_factory
            return factory()
        except TypeError:
            return None
    return field_info.default


def _collect_descriptors(
    model_cls: type[BaseModel],
    prefix: tuple[str, ...] = (),
) -> list[_FieldDescriptor]:
    descriptors: list[_FieldDescriptor] = []
    for field_name, field_info in model_cls.model_fields.items():
        path = (*prefix, field_name)
        unwrapped = _unwrap_annotation(field_info.annotation)
        if _is_basemodel_class(unwrapped):
            descriptors.extend(_collect_descriptors(unwrapped, path))
            continue
        dotted = ".".join(path)
        env_var = "PAA_" + "__".join(part.upper() for part in path)
        is_secret = _is_secret_field(field_name, field_info.annotation, dotted_name=dotted)
        type_kind, choices = _classify_type_kind(field_info.annotation, is_secret=is_secret)
        deprecated = dotted in _DEPRECATED_FIELDS or bool(field_info.deprecated)
        topic = _classify_topic(dotted, deprecated=deprecated)
        default_raw = _get_field_default(field_info)
        descriptors.append(
            _FieldDescriptor(
                name=dotted,
                path=path,
                env_var=env_var,
                field_info=field_info,
                topic=topic,
                topic_label=_TOPIC_LABELS[topic],
                type_kind=type_kind,
                choices=tuple(choices),
                is_secret=is_secret,
                deprecated=deprecated,
                hot_reloadable=_is_hot_reloadable(dotted),
                constraints=_extract_constraints(field_info),
                default_value=_mask_if_secret(default_raw, is_secret=is_secret),
                description=field_info.description or "",
            )
        )
    return descriptors


@lru_cache(maxsize=1)
def _descriptor_maps() -> tuple[list[_FieldDescriptor], dict[str, _FieldDescriptor]]:
    descriptors = _collect_descriptors(Settings)
    lookup: dict[str, _FieldDescriptor] = {}
    for desc in descriptors:
        lookup[desc.name] = desc
        lookup[desc.env_var] = desc
    return descriptors, lookup


def _resolve_env_path(env_path: Path | None) -> Path:
    return (env_path if env_path is not None else Path.cwd() / ".env").resolve()


def _read_dotenv_map(env_path: Path) -> dict[str, str]:
    if not env_path.is_file():
        return {}
    parsed = dotenv_values(env_path)
    return {k: v for k, v in parsed.items() if v is not None}


def _get_nested_value(settings: Settings, path: tuple[str, ...]) -> Any:
    current: Any = settings
    for part in path:
        current = getattr(current, part)
    return current


def _resolve_source(env_var: str, dotenv_map: Mapping[str, str]) -> ValueSource:
    if env_var in os.environ:
        return "env"
    if env_var in dotenv_map:
        return "dotenv"
    return "default"


def _set_nested_dict(target: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    node = target
    for part in path[:-1]:
        existing = node.get(part)
        if not isinstance(existing, dict):
            existing = {}
            node[part] = existing
        node = existing
    node[path[-1]] = value


def _extract_explicit_dict(model: BaseModel) -> dict[str, Any]:
    """Build a nested dict containing only explicitly set fields.

    Preserves ``model_fields_set`` semantics across validation so untouched
    deprecated fields in ``MemorySettings`` do not emit warnings and
    ``PolicySettings.mode`` defaults do not falsely conflict with profiles.
    """
    out: dict[str, Any] = {}
    for field_name in model.model_fields_set:
        value = getattr(model, field_name)
        if isinstance(value, BaseModel):
            nested = _extract_explicit_dict(value)
            if nested:
                out[field_name] = nested
        else:
            out[field_name] = value
    return out


def _serialize_env_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple, set, frozenset, dict, BaseModel)):
        return json.dumps(_json_safe_value(value))
    return str(value)


def _format_validation_error(exc: ValidationError, *, is_secret: bool) -> str:
    if is_secret:
        return "invalid secret value"
    first = exc.errors()[0] if exc.errors() else None
    if first is None:
        return str(exc)
    return str(first.get("msg", str(exc)))


def _effective_settings(settings: Settings | None) -> Settings:
    if settings is not None:
        return settings
    return get_settings()


def _build_field_adapter(field_info: FieldInfo) -> TypeAdapter[Any]:
    annotation: Any = field_info.annotation if field_info.annotation is not None else Any
    if field_info.metadata:
        annotated_type: Any = Annotated[(annotation, *field_info.metadata)]
        return TypeAdapter(annotated_type)
    return TypeAdapter(annotation)


def _evaluate_patch(
    updates: Mapping[str, Any],
    settings: Settings,
) -> tuple[
    list[SettingDiffItem],
    dict[str, str],
    list[str],
    dict[str, tuple[_FieldDescriptor, Any]],
]:
    _, lookup = _descriptor_maps()
    diffs: list[SettingDiffItem] = []
    errors: dict[str, str] = {}
    requires_restart: list[str] = []
    validated_updates: dict[str, tuple[_FieldDescriptor, Any]] = {}

    candidate = _extract_explicit_dict(settings)

    for raw_key, raw_value in updates.items():
        desc = lookup.get(raw_key)
        if desc is None:
            errors[raw_key] = f"unknown setting: {raw_key}"
            continue
        if desc.is_secret and raw_value == _MASKED_VALUE:
            continue

        old_raw = _get_nested_value(settings, desc.path)
        old_display = _mask_if_secret(old_raw, is_secret=desc.is_secret)
        new_display = _mask_if_secret(raw_value, is_secret=desc.is_secret)

        adapter = _build_field_adapter(desc.field_info)
        try:
            validated_val = adapter.validate_python(raw_value)
        except ValidationError as exc:
            msg = _format_validation_error(exc, is_secret=desc.is_secret)
            errors[desc.name] = msg
            diffs.append(
                SettingDiffItem(
                    name=desc.name,
                    env_var=desc.env_var,
                    old_value=old_display,
                    new_value=new_display,
                    hot_reloadable=desc.hot_reloadable,
                    valid=False,
                    error=msg,
                )
            )
            continue

        validated_updates[desc.name] = (desc, validated_val)
        _set_nested_dict(candidate, desc.path, validated_val)
        diffs.append(
            SettingDiffItem(
                name=desc.name,
                env_var=desc.env_var,
                old_value=old_display,
                new_value=_mask_if_secret(validated_val, is_secret=desc.is_secret),
                hot_reloadable=desc.hot_reloadable,
                valid=True,
                error=None,
            )
        )
        if not desc.hot_reloadable:
            requires_restart.append(desc.name)

    if not errors and validated_updates:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                Settings.model_validate(candidate)
        except ValidationError as exc:
            for err in exc.errors():
                loc = ".".join(str(part) for part in err.get("loc", ())) or "__model__"
                errors[loc] = str(err.get("msg", "validation failed"))

    return diffs, errors, requires_restart, validated_updates


def get_settings_schema(
    settings: Settings | None = None,
    env_path: Path | None = None,
) -> SettingsSchemaResponse:
    """Introspect every field on ``Settings`` and return schema + current values."""
    effective = _effective_settings(settings)
    target_env = _resolve_env_path(env_path)
    dotenv_map = _read_dotenv_map(target_env)
    descriptors, _ = _descriptor_maps()

    fields: list[SettingFieldSchema] = []
    topic_counts: dict[str, int] = {tid: 0 for tid, _ in TOPIC_DEFINITIONS}
    topic_modified: dict[str, int] = {tid: 0 for tid, _ in TOPIC_DEFINITIONS}

    for desc in descriptors:
        raw_val = _get_nested_value(effective, desc.path)
        source = _resolve_source(desc.env_var, dotenv_map)
        is_set = _is_value_set(raw_val) if desc.is_secret else source != "default"
        masked_current = _mask_if_secret(raw_val, is_secret=desc.is_secret)
        topic_counts[desc.topic] += 1
        if source != "default":
            topic_modified[desc.topic] += 1
        fields.append(
            SettingFieldSchema(
                name=desc.name,
                env_var=desc.env_var,
                topic=desc.topic,
                topic_label=desc.topic_label,
                type_kind=desc.type_kind,
                choices=list(desc.choices),
                default_value=desc.default_value,
                current_value=masked_current,
                is_secret=desc.is_secret,
                is_set=is_set,
                description=desc.description,
                deprecated=desc.deprecated,
                hot_reloadable=desc.hot_reloadable,
                source=source,
                constraints=dict(desc.constraints),
            )
        )

    topics = [
        SettingsTopicSummary(
            id=topic_id,
            label=label,
            count=topic_counts[topic_id],
            modified_count=topic_modified[topic_id],
        )
        for topic_id, label in TOPIC_DEFINITIONS
    ]

    return SettingsSchemaResponse(
        topics=topics,
        fields=fields,
        total_count=len(fields),
        env_file=str(target_env),
    )


def preview_settings_patch(
    updates: Mapping[str, Any],
    settings: Settings | None = None,
    env_path: Path | None = None,
) -> SettingsPatchPreviewResponse:
    """Validate proposed setting updates and return a masked diff without writing."""
    _ = env_path
    effective = _effective_settings(settings)
    diffs, errors, requires_restart, _ = _evaluate_patch(updates, effective)
    return SettingsPatchPreviewResponse(
        valid=not errors,
        diffs=diffs,
        errors=errors,
        requires_restart=requires_restart,
    )


def build_patched_settings(
    updates: Mapping[str, Any],
    settings: Settings | None = None,
) -> tuple[Settings, SettingsPatchApplyResponse]:
    """Validate ``updates`` against ``settings`` and return the patched model.

    Allows callers (e.g. ``control_plane.py``) to apply validated updates to
    ``runtime.settings`` in memory even when ``persist=False``.
    """
    effective = _effective_settings(settings)
    _, errors, requires_restart, validated_updates = _evaluate_patch(updates, effective)
    if errors:
        return (
            effective,
            SettingsPatchApplyResponse(
                applied=[],
                persisted=False,
                requires_restart=[],
                errors=errors,
            ),
        )

    candidate = _extract_explicit_dict(effective)
    for desc, val in validated_updates.values():
        _set_nested_dict(candidate, desc.path, val)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        patched = Settings.model_validate(candidate)

    return (
        patched,
        SettingsPatchApplyResponse(
            applied=list(validated_updates.keys()),
            persisted=False,
            requires_restart=requires_restart,
            errors={},
        ),
    )


def apply_settings_patch(
    updates: Mapping[str, Any],
    *,
    settings: Settings | None = None,
    env_path: Path | None = None,
    persist: bool = True,
) -> SettingsPatchApplyResponse:
    """Validate and optionally persist setting updates atomically to ``.env``.

    Never writes to disk if any field or cross-field validator fails.
    """
    effective = _effective_settings(settings)
    _, errors, requires_restart, validated_updates = _evaluate_patch(updates, effective)
    if errors:
        return SettingsPatchApplyResponse(
            applied=[],
            persisted=False,
            requires_restart=[],
            errors=errors,
        )

    applied_names = list(validated_updates.keys())
    if persist and validated_updates:
        target_env = _resolve_env_path(env_path)
        env_updates = {
            desc.env_var: (None if val is None else _serialize_env_value(val))
            for desc, val in validated_updates.values()
        }
        set_env_keys(target_env, env_updates, comment=_PERSIST_COMMENT)
        reset_dotenv_cache()
        reset_settings_cache()

    return SettingsPatchApplyResponse(
        applied=applied_names,
        persisted=persist and bool(validated_updates),
        requires_restart=requires_restart,
        errors={},
    )


def reset_setting_key(
    field_name: str,
    *,
    env_path: Path | None = None,
) -> bool:
    """Remove a setting's override from ``.env`` and refresh settings caches."""
    _, lookup = _descriptor_maps()
    desc = lookup.get(field_name)
    if desc is None:
        raise KeyError(f"unknown setting: {field_name}")
    target_env = _resolve_env_path(env_path)
    removed = unset_env_key(target_env, desc.env_var)
    if removed:
        reset_dotenv_cache()
        reset_settings_cache()
    return removed

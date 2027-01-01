"""Provider CRUD & live model discovery bridge for ``paa chat``.

Pure Python + Pydantic models — deliberately FastAPI-free so it can be imported
and tested on a minimal install and wired cleanly into both the HTTP API and
the interactive TUI.

Security invariant: API keys are written ONLY to ``.env`` (via
:func:`paa.config.set_env_key` with owner-only ``0600`` mode for fresh files)
and are NEVER stored in ``provider_descriptors_file`` JSON or logged.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

import paa.config as paa_config
from paa.config import (
    CHAT_MODEL_ENV_KEY,
    Settings,
    get_settings,
    reset_dotenv_cache,
    reset_settings_cache,
    resolve_chat_model,
    resolved_env_or_dotenv,
    set_env_key,
)
from paa.models.base import ModelTier
from paa.models.ollama_provider import OllamaProvider
from paa.models.openai_compatible_provider import OpenAICompatibleProvider
from paa.models.registry import KNOWN_PROVIDERS, ProviderSpec

__all__ = [
    "ModelOption",
    "ProviderProbeResponse",
    "ProviderSummary",
    "ProviderUpsertRequest",
    "ProvidersCatalogResponse",
    "SelectModelRequest",
    "SelectModelResponse",
    "list_providers_and_models",
    "probe_provider",
    "remove_provider",
    "select_active_model",
    "upsert_provider",
]

_SLUG_RE = re.compile(r"^[a-z0-9_-]+$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DEFAULT_PROVIDERS_FILENAME = "providers.json"
_PROBE_TIMEOUT_SECONDS = 5.0
_LOCAL_PROBE_TIMEOUT_SECONDS = 1.5

ProviderUpsertKind = Literal["openai_compat", "anthropic", "google", "ollama", "builtin"]


class ModelOption(BaseModel):
    """One selectable model belonging to a configured provider."""

    provider_id: str
    model_id: str
    display_name: str
    active: bool = False
    local: bool = False


class ProviderSummary(BaseModel):
    """Metadata view of one built-in or custom provider (never includes secrets)."""

    id: str
    name: str
    kind: str
    configured: bool
    has_key: bool
    env_var: str | None
    base_url: str | None
    is_custom: bool
    reachable: bool | None = None
    models: list[str]
    default_model: str | None = None


class ProvidersCatalogResponse(BaseModel):
    """Full provider inventory plus models from configured providers only."""

    providers: list[ProviderSummary]
    available_models: list[ModelOption]
    active_provider: str | None
    active_model: str | None


class ProviderUpsertRequest(BaseModel):
    """Create or update a provider. ``api_key`` is routed strictly to ``.env``."""

    id: str
    name: str | None = None
    kind: ProviderUpsertKind = "openai_compat"
    api_key: str | None = None
    env_var: str | None = None
    base_url: str | None = None
    default_model: str | None = None
    models: list[str] = Field(default_factory=list)


class ProviderProbeResponse(BaseModel):
    """Result of a live reachability and model-listing probe."""

    provider_id: str
    reachable: bool
    latency_ms: float
    models: list[str]
    error: str | None = None


class SelectModelRequest(BaseModel):
    """Switch the active chat model (and optionally persist to ``.env``)."""

    provider_id: str
    model_id: str
    persist: bool = True


class SelectModelResponse(BaseModel):
    """Confirmed active chat model selection."""

    active_provider: str
    active_model: str
    persisted: bool


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _normalize_slug(raw_id: str) -> str:
    slug = raw_id.strip().lower()
    if not slug or not _SLUG_RE.match(slug):
        raise ValueError(
            f"invalid provider id {raw_id!r}; must match [a-z0-9_-]+"
        )
    return slug


def _target_env_path(env_path: Path | None) -> Path:
    return env_path if env_path is not None else (Path.cwd() / ".env")


def _canonical_builtin_specs() -> dict[str, ProviderSpec]:
    specs: dict[str, ProviderSpec] = {}
    for spec in KNOWN_PROVIDERS.values():
        specs.setdefault(spec.name, spec)
    return specs


def _descriptors_path(settings: Settings, *, for_write: bool = False) -> Path | None:
    raw = settings.models.provider_descriptors_file.strip()
    if raw:
        return Path(raw)
    if for_write:
        return settings.home / _DEFAULT_PROVIDERS_FILENAME
    return None


def _load_custom_providers(settings: Settings) -> dict[str, dict[str, Any]]:
    """Read custom provider metadata records from ``provider_descriptors_file``."""
    path = _descriptors_path(settings, for_write=False)
    if path is None or not path.is_file():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

    items: list[Any]
    if isinstance(document, dict) and isinstance(document.get("providers"), list):
        items = document["providers"]
    elif isinstance(document, dict) and isinstance(document.get("descriptors"), list):
        items = document["descriptors"]
    elif isinstance(document, list):
        items = document
    elif isinstance(document, dict) and (document.get("id") or document.get("provider_id")):
        items = [document]
    else:
        return {}

    records: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id") or item.get("provider_id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            continue
        slug = raw_id.strip().lower()
        if not _SLUG_RE.match(slug):
            continue
        records[slug] = {
            "id": slug,
            "name": str(item.get("name") or item.get("display_name") or slug),
            "kind": str(item.get("kind") or "openai_compat"),
            "base_url": _optional_str(item.get("base_url")),
            "env_var": _extract_env_var(item),
            "default_model": _optional_str(item.get("default_model")),
            "models": _normalize_model_list(
                item.get("models") or item.get("model_ids"),
                _optional_str(item.get("default_model")),
            ),
        }
    return records


def _extract_env_var(item: dict[str, Any]) -> str | None:
    env_var = _optional_str(item.get("env_var"))
    if env_var:
        return env_var
    secret_names = item.get("credential_secret_names")
    if isinstance(secret_names, list) and secret_names:
        first = secret_names[0]
        if isinstance(first, str) and first.strip():
            return first.strip()
    return None


def _optional_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return None


def _normalize_model_list(raw: Any, default_model: str | None) -> list[str]:
    models: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                cleaned = item.strip()
                if cleaned and cleaned not in models:
                    models.append(cleaned)
    if default_model and default_model not in models:
        models.insert(0, default_model)
    return models


def _write_custom_providers(path: Path, records: dict[str, dict[str, Any]]) -> None:
    """Atomically write non-secret custom provider metadata JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "providers": [
            {
                "id": rec["id"],
                "name": rec["name"],
                "kind": rec["kind"],
                "base_url": rec["base_url"],
                "env_var": rec["env_var"],
                "default_model": rec["default_model"],
                "models": list(rec["models"]),
            }
            for rec in sorted(records.values(), key=lambda r: str(r["id"]))
        ]
    }
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    mode = stat.S_IMODE(path.stat().st_mode) if path.is_file() else 0o600
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            fd = -1
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if fd >= 0:
            os.close(fd)
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()


def _unset_env_key(path: Path, key: str) -> bool:
    """Remove ``KEY=...`` from ``path`` atomically, preferring ``config.unset_env_key``."""
    config_unset = getattr(paa_config, "unset_env_key", None)
    if callable(config_unset):
        result = config_unset(path, key)
        return bool(result)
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
    mode = stat.S_IMODE(path.stat().st_mode)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            fd = -1
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if fd >= 0:
            os.close(fd)
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
    return True


def _resolve_active(
    settings: Settings,
    provider_ids: set[str],
) -> tuple[str | None, str | None]:
    chat_model, _source = resolve_chat_model(None, settings.chat, settings.models)
    if "/" in chat_model:
        prefix, rest = chat_model.split("/", 1)
        lowered = prefix.strip().lower()
        if lowered in KNOWN_PROVIDERS:
            return KNOWN_PROVIDERS[lowered].name, rest
        if lowered in provider_ids:
            return lowered, rest
    lowered_full = chat_model.strip().lower()
    if lowered_full in KNOWN_PROVIDERS:
        spec = KNOWN_PROVIDERS[lowered_full]
        default = (
            settings.models.local_model
            if spec.name == settings.models.local_provider
            else spec.default_model
        )
        return spec.name, default
    if lowered_full in provider_ids:
        return lowered_full, None
    local_id = settings.models.local_provider.strip().lower()
    return (local_id if local_id in provider_ids else None), chat_model


def _probe_local_sync(spec: ProviderSpec, settings: Settings) -> bool:
    if spec.name == "echo":
        return True
    base = (
        settings.models.local_base_url
        if spec.name == settings.models.local_provider and settings.models.local_base_url
        else spec.default_base_url
    )
    if not base:
        return False
    models_path = "/api/tags" if spec.kind == "ollama" else spec.models_path
    url = f"{base.rstrip('/')}{models_path}"
    try:
        response = httpx.get(url, timeout=_LOCAL_PROBE_TIMEOUT_SECONDS)
    except Exception:
        return False
    return response.status_code == 200


def _derive_env_var(slug: str, explicit: str | None, spec: ProviderSpec | None) -> str | None:
    if explicit is not None and explicit.strip():
        candidate = explicit.strip()
        if not _ENV_KEY_RE.match(candidate):
            raise ValueError(f"invalid env var name {candidate!r}")
        return candidate
    if spec is not None and spec.api_key_env:
        return spec.api_key_env[0]
    return f"{slug.upper().replace('-', '_')}_API_KEY"


def _is_local_provider(provider_id: str, custom_records: dict[str, dict[str, Any]]) -> bool:
    specs = _canonical_builtin_specs()
    if provider_id in specs:
        return specs[provider_id].is_local
    rec = custom_records.get(provider_id)
    if rec is not None:
        return bool(rec["kind"] == "ollama")
    return False


# ---------------------------------------------------------------------------
# Public CRUD & discovery API
# ---------------------------------------------------------------------------


def list_providers_and_models(
    settings: Settings | None = None,
    *,
    probe_local: bool = False,
) -> ProvidersCatalogResponse:
    """List built-in and custom providers plus models from configured ones only."""
    cfg = settings if settings is not None else get_settings()
    builtins = _canonical_builtin_specs()
    customs = _load_custom_providers(cfg)

    all_ids = set(builtins.keys()) | set(customs.keys())
    active_provider, active_model = _resolve_active(cfg, all_ids)

    providers: list[ProviderSummary] = []
    available_models: list[ModelOption] = []

    for name in sorted(builtins):
        spec = builtins[name]
        env_var = spec.api_key_env[0] if spec.api_key_env else None
        has_key = bool(spec.resolved_api_key()) if spec.api_key_env else False
        base_url = (
            cfg.models.local_base_url
            if spec.is_local and spec.name == cfg.models.local_provider
            else spec.default_base_url
        )
        reachable: bool | None = None
        if spec.is_local and probe_local:
            reachable = _probe_local_sync(spec, cfg)

        if spec.name == "echo":
            configured = True
        elif spec.api_key_env:
            configured = has_key
        else:
            configured = (
                reachable is True
                if probe_local
                else (spec.name == cfg.models.local_provider)
            )

        models = [spec.default_model]
        if spec.name == cfg.models.local_provider and cfg.models.local_model not in models:
            models.insert(0, cfg.models.local_model)

        summary = ProviderSummary(
            id=spec.name,
            name=spec.name,
            kind=spec.kind,
            configured=configured,
            has_key=has_key,
            env_var=env_var,
            base_url=base_url,
            is_custom=False,
            reachable=reachable,
            models=models,
            default_model=spec.default_model,
        )
        providers.append(summary)
        if configured:
            for model_id in models:
                available_models.append(
                    ModelOption(
                        provider_id=spec.name,
                        model_id=model_id,
                        display_name=f"{spec.name} / {model_id}",
                        active=(spec.name == active_provider and model_id == active_model),
                        local=spec.is_local,
                    )
                )

    for slug in sorted(customs):
        if slug in builtins:
            continue
        rec = customs[slug]
        env_var = rec["env_var"]
        has_key = bool(resolved_env_or_dotenv(env_var)) if env_var else False
        configured = has_key if env_var else bool(rec["base_url"])
        models = list(rec["models"])
        default_model = rec["default_model"]
        if default_model and default_model not in models:
            models.insert(0, default_model)

        summary = ProviderSummary(
            id=slug,
            name=rec["name"],
            kind=rec["kind"],
            configured=configured,
            has_key=has_key,
            env_var=env_var,
            base_url=rec["base_url"],
            is_custom=True,
            reachable=None,
            models=models,
            default_model=default_model,
        )
        providers.append(summary)
        if configured:
            is_local = rec["kind"] == "ollama"
            for model_id in models:
                available_models.append(
                    ModelOption(
                        provider_id=slug,
                        model_id=model_id,
                        display_name=f"{rec['name']} / {model_id}",
                        active=(slug == active_provider and model_id == active_model),
                        local=is_local,
                    )
                )

    return ProvidersCatalogResponse(
        providers=providers,
        available_models=available_models,
        active_provider=active_provider,
        active_model=active_model,
    )


def upsert_provider(
    req: ProviderUpsertRequest,
    *,
    settings: Settings | None = None,
    env_path: Path | None = None,
) -> ProviderSummary:
    """Create or update a provider, writing secrets strictly to ``.env``."""
    cfg = settings if settings is not None else get_settings()
    slug = _normalize_slug(req.id)
    target_env = _target_env_path(env_path)
    builtins = _canonical_builtin_specs()
    spec = builtins.get(slug)

    env_var: str | None
    if spec is not None:
        env_var = _derive_env_var(slug, req.env_var, spec)
    elif req.env_var is not None or (req.api_key is not None and req.api_key.strip()):
        env_var = _derive_env_var(slug, req.env_var, None)
    else:
        env_var = None

    if req.api_key is not None and req.api_key.strip() and env_var is not None:
        set_env_key(target_env, env_var, req.api_key.strip())

    if spec is None:
        desc_path = _descriptors_path(cfg, for_write=True)
        assert desc_path is not None
        customs = _load_custom_providers(cfg)
        existing = customs.get(slug, {})
        default_model = _optional_str(req.default_model) or existing.get("default_model")
        models = _normalize_model_list(
            req.models or existing.get("models") or [],
            default_model,
        )
        customs[slug] = {
            "id": slug,
            "name": _optional_str(req.name) or existing.get("name") or slug,
            "kind": req.kind,
            "base_url": _optional_str(req.base_url) or existing.get("base_url"),
            "env_var": env_var if env_var is not None else existing.get("env_var"),
            "default_model": default_model,
            "models": models,
        }
        _write_custom_providers(desc_path, customs)
        if not cfg.models.provider_descriptors_file.strip():
            set_env_key(target_env, "PAA_MODELS__PROVIDER_DESCRIPTORS_FILE", str(desc_path))

    reset_dotenv_cache()
    reset_settings_cache()

    refreshed_cfg = cfg
    if not cfg.models.provider_descriptors_file.strip() and spec is None:
        desc_path = _descriptors_path(cfg, for_write=True)
        if desc_path is not None:
            refreshed_models = cfg.models.model_copy(
                update={"provider_descriptors_file": str(desc_path)}
            )
            refreshed_cfg = cfg.model_copy(update={"models": refreshed_models})

    catalog = list_providers_and_models(refreshed_cfg)
    for item in catalog.providers:
        if item.id == slug:
            return item
    raise RuntimeError(f"failed to reload provider {slug!r} after upsert")


def remove_provider(
    provider_id: str,
    *,
    settings: Settings | None = None,
    env_path: Path | None = None,
) -> bool:
    """Remove a custom provider descriptor and/or clear a provider's API key from ``.env``."""
    cfg = settings if settings is not None else get_settings()
    slug = _normalize_slug(provider_id)
    target_env = _target_env_path(env_path)
    builtins = _canonical_builtin_specs()
    removed = False

    desc_path = _descriptors_path(cfg, for_write=False)
    if desc_path is not None and desc_path.is_file():
        customs = _load_custom_providers(cfg)
        entry = customs.pop(slug, None)
        if entry is not None:
            _write_custom_providers(desc_path, customs)
            removed = True
            env_var = entry.get("env_var")
            if isinstance(env_var, str) and env_var:
                _unset_env_key(target_env, env_var)

    spec = builtins.get(slug)
    if spec is not None:
        for key in spec.api_key_env:
            if _unset_env_key(target_env, key):
                removed = True

    reset_dotenv_cache()
    reset_settings_cache()
    return removed


def select_active_model(
    req: SelectModelRequest,
    *,
    settings: Settings | None = None,
    env_path: Path | None = None,
) -> SelectModelResponse:
    """Validate that ``provider_id`` is configured and select ``model_id``."""
    cfg = settings if settings is not None else get_settings()
    slug = _normalize_slug(req.provider_id)
    model_id = req.model_id.strip()
    if not model_id:
        raise ValueError("model_id must be non-empty")

    catalog = list_providers_and_models(cfg)
    provider = next((p for p in catalog.providers if p.id == slug), None)
    if provider is None or not provider.configured:
        raise ValueError(f"provider {slug!r} is not configured")

    if req.persist:
        target_env = _target_env_path(env_path)
        set_env_key(target_env, CHAT_MODEL_ENV_KEY, f"{slug}/{model_id}")
        customs = _load_custom_providers(cfg)
        if _is_local_provider(slug, customs):
            set_env_key(target_env, "PAA_MODELS__LOCAL_PROVIDER", slug)
            set_env_key(target_env, "PAA_MODELS__LOCAL_MODEL", model_id)
        else:
            set_env_key(target_env, "PAA_MODELS__ESCALATION_PROVIDER", slug)
            set_env_key(target_env, "PAA_MODELS__ESCALATION_MODEL", model_id)
        reset_dotenv_cache()
        reset_settings_cache()

    return SelectModelResponse(
        active_provider=slug,
        active_model=model_id,
        persisted=req.persist,
    )


async def probe_provider(
    provider_id: str,
    *,
    settings: Settings | None = None,
) -> ProviderProbeResponse:
    """Probe a provider's reachability and discover live model IDs."""
    cfg = settings if settings is not None else get_settings()
    slug = _normalize_slug(provider_id)
    builtins = _canonical_builtin_specs()
    customs = _load_custom_providers(cfg)

    started = time.perf_counter()
    if slug == "echo":
        return ProviderProbeResponse(
            provider_id="echo",
            reachable=True,
            latency_ms=0.0,
            models=["echo-1"],
        )

    spec = builtins.get(slug)
    if spec is not None:
        return await _probe_builtin(spec, cfg, started)

    rec = customs.get(slug)
    if rec is not None:
        return await _probe_custom(slug, rec, started)

    return ProviderProbeResponse(
        provider_id=slug,
        reachable=False,
        latency_ms=0.0,
        models=[],
        error=f"unknown provider {slug!r}",
    )


async def _probe_builtin(
    spec: ProviderSpec,
    cfg: Settings,
    started: float,
) -> ProviderProbeResponse:
    base_url = (
        cfg.models.local_base_url
        if spec.is_local and spec.name == cfg.models.local_provider
        else spec.default_base_url
    )
    if not base_url:
        return ProviderProbeResponse(
            provider_id=spec.name,
            reachable=False,
            latency_ms=0.0,
            models=[],
            error="no base_url configured",
        )
    try:
        if spec.kind == "ollama":
            ollama = OllamaProvider(spec.default_model, base_url=base_url)
            try:
                models = await ollama.list_models()
                reachable = bool(models) or await ollama.healthcheck()
            finally:
                await ollama.aclose()
            return ProviderProbeResponse(
                provider_id=spec.name,
                reachable=reachable,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                models=models,
                error=None if reachable else "unreachable",
            )

        if spec.kind == "openai":
            extra_query = f"api-version={spec.api_version}" if spec.api_version else None
            provider = OpenAICompatibleProvider(
                spec.default_model,
                base_url=base_url,
                api_key_env=spec.api_key_env,
                tier=ModelTier.LOCAL if spec.is_local else ModelTier.FRONTIER,
                name=spec.name,
                chat_path=spec.chat_path,
                models_path=spec.models_path,
                auth_header=spec.auth_header,
                auth_scheme=spec.auth_scheme,
                extra_query=extra_query,
                no_models_listing=spec.no_models_listing,
            )
            try:
                models = await provider.list_models()
                reachable = bool(models) or await provider.healthcheck()
            finally:
                await provider.aclose()
            return ProviderProbeResponse(
                provider_id=spec.name,
                reachable=reachable,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                models=models,
                error=None if reachable else "unreachable",
            )

        return await _probe_generic_http(
            spec.name,
            base_url,
            spec.api_key_env[0] if spec.api_key_env else None,
            started,
        )
    except Exception as exc:
        return ProviderProbeResponse(
            provider_id=spec.name,
            reachable=False,
            latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            models=[],
            error=str(exc),
        )


async def _probe_custom(
    slug: str,
    rec: dict[str, Any],
    started: float,
) -> ProviderProbeResponse:
    base_url = rec.get("base_url")
    if not isinstance(base_url, str) or not base_url:
        return ProviderProbeResponse(
            provider_id=slug,
            reachable=False,
            latency_ms=0.0,
            models=[],
            error="no base_url configured",
        )
    env_var = rec.get("env_var")
    key_envs: tuple[str, ...] = (env_var,) if isinstance(env_var, str) and env_var else ()
    kind = rec.get("kind")
    try:
        if kind == "ollama":
            ollama = OllamaProvider(rec.get("default_model") or "local-model", base_url=base_url)
            try:
                models = await ollama.list_models()
                reachable = bool(models) or await ollama.healthcheck()
            finally:
                await ollama.aclose()
            return ProviderProbeResponse(
                provider_id=slug,
                reachable=reachable,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                models=models,
                error=None if reachable else "unreachable",
            )

        provider = OpenAICompatibleProvider(
            rec.get("default_model") or "local-model",
            base_url=base_url,
            api_key_env=key_envs,
            tier=ModelTier.FRONTIER if key_envs else ModelTier.LOCAL,
            name=slug,
        )
        try:
            models = await provider.list_models()
            reachable = bool(models) or await provider.healthcheck()
        finally:
            await provider.aclose()
        return ProviderProbeResponse(
            provider_id=slug,
            reachable=reachable,
            latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            models=models,
            error=None if reachable else "unreachable",
        )
    except Exception as exc:
        return ProviderProbeResponse(
            provider_id=slug,
            reachable=False,
            latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            models=[],
            error=str(exc),
        )


async def _probe_generic_http(
    provider_id: str,
    base_url: str,
    env_var: str | None,
    started: float,
) -> ProviderProbeResponse:
    headers: dict[str, str] = {}
    if env_var:
        api_key = resolved_env_or_dotenv(env_var)
        if api_key:
            headers["authorization"] = f"Bearer {api_key}"
    async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT_SECONDS) as client:
        response = await client.get(f"{base_url.rstrip('/')}/models", headers=headers)
    reachable = response.status_code == 200
    models: list[str] = []
    if reachable:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            raw_items = payload.get("data") or payload.get("models")
            if isinstance(raw_items, list):
                ids = {
                    str(item["id"]).strip()
                    for item in raw_items
                    if (
                        isinstance(item, dict)
                        and isinstance(item.get("id"), str)
                        and item["id"].strip()
                    )
                }
                models = sorted(ids)
    return ProviderProbeResponse(
        provider_id=provider_id,
        reachable=reachable,
        latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
        models=models,
        error=None if reachable else f"HTTP {response.status_code}",
    )

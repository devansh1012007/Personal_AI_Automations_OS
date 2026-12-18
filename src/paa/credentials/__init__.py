"""Credential handling for connector processes — ROADMAP H2.5 v0.

The broker (:mod:`paa.credentials.broker`) is a pure library: it takes no
ledger, no journal, and performs no logging. Callers release scoped
credentials to named consumers, inject the env-var-safe dict into a child
process environment, and journal :func:`paa.credentials.redacted_release`
— the config file and the credential files hold no shared state, per
ADR-0062 §5 ("credentials never touch the engineer").
"""

from __future__ import annotations

from paa.credentials.broker import (
    REDACTED_MASK,
    REFUSAL_VOCABULARY,
    Broker,
    Credential,
    CredentialError,
    CredentialStore,
    env_key,
    redact,
    redacted_release,
)

__all__ = [
    "REDACTED_MASK",
    "REFUSAL_VOCABULARY",
    "Broker",
    "Credential",
    "CredentialError",
    "CredentialStore",
    "env_key",
    "redact",
    "redacted_release",
]

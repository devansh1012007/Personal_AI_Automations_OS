"""The credential broker v0 — file-backed store, scoped releases, redaction.

Every test here holds one of the module's numbered invariants: 0600 at
rest (a widened file is tampering, refused unread), scope containment as
the only release door, the fixed-length redaction mask, the env-var-safe
release shape, and the line the module asserts in its own docstring —
the broker never takes a ledger or journal, and no value ever reaches a
repr, a str, a key, or an error detail.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import stat
from pathlib import Path

import pytest

import paa.credentials.broker as broker_module
from paa.credentials import (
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

VALUE = "ghp_super_secret_value_0123456789abcdef"
NAME = "github_token"


@pytest.fixture
def store(tmp_path: Path) -> CredentialStore:
    return CredentialStore(tmp_path / "paa_home")


@pytest.fixture
def broker(store: CredentialStore) -> Broker:
    return Broker(store)


def _reason(exc: CredentialError) -> str:
    reason = exc.details.get("reason")
    assert isinstance(reason, str)
    assert reason in REFUSAL_VOCABULARY
    return reason


# ---------------------------------------------------------------------------
# Store round trip
# ---------------------------------------------------------------------------


class TestStoreRoundTrip:
    def test_put_get_delete_round_trip(self, store: CredentialStore) -> None:
        store.put(NAME, VALUE, ["repo.read", "repo.write"])
        credential = store.get(NAME)
        assert isinstance(credential, Credential)
        assert credential.name == NAME
        assert credential.value == VALUE
        assert credential.scopes == frozenset({"repo.read", "repo.write"})

        assert store.list_names() == (NAME,)
        store.delete(NAME)
        assert store.list_names() == ()
        with pytest.raises(CredentialError) as excinfo:
            store.get(NAME)
        assert _reason(excinfo.value) == "CREDENTIAL_NOT_FOUND"

    def test_delete_of_a_missing_name_refuses(self, store: CredentialStore) -> None:
        with pytest.raises(CredentialError) as excinfo:
            store.delete("absent")
        assert _reason(excinfo.value) == "CREDENTIAL_NOT_FOUND"

    def test_list_names_is_sorted_and_names_only(self, store: CredentialStore) -> None:
        store.put("b_token", "v2", [])
        store.put("a_token", "v1", [])
        assert store.list_names() == ("a_token", "b_token")
        # The listing carries names, never values.
        assert VALUE not in str(store.list_names())

    def test_names_are_single_filename_segments(self, store: CredentialStore) -> None:
        for bad in ("../escape", "with/slash", "", ".hidden"):
            with pytest.raises(CredentialError) as excinfo:
                store.put(bad, "v", [])
            assert _reason(excinfo.value) == "CREDENTIAL_NAME_INVALID"
        # Nothing was written outside the credentials root either.
        assert store.list_names() == ()

    def test_empty_value_and_blank_scopes_refuse(self, store: CredentialStore) -> None:
        with pytest.raises(CredentialError) as excinfo:
            store.put(NAME, "   ", ["repo.read"])
        assert _reason(excinfo.value) == "CREDENTIAL_VALUE_REQUIRED"
        with pytest.raises(CredentialError) as excinfo:
            store.put(NAME, "v", ["repo.read", "  "])
        assert _reason(excinfo.value) == "SCOPE_INVALID"


# ---------------------------------------------------------------------------
# 0600 at rest — invariant 2
# ---------------------------------------------------------------------------


class TestModeEnforcement:
    def test_put_writes_mode_0600(self, store: CredentialStore) -> None:
        store.put(NAME, VALUE, ["repo.read"])
        path = store.root / f"{NAME}.json"
        assert path.is_file()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(store.root.stat().st_mode) == 0o700

    def test_a_widened_file_is_refused_unread(self, store: CredentialStore) -> None:
        store.put(NAME, VALUE, ["repo.read"])
        path = store.root / f"{NAME}.json"
        os.chmod(path, 0o644)
        with pytest.raises(CredentialError) as excinfo:
            store.get(NAME)
        assert _reason(excinfo.value) == "CREDENTIAL_FILE_MODE"
        assert excinfo.value.details["expected"] == oct(0o600)
        assert excinfo.value.details["actual"] == oct(0o644)

    def test_the_next_write_re_tightens_a_widened_file(
        self, store: CredentialStore
    ) -> None:
        store.put(NAME, VALUE, ["repo.read"])
        path = store.root / f"{NAME}.json"
        os.chmod(path, 0o666)
        store.put(NAME, VALUE, ["repo.read"])  # overwrite re-enforces the mode
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert store.get(NAME).value == VALUE

    def test_a_symlinked_credential_file_is_refused(
        self, store: CredentialStore, tmp_path: Path
    ) -> None:
        store.put(NAME, VALUE, ["repo.read"])
        path = store.root / f"{NAME}.json"
        outside = tmp_path / "elsewhere.json"
        outside.write_text("{}", encoding="utf-8")
        path.unlink()
        path.symlink_to(outside)
        with pytest.raises(CredentialError) as excinfo:
            store.get(NAME)
        assert _reason(excinfo.value) == "CREDENTIAL_FILE_CORRUPT"

    def test_release_refuses_a_widened_file_too(
        self, broker: Broker, store: CredentialStore
    ) -> None:
        store.put(NAME, VALUE, ["repo.read"])
        os.chmod(store.root / f"{NAME}.json", 0o640)
        with pytest.raises(CredentialError) as excinfo:
            broker.release("connector:calendar-read", NAME, ["repo.read"])
        assert _reason(excinfo.value) == "CREDENTIAL_FILE_MODE"


# ---------------------------------------------------------------------------
# Scope containment — invariant 3
# ---------------------------------------------------------------------------


class TestScopeContainment:
    def test_a_subset_release_grants(self, broker: Broker, store: CredentialStore) -> None:
        store.put(NAME, VALUE, ["calendar.read", "drive.read"])
        release = broker.release("connector:calendar-read", NAME, ["calendar.read"])
        assert release == {env_key(NAME): VALUE}

    def test_an_empty_request_is_a_subset(self, broker: Broker, store: CredentialStore) -> None:
        store.put(NAME, VALUE, ["calendar.read"])
        release = broker.release("connector:calendar-read", NAME)
        assert release == {env_key(NAME): VALUE}

    def test_scope_exceeded_refuses_with_the_arithmetic(
        self, broker: Broker, store: CredentialStore
    ) -> None:
        store.put(NAME, VALUE, ["calendar.read"])
        with pytest.raises(CredentialError) as excinfo:
            broker.release("connector:calendar-read", NAME, ["calendar.read", "gmail.send"])
        error = excinfo.value
        assert _reason(error) == "SCOPE_EXCEEDED"
        assert error.details["consumer"] == "connector:calendar-read"
        assert error.details["missing_scopes"] == ["gmail.send"]
        # The refusal names the arithmetic, never the value.
        assert VALUE not in str(error)

    def test_an_anonymous_consumer_refuses(self, broker: Broker, store: CredentialStore) -> None:
        store.put(NAME, VALUE, ["calendar.read"])
        with pytest.raises(CredentialError) as excinfo:
            broker.release("   ", NAME, [])
        assert _reason(excinfo.value) == "CONSUMER_REQUIRED"


# ---------------------------------------------------------------------------
# The release shape — invariant 5
# ---------------------------------------------------------------------------


class TestReleaseShape:
    def test_release_is_an_env_var_safe_dict(self, broker: Broker, store: CredentialStore) -> None:
        store.put(NAME, VALUE, ["calendar.read"])
        release = broker.release("connector:calendar-read", NAME, ["calendar.read"])
        assert list(release) == [env_key(NAME)]
        assert re.fullmatch(r"[A-Z_][A-Z0-9_]*", env_key(NAME))
        # The caller's injection shape: one spread into the child env.
        child_env = {**os.environ, **release}
        assert child_env[env_key(NAME)] == VALUE

    def test_no_value_ever_appears_in_a_key_or_a_broker_repr(
        self, broker: Broker, store: CredentialStore
    ) -> None:
        store.put(NAME, VALUE, ["calendar.read"])
        release = broker.release("connector:calendar-read", NAME, ["calendar.read"])
        assert all(VALUE not in key for key in release)
        assert VALUE not in repr(broker)
        assert VALUE not in str(broker)
        credential = store.get(NAME)
        assert VALUE not in repr(credential)
        assert VALUE not in str(credential)
        assert redact(VALUE) in repr(credential)

    def test_redacted_release_is_the_journal_safe_form(
        self, broker: Broker, store: CredentialStore
    ) -> None:
        store.put(NAME, VALUE, ["calendar.read"])
        release = broker.release("connector:calendar-read", NAME, ["calendar.read"])
        journal_safe = redacted_release(release)
        assert list(journal_safe) == [env_key(NAME)]
        assert VALUE not in json.dumps(journal_safe)
        assert journal_safe[env_key(NAME)] == REDACTED_MASK


# ---------------------------------------------------------------------------
# Redaction — invariant 4
# ---------------------------------------------------------------------------


class TestRedaction:
    def test_the_mask_is_fixed_length_regardless_of_input(self) -> None:
        for value in ("", "a", "x" * 1_000, 42, None, object()):
            assert redact(value) == REDACTED_MASK
            assert len(redact(value)) == len(REDACTED_MASK)

    def test_the_mask_carries_no_content_or_length_hint(self) -> None:
        assert redact("short") == redact("x" * 999)
        assert redact("ghp_") != "ghp_"


# ---------------------------------------------------------------------------
# The never-a-ledger line — invariant 1
# ---------------------------------------------------------------------------


class TestPurity:
    def test_the_broker_takes_only_a_store(self) -> None:
        signature = inspect.signature(Broker.__init__)
        assert set(signature.parameters) == {"self", "store"}

    def test_the_module_imports_no_ledger_and_no_journal(self) -> None:
        source = inspect.getsource(broker_module)
        assert "from paa.ledger" not in source
        assert "import paa.ledger" not in source
        assert "from paa.pipelines" not in source
        assert "import paa.pipelines" not in source

    def test_the_docstring_asserts_the_never_ledger_line(self) -> None:
        assert broker_module.__doc__ is not None
        assert "NEVER takes a ledger or journal" in broker_module.__doc__

    def test_the_module_logs_nothing(self) -> None:
        source = inspect.getsource(broker_module)
        assert "structlog" not in source
        assert "import logging" not in source
        assert "getLogger" not in source
        assert "log." not in source

"""SecretBroker cipher selection: the persisted ``magic`` is the read path's truth.

The store file records which cipher sealed its entries. Selecting the backend
by probing ``cryptography``'s importability instead used to brick a whole store
the moment that availability changed — an XOR-sealed store reopened with the
package installed handed Fernet blobs it cannot open (and the reverse move
fails the XOR integrity tag), every ``get_secret`` raising one opaque
"stored secret could not be unsealed" error. These tests pin the rule: open
with the cipher the store says it was written with, keep it for new entries,
and refuse loudly when the recorded backend cannot be constructed.

The "package absent" side is forced deterministically by swapping the module's
``_FernetCipher`` for a constructor that raises ``ImportError`` — the exact
failure ``_build_cipher`` exists to translate — so the tests do not depend on
whether ``cryptography`` happens to be installed in the running environment.
"""

from __future__ import annotations

import importlib.util
import json
import stat
from pathlib import Path
from typing import Any

import pytest

from paa.core.errors import PaaError
from paa.core.types import Permission
from paa.skills import secrets as secrets_module
from paa.skills.secrets import _MAGIC_FERNET, _MAGIC_XOR, SecretBroker, SecretValue

_READ = frozenset({Permission.SECRET_READ})


class _NoFernet:
    """Stands in for ``cryptography`` being absent: constructing Fernet fails."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise ImportError("No module named 'cryptography.fernet'")


def _write_xor_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A store written while ``cryptography`` was (pretend-)absent."""
    monkeypatch.setattr(secrets_module, "_FernetCipher", _NoFernet)
    path = tmp_path / "secrets.json"
    broker = SecretBroker(path, passphrase="unit-passphrase")
    broker.put("API_KEY", "dev-only-value")
    monkeypatch.undo()
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["magic"] == _MAGIC_XOR  # the store records what sealed it
    return path


class TestCipherSelectionFollowsMagic:
    def test_xor_store_survives_cryptography_arriving(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The regression: an XOR store reopened with the package installed.

        Cipher selection used to ignore the persisted magic, so this reopen
        built a Fernet cipher against XOR-sealed entries and every read failed.
        The magic now decides: the store stays readable, in full.
        """
        path = _write_xor_store(tmp_path, monkeypatch)
        reopened = SecretBroker(path, passphrase="unit-passphrase")
        assert reopened.get_secret("API_KEY", granted=_READ, requester="test").reveal() == (
            "dev-only-value"
        )

    def test_reopened_xor_store_stays_xor_and_never_mixes_ciphers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The store's backend serves new entries too — one cipher per store."""
        path = _write_xor_store(tmp_path, monkeypatch)
        reopened = SecretBroker(path, passphrase="unit-passphrase")
        # The store's recorded backend, not the host's new capability.
        assert reopened.is_strongly_encrypted is False
        reopened.put("SECOND", "another-value")
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert raw["magic"] == _MAGIC_XOR
        assert reopened.get_secret("SECOND", granted=_READ, requester="test").reveal() == (
            "another-value"
        )
        assert reopened.get_secret("API_KEY", granted=_READ, requester="test").reveal() == (
            "dev-only-value"
        )

    @pytest.mark.skipif(
        importlib.util.find_spec("cryptography") is None,
        reason="these two tests pin the Fernet-preference path, which only "
        "exists when the optional 'cryptography' extra is installed; the "
        "XOR-only environments are covered by the other tests in this class",
    )
    def test_fernet_store_without_cryptography_refuses_loudly(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A Fernet store + missing package is the operator's problem, at open.

        Degrading to XOR here would be a silent guarantee that every read
        fails; the store refuses to open with a message naming the cause
        instead of failing later, per record, as unsealing errors.
        """
        path = tmp_path / "secrets.json"
        broker = SecretBroker(path, passphrase="unit-passphrase")
        broker.put("API_KEY", "strongly-sealed")
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert raw["magic"] == _MAGIC_FERNET

        monkeypatch.setattr(secrets_module, "_FernetCipher", _NoFernet)
        with pytest.raises(PaaError, match="cryptography"):
            SecretBroker(path, passphrase="unit-passphrase")

    @pytest.mark.skipif(
        importlib.util.find_spec("cryptography") is None,
        reason="pins the Fernet-preference path, which only exists when the "
        "optional 'cryptography' extra is installed",
    )
    def test_fresh_store_prefers_fernet_and_degrades_without_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A store with no history keeps the constructor-time preference."""
        fresh = SecretBroker(tmp_path / "fresh.json", passphrase="unit-passphrase")
        assert fresh.is_strongly_encrypted is True

        monkeypatch.setattr(secrets_module, "_FernetCipher", _NoFernet)
        degraded = SecretBroker(tmp_path / "degraded.json", passphrase="unit-passphrase")
        assert degraded.is_strongly_encrypted is False


class TestSecretValueEquality:
    """The handle's equality contract, at both boundaries where it broke.

    ``hmac.compare_digest`` refuses non-ASCII ``str``, so a credential with an
    umlaut or a typographic dash used to turn every equality check into a
    ``TypeError`` — the comparison is now over UTF-8 bytes. And because the
    hash is name-only, sibling equality has to include the name: objects that
    compare equal must hash equal, and the same value under different names is
    unequal and hash-distinct. A ``str`` comparison stays value-only — it is a
    guess, not a sibling handle.
    """

    def test_non_ascii_values_compare_without_a_typeerror(self) -> None:
        umlaut = SecretValue("API_KEY", "pässwörd—dash")
        same = SecretValue("API_KEY", "pässwörd—dash")
        other = SecretValue("API_KEY", "a-different-value")

        assert umlaut == same
        assert umlaut != other
        # A guess string goes through the same byte comparison.
        assert (umlaut == "pässwörd—dash") is True
        assert (umlaut == "a-different-value") is False

    def test_sibling_equality_requires_the_name_and_the_hash_follows(self) -> None:
        a = SecretValue("A", "same-value")
        a_twin = SecretValue("A", "same-value")
        b = SecretValue("B", "same-value")

        assert a == a_twin
        assert a != b
        assert hash(a) == hash(a_twin), "objects that compare equal must hash equal"
        assert hash(a) != hash(b)
        # The value-only leg of the contract: a guess under any name matches.
        assert (a == "same-value") is True
        assert (b == "same-value") is True


class TestGeneratedKeyFilePermissions:
    """The auto-generated key file is 0600 from the instant it is created.

    The old ``write_text``-then-``chmod`` order exposed the credential-
    encryption key at the process umask (typically 0644) between the write and
    the restriction — any concurrent reader on a multi-user host could read
    the key in that window. The key is now created with ``os.open(..., 0600)``
    from the first instant; the ``chmod`` backstop stays for platforms that do
    not honour the mode argument. The pin neuters the backstop, so a mode that
    arrived with the *creation* is the only way this passes.
    """

    def test_the_generated_key_is_created_restricted_even_without_the_chmod_backstop(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAA_SECRET_PASSPHRASE", raising=False)
        monkeypatch.setattr(secrets_module, "_restrict_permissions", lambda path: None)

        path = tmp_path / "secrets.json"
        SecretBroker(path)

        key_file = path.with_suffix(".key")
        assert key_file.is_file()
        mode = stat.S_IMODE(key_file.stat().st_mode)
        assert mode == 0o600, f"the key file landed mode {oct(mode)}, not 0600"


class TestCorruptStoreGuards:
    """A corrupt store answers the designed PaaError, not a raw decode error.

    Two shapes escaped the guard as raw exceptions out of a constructor whose
    contract is to refuse loudly and precisely: valid JSON that is not an
    object (subscripting a list or a string raised ``TypeError``), and a salt
    that is not valid base64 (``binascii.Error`` — a ``ValueError`` — escaped
    the ``KeyError``-shaped guard that predates it).
    """

    def test_valid_json_that_is_not_an_object_refuses_as_paa_error(self, tmp_path: Path) -> None:
        path = tmp_path / "secrets.json"
        path.write_text('["a", "list"]', encoding="utf-8")

        with pytest.raises(PaaError, match="unreadable or corrupt"):
            SecretBroker(path, passphrase="unit-passphrase")

    def test_an_invalid_base64_salt_refuses_as_paa_error(self, tmp_path: Path) -> None:
        path = tmp_path / "secrets.json"
        raw = {"magic": _MAGIC_XOR, "salt": "!!!not-base64!!!"}
        path.write_text(json.dumps(raw), encoding="utf-8")

        with pytest.raises(PaaError, match="unreadable or corrupt"):
            SecretBroker(path, passphrase="unit-passphrase")


class TestHandleSystemCallBoundary:
    """The boundary method returns a dict for every failure ``get_secret`` has.

    A sandbox emits a JSON system call on its control channel and the host
    answers with a result dict — for *every* outcome the operation can have.
    ``handle_system_call`` used to convert two of the three exceptions into
    dicts and let the third (the deliberate "stored secret could not be
    unsealed" ``PaaError``) propagate, crashing the host loop on the one
    escape that a corrupt entry or cipher mismatch produces.
    """

    def test_an_unsealable_entry_comes_back_as_a_result_dict_not_a_raise(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "secrets.json"
        broker = SecretBroker(path, passphrase="unit-passphrase")
        broker.put("API_KEY", "dev-only-value")
        # Corrupt the recorded blob: no cipher can open it, so ``get_secret``
        # raises the designed PaaError.
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["entries"]["API_KEY"] = "***not-a-valid-blob***"
        path.write_text(json.dumps(raw), encoding="utf-8")
        reopened = SecretBroker(path, passphrase="unit-passphrase")

        result = reopened.handle_system_call(
            {"op": "get_secret", "name": "API_KEY"}, granted=_READ, requester="test"
        )

        assert result == {
            "ok": False,
            "error": "stored secret could not be unsealed",
            "secret_name": "API_KEY",
        }

    def test_a_healthy_entry_still_answers_ok_with_the_value_withheld(
        self, tmp_path: Path
    ) -> None:
        broker = SecretBroker(tmp_path / "secrets.json", passphrase="unit-passphrase")
        broker.put("API_KEY", "dev-only-value")

        result = broker.handle_system_call(
            {"op": "get_secret", "name": "API_KEY"}, granted=_READ, requester="test"
        )

        assert result["ok"] is True
        assert result["secret_name"] == "API_KEY"
        assert "value" not in result, "the credential must never cross the boundary"

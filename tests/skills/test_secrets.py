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
from pathlib import Path
from typing import Any

import pytest

from paa.core.errors import PaaError
from paa.core.types import Permission
from paa.skills import secrets as secrets_module
from paa.skills.secrets import _MAGIC_FERNET, _MAGIC_XOR, SecretBroker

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

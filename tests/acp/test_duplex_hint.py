"""``paa acp`` names the workaround when the backend cannot do duplex."""

from __future__ import annotations

from paa.cli.acp import _duplex_hint
from paa.core.errors import SandboxError


def test_a_duplex_refusal_names_the_env_var_and_the_tradeoff() -> None:
    refusal = SandboxError("duplex sessions are not implemented", duplex_unsupported=True)
    hint = _duplex_hint(refusal)
    assert hint is not None
    assert "PAA_SANDBOX__BACKEND=subprocess" in hint
    assert "weaker" in hint


def test_other_failures_get_no_hint() -> None:
    assert _duplex_hint(SandboxError("docker is down")) is None
    assert _duplex_hint(TimeoutError()) is None

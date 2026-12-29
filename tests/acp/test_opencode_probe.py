"""The OpenCode probe must not leak vendor output or pin a relative path (#290)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from paa.acp.opencode import resolve_opencode_acp_command
from paa.core.errors import PaaError
from paa.thread.harness import get_binding

SENTINEL = "SENTINEL-vendor-banner"

#: The registry row the resolver gates on — imported, not restated, so these
#: tests can never drift from the pin the thread harness actually enforces.
_VERIFIED_RANGE = get_binding("opencode").version_range

#: The banner the fake binary answers `--version` with: the row's `==X.Y.Z`
#: pin rendered as the `opencode X.Y.Z` line the probe parses, so a
#: re-verification that moves the pin moves this banner with it.
_PINNED_BANNER = f"opencode {_VERIFIED_RANGE.removeprefix('==')}"


def _fake_opencode(bin_dir: Path, banner: str, *, name: str = "opencode") -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / name
    script.write_text(f"#!/bin/sh\necho '{banner}'\n", encoding="utf-8")
    script.chmod(0o755)
    return script


def test_an_unparseable_banner_is_not_copied_into_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_opencode(tmp_path / "bin", f"{SENTINEL} no version here")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    with pytest.raises(PaaError) as refused:
        resolve_opencode_acp_command()

    assert SENTINEL not in repr(refused.value.details)
    assert SENTINEL not in str(refused.value)


def test_a_mismatched_banner_is_not_copied_into_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The out-of-range refusal reports the banner's length, never its bytes.

    This is the refusal every operator of a wrong-version build actually
    hits, so the sentinel guard the unparseable refusal got covers it too.
    """
    banner = f"{SENTINEL} opencode v3.0.0"
    _fake_opencode(tmp_path / "bin", banner)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    with pytest.raises(PaaError, match="outside the verified ACP adapter range") as refused:
        resolve_opencode_acp_command()

    assert SENTINEL not in repr(refused.value.details)
    assert SENTINEL not in str(refused.value)
    assert refused.value.details["output_chars"] == len(banner)


def test_the_returned_command_is_the_real_path_the_probe_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A successful probe returns the real file, not a PATH link (#290).

    The banner is in the pinned range and the acp subcommand exits 0, so the
    probe completes and returns the argv it verified.
    """
    real = _fake_opencode(tmp_path / "vendor", _PINNED_BANNER, name="opencode-real")
    link_dir = tmp_path / "bin"
    link_dir.mkdir()
    (link_dir / "opencode").symlink_to(real)
    monkeypatch.setenv("PATH", str(link_dir))

    command = resolve_opencode_acp_command()

    assert command[1] == "acp"
    assert os.path.isabs(command[0])
    assert command[0] == os.path.realpath(real)

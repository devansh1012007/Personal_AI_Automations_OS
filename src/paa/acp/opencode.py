"""OpenCode's native ACP entrypoint, distinct from its one-shot CLI.

The adapter validates the installed binary against the vendor facts recorded
in the thread harness registry, then returns the argv consumed by PAA's
general ACP client. Permission, file-read, session, cancellation and ledger
semantics remain in :mod:`paa.acp.client`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

from paa.core.errors import PaaError
from paa.evals.harnesses import version_in_range
from paa.thread.harness import get_binding

__all__ = ["resolve_opencode_acp_command"]


def resolve_opencode_acp_command(
    binary_name: str = "opencode", *, timeout_seconds: float = 5.0
) -> tuple[str, ...]:
    """Resolve the installed OpenCode ACP server after checking pinned facts.

    The probe uses a temporary HOME and a minimal environment. It does not
    inherit provider credentials, modify operator configuration or launch an
    agent session. The actual ACP session is started later by AcpClient.
    """
    binary = shutil.which(binary_name)
    if binary is None:
        raise PaaError(
            "OpenCode CLI is not on PATH; install the verified OpenCode build first",
            binary=binary_name,
        )

    binding = get_binding("opencode", require_verified=True)
    with tempfile.TemporaryDirectory(prefix="paa-opencode-probe-") as scratch:
        probe_env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": scratch,
            "XDG_CONFIG_HOME": scratch,
            "TMPDIR": scratch,
            "TEMP": scratch,
            "TMP": scratch,
        }
        for name in ("SYSTEMROOT", "WINDIR", "PATHEXT"):
            if value := os.environ.get(name):
                probe_env[name] = value

        try:
            # The binary is PATH-resolved; argv and flags are fixed, no shell or user input.
            version = subprocess.run(  # noqa: S603
                [binary, "--version"],
                cwd=scratch,
                env=probe_env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
            output = (version.stdout + "\\n" + version.stderr).strip()
            if version.returncode != 0 or not version_in_range(
                output, binding.version_range
            ):
                raise PaaError(
                    "installed OpenCode version does not match the verified ACP adapter",
                    expected=binding.version_range,
                    actual=output[:160],
                )

            help_result = subprocess.run(  # noqa: S603
                [binary, "acp", "--help"],
                cwd=scratch,
                env=probe_env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            raise PaaError(
                "OpenCode ACP capability probe failed",
                error_type=type(exc).__name__,
            ) from exc

        if help_result.returncode != 0:
            raise PaaError(
                "installed OpenCode does not expose the verified 'acp' subcommand",
                exit_code=help_result.returncode,
            )

    return (binary, "acp")

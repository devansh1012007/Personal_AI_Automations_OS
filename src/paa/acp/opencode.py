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
from paa.evals.harnesses import parse_reported_version, version_in_range
from paa.thread.harness import get_binding

__all__ = ["resolve_opencode_acp_command"]


def resolve_opencode_acp_command(
    binary_name: str = "opencode", *, timeout_seconds: float = 5.0
) -> tuple[str, ...]:
    """Resolve the installed OpenCode ACP server after checking pinned facts.

    The probe uses a temporary HOME and a minimal environment. It does not
    inherit provider credentials, modify operator configuration or launch an
    agent session. The actual ACP session is started later by AcpClient.

    The version gate keeps the thread harness registry's verified pin
    (ADR-0060 §5: vendor facts are re-verified per installed version before a
    pin moves), so an out-of-range OpenCode is refused *by name*: the message
    quotes the parser's own X.Y.Z match — the exact token the range was
    checked against, digits and dots by construction, so no bracket from a
    vendor banner can ride into the message — alongside the verified range
    and the install-the-verified-build remedy. A probe that exits nonzero,
    or a banner with no parseable triple, each get their own refusal rather
    than being folded into the mismatch; only a probe that cannot run at
    all stays the generic capability failure.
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
            # A real newline joins the two streams, the same join the thread
            # harness gate uses: a literal backslash-n here survives .strip(),
            # so the raw banner rode into the refusal's actual for every
            # operator of a mismatched build.
            output = (version.stdout + "\n" + version.stderr).strip()
            if version.returncode != 0:
                raise PaaError(
                    "OpenCode version probe exited unsuccessfully",
                    exit_code=version.returncode,
                )
            try:
                observed = parse_reported_version(output)
            except ValueError as exc:
                raise PaaError(
                    "installed OpenCode version probe returned no parseable version",
                    version_range=binding.version_range,
                    actual=output[:160],
                ) from exc
            if not version_in_range(observed, binding.version_range):
                message = (
                    f"installed OpenCode version {observed} is outside the "
                    f"verified ACP adapter range {binding.version_range}; "
                    "install the verified OpenCode build and retry"
                )
                raise PaaError(
                    message,
                    expected=binding.version_range,
                    observed=observed,
                    actual=output[:160],
                    hint=f"required version range: {binding.version_range}",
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

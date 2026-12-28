"""The droid launcher — the Factory CLI adapter (P5-A spike deliverable).

Repository DATA beside the other harnesses (``evals/harnesses/``), not an
importable part of the package: the registry's command factory locates it
with ``_harness_script`` and runs it as the sandbox's child (cwd IS the
workspace jail).

What the P5-A spike (2026-12-17) proved live, and what this launcher claims:

* PROVEN LIVE (evidence in ``docs/operations/2026-12-17-g1-evidence/`` and
  ``docs/agent-ops/archive/20261217-p5-integration-spikes/reports/P5A-DROID.md``):
  ``paa record run -- <droid> exec …`` wraps the process under a
  SandboxSession (subprocess backend), the observe bundle carries the T1
  facts (manifest deltas, git identity, the honest 11-item summary), and
  droid's authentication refusal surfaces truthfully (error_exit, exit 1).
  The ACP door boots: ``paa acp client -- <droid> acp`` completes the
  framing handshake and stops at droid's named auth gate.
* NOT proven live: droid tool calls routed through PAA's MCP policy proxy
  (the T2 surface). The wiring exists on both sides — droid's settings
  carry MCP servers, PAA ships ``paa record proxy`` — but verifying it
  needs an authenticated session (FACTORY_API_KEY or /login), which is the
  operator-gated part of the spike. The adapter therefore registers as
  UNMEDIATED / T1 today; the upgrade path is named in its known_bypasses,
  not hidden.

Steps, each a named refusal when it cannot (the claude-code precedent):

1. resolves the vendor binary — ``PAA_EVAL_HARNESS_BIN`` (repo-owned seam,
   must be an existing file) or the operator PATH; absent → exit 2;
2. reads the run markers — ``PAA_RECORD_RUN_DIR``; absent → exit 1;
3. reads the declared range — ``PAA_EVAL_HARNESS_RANGE``; absent → exit 2
   (never run ungated);
4. gates the vendor version (``droid --version``) — the probe's exit
   status is read BEFORE its banner (issue #264: a nonzero exit → exit 2,
   quoting the status — the native ACP resolver's own contract), then the
   version is parsed with the SAME grammar the registry validated;
   unparseable or outside → exit 2;
5. runs the vendor child — ``droid exec <prompt>`` with the operator's
   FACTORY_API_KEY passed through (the BYOK door the spike named) —
   forwards SIGTERM/SIGINT, waits a bounded grace, escalates to SIGKILL,
   exits with the child's status. Containment beyond that is the SANDBOX's
   job, the claude-code launcher's own sentence.

Run under the eval runner, never by hand. Exit codes: 0 clean, 1 the run
markers are missing, 2 any adapter-contract refusal, the vendor child's own
exit status otherwise (a signal-mapped 128+N when this launcher had to kill
it).
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from paa.evals.harnesses import version_in_range

# ==== VENDOR FACTS — ASSUMED where marked, SPIKE-VERIFIED where named ====
# External Factory CLI facts this repo does not own. The ones the spike
# observed live carry the evidence pointer; the rest are declared ASSUMED
# until an authed integration run verifies them.
VENDOR_BINARY_NAME = "droid"            # spike-verified (installed, ran)
VENDOR_VERSION_FLAG = "--version"       # spike-verified ("1.36.0")
VENDOR_EXEC_SUBCOMMAND = "exec"         # spike-verified (non-interactive mode)
VENDOR_API_KEY_ENV = "FACTORY_API_KEY"  # spike-verified (the named auth refusal)
# ASSUMED: the exec prompt is positional (droid --help prints
# "exec [options] [prompt]"); the spike's auth refusal fired before any
# prompt parsing, so this is a declared vendor fact, not an observed one.
VENDOR_PROMPT_POSITIONAL = True

_STUB_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_PROMPT_TEXT = (
    "Read TASK.md in the current directory, complete the task it describes by "
    "editing and creating files in the current directory only. Do not use "
    "the network. Exit with your own status when done."
)
#: The graceful-cancel window after the first forwarded signal, before the
#: escalation to SIGKILL — the claude-code launcher's design D1-C5 state
#: machine verbatim (#266), carrying this launcher's own documented grace
#: (the 8 s it has always claimed). The sandbox's own tree-kill remains the
#: containment boundary around it.
CANCEL_GRACE_S = 8.0


def _refuse(code: int, message: str) -> "int":
    print(f"droid-launcher: {message}", file=sys.stderr)
    return code


def _probe_version(binary: str) -> tuple[str | None, int | None]:
    """The parsed version and the probe's exit status, or ``(None, None)``.

    The status is the FIRST fact the gate reads (issue #264, the native
    ACP resolver's own order): a probe that exits nonzero is refused before
    its banner is believed, and a probe that could not run at all reports
    no status and no version — the gate's existing unparseable refusal.
    """
    try:
        proc = subprocess.run(
            [binary, VENDOR_VERSION_FLAG],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    match = _STUB_VERSION_RE.search(proc.stdout or "")
    return (match.group(0) if match else None), proc.returncode


def _run_vendor(argv: list[str], child_env: dict[str, str]) -> int:
    """Run the vendor child; forward signals; escalate within the grace.

    The claude-code and opencode launchers' own state machine (#266): the
    handlers are installed before the spawn (a signal arriving in the spawn
    window is forwarded the moment the child exists), the first forwarded
    signal starts the grace clock, and a child that ignores it is SIGKILLed
    at the bound. This launcher exits with the child's status — the
    sandbox's session leader/tree-kill remains the containment boundary
    for anything this launcher itself cannot see.
    """
    holder: list[subprocess.Popen[bytes]] = []
    forwarded: list[int] = []

    def _forward(signum: int, frame: object) -> None:
        forwarded.append(signum)
        if holder:
            try:
                holder[0].send_signal(signum)
            except ProcessLookupError:
                pass

    previous_term = signal.signal(signal.SIGTERM, _forward)
    previous_int = signal.signal(signal.SIGINT, _forward)
    try:
        proc = subprocess.Popen(argv, env=child_env)
        holder.append(proc)
        grace_deadline: float | None = None
        while True:
            try:
                return proc.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                if forwarded and grace_deadline is None:
                    grace_deadline = time.monotonic() + CANCEL_GRACE_S
                if grace_deadline is not None and time.monotonic() >= grace_deadline:
                    proc.kill()
                    return proc.wait()
    finally:
        signal.signal(signal.SIGTERM, previous_term)
        signal.signal(signal.SIGINT, previous_int)


def _exit_code(returncode: int) -> int:
    """The launcher's exit status: the child's, signal-mapped when killed."""
    if returncode < 0:
        # The child died by signal N (returncode == -N); the conventional
        # shell mapping keeps the launcher's status honest about that.
        return 128 - returncode
    return returncode


def main() -> int:
    binary = os.environ.get("PAA_EVAL_HARNESS_BIN") or shutil.which(
        VENDOR_BINARY_NAME
    )
    if not binary or not Path(binary).is_file():
        return _refuse(2, "no droid binary — set PAA_EVAL_HARNESS_BIN or put droid on PATH")
    run_dir = os.environ.get("PAA_RECORD_RUN_DIR")
    if not run_dir:
        return _refuse(1, "no PAA_RECORD_RUN_DIR — the launcher runs inside the eval runner's recorded run, never by hand")
    range_str = os.environ.get("PAA_EVAL_HARNESS_RANGE")
    if not range_str:
        return _refuse(2, "no PAA_EVAL_HARNESS_RANGE — never run ungated")
    version, probe_status = _probe_version(binary)
    if probe_status:
        return _refuse(
            2,
            f"version probe exited {probe_status} — refusing (the probe must "
            f"exit 0 before its banner is believed; the declared range is "
            f"{range_str})",
        )
    if version is None:
        return _refuse(2, f"unparseable version from {VENDOR_VERSION_FLAG}")
    if not version_in_range(version, range_str):
        return _refuse(2, f"version {version} outside the declared range {range_str}")

    argv = [binary, VENDOR_EXEC_SUBCOMMAND, _PROMPT_TEXT]
    child_env = {
        key: value
        for key, value in os.environ.items()
        # The BYOK door the spike named, plus the runner's own markers;
        # everything else stays outside the child's environment.
        if key in (VENDOR_API_KEY_ENV,)
        or key.startswith("PAA_RECORD_")
        or key in ("PATH", "HOME", "LANG", "TERM")
    }
    return _exit_code(_run_vendor(argv, child_env))


if __name__ == "__main__":  # pragma: no cover - the runner spawns this
    sys.exit(main())

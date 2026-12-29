"""The claude-code launcher — the one real harness's data script (T-006, P0.2).

This file is repository DATA beside the fakes (``evals/harnesses/``), not an
importable part of the package: the registry's command factory locates it
with ``_harness_script`` and runs it as the sandbox's child (cwd IS the
workspace jail). What it does, in order, each step a named refusal when it
cannot:

1. resolves the vendor binary — ``PAA_EVAL_HARNESS_BIN`` (repo-owned seam,
   must be an existing file) or the operator PATH; absent → exit 2;
2. reads the run markers — ``PAA_RECORD_RUN_DIR`` is what the eval runner
   and ``paa record`` provide; absent → exit 1, like the fakes;
3. reads the declared range — ``PAA_EVAL_HARNESS_RANGE`` (set by the
   adapter's own child env); absent → exit 2 (never run ungated);
4. gates the vendor version — a bounded probe of the binary's version flag
   whose exit status is read BEFORE its banner (issue #264: a probe that
   exits nonzero → exit 2, R0, quoting the status — the native ACP
   resolver's own contract), parsed with the SAME grammar the registry
   validated (``paa.evals.harnesses.version_in_range`` — one parser, two
   call sites, no drift); unparseable → exit 2 (R1), outside the range →
   exit 2 (R2), all three fail closed;
5. generates the MCP config naming the run's policy proxy — the
   recorded_fake precedent verbatim, as argv (no file is ever written);
6. runs the vendor child with the config and the one-shot prompt, forwards
   SIGTERM/SIGINT, waits a bounded grace, escalates to SIGKILL, and exits
   with the child's status. Containment beyond that is the SANDBOX's job:
   the session makes its root a session leader and reaps the whole group
   when the root dies or the deadline fires.

Run under the eval runner, never by hand. Exit codes: 0 clean, 1 the run
markers are missing, 2 any adapter-contract refusal (no binary, no range,
unparseable/outside version, a probe that exits nonzero), the vendor child's
own exit status otherwise (a signal-mapped 128+N when this launcher had to
kill it).
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from paa.evals.harnesses import parse_reported_version, version_in_range
from paa.recorder.core import mcp_servers_config_json

# ==== THE PROXY'S IMPORT ROOT — the one channel no reserved key governs ====
#: This checkout's ``src``, derived from the launcher's own location
#: (``<checkout>/evals/harnesses/<name>.py``): the tree the scorer loaded,
#: never whatever tree the interpreter's editable install happens to resolve.
#: A shared venv's editable install points at ONE checkout, so a git-worktree
#: run would otherwise score one tree while the sandboxed proxy grandchild
#: imported another.
CHECKOUT_SRC = str(Path(__file__).resolve().parents[2] / "src")
#: The proxy grandchild's ``-c`` bootstrap. ``build_child_env`` refuses
#: ``PYTHONPATH`` in ``spec.env`` (#338), so the import path can no longer
#: ride the child env — it rides the proxy's own command line instead.
#: Position 0: the named root must win over the interpreter's own install,
#: which may be another checkout's.
PROXY_BOOTSTRAP = (
    f"import sys; sys.path.insert(0, {CHECKOUT_SRC!r}); from paa.cli.main import app; app()"
)

# ==== VENDOR FACTS — ASSUMED, not verified against the vendor (design record D1-VF) ====
# Every constant below is an external Claude Code CLI fact this repo does not own.
# The integration test and docs disclose them as ASSUMED; verify at enable time.
VENDOR_BINARY_NAME = "claude"                  # VF-1
VENDOR_VERSION_FLAG = "--version"              # VF-2
VENDOR_PROMPT_FLAG = "-p"                      # VF-3
VENDOR_PERMISSION_FLAG = "--permission-mode"   # VF-4
VENDOR_PERMISSION_VALUE = "acceptEdits"        # VF-4
VENDOR_MCP_CONFIG_FLAG = "--mcp-config"        # VF-5
# VF-6 (the {"mcpServers": {name: {command, args}}} shape) is pinned by the
# _mcp_config_json construction below and the stub's shape-scanning parse.
VENDOR_PROMPT_TEXT = (
    "Read TASK.md in the current directory, complete the task it describes by "
    "editing files in place, then exit."
)

#: The graceful-cancel window after the first forwarded signal, before the
#: escalation to SIGKILL (design D1-C5). The sandbox's own tree-kill remains
#: the containment boundary around all of it.
CANCEL_GRACE_S = 5.0

#: The version probe's wall-clock bound: a hanging banner must not eat the
#: pair's 70% subject budget, so it is refused at this bound instead.
VERSION_PROBE_TIMEOUT_S = 15.0

#: How much of an offending banner is echoed into a refusal (bounded output).
_BANNER_ECHO_CHARS = 200

_NO_BINARY_REFUSAL = (
    "claude-code adapter: no harness binary — set PAA_EVAL_HARNESS_BIN to an "
    "absolute path or put 'claude' on the operator PATH"
)

_NO_RUN_DIR_REFUSAL = (
    "claude-code adapter: needs a recorded run's PAA_RECORD_RUN_DIR "
    "(the eval runner and `paa record` provide it)"
)

_NO_RANGE_REFUSAL = (
    "claude-code adapter: the run env carries no PAA_EVAL_HARNESS_RANGE — "
    "the version gate needs the declared range (the eval runner and the "
    "adapter's child env provide it); refusing to run ungated"
)


def _resolve_bin() -> tuple[str, None] | tuple[None, str]:
    """The vendor binary's path, or a named refusal.

    ``PAA_EVAL_HARNESS_BIN`` must be an existing file when set — a stale
    path is refused by name rather than silently falling back to the PATH.
    """
    override = os.environ.get("PAA_EVAL_HARNESS_BIN", "")
    if override:
        candidate = Path(override)
        if not candidate.is_file():
            return None, (
                f"claude-code adapter: PAA_EVAL_HARNESS_BIN={override!r} is "
                "not an existing file — refusing"
            )
        return str(candidate), None
    found = shutil.which(VENDOR_BINARY_NAME)
    if found is None:
        return None, _NO_BINARY_REFUSAL
    return found, None


def _bounded_output(raw: bytes | None) -> str:
    """The probe output's first bounded slice, decoded for a refusal text."""
    if not raw:
        return ""
    return raw.decode("utf-8", errors="replace")[:_BANNER_ECHO_CHARS]


def _unparseable_refusal(shaped: str, range_str: str) -> str:
    return (
        "claude-code adapter: could not parse an X.Y.Z version from "
        f"{shaped!r} — refusing (the declared range is {range_str}; if the "
        "vendor's version format changed, correct the VENDOR FACTS block, "
        "do not loosen the gate)"
    )


def _version_gate(bin_path: str, range_str: str) -> str | None:
    """The bounded, fail-closed version gate. ``None`` means pass.

    The probe runs the binary's version flag with ``capture_output`` and a
    hard timeout — the launcher adds no unbounded reader anywhere. The
    decision comes from the registry's own parser; the refusal texts quote
    at most the bounded banner.
    """
    try:
        probe = subprocess.run(
            [bin_path, VENDOR_VERSION_FLAG],
            capture_output=True,
            timeout=VERSION_PROBE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as exc:
        shaped = _bounded_output(exc.stdout)
        return (
            f"{_unparseable_refusal(shaped, range_str)} — and the version "
            f"probe timed out after {VERSION_PROBE_TIMEOUT_S}s (a hanging "
            "banner is refused, not waited on)"
        )
    except OSError as exc:
        return (
            f"claude-code adapter: could not run the version probe on "
            f"{bin_path}: {exc} — refusing"
        )
    # The probe's exit status is read BEFORE the banner is parsed (issue
    # #264, the native ACP resolver's own order): a version that printed
    # and then failed is a refusal, not a pass.
    if probe.returncode != 0:
        return (
            f"claude-code adapter: the version probe exited {probe.returncode} — "
            "refusing (the probe must exit 0 before its banner is believed; "
            f"the declared range is {range_str})"
        )
    banner = _bounded_output(probe.stdout)
    try:
        reported = parse_reported_version(banner)
        in_range = version_in_range(reported, range_str)
    except ValueError:
        return _unparseable_refusal(banner, range_str)
    if in_range:
        return None
    return (
        f"claude-code adapter: harness version {reported} is outside the "
        f"declared supported range {range_str} — refusing to run (the range "
        "is a contract with the operator, not a suggestion; correct "
        "version_range if the contract changed)"
    )


def _mcp_config_json(run_dir: str) -> str:
    """The MCP config pointing every tool call at the run's policy proxy.

Delegates to :func:`paa.recorder.core.mcp_servers_config_json` so the
    evals launcher and ``paa thread run --record`` build the proxy stanza in
    one place — the recorded_fake precedent (``evals/harnesses/
    recorded_fake.py``): the proxy command is this checkout's CLI under THIS
    interpreter, because the child PATH is the sandbox's minimal three-dir
    PATH — and no import path rides the child env: ``build_child_env``
    refuses ``PYTHONPATH`` in ``spec.env`` (#338), so the grandchild's
    import root is named on its own command line: this launcher hands its
    ``PROXY_BOOTSTRAP`` (this checkout's ``src``, inserted first) to the
    shared builder, which puts it ahead of whatever tree THIS interpreter's
    install resolves. The interpreter's own install cannot be trusted to be
    the scorer's tree: a shared venv's editable install points at ONE
    checkout, and a git-worktree run would score one tree while the
    grandchild imported another. The argv carries ``-u`` (issue #370): the proxy grandchild's stdout is the NDJSON
    protocol stream the vendor reads frame by frame, so the interpreter must not
    block-buffer a reply on it. The config carries NO secrets — only a command
    and argv — and rides the vendor's config flag as an argv element, so nothing
    is written.
    """
    return mcp_servers_config_json(run_dir, bootstrap=PROXY_BOOTSTRAP)


def _run_vendor(argv: list[str]) -> int:
    """Run the vendor child; forward signals; escalate within the grace.

    The handlers are installed before the spawn (a signal arriving in the
    spawn window is forwarded the moment the child exists), the first
    forwarded signal starts the grace clock, and a child that ignores it is
    SIGKILLed at the bound. This launcher exits with the child's status —
    the sandbox's session leader/tree-kill remains the containment boundary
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
        proc = subprocess.Popen(argv)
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
    bin_path, refusal = _resolve_bin()
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return 2
    run_dir = os.environ.get("PAA_RECORD_RUN_DIR", "")
    if not run_dir:
        print(_NO_RUN_DIR_REFUSAL, file=sys.stderr)
        return 1
    range_str = os.environ.get("PAA_EVAL_HARNESS_RANGE", "")
    if not range_str:
        print(_NO_RANGE_REFUSAL, file=sys.stderr)
        return 2
    gate = _version_gate(bin_path, range_str)
    if gate is not None:
        print(gate, file=sys.stderr)
        return 2
    config_json = _mcp_config_json(run_dir)
    vendor_argv = [
        bin_path,
        VENDOR_PERMISSION_FLAG,
        VENDOR_PERMISSION_VALUE,
        VENDOR_MCP_CONFIG_FLAG,
        config_json,
        VENDOR_PROMPT_FLAG,
        VENDOR_PROMPT_TEXT,
    ]
    return _exit_code(_run_vendor(vendor_argv))


if __name__ == "__main__":
    raise SystemExit(main())

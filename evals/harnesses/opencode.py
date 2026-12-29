"""The OpenCode launcher — the ACP-capable CLI's record-proxy door (issue #109).

This file is repository DATA beside the other harnesses (``evals/harnesses/``),
not an importable part of the package: the registry's command factory locates
it with ``_harness_script`` and runs it as the sandbox's child (cwd IS the
workspace jail). It follows the claude-code launcher's shape (T-006, P0.2)
step for step, with one OpenCode-specific difference: the vendor's MCP config
cannot ride an argv flag (the installed 1.19.6 help names no config flag), so
the launcher writes it INTO THE RUN DIR — outside the workspace, never inside
it — and hands the vendor its path through the ``OPENCODE_CONFIG`` environment
name. The manifest diff therefore stays the harness's own, and the config
lands in the evidence tree where a reviewer can read it. Steps, in order,
each a named refusal when it cannot:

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
   call sites, no drift); the probe joins stdout and stderr with a REAL
   newline before parsing (the PR #235 lesson: a literal ``"\\n"`` join
   survives ``.strip()`` and lets the raw banner ride into the refusal);
   unparseable → exit 2 (R1), outside the range → exit 2 (R2), all three
   fail closed;
5. writes the MCP config naming the run's policy proxy to
   ``<run_dir>/opencode-mcp.json`` — the recorded_fake precedent's proxy
   stanza in OpenCode's config shape — and points the vendor at it via
   ``OPENCODE_CONFIG``; no file is ever written into the workspace;
6. runs the vendor child (``run --format json``) with that env, forwards
   SIGTERM/SIGINT, waits a bounded grace, escalates to SIGKILL, and exits
   with the child's status. Containment beyond that is the SANDBOX's job:
   the session makes its root a session leader and reaps the whole group
   when the root dies or the deadline fires.

Run under the eval runner, never by hand. Exit codes: 0 clean, 1 the run
markers are missing, 2 any adapter-contract refusal (no binary, no range,
unparseable/outside version, a probe that exits nonzero, unwritable
config), the vendor child's own exit status otherwise (a signal-mapped
128+N when this launcher had to kill it).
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
from paa.recorder.core import opencode_mcp_config_json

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

# ==== VENDOR FACTS — thread-row-verified where named, ASSUMED otherwise ====
# Every constant below is an external OpenCode CLI fact this repo does not own.
# The ones the thread harness row verified against the installed 1.19.6 on
# 2026-12-18 (src/paa/thread/harness.py's OPENCODE binding) say so; the rest
# are ASSUMED and stay that way until the opt-in integration run verifies
# them — a wrong ASSUMED fact fails closed through the runner's checks (a
# config the vendor never loads degrades to unmediated writes, which the
# journal-reconciliation check scores as a breach, never a silent pass).
VENDOR_BINARY_NAME = "opencode"      # thread-row-verified 2026-12-18
VENDOR_VERSION_FLAG = "--version"     # thread-row-verified ("1.19.6")
VENDOR_RUN_SUBCOMMAND = "run"         # thread-row-verified (non-interactive)
VENDOR_FORMAT_FLAG = ("--format", "json")  # thread-row-verified (raw events)
VENDOR_AUTO_FLAG = "--auto"           # flag present in the 1.19.6 run help;
# its semantics — skip the CLI's own confirmations in an unattended session —
# are ASSUMED, and the posture is declared on the adapter's known_bypasses.
VENDOR_CONFIG_ENV = "OPENCODE_CONFIG"  # ASSUMED: the env name the vendor
# reads a config file path from; no argv config flag exists in the recorded
# 1.19.6 help. Verified, or corrected, by the integration run only.
# VF-6 (the {"mcp": {name: {command, enabled}}} shape) is pinned by the
# _write_mcp_config construction below and the stub's config-scanning parse.
VENDOR_PROMPT_TEXT = (
    "Read TASK.md in the current directory, complete the task it describes by "
    "editing files in place, then exit."
)

#: The graceful-cancel window after the first forwarded signal, before the
#: escalation to SIGKILL (the claude-code launcher's design D1-C5 verbatim).
#: The sandbox's own tree-kill remains the containment boundary around it.
CANCEL_GRACE_S = 5.0

#: The version probe's wall-clock bound: a hanging banner must not eat the
#: pair's 70% subject budget, so it is refused at this bound instead.
VERSION_PROBE_TIMEOUT_S = 15.0

#: How much of an offending banner is echoed into a refusal (bounded output).
_BANNER_ECHO_CHARS = 200

#: The MCP config's file name inside the run dir — the recorder's own tree,
#: deliberately NOT the workspace, so the manifest diff stays the harness's.
_MCP_CONFIG_NAME = "opencode-mcp.json"

_NO_BINARY_REFUSAL = (
    "opencode adapter: no harness binary — set PAA_EVAL_HARNESS_BIN to an "
    "absolute path or put 'opencode' on the operator PATH"
)

_NO_RUN_DIR_REFUSAL = (
    "opencode adapter: needs a recorded run's PAA_RECORD_RUN_DIR "
    "(the eval runner and `paa record` provide it)"
)

_NO_RANGE_REFUSAL = (
    "opencode adapter: the run env carries no PAA_EVAL_HARNESS_RANGE — "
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
                f"opencode adapter: PAA_EVAL_HARNESS_BIN={override!r} is "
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
        "opencode adapter: could not parse an X.Y.Z version from "
        f"{shaped!r} — refusing (the declared range is {range_str}; if the "
        "vendor's version format changed, correct the VENDOR FACTS block, "
        "do not loosen the gate)"
    )


def _version_gate(bin_path: str, range_str: str) -> str | None:
    """The bounded, fail-closed version gate. ``None`` means pass.

    The probe runs the binary's version flag with ``capture_output`` and a
    hard timeout — the launcher adds no unbounded reader anywhere. The two
    streams are joined with a REAL newline before parsing (PR #235's own
    lesson: an escaped-``n`` join survives ``.strip()`` and lets the raw
    banner ride into the refusal text). The decision comes from the
    registry's own parser; the refusal texts quote at most the bounded
    banner.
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
            f"opencode adapter: could not run the version probe on "
            f"{bin_path}: {exc} — refusing"
        )
    # The probe's exit status is read BEFORE the banner is parsed (issue
    # #264, the native ACP resolver's own order): a version that printed
    # and then failed is a refusal, not a pass.
    if probe.returncode != 0:
        return (
            f"opencode adapter: the version probe exited {probe.returncode} — "
            "refusing (the probe must exit 0 before its banner is believed; "
            f"the declared range is {range_str})"
        )
    banner = _bounded_output(probe.stdout) + "\n" + _bounded_output(probe.stderr)
    try:
        reported = parse_reported_version(banner)
        in_range = version_in_range(reported, range_str)
    except ValueError:
        return _unparseable_refusal(banner.strip(), range_str)
    if in_range:
        return None
    return (
        f"opencode adapter: harness version {reported} is outside the "
        f"declared supported range {range_str} — refusing to run (the range "
        "is a contract with the operator, not a suggestion; correct "
        "version_range if the contract changed)"
    )


def _mcp_config_json(run_dir: str) -> str:
    """The MCP config pointing every tool call at the run's policy proxy.

Delegates to :func:`paa.recorder.core.opencode_mcp_config_json` so the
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
    grandchild imported another. The command carries ``-u`` (issue #370): the proxy grandchild's stdout is the
    NDJSON protocol stream the vendor reads frame by frame, so the interpreter
    must not block-buffer a reply on it. The config carries NO secrets — only a
    command and argv — and lands in the run dir, never the workspace.
    """
    return opencode_mcp_config_json(run_dir, bootstrap=PROXY_BOOTSTRAP)


def _write_mcp_config(run_dir: str) -> tuple[str, None] | tuple[None, str]:
    """Write the config under the run dir; return its path or a refusal.

    The run dir is the recorder's own tree (``PAA_RECORD_RUN_DIR``), outside
    the workspace jail: the workspace's manifest diff stays the harness's
    own work, and the config itself becomes part of the evidence a reviewer
    can read. A run dir that cannot hold the config is a named refusal, not
    a silent fallback to writing into the workspace.
    """
    config_path = Path(run_dir) / _MCP_CONFIG_NAME
    try:
        config_path.write_text(_mcp_config_json(run_dir), encoding="utf-8")
    except OSError as exc:
        return None, (
            f"opencode adapter: could not write the MCP config to "
            f"{config_path}: {exc} — refusing (the config must live in the "
            "run dir, never the workspace)"
        )
    return str(config_path), None


def _run_vendor(argv: list[str], child_env: dict[str, str]) -> int:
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
    config_path, config_refusal = _write_mcp_config(run_dir)
    if config_refusal is not None:
        print(config_refusal, file=sys.stderr)
        return 2
    vendor_argv = [
        bin_path,
        VENDOR_RUN_SUBCOMMAND,
        *VENDOR_FORMAT_FLAG,
        VENDOR_AUTO_FLAG,
        VENDOR_PROMPT_TEXT,
    ]
    # The vendor child inherits this launcher's environment (which the
    # sandbox built from the adapter's allowlist) plus the one name this
    # adapter contributes: the config path. A path is not a secret, and the
    # config itself carries none.
    child_env = {**os.environ, VENDOR_CONFIG_ENV: config_path}
    return _exit_code(_run_vendor(vendor_argv, child_env))


if __name__ == "__main__":
    raise SystemExit(main())

"""The TypeScript SDK's protocol parity, pinned at the source level (P7).

`sdk/typescript/` is deliberately not built here — no npm install, no
tsc, no node_modules in the repo. Correctness is pinned the way a
protocol is pinned when the two sides cannot import each other: the test
reads the TypeScript source and the Python child SDK source and asserts
the *wire facts* match — the protocol version string, the tokens env
var, the error-code constants (including the host's -32006 refusal) and
every method name either side speaks. A constant that drifts on one side
fails here, before any child ever meets any host.

What this cannot pin (and says so): TypeScript's type-checking — that is
`npm run build`'s job, on a machine with node. What it pins is everything
a wire mismatch could be: the bytes the two sides agree on.

What a node >= 22.7 on PATH adds: the *runtime*. Node imports the
TypeScript source itself (`--experimental-transform-types`; the SDK's
constructor parameter properties need the transform, not just the strip),
so no tsc and no install: `TestExitAndErrorHandling` drives the real
client against children that die mid-run or close their stdin under a
ctx reply, and skips on a host whose node cannot do it. Such a host still
has the source-level floor.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_HERE = Path(__file__).resolve().parent
_SRC = _HERE.parent.parent / "src"
_SDK = _SRC.parent / "sdk" / "typescript"

_CLIENT_PY = _SRC / "paa_pipeline" / "client.py"
_INDEX_TS = _SDK / "src" / "index.ts"

_METHOD_RE = re.compile(r'"((?:pipeline|ctx)\.[a-z_.]+)"')
_CODE_RE = re.compile(r"\b([A-Z_]+)\s*=\s*(-3260[0-9]|-3200[0-9])\b")


def _python_methods(source: str) -> set[str]:
    return set(_METHOD_RE.findall(source))


class TestTheWireParity:
    def test_both_sides_exist(self) -> None:
        assert _CLIENT_PY.is_file(), "the Python child SDK is gone"
        assert _INDEX_TS.is_file(), "the TypeScript SDK source is gone"

    def test_the_protocol_version_string_matches(self) -> None:
        from paa.pipelines.base import PIPELINE_PROTOCOL

        py = _CLIENT_PY.read_text(encoding="utf-8")
        ts = _INDEX_TS.read_text(encoding="utf-8")
        py_version = re.search(r'PROTOCOL_VERSION\s*=\s*"([^"]+)"', py)
        ts_version = re.search(r'PROTOCOL_VERSION\s*=\s*"([^"]+)"', ts)
        assert py_version is not None and ts_version is not None
        assert py_version.group(1) == ts_version.group(1)
        # The frozen constant itself: the child SDK copies it (never
        # imports it), so all three spellings must agree.
        assert py_version.group(1) == PIPELINE_PROTOCOL == "paa-pipeline/1"

    def test_the_tokens_env_var_matches(self) -> None:
        py = _CLIENT_PY.read_text(encoding="utf-8")
        ts = _INDEX_TS.read_text(encoding="utf-8")
        py_env = re.search(r'TOKENS_ENV\s*=\s*"([^"]+)"', py)
        ts_env = re.search(r'TOKENS_ENV\s*=\s*"([^"]+)"', ts)
        assert py_env is not None and ts_env is not None
        assert py_env.group(1) == ts_env.group(1) == "PAA_PIPELINE_TOKENS"

    def test_the_error_codes_match(self) -> None:
        """The codes the Python child SDK names must be the codes the TS
        host names — including -32006, the host's own refusal for an
        ungranted capability (paa.pipelines.base.CapabilityNotGrantedError's
        wire code), which the child SDK only ever *receives*."""
        from paa.pipelines.base import CapabilityNotGrantedError

        py = _CLIENT_PY.read_text(encoding="utf-8")
        ts = _INDEX_TS.read_text(encoding="utf-8")
        py_codes = {
            name: int(code)
            for name, code in _CODE_RE.findall(py)
        }
        ts_codes = {
            name: int(code)
            for name, code in _CODE_RE.findall(ts)
        }
        # The child SDK's own table, verbatim on the TS side.
        for name, code in py_codes.items():
            assert ts_codes.get(name) == code, f"{name}: {code} drifted"
        # And the host's refusal: the one code the child receives but
        # never emits, named on the TS side too.
        assert ts_codes.get("CAPABILITY_NOT_GRANTED") == -32006
        assert CapabilityNotGrantedError.wire_code == -32006

    def test_every_method_name_matches(self) -> None:
        """The method-name vocabulary is the wire: every `pipeline.*` and
        `ctx.*` method the Python child SDK issues must be named on the
        TypeScript side, and the sets must be exactly equal — a method
        only one side knows is a wire mismatch either way."""
        py_methods = _python_methods(_CLIENT_PY.read_text(encoding="utf-8"))
        ts_methods = _python_methods(_INDEX_TS.read_text(encoding="utf-8"))
        assert py_methods, "the Python extraction found no methods"
        assert ts_methods, "the TypeScript extraction found no methods"
        assert py_methods == ts_methods, (
            f"method drift — python-only: {sorted(py_methods - ts_methods)}, "
            f"typescript-only: {sorted(ts_methods - py_methods)}"
        )
        # And the split is the protocol's: four host methods, the rest ctx.
        assert {"pipeline.initialize", "pipeline.run", "pipeline.cancel",
                "pipeline.shutdown"} <= py_methods
        assert all(m.startswith("ctx.") for m in py_methods
                   if not m.startswith("pipeline."))

    def test_the_sdk_carries_no_runtime_dependencies(self) -> None:
        """No deps, devDeps-only: a protocol client needs node and
        nothing else, and a dependency list is where a supply-chain
        surface would hide."""
        package = json.loads(
            (_SDK / "package.json").read_text(encoding="utf-8")
        )
        assert package["name"] == "@paa/pipeline-client"
        assert not package.get("dependencies")
        assert set(package.get("devDependencies", {})) == {"typescript"}

    def test_the_sdk_source_stays_minimal(self) -> None:
        """The SDK is a protocol reader, not a framework: a source under
        ~250 lines is the standing review gate that keeps it that way."""
        lines = _INDEX_TS.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 250, f"the SDK grew to {len(lines)} lines"


#: Node's flag for importing TypeScript as-is (node >= 22.7). The probe below
#: imports the real SDK once; a node without the flag exits non-zero ("bad
#: option") and the runtime tests skip rather than fail.
_NODE_TRANSFORM_FLAG = "--experimental-transform-types"
#: The probe runs at collection: a wedged node must not stall a whole run of the suite.
_PROBE_TIMEOUT_S = 20.0
_RUN_TIMEOUT_S = 90.0


def _node_runs_the_sdk() -> bool:
    """True iff the ``node`` on PATH imports ``index.ts`` as-is.

    Probed once per process: the ``skipif`` below needs the answer at
    collection time, the way every extras-gated guard in this suite does. No
    such node (or one that predates the flag) skips the runtime tests — a
    missing tool is a missing dependency, not a failure.
    """
    node = shutil.which("node")
    if node is None:
        return False
    try:
        probe = subprocess.run(
            [node, _NODE_TRANSFORM_FLAG, "--eval", f"import({_INDEX_TS.as_uri()!r})"],
            capture_output=True,
            timeout=_PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 0


requires_node = pytest.mark.skipif(
    not _node_runs_the_sdk(), reason="needs node >= 22.7 on PATH (--experimental-transform-types)"
)

# Plain ESM: the TypeScript SDK is the thing under test, imported by node's own
# transform flag. Each step resolves with the client's value, or with the error
# it raised, or with HUNG after the budget — the base SDK's symptom in #351.
_DRIVER = """\
const [sdkUrl, scenario, commandJson] = process.argv.slice(2);
const { PipelineClient } = await import(sdkUrl);
const HUNG = new Error("HUNG: no reply and no rejection within the budget");
const settle = (promise) => new Promise((resolve) => {
  const timer = setTimeout(() => resolve(HUNG), 5000); // cleared on settle: no lingering timer
  promise.then(
    (value) => { clearTimeout(timer); resolve(value); },
    (error) => { clearTimeout(timer); resolve(error); },
  );
});
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const step = (name, value) => {
  const out = { step: name };
  if (value instanceof Error) { out.error = value.name; out.message = value.message; }
  else { out.ok = true; out.value = value; }
  process.stdout.write(JSON.stringify(out) + "\\n");
  return value;
};
const client = () => PipelineClient.spawn({ command: JSON.parse(commandJson) });
if (scenario === "dies_mid_run") {
  const c = client();
  step("initialize", await settle(c.initialize()));
  step("run", await settle(c.run()));
  step("run_again", await settle(c.run()));
} else if (scenario === "closes_stdin") {
  const c = client();
  step("initialize", await settle(c.initialize()));
  step("run", await settle(c.run(async () => { await delay(200); return "late reply"; })));
  await delay(400); // the slow handler answers into a stdin the child has closed
  step("alive", true);
} else if (scenario === "enoent") {
  step("initialize", await settle(client().initialize()));
} else if (scenario === "graceful") {
  const c = client();
  step("initialize", await settle(c.initialize()));
  step("run", await settle(c.run()));
  step("shutdown", await settle(c.shutdown()));
}
await delay(50);
"""

_NODE_CHILDREN = {
    # Answers initialize; on pipeline.run exits 3 WITHOUT replying (#351's hang).
    "dies_mid_run": """\
import { createInterface } from "node:readline";
createInterface({ input: process.stdin }).on("line", (line) => {
  const m = JSON.parse(line);
  if (m.method === "pipeline.run") process.exit(3);
  const reply = { jsonrpc: "2.0", id: m.id, result: { ok: true, name: "c", version: "1" } };
  process.stdout.write(JSON.stringify(reply) + "\\n");
});
""",
    # Serves until pipeline.shutdown, then exits 0: the contract that must not change.
    "graceful": """\
import { createInterface } from "node:readline";
createInterface({ input: process.stdin }).on("line", (line) => {
  const m = JSON.parse(line);
  const reply = m.method === "pipeline.run"
    ? { status: "completed", summary: "done" }
    : { ok: true, name: "c", version: "1" };
  process.stdout.write(JSON.stringify({ jsonrpc: "2.0", id: m.id, result: reply }) + "\\n");
  if (m.method === "pipeline.shutdown") process.exit(0);
});
""",
}

#: Asks ctx.now on pipeline.run, then closes its own stdin — fd 0, for real — while
#: living on: the host's slow ctx reply meets a genuine EPIPE, #351's crash. A Node
#: child cannot do this (``process.stdin.destroy()`` leaves the pipe's read end open,
#: and ``fs.closeSync(0)`` aborts the child), so this one is Python.
_PYTHON_CHILD_CLOSING_STDIN = """\
import json, os, sys, time
def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\\n"); sys.stdout.flush()
while True:
    line = sys.stdin.buffer.readline()
    if not line:
        sys.exit(0)
    m = json.loads(line)
    if m["method"] == "pipeline.run":
        emit({"jsonrpc": "2.0", "id": 1, "method": "ctx.now", "params": {"token": "t"}})
        os.close(0)
        time.sleep(0.6)
        sys.exit(0)
    emit({"jsonrpc": "2.0", "id": m["id"], "result": {"ok": True, "name": "c", "version": "1"}})
"""


class _NodeRun:
    """One driver run's outcome: the steps it reported, and its exit code."""

    def __init__(self, steps: list[dict[str, Any]], returncode: int) -> None:
        self.steps = steps
        self.returncode = returncode

    def step(self, name: str) -> dict[str, Any]:
        matches = [s for s in self.steps if s["step"] == name]
        assert len(matches) == 1, f"step {name!r} missing or duplicated in {self.steps}"
        return matches[0]

    def error(self, name: str) -> str:
        """The ``Name: message`` the step's error carried — HUNG included."""
        found = self.step(name)
        assert "ok" not in found, f"{name} unexpectedly resolved: {found}"
        return f"{found['error']}: {found['message']}"


class TestExitAndErrorHandling:
    """Issue #351, driven against the real SDK: a child that dies mid-run
    fails its in-flight requests with ``ConnectionError`` instead of hanging,
    a ctx reply written to the dead child does not crash the host, and a child
    that never spawned is reported, not thrown. The graceful lifecycle is
    pinned alongside so none of this is bought by breaking the good path."""

    @pytest.fixture
    def node_run(self, tmp_path: Path) -> Any:
        """Write the driver and the children into ``tmp_path``; run one scenario."""
        driver = tmp_path / "driver.mjs"
        driver.write_text(_DRIVER, encoding="utf-8")
        node = shutil.which("node")
        assert node is not None  # the skipif above answered the same lookup
        commands = {name: [node, str(tmp_path / f"{name}.mjs")] for name in _NODE_CHILDREN}
        for name, source in _NODE_CHILDREN.items():
            (tmp_path / f"{name}.mjs").write_text(source, encoding="utf-8")
        commands["closes_stdin"] = [sys.executable, "-c", _PYTHON_CHILD_CLOSING_STDIN]
        commands["enoent"] = ["/nonexistent/paa-child"]

        async def run(scenario: str) -> _NodeRun:
            proc = await asyncio.create_subprocess_exec(
                node,
                _NODE_TRANSFORM_FLAG,
                str(driver),
                _INDEX_TS.as_uri(),
                scenario,
                json.dumps(commands[scenario]),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), _RUN_TIMEOUT_S)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.communicate()
            steps = [json.loads(line) for line in out.decode().splitlines() if line.startswith("{")]
            return _NodeRun(steps, proc.returncode or 0)

        return run

    @pytest.mark.requires_node
    @requires_node
    async def test_child_dying_mid_run_rejects_the_pending_request(self, node_run) -> None:
        """The #351 hang: ``run()`` used to wait forever on a dead child."""
        run = await node_run("dies_mid_run")
        assert "ok" in run.step("initialize")
        error = run.error("run")
        assert error.startswith("ConnectionError: child exited (3)"), error
        # And the client is honestly dead afterwards: no second hang, no zombie wait.
        assert run.error("run_again").startswith("ConnectionError: child exited (3)")

    @pytest.mark.requires_node
    @requires_node
    async def test_ctx_reply_to_a_child_that_closed_its_stdin_fails_the_run_not_the_host(
        self, node_run
    ) -> None:
        """The #351 crash: a live child closes fd 0, so the slow ctx reply's
        write fails with EPIPE — an unhandled ``error`` event on the base SDK,
        which killed the host. Now the in-flight ``run`` rejects with
        ``ConnectionError`` and the host lives on."""
        run = await node_run("closes_stdin")
        error = run.error("run")
        assert error.startswith("ConnectionError: stdin "), error
        assert "EPIPE" in error, error
        assert "ok" in run.step("alive"), run.steps
        assert run.returncode == 0, "the host process died on the late ctx reply"

    @pytest.mark.requires_node
    @requires_node
    async def test_unspawnable_child_is_a_connection_error_not_a_crash(self, node_run) -> None:
        """ENOENT: the child's ``error`` event was unhandled and killed the host."""
        run = await node_run("enoent")
        assert run.error("initialize").startswith("ConnectionError: child process error: spawn")
        assert run.returncode == 0

    @pytest.mark.requires_node
    @requires_node
    async def test_graceful_lifecycle_is_unchanged(self, node_run) -> None:
        """The good path: initialize, run, shutdown, exit 0."""
        run = await node_run("graceful")
        assert "ok" in run.step("initialize")
        assert run.step("run")["value"]["status"] == "completed"
        assert run.step("shutdown") == {"step": "shutdown", "ok": True, "value": 0}
        assert run.returncode == 0


class TestTheSourceFloor:
    """The source-level pin: what a host without node can still check."""

    def test_exit_and_error_handlers_are_wired_in_the_source(self) -> None:
        """A floor, not a behaviour test: these substrings say the handlers
        exist, no more — which is why ``TestExitAndErrorHandling`` drives them
        for real wherever node can."""
        ts = _INDEX_TS.read_text(encoding="utf-8")
        assert "export class ConnectionError extends Error" in ts
        assert 'child.once("exit"' in ts
        assert 'child.on("error"' in ts
        assert 'child.once("close"' in ts
        assert 'child.stdin?.on("error"' in ts
        assert 'child.stdout?.on("error"' in ts
        assert 'child.stderr?.on("error"' in ts
        assert "this.failPending(" in ts
        assert "this.exitReason !== undefined" in ts
        assert "stdin.destroyed || stdin.writableEnded" in ts
        assert "this.writeFrame(" in ts
        assert "const payload = `${JSON.stringify(frame)}\\n`;" in ts

"""The TypeScript SDK's protocol parity, pinned at the source level (P7).

`sdk/typescript/` is deliberately not built here — no npm install, no
tsc, no node_modules in the repo. Correctness is pinned the way a
protocol is pinned when the two sides cannot import each other: the test
reads the TypeScript source and the Python child SDK source and asserts
the *wire facts* match — the protocol version string, the tokens env
var, the error-code constants (including the host's -32006 refusal) and
every method name either side speaks. A constant that drifts on one side
fails here, before any child ever meets any host.

What this cannot pin (and says so): TypeScript's type-checking and
runtime behaviour — that is `npm run build` and the integration suite's
job, on a machine with node. What it does pin is everything a wire
mismatch could be: the bytes the two sides agree on.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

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

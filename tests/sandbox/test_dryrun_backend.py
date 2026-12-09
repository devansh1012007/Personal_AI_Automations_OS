"""The dry-run backend's recorded invocation is a faithful planning oracle.

The class's entire reason to exist is to answer "what would a real backend
have done with this spec?" without spawning anything. The one recorded field
that used to lie was ``env``: it was built with no workspace override, so
``build_child_env`` fell back to the *raw* ``spec.workspace_path`` — while
every execution backend passes a resolved (expanduser + resolve) workspace
there. A test asserting on the recorded ``HOME``/``TEMP``/``TMPDIR`` *values*
was therefore validating an environment that never occurs in production.
These tests pin the recorded env to the resolved form the real backends
deliver, while the recorded ``workspace_path`` stays the raw spec value —
planning happens before a workspace is provisioned, and neither resolution
nor existence is required of it.
"""

from __future__ import annotations

from pathlib import Path

from paa.sandbox._win32 import IS_WINDOWS
from paa.sandbox.base import SandboxSpec
from paa.sandbox.dryrun_backend import DryRunSandbox

#: The env keys a real backend points at the workspace. They differ by host:
#: POSIX children get a POSIX-ish env, Windows children the CRT bootstrap.
_WORKSPACE_ENV_KEYS = ("TEMP", "TMP") if IS_WINDOWS else ("HOME", "TMPDIR")

#: One deliberately-cased allowlist key, spelled once so the construction and
#: the assertion cannot drift apart.
_PASSTHROUGH_KEY = "DELIBERATE_PASS"


def _raw_shaped_workspace(tmp_path: Path) -> Path:
    """A workspace spec value that does not survive ``str()`` unchanged.

    A ``..`` segment plus a non-existent tail: exactly the shape planning
    hands the backend before provisioning. ``resolve()`` collapses it to the
    absolute ``planning`` directory without needing it to exist, which is the
    distinction the recorded env has to mirror.
    """
    return tmp_path / "sub" / ".." / "planning"


async def test_the_recorded_env_points_at_the_workspace_as_backends_resolve_it(
    tmp_path: Path,
) -> None:
    """``HOME``/``TEMP``/``TMPDIR`` match what an execution backend delivers.

    The subprocess backend builds the child env with
    ``build_child_env(spec, workspace=resolve_workspace(...))``; the recorded
    env must carry the same resolved values, not the raw spec string.
    """
    sb = DryRunSandbox()
    raw = _raw_shaped_workspace(tmp_path)
    spec = SandboxSpec(
        command=("python", "-c", "print(1)"),
        workspace_path=raw,
    )

    await sb.run(spec)

    record = sb.last_invocation
    assert record is not None
    resolved = str(raw.expanduser().resolve())
    for key in _WORKSPACE_ENV_KEYS:
        assert record["env"][key] == resolved, (
            f"{key} must be the resolved workspace a real backend passes to "
            f"build_child_env, not the raw spec value {str(raw)!r}"
        )
    # The raw spec value is still what the record carries for the workspace
    # itself: planning inspects what the caller asked for, unresolved.
    assert record["workspace_path"] == str(raw)


async def test_the_recorded_env_is_still_the_allowlist_construction(
    tmp_path: Path,
) -> None:
    """Resolution changes the workspace values, not the env-isolation rules.

    The allowlist behaviour tests assert against — build-from-empty, caller
    allowlist wins — must hold exactly as before.
    """
    sb = DryRunSandbox()
    raw = _raw_shaped_workspace(tmp_path)
    spec = SandboxSpec(
        command=("python", "-c", "print(1)"),
        workspace_path=raw,
        env={_PASSTHROUGH_KEY: "credential-value"},
    )

    await sb.run(spec)

    record = sb.last_invocation
    assert record is not None
    env = record["env"]
    # Caller allowlist wins, everything else is built from empty.
    assert env[_PASSTHROUGH_KEY] == "credential-value"
    assert env["PYTHONUNBUFFERED"] == "1"
    if IS_WINDOWS:
        assert env["PATH"].lower().startswith("c:\\windows")
    else:
        assert env["PATH"] == "/usr/local/bin:/usr/bin:/bin"
    # The keys index stays consistent with the env it indexes.
    assert record["env_keys"] == sorted(env)

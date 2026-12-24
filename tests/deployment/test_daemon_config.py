"""``deploy/docker/daemon.json`` must be a file the Docker daemon accepts.

The daemon's configuration is **strictly JSON with no comment syntax**, and
the daemon does not ignore an unknown top-level key — it **refuses to start**:

    $ dockerd --validate --config-file deploy/docker/daemon.json
    unable to configure the Docker daemon with file deploy/docker/daemon.json:
    the following directives don't match any configuration option: _comment

That is not a cosmetic problem. The file's whole purpose is to be copied to
``/etc/docker/daemon.json`` on the host, and a daemon that will not start
takes the substrate this project runs on with it. So the file is checked here
rather than discovered by an operator at 2am.

The explanation that a comment key would have carried lives in
``deploy/docker/README.md``, which cannot break anything.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DOCKER = REPO_ROOT / "deploy" / "docker"
DAEMON_JSON = DEPLOY_DOCKER / "daemon.json"

#: The top-level directives the Docker daemon understands. The list is not
#: exhaustive — it is the set a file like this one would plausibly use, and
#: the point is that an *unknown* key is refused. Anything not in this set
#: must not appear at the top level of the file.
_KNOWN_DIRECTIVES = {
    "runtimes",
    "registry-mirrors",
    "insecure-registries",
    "log-driver",
    "log-opts",
    "storage-driver",
    "data-root",
    "exec-root",
    "hosts",
    "dns",
    "debug",
    "labels",
    "live-restore",
    "default-runtime",
    "experimental",
    "features",
    "group",
    "iptables",
    "ip6tables",
    "bridge",
    "proxy",
    "no-new-privileges",
    "userland-proxy",
    "max-concurrent-downloads",
    "max-concurrent-uploads",
    "shutdown-timeout",
    "containerd",
    "runtime",
    "builder",
    "authorization-plugins",
    "plugin",
    "seccomp-profile",
    "userns-remap",
    "init",
    "default-ulimits",
}


def test_the_daemon_file_is_valid_json() -> None:
    """A syntax error stops the daemon exactly as a bad key does."""
    parsed = json.loads(DAEMON_JSON.read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)


def test_every_top_level_directive_is_one_the_daemon_knows() -> None:
    """An unknown key does not get ignored — it stops the daemon.

    This is the regression guard for the comment key that used to be in this
    file. It was the most natural place to explain the ``runtimeArgs``, and
    it would have bricked the host's Docker the moment an operator followed
    the documented install procedure.
    """
    parsed = json.loads(DAEMON_JSON.read_text(encoding="utf-8"))
    unknown = sorted(set(parsed) - _KNOWN_DIRECTIVES)
    assert not unknown, (
        f"deploy/docker/daemon.json has top-level keys the Docker daemon does "
        f"not recognise: {unknown}. The daemon refuses to start on an unknown "
        "directive — it does not ignore it."
    )


def _runtime_args(name: str) -> list[str]:
    runtime = json.loads(DAEMON_JSON.read_text(encoding="utf-8"))["runtimes"][name]
    assert runtime["path"].endswith("runsc")
    return list(runtime.get("runtimeArgs", []))


def test_the_worker_runtime_opens_no_host_sockets() -> None:
    """``runsc`` runs untrusted plan steps, which mount no host socket (#84)."""
    args = _runtime_args("runsc")
    assert not any("host-uds" in arg or "hostuds" in arg for arg in args), args


def test_the_daemon_runtime_can_only_connect() -> None:
    """A daemon under gVisor needs to connect to the Docker socket, nothing more.

    ``--host-uds`` takes a category (``none|open|create|all``), not a path, and
    the older ``--hostuds=<path>`` makes the pinned build exit 2.
    """
    assert _runtime_args("runsc-uds") == ["--host-uds=open"]


#: A spelled ``--host-uds`` category: the ``=`` form or the space form.
_UDS_CATEGORY = re.compile(r"--host-uds(?:=|\s)(none|open|create|all)")


#: The files beside ``daemon.json`` that carry the host-UDS story. Ported
#: from the superseded sibling PR #233's ``_FLAG_CARRIERS`` (a five-file
#: agreement for its shared-runtime ``open`` flip) and re-targeted at this
#: branch's two-runtime split: what must agree across these files now is
#: that the connect-only category belongs to the opt-in ``runsc-uds``
#: escape hatch and to nothing else — the workers' ``runsc`` carries no
#: host-UDS argument at all.
_RUNSC_UDS_CARRIERS = (
    "docker-compose.gvisor.yml",
    "docs/deployment/docker.md",
    "deploy/docker/README.md",
    "docker-compose.yml",
)


def test_the_runsc_uds_flag_agrees_with_every_carrier() -> None:
    """Five carriers describe the host-UDS runtimes; they have to agree.

    Ported from superseded PR #233 (which asserted the shared-runtime
    five-file agreement for the ``open`` flip) and adapted to this branch's
    two-runtime reality: ``daemon.json`` registers the flag on exactly one
    runtime — the opt-in ``runsc-uds``, connect-only — while every other
    carrier names that escape hatch and spells the same connect-only
    category wherever it spells a live one at all. The deploy README carries
    its agreement as the two-runtime table (``runsc`` unset for workers,
    ``open`` for ``runsc-uds``), so it is asserted structurally rather than
    by flag spelling — its upgrade note legitimately names the retired
    ``all`` it tells operators to remove.
    """
    parsed = json.loads(DAEMON_JSON.read_text(encoding="utf-8"))
    # The file itself: exactly one runtime carries the flag, and it is the
    # escape hatch carrying connect-only.
    carrying = {
        name
        for name, runtime in parsed["runtimes"].items()
        if any(arg.startswith("--host-uds") for arg in runtime.get("runtimeArgs", []))
    }
    assert carrying == {"runsc-uds"}, carrying
    assert parsed["runtimes"]["runsc-uds"]["runtimeArgs"] == ["--host-uds=open"]
    # The prose/compose carriers: the escape hatch is named, and every
    # category spelled next to the flag is the connect-only one.
    for relative in _RUNSC_UDS_CARRIERS:
        text = (REPO_ROOT / relative).read_text(encoding="utf-8")
        assert "runsc-uds" in text, relative
        categories = set(_UDS_CATEGORY.findall(text))
        if relative == "deploy/docker/README.md":
            # The agreement there is the table row tying `open` to
            # `runsc-uds` — and the workers' row stays unset.
            assert "`runsc-uds` | `open`" in text, relative
            assert "`runsc` | unset" in text, relative
        else:
            assert categories == {"open"}, (relative, categories)


#: An argument that lets a sandbox create host sockets, as written in a config
#: or snippet (quoted), in either token or ``=`` form.
_TOO_WIDE = re.compile(
    r"""["'](?:--)?(?:fsgofer-host-uds|host-uds(?:=|["'],\s*["'])(?:all|create))["']"""
)


@pytest.mark.parametrize(
    "path",
    [
        "deploy/docker/daemon.json",
        "deploy/docker/README.md",
        "docker-compose.gvisor.yml",
        "docker-compose.yml",
        "docs/deployment/docker.md",
        "docs/MCP_AND_PLUGINS.md",
        "AGENTS.md",
    ],
)
def test_host_uds_all_does_not_come_back(path: str) -> None:
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    assert not _TOO_WIDE.findall(text), f"{path} widens --host-uds again"


def test_the_guard_recognises_the_spellings_it_forbids() -> None:
    for bad in ('"--host-uds=all"', '"--host-uds=create"', '"--host-uds", "all"'):
        assert _TOO_WIDE.search(bad), bad
    assert not _TOO_WIDE.search('"--host-uds=open"')


@pytest.mark.parametrize("name", ["daemon.json", "README.md"])
def test_the_deploy_docker_directory_ships_both(name: str) -> None:
    """The explanation has to ship with the file it explains.

    Moving the prose out of the JSON is only safe if it lands somewhere
    that is actually distributed with it.
    """
    assert (DEPLOY_DOCKER / name).exists()

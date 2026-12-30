"""The compose files' environment must actually boot the settings.

A variable in ``docker-compose.yml`` is a *promise* about the runtime's
configuration. If the promise is malformed, the container dies during
settings import — before it can serve a request, and before it can run the
``paa doctor`` that would explain why.

That is not hypothetical. ``PAA_SANDBOX__HOST_PATH_MAP`` was a
``tuple[tuple[str, str], ...]`` field, which pydantic-settings decodes from
an environment variable as **JSON**. The compose file said
``/data=/srv/paa/data``, which is not JSON, so every deployment of the
server topology died on boot with a message that named neither the variable
nor the format.

These tests read the compose files as text and assert that what they declare
is something the settings layer can consume. No YAML parser is needed — and
none is wanted: PyYAML is not a dependency of this project, and adding one
for a test would be a worse trade than reading the two blocks directly.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from paa.config import ModelSettings, SandboxSettings, Settings, reset_settings_cache

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = REPO_ROOT / "docker-compose.yml"
COMPOSE_GVISOR = REPO_ROOT / "docker-compose.gvisor.yml"
COMPOSE_FILES = (
    COMPOSE,
    COMPOSE_GVISOR,
)

#: Every ``PAA_*`` variable the compose files set, and the settings field it
#: has to land in. A variable with no field is a variable the runtime reads
#: from nowhere.
#:
#: The paths are *resolved* against :class:`Settings` below, not merely
#: listed: a mapping that names a field which does not exist is a mapping
#: that reads as if it were checked and is not.
_EXPECTED_FIELDS = {
    "PAA_HOME": "home",
    "PAA_API_HOST": "api_host",
    "PAA_API_TOKEN": "api_token",
    "PAA_API_PORT": "api_port",
    "PAA_STORAGE__BACKEND_RELATIONAL": "storage.backend_relational",
    "PAA_STORAGE__POSTGRES_DSN": "storage.postgres_dsn",
    "PAA_STORAGE__BACKEND_QUEUE": "storage.backend_queue",
    "PAA_STORAGE__REDIS_URL": "storage.redis_url",
    "PAA_STORAGE__BACKEND_VECTOR": "storage.backend_vector",
    "PAA_STORAGE__QDRANT_URL": "storage.qdrant_url",
    "PAA_STORAGE__BACKEND_COLDLAKE": "storage.backend_coldlake",
    "PAA_STORAGE__S3_ENDPOINT": "storage.s3_endpoint",
    "PAA_STORAGE__S3_BUCKET": "storage.s3_bucket",
    "PAA_STORAGE__S3_SECURE": "storage.s3_secure",
    # The S3 credentials are NOT settings fields. Config stores the *names*
    # of the environment variables that hold them
    # (`storage.s3_access_key_env`), and the values are read from the
    # environment by name — so these two variables are credential
    # *indirection*, and the right assertion is that the names they point at
    # are the ones config expects.
    "PAA_S3_ACCESS_KEY": "storage.s3_access_key_env",
    "PAA_S3_SECRET_KEY": "storage.s3_secret_key_env",
    "PAA_ALLOW_NON_LOOPBACK": "allow_non_loopback",
    "PAA_SANDBOX__CONTAINER_RUNTIME": "sandbox.container_runtime",
    "PAA_SANDBOX__BACKEND": "sandbox.backend",
    "PAA_SANDBOX__HOST_PATH_MAP": "sandbox.host_path_map",
    # The model settings the compose file forwards. They are forwarded so a
    # credential or a provider choice made in the operator's shell reaches the
    # container (ADR-0030), and a forwarded variable is a variable the
    # runtime reads — so it has to land in a real field.
    "PAA_MODELS__LOCAL_PROVIDER": "models.local_provider",
    "PAA_MODELS__LOCAL_MODEL": "models.local_model",
    "PAA_MODELS__ESCALATION_PROVIDER": "models.escalation_provider",
}

_ENVIRONMENT_BLOCK = re.compile(r"^(\s+)environment:\s*$")
_ENV_ENTRY = re.compile(r"^\s+([A-Za-z_][A-Za-z0-9_]*):\s*(.*?)\s*$")
_ENV_LIST_ENTRY = re.compile(r"^\s+-\s+([A-Za-z_][A-Za-z0-9_]*)=(.*?)\s*$")
_INTERPOLATION = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?-([^}]*))?\}")

#: A service key, at two-space indent.
_SERVICE_KEY = re.compile(r"^  ([A-Za-z0-9_.-]+):\s*(#.*)?$")
#: A ``build:`` block, at four-space indent.
_BUILD_KEY = re.compile(r"^    build:\s*(#.*)?$")
#: An entry of a ``build:`` block, at six-space indent.
_BUILD_ENTRY = re.compile(r"^      ([A-Za-z0-9_.-]+):\s*(.*?)\s*$")
#: An ``image:`` key, at four-space indent.
_IMAGE_KEY = re.compile(r"^    image:\s*(.*?)\s*$")


class _Service(NamedTuple):
    """What a compose service declares about itself."""

    image: str
    build: dict[str, str]


def _services(path: Path) -> dict[str, _Service]:
    """Every service in a compose file, with its ``image:`` and ``build:``.

    Read as text, like every other reader in this directory: PyYAML is not a
    dependency of this project, and the compose file's shape is regular
    enough to read directly — a service is a key at two-space indent under
    ``services:``, and its own keys are at four.

    Only the ``services:`` map is read. ``networks:`` and ``volumes:`` sit
    at the same indent as a service name and are not services.
    """
    services: dict[str, _Service] = {}
    service = ""
    image = ""
    build: dict[str, str] = {}
    in_build = False
    in_services = False
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line[0].isspace():
            in_services = stripped == "services:"
            continue
        if not in_services:
            continue
        named = _SERVICE_KEY.match(line)
        if named is not None:
            if service:
                services[service] = _Service(image=image, build=build)
            service = named.group(1)
            image = ""
            build = {}
            in_build = False
            continue
        if not service:
            continue
        if _BUILD_KEY.match(line):
            in_build = True
            continue
        declared = _IMAGE_KEY.match(line)
        if declared is not None:
            image = declared.group(1).strip().strip("\"'")
            in_build = False
            continue
        if in_build:
            entry = _BUILD_ENTRY.match(line)
            if entry is None:
                in_build = False
                continue
            build[entry.group(1)] = entry.group(2).strip().strip("\"'")
    if service:
        services[service] = _Service(image=image, build=build)
    return services


def _paa_environment(path: Path) -> dict[str, str]:
    """The ``PAA_*`` variables a compose file sets, with their raw values.

    Only the ``environment:`` blocks are read, and both forms Compose accepts
    are handled — the mapping form (``KEY: value``) and the list form
    (``- KEY=value``) — because a file that silently stops being parsed is
    worse than one that is never parsed. The value is taken verbatim:
    ``${VAR}`` interpolation is Compose's job and happens before the runtime
    sees it, so substituting it here would hide exactly the kind of
    malformed value these tests exist to catch.
    """
    found: dict[str, str] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    index = 0
    while index < len(lines):
        block = _ENVIRONMENT_BLOCK.match(lines[index])
        if block is None:
            index += 1
            continue
        indent = len(block.group(1))
        index += 1
        while index < len(lines):
            line = lines[index]
            if not line.strip():
                index += 1
                continue
            if line.lstrip().startswith("#"):
                # A comment inside the block — the compose files carry
                # explanatory ones — is not the end of the block.
                index += 1
                continue
            listed = _ENV_LIST_ENTRY.match(line)
            if listed is not None:
                key, _, value = listed.group(1).partition("=")
                if key.startswith("PAA_"):
                    found[key] = value.strip().strip("\"'")
                index += 1
                continue
            entry = _ENV_ENTRY.match(line)
            if entry is None:
                break
            # A mapping entry is one level deeper than the block's key.
            if len(line) - len(line.lstrip()) <= indent:
                break
            key, value = entry.group(1), entry.group(2)
            if key.startswith("PAA_"):
                found[key] = value.strip("\"'")
            index += 1
    return found


def _rendered(value: str) -> str:
    """What Compose actually hands the container for an interpolated value.

    ``${NAME:-default}`` becomes the default — which is what a deployment
    that has not overridden the variable gets — and a bare ``${NAME}``
    becomes a placeholder, since its value is the operator's business.
    """
    return _INTERPOLATION.sub(
        lambda m: m.group(2) if m.group(2) is not None else "placeholder", value
    )


def _service_block(path: Path, service: str) -> str:
    """A service's block, as raw text.

    Read as text, like every other reader in this directory: a service is a
    key at two-space indent under ``services:``, its own keys are at four,
    and the block ends where the next two-space key (the next service) or
    the next column-zero key (the next top-level block) begins. A service
    entry at four-space indent therefore never matches the boundary, and
    neither does a deeper one.

    The block includes the explanatory comments the compose files carry —
    callers that need to distinguish a live line from a discussion pin the
    *quoted* literal they mean, the way the command pins below do.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    in_services = False
    start: int | None = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line[0].isspace():
            if start is not None:
                return "\n".join(lines[start:index])
            in_services = stripped == "services:"
            continue
        if not in_services:
            continue
        named = _SERVICE_KEY.match(line)
        if named is not None:
            if named.group(1) == service:
                start = index
            elif start is not None:
                return "\n".join(lines[start:index])
    if start is not None:
        return "\n".join(lines[start:])
    raise AssertionError(f"{path.name} declares no {service!r} service")


def _top_level_block(path: Path, key: str) -> str:
    """A top-level block, as raw text: ``key:`` at column zero onward.

    The block ends where the next column-zero key begins. An indented key
    of the same name (the seaweedfs service's own ``configs:`` entry) never
    matches, which is the whole point of reading top-level blocks at all.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    start: int | None = None
    for index, line in enumerate(lines):
        if start is None:
            if re.match(rf"^{re.escape(key)}:\s*(#.*)?$", line):
                start = index
        elif re.match(r"^\S", line):
            return "\n".join(lines[start:index])
    if start is not None:
        return "\n".join(lines[start:])
    raise AssertionError(f"{path.name} declares no top-level {key!r} block")


def test_every_compose_paa_variable_lands_in_a_settings_field() -> None:
    """A ``PAA_*`` variable with no field is a variable nobody reads.

    This is the check that would have caught the host-path map: the field
    existed, but its *type* could not hold what the compose file said.

    The dotted path is **resolved** against the real settings object, so a
    mapping that names a field which does not exist fails here rather than
    passing because the name was spelled plausibly.
    """
    settings = Settings()
    for path in COMPOSE_FILES:
        for name in _paa_environment(path):
            assert name in _EXPECTED_FIELDS, (
                f"{name} is set by {path.name} but no settings field is named "
                "for it — it will be ignored at runtime"
            )
            target: Any = settings
            for part in _EXPECTED_FIELDS[name].split("."):
                assert hasattr(target, part), (
                    f"{name} is mapped to "
                    f"{_EXPECTED_FIELDS[name]!r}, but {part!r} is not a field of "
                    f"{type(target).__name__}"
                )
                target = getattr(target, part)


def test_the_settings_accept_the_host_path_map_the_compose_file_sets() -> None:
    """The value the compose file ships must parse.

    This is the regression guard for the boot failure: the map is a *string*
    field, so ``/data=/srv/paa/data`` is read verbatim and parsed by the
    settings layer. If the field ever goes back to a complex type,
    pydantic-settings will demand JSON and this test fails.
    """
    seen = False
    for path in COMPOSE_FILES:
        raw = _paa_environment(path).get("PAA_SANDBOX__HOST_PATH_MAP")
        if raw is None:
            continue
        seen = True
        settings = Settings(sandbox=SandboxSettings(host_path_map=_rendered(raw)))
        assert settings.sandbox.host_path_pairs, (
            f"the compose file's host path map {raw!r} parsed to nothing"
        )
        for inside, host in settings.sandbox.host_path_pairs:
            assert inside.startswith("/")
            assert host.startswith("/")
    assert seen, "no compose file declares PAA_SANDBOX__HOST_PATH_MAP"


def test_the_host_path_map_survives_the_environment() -> None:
    """The same value, this time through the environment layer.

    ``pydantic-settings`` decodes a complex-typed field from an environment
    variable as JSON, so the *type* of the field decides whether the compose
    file's value is readable at all. Going through the environment is the
    only way to prove the whole path works.
    """
    raw = "/data=/srv/paa/data"
    os.environ["PAA_SANDBOX__HOST_PATH_MAP"] = raw
    try:
        reset_settings_cache()
        settings = Settings()
        assert settings.sandbox.host_path_pairs == (("/data", "/srv/paa/data"),)
    finally:
        del os.environ["PAA_SANDBOX__HOST_PATH_MAP"]
        reset_settings_cache()


def test_a_malformed_host_path_map_is_reported_rather_than_ignored() -> None:
    """A broken map must be visible, not silently dropped.

    Dropping the entry means the Docker daemon is handed a path it does not
    recognise and answers by creating an empty, root-owned directory in its
    place — a wrong mount that looks fine.
    """
    settings = SandboxSettings(host_path_map="/data:/srv/paa/data")
    assert settings.host_path_map_error is not None


@pytest.mark.parametrize("value", ["", "   "])
def test_an_empty_host_path_map_is_not_an_error(value: str) -> None:
    """No map means "the same path", which is the laptop's answer."""
    settings = SandboxSettings(host_path_map=value)
    assert settings.host_path_map_error is None
    assert settings.host_path_pairs == ()


def test_the_compose_file_pins_the_sandbox_backend() -> None:
    """The server topology must not silently degrade to host-process execution.

    ``PAA_SANDBOX__BACKEND`` left on ``auto`` means the backend is chosen by
    a probe, and the most likely reason the probe fails here is the socket's
    GID being wrong — the misconfiguration this file is itself responsible
    for making possible. On ``auto`` that turns containerised plan steps
    into host-process execution while the deployment looks healthy.

    The value is interpolated from the environment so an operator can still
    override it (see the next test); the point is that the *default* is the
    container backend, not the probe.
    """
    environment = _paa_environment(COMPOSE)
    assert "PAA_SANDBOX__BACKEND" in environment
    assert "docker" in environment["PAA_SANDBOX__BACKEND"]


def test_the_pinned_sandbox_variables_can_be_overridden_from_the_environment() -> None:
    """The pin must not be a trapdoor with no way back.

    A variable in the compose ``environment:`` block takes precedence over
    ``env_file``, so a hard-coded value cannot be changed by ``.env`` at all.
    Interpolating it (``${VAR:-default}``) keeps the safe default *and*
    leaves the operator a way to choose something else.
    """
    for name in ("PAA_SANDBOX__BACKEND", "PAA_SANDBOX__CONTAINER_RUNTIME"):
        raw = _paa_environment(COMPOSE).get(name, "")
        assert "${" in raw, (
            f"{name} is hard-coded in the compose file, so .env cannot "
            "override it — the safe default has to be interpolated"
        )


def test_the_forwarded_model_settings_fall_back_to_the_code_default() -> None:
    """The compose file's fallback for a forwarded setting is the code's own.

    A variable in the compose ``environment:`` block always reaches the
    container, so an unset one has to carry a *usable* value. An empty
    provider name is not a usable one: pydantic-settings reads
    ``PAA_MODELS__LOCAL_PROVIDER=""`` as the provider named "", and the
    router then fails to resolve a provider at all — the container dies at
    boot on a variable the operator never set.

    The fallback is therefore ``ModelSettings``' own default, and this test
    is what keeps the copy in the compose file from drifting away from the
    code it is a copy of.

    The default is read from the *field*, not from a live ``Settings()``: a
    live one reads the developer's own ``.env``, and a test whose answer
    depends on the developer's ``.env`` is a test that passes on one host
    and fails on another.
    """
    environment = _paa_environment(COMPOSE)
    for name, field in (
        ("PAA_MODELS__LOCAL_PROVIDER", "local_provider"),
        ("PAA_MODELS__LOCAL_MODEL", "local_model"),
        ("PAA_MODELS__ESCALATION_PROVIDER", "escalation_provider"),
    ):
        raw = environment.get(name)
        assert raw is not None, f"{name} is not forwarded to the container"
        rendered = _rendered(raw)
        expected = ModelSettings.model_fields[field].default
        assert rendered == expected, (
            f"the compose file falls back to {rendered!r} for {name}, but the "
            f"code's own default is {expected!r} — a deployment that sets "
            "neither would run on a different configuration than the one the "
            "runtime would use on a laptop"
        )


def test_paa_init_builds_the_base_the_embed_image_derives_from() -> None:
    """``paa-init`` builds the base image; ``paa`` builds the derived one.

    The two services used to declare the *same* build section and image
    tag, and this lock was an identity assertion. The default changed
    (issue #58, ADR-0064): ``paa`` now builds the derived embeddings image
    (``Dockerfile.embed``, tag ``paa/runtime:embed``) so a fresh ``docker
    compose up -d --build`` serves real embeddings and a working TUI out
    of the box, while ``paa-init`` stays on the base image. What survives
    the change — and what this lock pins:

    * ``paa-init`` KEEPS its own ``build:`` section — the pull-accident
      fix. Without it, ``image:`` alone means "pull this" from a registry
      that has never heard of the image; starting ``paa-init`` alone
      (exactly what an operator does to fix the data directory's
      ownership) must work.
    * ``paa-init``'s image is the base tag ``Dockerfile.embed`` FROMs —
      the derived image is built *on top of* the tag this service
      produces, so the two files cannot drift: re-pointing the base tag
      re-points the derived image by construction (ADR-0042's pin rule).
    * ``paa``'s build names ``Dockerfile.embed`` and its image is the tag
      that build produces — the compose-default contract of issue #58.
    * ``paa-init`` is declared BEFORE ``paa``: Compose builds services in
      definition order, and the derived image's ``FROM`` consumes the tag
      ``paa-init``'s build just produced — the declaration order is what
      makes a cold whole-stack build work.
    """
    services = _services(COMPOSE)
    assert "paa-init" in services, "the compose file has no paa-init service"
    assert "paa" in services, "the compose file has no paa service"
    init = services["paa-init"]
    runtime = services["paa"]

    assert init.build, (
        "paa-init has no build: section — Compose reads that as 'pull this "
        "image', from a registry that has never heard of it"
    )
    assert init.build == {"context": ".", "dockerfile": "Dockerfile"}, (
        f"paa-init builds {init.build} — it must build the base Dockerfile, "
        "the image whose tag Dockerfile.embed derives from"
    )
    assert runtime.build == {"context": ".", "dockerfile": "Dockerfile.embed"}, (
        f"paa builds {runtime.build} — the compose default is the derived "
        "embeddings image (issue #58, ADR-0064)"
    )
    assert runtime.image == "paa/runtime:embed", (
        f"the paa service pins {runtime.image!r} — the derived image's tag, "
        "the tag the Dockerfile.embed build produces"
    )
    assert list(services).index("paa-init") < list(services).index("paa"), (
        "paa-init must be declared before paa: the derived image's FROM "
        "consumes the base tag paa-init's build produces, and Compose "
        "builds services in definition order"
    )

    # The coupling that replaces the old identity assertion: the derived
    # image sits on exactly the tag the base service builds.
    embed = (REPO_ROOT / "Dockerfile.embed").read_text(encoding="utf-8")
    froms = [line for line in embed.splitlines() if line.startswith("FROM ")]
    assert froms == [f"FROM {init.image}"], (
        f"Dockerfile.embed pins {froms}; paa-init builds {init.image!r} — the "
        "derived image must FROM the tag the base service builds"
    )


def _paa_uid_gid(dockerfile: Path) -> tuple[str, str]:
    """The ``uid:gid`` a Dockerfile creates its ``paa`` user with, as strings.

    The ``--gid`` may name the group rather than numbering it; ``groupadd``
    accepts the group name and its flags in any order (``--gid 10001 paa`` and
    ``paa --gid 10001`` are equally legal), so the groupadd line is matched
    first and the ``--gid <n>`` and group-name tokens are extracted from it
    independently — never by assuming one rides before the other.
    """
    label = dockerfile.relative_to(REPO_ROOT).as_posix()
    text = "\n".join(
        line
        for line in dockerfile.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    useradd_matches = re.findall(
        r"^\s*(?:RUN\s+|&&\s*)useradd\b([^\n]*)",
        text,
        re.MULTILINE,
    )
    assert len(useradd_matches) == 1, (
        f"expected exactly one useradd line in {label}, found {useradd_matches!r}"
    )
    useradd_args = useradd_matches[0]
    uid_match = re.search(r"--uid[= ](\d+)\b", useradd_args)
    assert uid_match is not None, (
        f"{label} useradd line declares no numeric --uid: {useradd_args!r}"
    )
    uid = uid_match.group(1)

    gid_arg_match = re.search(r"--gid[= ](\S+)", useradd_args)
    assert gid_arg_match is not None, (
        f"{label} useradd line declares no --gid: {useradd_args!r}"
    )
    gid_token = gid_arg_match.group(1)
    if gid_token.isdigit():
        return uid, gid_token
    groupadd_lines = re.findall(r"\bgroupadd\b[^\n]*", text)
    naming_the_group = [
        line
        for line in groupadd_lines
        if re.search(rf"(?:\s|=){re.escape(gid_token)}(?:\s|\\|$)", line)
    ]
    assert len(naming_the_group) == 1, (
        f"expected exactly one groupadd for group {gid_token!r} in "
        f"{label}, found {groupadd_lines!r}"
    )
    groupadd_gid_match = re.search(r"--gid[= ](\d+)\b", naming_the_group[0])
    assert groupadd_gid_match is not None, (
        f"groupadd for group {gid_token!r} declares no numeric --gid: "
        f"{naming_the_group[0]!r}"
    )
    return uid, groupadd_gid_match.group(1)


def test_paa_init_chown_matches_dockerfile_paa_uid_and_gid() -> None:
    """``paa-init`` must chown ``/data`` to the exact uid:gid ``Dockerfile`` creates.

    ``paa-init`` runs as root once before ``paa`` starts and chowns the
    bind-mounted ``/data`` directory to a hard-coded ``uid:gid`` literal.
    ``Dockerfile`` creates the ``paa`` user with a fixed uid and gid (and
    ``Dockerfile.embed`` inherits that user wholesale). If either side moves
    without the other, ``paa`` loses write access to its own state directory
    and crash-loops with ``PermissionError`` at boot (issue #364).
    """
    expected_uid, expected_gid = _paa_uid_gid(REPO_ROOT / "Dockerfile")

    init_code = "\n".join(
        line
        for line in _service_block(COMPOSE, "paa-init").splitlines()
        if not line.lstrip().startswith("#")
    )
    chown_matches = re.findall(
        r"\bchown\s+(?:-R\s+)?(\d+):(\d+)\s+/data\b",
        init_code,
    )
    assert len(chown_matches) == 1, (
        f"expected exactly one numeric chown <uid>:<gid> /data in paa-init "
        f"command, found {chown_matches!r}"
    )
    chown_uid, chown_gid = chown_matches[0]
    assert (chown_uid, chown_gid) == (expected_uid, expected_gid), (
        f"paa-init chowns /data to {chown_uid}:{chown_gid}, but Dockerfile "
        f"creates paa with {expected_uid}:{expected_gid} — the runtime "
        "container would crash-loop with PermissionError on /data (issue #364)"
    )


@pytest.mark.parametrize(
    "derived",
    [
        pytest.param(REPO_ROOT / "deploy" / "worker" / "Dockerfile", id="base_worker"),
        pytest.param(REPO_ROOT / "deploy" / "toolbox" / "Dockerfile", id="toolbox"),
    ],
)
def test_derived_images_declare_the_daemon_paa_uid_and_gid(derived: Path) -> None:
    """The worker and toolbox images create ``paa`` at the daemon's own uid:gid.

    Both derived images say so in their own words: the worker runs the plan
    steps that write the workspace mount the daemon owns (``/data/workspaces``
    is ``paa:paa`` in the server topology), and the toolbox runs the MCP
    servers and plugins against the same workspace convention. Each one
    restates the base ``Dockerfile``'s ``useradd`` literals by hand, so a uid
    change to one that does not reach the others leaves the derived container
    writing a directory owned by a user it is not — the same PermissionError
    class issue #364 pinned for ``paa-init``, one image further out.
    """
    daemon_uid, daemon_gid = _paa_uid_gid(REPO_ROOT / "Dockerfile")
    derived_uid, derived_gid = _paa_uid_gid(derived)
    assert (derived_uid, derived_gid) == (daemon_uid, daemon_gid), (
        f"{derived.relative_to(REPO_ROOT).as_posix()} creates paa with "
        f"{derived_uid}:{derived_gid}, but the daemon's Dockerfile creates paa "
        f"with {daemon_uid}:{daemon_gid} — the derived container would write "
        "daemon-owned workspaces as another user (issue #364)"
    )


def test_the_boot_probe_bound_is_longer_than_the_backends_own_timeout() -> None:
    """Cancellation must be the *rare* path, not the normal one.

    The boot sequence bounds the sandbox probe so a wedged daemon cannot
    stall it. If that bound is shorter than the backend's own probe timeout,
    the outer bound cancels the inner wait instead — and a cancelled wait
    leaves the daemon's child process running, so every boot against a slow
    daemon leaks a process.

    The inner probe has to give out first, so that it can clean up after
    itself.
    """
    from paa.runtime import _SANDBOX_PROBE_BOUND_SECONDS
    from paa.sandbox.docker_backend import _HEALTHCHECK_TIMEOUT_SECONDS

    assert _SANDBOX_PROBE_BOUND_SECONDS > _HEALTHCHECK_TIMEOUT_SECONDS


# ---------------------------------------------------------------------------
# The S3 identity (issue #54)
#
# The compose stack's cold lake is SeaweedFS, and issue #54 was a credential
# drift between the two containers that hold it: the runtime signed with one
# credential while the store honoured another (SeaweedFS builds its implicit
# admin identity from whichever AWS_* environment its container was created
# with), and every signed request answered 403 with both containers
# "healthy". The fix in the compose file is an explicit identity file,
# rendered from the same guarded S3_ROOT_* variables both containers
# interpolate, mounted into the store, and loaded with `-s3.config`. These
# tests pin that arrangement in the raw text, because the arrangement IS
# the fix: one quoted literal drifting away from another is the same drift
# back.
# ---------------------------------------------------------------------------


def test_the_seaweedfs_gateway_loads_an_explicit_identity_file() -> None:
    """The deployment command names the identity file, and the mount carries it.

    Two half-pins would pass separately and fix nothing together: a command
    that loads ``-s3.config`` with no file mounted reads a missing path, and
    a file mounted where no command loads it is dead weight. The command is
    pinned by its *quoted* literals (``"-s3"``, ``"-s3.config=…"``), which
    appear only on the live line — the block's own prose discusses the same
    flags unquoted, and a discussion is not a command.
    """
    block = _service_block(COMPOSE, "seaweedfs")

    assert '"-s3"' in block, (
        "the seaweedfs command no longer runs the S3 gateway in the "
        "all-in-one mode the deployment depends on"
    )
    assert '"-s3.config=/etc/seaweedfs/s3.json"' in block, (
        "the seaweedfs command does not load an explicit identity file — the "
        "store falls back to an implicit admin identity built from its "
        "container's environment, which is the credential drift issue #54 "
        "is about"
    )
    assert "- source: seaweed-s3-config" in block, (
        "the seaweedfs service mounts no identity config — the file the "
        "command names would be missing"
    )
    assert "target: /etc/seaweedfs/s3.json" in block, (
        "the identity config is mounted somewhere other than the path the "
        "command loads"
    )


def test_the_seaweedfs_healthcheck_still_asks_the_master() -> None:
    """The health probe stays on 9333, never on the S3 gateway it guards.

    The gateway enforces authentication (the identity file turns it on), so
    an unsigned request to the S3 root answers 403 — a perfectly good
    liveness signal and a failing health check. The master's cluster status
    answers 200 and says whether it is the leader. A healthcheck that moved
    to 8333 would flip the store's readiness on a refusal, and the
    deployment would gate its runtime on a 403.
    """
    block = _service_block(COMPOSE, "seaweedfs")
    match = re.search(r'test: \["CMD-SHELL", "([^"]+)"\]', block)
    assert match is not None, (
        "the seaweedfs service has no shell healthcheck — the readiness the "
        "paa service's depends_on gates on is gone"
    )
    probe = match.group(1)
    assert "http://localhost:9333/cluster/status" in probe, (
        "the healthcheck no longer asks the master for the cluster status: "
        f"{probe!r}"
    )
    assert "8333" not in probe, (
        f"the healthcheck asks the S3 gateway ({probe!r}) — with the "
        "identity file loaded the gateway answers unsigned probes with 403, "
        "and the deployment would wait forever for a readiness that never "
        "comes"
    )


def test_the_s3_root_credentials_are_mapped_on_both_services() -> None:
    """Both containers take their credential from the same two variables.

    The runtime reads its values through the indirection config names
    (``PAA_S3_ACCESS_KEY`` / ``PAA_S3_SECRET_KEY``), the store through its
    own ``AWS_*`` names — and if the two mappings interpolate *different*
    variables, the drift issue #54 reports is written into the deployment
    itself. The mapping keys are pinned beside their guarded interpolations,
    so neither the indirection nor the guard can quietly move.
    """
    paa = _service_block(COMPOSE, "paa")
    seaweedfs = _service_block(COMPOSE, "seaweedfs")

    assert (
        "PAA_S3_ACCESS_KEY: ${S3_ROOT_USER:?S3_ROOT_USER must be set — see "
        ".env.example}" in paa
    ), "the runtime's access-key indirection is not mapped from the guarded S3_ROOT_USER"
    assert (
        "PAA_S3_SECRET_KEY: ${S3_ROOT_PASSWORD:?S3_ROOT_PASSWORD must be set — "
        "see .env.example}" in paa
    ), "the runtime's secret-key indirection is not mapped from the guarded S3_ROOT_PASSWORD"
    assert (
        "AWS_ACCESS_KEY_ID: ${S3_ROOT_USER:?S3_ROOT_USER must be set — see "
        ".env.example}" in seaweedfs
    ), "the store's access-key env is not mapped from the guarded S3_ROOT_USER"
    assert (
        "AWS_SECRET_ACCESS_KEY: ${S3_ROOT_PASSWORD:?S3_ROOT_PASSWORD must be set — "
        "see .env.example}" in seaweedfs
    ), "the store's secret-key env is not mapped from the guarded S3_ROOT_PASSWORD"


def test_the_s3_root_credentials_use_one_guarded_interpolation_everywhere() -> None:
    """Client, server and identity file interpolate the same guard text.

    The `:?` guard is what makes an unset credential a loud compose failure
    instead of an empty key that boots and cannot reach anything. If the
    identity file's copy drifted to a bare ``${S3_ROOT_USER}`` (or to a
    differently-worded guard), the file would render silently while the env
    mappings still refused — or worse, both would render empty and the
    deployment would come up looking healthy with no identity at all. One
    literal, three places, pinned here.
    """
    guarded = {
        "the paa service's access key": "PAA_S3_ACCESS_KEY: ${S3_ROOT_USER:?",
        "the paa service's secret key": "PAA_S3_SECRET_KEY: ${S3_ROOT_PASSWORD:?",
        "the seaweedfs service's access key": "AWS_ACCESS_KEY_ID: ${S3_ROOT_USER:?",
        "the seaweedfs service's secret key": "AWS_SECRET_ACCESS_KEY: ${S3_ROOT_PASSWORD:?",
        "the identity file's access key": '"accessKey": "${S3_ROOT_USER:?',
        "the identity file's secret key": '"secretKey": "${S3_ROOT_PASSWORD:?',
    }
    for where, fragment in guarded.items():
        assert fragment in COMPOSE.read_text(encoding="utf-8"), (
            f"{where} does not interpolate through the `:?` guard — an unset "
            "credential must fail compose loudly, and a drifted copy would "
            "let one consumer start with an empty key the others refuse"
        )


def test_the_top_level_configs_block_renders_the_seaweedfs_identity() -> None:
    """The identity file exists, is inline, and is a SeaweedFS identity.

    The top-level ``configs:`` block is the single copy of the identity the
    service mounts: a ``content:`` block (Compose v2.23.0+), not a
    ``file:`` reference — inline is what makes the content part of the
    rendered deployment, so a changed S3_ROOT_* changes the content and
    Compose recreates the store to load it. The JSON's shape is pinned by
    its keys: an ``identities`` list with a named identity carrying
    ``credentials`` and the ``actions`` the runtime's client needs
    (Admin to manage, Read/Write/List to move blobs, Tagging for the
    metadata the store writes).
    """
    configs = _top_level_block(COMPOSE, "configs")

    assert re.search(r"^  seaweed-s3-config:", configs, re.MULTILINE), (
        "no seaweed-s3-config entry under the top-level configs block — the "
        "seaweedfs service's mount would name a config that does not exist"
    )
    assert "content: |" in configs, (
        "the identity is not an inline content block — a file reference is "
        "not part of the rendered deployment, so a changed credential would "
        "not force the store's recreation"
    )
    assert "v2.23" in configs, (
        "the configs block no longer records the minimum Compose version — "
        "inline content: needs v2.23.0+, and an operator on an older binary "
        "gets an unreadable-key error with no hint why"
    )
    for member in (
        '"identities"',
        '"name": "paa-root"',
        '"credentials"',
        '"accessKey"',
        '"secretKey"',
        '"actions"',
        '"Admin"',
        '"Read"',
        '"Write"',
        '"List"',
        '"Tagging"',
    ):
        assert member in configs, (
            f"the rendered identity is missing {member} — the file the "
            "seaweedfs service loads is not the identity the deployment "
            "needs"
        )


# ---- the gVisor override (issue #52) -------------------------------------
#
# Under gVisor's sandbox network stack a container cannot reach Docker's
# embedded DNS resolver at ``127.0.0.11`` — the only server that answers
# container names on the user-defined ``paa_net`` bridge. When the override
# put the ``paa`` daemon itself under ``runsc``, the daemon could not resolve
# ``postgres``/``redis``/``qdrant``/``seaweedfs`` and crash-looped at boot
# (``failed to resolve host 'postgres': [Errno -3] Temporary failure in name
# resolution``). A ``dns:`` entry does not substitute: on a user-defined
# network the container's resolv.conf points at ``127.0.0.11`` regardless of
# ``dns:``, and no upstream DNS server knows Docker's service names. The
# override therefore keeps runsc for the *worker* containers — the boundary
# that matters — and leaves the daemon on the default runtime. These tests
# pin that shape, so the daemon going back under runsc is a deliberate act
# that fails here loudly rather than a line that drifts in.

#: A service key at two-space indent, its own keys at four.
_OVERRIDE_SERVICE = re.compile(r"^  ([A-Za-z0-9_.-]+):\s*$")
_OVERRIDE_KEY = re.compile(r"^    ([A-Za-z0-9_.-]+):\s*(.*?)\s*$")


def _override_service_keys(path: Path) -> dict[str, dict[str, str]]:
    """Every service's *direct* keys (four-space indent) in a compose file.

    Read as text, like every other reader in this directory: PyYAML is not a
    dependency of this project. Only keys of the service itself are
    collected — anything nested one level deeper (``environment:`` entries at
    six spaces) has a longer indent and does not match.
    """
    services: dict[str, dict[str, str]] = {}
    service = ""
    in_services = False
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line[0].isspace():
            in_services = stripped == "services:"
            service = ""
            continue
        if not in_services:
            continue
        named = _OVERRIDE_SERVICE.match(line)
        if named is not None:
            service = named.group(1)
            services[service] = {}
            continue
        if not service:
            continue
        entry = _OVERRIDE_KEY.match(line)
        if entry is not None:
            services[service][entry.group(1)] = entry.group(2)
    return services


def test_the_gvisor_override_does_not_put_the_daemon_under_runsc() -> None:
    """runsc cannot reach Docker's embedded DNS, so the daemon stays on runc.

    The override used to set ``runtime: runsc`` on the ``paa`` service, and
    the daemon crash-looped: its resolver could not reach ``127.0.0.11``,
    where the ``postgres``/``redis``/``qdrant``/``seaweedfs`` names live and
    nowhere else does. The line remains in the file only as a commented
    escape hatch for a host whose gVisor reaches the embedded resolver —
    commented, so re-enabling it is a deliberate edit and not the default.
    """
    services = _override_service_keys(COMPOSE_GVISOR)
    assert "paa" in services, "the gvisor override has no paa service"
    for name, keys in services.items():
        assert "runtime" not in keys, (
            f"{name} is put under an explicit runtime ({keys['runtime']!r}) by "
            "the gvisor override — a daemon under runsc cannot reach Docker's "
            "embedded DNS (127.0.0.11) and crash-loops resolving its backing "
            "services (issue #52). Re-enabling it requires the documented "
            "evidence that the runsc host resolves container names."
        )
    # The escape hatch must stay discoverable: the file explains WHY the
    # daemon is off runsc, and keeps the line commented for a deliberate
    # re-enable on a host that can do it.
    text = COMPOSE_GVISOR.read_text(encoding="utf-8")
    assert "127.0.0.11" in text, (
        "the gvisor override no longer explains the embedded-DNS limitation "
        "that keeps the daemon off runsc"
    )
    assert re.search(r"^\s*#\s*runtime: runsc-uds\s*$", text, re.MULTILINE), (
        "the commented `runtime: runsc-uds` escape hatch is gone from the gvisor "
        "override — restore it, commented, so the re-enable path is visible"
    )


def test_the_gvisor_override_still_puts_the_worker_containers_under_runsc() -> None:
    """The DNS limitation must not be read as a reason to drop runsc entirely.

    The security-critical boundary is the *worker* containers the runtime
    spawns, and those are selected by ``PAA_SANDBOX__CONTAINER_RUNTIME``, not
    by the daemon's own ``runtime:`` key. The override still pins that
    variable to ``runsc`` — interpolated, so an operator can choose, with the
    safe default intact — and still pins the backend to ``docker`` so an
    "auto" probe cannot silently degrade it.
    """
    environment = _paa_environment(COMPOSE_GVISOR)
    runtime = environment.get("PAA_SANDBOX__CONTAINER_RUNTIME")
    assert runtime is not None, (
        "the gvisor override no longer sets PAA_SANDBOX__CONTAINER_RUNTIME — "
        "the worker containers would silently fall back to the base stack's "
        "default (runc), losing the gVisor boundary entirely"
    )
    assert "${" in runtime, (
        "PAA_SANDBOX__CONTAINER_RUNTIME is hard-coded in the gvisor override, "
        "so .env cannot override it — the safe default has to be interpolated"
    )
    assert _rendered(runtime) == "runsc", (
        f"the gvisor override defaults the worker runtime to "
        f"{_rendered(runtime)!r}, not runsc"
    )
    backend = environment.get("PAA_SANDBOX__BACKEND")
    assert backend is not None and "${" in backend, (
        "the gvisor override no longer declares an interpolated "
        "PAA_SANDBOX__BACKEND value — the operator's explicit backend "
        "selection must remain available"
    )
    assert _rendered(backend) == "docker", (
        "the gvisor override no longer defaults PAA_SANDBOX__BACKEND to "
        f"'docker' — it defaults to {_rendered(backend)!r}, so an 'auto' "
        "probe could silently degrade to host-process execution"
    )


def test_the_gvisor_override_is_structurally_valid_yaml() -> None:
    """The override stays a file Compose can read.

    PyYAML is not a dependency of this project, so this is a structural
    read, not a parse: YAML forbids tab characters outright, every top-level
    key sits at column zero, and the service names sit one level (two
    spaces) under ``services:``. Those checks would catch the accidents a
    hand edit produces — a tab pasted in, a key un-indented, a service
    dropped out of the map — without adding a dependency the runtime does
    not carry.
    """
    for path in COMPOSE_FILES:
        text = path.read_text(encoding="utf-8")
        tabbed = [
            number
            for number, line in enumerate(text.splitlines(), start=1)
            if "\t" in line and not line.lstrip().startswith("#")
        ]
        assert not tabbed, (
            f"{path.name} carries tab characters on lines {tabbed} — YAML "
            "forbids tabs in indentation and Compose would refuse the file"
        )
        top_level = [
            line for line in text.splitlines()
            if line and not line.startswith("#") and not line[0].isspace()
        ]
        assert top_level, f"{path.name} has no top-level keys"
        assert any(key.rstrip() == "services:" for key in top_level), (
            f"{path.name} declares no services: map"
        )
        for key in top_level:
            # A top-level line is either a bare key (`services:`) or a key
            # with a scalar value (`name: paa`) — never anything else.
            assert re.match(r"^[A-Za-z0-9_.-]+:(\s|$)", key), (
                f"{path.name} has a non-key line at the top level: {key!r}"
            )
    services = _override_service_keys(COMPOSE_GVISOR)
    assert "paa" in services, "the gvisor override declares no paa service"


def test_the_deployment_guide_agrees_the_daemon_stays_off_runsc() -> None:
    """The guide's gVisor section must match what the override actually does.

    The guide used to say the override ran the daemon under runsc "as defence
    in depth" and told the operator to comment that line out — the opposite
    of what the file now does. A reader who followed the guide would
    re-enable the crash. This pins the documented claim to the file's shape:
    the guide explains the embedded-DNS limitation, and no longer instructs
    anyone to comment the runtime line in.
    """
    guide = (REPO_ROOT / "docs" / "deployment" / "docker.md").read_text(
        encoding="utf-8"
    )
    assert "127.0.0.11" in guide, (
        "docs/deployment/docker.md no longer explains Docker's embedded-DNS "
        "limitation under runsc — restore the explanation the compose "
        "override's correctness depends on"
    )
    assert "comment that line out" not in guide, (
        "docs/deployment/docker.md still tells the operator to comment out "
        "`runtime: runsc` — the override now ships it commented already, so "
        "the instruction re-enables the issue #52 crash"
    )
    assert "itself under runsc as defence in depth" not in guide, (
        "docs/deployment/docker.md still claims the override runs the paa "
        "daemon under runsc — the daemon stays on the default runtime (issue "
        "#52)"
    )


def test_the_postgres_healthcheck_quotes_variable_interpolations() -> None:
    """The postgres healthcheck must quote its user and db variable expansions.

    Unquoted interpolations in a ``CMD-SHELL`` healthcheck let shell
    metacharacters in ``POSTGRES_USER`` or ``POSTGRES_DB`` be reinterpreted
    by ``/bin/sh`` (issue #368). Using ``"$$POSTGRES_USER"`` and
    ``"$$POSTGRES_DB"`` keeps Compose from splicing values into shell source
    and quotes the container-side expansions so ``pg_isready`` receives the
    literal values as single arguments.
    """
    block = _service_block(COMPOSE, "postgres")
    match = re.search(
        r"""test:\s*\["CMD-SHELL",\s*(?:'([^']*)'|"((?:[^"\\]|\\.)*)")\]""",
        block,
    )
    assert match is not None, (
        "the postgres service has no CMD-SHELL healthcheck"
    )
    raw = match.group(1)
    if raw is None:
        raw = match.group(2).replace(r"\"", '"').replace(r"\\", "\\")

    assert "pg_isready" in raw, (
        f"the postgres healthcheck no longer invokes pg_isready: {raw!r}"
    )

    quoted_token = re.compile(
        r'"\$\$(?:\{[A-Za-z_][A-Za-z0-9_]*\}|[A-Za-z_][A-Za-z0-9_]*)"'
    )
    for var in ("POSTGRES_USER", "POSTGRES_DB"):
        pattern = rf'"\$\$(?:\{{{var}\}}|{var})"'
        assert re.search(pattern, raw), (
            f"the postgres healthcheck does not use double-quoted $${var}: {raw!r}"
        )

    remainder = quoted_token.sub("", raw)
    assert "$" not in remainder, (
        f"the postgres healthcheck contains unquoted or improperly quoted "
        f"variable interpolation(s): {raw!r}"
    )

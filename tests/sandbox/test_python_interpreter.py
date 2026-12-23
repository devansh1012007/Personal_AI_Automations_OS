"""Each sandbox backend names the interpreter its entrypoints run under (#128).

The worker image has no host venv: a skill launched with the host's
``sys.executable`` fails before its entrypoint starts. The container backend
must name the image's own interpreter; host backends keep the host's.
"""

from __future__ import annotations

import sys

from paa.sandbox.docker_backend import DockerSandbox
from paa.sandbox.subprocess_backend import SubprocessSandbox


def test_docker_backend_runs_entrypoints_under_the_image_interpreter() -> None:
    assert DockerSandbox().python_interpreter() == "python3"


def test_host_backend_keeps_the_host_interpreter() -> None:
    assert SubprocessSandbox().python_interpreter() == sys.executable

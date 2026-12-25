"""The repository's version axes must agree, and this module is the lock.

The audit (F-22-04, agent-22) found three version literals that nothing
forced to agree: ``pyproject.toml`` says ``4.1.0``, ``src/paa/__init__.py``
says ``__version__ = "..."``, and the image pins say ``MAJOR.MINOR`` in
three files. No test asserted they matched; a silent drift in any one of
them is an image built from the wrong base or a package that reports the
wrong version, and neither is visible until something breaks.

The axes this module locks:

* **product version** — ``pyproject.toml``'s ``version`` and
  ``paa.__version__`` are the same semver;
* **image tag** — ``docker-compose.yml`` pins the numeric base tag
  exactly once (``paa-init``'s ``image: paa/runtime:X`` — the tag
  ``Dockerfile.embed`` FROMs and the workflows grep for; the ``paa``
  service's pin is the versionless derived ``paa/runtime:embed``, pinned
  separately below), ``Dockerfile.embed``'s ``FROM paa/runtime:X``, and
  the CI pins in ``.github/workflows/ci.yml`` (``PAA_BASE_IMAGE`` and the
  grep the embed job asserts with) all say the same ``X``;
* **the relation between them** — ``X`` is the product version's
  ``MAJOR.MINOR``. That is the repository's convention (``4.2`` for
  ``4.2.0``), and the deploy workflow derives its image tag the same
  way, so the relation is asserted, not assumed.

The ``FACADE_RUNTIME_VERSION`` axis is deliberately NOT locked here: it
is the pipeline facade's protocol version ("4.1"), a different axis by
design (the extensibility re-audit, F-01-05), and pinning it to the
product version would break that separation.
"""

from __future__ import annotations

import re
from pathlib import Path

import paa

REPO_ROOT = Path(__file__).resolve().parents[2]


def _pyproject_version() -> str:
    text = (REPO_ROOT / "pyproject.toml").read_text()
    match = re.search(r'^version = "([0-9]+\.[0-9]+\.[0-9]+)"$', text, re.M)
    assert match is not None, "pyproject.toml carries no version literal"
    return match.group(1)


def _image_tag() -> list[str]:
    """The numeric ``paa/runtime:X`` pins the compose file carries.

    Exactly one is expected today — ``paa-init``'s base-tag pin. The
    ``paa`` service pins the versionless derived ``paa/runtime:embed``
    tag instead (issue #58, ADR-0064); that pin is not a version axis and
    has its own lock below.
    """
    compose = (REPO_ROOT / "docker-compose.yml").read_text()
    pins = re.findall(r"^    image: paa/runtime:([0-9]+\.[0-9]+)$", compose, re.M)
    assert pins, "docker-compose.yml carries no paa/runtime image pins"
    return pins


class TestTheProductVersionAxis:
    def test_pyproject_agrees_with_the_package(self):
        assert paa.__version__ == _pyproject_version()

    def test_the_version_is_semver(self):
        # The relation to the image tag depends on this being three-part.
        assert re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+", _pyproject_version()
        ), "the product version must be MAJOR.MINOR.PATCH"


class TestTheImageTagAxis:
    def test_compose_pins_the_base_tag_once_and_the_embed_tag_once(self):
        """One numeric base pin (``paa-init``) and one embed pin (``paa``).

        The ``paa`` service builds the derived embeddings image by default
        (issue #58, ADR-0064), so the compose file's two ``paa/runtime``
        pins deliberately diverge: ``paa-init`` keeps the numeric base
        tag (the tag ``Dockerfile.embed`` FROMs and the workflows grep
        for), and ``paa`` pins the versionless ``paa/runtime:embed``.
        Exactly one of each: a second numeric pin would mean the two
        services build the same image again, and a second embed pin
        would mean two services drag the ~2 GB torch layer.
        """
        compose = (REPO_ROOT / "docker-compose.yml").read_text()
        base_pins = _image_tag()
        embed_pins = re.findall(r"^    image: paa/runtime:embed$", compose, re.M)
        assert len(base_pins) == 1, (
            f"expected exactly one numeric paa/runtime pin (paa-init's), "
            f"got {base_pins}"
        )
        assert len(embed_pins) == 1, (
            f"expected exactly one paa/runtime:embed pin (the paa service's), "
            f"got {embed_pins}"
        )

    def test_ci_pins_the_same_embed_tag(self):
        ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text()
        env = re.findall(r"PAA_EMBED_IMAGE: paa/runtime:embed", ci)
        assert env == ["PAA_EMBED_IMAGE: paa/runtime:embed"], (
            f"ci.yml PAA_EMBED_IMAGE pins {env}"
        )

    def test_dockerfile_embed_pins_the_same_tag(self):
        embed = (REPO_ROOT / "Dockerfile.embed").read_text()
        froms = re.findall(r"^FROM paa/runtime:([0-9]+\.[0-9]+)$", embed, re.M)
        assert froms == _image_tag()[:1], (
            f"Dockerfile.embed pins {froms}; compose pins {_image_tag()}"
        )

    def test_ci_pins_the_same_tag(self):
        ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text()
        env = re.findall(r"PAA_BASE_IMAGE: paa/runtime:([0-9]+\.[0-9]+)", ci)
        grep = re.findall(
            r"grep -q '\^FROM paa/runtime:([0-9]+\.[0-9]+)\$' Dockerfile.embed", ci
        )
        assert env == _image_tag()[:1], f"ci.yml PAA_BASE_IMAGE pins {env}"
        assert grep == _image_tag()[:1], f"ci.yml's grep asserts {grep}"


class TestTheRelationBetweenTheAxes:
    def test_the_image_tag_is_the_products_major_minor(self):
        major, minor, _patch = _pyproject_version().split(".")
        assert _image_tag()[:1] == [f"{major}.{minor}"], (
            "the image tag must be the product version's MAJOR.MINOR — "
            "the deploy workflow derives its tag the same way"
        )

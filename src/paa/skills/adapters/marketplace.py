"""Installed marketplace packages — ``provider='marketplace'`` (RFC §8).

The fourth modality the adapter contract was drawn for (see
:mod:`paa.skills.adapters.base`'s own docstring): a package that came
through the five-gate installer
(:mod:`paa.chat.extensions` staging + :mod:`paa.marketplace.installer`
gates), whose gated bytes live in the installed layout
``PAA_HOME/skills/installed/<skill_name>/<version>/`` [FACT
extensions.py:112-116]. Until now those bytes were activated as
``provider='claw_hub'`` — indistinguishable in the registry from a
personal drop-zone skill — and the ``'marketplace'`` value the contract
vocabulary and the schema CHECK both already admit was dead everywhere.

What this adapter adds is the *label and provenance*, not a new
execution mechanic:

* **discover** walks the installed layout, picks the highest semver
  staged per skill, builds the contract through the claw_hub builder
  (the staged bytes are claw-format SKILL.md + entrypoint — the smoke
  gate ran them under the same mount contract), and re-stamps
  ``provider='marketplace'`` plus the staged ``source_uri`` through
  :meth:`SkillContract.parse`, the canonical re-validating
  constructor for derived input.
* **invoke** delegates to a composed ClawHubAdapter. The claw invoke
  reads the skill directory from the contract's own
  ``invocation.working_dir``/``entrypoint_file`` — not from the
  adapter's root — so delegation runs the exact subprocess, read-only
  mount and ``--paa-args`` JSON delivery the smoke gate pinned,
  and this adapter cannot drift from claw's containment behaviour.

Why composing beats re-implementing: the marketplace adapter's honest
job is provenance and selection (which staged version is live), while
the execution mechanic already exists, is sandbox-pinned by the
installer's smoke gate, and would only regress if duplicated.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

import structlog

from paa.core.errors import SkillContractError
from paa.skills.adapters.base import SkillAdapter, SkillResult
from paa.skills.adapters.claw_hub import ClawHubAdapter
from paa.skills.contracts import SEMVER_PATTERN, SkillContract

if TYPE_CHECKING:
    from paa.sandbox.base import Sandbox
    from paa.skills.adapters.base import SecretProvider

__all__ = ["MarketplaceAdapter"]

log = structlog.get_logger(__name__)


# Keep the filesystem selector aligned with the contract's canonical SemVer grammar.
_SEMVER_RE = re.compile(SEMVER_PATTERN)


def _semver_key(version: str) -> tuple[Any, ...]:
    """SemVer precedence key, with a deterministic tie-break for build metadata.

    Core components compare numerically; a release outranks every prerelease
    of the same core; prerelease identifiers compare in order, with numeric
    identifiers ordered numerically and below non-numeric identifiers.
    Build metadata does not affect SemVer precedence, so the original string
    is used only to make equal-precedence build variants deterministic.
    Invalid directory names sort below every valid contract version.
    """
    match = _SEMVER_RE.fullmatch(version)
    if match is None:
        return (-1, -1, -1, 0, (), version)
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    prerelease = match.group(4)
    if prerelease is None:
        return (major, minor, patch, 1, (), version)
    identifiers = tuple(
        (0, int(token), "") if token.isdigit() else (1, 0, token)
        for token in prerelease.split(".")
    )
    return (major, minor, patch, 0, identifiers, version)


class MarketplaceAdapter(SkillAdapter):
    """Serves the skills staged by the marketplace install flow.

    ``installed_root`` is ``PAA_HOME/skills/installed`` — the directory
    the five-gate flow stages into, and therefore the provenance
    boundary: a skill discovered here passed the installer's gates by
    construction, which is exactly the fact the ``'marketplace'``
    provider label records in the registry.
    """

    def __init__(self, installed_root: Path | str) -> None:
        self._installed_root = Path(installed_root)
        # PLAN:marketplace-adapter:C01 — composed, not subclassed: the claw
        # builder/invoker is the execution mechanic; this adapter owns the
        # label, the selection and the provenance re-stamp.
        self._claw = ClawHubAdapter(self._installed_root)

    @property
    def provider(self) -> str:
        return "marketplace"

    # -- discovery --------------------------------------------------------

    async def discover(self) -> list[SkillContract]:
        """Build one marketplace contract per installed skill.

        Walks ``installed/<skill_name>/<version>/`` and picks the highest
        semver staged per skill — the live version is a selection this
        adapter owns, and lexical order would pick ``1.9.0`` over
        ``1.10.0``. A skill directory that cannot yield a contract is
        skipped with a warning, the same tolerance
        :meth:`ClawHubAdapter.discover` applies to a malformed download:
        one broken staging must not hide its siblings.
        """
        contracts: list[SkillContract] = []
        for skill_dir in self._latest_staged_dirs():
            try:
                contracts.append(self._build_contract(skill_dir))
            except SkillContractError as exc:
                log.warning(
                    "skills.marketplace.skipped",
                    directory=str(skill_dir),
                    detail=str(exc),
                )
        return contracts

    def _latest_staged_dirs(self) -> list[Path]:
        """The highest-semver staged directory per installed skill name."""
        if not self._installed_root.is_dir():
            return []
        found: list[Path] = []
        for name_dir in sorted(self._installed_root.iterdir()):
            if not name_dir.is_dir() or name_dir.name.startswith("."):
                # Scratch dirs (the claw invoke's ``.paa_run_*`` workspaces
                # live beside staged skills' parents, dot-prefixed) are not
                # staged packages.
                continue
            versions = [v for v in name_dir.iterdir() if v.is_dir() and not v.name.startswith(".")]
            if not versions:
                continue
            latest = max(versions, key=lambda v: _semver_key(v.name))
            found.append(latest)
        return found

    def _build_contract(self, staged: Path) -> SkillContract:
        """Re-stamp the claw-built contract with marketplace provenance.

        The staged bytes are claw-format, so the claw builder reads the
        ``SKILL.md``; the re-stamp goes through
        :meth:`SkillContract.parse` — the same re-validating round trip
        the activation flow's name fix uses — so a corrupt tree still
        refuses loudly instead of registering half-labelled data. The
        staged *layout* is the identity the install flow gated and
        journalled, so both segments it carries win over whatever the
        SKILL.md says: the name segment (the claw dir-name fallback
        would otherwise register under the *version* segment and
        collide across skills) and the version segment (the staged
        tree's version is the selection basis — a stale frontmatter
        version must not relabel a newer staging).
        """
        claw_contract = self._claw.build_contract(staged)
        return SkillContract.parse(
            {
                **claw_contract.model_dump(),
                "skill_name": staged.parent.name,
                "version": staged.name,
                "provider": "marketplace",
                "source_uri": staged.resolve().as_uri(),
            }
        )

    # -- invocation --------------------------------------------------------

    async def invoke(
        self,
        contract: SkillContract,
        arguments: dict[str, Any],
        *,
        sandbox: Sandbox | None,
        timeout: float | None,  # noqa: ASYNC109 - deliberate per-call budget in the adapter API
        secret_broker: SecretProvider | None = None,
    ) -> SkillResult:
        """Run the staged entrypoint under ``sandbox``, via the claw mechanic.

        Delegation, not re-implementation: the claw invoke reads the skill
        directory from the contract's own
        ``invocation.working_dir``/``entrypoint_file``, mounts it
        read-only, delivers arguments through a JSON file in the writable
        workspace, and expects one JSON object on stdout — the same
        contract the installer's smoke gate pinned, so a marketplace
        dispatch runs exactly what the gates cleared.
        """
        return await self._claw.invoke(
            contract,
            arguments,
            sandbox=sandbox,
            timeout=timeout,
            secret_broker=secret_broker,
        )

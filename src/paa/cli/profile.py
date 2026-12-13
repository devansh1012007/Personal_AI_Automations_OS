"""``paa profile`` — the operator's door over the policy-profile vocabulary.

Three verbs over one vocabulary (P0.4, ADR-0056), on the print-don't-write
contract ``paa mode`` set: ``list`` renders the shipped set (the four names
and their order are the contract), ``show`` resolves one profile — or the
configured one — to its enforcement facts, and ``set`` prints the env line.
Persistence is the operator's .env, never a hidden state mutation by a read
verb.

Every refusal here is the exact two-line shape (name, then the full
vocabulary) with exit 1: a labeller that refuses without saying what is
valid teaches nothing (NPS:252 — "a string label that does not map to
enforcement is not a policy profile").
"""

from __future__ import annotations

from typing import Final

import typer
from rich.console import Console
from rich.table import Table

from paa.core.errors import PaaError
from paa.core.types import Permission
from paa.ledger.profiles import (
    PROFILE_DIGESTS,
    PROFILE_SPECS,
    PROFILE_VERSION,
    PolicyProfile,
    resolve,
)

profile_app = typer.Typer(
    help="The policy profiles (P0.4): list, show, set.",
    no_args_is_help=True,
)

console = Console()

#: The one-line guarantee each profile's name stands for (NEW_PRODUCT_SPEC.md
#: :245-249, verbatim intent). Shown by ``list`` beside the digest, so the
#: vocabulary reads as enforcement, not as labels.
_GUARANTEES: Final[dict[PolicyProfile, str]] = {
    PolicyProfile.READ_ONLY: (
        "no workspace writes, no shell mutation, no Git mutation"
    ),
    PolicyProfile.WORKSPACE_WRITE: (
        "workspace-scoped edits and tests; writes outside the workspace denied"
    ),
    PolicyProfile.ASK_ON_SENSITIVE: (
        "human decision required for sensitive capabilities"
    ),
    PolicyProfile.CI_VERIFY_ONLY: (
        "no agent execution — verify bundle and policy only"
    ),
}

#: The refusal vocabulary line (binding, D1.7): the full set, every time.
_VOCABULARY_LINE: Final[str] = (
    "one of: read_only, workspace_write, ask_on_sensitive, ci_verify_only"
)


def _resolve_or_refuse(name: str) -> PolicyProfile:
    """Strict resolution with the two-line CLI refusal (exit 1).

    No normalization at this door either — ``READ_ONLY`` and
    ``" read_only"`` are not profiles (the resolve() rule, mirrored).
    """
    try:
        return resolve(name)
    except PaaError:
        console.print(f"[red]unknown profile {name!r}[/red]")
        console.print(f"[red]{_VOCABULARY_LINE}[/red]")
        raise typer.Exit(1) from None


def _render(target: PolicyProfile) -> Table:
    """The enforcement facts of one profile — show's whole output."""
    spec = PROFILE_SPECS[target]
    granted = sorted(p.value for p in spec.mode.granted)
    # The matrix row IS the grant truth (one grant truth, ADR-0056): denied
    # is its complement over the permission vocabulary, read from the same
    # row so show can never contradict the enforcement.
    denied = sorted(p.value for p in Permission if p not in spec.mode.granted)
    table = Table("fact", "value", title=f"profile {target.value}")
    table.add_row("implied mode", spec.mode.value)
    table.add_row("granted permissions", ", ".join(granted))
    table.add_row("denied permissions", ", ".join(denied))
    table.add_row(
        "recorder mode",
        spec.recorder_mode or "no harness — agent execution refused",
    )
    table.add_row(
        "sandbox posture",
        f"allow_network={str(spec.allow_network).lower()} (network default-deny)",
    )
    table.add_row(
        "agent execution",
        f"allow_agent_exec={str(spec.allow_agent_exec).lower()}",
    )
    table.add_row("profile_version", PROFILE_VERSION)
    table.add_row("profile_digest", PROFILE_DIGESTS[target])
    return table


@profile_app.command("list")
def profile_list() -> None:
    """The shipped set — the four names, their modes, guarantees, digests."""
    table = Table("profile", "mode", "guarantee", "digest")
    for profile, spec in PROFILE_SPECS.items():
        table.add_row(
            profile.value,
            spec.mode.value,
            _GUARANTEES[profile],
            PROFILE_DIGESTS[profile][:12],
        )
    console.print(table)


@profile_app.command("show")
def profile_show(
    name: str | None = typer.Argument(
        None,
        help="A profile name; default is the configured one (PAA_POLICY__PROFILE).",
    ),
) -> None:
    """Resolve one profile (or the configured one) to its enforcement facts."""
    if name is None:
        from pydantic import ValidationError

        from paa.config import get_settings

        try:
            configured = get_settings().policy.profile
        except ValidationError as exc:
            console.print(f"[red]invalid configuration:[/red] {exc}")
            raise typer.Exit(1) from None
        if configured is None:
            # No profile configured: say so honestly rather than pretending
            # a mode-only run carries a mapping (a fake vocabulary member is
            # how NPS:252 violations are born).
            console.print("none (mode-only)")
            return
        console.print(_render(configured))
        return
    console.print(_render(_resolve_or_refuse(name)))


@profile_app.command("set")
def profile_set(
    name: str = typer.Argument(..., help="The profile to run under."),
) -> None:
    """Show how to set the profile (persisted via env/.env) — never writes it."""
    target = _resolve_or_refuse(name)
    console.print(
        f"Set [bold]PAA_POLICY__PROFILE={target.value}[/bold] in your environment "
        f"or .env to run under the {target.value} profile."
    )

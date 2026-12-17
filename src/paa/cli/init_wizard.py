"""``paa init`` — the onboarding wizard (W9 C9.6; the design is
``docs/plans/2026-11-27-polish-roadmap.md`` §1).

A first-run operator meets ``paa doctor`` — good, it never overstates — but
has no guided path from zero to a first green loop. The wizard walks the
doctor's own checklist in order (home directory, storage backend, sandbox
backend probe, model provider, permission mode), writes each **unset** key
into the ``.env`` of the current working directory with the why as a comment
beside it — the file teaches while it configures — and ends by offering the
scaffold door, ``paa pipeline new`` (printed, never run: the wizard
configures, it does not author). The sixth step, "harness and repository",
is a PROBE like the sandbox step: it reports the supported harnesses and the
repository the run doors need, and writes no key — selection surfaces as
reported facts plus the door that acts on them (§6.1 step 3).

Three rules shape the module, and each is the design's own:

* **The default run is non-interactive.** The roadmap's boundary is "the
  wizard never edits an existing setting without naming the old value and
  asking" — and the asking half cannot be driven from a test runner. So the
  default *reports*: a key that is already set, in the environment or in
  ``.env``, is printed with its current value, its source and the why, and
  is left untouched. ``--interactive`` is the asking half: it prompts before
  any write, and offers replacement only after naming the old value.
* **The sandbox step reuses the doctor's own probe** —
  :func:`paa.sandbox.base.collect_sandbox_facts` and
  :func:`paa.sandbox.base.sandbox_report_rows`, the same helpers
  ``paa doctor`` renders its rows with — so the wizard cannot report a
  different truth than the doctor on the same host. The degradation is
  *stated*, never silent: ``auto`` degrades, it never fails, and when the
  strongest reachable containment is process-level the wizard says so in its
  own voice, not only in the factory's log line.
* **Exit contract like every door**: 0 configured, 1 a step refused (the
  reason named), 2 usage (typer's own).

Idempotent by construction: a re-run finds every key already set, reports
each with its value and why, and writes nothing — the ``.env`` is
byte-identical after the second run.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import rich.markup
import typer
from dotenv import dotenv_values
from rich.console import Console

from paa.sandbox.base import IsolationLevel, collect_sandbox_facts, sandbox_report_rows

if TYPE_CHECKING:
    from collections.abc import Sequence

    from paa.config import Settings
    from paa.runtime import Runtime

__all__ = ["run_wizard"]

console = Console()

#: The file the wizard writes — the same file, in the same place, both config
#: layers read (pydantic-settings for the ``PAA_*`` fields,
#: :func:`paa.config.dotenv_value` for the name-configured secrets): the
#: current working directory. Writing anywhere else would configure a file
#: nothing reads.
_ENV_FILENAME = ".env"

#: Written once, when the wizard creates the file: the first thing a reader
#: meets is the contract — what wrote this file, and what a re-run does.
_FILE_HEADER = (
    "# paa init wrote the unset keys below, each with its why beside it —\n"
    "# the file teaches while it configures. Re-run `paa init` any time:\n"
    "# keys that are already set are reported and never changed.\n"
)

#: The scaffold door the wizard ends on. Printed, never executed: the wizard
#: configures, it does not author — and the operator types the command that
#: creates their first loop themselves (the C9.5 kit is the natural "first
#: loop", proven green through the gates as part of its own tests).
_SCAFFOLD_OFFER = "paa pipeline new my-first-loop"


# ---------------------------------------------------------------------------
# The .env writer: writes only unset keys, each with its why beside it
# ---------------------------------------------------------------------------


def _format_value(value: str) -> str:
    """Quote a value only when dotenv would otherwise misread it.

    python-dotenv starts an inline comment at an unquoted `` #`` and ends the
    value at the newline, so a path carrying either would silently lose its
    tail — a misconfigured runtime written by the very tool that exists to
    prevent one. Everything else stays unquoted: the file a human reads
    should be the file a human would have typed.
    """
    if any(ch in value for ch in ('"', "#", " ", "'")):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def env_file_values(path: Path) -> dict[str, str]:
    """The non-empty keys of a ``.env`` file — the file's own view.

    The same parse :func:`paa.config.dotenv_value` performs (unset-spelled
    keys dropped, ``os.environ`` deliberately untouched), so the wizard's
    "is this key already set?" answer agrees with the layer that reads the
    file for real.
    """
    if not path.is_file():
        return {}
    parsed = dotenv_values(path)
    return {k: v for k, v in parsed.items() if v}


@dataclass(frozen=True)
class SettingOutcome:
    """What one write attempt found: written, or already set and named.

    The boundary rule is "never edit an existing setting without naming the
    old value" — a bare ``False`` return would be the silent half of that
    violation, so the outcome carries the existing value for the caller to
    name.
    """

    key: str
    written: bool
    value: str


def append_setting(
    path: Path, key: str, value: str, why: Sequence[str]
) -> SettingOutcome:
    """Append one key with its why as comments; never touch a key already there.

    The never-overwrite half of the boundary lives here, in the writer, so
    it holds for every caller: a key present in the file is *reported*
    through the outcome, not rewritten. The environment is the caller's
    half — the environment wins over ``.env``, so a key set there is not
    writable from this file at all.
    """
    existing = env_file_values(path)
    if key in existing:
        return SettingOutcome(key=key, written=False, value=existing[key])
    lines = [f"# {line}" for line in why]
    lines.append(f"{key}={_format_value(value)}")
    block = "\n".join(lines) + "\n"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text.strip():
        # A blank line between blocks, and never a leading one: the file a
        # human reads should stay the file a human would have typed.
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + block
    else:
        text = _FILE_HEADER + block
    path.write_text(text, encoding="utf-8")
    return SettingOutcome(key=key, written=True, value=value)


def replace_setting(
    path: Path, key: str, value: str, why: Sequence[str]
) -> SettingOutcome:
    """Replace one key's line — and its comment block — in place.

    Reached only from ``--interactive``, after the old value was named and
    the operator answered yes: the asking half of the boundary. The default
    run never calls this — it reports and moves on.

    The key is located the same way :func:`env_file_values` parses it —
    ``export KEY=…``, an indented line and spaces around ``=`` all name the
    key to dotenv — because a locator that only matched the canonical
    ``KEY=`` spelling would fall back to the append path, be declined by
    the append path's own already-set check, and report a replace that
    never happened. The outcome says what actually happened, so the caller
    never prints success on a silent no-op. A key the caller believed
    present but is not falls back to the append path rather than silently
    doing nothing.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    # One key line, any spelling dotenv accepts: optional leading space,
    # optional ``export `` prefix, the key, optional space, then ``=``.
    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(key)}\s*=")
    at = next((i for i, line in enumerate(lines) if pattern.match(line)), None)
    if at is None:
        return append_setting(path, key, value, why)
    start = at
    # The walk consumes the contiguous comment block above the key — and
    # stops at the file header: ``_FILE_HEADER`` is written directly
    # adjacent to the first key's block (no blank line between), so an
    # unbounded walk would eat the three contract lines along with the
    # why-block. Blocks further down are blank-line separated, so only the
    # first key needs this boundary.
    header_lines = tuple(line for line in _FILE_HEADER.splitlines() if line)
    while (
        start > 0
        and lines[start - 1].startswith("#")
        and lines[start - 1] not in header_lines
    ):
        start -= 1
    block = [f"# {line}" for line in why]
    block.append(f"{key}={_format_value(value)}")
    lines[start : at + 1] = block
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return SettingOutcome(key=key, written=True, value=value)


# ---------------------------------------------------------------------------
# The checklist: the doctor's own, in the roadmap's order
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SettingEntry:
    """One ``.env`` key the wizard owns.

    :param key: the environment spelling — prefix and nested delimiter
        included (``PAA_STORAGE__BACKEND_RELATIONAL``), exactly as the
        settings layer reads it.
    :param value: what the wizard writes when the key is unset. Each is the
        first-run default the runtime itself would choose, written out so
        the file *names* the knob — the wizard teaches, it does not decide
        anything the defaults do not already decide.
    :param why: the comment block written beside the key — the reason the
        knob exists and the reason for this value, stated in the file so the
        configuration explains itself.
    """

    key: str
    value: str
    why: tuple[str, ...]


@dataclass(frozen=True)
class WizardStep:
    """One checklist row.

    ``probes_sandbox`` marks the one step whose substance is a probe rather
    than a write: the doctor's own sandbox facts, re-rendered by the same
    helper the doctor uses. ``probes_harness`` marks the other such step —
    the §6.1 "select a supported harness and repository" facts, reported
    and written nowhere.
    """

    label: str
    entries: tuple[SettingEntry, ...]
    probes_sandbox: bool = False
    probes_harness: bool = False


def _checklist(settings: Settings) -> list[WizardStep]:
    """The doctor's own checklist, in the roadmap's order.

    The order is load-bearing (roadmap §1): home directory, storage
    backend, sandbox backend probe, model provider, permission mode — the
    order a first-run operator's dependencies actually resolve in. No home,
    no state; no substrate, no ledger; no sandbox, no step runs anywhere;
    no model, no loop; no mode, no authorisation for any of it.
    """
    return [
        WizardStep(
            label="home directory",
            entries=(
                SettingEntry(
                    key="PAA_HOME",
                    value=str(settings.home),
                    why=(
                        "Roots every path the runtime owns (ledger, vault, cold lake,",
                        "workspaces) — deliberately outside the repo so `git clean` can",
                        "never eat the ledger.",
                    ),
                ),
            ),
        ),
        WizardStep(
            label="storage backend",
            entries=(
                SettingEntry(
                    key="PAA_STORAGE__BACKEND_RELATIONAL",
                    value="sqlite",
                    why=(
                        "The embedded relational engine: the ledger runs on a local",
                        "file, so the first loop needs no server. Point it at postgres",
                        "(with PAA_STORAGE__POSTGRES_DSN) for the server topology.",
                    ),
                ),
            ),
        ),
        WizardStep(
            label="sandbox backend probe",
            probes_sandbox=True,
            entries=(
                SettingEntry(
                    key="PAA_SANDBOX__BACKEND",
                    value="auto",
                    why=(
                        '"auto" probes the container backend first and degrades to the',
                        "subprocess jail when none is reachable, stating which one",
                        "answered; `paa doctor` re-reports the live truth any time.",
                    ),
                ),
            ),
        ),
        WizardStep(
            label="model provider",
            entries=(
                SettingEntry(
                    key="PAA_MODELS__LOCAL_PROVIDER",
                    value="echo",
                    why=(
                        "The offline echo provider: deterministic, no network, no key —",
                        "a first loop that works with nothing else configured. Point this",
                        "at a registry row (ollama, openrouter, anthropic, ...) when you",
                        "have a model to drive.",
                    ),
                ),
                SettingEntry(
                    key="PAA_MODELS__ESCALATION_PROVIDER",
                    value="none",
                    why=(
                        '"none" keeps escalation off: no key exists on this machine yet,',
                        "so the first loop is air-gapped on purpose. Set a provider row",
                        "(and its key env) when you want the frontier tier.",
                    ),
                ),
            ),
        ),
        WizardStep(
            label="permission mode",
            entries=(
                SettingEntry(
                    key="PAA_POLICY__MODE",
                    value="ASK",
                    why=(
                        "ASK prompts before every state-changing call — the honest",
                        "first-run posture. `paa mode auto` shows how to graduate once",
                        "the loops have earned it.",
                    ),
                ),
            ),
        ),
        # §6.1 step 3 ("Select a supported harness and repository") as a
        # PROBES-ONLY step, appended last: it depends on nothing above and
        # blocks nothing below, so the load-bearing dependency order of the
        # first five is unchanged. A settings key for a default harness would
        # make the wizard author a choice the run doors already take as an
        # option (--harness); the step reports the supported harnesses and
        # the repository instead, and the door line shows where selection
        # actually happens. Writes no key — by construction here, and pinned
        # by tests/cli/test_init.py's key-set pins, which survive untouched.
        WizardStep(label="harness and repository", entries=(), probes_harness=True),
    ]


# ---------------------------------------------------------------------------
# The walk
# ---------------------------------------------------------------------------


def _print_why(console: Console, entry: SettingEntry) -> None:
    """The why on the console as well as in the file.

    The report a re-run gives an already-set key is the same teaching a
    first run writes beside it — idempotency that explains, not just
    declines.
    """
    for line in entry.why:
        console.print(f"  [dim]# {line}[/dim]")


def _apply_entry(
    console: Console, env_path: Path, entry: SettingEntry, *, interactive: bool
) -> None:
    """Apply one entry: write it when unset, report it when set — named."""
    from_environment = os.environ.get(entry.key)
    # ``is not None``: an exported-but-empty value is set (pydantic-settings
    # reads it as ""), so writing the default here would be exactly the
    # silent no-op the report below exists to prevent.
    if from_environment is not None:
        # The environment wins over .env, so a write here would be a silent
        # no-op — the wizard names the value and its source instead, and the
        # change belongs where the operator set it.
        console.print(
            f"  [green]already set:[/green] "
            f"{entry.key}={rich.markup.escape(from_environment)} "
            "(from your environment — it wins over .env, left as-is)"
        )
        _print_why(console, entry)
        return
    existing = env_file_values(env_path).get(entry.key)
    if existing is not None:
        # The asking half of the boundary: the old value is named in the
        # question, and the default answer keeps it. Short-circuit order
        # matters — the prompt fires only when there is a value to replace.
        if interactive and typer.confirm(
            f"  {entry.key} is {existing!r} in .env — replace with "
            f"{entry.value!r}?",
            default=False,
        ):
            outcome = replace_setting(env_path, entry.key, entry.value, entry.why)
            if outcome.written:
                console.print(
                    f"  [green]replaced[/green] {entry.key}="
                    f"{rich.markup.escape(entry.value)} "
                    f"(was {rich.markup.escape(existing)})"
                )
            else:
                # The replace was confirmed but did not happen (the line
                # could not be located and the append path declined): the
                # boundary rule is that a setting never changes without
                # saying so — a silent no-op reported as "replaced" would
                # be a false success.
                console.print(
                    f"  [yellow]not replaced:[/yellow] {entry.key} stays "
                    f"{rich.markup.escape(repr(outcome.value))} — the line "
                    f"could not be located in {env_path}"
                )
            _print_why(console, entry)
            return
        console.print(
            f"  [green]already set:[/green] "
            f"{entry.key}={rich.markup.escape(existing)} "
            "(from .env — left untouched)"
        )
        _print_why(console, entry)
        return
    value = entry.value
    if interactive:
        value = typer.prompt(f"  {entry.key}", default=entry.value)
    append_setting(env_path, entry.key, value, entry.why)
    console.print(
        f"  [green]wrote[/green] {entry.key}={rich.markup.escape(value)} "
        f"-> {env_path}"
    )
    _print_why(console, entry)


async def _report_sandbox_probe(console: Console, runtime: Runtime) -> None:
    """The doctor's own sandbox rows, and the degradation stated out loud.

    The facts come from :func:`collect_sandbox_facts` and render through
    :func:`sandbox_report_rows` — the same helpers ``paa doctor`` uses — so
    the two surfaces cannot disagree on the same host. The one thing the
    doctor leaves to the factory's log line (``auto`` degrading to
    process-level isolation), the wizard states in its own voice: a wizard
    that left the operator believing containment is stronger than it is
    would be worse than no wizard.
    """
    sandbox = runtime.sandbox
    if sandbox is None:
        console.print("  probe: none (dry-run) — no step executes anywhere")
        return
    facts = await collect_sandbox_facts(sandbox)
    rows = sandbox_report_rows(facts)
    if not rows:
        console.print("  probe: none (dry-run) — no step executes anywhere")
        return
    for label, value in rows:
        # Escaped: a backend's self-report is data, and the doctor's own
        # escape-before-the-table rule exists because rich reads brackets as
        # markup — a diagnostic that fails to render is a diagnostic that
        # lies by omission.
        console.print(f"  {label}: {rich.markup.escape(value)}")
    level: IsolationLevel = sandbox.isolation_level
    if not level.is_real_containment:
        if level is IsolationLevel.NONE:
            detail = "nothing executes at all (dry-run)"
        else:
            detail = (
                "a workspace jail, resource caps and an AST pre-scan only — no "
                "namespace-or-better backend answered the probe"
            )
        console.print(
            f"  [yellow]degradation:[/yellow] the effective isolation is "
            f"{level.name}-level: {detail}. `paa doctor` reports the same "
            "truth (docs/adr/0006)."
        )


def _git_rev_parse(git: str, args: list[str]) -> tuple[int, str] | str:
    """One bounded ``git rev-parse`` in the wizard's own cwd.

    ``git`` is the absolute path ``shutil.which`` resolved (the caller
    refuses its absence before this runs), so a later ``PATH`` change
    cannot swap the binary mid-probe — the same discipline as the attest
    bundle's git queries. Returns ``(returncode, stdout)`` on a completed
    run, or the exception class name when the call could not be run or
    finish within the bound. Both git calls of step 6 go through this one
    guard so the named-failure rule holds for the whole probe: an
    unguarded second call would let a ``TimeoutExpired`` — a
    ``subprocess.SubprocessError``, *not* an ``OSError`` — escape the
    walk's write-failure catch and replace the named line with a
    traceback.
    """
    try:
        proc = subprocess.run(  # noqa: S603 — argv is a literal, resolved above
            [git, "rev-parse", *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return type(exc).__name__
    return proc.returncode, proc.stdout


def _repository_fact() -> str:
    """The repository half of step 6, as one honest fact.

    Two bounded ``git rev-parse`` calls in the wizard's own cwd: is this a
    work tree, and which branch is checked out. A directory that is not a
    repository is a *named* fact, never a swallowed failure — the run doors'
    bundle diff evidence needs a repository, and an operator selecting one
    for §6.1 step 3 must be told before the first run, not after. Git's own
    absence on PATH is named the same way. A probe that cannot answer is a
    named line, not a refusal: the walk's exit contract covers write
    failures only.
    """
    git = shutil.which("git")
    if git is None:
        return (
            "repository: git unavailable (no git on PATH) — bundle diff "
            "evidence needs one"
        )
    inside = _git_rev_parse(git, ["--is-inside-work-tree"])
    if isinstance(inside, str):
        return (
            f"repository: git probe failed ({inside}) — bundle "
            "diff evidence needs a repository"
        )
    if inside[0] != 0 or inside[1].strip() != "true":
        return "repository: not a git repository — bundle diff evidence needs one"
    branch = _git_rev_parse(git, ["--abbrev-ref", "HEAD"])
    branch_name = (
        branch[1].strip()
        if not isinstance(branch, str) and branch[0] == 0
        else "unknown"
    )
    return f"repository: {Path.cwd()} (git, branch {branch_name})"


def _report_harness_probe(console: Console) -> None:
    """Step 6's substance: the supported harnesses and the repository.

    PROBES-ONLY — nothing here writes a key. The harness rows are the
    registry's *declared* facts (mediation, evidence tier, version range,
    disclosed bypasses), escaped like every probe report in this module:
    a backend's self-report is data, and rich reads brackets as markup.
    The repository fact comes from the two bounded git probes in the
    wizard's own cwd. The door lines show where selection actually
    happens — the run doors take ``--harness``; the wizard reports, the
    doors act (the same charter as the scaffold offer: the wizard
    configures, it does not author).
    """
    from paa.evals.harnesses import known_adapters

    adapters = known_adapters()
    if adapters:
        console.print("  registered harnesses (the registry's declared facts):")
        for adapter in adapters:
            line = (
                f"{adapter.harness_id} · mediation {adapter.mediation} · "
                f"tier {adapter.evidence_tier} · "
                f"{adapter.version_range or 'version unclaimed'} · "
                f"{len(adapter.known_bypasses)} known bypasses"
            )
            console.print(f"  {rich.markup.escape(line)}")
    else:
        console.print("  harness registry: no adapters registered")
    console.print(f"  {rich.markup.escape(_repository_fact())}")
    console.print(
        "  start a run: paa record run -- <harness-cmd>  (--no-attest skips "
        "the attested bundle)"
    )
    console.print(
        "  start a thread: paa thread new <title> --harness <id>  (--record "
        "adds the flight recorder)"
    )


async def run_wizard(console: Console, *, interactive: bool = False) -> int:
    """Walk the checklist and write the unset keys; returns the exit code.

    0 configured; 1 a step refused, the reason named. The runtime is built
    once, up front — the same build ``paa doctor`` performs — because the
    sandbox step's probe needs a live backend, and a runtime that cannot
    build is a refusal the operator should meet *before* anything is
    written, not a half-configured ``.env`` afterwards.
    """
    from pydantic import ValidationError

    from paa.config import get_settings

    env_path = Path.cwd() / _ENV_FILENAME
    try:
        settings = get_settings()
    except ValidationError as exc:
        detail = "; ".join(str(err.get("msg", "")) for err in exc.errors())
        # Escaped like every report here: the detail embeds operator
        # configuration values, and rich reads brackets as markup.
        console.print(f"[red]invalid configuration:[/red] {rich.markup.escape(detail)}")
        return 1
    except (OSError, UnicodeDecodeError) as exc:
        # The settings build is the door's *first* read of the operator's
        # ``.env`` — pydantic-settings reads the same file the walk writes,
        # so a legacy or binary .env raises UnicodeDecodeError (a ValueError,
        # not an OSError) here, before the walk's own write-failure catch
        # exists. A file the wizard cannot even read must meet the same
        # named refusal, not a traceback: nothing has been written yet, so
        # "cannot read" is the honest half of the walk's "cannot write".
        console.print(f"[red]init refused:[/red] cannot read {env_path}: {exc}")
        return 1

    from paa.runtime import Runtime

    try:
        runtime = await Runtime.build(run_recovery=False)
    except Exception as exc:
        # Broad on purpose: this is the first-run command, and an operator
        # meeting it has no context for a traceback — the named refusal is
        # the thing they can act on, and `paa doctor` is the deeper
        # diagnostic for whatever is broken underneath. Escaped like every
        # report here: the message embeds operator-controlled data (provider
        # names, paths) and rich reads brackets as markup — an error door
        # that MarkupErrors replaces the named refusal with a traceback.
        console.print(
            f"[red]init refused:[/red] the runtime could not be built for the "
            f"probe: {rich.markup.escape(str(exc))}"
        )
        return 1

    steps = _checklist(settings)
    console.print("[bold]paa init[/bold] — the onboarding wizard")
    console.print(
        "the doctor's own checklist, in order; unset keys are written to "
        f"{env_path} with the why beside each —"
    )
    console.print("already-set keys are reported with their value and why, never changed.")
    try:
        for index, step in enumerate(steps, start=1):
            console.print(f"[bold]{index}. {step.label}[/bold]")
            if step.probes_sandbox:
                await _report_sandbox_probe(console, runtime)
            if step.probes_harness:
                _report_harness_probe(console)
            for entry in step.entries:
                _apply_entry(console, env_path, entry, interactive=interactive)
    except (OSError, UnicodeDecodeError) as exc:
        # UnicodeDecodeError is a ValueError, not an OSError: a legacy or
        # binary .env raises it from the dotenv read and must meet the same
        # named refusal, not a traceback.
        console.print(f"[red]init refused:[/red] cannot write {env_path}: {exc}")
        return 1
    finally:
        await runtime.close()

    console.print()
    console.print(
        f"[green]configured.[/green] {env_path} teaches while it configures — "
        "re-run `paa init` any time: set keys are reported, never rewritten."
    )
    console.print("the scaffold door — your first loop (printed, not run):")
    console.print(f"  [bold]{_SCAFFOLD_OFFER}[/bold]")
    console.print(
        "  (four files land under PAA_HOME/pipelines; `paa pipeline list` sees "
        "the row; `paa pipeline new --help` for --path and --force)"
    )
    return 0

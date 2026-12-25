"""``paa attest`` and ``paa verify`` — build the artifact, then prove it (C7.2).

The H3.1 front doors. ``paa attest build`` is the producer side: it
gathers the mandate, the workspace's diff, the observed (or honestly
asserted) commands and tests, the approvals, writes every payload as a
content-addressed blob, chains the sections, signs the chain root with
Ed25519, and leaves a self-contained directory under
``$PAA_HOME/attest/<id>/``.

``paa verify`` is the consumer side and the spec's acceptance line made
a command: a reviewer carries the bundle to a clean checkout, runs
``paa verify <dir>``, and the verdict comes from the bundle's own bytes
— no database, no producer, no network. Exit ``0`` only when every door
held. ``--trust`` pins the signing key (origin); without it the verdict
says ``self-asserted key`` and never ``trusted``.

``paa attest pr`` verifies the bundle first, then emits a PR comment
body — a markdown summary with the goal, chain root, key id, test split
and the exact verification command — to the console or a file. Every
untrusted field is an inert code span. It posts nothing: this runtime
has no network surface for posting, and a command that pretended to
publish would be the quietly-false artifact the attestation exists to
catch; the interface doc carries the Action that verifies for real.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import typer
from rich.console import Console

# APPROVAL_DECISIONS is imported in _parse_approval; the package __init__ is eager.

if TYPE_CHECKING:
    # Annotation-only: the producer module is imported inside the command
    # bodies so importing this CLI never executes paa.attest.__init__.
    from paa.attest.bundle import Approval
    from paa.attest.verify import VerificationResult

console = Console(emoji=False)  # no :shortcode: substitution in hostile details

# The stable exit-code contract (P0.3): a CI consumer reads the process exit
# code, not the prose. The numbers are distinct and never reused, and they are
# documented in docs/interfaces/attested-bundle-spec.md. ``1`` stays INVALID
# (and the hostile-input refusal), so a caller that only distinguishes
# zero/non-zero keeps its old meaning; the non-zero codes are the refinement
# §6.3 requires. VERIFIED_WITH_WARNINGS is non-zero on purpose: a T1-only or
# all-asserted bundle must not read as a plain green success to CI.
EXIT_BY_STATE = {
    "VERIFIED": 0,
    "VERIFIED_WITH_WARNINGS": 3,
    "POLICY_REJECTED": 4,
    "INVALID": 1,
    "INCOMPLETE": 5,
    "UNKNOWN_OUTCOME": 6,
}

# No paa.attest module is imported at module scope: ``paa.attest.__init__``
# eagerly re-exports bundle and verify, so importing it here would make
# every command pay for the whole attestation machinery. Imports stay in
# the command bodies (the ``paa observe`` CLI's own pattern).

attest_app = typer.Typer(
    help="Build attested change bundles (H3.1): the artifact a reviewer "
    "verifies offline with `paa verify`."
)


def _parse_approval(raw: str) -> Approval:
    """``kind:id:decision[:note]`` — colons separate, note may be empty."""
    from paa.attest.bundle import Approval
    from paa.attest.format import APPROVAL_DECISIONS

    parts = raw.split(":", 3)
    if len(parts) < 3:
        raise typer.BadParameter(
            f"{raw!r} is not kind:id:decision[:note] (decision is one of "
            f"{sorted(APPROVAL_DECISIONS)})"
        )
    kind, approver, decision = parts[0].strip(), parts[1].strip(), parts[2].strip()
    note = parts[3] if len(parts) == 4 else ""
    try:
        return Approval(
            approver_kind=kind, approver_id=approver, decision=decision, note=note
        )
    except Exception as exc:  # the closed vocabulary, restated as CLI help
        raise typer.BadParameter(str(exc)) from exc


def _shlex_command(raw: str) -> list[str]:
    """One command line → argv, refusing what shlex cannot split honestly."""
    try:
        argv = shlex.split(raw)
    except ValueError as exc:
        raise typer.BadParameter(f"{raw!r}: {exc}") from exc
    if not argv:
        raise typer.BadParameter(f"{raw!r} splits to an empty command")
    return argv


def _safe_markup(value: object) -> str:
    """One operator- or bundle-derived scalar inside a markup-on print.

    The success path keeps its ``[green]``/``[dim]`` decoration, so a value
    cannot be printed raw: rich markup is escaped first (a ``--out`` path
    like ``[dim]x`` must not speak the console's language) and the
    terminal/format controls are flattened through the canonical
    :func:`paa.report.escape._console_text` — the same two halves every
    markup-off door in this module applies, kept on the success surface
    too (R-W3-005). Imports stay inside the body: this module imports no
    ``paa.*`` machinery at module scope."""
    import rich.markup

    from paa.report.escape import _console_text

    return _console_text(rich.markup.escape(str(value)))


@attest_app.command("build")
def attest_build(
    goal: str = typer.Option(..., "--goal", help="What this work was for."),
    workspace: Path = typer.Option(
        Path("."), "--workspace", "-w", help="The workspace being attested."
    ),
    requester: str = typer.Option(
        "operator", "--requester", help="Who asked for the work (asserted)."
    ),
    diff_since: str | None = typer.Option(
        None, "--diff-since", help="A rev; commits from it to HEAD ride the diff."
    ),
    command: list[str] = typer.Option(
        None,
        "--command",
        help="A command that ran, as a shell line (asserted; repeatable).",
    ),
    test_bundle: list[Path] = typer.Option(
        None,
        "--test-bundle",
        help="A paa observe bundle.json that witnessed a test run (repeatable).",
    ),
    test_command: list[str] = typer.Option(
        None,
        "--test-command",
        help="A test command that ran, as a shell line (asserted; repeatable).",
    ),
    evidence_bundle: list[Path] = typer.Option(
        None,
        "--evidence-bundle",
        help="A paa observe bundle.json that witnessed any other command "
        "(repeatable).",
    ),
    approval: list[str] = typer.Option(
        None,
        "--approval",
        help="A sign-off, kind:id:decision[:note] (repeatable; decision is "
        "approved, rejected or changes_requested).",
    ),
    redact: Path | None = typer.Option(
        None,
        "--redact",
        help="A redaction rule document (paa-redaction-rules/1, JSON): explicit "
        "rules that redact evidence content before hashing and signing, with "
        "the omissions recorded in the signed manifest.",
    ),
    key_path: Path | None = typer.Option(
        None, "--key", help="The signing key file (default: $PAA_HOME/attest/attest-key.json)."
    ),
    out: Path | None = typer.Option(
        None, "--out", help="Where to write the bundle (default: $PAA_HOME/attest/<id>)."
    ),
    insecure_fallback_signing: bool = typer.Option(
        False,
        "--insecure-fallback-signing",
        help="Allow the symmetric dev fallback when real signing is "
        "unavailable — honestly labelled in the manifest.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the result as JSON."),
) -> None:
    """Build one attested change bundle: mandate, diff, commands, tests,
    approvals, hash chain, signature."""
    from paa.attest.bundle import build_bundle, load_or_generate_key
    from paa.attest.redaction import rules_from_file
    from paa.config import get_settings
    from paa.core.errors import PaaError

    home = get_settings().home
    try:
        # Key loading refuses operator-facing mistakes of its own — an
        # unreadable or corrupt key file, missing fields, a group/world-
        # accessible file, a dev-fallback key without the flag, a host with
        # no Ed25519 backend. Those refusals are exactly what the handler
        # below exists to print, so the load sits inside the same boundary
        # instead of escaping as a traceback.
        key = load_or_generate_key(
            key_path or (home / "attest" / "attest-key.json"),
            allow_insecure=insecure_fallback_signing,
        )
    except (PaaError, OSError) as exc:
        # The refusal can quote an operator token or a path; print it
        # literally, never as Rich markup. The load can also raise bare
        # OSError (its own mkdir/IO), which gets the same refusal door
        # instead of a traceback.
        message = exc.message if isinstance(exc, PaaError) else str(exc)
        console.print(
            f"attest refused: {message}",
            style="red",
            markup=False,
            highlight=False,
        )
        raise typer.Exit(2) from exc

    from datetime import UTC, datetime

    # The redaction rule document is validated before anything is written:
    # a malformed rule set is a refusal at the door, exactly like an
    # unusable key — never a traceback, and never a half-built bundle.
    redaction_rules = None
    if redact is not None:
        try:
            redaction_rules = rules_from_file(redact)
        except (PaaError, OSError) as exc:
            message = exc.message if isinstance(exc, PaaError) else str(exc)
            console.print(
                f"attest refused: {message}",
                style="red",
                markup=False,
                highlight=False,
            )
            raise typer.Exit(2) from exc

    # Microseconds in the stamp: build_bundle writes into the directory it
    # is given with no collision check, so two same-second default-path
    # builds would silently clobber the first bundle's signed manifest.
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    bundle_dir = out or (home / "attest" / stamp)

    try:
        result = build_bundle(
            out_dir=bundle_dir,
            workspace=workspace,
            goal=goal,
            requester=requester,
            diff_since=diff_since,
            asserted_commands=(_shlex_command(c) for c in command or []),
            test_bundles=test_bundle or [],
            asserted_tests=(_shlex_command(c) for c in test_command or []),
            evidence_bundles=evidence_bundle or [],
            approvals=[_parse_approval(a) for a in approval or []],
            redaction=redaction_rules,
            key=key,
        )
    except (PaaError, OSError) as exc:
        # The refusal can quote an operator token or a path from a hostile
        # workspace; print it literally, never as Rich markup. Bare OSError
        # from the store's write path (content-addressed put, atomic json
        # writes) gets the same refusal door.
        message = exc.message if isinstance(exc, PaaError) else str(exc)
        console.print(
            f"attest refused: {message}",
            style="red",
            markup=False,
            highlight=False,
        )
        raise typer.Exit(2) from exc

    if as_json:
        payload: dict[str, Any] = {
            "bundle_dir": str(result.bundle_dir),
            "bundle_id": result.bundle_id,
            "chain_root": result.chain_root,
            "key_id": result.key_id,
            "algorithm": result.algorithm,
            "sections": result.section_sizes,
            "evidence_count": result.evidence_count,
            "observed_tests": result.observed_tests,
            "asserted_tests": result.asserted_tests,
            "warnings": list(result.warnings),
        }
        if result.redaction is not None:
            # Additive and only when rules were in force: the same "never a
            # null-widened golden" discipline the bundle manifest holds.
            payload["redaction"] = result.redaction
        console.print_json(json.dumps(payload))
        return

    console.print(
        f"[green]attested[/green] {_safe_markup(result.bundle_id)} "
        f"({result.algorithm}, key {_safe_markup(result.key_id[:12])}…)"
    )
    console.print(f"[dim]bundle: {_safe_markup(result.bundle_dir)}[/dim]")
    console.print(f"[dim]chain root: {_safe_markup(result.chain_root[:12])}…[/dim]")
    console.print(
        f"sections: {_safe_markup(', '.join(result.section_sizes))}; "
        f"evidence bundles: {result.evidence_count}; "
        f"tests observed/asserted: {result.observed_tests}/{result.asserted_tests}"
    )
    if result.redaction is not None:
        omissions = result.redaction.get("omissions") or []
        rule_count = len(result.redaction.get("rules") or [])
        console.print(
            f"redaction: {len(omissions)} omission(s) under {rule_count} "
            "rule(s), recorded in the signed manifest; the redacted "
            "material is omitted by rule — its absence is not proof that "
            "no activity occurred",
            markup=False,
            highlight=False,
        )
    console.print(f"verify with: paa verify {_safe_markup(result.bundle_dir)}")
    from paa.report.escape import _console_text

    for warning in result.warnings:
        console.print(
            f"warning: {_console_text(warning)}",
            style="yellow",
            markup=False,
            highlight=False,
        )


@attest_app.command("pr")
def attest_pr(
    bundle_dir: Path = typer.Argument(..., help="The bundle directory."),
    out_file: Path | None = typer.Option(
        None, "--out", help="Write the body here instead of printing it."
    ),
) -> None:
    """Verify a bundle, then emit its PR comment body. Posts nothing —
    the body is paste-ready, and the Action template in the interface
    doc runs the verification for real."""
    from paa.attest.verify import verify_bundle
    from paa.core.errors import PaaError
    from paa.report.escape import _console_text

    def _refuse(message: str) -> NoReturn:
        console.print(
            _console_text(message),
            style="red",
            markup=False,
            highlight=False,
        )
        raise typer.Exit(2)

    # A body that describes an artifact as attested must not be produced
    # for a started, tampered or fallback-signed bundle. Integrity is
    # checked here with no --trust pin; origin stays self-asserted, as
    # the body says. Verify first, then render.
    try:
        result = verify_bundle(bundle_dir)
    except (
        PaaError,
        AttributeError,
        OSError,
        ValueError,
        UnicodeError,
        TypeError,
        RecursionError,
    ) as exc:
        _refuse(f"pr refused: hostile bundle input ({type(exc).__name__})")
    if not result.ok:
        failed = ", ".join(
            f"{check.name}: {check.detail}" for check in result.checks if not check.ok
        )
        _refuse(f"pr refused: bundle failed verification ({failed or 'no check passed'})")

    try:
        body = _pr_body(bundle_dir, result)
        # The renderer reads the manifest a second time; check the bytes
        # again so a local writer cannot swap them between the two reads.
        after = verify_bundle(bundle_dir)
    except (
        PaaError,
        AttributeError,
        OSError,
        ValueError,
        UnicodeError,
        TypeError,
        RecursionError,
    ) as exc:
        # AttributeError included: the renderer's read_manifest only checks
        # the schema tag, so a manifest swapped between the two reads into a
        # JSON array/scalar (or one whose sections/signature entries are not
        # objects) fails with ``.get`` on the wrong shape — the exact tamper
        # this re-verification exists to survive must refuse, not traceback.
        _refuse(f"pr refused: {exc}")
    if not after.ok:
        failed = ", ".join(
            f"{check.name}: {check.detail}" for check in after.checks if not check.ok
        )
        _refuse(f"pr refused: bundle changed while rendering ({failed})")
    if out_file is not None:
        try:
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(body, encoding="utf-8")
        except OSError as exc:
            # Every other failure in this command is a clean refusal; an
            # unwritable --out path (permissions, a file where a parent
            # directory is needed, a read-only filesystem) must not
            # traceback after the verification work already completed.
            _refuse(f"pr refused: cannot write body ({type(exc).__name__})")
        console.print(f"[green]wrote[/green] {_safe_markup(out_file)}")
    else:
        console.print(body, markup=False, highlight=False)


def verify(
    bundle_dir: Path = typer.Argument(..., help="The bundle directory."),
    trust: str | None = typer.Option(
        None,
        "--trust",
        help="Pin the signer: a base64 public key, or a path to a key file.",
    ),
    workspace: Path | None = typer.Option(
        None, "--workspace", "-w", help="Also check this checkout against the "
        "attested manifest."
    ),
    expect_head: str | None = typer.Option(
        None,
        "--expect-head",
        help="Bind the bundle to this commit sha (full 40/64-hex): the signed "
        "diff head must carry exactly it, so a valid bundle for the wrong "
        "run is refused by name (P4-1).",
    ),
    policy: Path | None = typer.Option(
        None,
        "--policy",
        help="The trusted repository policy (.paa/policy.toml) to verify "
        "against: the bundle's signed mandate must carry the policy's "
        "digest (a changed policy is refused by name), the policy's "
        "single trust root pins the signer, its required checks must "
        "appear as observed green rows, and its exclusions apply to the "
        "--workspace walk. Offline — no network, no code execution.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the verdict as JSON."),
) -> None:
    """Verify an attested change bundle offline: hashes, chain, signature,
    key. Exit 0 only when every check held."""
    from paa.attest.verify import verify_bundle
    from paa.report.escape import _console_text

    try:
        result = verify_bundle(
            bundle_dir,
            trust_key=trust,
            workspace=workspace,
            expect_head=expect_head,
            policy=policy,
        )
    except (
        AttributeError,
        OSError,
        ValueError,
        UnicodeError,
        TypeError,
        RecursionError,
    ) as exc:
        # The verifier is written to be total on hostile input; this is a
        # last line of defence so a malformed artifact still gets a verdict
        # line instead of a traceback on a reviewer's console.
        console.print(
            f"✗ verification: refused hostile input ({type(exc).__name__})",
            style="red",
            markup=False,
            highlight=False,
        )
        raise typer.Exit(1) from exc

    if as_json:
        payload: dict[str, Any] = {
            "ok": result.ok,
            "state": result.state,
            "bundle_id": result.bundle_id,
            "chain_root": result.chain_root,
            "key_id": result.key_id,
            "algorithm": result.algorithm,
            "created_at": result.created_at,
            "evidence_count": result.evidence_count,
            "observed_tests": result.observed_tests,
            "asserted_tests": result.asserted_tests,
            "approvals": result.approvals,
            "checks": [
                {"name": c.name, "ok": c.ok, "detail": c.detail}
                for c in result.checks
            ],
            "warnings": list(result.warnings),
        }
        if result.ok:
            # The paa-report/1 contract rides the verified verdict
            # additively (W3-DEEP-01 §D1.4.3, move 1): every key above
            # keeps its name, shape and order — only the versioned report
            # fields join it. The verdict stays the door's own: state is
            # carried as data and the §6.3 exit contract is restated from
            # EXIT_BY_STATE, never recomputed. A failed verification is
            # the verdict door (the keys above, plus the exit code), not
            # a report — the rejected-bundle report is T-011 follow-up.
            from paa.report.model import from_verification
            from paa.report.render import report_payload

            for key, value in report_payload(
                from_verification(
                    result,
                    bundle_dir,
                    trust="trusted (pinned by --trust)" if trust else "self-asserted",
                )
            ).items():
                if key not in payload:
                    payload[key] = value
            payload["exit_code"] = EXIT_BY_STATE.get(result.state, 1)
        console.print_json(json.dumps(payload))
    else:
        for check in result.checks:
            mark = "✓" if check.ok else "✗"
            console.print(
                f"{mark} {check.name}: {_console_text(check.detail)}",
                style="green" if check.ok else "red",
                markup=False,
                highlight=False,
            )
        # The §6.3 state is the headline, never a bare green "verified":
        # a T1-only / all-asserted / unresolved run reads
        # VERIFIED_WITH_WARNINGS, so a single green badge can no longer hide
        # a T1-only capture or an unresolved external action.
        state_style = "green" if result.state == "VERIFIED" else (
            "yellow" if result.state == "VERIFIED_WITH_WARNINGS" else "red"
        )
        console.print(
            _console_text(
                f"{result.state} bundle {result.bundle_id} "
                f"chain {result.chain_root[:12]}… "
                f"key {result.key_id[:12]}… ({result.algorithm})"
            ),
            style=state_style,
            markup=False,
            highlight=False,
        )
        if result.observed_tests or result.asserted_tests:
            console.print(
                f"tests observed/asserted: {result.observed_tests}/"
                f"{result.asserted_tests}; approvals: {result.approvals}",
                markup=False,
                highlight=False,
            )
        for warning in result.warnings:
            console.print(
                f"warning: {_console_text(warning)}",
                style="yellow",
                markup=False,
                highlight=False,
            )
        if result.ok:
            # The §6.2 run summary (W3-DEEP-01 §D1.4.3, move 3): the human
            # door carries the same eleven-item block the --json door emits
            # and the pr body renders — one model, three projections, so the
            # three formats cannot disagree. The posture is the JSON door's
            # (pinned by test_verify_json_without_a_report_on_a_failed_bundle):
            # a failed verification is the verdict door — the check rows and
            # the state headline above name the failure — not a report of
            # facts read from bytes that failed integrity; the
            # rejected-bundle report is the T-011 follow-up. The renderer is
            # printed with the door's own markup=False/highlight=False
            # discipline; the builder's I/O re-reads only sections the
            # verifier just hashed.
            from paa.report.model import from_verification
            from paa.report.render import render_text

            console.print(
                render_text(
                    from_verification(
                        result,
                        bundle_dir,
                        trust="trusted (pinned by --trust)" if trust else "self-asserted",
                    )
                ),
                markup=False,
                highlight=False,
            )

    exit_code = EXIT_BY_STATE.get(result.state, 1)
    if exit_code:
        raise typer.Exit(exit_code)


def _md_command(bundle_dir: Path) -> str:
    """The verification command as a fenced block the path cannot escape."""
    from paa.report.escape import _longest_backtick_run, _plain_text

    # The path is operator input, not bundle data, but a path containing a
    # backtick fence would still close the block when the body is pasted.
    # ``as_posix`` because the fence is a ``bash`` block a reader pastes
    # into a shell: a concrete Path would render with the *host's*
    # separators (backslashes on Windows) and the pasted command would
    # name a different tree than the example promises.
    text = _plain_text(bundle_dir.as_posix())
    fence = "`" * max(3, _longest_backtick_run(text) + 1)
    return "\n".join(
        (f"{fence}bash", f"paa verify {text} --trust <signer-public-key>", fence)
    )


def _pr_body(bundle_dir: Path, result: VerificationResult, *, trust: str = "self-asserted") -> str:
    """The PR comment body: the ``paa-report/1`` Markdown projection plus
    the door's own verification fence.

    The §6.2 report is the renderer's (W3-DEEP-01 §D1.4.3, move 2): the
    state headline, the eleven items with the diff identity and capture
    tier the old hand-rolled body lacked, every untrusted value inert.
    The check table and the verify fence stay door facts — they read the
    ``VerificationResult`` and the operator-supplied path, which the
    report model deliberately does not carry."""
    from paa.report.escape import _md_scalar
    from paa.report.model import from_verification
    from paa.report.render import render_markdown

    report_md = render_markdown(from_verification(result, bundle_dir, trust=trust))
    check_rows = "\n".join(
        f"| {_md_scalar(check.name)} | {'ok' if check.ok else 'FAILED'} | "
        f"{_md_scalar(check.detail)} |"
        for check in result.checks
    )
    lines = [
        "## Attested change bundle",
        "",
        report_md,
        "",
        "### Verification checks",
        "",
        "| check | verdict | detail |",
        "|---|---|---|",
        check_rows,
        "",
        "### How to verify",
        "",
        _md_command(bundle_dir),
        "",
        "The command runs offline: it recomputes every blob's hash, re-walks",
        "the chain and checks the signature against the embedded public key.",
        "Without `--trust` it reports the key as *self-asserted* — integrity",
        "checked, origin not claimed.",
    ]
    return "\n".join(lines)

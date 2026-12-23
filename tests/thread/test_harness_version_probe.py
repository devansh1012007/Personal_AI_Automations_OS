"""Launch-time verification of installed harness versions."""

from __future__ import annotations

import sys

import pytest

from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.thread.errors import ThreadError
from paa.thread.harness import BindingContext, HarnessBinding


def _argv(context: BindingContext) -> tuple[str, ...]:
    del context
    return (sys.executable,)


async def test_version_probe_accepts_a_binary_inside_its_declared_range() -> None:
    binding = HarnessBinding(
        name="python-probe",
        description="test version probe",
        argv_factory=_argv,
        version_range=">=3.0.0",
        verified=True,
    )

    output = await binding.verify_installed_version(
        SubprocessSandbox(), binary=sys.executable, env={}
    )

    assert output is not None
    assert "Python" in output


async def test_version_probe_refuses_a_binary_outside_its_declared_range() -> None:
    binding = HarnessBinding(
        name="python-probe",
        description="test version probe",
        argv_factory=_argv,
        version_range="==0.0.0",
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    # The message — the string the CLI prints unescaped — names the range
    # and the fix; the details dict is not what the operator reads.
    assert "==0.0.0" in excinfo.value.message
    assert "update the CLI" in excinfo.value.message


async def test_version_refusal_message_quotes_the_observed_version() -> None:
    """The refusal message carries the observed version, not just details.

    ``cli/thread.py`` renders ``exc.message`` and nothing else, so a version
    that lives only in the ``actual`` detail is a version the operator never
    sees. The message must quote the token read from the probe output — and
    only that token: the rest of the line must not ride along.
    """
    binding = HarnessBinding(
        name="python-probe",
        description="test version probe",
        argv_factory=_argv,
        version_range=">=4.0.0",
        version_args=("-c", "print('3.99.0 [beta]')"),
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    assert "3.99.0" in excinfo.value.message
    assert ">=4.0.0" in excinfo.value.message
    # The bracketed tail of the same line stays out: the CLI renders the
    # message as rich markup, so a bracket from probe output is markup.
    assert "[" not in excinfo.value.message
    assert "]" not in excinfo.value.message
    # The parsed token rides in the details too, next to the raw output.
    assert excinfo.value.details["observed"] == "3.99.0"


async def test_version_refusal_quotes_the_codex_banner_shape() -> None:
    """``codex-cli 0.180.0`` — name first, version second — is quoted.

    The mismatch decision is :func:`~paa.evals.harnesses.version_in_range`'s:
    the first ``X.Y.Z`` triple anywhere in the output. The message quotes
    that same match, so the one banner shape a real vendor CLI prints is
    named — not reported as unrecognized, which is what a read anchored to
    the first line's leading token says about it.
    """
    binding = HarnessBinding(
        name="codex",
        description="test version probe",
        argv_factory=_argv,
        version_range="==0.179.0",
        version_args=("-c", "print('codex-cli 0.180.0')"),
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    assert "0.180.0" in excinfo.value.message
    assert "unrecognized" not in excinfo.value.message
    assert excinfo.value.details["observed"] == "0.180.0"


async def test_version_refusal_quotes_a_v_prefixed_banner() -> None:
    """A ``v``-prefixed banner quotes the version it parsed.

    ``v1.2.4`` carries a version the gate reads fine; a leading-token read
    sees the ``v`` and refuses to quote anything.
    """
    binding = HarnessBinding(
        name="probe",
        description="test version probe",
        argv_factory=_argv,
        version_range="==1.2.3",
        version_args=("-c", "print('v1.2.4')"),
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    assert "1.2.4" in excinfo.value.message
    assert excinfo.value.details["observed"] == "1.2.4"


async def test_version_refusal_quotes_the_version_the_range_was_checked_against() -> None:
    """The quoted token is the one the gate compared — never another number.

    ``3.99 (build 1.2.3)`` parses as ``1.2.3`` — ``3.99`` is not an
    ``X.Y.Z`` triple, so the gate never checked it — and a message quoting
    ``3.99`` would misattribute the mismatch to a version the range was
    never compared against.
    """
    binding = HarnessBinding(
        name="probe",
        description="test version probe",
        argv_factory=_argv,
        version_range="==4.0.0",
        version_args=("-c", "print('3.99 (build 1.2.3)')"),
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    assert "1.2.3" in excinfo.value.message
    assert "3.99" not in excinfo.value.message
    assert excinfo.value.details["observed"] == "1.2.3"


async def test_version_refusal_quotes_a_version_on_the_second_line() -> None:
    """A multi-line banner with the version on line 2 is still quoted.

    The gate's read searches the whole output, not the first line; the
    message quotes the same match wherever the banner put it.
    """
    binding = HarnessBinding(
        name="probe",
        description="test version probe",
        argv_factory=_argv,
        version_range=">=2.0.0",
        version_args=("-c", "print('Claude Code'); print('1.2.3')"),
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    assert "1.2.3" in excinfo.value.message
    assert excinfo.value.details["observed"] == "1.2.3"


async def test_version_refusal_message_says_unrecognized_without_a_clean_token() -> None:
    """A banner the token reader cannot parse is named, not guessed at.

    ``Python 3.99.0`` carries the version, but not as a clean leading token;
    the message says the output was unrecognized and the raw output keeps
    riding in the details, exactly where it lived before.
    """
    binding = HarnessBinding(
        name="python-probe",
        description="test version probe",
        argv_factory=_argv,
        version_range=">=4.0.0",
        version_args=("-c", "print('Python 3.99.0')"),
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    assert "unrecognized version output" in excinfo.value.message
    assert "3.99.0" not in excinfo.value.message
    assert excinfo.value.details["observed"] is None
    assert excinfo.value.details["actual"] == "Python 3.99.0"


async def test_version_refusal_message_never_carries_probe_output_markup() -> None:
    """A probe output that begins with markup brackets cannot inject them.

    The clean-token read is anchored to the first line's start and matches
    digits and dots only, so ``[bold]3.99.0[/bold]`` is unrecognized output
    rather than a version — and the brackets stay in the details.
    """
    binding = HarnessBinding(
        name="python-probe",
        description="test version probe",
        argv_factory=_argv,
        version_range=">=4.0.0",
        version_args=("-c", "print('[bold]3.99.0[/bold]')"),
        verified=True,
    )

    with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
        await binding.verify_installed_version(
            SubprocessSandbox(), binary=sys.executable, env={}
        )

    # The CLI renders exc.message unescaped: no bracket may survive into it.
    assert "[" not in excinfo.value.message
    assert "]" not in excinfo.value.message
    assert "unrecognized version output" in excinfo.value.message
    assert "[bold]3.99.0[/bold]" in excinfo.value.details["actual"]


def test_version_probe_args_must_be_a_nonempty_argv_tuple() -> None:
    with pytest.raises(ThreadError, match="version_args"):
        HarnessBinding(
            name="invalid-probe",
            description="invalid version probe",
            argv_factory=_argv,
            version_range=">=3.0.0",
            version_args=(),
            verified=True,
        )

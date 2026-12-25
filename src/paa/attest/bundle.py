"""The attested change bundle's format and builder (C7.2, H3.1).

"Agents mostly fail by succeeding wrongly" — the tests pass, the diff
looks plausible, and nobody can say *who asked for this*, *what actually
ran*, or *whether the artifact in front of them is the one that was
produced*. The attested change bundle is the standard bet against that:
one directory a reviewer can carry to a clean machine and verify offline,
without the producer's database and without trusting the producer.

The format (``paa-attest-bundle/1``) is a directory::

    <bundle-dir>/
      manifest.json                     the signed index
      blobs/<aa>/<bb>/<sha256>.bin      content-addressed payloads

Six sections ride the chain, in a fixed order — mandate, diff, commands,
tests, approvals, evidence — and every payload (the six sections plus any
embedded observe bundles) is a blob named by the SHA-256 of its raw bytes,
which is the cold lake's own content-addressing contract
(:class:`paa.storage.coldlake.cas.ContentAddressedStore`, ADR-0004):
the name is the checksum, so every read can verify what it got, and
deduplication is free.

Three properties the format holds by construction:

* **It is final or it says it is not.** Like the observe bundle, the
  manifest is written twice — a ``phase="started"`` skeleton before any
  evidence is gathered, the ``phase="final"`` record after the signature.
  A manifest still saying ``started`` is the crash marker for a build
  that never came back, and the verifier refuses it. The rename is atomic
  against a process crash (a reader sees the old file or the new one,
  never a splice); it is **not** a power-loss guarantee — there is no
  fsync of the file and parent directory here.
* **Integrity and origin are never conflated.** The Ed25519 signature
  over the signed header proves the bundle was not altered after
  signing — *integrity*, checkable with the public key embedded in the
  manifest. Whether that key is one the reviewer *trusts* is a separate
  fact: ``paa verify --trust <key>`` pins it, and without a pin the
  result says ``self-asserted key``, never ``trusted``. A bundle
  re-signed by an attacker's key therefore *verifies as intact* and
  *fails the pin* — which is exactly the honest split, and the reason
  the two checks are reported separately.
* **Observed and asserted are never collapsed.** Commands and tests are
  ``observed`` when a T1 observe bundle (C7.1) witnessed them — the row
  carries the evidence blob's digest — and ``asserted`` when the operator
  typed them in. Same section, different words, counted separately on
  the console. A bundle whose tests are all ``asserted`` is still a
  valid bundle; it is just not a bundle that proves anything ran.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import structlog

from paa.attest.format import (
    APPROVAL_DECISIONS,
    ATTEST_SCHEMA,
    ATTEST_TOOL_VERSION,
    SECTION_ORDER,
    attestation_algorithm,
    chain_steps,
    sign_attestation,
)
from paa.attest.format import (
    sha256_bytes as _sha256_bytes,
)
from paa.attest.redaction import REDACTION_V, RedactionRules, Redactor, _secret_findings
from paa.core.errors import PaaError
from paa.ledger.events import canonical_json
from paa.marketplace.signing import KeyPair, generate_keypair, signing_is_secure
from paa.observe.bundle import BUNDLE_SCHEMA as OBSERVE_SCHEMA
from paa.observe.bundle import read_bundle, snapshot_manifest

__all__ = [
    "APPROVAL_DECISIONS",
    "ATTEST_SCHEMA",
    "ATTEST_TOOL_VERSION",
    "SECTION_ORDER",
    "Approval",
    "BuildResult",
    "KeyFile",
    "build_bundle",
    "chain_steps",
    "load_or_generate_key",
    "read_manifest",
]

log = structlog.get_logger(__name__)


def _refuse_secrets(where: str, *texts: str) -> None:
    """Refuse to put secret-looking material into a portable bundle.

    With no redaction rules in force this stays the whole story: fail
    closed, named kind, value never echoed. When a :class:`Redactor` is
    in play the caller redacts *first* and calls this on the redacted
    text — so a rule that covers the secret lets the build through
    (disclosed), and one that does not still refuses here.
    """
    findings = tuple(dict.fromkeys(f for text in texts for f in _secret_findings(text)))
    if findings:
        raise PaaError(
            f"{where} carries secret-looking material ({', '.join(findings)}); "
            "remove it or redact it under an explicit --redact rule before "
            "attesting — this bundle is portable and the secret's value is "
            "deliberately not repeated here"
        )


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


# ---------------------------------------------------------------------------
# The signing key file — producer side only
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class KeyFile:
    """The attest signing key as it lives on the producer's disk.

    The *private* half never leaves the producer: not into the bundle,
    not into the ledger, nowhere. The manifest carries the public half
    and a ``key_id`` (the SHA-256 of the public key's base64 text), so a
    reviewer can pin the key once and recognise it thereafter.
    """

    algorithm: str
    private_b64: str
    public_b64: str
    created_at: str
    secure: bool

    @property
    def key_id(self) -> str:
        return _sha256_bytes(self.public_b64.encode("ascii"))

    def to_json(self) -> dict[str, Any]:
        return {
            "algorithm": self.algorithm,
            "private_b64": self.private_b64,
            "public_b64": self.public_b64,
            "created_at": self.created_at,
            "secure": self.secure,
        }


def load_or_generate_key(path: Path, *, allow_insecure: bool = False) -> KeyFile:
    """Load the key file at ``path``, generating it on first use.

    Refuses to *generate* under the HMAC dev fallback unless
    ``allow_insecure`` — an attestation is a claim a reviewer acts on, so
    a symmetric "signature" anyone can forge is worse than no signature:
    it lends the vocabulary of proof to something that has none. (Loading
    an existing insecure key file is allowed with the same flag; the
    manifest still labels the algorithm honestly for the verifier.)
    """
    expected_algorithm = attestation_algorithm()
    secure_backend = signing_is_secure()
    if path.exists():
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PaaError(
                f"{path} is not a readable attestation key file "
                f"({type(exc).__name__})"
            ) from exc
        if not isinstance(parsed, dict):
            raise PaaError(f"{path} does not hold a key object")
        try:
            key = KeyFile(
                algorithm=str(parsed["algorithm"]),
                private_b64=str(parsed["private_b64"]),
                public_b64=str(parsed["public_b64"]),
                created_at=str(parsed.get("created_at") or ""),
                secure=bool(parsed.get("secure") or False),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise PaaError(
                f"{path} is missing a required key field ({type(exc).__name__})"
            ) from exc
        if not key.secure and not allow_insecure:
            raise PaaError(
                f"{path} holds a dev-fallback (symmetric, forgeable) signing key; "
                "attesting with it needs --insecure-fallback-signing, and the "
                "manifest will label the algorithm for every verifier"
            )
        if key.algorithm != expected_algorithm or key.secure != secure_backend:
            raise PaaError(
                f"{path} is labelled {key.algorithm!r} but this host can only "
                f"produce {expected_algorithm!r}; a key cannot change algorithm "
                "between machines, because that is how a symmetric secret gets "
                "a signature the verifier did not actually check"
            )
        if os.name == "posix":
            try:
                mode = path.stat().st_mode & 0o777
            except OSError as exc:
                raise PaaError(f"{path} could not be statted") from exc
            if mode & 0o077:
                raise PaaError(
                    f"{path} is group/world accessible (mode {mode:03o}); "
                    "chmod 600 it before attesting — a key anyone can read "
                    "makes every signature forgeable"
                )
        return key

    if not secure_backend and not allow_insecure:
        raise PaaError(
            "real asymmetric signing is unavailable (the cryptography package "
            "is not installed), and the HMAC fallback is symmetric — anyone "
            "who can verify can forge. Install paa[attest] or pass "
            "--insecure-fallback-signing to attest anyway, honestly labelled"
        )
    pair: KeyPair = generate_keypair()
    key = KeyFile(
        algorithm=expected_algorithm,
        private_b64=pair.private_b64,
        public_b64=pair.public_b64,
        created_at=_utc_now_iso(),
        secure=pair.secure,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    # 0o600 from the start: the file holds the private half, and a
    # world-readable key file would make every later attestation
    # forgeable by anyone who read it once.
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise PaaError(
            f"{path} appeared while its key was being generated; retry rather "
            "than risk signing with a key another process is writing"
        ) from exc
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(key.to_json(), handle, indent=2, sort_keys=True)
    if not key.secure:
        log.warning("attest.key.insecure_fallback", path=str(path))
    return key


# ---------------------------------------------------------------------------
# The sections' row types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Approval:
    """One sign-off, as asserted by the producer.

    The approver's identity is *asserted*, exactly like a mandate's
    requester (``-asserted`` naming, no authentication in v0): the bundle
    records who the producer says approved, and a reviewer who needs more
    than that asks for it out of band. The decision vocabulary is closed
    so a reader never meets a free-text verdict it cannot interpret.
    """

    approver_kind: str
    approver_id: str
    decision: str
    note: str = ""
    recorded_at: str = field(default_factory=_utc_now_iso)

    def __post_init__(self) -> None:
        if self.decision not in APPROVAL_DECISIONS:
            raise PaaError(
                f"approval decision {self.decision!r} is not one of "
                f"{sorted(APPROVAL_DECISIONS)}; the vocabulary is closed so "
                "a reader never meets a verdict it cannot interpret"
            )
        if not self.approver_kind.strip() or not self.approver_id.strip():
            raise PaaError(
                "an approval needs a non-empty approver kind and id; an "
                "anonymous approval is an absent one, recorded as such"
            )

    def to_json(self) -> dict[str, Any]:
        return {
            "approver_asserted": {
                "kind": self.approver_kind,
                "id": self.approver_id,
            },
            "decision": self.decision,
            "note": self.note,
            "recorded_at": self.recorded_at,
        }


# ---------------------------------------------------------------------------
# Git facts — the producer's own workspace, asked directly
# ---------------------------------------------------------------------------


def _git(workspace: Path, *args: str, timeout_s: int = 60) -> str | None:
    """One git query against ``workspace``; ``None`` on any absence.

    ``shutil.which`` resolves git once and the call then names an absolute
    executable, so a later ``PATH`` change cannot swap the binary mid-run.
    A host without git, a non-repository workspace, a timeout and a failed
    command all return ``None``: "no git evidence" is an honest answer the
    diff section records, never a false-clean result.
    """
    git = shutil.which("git")
    if git is None:
        return None
    try:
        proc = subprocess.run(  # noqa: S603 — argv is a literal, resolved above
            [git, *args],
            cwd=workspace,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _git_facts(
    workspace: Path, since: str | None, redactor: Redactor | None = None
) -> dict[str, Any]:
    """The diff section's git block: status, diff, head, commits since.

    Every operator-supplied revision is resolved to an object id before it
    reaches ``git log``: an unguarded ``--output=…`` token used to be read
    as a git *option*, not a revision, and could make git write a file on
    the producer's host while the bundle recorded "no commits". Resolving
    through ``rev-parse --end-of-options`` turns any remaining input into
    a revision lookup, so the argv handed to ``log`` is hex + ``..HEAD``.

    Redaction (issue #111): when a redactor is in force, its ``diff`` and
    ``git_status`` rules are applied to the *texts on their way into the
    bundle* — the working tree itself is never touched — and the secret
    door below then scans the redacted texts, so a rule that covers the
    secret builds (disclosed), and one that does not still refuses.
    """
    head = _git(workspace, "rev-parse", "HEAD")
    if head is None:
        return {
            "available": False,
            "reason": "git is unavailable, or this workspace is not a repository",
            "head": None,
            "status": "",
            "diff": "",
            "since": since,
            "commits_since": [],
            "warnings": [
                "git could not describe this workspace; empty status and diff "
                "are not evidence of a clean tree"
            ],
        }

    status = _git(workspace, "status", "--porcelain")
    diff = _git(workspace, "diff", "HEAD")
    if status is None or diff is None:
        failed = "status" if status is None else "diff"
        raise PaaError(
            f"git {failed} failed for this workspace after HEAD resolved; "
            "refusing to attest an empty diff as a clean one"
        )
    if redactor is not None:
        status = redactor.redact_text("git_status", "git.status", status)
        diff = redactor.redact_text("diff", "git.diff", diff)
    _refuse_secrets("the git working-tree state", status, diff, since or "")

    warnings: list[str] = []
    if not status.strip() and not diff.strip():
        warnings.append(
            "git reports an empty working-tree diff: status and diff are both "
            "empty, which means clean or that git saw nothing to report"
        )

    commits: list[dict[str, str]] = []
    if since:
        if since.startswith("-"):
            raise PaaError(
                f"--diff-since {since!r} looks like a git option, not a "
                "revision; pass a commit, tag or branch name"
            )
        resolved = _git(
            workspace,
            "rev-parse",
            "--verify",
            "--end-of-options",
            f"{since}^{{commit}}",
        )
        if resolved is None or not resolved.strip():
            raise PaaError(
                f"--diff-since {since!r} does not resolve against this "
                "workspace's history; the attestation would silently claim "
                "there are no commits since it"
            )
        start = resolved.strip().splitlines()[-1]
        log_out = _git(workspace, "log", "--oneline", f"{start}..HEAD")
        if log_out is None:
            raise PaaError(
                f"git could not read commits since {since!r}; refusing to "
                "attest 'none' when git did not answer"
            )
        commits = [{"line": line} for line in log_out.splitlines() if line.strip()]

    return {
        "available": True,
        "reason": "",
        "head": head.strip(),
        "status": status,
        "diff": diff,
        "since": since,
        "commits_since": commits,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# The builder
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BuildResult:
    """What the builder hands back: where, what identity, what content.

    ``redaction`` is the signed summary block when rules were in force —
    the rule set and the omission ledger — and ``None`` when no rules
    were supplied (the pre-#111 builder's shape, unchanged).
    """

    bundle_dir: Path
    bundle_id: str
    chain_root: str
    key_id: str
    algorithm: str
    section_sizes: dict[str, int]
    evidence_count: int
    observed_tests: int
    asserted_tests: int
    warnings: tuple[str, ...]
    redaction: dict[str, Any] | None = None


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


class _OneReadFile:
    """A read-only file view that pins the bytes of one disk read.

    :func:`paa.observe.bundle.read_bundle` accepts only a path and reads
    it through ``read_text``; handing it this view means the summary that
    gets signed and the blob that gets stored are provably parsed from
    the same single read — there is no second read of the file to race
    a concurrent writer against. The class is deliberately minimal: it
    serves only the one method ``read_bundle`` uses, so any other file
    I/O it might attempt fails loudly instead of silently re-reading.
    """

    def __init__(self, path: Path) -> None:
        self.raw: bytes = path.read_bytes()

    def read_text(self, encoding: str = "utf-8") -> str:
        return self.raw.decode(encoding)


def _redact_observe_copy(
    document: dict[str, Any], run_id: str, redactor: Redactor
) -> tuple[bytes, list[str]]:
    """Redact one embedded observe bundle's *copy*; the file is never touched.

    The same rule vocabulary that applies to the attest bundle's own
    sections applies to the copy's corresponding fields: ``transcript``
    rules to the transcript streams, ``argv`` rules to the run's command,
    ``git_status``/``diff`` rules to the copy's git texts and the file
    paths its manifest names (a secret-shaped filename must not ride the
    copy's own manifest any more than the status text). The copy's own
    transcript hashes are recomputed over the redacted text so its
    internal claims stay true for the bytes it actually carries, and each
    redacted stream carries a marker naming the rules and the replacement
    count. The whole copy carries a ``redaction`` block saying it was
    redacted — a reviewer opening the blob reads *omitted by rule*, not a
    silently truncated transcript.

    Returns the serialized redacted bytes and the redacted argv (the
    summary's ``command`` must match the copy the bundle carries).
    """
    copy: dict[str, Any] = json.loads(json.dumps(document))
    command: list[str] = []
    modified = False
    run = copy.get("run")
    if isinstance(run, dict):
        raw_command = run.get("command")
        if isinstance(raw_command, list) and raw_command:
            command = [str(part) for part in raw_command]
            command = redactor.redact_argv(f"{run_id}:command", command)
            if command != [str(part) for part in raw_command]:
                run["command"] = command
                modified = True
    transcript = copy.get("transcript")
    if isinstance(transcript, dict):
        for stream_name in ("stdout", "stderr"):
            stream = transcript.get(stream_name)
            if not isinstance(stream, dict) or not isinstance(stream.get("text"), str):
                continue
            before = len(redactor.omissions)
            new_text = redactor.redact_text(
                "transcript", f"{run_id}:{stream_name}", str(stream["text"])
            )
            if new_text == stream["text"]:
                continue
            # ``bytes`` stays the child's original output length — the
            # same honesty shape as the observer's own ``truncated`` cap:
            # the stream says how much was produced, the text shows what
            # was kept after the rule.
            stream["text"] = new_text
            stream["sha256"] = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
            added = redactor.omissions[before:]
            stream["redacted"] = {
                "v": REDACTION_V,
                "rules": list(dict.fromkeys(entry.rule for entry in added)),
                "replacements": sum(entry.matches for entry in added),
            }
            modified = True
    git_block = copy.get("git")
    if isinstance(git_block, dict):
        for git_field, target, where in (
            ("status", "git_status", "status"),
            ("diff", "diff", "diff"),
        ):
            text = git_block.get(git_field)
            if not isinstance(text, str):
                continue
            git_block[git_field] = redactor.redact_text(
                target, f"{run_id}:{where}", text
            )
            if git_block[git_field] != text:
                modified = True
    _redact_manifest_paths(copy.get("manifest"), run_id, redactor)
    if copy != document:
        modified = True
    if modified:
        copy["redaction"] = {
            "v": REDACTION_V,
            "note": (
                "evidence redacted before signing under explicit rules; the "
                "omissions are accounted for in the bundle's signed "
                "redaction summary — this copy is not the observer's "
                "original file"
            ),
        }
    payload = json.dumps(copy, indent=2, sort_keys=True)
    return payload.encode("utf-8"), command


def _redact_manifest_paths(
    manifest_block: Any, where_prefix: str, redactor: Redactor
) -> None:
    """Redact the file *paths* a manifest block names, under git_status rules.

    The porcelain status text and the content manifest both name files;
    a secret-shaped filename must not ride the manifest's path list any
    more than the status text — the digests and sizes are untouched, so
    the copy's content identity for every kept path still holds. The
    omission ledger names paths by index, never by their (possibly
    secret-shaped) text.
    """
    if not isinstance(manifest_block, dict):
        return

    def _facts_list(entries: Any) -> None:
        if not isinstance(entries, list):
            return
        for index, entry in enumerate(entries):
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                entry["path"] = redactor.redact_text(
                    "git_status", f"{where_prefix}[{index}]", entry["path"]
                )

    _facts_list(manifest_block.get("files"))
    _facts_list(manifest_block.get("created"))
    _facts_list(manifest_block.get("deleted"))
    modified_pairs = manifest_block.get("modified")
    if isinstance(modified_pairs, list):
        for index, pair in enumerate(modified_pairs):
            if not isinstance(pair, dict):
                continue
            for half in ("before", "after"):
                entry = pair.get(half)
                if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                    entry["path"] = redactor.redact_text(
                        "git_status",
                        f"{where_prefix}:modified[{index}]",
                        entry["path"],
                    )


def _observe_evidence(
    path: Path, redactor: Redactor | None = None
) -> tuple[dict[str, Any], bytes]:
    """Read one observe bundle as evidence: (summary, raw file bytes).

    Refuses a bundle that is not ``final`` — a manifest stuck at
    ``started`` is the observer's own crash marker (C7.1's rule), and
    embedding it as evidence of a *completed* run would borrow a crash's
    shape to imply an outcome nobody saw.

    Redaction (issue #111): with a redactor in force, the bytes that ride
    the bundle are the *redacted copy's* bytes, and the secret door scans
    those — a rule that covers the secret lets the evidence through
    (disclosed in the signed summary), a rule that does not still refuses
    exactly as before. The file on disk keeps its original bytes.
    """
    pinned = _OneReadFile(path)
    try:
        bundle = read_bundle(cast(Path, pinned))
    except (
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        json.JSONDecodeError,
    ) as exc:
        raise PaaError(
            f"{path} is not a readable {OBSERVE_SCHEMA} bundle: {exc}"
        ) from exc
    if bundle.phase != "final":
        raise PaaError(
            f"{path} is stuck at phase={bundle.phase!r}: the observer never "
            "finished watching this run, so it is not evidence of one — "
            "re-run paa observe and attest the final bundle"
        )
    if bundle.evidence_tier != "T1":
        raise PaaError(
            f"{path} declares evidence_tier={bundle.evidence_tier!r}, not T1; "
            "only a T1 observation is a witness this attestation may claim"
        )
    if bundle.resume != "none":
        raise PaaError(
            f"{path} declares resume={bundle.resume!r}, not 'none'; a resumed "
            "run is not a fresh witness and cannot be attested as one"
        )
    if not bundle.run_id:
        # The verifier's exact-set check registers an evidence row's blob
        # under (digest, role) only when the row carries a non-empty
        # ``run_id``; an empty one signs a bundle the verifier refuses —
        # an ``unreferenced blob in index`` verdict for a blob this
        # builder indexed. Refused at the door instead.
        raise PaaError(
            f"{path} carries an empty run_id: evidence without a run identity "
            "cannot be cited by the bundle verifier — re-run paa observe"
        )
    raw = pinned.raw
    command = list(bundle.command)
    if redactor is not None:
        # ``read_bundle`` parsed the same single read with a strict UTF-8
        # decode, so this parse cannot see different bytes than the
        # validation above did.
        document = json.loads(raw.decode("utf-8"))
        if not isinstance(document, dict):
            raise PaaError(
                f"{path} is not a JSON object; its redacted copy cannot be "
                "built from a different shape than the observer wrote"
            )
        raw, command = _redact_observe_copy(document, str(bundle.run_id), redactor)
    _refuse_secrets(f"{path}", raw.decode("utf-8", errors="replace"))
    summary = {
        "kind": OBSERVE_SCHEMA,
        "run_id": bundle.run_id,
        "command": command,
        "evidence_tier": bundle.evidence_tier,
        "resume": bundle.resume,
        "exit_code": bundle.child.get("exit_code"),
        "state": bundle.classification.get("state"),
    }
    return summary, raw


def _observed_row(summary: dict[str, Any], blob_sha: str) -> dict[str, Any]:
    exit_code = summary.get("exit_code")
    return {
        "command": summary["command"],
        "source": "observed",
        "evidence_sha256": blob_sha,
        "exit_code": exit_code,
        "state": summary.get("state"),
        "command_green": exit_code == 0 if isinstance(exit_code, int) else None,
    }


def _isolation_payload(isolation: Mapping[str, Any]) -> dict[str, Any]:
    """Normalise a caller's sandbox facts into the mandate section's row.

    The three fields are the backend's own ``describe()`` vocabulary —
    ``backend``, ``isolation_level`` (the enum name) and ``real_containment``
    — so the bundle says exactly what the ledger's ``child_spawned`` event
    and the run summaries say, and a reader can reconcile all three. A
    caller who passes a mapping missing any of the three is refused loudly:
    an isolation row that half-names its backend is exactly the quietly
    false containment claim Phase 2 exists to remove.
    """
    backend = isolation.get("backend")
    level = isolation.get("isolation_level")
    real = isolation.get("real_containment")
    if not isinstance(backend, str) or not backend:
        raise PaaError(
            "the bundle's isolation fact needs a non-empty 'backend' — the "
            "weakest-backend honesty claim names the backend it ran on"
        )
    if not isinstance(level, str) or not level:
        raise PaaError(
            f"the bundle's isolation fact for {backend!r} needs an "
            "'isolation_level' — the rank a reader reconciles against the "
            "ledger's child_spawned event"
        )
    if not isinstance(real, bool):
        raise PaaError(
            f"the bundle's isolation fact for {backend!r} needs a boolean "
            "'real_containment' — the advisory/real distinction is the claim"
        )
    return {
        "backend": backend,
        "isolation_level": level,
        "real_containment": real,
    }


def build_bundle(
    *,
    out_dir: Path,
    workspace: Path,
    goal: str,
    requester: str = "operator",
    requester_kind: str = "cli",
    diff_since: str | None = None,
    asserted_commands: Iterable[Sequence[str]] = (),
    test_bundles: Iterable[Path] = (),
    asserted_tests: Iterable[Sequence[str]] = (),
    evidence_bundles: Iterable[Path] = (),
    extra_evidence: Iterable[tuple[str, Path, dict[str, Any]]] = (),
    observed_command_rows: Iterable[Mapping[str, Any]] = (),
    approvals: Iterable[Approval] = (),
    isolation: Mapping[str, Any] | None = None,
    repo_policy: Mapping[str, Any] | None = None,
    manifest_exclude: Callable[[str], bool] | None = None,
    redaction: RedactionRules | None = None,
    key: KeyFile,
) -> BuildResult:
    """Build one attested change bundle at ``out_dir``.

    The sequence is the crash discipline: the ``started`` skeleton lands
    first, then evidence is gathered and blobs are written, then the
    signed final manifest replaces the skeleton atomically. A build that
    dies mid-way leaves a manifest that says so.

    Beyond the observe-bundle doors, two additive inputs serve the
    recorder (C7.3): ``extra_evidence`` stores arbitrary artifact files
    as evidence blobs — the recorder's hash-chained flight record rides
    the chain as ``paa-record/1`` evidence — and ``observed_command_rows``
    carries commands a flight record *witnessed executing*, each citing
    the record blob's digest. Both are held to the same rule the
    observed/asserted split states: a row may only claim ``observed``
    when a blob in *this* bundle backs its ``evidence_sha256``.

    Phase 2 (P2-2) adds ``isolation``: the sandbox facts of the run the
    bundle attests — the backend's own ``describe()`` mapping. When
    passed, the mandate section carries an ``isolation`` row naming the
    backend, its isolation level and whether that is real containment,
    so a reviewer reads *advisory containment* off the bundle itself
    instead of inferring it from a log line. When omitted (the standalone
    ``paa attest`` path, which runs no process), the key is absent — a
    golden shape is never widened with a null.

    Issue #110 adds the repository-policy wiring over the same additive
    discipline: ``repo_policy`` (the ``{"source", "digest"}`` binding
    block) rides the signed mandate section so a reviewer's
    ``paa verify --policy`` door can bind the bundle to the policy that
    governed the run, and ``manifest_exclude`` (the policy's exclusion
    predicate) bounds what the diff manifest captures — the same
    predicate the run's observe bundle applied, so the two manifests a
    reviewer cross-checks stay like-for-like. Both absent by default;
    the standalone ``paa attest`` path never widens its golden shape.

    Issue #111 adds ``redaction``: an explicit, validated rule document
    (``paa-redaction-rules/1``). When passed, redaction runs on the copies
    going into the bundle — asserted and observed argv, the git diff and
    status texts, embedded observe-bundle transcripts and extra evidence
    files — *before* blob creation, hashing and signing, and never on
    the source workspace or the source evidence files. The secret doors
    then scan the *redacted* text: a rule that covers the secret lets
    the build proceed with the omission disclosed in the signed
    ``redaction`` summary; without a rule (or with one that does not
    cover the secret) the build refuses exactly as it always has. The
    request fields (goal, requester, approvals) are never redactable —
    an operator-supplied secret there is still a refusal. The two doors
    compose: the policy's exclusion predicate bounds the tree the
    manifest walks (#110), and the redaction rules govern the bytes the
    bounded manifest's copies carry (#111).
    """
    from paa.config import get_settings
    from paa.ledger.mandate import explicit_mandate
    from paa.storage.coldlake.cas import ContentAddressedStore

    if not goal.strip():
        raise PaaError(
            "an attested bundle needs a goal — the mandate's answer to "
            "'what was this work for' is the one field a reviewer cannot "
            "supply later"
        )
    requested_commands = [list(cmd) for cmd in asserted_commands]
    requested_tests = [list(cmd) for cmd in asserted_tests]
    # The redactor is born here and lives for the whole build: every
    # replacement it makes lands in one omission ledger, which becomes
    # the signed redaction summary. No rules, no redactor — the no-rule
    # path stays byte-identical to the pre-#111 builder.
    redactor = Redactor(rules=redaction) if redaction is not None else None
    if redactor is not None:
        for index, cmd in enumerate(requested_commands):
            requested_commands[index] = redactor.redact_argv(
                f"commands:asserted[{index}]", cmd
            )
        for index, cmd in enumerate(requested_tests):
            requested_tests[index] = redactor.redact_argv(
                f"tests:asserted[{index}]", cmd
            )
    # Every approval is rebuilt through the ``Approval`` constructor, so
    # the closed decision vocabulary and the non-empty-identity rule are
    # re-checked on whatever arrives: a duck-typed producer cannot sign a
    # row shape ``to_json()`` was never validated against.
    attest_approvals = [
        Approval(
            approver_kind=a.approver_kind,
            approver_id=a.approver_id,
            decision=a.decision,
            note=a.note,
            recorded_at=a.recorded_at,
        )
        for a in approvals
    ]
    # A final manifest is a signed, reviewer-verifiable artifact. Building
    # into its directory would begin by overwriting it with the unsigned
    # ``started`` skeleton — converting a good bundle into a crash marker
    # before any evidence was gathered — so a rebuild lands in a fresh
    # directory or is refused here, loudly. A manifest still saying
    # ``started`` is the crash-marker path and may be rebuilt over.
    final_manifest = out_dir / "manifest.json"
    if final_manifest.exists():
        try:
            existing = read_manifest(final_manifest)
        except (OSError, ValueError):
            existing = None
        if isinstance(existing, dict) and existing.get("phase") == "final":
            raise PaaError(
                f"{out_dir} already holds a final attested bundle ({existing.get('bundle_id')!r}); "
                "a rebuild here would overwrite a signed, verifiable artifact "
                "with the unsigned skeleton — build into a fresh --out"
            )
    request_texts = [goal, requester, requester_kind, diff_since or ""]
    request_texts.extend(arg for cmd in requested_commands for arg in cmd)
    request_texts.extend(arg for cmd in requested_tests for arg in cmd)
    request_texts.extend(
        field
        for a in attest_approvals
        for field in (a.approver_kind, a.approver_id, a.note)
    )
    _refuse_secrets("the attestation request", *request_texts)

    workspace = workspace.resolve()
    created_at = _utc_now_iso()
    bundle_id = hashlib.sha256(
        canonical_json(
            {"goal": goal, "workspace": str(workspace), "at": created_at}
        ).encode()
    ).hexdigest()[:24]

    # -- phase 1: the started skeleton (the crash marker) ------------------
    _write_json_atomic(
        out_dir / "manifest.json",
        {
            "schema": ATTEST_SCHEMA,
            "phase": "started",
            "bundle_id": bundle_id,
            "created_at": created_at,
            "tool_version": ATTEST_TOOL_VERSION,
            "sections": [],
            "blobs": [],
            "chain": [],
            "chain_root": None,
            "signature": None,
            "notes": {"workspace": str(workspace)},
        },
    )

    # -- phase 2a: evidence blobs first, so section rows can cite them ----
    store = ContentAddressedStore(out_dir)
    blob_entries: list[dict[str, Any]] = []
    indexed_blobs: set[tuple[str, str]] = set()

    def _index_blob(ref: Any, role: str) -> None:
        """Content addressing makes duplicate witnesses the same blob.

        The repeatable CLI flags can name one observe bundle as both a
        test and general evidence; the index records that witness once so
        the verifier's exact-set check does not flag a benign duplicate.
        """
        key = (str(ref.sha256), role)
        if key in indexed_blobs:
            return
        indexed_blobs.add(key)
        blob_entries.append(
            {"sha256": key[0], "bytes": int(ref.size_bytes), "role": role}
        )

    test_rows: list[dict[str, Any]] = []
    command_rows: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    # Redaction can change a stored evidence blob's digest; observed
    # command rows cite the digest their caller computed over the
    # original file, so the citations follow the redacted bytes here.
    # Deterministic (the remap is a pure function of the redacted bytes)
    # and disclosed: the signed omission ledger records the evidence
    # file's redaction, so the citation change is not silent.
    digest_remap: dict[str, str] = {}

    for path in test_bundles:
        summary, raw = _observe_evidence(path, redactor)
        ref = store.put(raw, compress=False)
        _index_blob(ref, f"evidence:observe:{summary['run_id']}")
        evidence_rows.append(
            {
                "kind": summary["kind"],
                "run_id": summary["run_id"],
                "sha256": ref.sha256,
                "evidence_tier": summary["evidence_tier"],
                "resume": summary["resume"],
                "command": summary["command"],
                "exit_code": summary["exit_code"],
                "state": summary["state"],
            }
        )
        test_rows.append(_observed_row(summary, ref.sha256))

    for path in evidence_bundles:
        summary, raw = _observe_evidence(path, redactor)
        ref = store.put(raw, compress=False)
        _index_blob(ref, f"evidence:observe:{summary['run_id']}")
        evidence_rows.append(
            {
                "kind": summary["kind"],
                "run_id": summary["run_id"],
                "sha256": ref.sha256,
                "evidence_tier": summary["evidence_tier"],
                "resume": summary["resume"],
                "command": summary["command"],
                "exit_code": summary["exit_code"],
                "state": summary["state"],
            }
        )
        command_rows.append(_observed_row(summary, ref.sha256))

    # The recorder's door (C7.3): arbitrary evidence artifacts — the
    # hash-chained flight record above all — stored as blobs with the
    # caller's row fields, which must name their own ``kind`` so a
    # reader never meets an evidence row it cannot interpret. The
    # digest is stamped here, from the stored bytes, because the blob's
    # name is the checksum: a caller cannot cite a digest this bundle
    # does not actually carry.
    for role, path, row_fields in extra_evidence:
        raw = path.read_bytes()
        if redactor is not None:
            redacted = redactor.redact_file_bytes(str(path), raw)
            if redacted != raw:
                digest_remap[_sha256_bytes(raw)] = _sha256_bytes(redacted)
                raw = redacted
        _refuse_secrets(f"extra evidence {path}", raw.decode("utf-8", errors="replace"))
        ref = store.put(raw, compress=False)
        kind = str(row_fields.get("kind") or "")
        if not kind:
            raise PaaError(
                f"extra evidence {path} carries no 'kind' in its row — an "
                "evidence row a reader cannot interpret is not evidence"
            )
        run_id = str(row_fields.get("run_id") or "")
        if not run_id:
            raise PaaError(
                f"extra evidence {path} carries no 'run_id' in its row — the "
                "verifier registers an evidence row's blob by (digest, role) "
                "only when the row names a run, so an anonymous blob would "
                "sign a bundle that fails its own verification"
            )
        run_ref = run_id
        index_role = f"evidence:{role}:{run_ref}"
        _index_blob(ref, index_role)
        row = dict(row_fields)
        # Stamped here, like ``index_role`` below: a row that did not name
        # its run cannot sign, and a row that does must carry it in the
        # signed manifest, not only in the blob index.
        row["run_id"] = run_id
        row["sha256"] = ref.sha256
        # The signed row names its own index role so the verifier's
        # exact-set check can tell this door's blobs from observe bundles
        # without guessing: both sides are inside the signed manifest, so
        # a relabel needs a re-sign.
        row["index_role"] = index_role
        evidence_rows.append(row)

    # The recorder's command rows (C7.3): commands a flight record
    # witnessed executing through the policy proxy. Validated against
    # the blobs this bundle actually carries — an "observed" row whose
    # evidence digest names no blob in *this* bundle is exactly the
    # quietly-false citation the observed/asserted split exists to
    # prevent, so it is refused, loudly.
    backed_digests = {b["sha256"] for b in blob_entries}
    for row_index, raw_row in enumerate(observed_command_rows):
        row = dict(raw_row)
        command = row.get("command")
        if (
            not isinstance(command, list)
            or not command
            or not all(isinstance(part, str) for part in command)
        ):
            raise PaaError(
                f"an observed command row needs a non-empty 'command' list "
                f"of strings; got {command!r}"
            )
        if redactor is not None:
            command = redactor.redact_argv(
                f"commands:observed[{row_index}]", command
            )
        cited = row.get("evidence_sha256")
        # A citation of an evidence file that redaction changed follows the
        # bytes the bundle now carries — the row must cite the blob as
        # stored, and the redaction that changed it is in the signed
        # omission ledger, so this is disclosure, not a quiet swap.
        if isinstance(cited, str):
            cited = digest_remap.get(cited, cited)
        if not isinstance(cited, str) or cited not in backed_digests:
            raise PaaError(
                "an observed command row cites evidence "
                f"{cited!r}, which is not a blob in this bundle — an "
                "observed row must be backed by bytes the bundle carries"
            )
        _refuse_secrets("an observed command row", *command)
        exit_code = row.get("exit_code")
        command_rows.append(
            {
                "command": command,
                "source": "observed",
                "evidence_sha256": cited,
                "exit_code": exit_code,
                "state": row.get("state"),
                "command_green": exit_code == 0 if isinstance(exit_code, int) else None,
            }
        )

    # -- phase 2b: the six section payloads ---------------------------------
    mandate = explicit_mandate(
        kind=requester_kind,
        requester_id=requester,
        policy=get_settings().policy,
        workspace=str(workspace),
    )

    # The workspace manifest: the content identity of every file, so a
    # reviewer can check a clean checkout against the attestation. .git
    # is skipped by the walker (the observe bundle's own rule) because
    # git's churn is the git block's business, not the content manifest's.
    # ``manifest_exclude`` (issue #110) applies the repository policy's
    # exclusion predicate — the same filter the run's observe bundle
    # applied, so the two manifests the consistency door cross-checks
    # count the same tree. The redactor (issue #111) then governs the
    # texts and paths of the *copies* that ride the bundle; the two doors
    # compose over the same walk without touching the tree itself.
    snapshot = snapshot_manifest(workspace, exclude=manifest_exclude)
    git_facts = _git_facts(workspace, diff_since, redactor)
    # The workspace manifest's file paths are git-status material: a
    # secret-shaped filename must not ride the manifest's path list any
    # more than the porcelain status itself, so the git_status rules
    # apply here too — on the signed copy, never on the tree.
    manifest_files = [f.to_json() for f in snapshot.files]
    if redactor is not None:
        _redact_manifest_paths({"files": manifest_files}, "git.manifest", redactor)

    mandate_section: dict[str, Any] = {
        "v": 1,
        "goal": goal,
        **mandate.granted_payload(),
    }
    if isolation is not None:
        # P2-2: the run-context fact rides the signed mandate section as
        # an additive key — present when the builder was told one, absent
        # otherwise, never a null-widened golden. The verifier checks
        # digests and the chain, not the mandate's key set, so an older
        # verifier still verifies this bundle.
        mandate_section["isolation"] = _isolation_payload(isolation)
    if repo_policy is not None:
        # Issue #110: the repository-policy binding rides the signed
        # mandate section the same additive way — the source names where
        # the declaration lived, the digest is the canonical
        # content-and-origin identity, and a verifier holding the trusted
        # file recomputes and compares (the "policy changed between run and
        # verification" door). A relabel needs a re-sign, like every row
        # inside the sections.
        mandate_section["repo_policy"] = dict(repo_policy)

    sections: dict[str, dict[str, Any]] = {
        "mandate": mandate_section,
        "diff": {
            "v": 1,
            "workspace": str(workspace),
            "git": git_facts,
            "manifest": {
                "count": snapshot.count,
                "files": manifest_files,
                "truncated": False,
            },
        },
        "commands": {
            "v": 1,
            "entries": command_rows
            + [
                {
                    "command": list(cmd),
                    "source": "asserted",
                    "evidence_sha256": None,
                    "exit_code": None,
                    "state": None,
                    "command_green": None,
                    "note": "asserted by the producer; no observe bundle "
                    "witnessed it",
                }
                for cmd in requested_commands
            ],
        },
        "tests": {
            "v": 1,
            "entries": test_rows
            + [
                {
                    "command": list(cmd),
                    "source": "asserted",
                    "evidence_sha256": None,
                    "exit_code": None,
                    "state": None,
                    "command_green": None,
                    "note": "asserted by the producer; no observe bundle "
                    "witnessed it and no outcome is claimed",
                }
                for cmd in requested_tests
            ],
        },
        "approvals": {"v": 1, "entries": [a.to_json() for a in attest_approvals]},
        "evidence": {"v": 1, "bundles": evidence_rows},
    }

    # -- phase 2c: section blobs, then the chain over their digests --------
    section_digests: list[tuple[str, str]] = []
    section_sizes: dict[str, int] = {}
    for name in SECTION_ORDER:
        raw = canonical_json(sections[name]).encode("utf-8")
        ref = store.put(raw, compress=False)
        _index_blob(ref, f"section:{name}")
        section_digests.append((name, ref.sha256))
        section_sizes[name] = ref.size_bytes

    steps = chain_steps(section_digests)
    chain_root = steps[-1]

    # -- phase 3: the signature and the final manifest ----------------------
    # The blob index is part of what is signed. It used to be appended after
    # signing, which let a reviewer (or an attacker) delete an evidence row
    # from the index and get a green verdict with a different evidence count;
    # the only thing protecting it was the file's own readability.
    blobs_index = sorted(blob_entries, key=lambda b: (b["role"], b["sha256"]))
    notes = {
        "workspace": str(workspace),
        "diff_since": diff_since,
        "signing_secure": key.secure,
    }
    signature_claims: dict[str, Any] = {
        "algorithm": key.algorithm,
        "key_id": key.key_id,
        "public_key_b64": key.public_b64,
    }
    # The redaction summary is part of what is signed — a reviewer must be
    # able to trust the omission ledger's accounting, and a swapped ledger
    # has to break the signature. The rule *patterns* are deliberately
    # absent: a pattern can be written against a literal secret, so echoing
    # it would put the secret inside the signature. The block appears only
    # when rules were supplied — a golden shape is never widened with a
    # null, and rule-less bundles stay byte-identical to pre-#111 ones.
    redaction_block: dict[str, Any] | None = None
    if redactor is not None:
        redaction_block = redactor.signed_block()
        _refuse_secrets(
            "the redaction summary",
            json.dumps(redaction_block, sort_keys=True),
        )
    signed_header: dict[str, Any] = {
        "schema": ATTEST_SCHEMA,
        "bundle_id": bundle_id,
        "created_at": created_at,
        "tool_version": ATTEST_TOOL_VERSION,
        "sections": [
            {"name": name, "sha256": digest} for name, digest in section_digests
        ],
        "chain_root": chain_root,
        "blobs": blobs_index,
        "notes": notes,
        # The algorithm and key are signed too. A manifest cannot claim
        # "ed25519" over a symmetric tag without breaking the signature;
        # ``signed_over`` below is the verifier's recomputation check.
        "signature_claims": signature_claims,
    }
    if redaction_block is not None:
        signed_header["redaction"] = redaction_block
    signed_bytes = canonical_json(signed_header).encode("utf-8")
    signature_value = sign_attestation(signed_bytes, key.private_b64, key.algorithm)

    warnings: list[str] = [str(w) for w in git_facts.get("warnings", [])]
    if not key.secure:
        warnings.append(
            "signed with the symmetric dev fallback — forgeable by anyone who "
            "can verify; not an attestation, a rehearsal of one"
        )
    if sections["tests"]["entries"] and all(
        entry["source"] == "asserted" for entry in sections["tests"]["entries"]
    ):
        warnings.append(
            "every test row is asserted: no observe bundle witnessed a test "
            "run, so the bundle records claims, not evidence"
        )
    if redaction_block is not None and redaction_block["omissions"]:
        rule_ids = [str(rule["id"]) for rule in redaction_block["rules"]]
        shown = ", ".join(rule_ids[:5]) + (
            f" (+{len(rule_ids) - 5} more)" if len(rule_ids) > 5 else ""
        )
        warnings.append(
            f"{len(redaction_block['omissions'])} evidence omission(s) "
            f"redacted before signing under {len(rule_ids)} rule(s) ({shown}); "
            "the redacted material is omitted by rule — its absence is not "
            "proof that no activity occurred"
        )

    manifest: dict[str, Any] = {
        **signed_header,
        "phase": "final",
        "chain": steps,
        "signature": {
            **signature_claims,
            "claims": signature_claims,
            "value_b64": signature_value,
            "signed_over": _sha256_bytes(signed_bytes),
        },
    }
    _write_json_atomic(out_dir / "manifest.json", manifest)

    observed_tests = sum(
        1 for entry in sections["tests"]["entries"] if entry["source"] == "observed"
    )
    asserted_test_count = len(sections["tests"]["entries"]) - observed_tests
    return BuildResult(
        bundle_dir=out_dir,
        bundle_id=bundle_id,
        chain_root=chain_root,
        key_id=key.key_id,
        algorithm=key.algorithm,
        section_sizes=section_sizes,
        evidence_count=len(evidence_rows),
        observed_tests=observed_tests,
        asserted_tests=asserted_test_count,
        warnings=tuple(warnings),
        redaction=redaction_block,
    )


def read_manifest(path: Path) -> dict[str, Any]:
    """Read and schema-check a manifest. Raises ``ValueError`` for a
    foreign schema — a directory that is not a ``paa-attest-bundle/1``
    must not be silently reinterpreted — and for a body that is not a
    JSON object at all (a list or scalar swapped in between reads)."""
    raw: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(
            f"{path} is not a {ATTEST_SCHEMA} manifest (not a JSON object)"
        )
    if raw.get("schema") != ATTEST_SCHEMA:
        raise ValueError(
            f"{path} is not a {ATTEST_SCHEMA} manifest "
            f"(schema={raw.get('schema')!r})"
        )
    return raw

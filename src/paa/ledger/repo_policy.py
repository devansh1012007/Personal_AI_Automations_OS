"""The repository policy file (P1.2, T-013): strict TOML loader + schema.

``.paa/policy.toml`` — the spec's "``.paa/policy.yaml`` or equivalent"
(NEW_PRODUCT_SPEC.md:294-307; the TOML half of "or equivalent" decided by
ORCH per ADR-0030's no-PyYAML stance and plan §L Q11; stdlib ``tomllib``, no
new dependency). The file declares nine groups — policy version; allowed
harness identities/versions; required capture tier; approved signer trust
roots; required tests and commands; file/path exclusions; approval
requirements; maximum run/resource budgets; retention/export settings — and
the spec's two hard sentences are this module's contract:

> The file cannot grant more authority than the local runtime or CI runner
> actually possesses. Unknown keys and unsupported capabilities must be
> refused, not ignored.

Refusal semantics (all named, none ignored):

* a missing file is :class:`RepoPolicyMissing` — "no policy file" is distinct
  from "broken policy file" (``paa`` callers ask for the file explicitly, so
  an absent file is still a refusal, but a named absence, not a parse error);
* every other defect is :class:`RepoPolicyRefusal` carrying *all* the reasons
  found in one pass (the ``validate_report`` gate pattern — an operator fixes
  the file once, not once per retry);
* unknown keys — top-level or inside any group — are refused *by name*;
* unsupported capabilities are refused *by name*: a capture tier the runtime
  does not produce, a harness policy mode PAA's profile layer never grants, a
  pinned harness version (the recorder records the harness argv, not
  versions), more than one trust root (the verifier pins exactly one key per
  invocation), a capture budget beyond the shipped runtime's own ceiling, an
  automatic export (evidence leaves the machine only as hand-packed offline
  bundles), and a waiver of the approval gate;
* value-type mismatches, path-traversal-shaped exclusion paths, and
  duplicate/shadowed ``[[harness]]`` identities are refused;
* a file over :data:`MAX_POLICY_FILE_BYTES` is refused by name before it is
  read — a policy is a small declaration, not a data blob;
* a file whose TOML nesting exceeds the parser's recursion limit is refused
  by name ("too deeply nested/structured to parse safely") — a raw
  ``RecursionError`` traceback never escapes this loader.

The authority ceiling is data, not prose: :data:`SUPPORTED_CAPTURE_TIERS`,
:data:`SUPPORTED_HARNESS_MODES`, :data:`MAX_TRUST_ROOTS`,
:data:`CAPTURE_BYTES_FLOOR`/:data:`CAPTURE_BYTES_CEILING` and
:data:`SUPPORTED_EXPORT_MODES` each name the subsystem fact that bounds them,
and ``tests/ledger/test_repo_policy.py`` proves the loader's accepted
vocabulary is a subset of those runtime constants.

This module does NOT create or read ``.paa/policy.toml`` for *this*
repository — committing a repo-enforcing policy file would change the repo's
own runtime semantics, which is out of T-013's scope (ADR-0057). The example
lives as a test fixture and verbatim in the ADR.

Since issue #110 the module also owns the runtime wiring over the parsed
policy: discovery at the run boundary
(:func:`discover_repo_policy` / :func:`select_repo_policy`), the
run-boundary enforcement door (:func:`enforce_run_boundary` — harness
identity, pinned mode, capture tier), the canonical binding block a run
record and attested bundle carry (:func:`repo_policy_binding`), the
exclusion predicate evidence capture applies (:func:`exclusion_matcher`),
and the required-command split (:func:`required_command_argv`). The wiring
functions are pure over the parsed policy: no door here reads settings,
opens a store, or grants a capability the loader did not already accept.
"""

from __future__ import annotations

import fnmatch
import hashlib
import shlex
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

from paa.core.errors import PaaError
from paa.core.types import Permission
from paa.ledger.events import canonical_json
from paa.ledger.profiles import PROFILE_SPECS

__all__ = [
    "CAPTURE_BYTES_CEILING",
    "CAPTURE_BYTES_FLOOR",
    "DISCOVERY_WALKUP_LIMIT",
    "MAX_POLICY_FILE_BYTES",
    "MAX_TRUST_ROOTS",
    "REPO_POLICY_RELATIVE_PATH",
    "REPO_POLICY_VERSION",
    "RUNTIME_EVIDENCE_TIER",
    "SUPPORTED_CAPTURE_TIERS",
    "SUPPORTED_EXPORT_MODES",
    "SUPPORTED_HARNESS_MODES",
    "HarnessRule",
    "RepoPolicy",
    "RepoPolicyMissing",
    "RepoPolicyRefusal",
    "RepoPolicyViolation",
    "default_repo_policy_path",
    "discover_repo_policy",
    "enforce_run_boundary",
    "exclusion_matcher",
    "harness_identity",
    "load_repo_policy",
    "repo_policy_binding",
    "repo_policy_digest",
    "repo_policy_payload",
    "required_command_argv",
    "select_repo_policy",
]

#: The file's format tag — "policy version" (NEW_PRODUCT_SPEC.md:297). One
#: constant, one accepted value; there is no negotiation and no fallback.
REPO_POLICY_VERSION: Final[str] = "paa-repo-policy/1"

#: The capture tier the runtime actually produces — observe/bundle.py:56
#: ``EVIDENCE_TIER = "T1"``, the only tier any emitted bundle carries and the
#: only tier the verifier accepts (attest/bundle.py:512-514 refuses any
#: bundle declaring another). A policy demanding any other tier — higher *or*
#: lower — demands a capture capability this runtime does not possess.
SUPPORTED_CAPTURE_TIERS: Final[tuple[str, ...]] = ("T1",)

#: The harness policy modes PAA's own profile layer actually grants — the
#: ``recorder_mode`` rows of ``PROFILE_SPECS`` (ledger/profiles.py:125-154).
#: The recorder's ``POLICY_MODES`` also contains ``"bypass"``, but no PAA
#: profile ever selects it, so a repo policy file demanding it would grant
#: authority above the profile layer's ceiling — refused.
SUPPORTED_HARNESS_MODES: Final[frozenset[str]] = frozenset(
    spec.recorder_mode
    for spec in PROFILE_SPECS.values()
    if spec.recorder_mode is not None
)

#: The verifier pins exactly one signer key per invocation — ``--trust`` is a
#: single option (cli/attest.py:375-380). A policy naming several approved
#: trust roots demands a trust-store capability the runtime does not have.
MAX_TRUST_ROOTS: Final[int] = 1

#: The runtime's capture budget bounds (config.py:577-579:
#: ``max_capture_bytes: int = Field(default=8 * 1024 * 1024, ge=4096)``).
#: A policy budget above the shipped ceiling promises more captured evidence
#: than the runtime produces; below the floor it is not even expressible as a
#: runtime setting.
CAPTURE_BYTES_CEILING: Final[int] = 8 * 1024 * 1024
CAPTURE_BYTES_FLOOR: Final[int] = 4096

#: The read bound for a policy file — named because it is a *decision*. The
#: documented example is under a kilobyte and ``read_bytes()`` is unbounded;
#: without a cap a multi-gigabyte "policy" ends in a raw ``MemoryError``
#: outside the refusal vocabulary (review R-W5-007 / T-W5-005). One mebibyte
#: is ~1000x the largest honest policy; anything larger is refused before it
#: is buffered, by name.
MAX_POLICY_FILE_BYTES: Final[int] = 1_048_576

#: The only export posture the runtime possesses: evidence leaves the machine
#: as hand-packed offline bundles (``paa attest pack``). There is no
#: automatic export/sync path for evidence.
SUPPORTED_EXPORT_MODES: Final[tuple[str, ...]] = ("manual",)

#: The nine P1.2 declaration groups (NEW_PRODUCT_SPEC.md:297-305); the
#: version tag rides beside them. Anything else at the top level is refused
#: by name.
_DECLARATION_GROUPS: Final[tuple[str, ...]] = (
    "harness",
    "capture",
    "trust",
    "tests",
    "exclusions",
    "approvals",
    "budgets",
    "retention",
)

_KNOWN_TOP_LEVEL_KEYS: Final[frozenset[str]] = frozenset(
    ("policy_version", *_DECLARATION_GROUPS)
)


class RepoPolicyMissing(PaaError):
    """No policy file at the path the caller asked for.

    A named absence, deliberately distinct from every parse/validation
    refusal: the caller asked for the file explicitly, so "no file" is a
    refusal too — but it is *this* refusal, not a broken-file one.
    """

    def __init__(self, path: Path) -> None:
        super().__init__(f"no repository policy file at {path}", path=str(path), kind="missing")
        self.path = path


class RepoPolicyRefusal(PaaError):
    """The policy file exists but is refused; ``reasons`` names every defect.

    One pass collects *all* the named problems (the ``validate_report`` gate
    pattern), so an operator sees every refusal at once instead of one per
    retry. ``reasons`` rides in the ``PaaError`` details, so ``to_payload()``
    makes the refusal ledger-writable without reconstruction.
    """

    def __init__(self, reasons: list[str], *, source: Path) -> None:
        super().__init__(
            "repository policy file refused",
            reasons=list(reasons),
            source=str(source),
            kind="refused",
        )
        self.reasons: tuple[str, ...] = tuple(reasons)
        self.source = source


@dataclass(frozen=True, slots=True)
class HarnessRule:
    """One ``[[harness]]`` entry: an identity, its allowed versions, its mode.

    ``versions`` carries only the ``"*"`` wildcard — the only value the
    runtime can honor (it records the harness argv, not versions —
    recorder/record.py:726-738); ``mode`` is ``None`` or one of
    :data:`SUPPORTED_HARNESS_MODES`.
    """

    identity: str
    versions: tuple[str, ...]
    mode: str | None


@dataclass(frozen=True, slots=True)
class RepoPolicy:
    """The validated, immutable policy object (frozen; tuple/frozenset members).

    ``gated_permissions`` is the resolved :class:`~paa.core.types.Permission`
    set the file adds to the runtime's own sensitive gate set
    (``SENSITIVE_PERMISSIONS``) — resolved at load so every consumer receives
    tokens, never raw strings.
    """

    source: Path
    policy_version: str
    harness: tuple[HarnessRule, ...]
    capture_tier: str
    trust_root: str
    required_commands: tuple[str, ...]
    exclusions: tuple[str, ...]
    approvals_required: bool
    gated_permissions: frozenset[Permission]
    max_capture_bytes: int
    retention_export: str


def repo_policy_payload(policy: RepoPolicy) -> dict[str, Any]:
    """The canonical payload a policy's digest is taken over.

    Same construction as ``profile_payload`` (ledger/profiles.py) so the
    digest composes with the profile/mandate/record digest family.
    """
    return {
        "v": 1,
        "policy_version": policy.policy_version,
        "source": str(policy.source),
        "harness": [
            {"identity": rule.identity, "versions": list(rule.versions), "mode": rule.mode}
            for rule in policy.harness
        ],
        "capture_tier": policy.capture_tier,
        "trust_root": policy.trust_root,
        "required_commands": list(policy.required_commands),
        "exclusions": list(policy.exclusions),
        "approvals_required": policy.approvals_required,
        "gated_permissions": sorted(p.value for p in policy.gated_permissions),
        "max_capture_bytes": policy.max_capture_bytes,
        "retention_export": policy.retention_export,
    }


def repo_policy_digest(policy: RepoPolicy) -> str:
    """The policy's identity digest: SHA-256 over its canonical payload.

    The payload includes the policy's *source path*
    (:func:`repo_policy_payload`), so this is a content-and-origin identity,
    NOT a pure content address: byte-identical content at two paths digests
    differently, by design — where the declaration lives is part of what was
    validated (review R-W5-004). Identity, not authenticity — a modified
    loader produces self-consistent digests; the ledger hash chain remains
    the integrity layer (ADR-0056 Consequences).
    """
    return hashlib.sha256(
        canonical_json(repo_policy_payload(policy)).encode("utf-8")
    ).hexdigest()


# ---------------------------------------------------------------------------
# The strict gate: one walk, all reasons, every refusal named.
# ---------------------------------------------------------------------------


def _type_refusal(group: str, key: str, got: Any, want: str) -> str:
    return f"[{group}] {key} must be {want} (got {type(got).__name__})"


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _is_traversal_shaped(path: str) -> bool:
    """A path that escapes the tree it is declared inside.

    Refuses absolute paths, drive/UNC/tilde shapes, and any ``..`` segment
    across both separators. The exclusion list bounds what may be *ignored*;
    an exclusion pointing outside the tree would ignore evidence itself.
    """
    if not path or path.startswith(("/", "\\")) or ":" in path or path.startswith("~"):
        return True
    return any(seg == ".." for seg in path.replace("\\", "/").split("/"))


def _parse_harness(value: Any, reasons: list[str]) -> tuple[HarnessRule, ...]:
    """``[[harness]]`` — allowed harness identities/versions (NPS:298).

    Ceiling: identities are enforceable (the recorder records the harness
    argv, recorder/record.py:726-738); version pins are NOT (nothing in the
    runtime checks harness versions — unsupported, refused by name); ``mode``
    must be one :data:`SUPPORTED_HARNESS_MODES` (a mode the profile layer
    never grants, e.g. the recorder's ``bypass``, would grant authority above
    the profile layer's ceiling).
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        reasons.append(
            "[harness] must be an array of tables ([[harness]]) "
            f"(got {type(value).__name__})"
        )
        return ()
    if not value:
        reasons.append(
            "[harness] declares no identities — at least one [[harness]] entry is required"
        )
        return ()
    rules: list[HarnessRule] = []
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, dict):
            reasons.append(f"[harness] entry must be a table (got {entry!r})")
            continue
        unknown = sorted(set(entry) - {"identity", "versions", "mode"})
        if unknown:
            reasons.append(f"unknown key in [harness]: {', '.join(unknown)}")
        identity = entry.get("identity")
        if not isinstance(identity, str) or not identity.strip():
            reasons.append("[harness] identity must be a non-empty string")
        elif _is_traversal_shaped(identity) or "/" in identity or "\\" in identity:
            reasons.append(
                f"[harness] identity {identity!r} is path-shaped — it names a harness, "
                "not a path"
            )
        else:
            if identity in seen:
                reasons.append(
                    f"duplicate [harness] identity: {identity!r} (shadowed declaration)"
                )
            seen.add(identity)
        versions: tuple[str, ...] = ()
        declared_versions = entry.get("versions", ["*"])
        if not _is_string_list(declared_versions):
            reasons.append(
                _type_refusal("harness", "versions", declared_versions, "a list of strings")
            )
        elif not declared_versions:
            # Same stance as every other empty declaration in this loader:
            # an empty allow-list grants nothing yet declares an allow-list.
            reasons.append(
                "[harness] versions declares an empty allow-list — it grants nothing; "
                "omit the key entirely (the wildcard is the default) or declare ['*']"
            )
        elif any(v != "*" for v in declared_versions):
            pinned = [v for v in declared_versions if v != "*"]
            reasons.append(
                f"unsupported capability in [harness] versions: {pinned!r} — the runtime "
                "records the harness argv, not versions (recorder/record.py); only the "
                "wildcard '*' is supported"
            )
        elif len(set(declared_versions)) != len(declared_versions):
            reasons.append(
                f"[harness] duplicate version entries in {declared_versions!r} — each "
                "entry may be declared once; the wildcard '*' is the only supported value"
            )
        else:
            versions = tuple(declared_versions)
        mode = entry.get("mode")
        parsed_mode: str | None = None
        if mode is not None:
            if not isinstance(mode, str):
                reasons.append(_type_refusal("harness", "mode", mode, "a string"))
            elif mode not in SUPPORTED_HARNESS_MODES:
                reasons.append(
                    f"unsupported capability in [harness] mode: {mode!r} — PAA's profile "
                    f"layer grants exactly {sorted(SUPPORTED_HARNESS_MODES)}"
                )
            else:
                parsed_mode = mode
        if isinstance(identity, str) and identity.strip():
            rules.append(HarnessRule(identity=identity, versions=versions, mode=parsed_mode))
    return tuple(rules)


def _parse_capture(value: Any, reasons: list[str]) -> str:
    """``[capture]`` — the required capture tier (NPS:299).

    Ceiling: :data:`SUPPORTED_CAPTURE_TIERS` — the runtime produces exactly
    one tier; demanding a stronger one grants authority the runtime lacks,
    demanding a weaker one demands evidence the runtime never emits.
    """
    if value is None:
        return ""
    if not isinstance(value, dict):
        reasons.append(f"[capture] must be a table (got {type(value).__name__})")
        return ""
    unknown = sorted(set(value) - {"tier"})
    if unknown:
        reasons.append(f"unknown key in [capture]: {', '.join(unknown)}")
    tier = value.get("tier")
    if tier is None:
        reasons.append("[capture] must declare tier")
        return ""
    if not isinstance(tier, str):
        reasons.append(_type_refusal("capture", "tier", tier, "a string"))
        return ""
    if tier not in SUPPORTED_CAPTURE_TIERS:
        reasons.append(
            f"unsupported capability in [capture]: tier {tier!r} — the runtime captures "
            f"exactly {list(SUPPORTED_CAPTURE_TIERS)} evidence (observe/bundle.py "
            "EVIDENCE_TIER; the verifier refuses any other tier)"
        )
        return ""
    return tier


def _parse_trust(value: Any, reasons: list[str]) -> str:
    """``[trust]`` — the approved signer trust roots (NPS:300).

    Ceiling: :data:`MAX_TRUST_ROOTS` — the verifier pins exactly one signer
    key per invocation (``paa attest verify --trust``); a trust *store* of
    several roots is a capability the runtime does not possess.
    """
    if value is None:
        return ""
    if not isinstance(value, dict):
        reasons.append(f"[trust] must be a table (got {type(value).__name__})")
        return ""
    unknown = sorted(set(value) - {"roots"})
    if unknown:
        reasons.append(f"unknown key in [trust]: {', '.join(unknown)}")
    roots = value.get("roots")
    if not _is_string_list(roots):
        reasons.append(_type_refusal("trust", "roots", roots, "a list of strings"))
        return ""
    if not roots:
        reasons.append("[trust] roots must name exactly one approved signer key")
        return ""
    if len(roots) > MAX_TRUST_ROOTS:
        reasons.append(
            f"unsupported capability in [trust]: {len(roots)} roots — the verifier pins "
            "exactly one signer key per invocation (cli/attest.py --trust)"
        )
        return ""
    if not roots[0].strip():
        reasons.append("[trust] roots must name exactly one approved signer key")
        return ""
    return cast(str, roots[0])


def _parse_tests(value: Any, reasons: list[str]) -> tuple[str, ...]:
    """``[tests]`` — the required tests and commands (NPS:301).

    Pure restriction: the group grants nothing, so its ceiling is its shape —
    every entry must be a non-empty command string (an empty list declares
    nothing and is refused as a malformed declaration).
    """
    if value is None:
        return ()
    if not isinstance(value, dict):
        reasons.append(f"[tests] must be a table (got {type(value).__name__})")
        return ()
    unknown = sorted(set(value) - {"required"})
    if unknown:
        reasons.append(f"unknown key in [tests]: {', '.join(unknown)}")
    required = value.get("required")
    if not _is_string_list(required):
        reasons.append(_type_refusal("tests", "required", required, "a list of strings"))
        return ()
    if not required:
        reasons.append("[tests] required declares no commands — at least one is required")
        return ()
    for command in required:
        if not command.strip():
            reasons.append(f"[tests] required contains an empty/blank command {command!r}")
    return tuple(cast(list[str], required))


def _parse_exclusions(value: Any, reasons: list[str]) -> tuple[str, ...]:
    """``[exclusions]`` — the file/path exclusions (NPS:302).

    Shape ceiling: a path may only point *inside* the declared tree —
    absolute, drive/UNC, tilde, and ``..``-segment shapes are refused (an
    exclusion that escapes the tree would ignore evidence itself).
    """
    if value is None:
        return ()
    if not isinstance(value, dict):
        reasons.append(f"[exclusions] must be a table (got {type(value).__name__})")
        return ()
    unknown = sorted(set(value) - {"paths"})
    if unknown:
        reasons.append(f"unknown key in [exclusions]: {', '.join(unknown)}")
    paths = value.get("paths")
    if not _is_string_list(paths):
        reasons.append(_type_refusal("exclusions", "paths", paths, "a list of strings"))
        return ()
    for path in cast(list[str], paths):
        if not path.strip():
            reasons.append(f"[exclusions] paths contains an empty/blank entry {path!r}")
        elif _is_traversal_shaped(path):
            reasons.append(
                f"[exclusions] path {path!r} is traversal-shaped — an exclusion may only "
                "point inside the declared tree"
            )
    return tuple(cast(list[str], paths))


def _parse_approvals(value: Any, reasons: list[str]) -> tuple[bool, frozenset[Permission]]:
    """``[approvals]`` — the approval requirements (NPS:303).

    Ceiling: ``required`` may only declare ``true`` — a waiver would grant the
    authority to skip a human gate, which the file cannot possess (the
    runtime grants autonomy through its operator's mode choice, never through
    this file). ``permissions`` must name existing
    :class:`~paa.core.types.Permission` tokens — resolved here into the
    enforcement-ready set; unknown tokens are refused by name.
    """
    if value is None:
        return True, frozenset()
    if not isinstance(value, dict):
        reasons.append(f"[approvals] must be a table (got {type(value).__name__})")
        return True, frozenset()
    unknown = sorted(set(value) - {"required", "permissions"})
    if unknown:
        reasons.append(f"unknown key in [approvals]: {', '.join(unknown)}")
    required = value.get("required")
    if required is not True:
        reasons.append(
            "[approvals] required must be literal true — a policy file cannot waive "
            "human approval gates"
        )
    tokens: set[Permission] = set()
    declared = value.get("permissions", [])
    if not _is_string_list(declared):
        reasons.append(_type_refusal("approvals", "permissions", declared, "a list of strings"))
        return required is True, frozenset()
    seen: set[str] = set()
    for token in declared:
        if token in seen:
            reasons.append(f"[approvals] duplicate permission: {token!r}")
        seen.add(token)
        try:
            tokens.add(Permission(token))
        except ValueError:
            reasons.append(
                f"unsupported capability in [approvals] permissions: {token!r} is not a "
                "Permission token (paa.core.types.Permission)"
            )
    return required is True, frozenset(tokens)


def _parse_budgets(value: Any, reasons: list[str]) -> int:
    """``[budgets]`` — the maximum run/resource budgets (NPS:304).

    Ceiling: :data:`CAPTURE_BYTES_FLOOR`/`CEILING` mirror the runtime's own
    capture budget constraint (config.py ``Field(default=8MiB, ge=4096)``) —
    a budget above the ceiling promises more captured evidence than the
    runtime possesses; below the floor it is not even expressible as a
    runtime setting.
    """
    if value is None:
        return CAPTURE_BYTES_CEILING
    if not isinstance(value, dict):
        reasons.append(f"[budgets] must be a table (got {type(value).__name__})")
        return CAPTURE_BYTES_CEILING
    unknown = sorted(set(value) - {"max_capture_bytes"})
    if unknown:
        reasons.append(f"unknown key in [budgets]: {', '.join(unknown)}")
    budget = value.get("max_capture_bytes")
    if not isinstance(budget, int) or isinstance(budget, bool):
        reasons.append(_type_refusal("budgets", "max_capture_bytes", budget, "an integer"))
        return CAPTURE_BYTES_CEILING
    if budget < CAPTURE_BYTES_FLOOR:
        reasons.append(
            f"[budgets] max_capture_bytes={budget} is below the runtime's own floor "
            f"({CAPTURE_BYTES_FLOOR}) — not expressible as a runtime setting"
        )
    if budget > CAPTURE_BYTES_CEILING:
        reasons.append(
            f"unsupported capability in [budgets]: max_capture_bytes={budget} exceeds the "
            f"runtime's shipped capture ceiling ({CAPTURE_BYTES_CEILING}) — the file "
            "cannot grant more authority than the runtime possesses"
        )
    return budget


def _parse_retention(value: Any, reasons: list[str]) -> str:
    """``[retention]`` — the retention/export settings (NPS:305).

    Ceiling: :data:`SUPPORTED_EXPORT_MODES` — the runtime's only export path
    is the hand-packed offline bundle (``paa attest pack``); an automatic
    export/sync posture is a capability the runtime does not possess.
    """
    if value is None:
        return ""
    if not isinstance(value, dict):
        reasons.append(f"[retention] must be a table (got {type(value).__name__})")
        return ""
    unknown = sorted(set(value) - {"export"})
    if unknown:
        reasons.append(f"unknown key in [retention]: {', '.join(unknown)}")
    export = value.get("export")
    if not isinstance(export, str):
        reasons.append(_type_refusal("retention", "export", export, "a string"))
        return ""
    if export not in SUPPORTED_EXPORT_MODES:
        reasons.append(
            f"unsupported capability in [retention]: export {export!r} — the runtime "
            "exports evidence only as hand-packed offline bundles (paa attest pack)"
        )
        return ""
    return export


def _oversize_refusal(path: Path, actual: int) -> RepoPolicyRefusal:
    """The named over-limit refusal — one message for both check points."""
    return RepoPolicyRefusal(
        [
            f"policy file is {actual} bytes, over the MAX_POLICY_FILE_BYTES limit of "
            f"{MAX_POLICY_FILE_BYTES} bytes — a policy is a small declaration, not a "
            "data blob"
        ],
        source=path,
    )


def load_repo_policy(path: Path | str) -> RepoPolicy:
    """Load ``path`` as a ``paa-repo-policy/1`` file; refuse anything else.

    Missing file → :class:`RepoPolicyMissing`; every other defect —
    unreadable, over the :data:`MAX_POLICY_FILE_BYTES` read limit, invalid
    TOML, too deeply nested/structured to parse safely, wrong/missing
    ``policy_version``, unknown key, unsupported capability, type mismatch,
    traversal-shaped path, duplicate identity — is one
    :class:`RepoPolicyRefusal` carrying all the named reasons found in a
    single pass.
    """
    path = Path(path)
    if not path.is_file():
        raise RepoPolicyMissing(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise RepoPolicyRefusal(
            [f"unreadable policy file: {type(exc).__name__}: {exc}"], source=path
        ) from exc
    if size > MAX_POLICY_FILE_BYTES:
        raise _oversize_refusal(path, size)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise RepoPolicyRefusal(
            [f"unreadable policy file: {type(exc).__name__}: {exc}"], source=path
        ) from exc
    if len(raw) > MAX_POLICY_FILE_BYTES:
        # It grew between the stat and the read; the cap still binds.
        raise _oversize_refusal(path, len(raw))
    try:
        document = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise RepoPolicyRefusal(
            [f"invalid TOML: {type(exc).__name__}: {exc}"], source=path
        ) from exc
    except RecursionError as exc:
        # A pathological nesting depth (deep arrays / inline tables) makes
        # stdlib tomllib raise a raw RecursionError — a hostile-file escape
        # path tomllib does not name as a parse error. Convert it into the
        # refusal vocabulary instead of letting a bare traceback escape
        # (R-W5-001 / T-W5-001): the module contract is that every defect is
        # a RepoPolicyRefusal.
        raise RepoPolicyRefusal(
            [
                "policy file is too deeply nested/structured to parse safely "
                f"(RecursionError: {exc}) — the parser hit its recursion limit "
                "before it could name a defect"
            ],
            source=path,
        ) from exc

    reasons: list[str] = []
    version = document.get("policy_version")
    if version is None:
        reasons.append("missing required key: policy_version")
    elif not isinstance(version, str) or version != REPO_POLICY_VERSION:
        reasons.append(
            f"unsupported policy_version {version!r} — this loader speaks exactly "
            f"{REPO_POLICY_VERSION!r}"
        )
    extras = sorted(set(document) - _KNOWN_TOP_LEVEL_KEYS)
    if extras:
        reasons.append(f"unknown top-level key(s): {', '.join(extras)}")
    for group in _DECLARATION_GROUPS:
        if group not in document:
            reasons.append(f"missing required declaration group: [{group}]")

    harness_rules = _parse_harness(document.get("harness"), reasons)
    capture_tier = _parse_capture(document.get("capture"), reasons)
    trust_root = _parse_trust(document.get("trust"), reasons)
    required_commands = _parse_tests(document.get("tests"), reasons)
    exclusions = _parse_exclusions(document.get("exclusions"), reasons)
    approvals_required, gated_permissions = _parse_approvals(document.get("approvals"), reasons)
    max_capture_bytes = _parse_budgets(document.get("budgets"), reasons)
    retention_export = _parse_retention(document.get("retention"), reasons)

    if reasons:
        raise RepoPolicyRefusal(reasons, source=path)

    return RepoPolicy(
        source=path,
        policy_version=document["policy_version"],
        harness=harness_rules,
        capture_tier=capture_tier,
        trust_root=trust_root,
        required_commands=required_commands,
        exclusions=exclusions,
        approvals_required=approvals_required,
        gated_permissions=gated_permissions,
        max_capture_bytes=max_capture_bytes,
        retention_export=retention_export,
    )

# ---------------------------------------------------------------------------
# The runtime wiring (issue #110): load at the run boundary, enforce, bind.
# ---------------------------------------------------------------------------


#: Where the policy lives inside the governed tree — ``<workspace>/.paa/
#: policy.toml`` (ADR-0057). A relative path with no traversal in it, so
#: the discovery door can never walk out of the workspace it governs.
REPO_POLICY_RELATIVE_PATH: Final[str] = ".paa/policy.toml"

#: The runtime's own evidence tier, mirrored from
#: ``paa.observe.bundle.EVIDENCE_TIER`` rather than imported: the ledger
#: keeps its import surface lean the same way the verifier mirrors the
#: observe schema tag, and the two strings are pinned equal by
#: ``tests/ledger/test_repo_policy.py`` so they cannot drift quietly.
RUNTIME_EVIDENCE_TIER: Final[str] = "T1"


class RepoPolicyViolation(PaaError):
    """The run (not the file) is refused: it violates a loaded policy.

    The file is valid — :func:`load_repo_policy` accepted it — but the
    run the operator asked for (this harness identity, this recorder
    mode, on this runtime) is not one the policy allows. Every reason is
    named, in the one-pass-collects-all pattern the file's own refusals
    hold; ``reasons`` ride the structured details so the refusal is
    ledger-writable via ``to_payload()`` like every other :class:`PaaError`.
    """

    def __init__(self, reasons: Sequence[str], *, source: Path) -> None:
        joined = "; ".join(reasons)
        super().__init__(
            f"the repository policy refuses this run: {joined}",
            reasons=list(reasons),
            source=str(source),
            kind="run_violation",
        )
        self.reasons: tuple[str, ...] = tuple(reasons)
        self.source = source


def default_repo_policy_path(workspace: Path | str) -> Path:
    """The conventional policy location inside ``workspace``.

    The path is resolved absolute so the loaded policy's ``source`` — and
    therefore its digest, a content-*and-origin* identity — is stable per
    machine regardless of how the caller spelled the workspace.
    """
    return Path(workspace).resolve() / REPO_POLICY_RELATIVE_PATH


#: How far above the workspace the discovery walk-up may climb. A policy
#: lives at a *repository* root, and the workspace an operator points a run
#: at may be a subdirectory of that repository — so discovery walks UP. The
#: bound is the honest half of "bounded": a ``.paa/`` one or two levels up
#: is the same repository's declaration; five levels up is somebody else's
#: tree, and enforcing it would be exactly the authority-grab the ceiling
#: exists to prevent. Five is generous for nested checkouts.
DISCOVERY_WALKUP_LIMIT: Final[int] = 5


def discover_repo_policy(workspace: Path | str) -> RepoPolicy | None:
    """Load the governing ``.paa/policy.toml``; ``None`` when absent.

    The implicit-discovery door: the file is looked for at the workspace
    itself and then walking UP through its ancestors, at most
    :data:`DISCOVERY_WALKUP_LIMIT` levels (a policy declares what a
    *repository* allows; the workspace may sit inside that repository).
    A workspace that declares no policy anywhere in the bounded walk runs
    unencumbered (a named absence, not an error — the operator asked for
    no file explicitly), while a file that exists but is broken or demands
    an unsupported capability is *refused* — a governed tree with a broken
    declaration never silently degrades to ungoverned, and the nearest
    declaration is the governing one: the walk never skips past a broken
    file to a farther ancestor's valid one.
    """
    current = Path(workspace).resolve()
    for _ in range(DISCOVERY_WALKUP_LIMIT):
        path = current / REPO_POLICY_RELATIVE_PATH
        try:
            return load_repo_policy(path)
        except RepoPolicyMissing:
            if current.parent == current:
                break
            current = current.parent
    return None


def select_repo_policy(path: Path | str) -> RepoPolicy:
    """Load the explicitly selected policy file; absence is a refusal.

    The explicit door: the operator named the file, so a missing file is
    :class:`RepoPolicyMissing` (fail closed, named) and every other defect
    is :class:`RepoPolicyRefusal` — exactly :func:`load_repo_policy`.
    """
    return load_repo_policy(path)


def harness_identity(command: Sequence[str]) -> str:
    """The harness identity a run's argv carries: ``argv[0]``'s basename.

    The policy's ``[[harness]] identity`` names a harness, never a path
    (the loader refuses path-shaped identities), while a recorded run is
    launched by argv — often an absolute path. The basename is the
    identity the two vocabularies share: ``paa record run -- claude`` and
    ``paa record run -- /usr/local/bin/claude`` are both ``claude``.
    """
    return Path(command[0]).name if command else ""


def repo_policy_binding(policy: RepoPolicy) -> dict[str, Any]:
    """The binding block a run record and attested bundle carry.

    ``source`` names where the declaration lived (the digest covers it —
    a content-and-origin identity, so byte-identical content at two paths
    is *two* policies), and ``digest`` is the canonical
    :func:`repo_policy_digest`. A reviewer holding the trusted file
    recomputes the same block and compares.
    """
    return {"source": str(policy.source), "digest": repo_policy_digest(policy)}


def exclusion_matcher(
    exclusions: Sequence[str],
) -> Callable[[str], bool]:
    """The path predicate the policy's exclusions declare.

    Two shapes, both anchored to the workspace-relative POSIX path the
    manifests carry: a trailing-``/`` pattern names a directory prefix
    (``dist/`` matches ``dist`` and everything under it), anything else is
    a :func:`fnmatch.fnmatchcase` glob over the whole path (``*.pem``
    matches at any depth — the exclusion list bounds what evidence
    capture may *ignore*, and a glob is not depth-limited). The loader has
    already refused traversal-shaped entries, so the matcher can never be
    handed a pattern that walks out of the tree.
    """
    patterns = tuple(exclusions)

    def _excluded(posix_path: str) -> bool:
        for pattern in patterns:
            if pattern.endswith("/"):
                if posix_path == pattern[:-1] or posix_path.startswith(pattern):
                    return True
            elif fnmatch.fnmatchcase(posix_path, pattern):
                return True
        return False

    return _excluded


def required_command_argv(policy: RepoPolicy, command: str) -> tuple[str, ...]:
    """One required command's argv, split the way a shell would.

    The required checks run as argv under containment — never through a
    shell — so a declaration with shell grammar PAA cannot represent
    (unbalanced quotes) or that splits to nothing is a *malformed
    declaration* and is refused by name, exactly like every other defect
    in the file.
    """
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        raise RepoPolicyRefusal(
            [f"[tests] required command {command!r} is not splittable into an argv ({exc})"],
            source=policy.source,
        ) from exc
    if not argv or any(not part for part in argv):
        raise RepoPolicyRefusal(
            [f"[tests] required command {command!r} splits to an empty or blank argv"],
            source=policy.source,
        )
    return tuple(argv)


def enforce_run_boundary(
    policy: RepoPolicy,
    *,
    identity: str,
    recorder_mode: str,
    evidence_tier: str = RUNTIME_EVIDENCE_TIER,
) -> HarnessRule:
    """Apply the policy's run-boundary constraints; refuse violations.

    The door every run enters through — ``paa record run`` and the
    mediated harness adapters — *after* :func:`load_repo_policy` accepted
    the file and *before* the harness spawns. Three groups are enforced
    here, each refusal named in one collected pass:

    * **harness identity** — the run's identity must be one the
      ``[[harness]]`` allow-list declares (an undeclared harness is
      exactly the "run the policy does not allow" case);
    * **harness mode** — when the matching rule pins a mode, the run's
      resolved recorder mode must be it (the file tightens, never
      loosens; a mode the profile layer never grants is refused here
      again, the same ceiling the loader holds);
    * **capture tier** — the tier the runtime actually produces must be
      the tier the policy demands: demanding a stronger one asks the
      runtime for evidence it cannot make, a weaker one accepts evidence
      the verifier refuses. This check compares the *runtime's* tier
      fact, not the loader's vocabulary, so it holds even for a policy
      object that reached this door without the loader's gate.

    The required commands are validated for executability shape
    (:func:`required_command_argv`) so a malformed declaration refuses the
    run up front rather than failing half-way through it. Returns the
    matching :class:`HarnessRule` (the identity the run was allowed as).
    """
    reasons: list[str] = []
    if evidence_tier != policy.capture_tier:
        reasons.append(
            f"[capture] the policy requires evidence tier {policy.capture_tier!r}, but "
            f"this runtime produces {evidence_tier!r} — the file cannot demand a "
            "capture capability the runtime does not possess"
        )
    if recorder_mode == "bypass":
        # [approvals] required=true — the only value a loadable policy can
        # carry, so every governed run demands its human gates. ``bypass``
        # is the one mode that waives them, and a waiver is exactly the
        # authority this file cannot grant — nor can the operator's
        # ``--mode bypass`` reach it *through* the file (the authority
        # ceiling runs both ways).
        reasons.append(
            "[approvals] required=true — a policy-governed run cannot waive its "
            "human approval gates with --mode bypass"
        )
    rule = next(
        (r for r in policy.harness if r.identity == identity),
        None,
    )
    if rule is None:
        declared = ", ".join(sorted(r.identity for r in policy.harness)) or "(none)"
        reasons.append(
            f"[harness] the run's harness identity {identity!r} is not declared in the "
            f"policy's allow-list ({declared}) — the run refuses rather than run "
            "un-governed"
        )
    else:
        if rule.mode is not None and rule.mode not in SUPPORTED_HARNESS_MODES:
            reasons.append(
                f"[harness] mode {rule.mode!r} is not one the profile layer grants "
                f"({sorted(SUPPORTED_HARNESS_MODES)}) — the file cannot grant "
                "authority above the profile layer's ceiling"
            )
        elif rule.mode is not None and rule.mode != recorder_mode:
            reasons.append(
                f"[harness] the policy pins mode {rule.mode!r} for {identity!r}, but "
                f"this run resolves to {recorder_mode!r} — pass the policy's mode "
                "(or its profile) or a different harness"
            )
    for command_text in policy.required_commands:
        try:
            required_command_argv(policy, command_text)
        except RepoPolicyRefusal as exc:
            reasons.extend(exc.reasons)
    if reasons:
        raise RepoPolicyViolation(reasons, source=policy.source)
    return rule if rule is not None else HarnessRule(identity=identity, versions=(), mode=None)

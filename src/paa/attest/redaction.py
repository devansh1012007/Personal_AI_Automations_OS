"""Explicit pre-signing redaction for attested bundles (issue #111).

The bundle's first line of defence against secrets is refusal
(:func:`paa.attest.bundle._refuse_secrets`): the artifact is portable and
publishable, so a leaked token has a long half-life. But refusal is
all-or-nothing — the operator must edit the source workspace or abandon
the bundle. The product spec's privacy requirements (NEW_PRODUCT_SPEC.md
§8.4) call for the middle path this module provides: *deterministic,
operator-controlled redaction applied to the copies going into the bundle,
before blob creation, hashing and signing, with the omissions disclosed in
the artifact itself.*

Three rules the design holds by construction:

* **Explicit, versioned rules only.** A redaction never happens without an
  operator-supplied rule document (``paa-redaction-rules/1``) naming the
  target field and the pattern. Without a rule that actually covers the
  secret, the build still refuses — fail-closed is the default, not an
  opt-in.
* **The source is never rewritten.** Redaction transforms only the bytes
  on their way into the bundle: the workspace, the observe-bundle files
  and the evidence files on disk keep their original content, hashes and
  history. The artifact records what was omitted instead of silently
  pretending the material was never there.
* **Omissions are accounted for.** Every replacement is recorded in a
  signed redaction summary — rule id, target field, where, match count —
  and the absence of the redacted material is presented as *omitted by
  rule*, never as proof that no activity occurred.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from paa.core.errors import PaaError

__all__ = [
    "DEFAULT_REPLACEMENT",
    "REDACTION_SCHEMA",
    "REDACTION_V",
    "TARGETS",
    "RedactionRule",
    "RedactionRules",
    "Redactor",
]

#: The rule document's identity. Rules are versioned artefacts: the schema
#: tag rides the signed summary so a reviewer knows which rule format the
#: producer applied, and a future incompatible change takes ``/2``.
REDACTION_SCHEMA = "paa-redaction-rules/1"

#: The summary's version inside the signed manifest. Independent of the
#: rule-document tag so the manifest's summary block can evolve on its own.
REDACTION_V = 1

#: The closed vocabulary of redaction targets — the only fields redaction
#: may touch. Closed on purpose: a rule that could name *any* field would
#: make "redacted" indistinguishable from "quietly dropped", and a reader
#: that cannot interpret a target cannot interpret the omission either.
TARGETS: tuple[str, ...] = (
    "transcript",  # observe-bundle transcript stdout/stderr text
    "diff",  # the working-tree diff text in the diff section
    "git_status",  # the porcelain status text in the diff section
    "evidence_file",  # bytes of an extra evidence file (flight records …)
    "argv",  # command argv: asserted/observed rows, observe-bundle commands
)

#: What a match is replaced with when the rule names nothing.
DEFAULT_REPLACEMENT = "[REDACTED]"

#: High-confidence secret shapes only, moved here from the builder so the
#: rule-validation door can share them. The bundle is a portable, publishable
#: artifact: a token in its diff, argv or transcript is a leak with a long
#: half-life. We name the *kind* in the refusal and never echo the value —
#: an error message is itself a place secrets get copied into tickets.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("OpenAI-style API key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "secret assignment",
        re.compile(
            r"(?im)^[+\-\s]*(?:export\s+)?[A-Z0-9_]*"
            r"(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL)\s*=\s*\S+"
        ),
    ),
)


def _secret_findings(text: str) -> tuple[str, ...]:
    """The kinds of secret-looking material in one piece of text."""
    return tuple(
        dict.fromkeys(
            name for name, pattern in _SECRET_PATTERNS if pattern.search(text)
        )
    )


# ---------------------------------------------------------------------------
# The rule document
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RedactionRule:
    """One rule: where to look, what to replace, what to say about it.

    The compiled pattern is never recorded in the artifact — a pattern can
    be written against a literal secret value, so echoing it into the
    signed summary would be the very leak the rule exists to prevent. The
    rule *id* is the disclosure key: it is what the omission entries cite
    and what a reviewer matches against the operator's rule document.
    """

    id: str
    target: str
    pattern: re.Pattern[str]
    replacement: str
    reason: str


@dataclass(frozen=True, slots=True)
class RedactionRules:
    """The validated rule document, ready to hand the builder."""

    rules: tuple[RedactionRule, ...]

    def for_target(self, target: str) -> tuple[RedactionRule, ...]:
        """The rules that apply to one target, in document order — the
        order replacements are applied in, so the outcome is
        deterministic for the same rule document and the same input."""
        return tuple(rule for rule in self.rules if rule.target == target)


def rules_from_json(document: Any) -> RedactionRules:
    """Parse and validate one rule document, refusing every bad shape.

    The refusals are named and never echo the offending text: a rule whose
    *id* or *reason* already looks like a secret is refused here, because
    both ride the signed summary — the operator's own disclosure would
    become the leak. The pattern text is checked only for compilability
    (it is applied, never echoed).
    """
    if not isinstance(document, Mapping):
        raise PaaError(
            f"a redaction rule document must be a JSON object carrying "
            f"schema {REDACTION_SCHEMA!r}, not {type(document).__name__}"
        )
    if document.get("schema") != REDACTION_SCHEMA:
        raise PaaError(
            f"the redaction rule document's schema must be "
            f"{REDACTION_SCHEMA!r} (got {document.get('schema')!r}); a "
            "redaction rule set is versioned so a reader can interpret it"
        )
    raw_rules = document.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise PaaError(
            "the redaction rule document carries no rules — an empty rule "
            "set redacts nothing and has no business signing into a bundle"
        )
    seen_ids: set[str] = set()
    parsed: list[RedactionRule] = []
    for raw in raw_rules:
        if not isinstance(raw, Mapping):
            raise PaaError(
                "every redaction rule must be a JSON object "
                f"(got {type(raw).__name__})"
            )
        rule_id = raw.get("id")
        if not isinstance(rule_id, str) or not rule_id.strip():
            raise PaaError(
                "every redaction rule needs a non-empty 'id' — the signed "
                "omission entries cite it, so an anonymous rule cannot be "
                "disclosed"
            )
        if rule_id in seen_ids:
            raise PaaError(
                f"redaction rule id {rule_id!r} appears twice; ids must be "
                "unique so an omission entry names exactly one rule"
            )
        seen_ids.add(rule_id)
        target = raw.get("target")
        if target not in TARGETS:
            raise PaaError(
                f"redaction rule {rule_id!r} targets {target!r}, which is "
                f"not one of {list(TARGETS)}; the vocabulary is closed so "
                "a reader can interpret every omission"
            )
        pattern_text = raw.get("pattern")
        if not isinstance(pattern_text, str) or not pattern_text.strip():
            raise PaaError(
                f"redaction rule {rule_id!r} needs a non-empty 'pattern' "
                "regex — a rule that matches nothing is not a rule"
            )
        try:
            pattern = re.compile(pattern_text)
        except re.error as exc:
            raise PaaError(
                f"redaction rule {rule_id!r} has a pattern that does not "
                f"compile ({exc}); redaction must be deterministic, and a "
                "half-written regex is not"
            ) from exc
        replacement = raw.get("replacement", DEFAULT_REPLACEMENT)
        if not isinstance(replacement, str) or not replacement:
            raise PaaError(
                f"redaction rule {rule_id!r} needs a non-empty "
                "'replacement' (default '[REDACTED]'); an empty replacement "
                "would make the omission invisible in the redacted text"
            )
        reason = raw.get("reason", "")
        if not isinstance(reason, str):
            raise PaaError(
                f"redaction rule {rule_id!r} carries a non-string 'reason'"
            )
        # The id and the reason ride the signed summary; the replacement is
        # substituted into bundle bytes. None of them may *be* a secret —
        # the disclosure itself must not become the leak.
        findings = _secret_findings(f"{rule_id}\n{reason}\n{replacement}")
        if findings:
            raise PaaError(
                f"redaction rule {rule_id!r} carries secret-looking "
                f"material ({', '.join(findings)}) in its id, reason or "
                "replacement; the signed summary never repeats a secret's "
                "value — rename the rule and scrub the reason"
            )
        parsed.append(
            RedactionRule(
                id=rule_id,
                target=target,
                pattern=pattern,
                replacement=replacement,
                reason=reason,
            )
        )
    return RedactionRules(rules=tuple(parsed))


def rules_from_file(path: Path) -> RedactionRules:
    """Read one rule document from disk (the CLI's ``--redact`` door)."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise PaaError(
            f"the redaction rule file {path} could not be read "
            f"({type(exc).__name__})"
        ) from exc
    except json.JSONDecodeError as exc:
        raise PaaError(
            f"the redaction rule file {path} is not valid JSON ({exc})"
        ) from exc
    return rules_from_json(document)


# ---------------------------------------------------------------------------
# The redactor — applies rules and keeps the omission ledger
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Omission:
    """One recorded omission: which rule fired, where, how many times."""

    rule: str
    target: str
    where: str
    matches: int

    def to_json(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "target": self.target,
            "where": self.where,
            "matches": self.matches,
        }


@dataclass(slots=True)
class Redactor:
    """Applies a validated rule set to the copies going into the bundle.

    One instance lives for one ``build_bundle`` call and accumulates the
    omission ledger; :meth:`signed_block` renders the ledger into the
    summary that rides the manifest. The redactor never touches a file:
    every method takes text (or bytes) and returns text (or bytes), so
    the source workspace and the source evidence files are never
    rewritten.
    """

    rules: RedactionRules
    omissions: list[_Omission] = field(default_factory=list)

    def applies_to(self, target: str) -> bool:
        """Whether any rule names this target — callers use it to skip
        work (and to keep the no-rule path byte-identical to today's)."""
        return bool(self.rules.for_target(target))

    def redact_text(self, target: str, where: str, text: str) -> str:
        """Redact one piece of text under the rules for ``target``.

        Rules apply in document order, each substitution counted; a rule
        that matches nothing records nothing. Deterministic: same rule
        document, same input text, same output and same ledger.
        """
        for rule in self.rules.for_target(target):
            new_text, matches = rule.pattern.subn(rule.replacement, text)
            if matches:
                self.omissions.append(
                    _Omission(rule=rule.id, target=target, where=where, matches=matches)
                )
                text = new_text
        return text

    def redact_argv(self, where: str, argv: Sequence[str]) -> list[str]:
        """Redact each argv element under the ``argv`` rules.

        The ``where`` names the row; the omission entries name the
        element index too, so the accounting is precise enough to say
        *which argument* was omitted, not just that "a command was".
        """
        redacted: list[str] = []
        for index, part in enumerate(argv):
            redacted.append(
                self.redact_text("argv", f"{where}[{index}]", str(part))
            )
        return redacted

    def redact_file_bytes(self, where: str, raw: bytes) -> bytes:
        """Redact one evidence file's bytes under the ``evidence_file``
        rules.

        A file that decodes strictly as UTF-8 is redacted and re-encoded —
        the round trip is byte-faithful. A file that does not decode
        strictly cannot be re-encoded honestly (a ``errors="replace"``
        round trip would mangle the blob into something it never was), so
        a rule that *matches* such a file refuses the build by name
        instead of mangling; a rule that matches nothing leaves the bytes
        untouched.
        """
        rules = self.rules.for_target("evidence_file")
        if not rules:
            return raw
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            replaced = raw.decode("utf-8", errors="replace")
            if any(rule.pattern.search(replaced) for rule in rules):
                raise PaaError(
                    f"an evidence_file redaction rule matches {where}, "
                    "which is not UTF-8 text: redacting it would rewrite "
                    "the bytes into something they never were — remove the "
                    "secret from the file or drop the evidence"
                ) from None
            return raw
        return self.redact_text("evidence_file", where, text).encode("utf-8")

    def signed_block(self) -> dict[str, Any]:
        """The summary that rides the signed manifest.

        The rule *patterns* are deliberately absent: a pattern can be
        written against a literal secret, so echoing it would put the
        secret inside the signature. The ids, targets and reasons are the
        disclosure; the omission entries are the accounting.
        """
        return {
            "v": REDACTION_V,
            "schema": REDACTION_SCHEMA,
            "rules": [
                {"id": rule.id, "target": rule.target, "reason": rule.reason}
                for rule in self.rules.rules
            ],
            "omissions": [entry.to_json() for entry in self.omissions],
        }

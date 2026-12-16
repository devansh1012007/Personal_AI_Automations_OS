"""The effect record: kind, scope, owner, and compensation declared as data.

README's effect-ownership graph asks "which scope created each resource or
side effect, and how can it be disposed or reconciled?" (the Temporal
composability section). This module is the answer's data shape — the
smallest honest slice of the object model the VISION appendix proposes
(``docs/VISION.md`` §"Represent each effect as a managed lifecycle
record"): ownership, operation identity, and recovery information are
explicit; nothing here is executable.

Three rules make the record honest rather than aspirational:

1. **The compensation path is data, never code.** A callable smuggles a
   judgment ("how to undo this") into the ledger's read path; data can be
   inspected, replayed, and refused. ``file_write``/``file_edit`` carry
   ``{"action": "remove" | "restore", "path", "prior_sha256",
   "prior_bytes_ref"}`` — remove for a creation (no prior content to put
   back), restore for a modification (the prior bytes live in the
   content-addressed blob store, attested by ``prior_sha256``).
   ``file_delete`` carries ``recreate``: the deleted file's bytes *and*
   its permission mode (``st_mode & 0o7777`` — never the raw ``st_mode``,
   whose OS-dependent high bits would make the record non-portable) are
   put back. ``workspace_drift`` carries ``restore_snapshot``: a coarse
   whole-tree reset to a recorded manifest, executed only under an
   explicit coarse authorization (no per-file path — a snapshot restore
   touches everything, so a path here would be a claim it cannot keep).
   ``irreversible`` carries none: an email that was sent cannot be unsent,
   and a record that pretended otherwise would be the dangerous kind of
   wrong.
2. **The effect id is deterministic from the owner's identity.** A
   pipeline owner's id is ``sha256(canonical "lineage|seq")`` — the same
   call always mints the same id, so a compensation row that references it
   names exactly one effect without a join table. A coder owner's id is
   ``sha256("<lineage>|<session_id>:<call_id>")``
   (:func:`effect_id_for_tool_call`): the facade path journals
   ``PIPELINE_CALL_*`` and ``TOOL_CALL_*`` rows onto *one* correlation with
   two independent seq counters, so a seq-derived id would collide across
   them — the ADR-0008 discriminator the owner row actually carries is the
   unique material, and the two id families stay provably disjoint. The
   owner reference is ``(lineage, seq, event_type[, discriminator])`` and
   resolves to exactly one row through the writing journal's ADR-0008
   discriminator (``call:<seq>:COMPLETED`` for the pipeline journal,
   ``session:call_id:COMPLETED`` for the coder's).
3. **Payload discipline is the journal's, restated.** The serialized form
   carries ``v`` (``2`` since the TOOL_CALL producer arrived; ``1`` rows
   are read forever — ADR-0046: writers write the current version, readers
   branch on ``v``), closed-vocabulary kinds and actions, a
   workspace-relative path bounded in length, and digests — never file
   content, never free text, never an absolute path. Reading is total: a
   malformed ``effect`` field reads as *no effect* (the row stays in the
   ledger, the hash chain still attests it), matching the house rule that
   a fold must survive any input.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from enum import Enum
from typing import Any

__all__ = [
    "CompensationAction",
    "CompensationSpec",
    "EffectKind",
    "EffectSpec",
    "OwnerRef",
    "effect_id_for",
    "effect_id_for_tool_call",
]

#: Schema version of the serialized ``effect`` field (ADR-0046's v-field
#: rule: writers always write the current version, readers branch on it).
#: v2 arrives with the TOOL_CALL producer (the v1 forecast recorded here
#: was "widening the set is a v2 change that arrives with its own producer");
#: v1 rows are read forever via :data:`_SUPPORTED_EFFECT_VERSIONS`.
EFFECT_PAYLOAD_VERSION = 2

#: Every payload version this reader accepts. v1 is kept forever (ADR-0046
#: rule 2: an old row must replay identically on a new binary); anything
#: else — including ``True`` and ``1.0``, which compare equal to 1 but
#: declare no version — reads as no effect.
_SUPPORTED_EFFECT_VERSIONS = (1, EFFECT_PAYLOAD_VERSION)

#: The effect-owning event vocabulary. The owner reference names its event
#: type explicitly so a reader can resolve the row without guessing which
#: journal wrote it: ``PIPELINE_CALL_COMPLETED`` for the pipeline door
#: (ADR-0054), ``TOOL_CALL_COMPLETED`` for the coder's producer rows and
#: ``TOOL_CALL_FAILED`` for the recovery sweep's effect-carrying closes.
#: PROPOSED and DENIED are deliberately absent — a not-yet-executed call's
#: effect must never read as compensable (the window-1 phantom rule).
OWNER_EVENT_TYPES = frozenset(
    {"PIPELINE_CALL_COMPLETED", "TOOL_CALL_COMPLETED", "TOOL_CALL_FAILED"}
)

#: The ADR-0008 discriminator suffix each owner event type's row carries.
#: Only the TOOL_CALL owners carry a discriminator (``session:call_id:kind``);
#: a pipeline owner resolves through ``call:<seq>:COMPLETED`` without one.
_OWNER_DISCRIMINATOR_KINDS = {
    "TOOL_CALL_COMPLETED": "COMPLETED",
    "TOOL_CALL_FAILED": "FAILED",
}

#: Longest workspace-relative path an effect record may carry. A bound
#: keeps a pathological (or hostile) path from bloating the payload past
#: the blob threshold, where the effect would hide inside a blob every
#: reader without a store would have to skip.
_MAX_PATH_CHARS = 1024


class EffectKind(str, Enum):
    """What kind of side effect a journalled call produced.

    ``file_write`` and ``file_edit`` are the v1 compensable kinds: a
    workspace file was created/replaced or edited in place, and the
    compensation restores prior bytes or removes the creation. Both map to
    the same compensation vocabulary — the distinction is recorded because
    the *ownership graph* should say what happened, not merely what can be
    undone. ``file_delete`` (v2): a workspace file was removed — the
    compensation puts the deleted bytes *and* permission mode back.
    ``workspace_drift`` (v2): a shell call mutated the tree in ways no
    per-file record can express; the compensation is a coarse whole-tree
    restore to the pre-call manifest, executed only under an explicit
    coarse authorization. ``irreversible`` is the honest marker for
    everything else: an external action with no declared compensation,
    reported and never "fixed".
    """

    FILE_WRITE = "file_write"
    FILE_EDIT = "file_edit"
    FILE_DELETE = "file_delete"
    WORKSPACE_DRIFT = "workspace_drift"
    IRREVERSIBLE = "irreversible"


class CompensationAction(str, Enum):
    """The one-word verb of a compensation, as data.

    ``remove`` — the effect created the file; compensating removes it.
    ``restore`` — the effect modified an existing file; compensating puts
    the prior bytes back (fetched from the blob address, verified against
    the recorded digest). ``recreate`` — the effect deleted a file;
    compensating recreates it byte- and mode-identically (the mode is the
    ``st_mode & 0o7777`` the capture recorded). ``restore_snapshot`` — the
    effect mutated the tree coarsely; compensating resets the whole tree
    to the recorded manifest (verified, extraneous files removed).
    """

    REMOVE = "remove"
    RESTORE = "restore"
    RECREATE = "recreate"
    RESTORE_SNAPSHOT = "restore_snapshot"


_COMPENSABLE_KINDS = frozenset(
    {
        EffectKind.FILE_WRITE,
        EffectKind.FILE_EDIT,
        EffectKind.FILE_DELETE,
        EffectKind.WORKSPACE_DRIFT,
    }
)


def effect_id_for(lineage: str | uuid.UUID, seq: int) -> str:
    """The deterministic effect id for one journalled call.

    ``sha256("<lineage>|<seq>")`` over the canonical hyphenated spelling of
    the lineage uuid, so a caller holding either spelling mints the same
    id. Two calls on one lineage cannot share a seq (the journal refuses a
    re-proposed seq), and two lineages cannot share a uuid, which is what
    makes the id stable *and* unique without a counter or a mint table.
    """
    canonical = str(lineage) if isinstance(lineage, uuid.UUID) else str(uuid.UUID(lineage))
    if seq < 1:
        raise ValueError(f"effect owner seq must be >= 1, got {seq}")
    material = f"{canonical}|{seq}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def effect_id_for_tool_call(
    lineage: str | uuid.UUID, session_id: str, call_id: str
) -> str:
    """The deterministic effect id for one journalled coder tool call.

    ``sha256("<lineage>|<session_id>:<call_id>")`` over the canonical
    hyphenated lineage uuid. The material is the call's ADR-0008 identity
    (the same ``session:call`` pair the owner row's discriminator carries,
    minus the ``:KIND`` suffix), because the coder has no journal seq —
    and, load-bearing, because the facade path journals
    ``PIPELINE_CALL_*`` and ``TOOL_CALL_*`` rows onto one correlation with
    independent seq counters, where a seq-derived id would collide across
    the two journals. The colon-free requirement mirrors the writing
    journal's own id validation (a colon would make the identity
    ambiguous); the two id families (pipeline and tool-call) are disjoint
    for every input both accept.
    """
    canonical = str(lineage) if isinstance(lineage, uuid.UUID) else str(uuid.UUID(lineage))
    if not session_id or not call_id:
        raise ValueError("effect owner session_id and call_id must be non-empty")
    if ":" in session_id or ":" in call_id:
        raise ValueError(
            "effect owner ids must not carry ':' — it would make the "
            "session:call identity ambiguous"
        )
    material = f"{canonical}|{session_id}:{call_id}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _validate_relative_path(path: str) -> None:
    """Reject paths that are not bounded workspace-relative posix paths.

    The executor jails every compensation path against the workspace root
    anyway (:func:`paa.sandbox.base.assert_inside_workspace`) — this is
    the data-level pre-validation, so a record that could never be
    compensated honestly is refused at construction rather than
    discovered at rollback time. A path that escapes (absolute, ``..``,
    backslash, NUL) or is unbounded is not a compensation path; it is a
    claim this record cannot keep.
    """
    if not path:
        raise ValueError("compensation path must not be empty")
    if len(path) > _MAX_PATH_CHARS:
        raise ValueError(
            f"compensation path exceeds {_MAX_PATH_CHARS} chars, got {len(path)}"
        )
    if path.startswith("/") or path.startswith("\\"):
        raise ValueError(f"compensation path must be workspace-relative, got {path!r}")
    if "\\" in path:
        raise ValueError(f"compensation path must be posix, got {path!r}")
    if re.match(r"^[A-Za-z]:", path):
        # A Windows drive-letter path is absolute on the module's Windows 11
        # target even though it looks relative on posix: reject it here, at
        # the data level, rather than as a confusing jail error at rollback
        # time.
        raise ValueError(
            f"compensation path must not carry a drive-letter prefix, got {path!r}"
        )
    if "\x00" in path:
        raise ValueError("compensation path contains a NUL byte")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(
            f"compensation path must be normalized (no '', '.' or '..' segments), "
            f"got {path!r}"
        )


def _is_sha256_hex(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


def _validate_prior_mode(mode: Any) -> None:
    """A permission mode is the ``st_mode & 0o7777`` int the capture saw.

    ``True`` and ``1.0`` compare equal to 1 but are not modes: the same
    type-strictness the journal's ``_safe_int`` applies. The bound excludes
    setuid-adjacent high bits by construction — the payload stores what
    ``S_IMODE`` returns, never the raw ``st_mode``.
    """
    if isinstance(mode, bool) or not isinstance(mode, int) or not 0 <= mode <= 0o7777:
        raise ValueError(
            f"compensation prior_mode must be an int in [0, 0o7777], got {mode!r}"
        )


@dataclass(frozen=True, slots=True)
class CompensationSpec:
    """How to compensate one file effect, as data (never a callable).

    ``path`` is workspace-relative and normalized (``None`` only for a
    ``restore_snapshot`` — a whole-tree reset makes no per-file claim); the
    rollback resolves it against the workspace root the operator names and
    jails it there. ``prior_sha256`` attests the prior content and
    ``prior_bytes_ref`` is its address in the content-addressed blob store
    — the digest proves what the bytes are, the address says where to fetch
    them; the executor verifies the fetched bytes against the digest before
    writing. ``prior_mode`` (``recreate`` only) is the permission mode the
    capture saw, stored as ``st_mode & 0o7777``. ``manifest_ref`` /
    ``manifest_hash`` (``restore_snapshot`` only) address the pre-call
    manifest blob and pin its digest — never an absolute path.

    The construction invariant table (every action's exact field
    signature; anything else is refused at construction rather than
    discovered at rollback time). Columns: path, prior_sha256,
    prior_bytes_ref, prior_mode, manifest_ref, manifest_hash:

    * ``remove`` — path **required**; every other field ``None`` (removing
      compensates a creation: there is no prior content to record).
    * ``restore`` — path, prior_sha256, prior_bytes_ref **required**;
      prior_mode and the manifest pair ``None``.
    * ``recreate`` — path, prior_sha256, prior_bytes_ref, prior_mode
      **required** (the deleted file goes back byte- AND mode-identically);
      the manifest pair ``None``.
    * ``restore_snapshot`` — path, prior_sha256, prior_bytes_ref,
      prior_mode all ``None`` (no per-file claim); manifest_ref and
      manifest_hash **required**.
    """

    action: CompensationAction
    path: str | None = None
    prior_sha256: str | None = None
    prior_bytes_ref: str | None = None
    prior_mode: int | None = None
    manifest_ref: str | None = None
    manifest_hash: str | None = None

    def __post_init__(self) -> None:
        if self.path is None:
            if self.action is not CompensationAction.RESTORE_SNAPSHOT:
                raise ValueError(f"{self.action.value} compensation requires a path")
        else:
            _validate_relative_path(self.path)
        self._reject_field_extras()
        if self.action is CompensationAction.REMOVE:
            if self.prior_sha256 is not None or self.prior_bytes_ref is not None:
                # Removing compensates a *creation*: there was no prior file,
                # so there is nothing to restore and recording a digest would
                # be a claim about content that never existed.
                raise ValueError("remove compensation records no prior content")
        elif self.action is CompensationAction.RESTORE:
            # Restoring requires prior content: a digest to verify against
            # and an address to fetch from. Either missing means the
            # record claims a restore it cannot perform.
            if not _is_sha256_hex(self.prior_sha256):
                raise ValueError("restore compensation requires a prior_sha256 digest")
            if not _is_sha256_hex(self.prior_bytes_ref):
                raise ValueError("restore compensation requires a prior_bytes_ref address")
        elif self.action is CompensationAction.RECREATE:
            # Recreating a deleted file needs the bytes (digest + address)
            # AND the permission mode, so the recreation is byte- and
            # mode-identical to what was deleted.
            if not _is_sha256_hex(self.prior_sha256):
                raise ValueError("recreate compensation requires a prior_sha256 digest")
            if not _is_sha256_hex(self.prior_bytes_ref):
                raise ValueError("recreate compensation requires a prior_bytes_ref address")
            if self.prior_mode is None:
                raise ValueError("recreate compensation requires a prior_mode")
            _validate_prior_mode(self.prior_mode)
        else:  # RESTORE_SNAPSHOT
            if self.path is not None:
                # No per-file claim: a snapshot restore resets the whole
                # tree, so a path here would be a lie about its scope.
                raise ValueError("restore_snapshot compensation carries no per-file path")
            if self.prior_sha256 is not None or self.prior_bytes_ref is not None:
                # No per-file claim: a snapshot restore resets the whole tree,
                # so recorded prior bytes would be a lie about its scope.
                raise ValueError("restore_snapshot compensation records no prior content")
            if self.prior_mode is not None:
                raise ValueError("restore_snapshot compensation records no prior mode")
            if not _is_sha256_hex(self.manifest_ref) or not _is_sha256_hex(
                self.manifest_hash
            ):
                raise ValueError(
                    "restore_snapshot compensation requires manifest_ref and "
                    "manifest_hash digests"
                )

    def _reject_field_extras(self) -> None:
        """The per-action field table's shared exclusions.

        ``remove``/``restore`` record neither a mode nor a manifest; only
        ``restore_snapshot`` carries the manifest pair.
        """
        if (
            self.action in (CompensationAction.REMOVE, CompensationAction.RESTORE)
            and self.prior_mode is not None
        ):
            raise ValueError(
                f"{self.action.value} compensation records no prior mode"
            )
        if (
            self.action is not CompensationAction.RESTORE_SNAPSHOT
            and (self.manifest_ref is not None or self.manifest_hash is not None)
        ):
            raise ValueError(
                f"{self.action.value} compensation records no manifest reference"
            )

    def to_payload(self) -> dict[str, Any]:
        """The serialized form (ADR-0046 payload discipline: data, no prose;
        every field explicit, nulls included)."""
        return {
            "action": self.action.value,
            "path": self.path,
            "prior_sha256": self.prior_sha256,
            "prior_bytes_ref": self.prior_bytes_ref,
            "prior_mode": self.prior_mode,
            "manifest_ref": self.manifest_ref,
            "manifest_hash": self.manifest_hash,
        }

    @classmethod
    def from_payload(cls, payload: Any) -> CompensationSpec | None:
        """Rebuild a compensation from its serialized form, or ``None``.

        Total over any input — a malformed field reads as *no
        compensation* and the caller (the registry) reports the effect as
        it would an irreversible one, never crashes on it. Both the v1
        (four-field) and v2 (seven-field) shapes read: the extra v2 fields
        are absent in a v1 record and every action's construction table
        accepts their absence exactly as it accepts explicit nulls.
        """
        if not isinstance(payload, dict):
            return None
        try:
            action = CompensationAction(payload["action"])
        except (KeyError, TypeError, ValueError):
            # TypeError: an unhashable value (a JSON list/dict) crashes the
            # enum lookup on Python 3.11 rather than reading as ValueError.
            return None
        path = payload.get("path")
        prior_sha = payload.get("prior_sha256")
        prior_ref = payload.get("prior_bytes_ref")
        mode = payload.get("prior_mode")
        manifest_ref = payload.get("manifest_ref")
        manifest_hash = payload.get("manifest_hash")
        if path is not None and not isinstance(path, str):
            return None
        # The prior fields are nullable (a remove records none), but a
        # non-null value must be a digest: anything else is a record this
        # reader cannot honour. The mode must be a plain int when present;
        # the manifest fields must be digests when present.
        for prior in (prior_sha, prior_ref):
            if prior is not None and not _is_sha256_hex(prior):
                return None
        if manifest_ref is not None and not _is_sha256_hex(manifest_ref):
            return None
        if manifest_hash is not None and not _is_sha256_hex(manifest_hash):
            return None
        if mode is not None and (
            isinstance(mode, bool) or not isinstance(mode, int)
        ):
            return None
        try:
            return cls(action, path, prior_sha, prior_ref, mode, manifest_ref, manifest_hash)
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class OwnerRef:
    """The journalled call that created the effect.

    ``(lineage, seq, event_type)`` resolves to exactly one ledger row
    through the writing journal's ADR-0008 discriminator —
    ``call:<seq>:COMPLETED`` for the pipeline journal, and for the coder's
    TOOL_CALL rows the optional ``discriminator`` field names it directly
    (``session:call_id:COMPLETED``). The discriminator is the uniqueness
    material the effect id derives from (see :func:`effect_id_for_tool_call`);
    ``seq`` stays required for human display (``{lineage}/call:{seq}``) —
    ordering never relies on it (the registry sorts by the row's
    ``state_version``).
    """

    lineage: str
    seq: int
    event_type: str
    discriminator: str | None = None

    def __post_init__(self) -> None:
        if self.event_type not in OWNER_EVENT_TYPES:
            raise ValueError(
                f"unknown owner event type {self.event_type!r}; "
                f"expected one of {sorted(OWNER_EVENT_TYPES)}"
            )
        if self.seq < 1:
            raise ValueError(f"owner seq must be >= 1, got {self.seq}")
        if self.discriminator is not None:
            expected_kind = _OWNER_DISCRIMINATOR_KINDS.get(self.event_type)
            if expected_kind is None:
                # A pipeline owner resolves through call:<seq>:COMPLETED and
                # carries no discriminator; one present would claim an
                # identity the row does not have.
                raise ValueError(
                    f"owner discriminator requires a tool-call owner, got "
                    f"{self.event_type!r}"
                )
            self._validate_discriminator(expected_kind)
        # A lineage that is not a uuid cannot name a ledger row; refuse it
        # here rather than letting a typo'd scope read back empty. The
        # isinstance guard comes first: uuid.UUID() with a non-str argument
        # raises AttributeError on this tree's Python (the str.replace inside
        # the parse), and AttributeError is not in the caller's except tuple
        # — the total-reader contract dies with it.
        if not isinstance(self.lineage, str):
            raise ValueError(
                f"owner lineage must be a uuid string, got {type(self.lineage).__name__}"
            )
        try:
            uuid.UUID(self.lineage)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"owner lineage {self.lineage!r} is not a uuid") from exc

    def _validate_discriminator(self, expected_kind: str) -> None:
        """``<session_id>:<call_id>:<KIND>`` — the exact ADR-0008 shape the
        owner row carries; anything else cannot resolve to one row."""
        assert self.discriminator is not None  # caller guarantees
        identity, _, suffix = self.discriminator.rpartition(":")
        if not identity or suffix != expected_kind:
            raise ValueError(
                f"owner discriminator {self.discriminator!r} must end in "
                f"':{expected_kind}' for {self.event_type}"
            )
        parts = identity.split(":")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(
                f"owner discriminator {self.discriminator!r} must be "
                f"'<session_id>:<call_id>:{expected_kind}'"
            )

    def __str__(self) -> str:
        return f"{self.lineage}/call:{self.seq}"


@dataclass(frozen=True, slots=True)
class EffectSpec:
    """One managed effect: who owns it, what it did, how it can be undone.

    The frozen record is the unit the registry indexes and the rollback
    walks. ``scope`` is the ownership boundary (README's effect-ownership
    graph: which scope created this side effect) — in v1 the scope is the
    effect-bearing call's own lineage, and the invariant is checked at
    construction; the split between a task scope and a run-lineage owner
    becomes real when ``TOOL_CALL_*`` effects arrive and the field is
    already there to hold it.
    """

    effect_id: str
    kind: EffectKind
    scope: str
    owner: OwnerRef
    compensation: CompensationSpec | None = None

    def __post_init__(self) -> None:
        # Determinism is the invariant: an id that does not derive from the
        # owner's identity would silently break the compensation-reference
        # join and the crash-resume derivation. A pipeline owner (no
        # discriminator) derives from (lineage, seq); a tool-call owner
        # derives from the session:call identity its discriminator names —
        # the two families stay disjoint on the facade's shared lineage.
        if self.owner.discriminator is None:
            expected = effect_id_for(self.owner.lineage, self.owner.seq)
        else:
            identity = self.owner.discriminator.rpartition(":")[0]
            session_id, call_id = identity.split(":")
            expected = effect_id_for_tool_call(self.owner.lineage, session_id, call_id)
        if self.effect_id != expected:
            raise ValueError(
                f"effect_id {self.effect_id!r} is not the deterministic id for "
                f"owner {self.owner} (expected {expected!r})"
            )
        if self.owner.lineage != self.scope:
            raise ValueError(
                "v1 requires the owner lineage and the scope to coincide "
                f"(owner {self.owner.lineage}, scope {self.scope}); a split scope "
                "is a v2 change (ADR-0054)"
            )
        if self.kind is EffectKind.IRREVERSIBLE and self.compensation is not None:
            raise ValueError("an irreversible effect declares no compensation")
        if self.kind in _COMPENSABLE_KINDS and self.compensation is None:
            raise ValueError(
                f"a {self.kind.value} effect requires a compensation spec; "
                "declare EffectKind.IRREVERSIBLE if none exists"
            )

    @classmethod
    def for_call(
        cls,
        lineage: str | uuid.UUID,
        seq: int,
        kind: EffectKind,
        compensation: CompensationSpec | None = None,
    ) -> EffectSpec:
        """Mint the effect for the call about to be journalled complete.

        The one constructor call sites use: it derives the id and builds
        the owner reference, so a caller cannot mistype either half of
        the determinism invariant. The scope is the call's lineage (the
        v1 rule above).
        """
        canonical = str(lineage) if isinstance(lineage, uuid.UUID) else str(uuid.UUID(lineage))
        return cls(
            effect_id=effect_id_for(canonical, seq),
            kind=kind,
            scope=canonical,
            owner=OwnerRef(canonical, seq, "PIPELINE_CALL_COMPLETED"),
            compensation=compensation,
        )

    @classmethod
    def for_tool_call(
        cls,
        lineage: str | uuid.UUID,
        seq: int,
        kind: EffectKind,
        compensation: CompensationSpec | None,
        *,
        session_id: str,
        call_id: str,
    ) -> EffectSpec:
        """Mint the coder producer's effect for one journalled tool call.

        The tool-call twin of :meth:`for_call`: it derives the id from the
        call's ADR-0008 identity (:func:`effect_id_for_tool_call`) and the
        owner reference from the discriminator the TOOL_CALL_COMPLETED row
        will carry, so a caller cannot mistype either half of the
        determinism invariant. ``seq`` is display-only (the journal's
        per-lineage call counter); ordering never relies on it.
        """
        canonical = str(lineage) if isinstance(lineage, uuid.UUID) else str(uuid.UUID(lineage))
        return cls(
            effect_id=effect_id_for_tool_call(canonical, session_id, call_id),
            kind=kind,
            scope=canonical,
            owner=OwnerRef(
                canonical,
                seq,
                "TOOL_CALL_COMPLETED",
                discriminator=f"{session_id}:{call_id}:COMPLETED",
            ),
            compensation=compensation,
        )

    def to_payload(self) -> dict[str, Any]:
        """The serialized ``effect`` field (versioned; data, never code)."""
        return {
            "v": EFFECT_PAYLOAD_VERSION,
            "id": self.effect_id,
            "kind": self.kind.value,
            "scope": self.scope,
            "owner": {
                "lineage": self.owner.lineage,
                "seq": self.owner.seq,
                "event_type": self.owner.event_type,
                "discriminator": self.owner.discriminator,
            },
            "compensation": (
                self.compensation.to_payload() if self.compensation is not None else None
            ),
        }

    @classmethod
    def from_payload(cls, payload: Any) -> EffectSpec | None:
        """Rebuild an effect from its serialized form, or ``None``.

        Total over any input (the house fold rule): a payload that is not
        a well-formed v1 effect record reads as *no effect* — the row
        remains in the ledger and the hash chain still attests it. A
        record whose fields fail the construction invariants is equally
        ``None``: a compensation path that cannot be honoured must not
        surface as a compensable effect.
        """
        if not isinstance(payload, dict):
            return None
        # ADR-0046's v-field rule: readers branch on v. Only an actual
        # integer in the supported set branches — v1 rows read forever, v2
        # rows read here; ``True`` and ``1.0`` compare equal to 1 but declare
        # no version, so they read as no effect (the same type-strictness as
        # journal._safe_int and events._blob_descriptor).
        version = payload.get("v")
        if (
            not isinstance(version, int)
            or isinstance(version, bool)
            or version not in _SUPPORTED_EFFECT_VERSIONS
        ):
            return None
        if not isinstance(payload.get("id"), str):
            return None
        try:
            kind = EffectKind(payload["kind"])
        except (KeyError, TypeError, ValueError):
            # TypeError: an unhashable value (a JSON list/dict) crashes the
            # enum lookup on Python 3.11 rather than reading as ValueError.
            return None
        scope = payload.get("scope")
        owner_raw = payload.get("owner")
        if not isinstance(scope, str) or not isinstance(owner_raw, dict):
            return None
        discriminator = owner_raw.get("discriminator")
        if discriminator is not None and not isinstance(discriminator, str):
            return None
        try:
            owner = OwnerRef(
                lineage=owner_raw["lineage"],
                seq=owner_raw["seq"],
                event_type=owner_raw["event_type"],
                discriminator=discriminator,
            )
        except (KeyError, TypeError, ValueError):
            return None
        compensation = CompensationSpec.from_payload(payload.get("compensation"))
        if payload.get("compensation") is not None and compensation is None:
            # A compensation field that failed to parse is a broken
            # promise, not an absence — refuse the whole record rather
            # than let a restore read as "nothing to compensate".
            return None
        try:
            return cls(
                effect_id=payload["id"],
                kind=kind,
                scope=scope,
                owner=owner,
                compensation=compensation,
            )
        except ValueError:
            return None

"""The typed multimodal content contract (interop spec §9.1-§9.2).

A :class:`ContentBlock` is one block of a message's content: text today,
and — as the adapter side adopts them — image / audio / video / file blocks
carrying *approved references or bounded payloads*, never arbitrary paths
or URLs. Every non-text block resolves to explicit metadata: media type,
size, digest, provenance and an access classification. A bare ``"cat.jpg"``
or ``"https://…"`` string is refused by parse — §9.1's closing rule.

This module is the frozen contract the two Wave-6 implementers build
against: the request side (:mod:`paa.models.base` integration, legacy
string compatibility, fixtures) and the adapter side (per-adapter accepted
block declarations, conversion isolation, pre-HTTP validation). Neither
side edits this file; additive changes go through the coordinator.

Bounds (§9.2) are constants, not configuration: they are what the shared
layer enforces before provider invocation, and a caller cannot widen them.
"""

from __future__ import annotations

import hashlib
import re
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "ACCESS_CLASSES",
    "MAX_AUDIO_SECONDS",
    "MAX_BLOCKS_PER_MESSAGE",
    "MAX_ENCODED_BYTES",
    "MAX_IMAGE_PIXELS",
    "MAX_TEXT_CHARS",
    "MAX_VIDEO_FRAMES",
    "BlockType",
    "ContentAccess",
    "ContentBlock",
    "ContentProvenance",
    "MediaType",
]

# -- §9.2 bounds: enforced before credential release or network I/O ------

#: Most blocks one message may carry. A prompt is not a data dump; the
#: bound exists so a caller cannot smuggle an unbounded prompt in as
#: "content" the way an unbounded string message would be refused.
MAX_BLOCKS_PER_MESSAGE: Final[int] = 32

#: Most characters in one text block. The legacy string message has
#: no character bound of its own and §9.1 keeps that shape unchanged,
#: so this cap is the block path's own: a many-block message is
#: bounded by both its per-block budgets and its block count.
MAX_TEXT_CHARS: Final[int] = 100_000

#: Most bytes of an encoded (base64 or raw) in-message payload. Larger
#: media enters by *reference* — an approved store reference whose bytes
#: the provider side resolves through the boundary — never inline.
MAX_ENCODED_BYTES: Final[int] = 8 * 1024 * 1024

#: Most pixels in one image block (decoded dimensions, as declared).
MAX_IMAGE_PIXELS: Final[int] = 20_000_000

#: Most seconds of audio in one audio block (as declared).
MAX_AUDIO_SECONDS: Final[float] = 600.0

#: Most frames in one video block (as declared).
MAX_VIDEO_FRAMES: Final[int] = 600

#: The closed access-classification vocabulary (§9.1). ``secret`` is
#: refused outright at parse: a block that is secret does not belong in
#: a model prompt at all, and the refusal happens at the earliest layer.
ACCESS_CLASSES: Final[frozenset[str]] = frozenset(
    {"public", "internal", "sensitive"}
)

#: The closed media-type vocabulary per block type (§9.1). A media type
#: outside the set is a parse refusal, not a "try it and see".
_MEDIA_TYPES: Final[dict[str, frozenset[str]]] = {
    "image": frozenset(
        {"image/png", "image/jpeg", "image/webp", "image/gif"}
    ),
    "audio": frozenset(
        {"audio/wav", "audio/mpeg", "audio/ogg", "audio/flac", "audio/webm"}
    ),
    "video": frozenset({"video/mp4", "video/webm"}),
    "file": frozenset(
        {
            "application/pdf",
            "text/plain",
            "text/markdown",
            "text/csv",
            "application/json",
        }
    ),
}

#: The closed provenance vocabulary (§9.1 "source/provenance"). An
#: ``operator_upload`` is what a human attached through the host's own
#: door; ``tool_output`` is what a tool's captured channel produced;
#: ``model_generated`` is media a provider returned; ``web_fetch`` is
#: content retrieved through the approved fetch boundary (its reference,
#: not the raw URL, is what a block carries).
PROVENANCES: Final[frozenset[str]] = frozenset(
    {"operator_upload", "tool_output", "model_generated", "web_fetch"}
)

#: The closed block-type vocabulary.
BLOCK_TYPES: Final[frozenset[str]] = frozenset(
    {"text", "image", "audio", "video", "file"}
)

#: A reference into the approved content store: ``content://<digest>`` —
#: a content-addressed reference the boundary can resolve. Raw paths and
#: raw URLs are both refused by shape.
_REFERENCE: Final[re.Pattern[str]] = re.compile(
    r"content://[0-9a-f]{64}"
)

#: A declared (not fetched) remote-style reference: the operator named a
#: source; the fetch boundary owns the retrieval. Bounded length.
_DECLARED_SOURCE_MAX: Final[int] = 256

#: The only metadata keys beyond the five §9.1 facts, per block type.
#: The set is closed like everything else in the contract: a key that
#: is not named here is not a fact the contract knows how to bound.
_PER_TYPE_METADATA_KEYS: Final[dict[str, frozenset[str]]] = {
    "image": frozenset({"pixels"}),
    "audio": frozenset({"duration_s"}),
    "video": frozenset({"frames"}),
}

#: Most characters any one metadata value may carry. Metadata is a
#: summary, not a channel; an unbounded value beside the bounded
#: payload is how the total-bytes bound gets hollowed out (W6r1
#: P1-3).
_MAX_METADATA_VALUE_CHARS: Final[int] = 256


class BlockType:
    """Namespace for the block-type literals (kept stringly for pydantic)."""

    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    FILE = "file"


class MediaType:
    """Namespace for the media-type literals."""

    PNG = "image/png"
    JPEG = "image/jpeg"
    WEBP = "image/webp"
    GIF = "image/gif"
    WAV = "audio/wav"
    MP3 = "audio/mpeg"
    OGG = "audio/ogg"
    FLAC = "audio/flac"
    WEBM_AUDIO = "audio/webm"
    MP4 = "video/mp4"
    WEBM_VIDEO = "video/webm"
    PDF = "application/pdf"
    PLAIN = "text/plain"
    MARKDOWN = "text/markdown"
    CSV = "text/csv"
    JSON = "application/json"


class ContentProvenance:
    """Namespace for the provenance literals."""

    OPERATOR_UPLOAD = "operator_upload"
    TOOL_OUTPUT = "tool_output"
    MODEL_GENERATED = "model_generated"
    WEB_FETCH = "web_fetch"


class ContentAccess:
    """Namespace for the access-classification literals."""

    PUBLIC = "public"
    INTERNAL = "internal"
    SENSITIVE = "sensitive"
    #: Refused outright at parse: the value names what was refused. A
    #: block classified secret does not belong in a model prompt at all.
    SECRET = "secret"  # noqa: S105 - a vocabulary literal, not a credential


class ContentBlock(BaseModel):
    """One typed content block (§9.1) with its §9.2 bounds.

    ``text`` blocks carry ``text``; every other type carries ``ref``
    (a ``content://<sha256>`` reference into the approved store) and
    may additionally carry ``encoded`` (bounded inline bytes) when the
    caller owns them and the store has not been through. ``metadata``
    is mandatory for non-text blocks: media type, byte size, digest,
    provenance, access class — the five §9.1 facts — validated against
    the declared type here, at the earliest layer, not at the provider
    door.

    Untrusted-content boundary (§9.2): a block is data, never an
    instruction. The ``role``/instruction boundary stays where it is —
    in :class:`paa.models.base.Message` — and nothing in this model is
    ever spliced into a system prompt.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: str = Field(pattern=r"^(text|image|audio|video|file)$")
    text: str | None = None
    ref: str | None = None
    encoded: str | None = None
    metadata: dict[str, str] | None = None

    # -- validators (§9.1 closed shapes + §9.2 bounds) -------------------

    def model_post_init(self, __context: object) -> None:
        if self.type == BlockType.TEXT:
            self._validate_text()
            return
        self._validate_media()

    def _validate_text(self) -> None:
        if self.text is None:
            raise ValueError("text block: text is required")
        if self.ref is not None or self.encoded is not None:
            raise ValueError("text block: carries no ref/encoded")
        if self.metadata is not None:
            raise ValueError("text block: carries no metadata")
        if len(self.text) > MAX_TEXT_CHARS:
            raise ValueError(
                f"text block: {len(self.text)} chars exceeds "
                f"MAX_TEXT_CHARS={MAX_TEXT_CHARS}"
            )

    def _validate_media(self) -> None:
        if self.text is not None:
            raise ValueError(f"{self.type} block: carries no text field")
        if self.ref is None and self.encoded is None:
            raise ValueError(
                f"{self.type} block: requires ref or encoded"
            )
        if self.ref is not None and not _REFERENCE.fullmatch(self.ref):
            raise ValueError(
                f"{self.type} block: ref must be content://<sha256> — "
                "arbitrary paths and URLs are refused (spec 9.1)"
            )
        if self.metadata is None:
            raise ValueError(
                f"{self.type} block: metadata is required (media_type, "
                "size, digest, provenance, access)"
            )
        required = (
            "media_type",
            "size",
            "digest",
            "provenance",
            "access",
        )
        missing = [key for key in required if key not in self.metadata]
        if missing:
            raise ValueError(
                f"{self.type} block: metadata missing {missing}"
            )
        per_type = _PER_TYPE_METADATA_KEYS.get(self.type, frozenset())
        unknown = set(self.metadata) - set(required) - per_type
        if unknown:
            raise ValueError(
                f"{self.type} block: metadata keys beyond the closed "
                f"set: {sorted(unknown)} (§9.1 closed shapes; an open "
                "metadata dict is an unbounded channel riding beside "
                "the bounded payload)"
            )
        for key, value in self.metadata.items():
            if len(value) > _MAX_METADATA_VALUE_CHARS:
                raise ValueError(
                    f"{self.type} block: metadata {key!r} value exceeds "
                    f"{_MAX_METADATA_VALUE_CHARS} chars (§9.2 total-bytes "
                    "bound)"
                )
        media_type = self.metadata["media_type"]
        if media_type not in _MEDIA_TYPES[self.type]:
            raise ValueError(
                f"{self.type} block: media_type {media_type!r} is not in "
                f"the {self.type} vocabulary"
            )
        if self.metadata["provenance"] not in PROVENANCES:
            raise ValueError(
                f"{self.type} block: provenance "
                f"{self.metadata['provenance']!r} is not in the closed "
                "vocabulary"
            )
        access = self.metadata["access"]
        if access == ContentAccess.SECRET:
            raise ValueError(
                f"{self.type} block: access='secret' is refused — secret "
                "content does not belong in a model prompt (spec 9.2)"
            )
        if access not in ACCESS_CLASSES:
            raise ValueError(
                f"{self.type} block: access {access!r} is not in the "
                "closed vocabulary"
            )
        size = self.metadata["size"]
        # ASCII digits only: ``str.isdigit`` accepts Arabic-Indic
        # digits and superscripts, and ``int()`` then raises its own
        # raw message instead of this one (W6r1 P3-2).
        if not re.fullmatch(r"[0-9]+", size):
            raise ValueError(
                f"{self.type} block: metadata size must be a non-negative "
                "integer string (bytes)"
            )
        if int(size) > MAX_ENCODED_BYTES:
            raise ValueError(
                f"{self.type} block: declared size {size} exceeds "
                f"MAX_ENCODED_BYTES={MAX_ENCODED_BYTES}"
            )
        digest = self.metadata["digest"]
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(
                f"{self.type} block: metadata digest must be sha256 hex"
            )
        if self.ref is not None and self.ref[len("content://"):] != digest:
            # One identity, stated twice: the reference names the media by
            # digest and the metadata carries the same digest. A block whose
            # two halves disagree is two facts, and the ledger journals the
            # metadata half — the disagreement must be refused here, not
            # resolved silently in favor of whichever a reader trusts.
            raise ValueError(
                f"{self.type} block: metadata digest disagrees with the "
                "ref's content:// digest — a block carries one identity, "
                "not two"
            )
        # -- per-type declared bounds (§9.2) ------------------------------
        if self.type == BlockType.IMAGE:
            pixels = self.metadata.get("pixels")
            if pixels is None or not re.fullmatch(r"[0-9]+", pixels):
                raise ValueError(
                    "image block: metadata pixels (declared dimensions) "
                    "is required"
                )
            if int(pixels) > MAX_IMAGE_PIXELS:
                raise ValueError(
                    f"image block: {pixels} pixels exceeds "
                    f"MAX_IMAGE_PIXELS={MAX_IMAGE_PIXELS}"
                )
        if self.type == BlockType.AUDIO:
            duration = self.metadata.get("duration_s")
            if duration is None:
                raise ValueError(
                    "audio block: metadata duration_s is required"
                )
            # A plain decimal, not anything float() happens to eat
            # (" 600 ", "1e2", "infinity") — the value is metadata a
            # reader re-parses, so the shape is the contract (W6r1
            # P3-2).
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", duration):
                raise ValueError(
                    "audio block: metadata duration_s must be a plain "
                    "decimal number of seconds"
                )
            seconds = float(duration)
            if not 0.0 <= seconds <= MAX_AUDIO_SECONDS:
                raise ValueError(
                    f"audio block: duration_s {duration} exceeds "
                    f"MAX_AUDIO_SECONDS={MAX_AUDIO_SECONDS}"
                )
        if self.type == BlockType.VIDEO:
            frames = self.metadata.get("frames")
            if frames is None or not re.fullmatch(r"[0-9]+", frames):
                raise ValueError(
                    "video block: metadata frames (declared) is required"
                )
            if int(frames) > MAX_VIDEO_FRAMES:
                raise ValueError(
                    f"video block: {frames} frames exceeds "
                    f"MAX_VIDEO_FRAMES={MAX_VIDEO_FRAMES}"
                )
        if self.encoded is not None and len(
            self.encoded.encode("utf-8")
        ) > MAX_ENCODED_BYTES:
            # The cap is BYTES, measured so: a str's len() counts code
            # points, and multibyte content (CJK, emoji) inflates the real
            # payload ~3x over what a character count reports.
            raise ValueError(
                f"{self.type} block: encoded payload exceeds "
                f"MAX_ENCODED_BYTES={MAX_ENCODED_BYTES}"
            )

    @property
    def block_digest(self) -> str:
        """sha256 over the canonical block — the ledger-safe identity.

        Text is hashed as text; media blocks hash their reference and
        metadata, never the payload itself — a ledger event names media
        by digest, it does not carry it (§9.4's last bullet).
        """
        if self.type == BlockType.TEXT:
            assert self.text is not None
            material = f"text:{self.text}".encode()
        else:
            metadata = self.metadata or {}
            material = "|".join(
                [self.type, self.ref or "", self.encoded or ""]
                + [
                    f"{key}={metadata[key]}" for key in sorted(metadata)
                ]
            ).encode("utf-8")
        return hashlib.sha256(material).hexdigest()

    @classmethod
    def text_block(cls, text: str) -> ContentBlock:
        """The text block a legacy string message maps to (§9.1)."""
        return cls(type=BlockType.TEXT, text=text)

    @classmethod
    def image_block(
        cls,
        *,
        digest: str,
        size: str,
        pixels: str,
        provenance: str,
        access: str,
        media_type: str = MediaType.PNG,
        ref: str | None = None,
        encoded: str | None = None,
    ) -> ContentBlock:
        """An image block with its mandatory §9.1 metadata."""
        return cls(
            type=BlockType.IMAGE,
            ref=ref,
            encoded=encoded,
            metadata={
                "media_type": media_type,
                "size": size,
                "digest": digest,
                "provenance": provenance,
                "access": access,
                "pixels": pixels,
            },
        )

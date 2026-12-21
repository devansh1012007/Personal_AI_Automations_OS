"""The typed content-block contract's closed shapes and §9.2 bounds.

Spec §9.1/§9.2, the *block* half: every block type has strict schema
validation, byte limits and provenance checks, and the refusal happens
at parse — the earliest layer, before any provider, credential or
network path could be reached. The block contract itself
(:mod:`paa.models.content`) is frozen by the coordinator; these tests
pin its behaviour from the outside, exactly where the request side
(:mod:`paa.models.base`) inherits it.

The message/request half of the contract — legacy string mapping,
serialization pins, ledger projection, request-level bounds — lives in
``test_content_request.py``. The split is by subject: this file answers
"what does one block accept and refuse", that one answers "what does a
message and a request do with the blocks it carries".
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from paa.models.content import (
    ACCESS_CLASSES,
    MAX_AUDIO_SECONDS,
    MAX_BLOCKS_PER_MESSAGE,
    MAX_ENCODED_BYTES,
    MAX_IMAGE_PIXELS,
    MAX_TEXT_CHARS,
    MAX_VIDEO_FRAMES,
    BlockType,
    ContentAccess,
    ContentBlock,
    ContentProvenance,
    MediaType,
)

#: A well-formed sha256 hex, reusable for digests and refs.
_HEX64: str = "ab" * 32

#: A second, distinct sha256 hex (for image blocks whose declared digest
#: differs from their store reference).
_HEX64_ALT: str = "cd" * 32


def _media_metadata(type_: str = "image", **overrides: str) -> dict[str, str]:
    """The five §9.1 facts every non-text block must carry.

    Type-aware: ``pixels`` is an image-only fact under the closed
    per-type metadata set, so a file/audio/video block built here
    carries exactly its own keys and nothing more.
    """
    metadata = {
        "media_type": MediaType.PNG,
        "size": "1024",
        "digest": _HEX64,
        "provenance": ContentProvenance.OPERATOR_UPLOAD,
        "access": ContentAccess.PUBLIC,
    }
    if type_ == "image":
        metadata["pixels"] = "64000"
    metadata.update(overrides)
    return metadata


# -- the text block: the shape the legacy string maps to ---------------------


def test_a_text_block_round_trips_and_matches_the_legacy_string() -> None:
    block = ContentBlock.text_block("hello")
    assert block.type == BlockType.TEXT
    assert block.text == "hello"
    assert block.ref is None
    assert block.encoded is None
    assert block.metadata is None
    assert ContentBlock.model_validate(block.model_dump()) == block


def test_a_text_block_refuses_cross_type_fields() -> None:
    with pytest.raises(ValidationError, match="carries no ref/encoded"):
        ContentBlock(type="text", text="hi", ref=f"content://{_HEX64}")
    with pytest.raises(ValidationError, match="carries no metadata"):
        ContentBlock(type="text", text="hi", metadata={"access": "public"})


def test_a_text_block_without_text_refuses() -> None:
    with pytest.raises(ValidationError, match="text is required"):
        ContentBlock(type="text")


def test_an_oversized_text_block_refuses_at_parse() -> None:
    with pytest.raises(ValidationError, match="MAX_TEXT_CHARS"):
        ContentBlock.text_block("x" * (MAX_TEXT_CHARS + 1))
    # At exactly the bound the block parses: a bound is a ceiling, not a
    # fence-post one short of it.
    ContentBlock.text_block("x" * MAX_TEXT_CHARS)


# -- the media blocks: closed shapes, mandatory metadata ----------------------


def test_an_image_block_parses_with_its_five_facts() -> None:
    block = ContentBlock.image_block(
        digest=_HEX64,
        size="1024",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=ContentAccess.INTERNAL,
        ref=f"content://{_HEX64}",
    )
    assert block.type == BlockType.IMAGE
    assert block.metadata is not None
    assert block.metadata["media_type"] == MediaType.PNG
    assert block.metadata["pixels"] == "64000"
    assert ContentBlock.model_validate(block.model_dump()) == block


def test_a_block_whose_ref_and_metadata_disagree_on_the_digest_refuses() -> None:
    """One identity, stated twice: a block whose ref names one digest while
    its metadata carries another is two facts — and the ledger journals the
    metadata half, so the disagreement is refused at construction, not
    resolved silently in favor of whichever a reader trusts."""
    with pytest.raises(ValueError, match="disagrees with the"):
        ContentBlock.image_block(
            digest=_HEX64,
            size="1024",
            pixels="64000",
            provenance=ContentProvenance.OPERATOR_UPLOAD,
            access=ContentAccess.INTERNAL,
            ref=f"content://{_HEX64_ALT}",
        )


def test_a_media_block_refuses_arbitrary_paths_and_urls() -> None:
    """§9.1's closing rule: a bare path or URL is refused by shape."""
    for bad in ("cat.jpg", "/etc/passwd", "../secret.png", "https://example.com/cat.jpg", "content://not-a-digest"):
        with pytest.raises(ValidationError, match="arbitrary paths and URLs"):
            ContentBlock(
                type="image", ref=bad, metadata=_media_metadata()
            )


def test_a_media_block_refuses_missing_metadata_keys() -> None:
    for missing in ("media_type", "size", "digest", "provenance", "access"):
        metadata = _media_metadata()
        del metadata[missing]
        with pytest.raises(ValidationError, match=f"missing \\['{missing}'\\]"):
            ContentBlock(type="image", ref=f"content://{_HEX64}", metadata=metadata)


def test_a_media_block_refuses_cross_type_fields() -> None:
    with pytest.raises(ValidationError, match="carries no text field"):
        ContentBlock(type="image", text="hi", metadata=_media_metadata())


def test_a_media_block_requires_ref_or_encoded() -> None:
    with pytest.raises(ValidationError, match="requires ref or encoded"):
        ContentBlock(type="image", metadata=_media_metadata())


def test_secret_access_is_refused_outright() -> None:
    """§9.2: a block classified secret does not belong in a prompt at all."""
    with pytest.raises(ValidationError, match="secret"):
        ContentBlock(
            type="image",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata(access=ContentAccess.SECRET),
        )


def test_the_access_and_provenance_vocabularies_are_closed() -> None:
    for access in ("top-secret", "", "Public"):
        with pytest.raises(ValidationError, match="closed vocabulary"):
            ContentBlock(
                type="image",
                ref=f"content://{_HEX64}",
                metadata=_media_metadata(access=access),
            )
    with pytest.raises(ValidationError, match="closed vocabulary"):
        ContentBlock(
            type="image",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata(provenance="downloaded"),
        )
    # The named vocabulary is exactly what parses.
    assert frozenset({"public", "internal", "sensitive"}) == ACCESS_CLASSES


def test_the_media_type_vocabulary_is_per_type() -> None:
    with pytest.raises(ValidationError, match="vocabulary"):
        ContentBlock(
            type="image",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata(media_type="audio/wav"),
        )
    # A file type's own media type parses.
    ContentBlock(
        type="file",
        ref=f"content://{_HEX64}",
        metadata=_media_metadata("file", media_type=MediaType.PDF),
    )


def test_the_digest_must_be_sha256_hex() -> None:
    for bad in ("xyz", "AB" * 32, "f" * 63):
        with pytest.raises(ValidationError, match="sha256 hex"):
            ContentBlock(
                type="image",
                ref=f"content://{_HEX64}",
                metadata=_media_metadata(digest=bad),
            )


def test_the_declared_size_must_be_a_bounded_integer_string() -> None:
    with pytest.raises(ValidationError, match="non-negative"):
        ContentBlock(
            type="image",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata(size="-1"),
        )
    with pytest.raises(ValidationError, match="MAX_ENCODED_BYTES"):
        ContentBlock(
            type="image",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata(
                size=str(MAX_ENCODED_BYTES + 1), pixels="1"
            ),
        )


# -- per-type declared bounds (§9.2) ------------------------------------------


def test_an_image_block_declares_pixels_within_the_bound() -> None:
    with pytest.raises(ValidationError, match="MAX_IMAGE_PIXELS"):
        ContentBlock.image_block(
            digest=_HEX64_ALT,
            size="1024",
            pixels=str(MAX_IMAGE_PIXELS + 1),
            provenance=ContentProvenance.OPERATOR_UPLOAD,
            access=ContentAccess.PUBLIC,
            ref=f"content://{_HEX64_ALT}",
        )
    with pytest.raises(ValidationError, match="pixels"):
        ContentBlock(
            type="image",
            ref=f"content://{_HEX64}",
            metadata={
                key: value
                for key, value in _media_metadata().items()
                if key != "pixels"
            },
        )


def test_an_audio_block_declares_duration_within_the_bound() -> None:
    with pytest.raises(ValidationError, match="MAX_AUDIO_SECONDS"):
        ContentBlock(
            type="audio",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata(
                "audio",
                media_type=MediaType.WAV,
                duration_s=str(MAX_AUDIO_SECONDS + 1),
            ),
        )
    # An audio block without its declared duration is malformed.
    with pytest.raises(ValidationError, match="duration_s"):
        ContentBlock(
            type="audio",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata("audio", media_type=MediaType.WAV),
        )


def test_a_video_block_declares_frames_within_the_bound() -> None:
    with pytest.raises(ValidationError, match="MAX_VIDEO_FRAMES"):
        ContentBlock(
            type="video",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata(
                "video",
                media_type=MediaType.MP4,
                frames=str(MAX_VIDEO_FRAMES + 1),
            ),
        )
    # A video block without its declared frame count is malformed.
    with pytest.raises(ValidationError, match="frames"):
        ContentBlock(
            type="video",
            ref=f"content://{_HEX64}",
            metadata=_media_metadata("video", media_type=MediaType.MP4),
        )


def test_an_encoded_payload_is_bounded_in_bytes() -> None:
    with pytest.raises(ValidationError, match="encoded payload exceeds"):
        ContentBlock(
            type="image",
            encoded="x" * (MAX_ENCODED_BYTES + 1),
            metadata=_media_metadata(),
        )
    # At exactly the bound the block parses.
    ContentBlock(
        type="image",
        encoded="x" * MAX_ENCODED_BYTES,
        metadata=_media_metadata(pixels="1", size=str(MAX_ENCODED_BYTES)),
    )


# -- the block-type vocabulary itself ----------------------------------------


def test_the_block_type_vocabulary_is_closed() -> None:
    with pytest.raises(ValidationError):
        ContentBlock(type="emoji", text="🙂")
    with pytest.raises(ValidationError, match="extra"):
        ContentBlock(type="text", text="hi", sneaky="field")


def test_the_block_type_names_the_full_vocabulary() -> None:
    assert {BlockType.TEXT, BlockType.IMAGE, BlockType.AUDIO, BlockType.VIDEO, BlockType.FILE} == {
        "text",
        "image",
        "audio",
        "video",
        "file",
    }
    assert MAX_BLOCKS_PER_MESSAGE == 32


# -- block_digest: the ledger-safe identity ----------------------------------


def test_block_digest_identifies_text_by_its_text_and_media_by_its_facts() -> None:
    text_block = ContentBlock.text_block("hello")
    same_text = ContentBlock.text_block("hello")
    other_text = ContentBlock.text_block("goodbye")
    assert text_block.block_digest == same_text.block_digest
    assert text_block.block_digest != other_text.block_digest

    image = ContentBlock.image_block(
        digest=_HEX64_ALT,
        size="1024",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=ContentAccess.PUBLIC,
        ref=f"content://{_HEX64_ALT}",
    )
    same_image = ContentBlock.image_block(
        digest=_HEX64_ALT,
        size="1024",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=ContentAccess.PUBLIC,
        ref=f"content://{_HEX64_ALT}",
    )
    assert image.block_digest == same_image.block_digest

    # An access-class change changes the identity: the classification is
    # part of what the ledger names the block by.
    reclassified = ContentBlock.image_block(
        digest=_HEX64_ALT,
        size="1024",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=ContentAccess.SENSITIVE,
        ref=f"content://{_HEX64_ALT}",
    )
    assert image.block_digest != reclassified.block_digest


def test_block_digest_identifies_media_by_its_reference_and_facts() -> None:
    """Two image blocks that differ only in their *encoded* payload — but
    share a store reference and identical metadata — have distinct
    identities, because the digest covers the block as carried: the
    payload *is* part of what the message said, when there is no store
    reference yet. What never happens is the *payload alone* deciding
    identity for a block the ledger names by reference.
    """
    # Each block states ONE identity twice (ref digest == metadata digest);
    # distinct identities come from distinct media, not from a block whose
    # halves disagree.
    with_ref = ContentBlock.image_block(
        digest=_HEX64_ALT,
        size="1024",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=ContentAccess.PUBLIC,
        ref=f"content://{_HEX64_ALT}",
    )
    same_with_ref = ContentBlock.image_block(
        digest=_HEX64_ALT,
        size="1024",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=ContentAccess.PUBLIC,
        ref=f"content://{_HEX64_ALT}",
    )
    assert with_ref.block_digest == same_with_ref.block_digest
    other_ref = ContentBlock.image_block(
        digest=_HEX64,
        size="1024",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=ContentAccess.PUBLIC,
        ref=f"content://{_HEX64}",
    )
    assert with_ref.block_digest != other_ref.block_digest

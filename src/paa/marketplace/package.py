"""Marketplace package format — a signed, content-addressed bundle.

A ``.paapkg`` is a zip with a ``manifest.json`` at its root plus the package's
files. It is the unit a publisher ships and a user installs: a skill, an agent
config, a playbook, a config bundle — and, since C8.6, a pipeline (its
declaration plus the implementation the entrypoint names; see
:mod:`paa.pipelines.packages` for the loading contract that kind carries).

The manifest declares everything the installer needs to make a trust decision
*before* unpacking any code: what permissions the package will demand, who
published it, and a content hash over the payload. The content hash is computed
over the files themselves (sorted, streamed), so tampering with any byte after
signing is detectable independently of the signature.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import tokenize
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any

import structlog

from paa.core.errors import PaaError
from paa.marketplace.specialist_package import SPECIALIST_PACKAGE_KIND

__all__ = [
    "PIPELINE_KIND",
    "SPECIALIST_KIND",
    "PackageError",
    "PackageManifest",
    "SkillPackage",
]

log = structlog.get_logger(__name__)

_MANIFEST_NAME = "manifest.json"

#: The closed identity shapes for the manifest's ``package_name`` and
#: ``version``. Both become filename material — ``{name}-{version}.paapkg`` in
#: a registry hub's publish flow, directory names under ``PAA_HOME`` — so an
#: identity shaped like a path (``../evil``, ``a/b``, ``C:evil``) would write
#: outside the directory it was addressed to. The rule is the scaffold's
#: closed name shape, widened just enough for the version's semver build
#: separator (``+``) and ``~``: start with a letter or digit, then only
#: letters, digits, ``.``, ``_``, ``-`` (and ``+``/``~`` for versions), at
#: most 64 characters. No separator can appear, so no identity can traverse.
_PACKAGE_NAME_SHAPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_VERSION_SHAPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~-]{0,63}$")

#: A Windows drive component in one ``/``-separated member segment. Checked
#: per segment, not only at the name's start, because the escape it names is
#: one level deeper than a leading drive: on a Windows host
#: ``Path(stage) / "sub/C:/evil.py"`` *resets the join* to ``C:/evil.py`` —
#: drive-absolute, outside the root — and ``sub/C:evil.py`` is drive-relative
#: there. The same reasoning holds for the archive loader: the member names
#: it accepts are written to disk verbatim by every staging consumer, so a
#: drive component anywhere in a member name refuses the archive.
_DRIVE_COMPONENT_RE = re.compile(r"^[A-Za-z]:")

#: The ``pipeline`` package kind (SPEC 2 Wave 8, C8.6 / the pipeline spec's
#: P5-lite): a package whose payload is a pipeline — its ADR-0052
#: ``pipeline.toml`` declaration plus the implementation module(s) the
#: entrypoint names. It rides the same five gates and the same signed
#: ``.paapkg`` form as every other kind; what a pipeline package *adds*
#: is a capability review (a human rules on the declaration's ask before
#: anything is registered) and a conformance run, both enforced by
#: :mod:`paa.pipelines.packages` — the loading contract this repo pins.
#: Stated here, beside the kind set, so the constant has exactly one home.
PIPELINE_KIND = "pipeline"

#: The ``specialist`` package kind (interop spec §7.2, wave 4): a package
#: whose payload is a closed :class:`~paa.marketplace.specialist_package.
#: SpecialistDeclaration` plus the implementation module its entrypoint
#: names. It rides the same signed ``.paapkg`` form and the same gate
#: order as every other kind — the five existing gates run unmodified —
#: and what it *adds* is the specialist tail (declaration digest,
#: harness/mediation conformance, routing evidence, human review and an
#: evidence row), enforced by :mod:`paa.marketplace.specialist_installer`.
#: Stated here, beside the kind set, so the constant has exactly one
#: home (the declaration module stays metadata-only and imports nothing).
SPECIALIST_KIND = SPECIALIST_PACKAGE_KIND

_VALID_KINDS = frozenset(
    {"skill", "agent", "playbook", "config", "bundle", PIPELINE_KIND, SPECIALIST_KIND}
)

#: The fields a manifest cannot do without. The installer gates a package on
#: its name and its version, and the manifest's own constructor needs the
#: kind and the publisher, so a manifest missing any of them is not a
#: manifest at all.
_REQUIRED_MANIFEST_FIELDS = ("package_name", "version", "kind", "publisher")

#: The largest manifest the loader will read. A manifest is metadata: a
#: megabyte is already a catalogue rather than a manifest.
_MAX_MANIFEST_BYTES = 1024 * 1024

#: The largest total unpacked payload the loader will accept. The body on
#: the wire is capped by the registry client, but a zip is a *compressed*
#: body: a few megabytes on the wire can be gigabytes out. The sizes the zip
#: declares are exactly what ``zipfile`` hands back — it reads at most
#: ``file_size`` bytes per member — so the declared total is what this cap
#: is measured on.
_MAX_UNPACKED_BYTES = 64 * 1024 * 1024

#: The largest fragment of remote text a message may name. A remote string
#: is data and a message is a format, so a message may quote a fragment of
#: the remote's words — bounded, and quoted, so it cannot end the message or
#: forge a line. Everything longer than this belongs in the excerpt.
_MAX_REMOTE_FRAGMENT_CHARS = 64

#: The zip errors that mean "this is not a package". They are one failure
#: with six faces: a truncated file, an encrypted member, an unsupported
#: compression method, a corrupt deflate stream, a bad central directory and
#: a zip64 archive the runtime will not read.
_ZIP_ERRORS = (
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    RuntimeError,
    NotImplementedError,
    EOFError,
    OSError,
    zlib.error,
)

#: The content-hash framing version. v1 framed each sorted entry as
#: ``name\0bytes\0`` — ambiguous, because a boundary between one file's
#: content and the next file's name could be forged in content itself
#: (``{"a": b"x", "b": b"y"}`` and ``{"a": b"x\0b\0y"}`` framed to the
#: identical stream). v2 length-prefixes every name and every body, so the
#: stream has exactly one reading; the prefix a v2 digest carries
#: (``v2:<hex>``) also lets a verifier tell it from a bare v1 digest and
#: check each under the framing it was computed with.
_HASH_VERSION = 2

#: What a v2 content hash is prefixed with, so the framing it was computed
#: under is stated by the digest itself and never guessed.
_HASH_PREFIX = f"v{_HASH_VERSION}:"

#: The domain tag a v2 hash begins its stream with: bytes that name what is
#: being hashed, so a v2 content hash cannot be re-used as some other hash.
_HASH_DOMAIN = f"paa.content-hash.v{_HASH_VERSION}".encode("ascii")


#: A sentinel for "this did not parse". A JSON document can legitimately be
#: ``null``, so a parse failure needs a value no JSON document can produce.
_NOT_JSON = object()


class PackageError(PaaError):
    """A package is malformed or fails a structural check."""


@dataclass(slots=True)
class PackageManifest:
    """The declared metadata of a package. Signed as a unit with the content."""

    package_name: str
    version: str
    kind: str
    publisher: str
    description: str = ""
    required_permissions: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    entrypoints: list[str] = field(default_factory=list)
    license: str = "unspecified"
    price: dict[str, Any] = field(default_factory=dict)
    content_hash: str = ""
    publisher_key: str = ""
    signature: str = ""
    #: The compatibility floor (C9.1): the range of runtime versions this
    #: package declares itself installable under (e.g. ``">=4.1,<5"``),
    #: carried from the pipeline declaration's ``requires_runtime`` by the
    #: publish flow and checked against the running version at install,
    #: before any gate runs. Empty on archives built before the field
    #: existed — an absent floor excludes nothing.
    requires_paa: str = ""
    #: The protocol version the package speaks (``paa-pipeline/1``). The
    #: declaration contract already refuses any other value at parse; the
    #: manifest carries it so a hub's index can state it without opening
    #: the archive.
    protocol: str = ""

    def __post_init__(self) -> None:
        """The manifest's own invariants, checked where the type lives.

        A manifest arrives from a remote registry, so every field in it is
        untrusted: the identity fields are strings, the collection fields are
        lists of strings, and the price is a mapping. A manifest that breaks
        those rules is refused *here* rather than downstream, where the
        refusal would be a ``TypeError`` raised by some other module's
        subscript — which is the same defect this check exists to stop: a
        remote body choosing the exception type.

        The offending value is bounded before it reaches a message. A remote
        string is data, and a message is a format.
        """
        for name in (
            "package_name",
            "version",
            "kind",
            "publisher",
            "description",
            "license",
            "content_hash",
            "publisher_key",
            "signature",
            "requires_paa",
            "protocol",
        ):
            if not isinstance(getattr(self, name), str):
                raise PackageError(f"package manifest field {name!r} is not a string")
        for name in ("required_permissions", "dependencies", "entrypoints"):
            value = getattr(self, name)
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise PackageError(f"package manifest field {name!r} is not a list of strings")
        if self.price is not None and not isinstance(self.price, dict):
            raise PackageError("package manifest field 'price' is not a mapping")
        if self.kind not in _VALID_KINDS:
            # The kind is the remote's word, so it is bounded and quoted
            # before it reaches the message: a manifest may declare a kind
            # of any length, and an unbounded one would be an unbounded log
            # line.
            raise PackageError(
                f"invalid package kind {self.kind[:_MAX_REMOTE_FRAGMENT_CHARS]!r}",
                valid=sorted(_VALID_KINDS),
            )
        # The identity fields become path material downstream (the registry's
        # ``{name}-{version}.paapkg`` files, the installed tree's directory
        # names), so a traversal-shaped identity is refused where the manifest
        # is built — before it can reach any ``Path`` join. Closed shape, not
        # a blacklist: there is no spelling of a path separator, a drive or an
        # anchored path inside the charset, so nothing that passes can write
        # outside the directory it is named under.
        for name, shape in (
            ("package_name", _PACKAGE_NAME_SHAPE),
            ("version", _VERSION_SHAPE),
        ):
            value = getattr(self, name)
            if not shape.match(value):
                raise PackageError(
                    f"package manifest field {name!r} is not a safe package "
                    f"identity: {value[:_MAX_REMOTE_FRAGMENT_CHARS]!r} must start "
                    "with a letter or digit and carry only letters, digits, '.' "
                    "'_' or '-' (plus '+' or '~' in a version), at most 64 "
                    "characters — no path separators",
                    field=name,
                )

    def signing_bytes(self) -> bytes:
        """Canonical bytes that are signed: the manifest minus its own signature.

        The signature field is excluded (it cannot sign itself), but the content
        hash IS included — so a valid signature binds the publisher to this exact
        payload, not just to this metadata. The compatibility fields
        (``requires_paa``, ``protocol``) are signed with the rest: a hub's
        index entry may restate them, but the signed manifest is the copy an
        install refuses against, so a hub cannot widen a package's
        compatibility claim and have it survive verification.
        """
        payload = {
            "package_name": self.package_name,
            "version": self.version,
            "kind": self.kind,
            "publisher": self.publisher,
            "description": self.description,
            "required_permissions": sorted(self.required_permissions),
            "dependencies": sorted(self.dependencies),
            "entrypoints": sorted(self.entrypoints),
            "license": self.license,
            "content_hash": self.content_hash,
            "requires_paa": self.requires_paa,
            "protocol": self.protocol,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def as_dict(self) -> dict[str, Any]:
        """Field dict. ``dataclasses.asdict`` because the class is slotted and
        has no ``__dict__``."""
        import dataclasses

        return dataclasses.asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), sort_keys=True, indent=2)

    @classmethod
    def from_json(cls, text: str) -> PackageManifest:
        """The manifest from its JSON text, or a :class:`PackageError`.

        A manifest is untrusted input: it comes out of a package a remote
        registry served, so every failure here is the project's own error
        and never a ``json.JSONDecodeError``, a ``ValueError`` from an
        untrusted document (CPython refuses an integer literal past its
        digit cap and a document past its recursion budget with exactly
        those), or a ``TypeError`` about a missing argument.

        The JSON error is not chained, and that is deliberate. A
        ``json.JSONDecodeError`` carries the whole document in its ``doc``
        attribute, and the document is exactly what must not travel with the
        error; the parse failure is therefore caught, the value replaced with
        a sentinel, and the refusal raised *outside* the handler — so the
        error carries no context at all.
        """
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            # ``json.JSONDecodeError`` is a ``ValueError``; the huge-integer
            # and deep-nesting failure modes raise the plain parent types,
            # and the server does not get to choose the exception type.
            data = _NOT_JSON
        if data is _NOT_JSON:
            raise PackageError("package manifest is not valid JSON")
        if not isinstance(data, dict):
            raise PackageError("package manifest is not a JSON object")
        missing = [name for name in _REQUIRED_MANIFEST_FIELDS if name not in data]
        if missing:
            raise PackageError("package manifest is missing a required field", missing=missing)
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


def _unsafe_archive_member(name: str) -> str | None:
    """Why an archive member name cannot be unpacked, or ``None`` if it can.

    The loader's rule table for member names, checked on the string before
    any platform-dependent ``Path`` arithmetic. The rules, and what each
    closes:

    * an empty name is nothing the unpack loop could place;
    * a NUL byte truncates a name at ``open`` — the host would write a
      different file than the one this check validated;
    * any backslash: ``\\`` is a separator on Windows, so ``dir\\main.py`` is
      two directories there, ``dir\\..\\..\\x`` climbs without any
      ``/``-separated ``..``, ``C:\\evil`` is drive-absolute and
      ``\\\\srv\\share\\x`` is a UNC path to another host. One rule closes the
      whole class — a backslash in a cross-platform package member is never
      legitimate — and it matches the installer's own member rules;
    * a leading ``/`` is rooted on POSIX;
    * a ``..`` segment climbs out of the unpacking root on every platform;
    * a Windows drive component in *any* ``/``-separated segment —
      ``C:/evil.py`` is absolute, ``sub/C:evil.py`` is drive-relative and
      both reset a ``Path`` join on the Windows hosts this tree runs on;
    * anything ``PureWindowsPath`` sees as absolute or anchored — a belt for
      the exotic forms (device paths, reserved anchors) the segment rules
      cannot spell.

    A name that is merely a *directory entry* (``sub/``) is not refused here:
    it loads, and the staging consumers refuse it at the point it would
    actually be written, the same division of labour as before.
    """
    if not name:
        return "the member name is empty"
    if "\x00" in name:
        return "the member name contains a NUL byte"
    if "\\" in name:
        # A separator on Windows and UNC's root marker: interior climbs,
        # ``C:\evil`` and ``\\srv\\share`` are all this one failure. Refused
        # before the ``..``/drive checks so the rule boundary stays whole.
        return "the member name contains a backslash separator"
    if name.startswith("/"):
        return "the member name is absolute"
    segments = name.split("/")
    if any(part == ".." for part in segments):
        return "the member name climbs out of the unpacking root"
    if any(_DRIVE_COMPONENT_RE.match(part) for part in segments):
        return "the member name contains a Windows drive component"
    pure = PureWindowsPath(name)
    if pure.is_absolute() or pure.drive or pure.root:
        return "the member name is anchored outside the package"
    return None


class SkillPackage:
    """Pack a directory into a ``.paapkg`` and unpack/inspect one."""

    def __init__(self, manifest: PackageManifest, files: dict[str, bytes]) -> None:
        self.manifest = manifest
        self.files = files

    # -- content hashing ---------------------------------------------------

    @staticmethod
    def hash_files(files: dict[str, bytes]) -> str:
        """Content hash over the payload: sorted, length-framed, versioned.

        Sorting makes it order-independent; every name and every body is
        prefixed with its byte length (an 8-byte big-endian count), so the
        stream has exactly one reading and two different payloads cannot
        share one hash — the v1 ``name\\0bytes\\0`` framing let a boundary
        be forged in content itself. The digest carries the framing version
        as its prefix (``v2:<hex>``), which is what lets
        :meth:`verify_content_hash` check it strictly while still reading
        archives hashed before the bump.
        """
        h = hashlib.sha256()
        h.update(_HASH_DOMAIN)
        for name in sorted(files):
            name_bytes = name.encode("utf-8")
            body = files[name]
            h.update(len(name_bytes).to_bytes(8, "big"))
            h.update(name_bytes)
            h.update(len(body).to_bytes(8, "big"))
            h.update(body)
        return f"{_HASH_PREFIX}{h.hexdigest()}"

    @staticmethod
    def _hash_files_v1(files: dict[str, bytes]) -> str:
        """The v1 framing — kept only to verify archives hashed under it.

        A bare SHA-256 digest in a manifest's ``content_hash`` is a v1 hash:
        an archive published before the version bump, whose data must stay
        readable. It is never computed for new packages — :meth:`hash_files`
        is the only writer — only re-derived for comparison by
        :meth:`verify_content_hash`.
        """
        h = hashlib.sha256()
        for name in sorted(files):
            h.update(name.encode("utf-8"))
            h.update(b"\x00")
            h.update(files[name])
            h.update(b"\x00")
        return h.hexdigest()

    # -- packing -----------------------------------------------------------

    @classmethod
    def from_directory(
        cls,
        directory: Path | str,
        *,
        manifest: PackageManifest,
    ) -> SkillPackage:
        """Build a package from a directory, computing the content hash.

        The root ``manifest.json`` is the manifest itself, so it is excluded
        from the payload — excluded *by relative path*, not by basename: a
        nested ``manifest.json`` (a browser extension or node package bundled
        inside the skill) is payload, and dropping every file *named*
        ``manifest.json`` silently built a ``.paapkg`` missing files the
        source directory has, out of the content hash and the archive alike.
        """
        root = Path(directory)
        files: dict[str, bytes] = {}
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if rel != _MANIFEST_NAME:
                files[rel] = path.read_bytes()
        manifest.content_hash = cls.hash_files(files)
        return cls(manifest, files)

    def to_bytes(self) -> bytes:
        """Serialise to a ``.paapkg`` (zip) byte string."""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(_MANIFEST_NAME, self.manifest.to_json())
            for name, data in sorted(self.files.items()):
                zf.writestr(name, data)
        return buffer.getvalue()

    def write(self, path: Path | str) -> Path:
        target = Path(path)
        target.write_bytes(self.to_bytes())
        return target

    # -- unpacking ---------------------------------------------------------

    @classmethod
    def from_bytes(cls, data: bytes) -> SkillPackage:
        """Load a package from ``.paapkg`` bytes. Refuses zip-slip paths.

        Every failure is a :class:`PackageError`. The bytes are untrusted —
        they came off a remote registry — and a malformed archive must not
        choose the exception type: a truncated file, an encrypted member, an
        unsupported compression method and a corrupt deflate stream are all
        "not a valid .paapkg" as far as a caller is concerned, and the
        loader says so with the project's own error.

        The zip error is not chained, for the same reason the JSON error is
        not: a ``BadZipFile`` names the member it choked on, and a member
        name is the remote's word.
        """
        outcome = cls._unpack(data)
        if isinstance(outcome, PackageError):
            raise outcome
        manifest, files = outcome
        return cls(manifest, files)

    @classmethod
    def _unpack(cls, data: bytes) -> tuple[PackageManifest, dict[str, bytes]] | PackageError:
        """The manifest and the members, or the error to raise instead.

        The zip failure is *returned* rather than raised, so that
        :meth:`from_bytes` can raise it outside the handler: an exception
        raised inside an ``except`` block inherits the handled exception as
        its ``__context__``, and that exception's message can name a member
        of the remote's archive.
        """
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                infos = zf.infolist()
                unpacked = sum(info.file_size for info in infos)
                if unpacked > _MAX_UNPACKED_BYTES:
                    raise PackageError(
                        "package is larger than this loader unpacks",
                        unpacked_bytes=unpacked,
                    )
                names = zf.namelist()
                if _MANIFEST_NAME not in names:
                    raise PackageError("package has no manifest.json")
                for name in names:
                    # Zip-slip guard: a member path must not escape the root.
                    # The guard is on the *string*, before any ``Path``
                    # arithmetic, because ``Path`` is platform-dependent and
                    # the danger is exactly the path another operating system
                    # would see in the same name — a member the loader accepts
                    # is written to disk verbatim by every staging consumer.
                    # See ``_unsafe_archive_member`` for what each rule closes.
                    if (why := _unsafe_archive_member(name)) is not None:
                        raise PackageError(
                            f"unsafe path in package: {name[:_MAX_REMOTE_FRAGMENT_CHARS]!r} "
                            f"({why})"
                        )
                manifest = cls._read_manifest(zf)
                files = {n: zf.read(n) for n in names if n != _MANIFEST_NAME}
        except _ZIP_ERRORS:
            return PackageError("not a valid .paapkg (bad zip)")
        return manifest, files

    @staticmethod
    def _read_manifest(zf: zipfile.ZipFile) -> PackageManifest:
        """The manifest out of the archive, or a :class:`PackageError`.

        The manifest is bounded before it is parsed: it is the one member
        whose *contents* are read as text, and a member that decompresses to
        a gigabyte of JSON is a denial of service dressed as a package.
        """
        info = zf.getinfo(_MANIFEST_NAME)
        if info.file_size > _MAX_MANIFEST_BYTES:
            raise PackageError("package manifest is too large", manifest_bytes=info.file_size)
        raw = zf.read(_MANIFEST_NAME)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise PackageError("package manifest is not valid UTF-8") from None
        return PackageManifest.from_json(text)

    @classmethod
    def load(cls, path: Path | str) -> SkillPackage:
        return cls.from_bytes(Path(path).read_bytes())

    def verify_content_hash(self) -> bool:
        """Whether the payload still matches the manifest's declared hash.

        The declared digest states the framing it was computed under: a
        ``v2:``-prefixed digest is checked strictly against the v2 framing,
        and a bare hex digest is a v1 hash — an archive from before the
        version bump — verified under the framing it was computed with, so
        old data stays readable. The comparison is constant-time: this is
        the tamper-detection check, and a timing side-channel on it would be
        a strange but real way to learn a digest one byte at a time.
        """
        declared = self.manifest.content_hash
        if declared.startswith(_HASH_PREFIX):
            return hmac.compare_digest(self.hash_files(self.files), declared)
        return hmac.compare_digest(self._hash_files_v1(self.files), declared)

    def python_sources(self) -> dict[str, str]:
        """Decoded ``.py`` files, for the AST security scan.

        Python source declares its own encoding (PEP 263), so the decode
        honours a coding cookie exactly as the interpreter would — the same
        detector ``tokenize.open`` reads a file through. A source that cannot
        be decoded under its declared (or the default UTF-8) encoding is
        refused with a :class:`PackageError`: the old code handed the scanner
        empty text for exactly that file, and a file the gate cannot read is
        a file the gate cannot pass — an empty scan is a silent pass, the
        thing this gate exists to prevent.
        """
        out: dict[str, str] = {}
        for name, data in self.files.items():
            if not name.endswith(".py"):
                continue
            try:
                encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
                out[name] = data.decode(encoding)
            except (SyntaxError, LookupError, UnicodeDecodeError):
                # Not chained, and for the same reason the manifest's decode
                # error is not: a ``UnicodeDecodeError``'s message quotes the
                # bytes that failed to decode, and those bytes are the
                # publisher's.
                raise PackageError(
                    f"package python source {name[:_MAX_REMOTE_FRAGMENT_CHARS]!r} "
                    "is not decodable text"
                ) from None
        return out

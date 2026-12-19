"""Import harness-authored assets (Claude Code / opencode) into PAA's own formats.

Two conversions, both honest about what each side's loader actually does:

* **Skill directories → personal skills drop zone.** A Claude Code (or
  OpenClaw/opencode) skill directory is already a ``SKILL.md`` plus companion
  files, which matches the claw-hub ``SKILL.md`` convention PAA installs
  through. So the importer copies such a directory *byte-identically* into
  ``PAA_HOME/skills/personal/<name>/`` — the drop zone discovered via
  Claw-Hub ``discover(personal=True)``. It never parses, rewrites or
  "upgrades" the ``SKILL.md``: byte-identical is the only conversion that
  cannot lie about what the user wrote.
* **Command ``.md`` files → PAA command directory.** Harness command files
  may carry YAML frontmatter and use Claude Code's substitution tokens. PAA's
  own loader (``load_markdown_commands``) treats the *whole file body* as the
  template, so frontmatter would leak into the prompt. The importer therefore
  strips a leading frontmatter block and writes the body verbatim. Nested
  harness paths (``frontend/component.md`` → command ``/frontend:component``)
  are flattened with ``:`` in the filename, which PAA's dispatch grammar
  accepts but flat ``glob("*.md")`` would never have found under the nested
  name.

.. security::
    The five-gate installer stays the security boundary. This module only
    *stages files*: it copies bytes between two directories the operator
    pointed it at, performs no code execution, and evaluates nothing. A
    personal skill it stages is still subject to the same five gates
    (signature/manifest/provenance/policy/human-approval) as any Claw-Hub
    skill; an imported command file is just markdown a user chose to copy.
    The importer refuses to overwrite anything that differs, and never
    deletes, follows remote sources, or reaches outside its arguments. All
    paths are explicit arguments — nothing is read from ``paa.config`` or
    ``paa.chat``.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "HarnessAssets",
    "ImportReport",
    "import_commands",
    "import_harness_assets",
    "import_skills",
]

#: Skill-name grammar from the contracts module (``SKILL_NAME_PATTERN``).
_SKILL_NAME_RE = re.compile(r"^[a-z0-9_\-\.]+$")

#: Directory names Claude's own tooling reserves on the user's machine.
_RESERVED_DIRS = frozenset({"synced", "anthropic-skills"})

#: Longest legal skill name, per the skill contracts.
_MAX_NAME = 128


@dataclass(frozen=True)
class ImportReport:
    """Human-readable tally of an import run.

    ``skipped`` and ``warnings`` entries are ``"path — reason"`` strings so a
    CLI can print them verbatim without re-formatting. Reports compose with
    ``+``: a batch run over several sources yields one combined report.
    """

    copied_skills: int = 0
    copied_commands: int = 0
    skipped: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __add__(self, other: object) -> ImportReport:
        if not isinstance(other, ImportReport):
            return NotImplemented
        return ImportReport(
            copied_skills=self.copied_skills + other.copied_skills,
            copied_commands=self.copied_commands + other.copied_commands,
            skipped=self.skipped + other.skipped,
            warnings=self.warnings + other.warnings,
        )


@dataclass(frozen=True)
class HarnessAssets:
    """What ``scan_harness_assets`` found under a source directory.

    ``skills`` are skill *directories*; ``commands`` are command ``.md``
    *files* (any nesting flattened by the importer, not here).
    """

    skills: tuple[Path, ...] = ()
    commands: tuple[Path, ...] = ()


def _normalize_skill_name(raw: str) -> str:
    """Fold a directory name into the skill-name grammar.

    Spaces and underscores become dashes, upper-case folds to lower, anything
    outside ``[a-z0-9_.-]`` is dropped, leading dots are stripped (a hidden
    or bare-dotted name would never validate anyway).
    """
    folded = raw.lower().replace(" ", "-").replace("_", "-")
    kept = "".join(ch for ch in folded if ch.isalnum() or ch in "_.-")
    return kept.lstrip(".")


def scan_harness_assets(source: Path) -> HarnessAssets:
    """Locate skill directories and command files under ``source``.

    Handles the Claude Code layout (``skills/<name>/SKILL.md`` plus
    ``commands/*.md``, nested or flat) and the opencode layout (``commands``
    canonical, legacy singular ``command`` also honoured), plus the degenerate
    case where ``source`` *is* one skill directory or *is* itself a flat
    directory of ``.md`` command files. A missing source yields empty
    tuples, not an error — "nothing to import" is a fine answer.
    """
    if not source.is_dir():
        return HarnessAssets()
    skills: list[Path] = []
    commands: list[Path] = []
    if (source / "SKILL.md").is_file():
        # The source itself is a single harness skill directory.
        skills.append(source)
    if source.joinpath("skills").is_dir():
        skills.extend(
            child
            for child in source.joinpath("skills").iterdir()
            if child.is_dir() and (child / "SKILL.md").is_file()
        )
    for sub in ("commands", "command"):
        # ``commands`` is canonical; ``command`` is opencode's legacy spelling.
        commands_dir = source / sub
        if commands_dir.is_dir():
            commands.extend(sorted(p for p in commands_dir.rglob("*.md") if p.is_file()))
    if not skills and not commands and not any(
        (source / part).exists() for part in ("skills", "commands", "command")
    ):
        # A bare directory of .md files and no recognised sub-tree: treat the
        # files themselves as commands (the operator pointed us at, say,
        # ~/.claude/commands or an extracted zip of one).
        commands.extend(sorted(p for p in source.glob("*.md") if p.is_file()))
    uniq_skills = sorted(set(skills))
    uniq_commands = sorted(set(commands))
    return HarnessAssets(skills=tuple(uniq_skills), commands=tuple(uniq_commands))


def _trees_identical(a: Path, b: Path) -> bool:
    """Recursive byte-compare of two directory trees (name *and* content)."""
    a_files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    b_files = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    if a_files != b_files:
        return False
    return all((a / rel).read_bytes() == (b / rel).read_bytes() for rel in a_files)


def import_skills(
    skill_dirs: tuple[Path, ...] | list[Path], *, personal_dir: Path
) -> ImportReport:
    """Copy skill directories into the personal skills drop zone, byte-identical.

    Names are normalized to the skill-name grammar; reserved harness directory
    names and names that still fail validation are skipped with a reason. An
    existing target is never overwritten: identical content is reported as
    already imported, differing content is refused. Fresh copies land via a
    ``.importing`` sibling renamed into place, so a crash mid-copy cannot
    leave a half-written skill visible to discovery.
    """
    copied = 0
    skipped: list[str] = []
    warnings: list[str] = []
    for src in skill_dirs:
        name = _normalize_skill_name(src.name)
        if name in _RESERVED_DIRS:
            skipped.append(f"{src} — reserved by harness sync tooling: {name}")
            continue
        if len(name) > _MAX_NAME or not _SKILL_NAME_RE.fullmatch(name):
            skipped.append(f"{src} — name does not satisfy skill name pattern: {name!r}")
            continue
        target = personal_dir / name
        if target.exists():
            if _trees_identical(src, target):
                skipped.append(
                    f"{src} — already imported: {target}"
                )
            else:
                skipped.append(
                    f"{src} — refusing to overwrite "
                    f"(target exists with different content): {target}"
                )
            continue
        staging = personal_dir / f"{name}.importing"
        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(src, staging)
        os.replace(staging, target)
        copied += 1
    return ImportReport(copied_skills=copied, skipped=tuple(skipped), warnings=tuple(warnings))


def _strip_frontmatter(text: str) -> str:
    """Drop a leading YAML frontmatter block: ``---`` … ``---`` plus one blank line.

    Only a fence on the *first* line counts, so a body that merely contains a
    ``---`` rule (common in markdown) survives intact.
    """
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return text
    for idx in range(1, len(lines)):
        if lines[idx].rstrip("\r\n") == "---":
            rest = lines[idx + 1 :]
            if rest and rest[0].strip() == "":
                rest = rest[1:]
            return "".join(rest)
    return text


def _flatten_command_name(md: Path) -> str:
    """Map a (possibly nested) command path to a flat PAA command filename.

    ``frontend/component.md`` becomes ``frontend:component.md`` — the colon is
    exactly how PAA's dispatch grammar and the ``/frontend:component`` typing
    convention spell nested commands. The base for flattening is the nearest
    ancestor directory named ``commands``/``command`` (the harness layouts
    this module scans); without one, the file's own parent is the base and a
    top-level name passes through unchanged.
    """
    root = md.parent
    for parent in md.parents:
        if parent.name in ("commands", "command"):
            root = parent
            break
    rel = md.relative_to(root)
    parts = list(rel.parts)
    parts[-1] = rel.stem
    return ":".join(parts) + ".md"


def import_commands(
    command_files: tuple[Path, ...] | list[Path], *, commands_dir: Path
) -> ImportReport:
    """Convert harness command ``.md`` files into PAA command files.

    Frontmatter is stripped (PAA's loader treats the whole body as the
    template, so a fence would be interpolated into the prompt), nested names
    are flattened with ``:``. Bodies containing Claude Code's ``$0`` get a
    warning because Claude numbers arguments from 0 while PAA expands
    ``$1..$9`` one-based — the tokens mean *different things*, so the file
    must be reviewed, not silently rewritten. Overwrites follow the same
    policy as skills: identical is skipped, differing is refused.
    """
    copied = 0
    skipped: list[str] = []
    warnings: list[str] = []
    for md in command_files:
        name = _flatten_command_name(md)
        body = _strip_frontmatter(md.read_text(encoding="utf-8"))
        if "$0" in body:
            warnings.append(
                f"{name} — Claude Code's $0 is 0-based; PAA expands $1..$9 1-based "
                f"— review imported file: {name}"
            )
        target = commands_dir / name
        if target.exists():
            if target.read_text(encoding="utf-8") == body:
                skipped.append(
                    f"{md} — already imported: {target}"
                )
            else:
                skipped.append(
                    f"{md} — refusing to overwrite "
                    f"(target exists with different content): {target}"
                )
            continue
        target.write_text(body, encoding="utf-8")
        copied += 1
    return ImportReport(copied_commands=copied, skipped=tuple(skipped), warnings=tuple(warnings))


def import_harness_assets(
    source: Path, *, personal_dir: Path, commands_dir: Path
) -> ImportReport:
    """Scan ``source`` and stage everything found into PAA's own directories.

    Convenience entry point composing ``scan_harness_assets`` with
    ``import_skills`` and ``import_commands``; the destination directories are
    created on demand. Returns the combined report.
    """
    personal_dir.mkdir(parents=True, exist_ok=True)
    commands_dir.mkdir(parents=True, exist_ok=True)
    assets = scan_harness_assets(source)
    return import_skills(list(assets.skills), personal_dir=personal_dir) + import_commands(
        list(assets.commands), commands_dir=commands_dir
    )

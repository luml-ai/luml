from __future__ import annotations

import io
import json
import os
import re
import stat
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from luml.artifacts._base import ArtifactManifest, DiskReference
from luml.artifacts._helpers import add_bytes_to_tar

SKILL_ARTIFACT_TYPE = "skill"
SKILL_VARIANT = "agent_skills"
SKILL_REVISION = 1
SKILL_MD = "SKILL.md"
SKILL_PREFIX = "skill/"
EXCLUDED_FOLDERS = frozenset({".git", "__pycache__"})
EXCLUDED_FILES = frozenset({".DS_Store"})

_NAME_CHARACTERS = re.compile(r"[a-z0-9-]+")
_MAX_NAME_LENGTH = 64
_MAX_DESCRIPTION_LENGTH = 1024


class SkillArtifactError(ValueError):
    pass


@dataclass(frozen=True)
class SkillFrontMatter:
    name: str
    description: str


@dataclass(frozen=True)
class _SkillFile:
    path: Path
    relative: str
    stat: os.stat_result


class SkillArtifactManifest(ArtifactManifest):
    payload: dict[str, Any]  # ty: ignore[incompatible-mutable-override]


def skill_tag(producer_name: str) -> str:
    return f"{producer_name}::skill:v{SKILL_REVISION}"


def check_skill_name(name: object, source: str = SKILL_MD) -> str:
    if not isinstance(name, str):
        raise SkillArtifactError(f"{source}: the name must be text")
    if not 1 <= len(name) <= _MAX_NAME_LENGTH:
        raise SkillArtifactError(
            f"{source}: the name must have 1 to {_MAX_NAME_LENGTH} characters"
        )
    if not _NAME_CHARACTERS.fullmatch(name):
        raise SkillArtifactError(f"{source}: the name allows only a-z 0-9 -")
    if name.startswith("-") or name.endswith("-"):
        raise SkillArtifactError(
            f"{source}: the name must not start or end with a hyphen"
        )
    if "--" in name:
        raise SkillArtifactError(f"{source}: the name must not contain --")
    return name


def check_skill_description(description: object, source: str = SKILL_MD) -> str:
    if not isinstance(description, str):
        raise SkillArtifactError(f"{source}: the description must be text")
    if not 1 <= len(description) <= _MAX_DESCRIPTION_LENGTH:
        raise SkillArtifactError(
            f"{source}: the description must have 1 to "
            f"{_MAX_DESCRIPTION_LENGTH} characters"
        )
    if not description.strip():
        raise SkillArtifactError(
            f"{source}: the description must not be only whitespace"
        )
    return description


def _front_matter_text(content: bytes, source: str) -> str:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        raise SkillArtifactError(f"{source}: the file must be UTF-8") from None
    lines = text.split("\n")
    if lines[0].rstrip("\r") != "---":
        raise SkillArtifactError(f"{source}: the file must start with a --- line")
    for index, line in enumerate(lines[1:], start=1):
        if line.rstrip("\r") == "---":
            return "\n".join(lines[1:index])
    raise SkillArtifactError(f"{source}: the front matter must end with a --- line")


def parse_skill_md(content: bytes, source: str = SKILL_MD) -> SkillFrontMatter:
    """Checks `name` and `description`; every other field is left unchecked."""
    try:
        front_matter = yaml.safe_load(_front_matter_text(content, source))
    except yaml.YAMLError:
        raise SkillArtifactError(
            f"{source}: the front matter is not valid YAML"
        ) from None
    if not isinstance(front_matter, dict):
        raise SkillArtifactError(f"{source}: the front matter must be a YAML mapping")
    if "name" not in front_matter:
        raise SkillArtifactError(f"{source}: the name is missing")
    if "description" not in front_matter:
        raise SkillArtifactError(f"{source}: the description is missing")
    return SkillFrontMatter(
        name=check_skill_name(front_matter["name"], source),
        description=check_skill_description(front_matter["description"], source),
    )


def check_skill_path(path: str, source: str | None = None) -> str:
    source = source or path
    if "\\" in path:
        raise SkillArtifactError(f"{source}: a path must use / between its parts")
    if path.startswith("/"):
        raise SkillArtifactError(f"{source}: a path must be relative")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise SkillArtifactError(f"{source}: a path must not have empty, . or .. parts")
    return path


def _collect_files(folder: Path, relative: str, found: list[_SkillFile]) -> None:
    with os.scandir(folder / relative) as entries:
        for entry in sorted(entries, key=lambda item: item.name):
            member = f"{relative}/{entry.name}" if relative else entry.name
            entry_stat = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(entry_stat.st_mode):
                raise SkillArtifactError(f"{member}: links are refused")
            if stat.S_ISDIR(entry_stat.st_mode):
                if entry.name not in EXCLUDED_FOLDERS:
                    _collect_files(folder, member, found)
                continue
            if not stat.S_ISREG(entry_stat.st_mode):
                raise SkillArtifactError(f"{member}: only regular files are allowed")
            if entry.name not in EXCLUDED_FILES:
                found.append(
                    _SkillFile(Path(entry.path), check_skill_path(member), entry_stat)
                )


def _manifest_json(front_matter: SkillFrontMatter) -> bytes:
    from luml import __version__ as luml_sdk_version
    from luml._constants import PRODUCER_NAME

    manifest = SkillArtifactManifest(
        artifact_type=SKILL_ARTIFACT_TYPE,
        variant=SKILL_VARIANT,
        name=front_matter.name,
        description=front_matter.description,
        version=None,
        producer_name=PRODUCER_NAME,
        producer_version=luml_sdk_version,
        producer_tags=[skill_tag(PRODUCER_NAME)],
        payload={},
    )
    return manifest.model_dump_json(indent=2).encode("utf-8")


def _file_info(name: str, st_mode: int, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name=name)
    info.size = size
    info.mode = 0o755 if st_mode & stat.S_IXUSR else 0o644
    return info


def _write_artifact(
    output: Path, manifest_json: bytes, skill_md: bytes, files: list[_SkillFile]
) -> None:
    with tarfile.open(output, "w") as tar:
        add_bytes_to_tar(tar, "manifest.json", manifest_json)
        for file in files:
            name = f"{SKILL_PREFIX}{file.relative}"
            if file.relative == SKILL_MD:
                # The checked bytes are packed, not a later state of the file.
                info = _file_info(name, file.stat.st_mode, len(skill_md))
                tar.addfile(info, fileobj=io.BytesIO(skill_md))
                continue
            with open(file.path, "rb") as source:
                source_stat = os.fstat(source.fileno())
                info = _file_info(name, source_stat.st_mode, source_stat.st_size)
                tar.addfile(info, fileobj=source)


def pack_skill(
    folder: str | Path, output_path: str | Path | None = None
) -> SkillReference:
    """Packs a skill folder into a `.luml` skill artifact after checking every rule.

    `output_path` defaults to `<name>.luml` in the current directory. Nothing is
    written when the folder is refused.
    """
    folder = Path(folder).absolute()
    if not folder.is_dir():
        raise SkillArtifactError(f"{folder}: not a folder")
    files: list[_SkillFile] = []
    _collect_files(folder, "", files)
    skill_md_file = next((file for file in files if file.relative == SKILL_MD), None)
    if skill_md_file is None:
        raise SkillArtifactError(f"{SKILL_MD}: the folder has no {SKILL_MD}")
    skill_md = skill_md_file.path.read_bytes()
    front_matter = parse_skill_md(skill_md)

    output = Path(output_path or f"{front_matter.name}.luml").absolute()
    # A previous artifact written into the folder itself is not part of the skill.
    output_stat = output.stat() if output.exists() else None
    files = [skill_md_file] + [
        file
        for file in files
        if file is not skill_md_file
        and not (output_stat and os.path.samestat(file.stat, output_stat))
    ]
    try:
        _write_artifact(output, _manifest_json(front_matter), skill_md, files)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return SkillReference(str(output))


class SkillReference(DiskReference):
    def get_manifest(  # ty: ignore[incompatible-method-override]
        self,
    ) -> SkillArtifactManifest:
        raw = super().get_manifest()
        return SkillArtifactManifest.model_validate(raw)

    def check(self) -> SkillFrontMatter:
        """Checks the whole file against every rule of the skill artifact."""
        try:
            with tarfile.open(self.path, "r:") as tar:
                members = tar.getmembers()
                _check_skill_members(members)
                manifest_json = _read_member(tar, members, "manifest.json")
                skill_md = _read_member(tar, members, f"{SKILL_PREFIX}{SKILL_MD}")
        except tarfile.TarError:
            raise SkillArtifactError(
                f"{self.path}: not an uncompressed tar archive"
            ) from None
        manifest = _check_manifest(manifest_json)
        front_matter = parse_skill_md(skill_md, f"{SKILL_PREFIX}{SKILL_MD}")
        if manifest.name != front_matter.name:
            raise SkillArtifactError(
                f"manifest.json: the name {manifest.name!r} differs from "
                f"{front_matter.name!r} in {SKILL_MD}"
            )
        if manifest.description != front_matter.description:
            raise SkillArtifactError(
                f"manifest.json: the description differs from the one in {SKILL_MD}"
            )
        return front_matter

    def validate(self) -> bool:
        try:
            self.check()
        except (SkillArtifactError, OSError):
            return False
        return True


def _read_member(
    tar: tarfile.TarFile, members: list[tarfile.TarInfo], name: str
) -> bytes:
    member = next((m for m in reversed(members) if m.name == name), None)
    if member is None or not member.isfile():
        raise SkillArtifactError(f"{name}: the member is missing")
    extracted = tar.extractfile(member)
    if extracted is None:
        raise SkillArtifactError(f"{name}: the member is missing")
    return extracted.read()


def _check_manifest(content: bytes) -> SkillArtifactManifest:
    try:
        manifest = SkillArtifactManifest.model_validate_json(content)
    except ValidationError as error:
        raise SkillArtifactError(
            f"manifest.json: not a valid manifest ({error.error_count()} errors)"
        ) from None
    expected: dict[str, object] = {
        "artifact_type": SKILL_ARTIFACT_TYPE,
        "variant": SKILL_VARIANT,
        "version": None,
        "payload": {},
    }
    for field, value in expected.items():
        if getattr(manifest, field) != value:
            raise SkillArtifactError(
                f"manifest.json: the {field} must be {json.dumps(value)}"
            )
    tag = skill_tag(manifest.producer_name)
    if tag not in manifest.producer_tags:
        raise SkillArtifactError(f"manifest.json: the producer_tags must hold {tag}")
    revision_prefix = f"{manifest.producer_name}::skill:v"
    unknown = [
        other
        for other in manifest.producer_tags
        if other.startswith(revision_prefix) and other != tag
    ]
    if unknown:
        raise SkillArtifactError(
            f"manifest.json: unknown skill artifact revision {unknown[0]}"
        )
    return manifest


def _check_skill_members(members: list[tarfile.TarInfo]) -> None:
    seen: set[str] = set()
    for member in members:
        if not member.name.startswith(SKILL_PREFIX):
            continue
        check_skill_path(member.name[len(SKILL_PREFIX) :], member.name)
        if member.issym() or member.islnk():
            raise SkillArtifactError(f"{member.name}: links are refused")
        if member.isdir():
            continue
        if not member.isfile():
            raise SkillArtifactError(f"{member.name}: only regular files are allowed")
        if member.name in seen:
            raise SkillArtifactError(f"{member.name}: the member appears twice")
        seen.add(member.name)

import asyncio
import json
import logging
import re
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self

import httpx2
import yaml

from luml_prisma.memory import CHUNK_SIZE, bucket_url

logger = logging.getLogger(__name__)

SKILL_PREFIX = "skill/"
SKILL_MD = f"{SKILL_PREFIX}SKILL.md"
SKILL_REVISION = 1
INSTALLED = ".installed.json"
# Starts and ends with a letter or digit, and never holds "--".
_SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SECRET_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class SkillRefusedError(ValueError):
    pass


class BucketUnavailableError(Exception):
    pass


@dataclass(frozen=True)
class ListedSkill:
    """A skill of the setup; without `url` the agent keeps the copy it has."""

    skill_id: str
    name: str
    version: int
    url: str | None
    size: int | None

    @classmethod
    def from_json(cls, row: object) -> Self:
        if not isinstance(row, dict):
            raise ValueError("Expected a skill object")
        skill_id, name = row.get("skill_id"), row.get("name")
        version, url, size = row.get("version"), row.get("url"), row.get("size")
        if (
            not isinstance(skill_id, str)
            or not isinstance(name, str)
            or not _SKILL_NAME.fullmatch(name)
            or len(name) > 64
            or type(version) is not int
            or (url is not None and type(size) is not int)
        ):
            raise ValueError("Invalid skill in the setup")
        return cls(
            skill_id, name, version, None if url is None else bucket_url(url), size
        )

    @property
    def installed(self) -> dict[str, object]:
        return {"skill_id": self.skill_id, "version": self.version}


def listed_skills(rows: object) -> list[ListedSkill]:
    if not isinstance(rows, list):
        raise ValueError("Expected a list of skills")
    skills = [ListedSkill.from_json(row) for row in rows]
    if len({skill.name for skill in skills}) != len(skills):
        raise ValueError("The setup lists a skill twice")
    return skills


def listed_secrets(rows: object) -> dict[str, str]:
    if not isinstance(rows, list):
        raise ValueError("Expected a list of secrets")
    secrets: dict[str, str] = {}
    for row in rows:
        name = row.get("name") if isinstance(row, dict) else None
        value = row.get("value") if isinstance(row, dict) else None
        if (
            not isinstance(name, str)
            or not _SECRET_NAME.fullmatch(name)
            or not isinstance(value, str)
            or name in secrets
        ):
            raise ValueError("Invalid secret in the setup")
        secrets[name] = value
    return secrets


def _check_path(name: str) -> None:
    path = name.removeprefix(SKILL_PREFIX)
    if "\\" in path or any(part in ("", ".", "..") for part in path.split("/")):
        raise SkillRefusedError(f"{name}: a path must be relative with / between parts")


def _skill_files(members: list[tarfile.TarInfo]) -> list[tarfile.TarInfo]:
    files: dict[str, tarfile.TarInfo] = {}
    for member in members:
        if not member.name.startswith(SKILL_PREFIX):
            continue
        _check_path(member.name)
        if member.issym() or member.islnk():
            raise SkillRefusedError(f"{member.name}: links are refused")
        if member.isdir():
            continue
        if not member.isfile():
            raise SkillRefusedError(f"{member.name}: only regular files are allowed")
        if member.name in files:
            raise SkillRefusedError(f"{member.name}: the member appears twice")
        files[member.name] = member
    for name in files:
        parent = name.rpartition("/")[0]
        while parent != SKILL_PREFIX.rstrip("/"):
            if parent in files:
                raise SkillRefusedError(f"{name}: {parent} is a file")
            parent = parent.rpartition("/")[0]
    return list(files.values())


def _read(tar: tarfile.TarFile, members: list[tarfile.TarInfo], name: str) -> bytes:
    member = next((m for m in reversed(members) if m.name == name), None)
    extracted = tar.extractfile(member) if member and member.isfile() else None
    if extracted is None:
        raise SkillRefusedError(f"{name}: the member is missing")
    return extracted.read()


def _check_manifest(content: bytes) -> tuple[object, object]:
    try:
        manifest = json.loads(content)
    except (ValueError, RecursionError):
        raise SkillRefusedError("manifest.json: not valid JSON") from None
    if not isinstance(manifest, dict):
        raise SkillRefusedError("manifest.json: not a JSON object")
    expected: dict[str, object] = {
        "artifact_type": "skill",
        "variant": "agent_skills",
        "version": None,
        "payload": {},
    }
    for field, value in expected.items():
        if field not in manifest or manifest[field] != value:
            raise SkillRefusedError(
                f"manifest.json: the {field} must be {json.dumps(value)}"
            )
    producer, tags = manifest.get("producer_name"), manifest.get("producer_tags")
    if not isinstance(producer, str) or not isinstance(tags, list):
        raise SkillRefusedError("manifest.json: invalid producer")
    tag = f"{producer}::skill:v{SKILL_REVISION}"
    revisions = [t for t in tags if isinstance(t, str) and t.startswith(tag[:-1])]
    if revisions != [tag]:
        raise SkillRefusedError(
            f"manifest.json: the producer_tags must hold only {tag}"
        )
    return manifest.get("name"), manifest.get("description")


def _front_matter(content: bytes) -> tuple[str, str]:
    try:
        lines = content.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise SkillRefusedError(f"{SKILL_MD}: the file must be UTF-8") from None
    ends = [i for i, line in enumerate(lines) if line.rstrip("\r") == "---"]
    if not ends or ends[0] != 0 or len(ends) < 2:
        raise SkillRefusedError(
            f"{SKILL_MD}: the front matter must be between --- lines"
        )
    try:
        front_matter = yaml.safe_load("\n".join(lines[1 : ends[1]]))
    except yaml.YAMLError:
        raise SkillRefusedError(
            f"{SKILL_MD}: the front matter is not valid YAML"
        ) from None
    if not isinstance(front_matter, dict):
        raise SkillRefusedError(f"{SKILL_MD}: the front matter must be a YAML mapping")
    name, description = front_matter.get("name"), front_matter.get("description")
    if not isinstance(name, str) or len(name) > 64 or not _SKILL_NAME.fullmatch(name):
        raise SkillRefusedError(f"{SKILL_MD}: the name allows only a-z 0-9 -")
    if (
        not isinstance(description, str)
        or len(description) > 1024
        or not description.strip()
    ):
        raise SkillRefusedError(
            f"{SKILL_MD}: the description must be 1 to 1024 characters"
        )
    return name, description


def install_skill(archive: Path, name: str, root: Path) -> None:
    """Check the whole skill artifact, then replace `root/name` with its folder."""
    try:
        with tarfile.open(archive, "r:") as tar:
            members = tar.getmembers()
            files = _skill_files(members)
            manifest = _check_manifest(_read(tar, members, "manifest.json"))
            front_matter = _front_matter(_read(tar, members, SKILL_MD))
            if manifest != front_matter:
                raise SkillRefusedError(
                    f"manifest.json: the name and description differ from {SKILL_MD}"
                )
            if front_matter[0] != name:
                raise SkillRefusedError(f"{SKILL_MD}: the skill is not named {name}")
            with TemporaryDirectory(dir=root, prefix=".incoming-") as temp:
                incoming = Path(temp) / name
                incoming.mkdir()
                for member in files:
                    path = incoming / member.name.removeprefix(SKILL_PREFIX)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    source = tar.extractfile(member)
                    assert source is not None
                    with path.open("xb") as target:
                        shutil.copyfileobj(source, target, CHUNK_SIZE)
                    path.chmod(0o755 if member.mode & 0o100 else 0o644)
                destination = root / name
                if destination.exists():
                    destination.rename(Path(temp) / "previous")
                incoming.rename(destination)
    except tarfile.TarError:
        raise SkillRefusedError("not an uncompressed tar archive") from None


async def _download(
    bucket: httpx2.AsyncClient, url: str, size: int, archive: Path
) -> None:
    received = 0
    try:
        async with bucket.stream("GET", url) as response:
            if not response.is_success:
                raise BucketUnavailableError(f"HTTP {response.status_code}")
            with archive.open("xb") as stream:
                async for chunk in response.aiter_raw(CHUNK_SIZE):
                    received += len(chunk)
                    if received > size:
                        raise SkillRefusedError("the file exceeds its recorded size")
                    stream.write(chunk)
    except httpx2.TransportError as exc:
        raise BucketUnavailableError(type(exc).__name__) from None
    if received != size:
        raise SkillRefusedError("the file is smaller than its recorded size")


class SkillStore:
    """Keeps the skill folders under `root` equal to the skills of the setup."""

    def __init__(self, root: Path) -> None:
        self.root = root
        # Versions that failed their check are not downloaded again.
        self.refused: set[tuple[str, int]] = set()

    def _installed(self) -> dict[str, object]:
        try:
            installed = json.loads((self.root / INSTALLED).read_text())
        except (FileNotFoundError, ValueError):
            return {}
        return installed if isinstance(installed, dict) else {}

    def _save(self, installed: dict[str, object]) -> None:
        pending = self.root / f"{INSTALLED}.pending"
        pending.write_text(json.dumps(installed))
        pending.replace(self.root / INSTALLED)

    def _clean(self, installed: dict[str, object], listed: set[str]) -> None:
        for path in self.root.iterdir():
            # Skill names never start with a dot; such entries are leftovers.
            leftover = path.name.startswith(".incoming-")
            if not leftover and (path.name in listed or path.name.startswith(".")):
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        for name in set(installed) - listed:
            del installed[name]

    async def sync(self, skills: list[ListedSkill]) -> tuple[dict[str, Path], bool]:
        """Install what is new or changed and remove what is gone. Returns the
        folders of the listed skills there are, and whether a download must be
        retried."""
        if not skills and not self.root.exists():
            return {}, False
        self.root.mkdir(mode=0o700, exist_ok=True)
        installed = self._installed()
        self._clean(installed, {skill.name for skill in skills})
        self._save(installed)
        retry = False
        async with httpx2.AsyncClient(trust_env=True) as bucket:
            for skill in skills:
                key = (skill.skill_id, skill.version)
                if (
                    skill.url is None
                    or skill.size is None
                    or key in self.refused
                    or (
                        installed.get(skill.name) == skill.installed
                        and (self.root / skill.name).is_dir()
                    )
                ):
                    continue
                try:
                    with TemporaryDirectory(dir=self.root, prefix=".incoming-") as temp:
                        archive = Path(temp) / "skill.luml"
                        await _download(bucket, skill.url, skill.size, archive)
                        await asyncio.to_thread(
                            install_skill, archive, skill.name, self.root
                        )
                except SkillRefusedError as exc:
                    self.refused.add(key)
                    logger.warning(
                        "Skill %s v%d refused: %s", skill.name, skill.version, exc
                    )
                    continue
                except (BucketUnavailableError, OSError) as exc:
                    retry = True
                    logger.warning(
                        "Skill %s v%d not downloaded: %s",
                        skill.name,
                        skill.version,
                        exc,
                    )
                    continue
                installed[skill.name] = skill.installed
                self._save(installed)
        folders = {
            skill.name: self.root / skill.name
            for skill in skills
            if (self.root / skill.name).is_dir()
        }
        return folders, retry

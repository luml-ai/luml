import asyncio
import hashlib
import logging
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID

import httpx2
from luml.artifacts.skill import SkillReference
from luml_prisma.client import WorkAccess
from luml_prisma.memory import bucket_url
from luml_prisma.skills import _download, install_skill
from pydantic import BaseModel, Field

from luml_session_runner.files import SKILL_STAGING_PREFIX

logger = logging.getLogger(__name__)


class Skill(BaseModel):
    id: UUID
    collection_id: UUID
    type: Literal["skill"]
    status: Literal["uploaded"]
    size: int = Field(gt=0)
    file_hash: str


async def install_skills(
    work: WorkAccess, ids: list[UUID], root: Path, agent_skills: dict[str, Path]
) -> None:
    if root.exists():
        root.chmod(0o500, follow_symlinks=False)
        return
    if not ids and not agent_skills:
        root.mkdir(mode=0o500)
        return
    with TemporaryDirectory(dir=root.parent, prefix=SKILL_STAGING_PREFIX) as temp:
        skills = Path(temp) / "skills"
        skills.mkdir()
        if ids:
            await download_skills(work, ids, Path(temp), skills)
        for name, folder in agent_skills.items():
            if not (skills / name).exists():
                await asyncio.to_thread(copy_agent_skill, name, folder, skills)
        skills.rename(root)
        root.chmod(0o500)


async def download_skills(
    work: WorkAccess, ids: list[UUID], temp: Path, skills: Path
) -> None:
    remaining = set(ids)
    params = {"types": "skill", "limit": "100"}
    async with work.orbit_client() as orbit, httpx2.AsyncClient() as bucket:
        while remaining:
            page = await orbit.get("artifacts", params=params)
            page.raise_for_status()
            rows = page.json()
            for item in rows["items"]:
                if UUID(item["id"]) not in remaining:
                    continue
                skill = Skill.model_validate(item)
                link = await orbit.get(
                    f"collections/{skill.collection_id}/artifacts/"
                    f"{skill.id}/download-url"
                )
                link.raise_for_status()
                archive = temp / skill.id.hex
                url = bucket_url(link.json()["url"])
                await _download(bucket, url, skill.size, archive)
                await asyncio.to_thread(unpack_skill, archive, skill, skills)
                remaining.remove(skill.id)
            if remaining and not rows["cursor"]:
                raise ValueError("Selected skill is unavailable")
            params["cursor"] = rows["cursor"]


def copy_agent_skill(name: str, folder: Path, root: Path) -> None:
    # The client's setup sync may replace or remove the folder during the copy.
    for attempt in range(2):
        try:
            shutil.copytree(folder, root / name)
        except OSError as exc:
            shutil.rmtree(root / name, ignore_errors=True)
            if attempt or not folder.is_dir():
                logger.warning("Agent skill %s not copied: %s", name, exc)
                return
        else:
            make_read_only(root / name)
            return


def unpack_skill(archive: Path, skill: Skill, root: Path) -> None:
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != skill.file_hash:
            raise ValueError("Skill checksum mismatch")
    name = SkillReference(str(archive)).check().name
    if (root / name).exists():
        raise ValueError("Duplicate skill name")
    install_skill(archive, name, root)
    make_read_only(root / name)


def make_read_only(folder: Path) -> None:
    for path in folder.rglob("*"):
        path.chmod(path.stat().st_mode & 0o500)
    folder.chmod(0o500)

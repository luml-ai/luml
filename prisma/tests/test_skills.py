import asyncio
import io
import json
import stat
import tarfile
from functools import partial
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

import httpx2
import pytest

from luml_prisma.harness import MockHarness
from luml_prisma.messages import MessageQueue
from luml_prisma.skills import (
    ListedSkill,
    SkillRefusedError,
    SkillStore,
    install_skill,
    listed_secrets,
)

SKILL_MD = (
    b"---\nname: feature-review\ndescription: Review a feature table\n---\n# Do\n"
)


def manifest(**changes: object) -> dict[str, object]:
    return {
        "artifact_type": "skill",
        "variant": "agent_skills",
        "name": "feature-review",
        "description": "Review a feature table",
        "version": None,
        "producer_name": "luml.ai",
        "producer_version": "0.7.0",
        "producer_tags": ["luml.ai::skill:v1"],
        "payload": {},
        **changes,
    }


def artifact(
    files: dict[str, bytes] | None = None,
    *,
    skill_md: bytes = SKILL_MD,
    manifest_json: dict[str, object] | None = None,
    executable: frozenset[str] = frozenset(),
    links: dict[str, str] | None = None,
    mode: Literal["w", "w:gz"] = "w",
) -> bytes:
    members = {
        "manifest.json": json.dumps(manifest_json or manifest()).encode(),
        "skill/SKILL.md": skill_md,
        **(files or {}),
    }
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode=mode) as tar:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o755 if name in executable else 0o644
            tar.addfile(info, io.BytesIO(content))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)
    return stream.getvalue()


def install(tmp_path: Path, data: bytes, name: str = "feature-review") -> Path:
    archive = tmp_path / "skill.luml"
    archive.write_bytes(data)
    root = tmp_path / "skills"
    root.mkdir(exist_ok=True)
    install_skill(archive, name, root)
    return root / name


def files_in(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (
            artifact(
                skill_md=SKILL_MD.replace(b"feature-review", b"Feature_Review"),
                manifest_json=manifest(name="Feature_Review"),
            ),
            "a-z 0-9 -",
        ),
        (artifact(links={"skill/latest": "SKILL.md"}), "links are refused"),
        (
            artifact(skill_md=SKILL_MD.replace(b"feature-review", b"feature-check")),
            "differ",
        ),
        (
            artifact(manifest_json=manifest(producer_tags=["luml.ai::skill:v2"])),
            "producer_tags",
        ),
        (artifact(manifest_json=manifest(variant="other")), "variant"),
        (artifact({"skill/../escape.md": b"x"}), "relative"),
        (artifact({"skill/a": b"x", "skill/a/b": b"y"}), "is a file"),
        (artifact(skill_md=b"name: feature-review\n"), "--- lines"),
        (
            artifact(skill_md=SKILL_MD.replace(b"Review a feature table", b"'  '")),
            "description",
        ),
        (artifact(mode="w:gz"), "uncompressed tar"),
    ],
    ids=[
        "name",
        "link",
        "manifest-differs",
        "unknown-revision",
        "variant",
        "parent-path",
        "file-as-folder",
        "no-front-matter",
        "blank-description",
        "compressed",
    ],
)
def test_refused_artifact_writes_nothing(
    tmp_path: Path, data: bytes, reason: str
) -> None:
    with pytest.raises(SkillRefusedError, match=reason):
        install(tmp_path, data)
    assert list((tmp_path / "skills").iterdir()) == []


def test_only_the_skill_folder_is_installed_with_files_as_they_are(
    tmp_path: Path,
) -> None:
    skill_md = (
        b"---\nname: feature-review\ndescription: Review a feature table\n"
        b"allowed-tools:\n  - Read\n  - Bash\nx-undocumented: {deep: [1, 2]}\n---\n"
    )
    large = bytes(range(256)) * (3 * 1024 * 4)
    data = artifact(
        {
            "meta-1.json": b"{}",
            "skill/assets/Logo final.png": large,
            "skill/scripts/run.sh": b"#!/bin/sh\n",
            "skill/.env.example": b"TOKEN=\n",
        },
        skill_md=skill_md,
        executable=frozenset({"skill/scripts/run.sh"}),
    )
    folder = install(tmp_path, data)
    assert files_in(folder) == {
        "SKILL.md": skill_md,
        "assets/Logo final.png": large,
        "scripts/run.sh": b"#!/bin/sh\n",
        ".env.example": b"TOKEN=\n",
    }
    assert (folder / "scripts/run.sh").stat().st_mode & stat.S_IXUSR
    assert not (folder / "SKILL.md").stat().st_mode & stat.S_IXUSR


def test_artifact_of_another_skill_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SkillRefusedError, match="not named sql-style"):
        install(tmp_path, artifact(), "sql-style")


def test_secrets_must_suit_an_environment_variable() -> None:
    assert listed_secrets([{"name": "_TOKEN_1", "value": ""}]) == {"_TOKEN_1": ""}
    for rows in (
        [{"name": "1TOKEN", "value": "v"}],
        [{"name": "TOKEN", "value": 1}],
        [{"name": "A", "value": "v"}, {"name": "A", "value": "w"}],
        {"name": "A", "value": "v"},
    ):
        with pytest.raises(ValueError, match="secret"):
            listed_secrets(rows)


def skill_row(version: int, data: bytes | None, name: str = "feature-review") -> dict:
    return {
        "skill_id": str(uuid5(NAMESPACE_URL, name)),
        "name": name,
        "version": version,
        "url": None if data is None else f"https://bucket.example/{name}/v{version}",
        "size": None if data is None else len(data),
    }


class Platform:
    """Serves a setup and the artifacts it points to."""

    def __init__(self) -> None:
        self.setup: dict[str, object] = {"role": "", "skills": [], "secrets": []}
        self.files: dict[str, bytes] = {}
        self.downloads: list[httpx2.Request] = []
        self.bucket_status = 200

    def publish(
        self, version: int, data: bytes | None, name: str = "feature-review"
    ) -> dict:
        row = skill_row(version, data, name)
        if data is not None:
            self.files[row["url"]] = data
        return row

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/setup":
            return httpx2.Response(200, json=self.setup)
        return httpx2.Response(204)

    def bucket(self, request: httpx2.Request) -> httpx2.Response:
        self.downloads.append(request)
        if self.bucket_status != 200:
            return httpx2.Response(self.bucket_status)
        return httpx2.Response(
            200, stream=httpx2.ByteStream(self.files[str(request.url)])
        )


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> Platform:
    served = Platform()
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        partial(httpx2.AsyncClient, transport=httpx2.MockTransport(served.bucket)),
    )
    return served


async def test_client_keeps_skills_equal_to_the_setup_and_hands_them_over(
    tmp_path: Path, platform: Platform
) -> None:
    harness = MockHarness("mock", {}, tmp_path / "memory")
    skills = tmp_path / "skills"
    v1 = artifact({"skill/notes.md": b"one"})
    v2 = artifact({"skill/notes.md": b"two"})
    other = artifact(
        skill_md=SKILL_MD.replace(b"feature-review", b"sql-style"),
        manifest_json=manifest(name="sql-style"),
    )
    async with httpx2.AsyncClient(
        base_url="https://platform.example",
        headers={"Authorization": "Bearer pair_secret"},
        transport=httpx2.MockTransport(platform.respond),
    ) as client:
        queue = MessageQueue(client, harness, 30)
        await queue.fetch_setup()
        assert not skills.exists()
        assert harness.skills == {}

        platform.setup["skills"] = [
            platform.publish(1, v1),
            platform.publish(1, other, "sql-style"),
        ]
        platform.setup["secrets"] = [{"name": "GITHUB_TOKEN", "value": "ghp-value"}]
        await queue.fetch_setup()
        assert harness.skills == {
            "feature-review": skills / "feature-review",
            "sql-style": skills / "sql-style",
        }
        assert files_in(skills / "feature-review")["notes.md"] == b"one"
        assert harness.secrets == {"GITHUB_TOKEN": "ghp-value"}
        assert harness.setup == {"role": ""}
        assert "ghp-value" not in repr(harness)
        assert all("Authorization" not in r.headers for r in platform.downloads)

        downloads = len(platform.downloads)
        await queue.fetch_setup()
        assert len(platform.downloads) == downloads

        platform.setup["skills"] = [platform.publish(2, v2)]
        platform.setup["secrets"] = []
        await queue.fetch_setup()
        assert harness.skills == {"feature-review": skills / "feature-review"}
        assert files_in(skills / "feature-review")["notes.md"] == b"two"
        assert not (skills / "sql-style").exists()
        assert harness.secrets == {}

        # A followed stage whose version was deleted: the agent keeps what it has.
        platform.setup["skills"] = [platform.publish(3, None)]
        await queue.fetch_setup()
        assert files_in(skills / "feature-review")["notes.md"] == b"two"
        assert harness.skills == {"feature-review": skills / "feature-review"}

        platform.setup["skills"] = []
        await queue.fetch_setup()
        assert harness.skills == {}
        assert sorted(path.name for path in skills.iterdir()) == [".installed.json"]
    for path in tmp_path.rglob("*"):
        assert not path.is_file() or b"ghp-value" not in path.read_bytes()


async def test_refused_skill_is_skipped_once_and_others_still_install(
    tmp_path: Path, platform: Platform
) -> None:
    store = SkillStore(tmp_path / "skills")
    mismatch = artifact(skill_md=SKILL_MD.replace(b"feature-review", b"feature-check"))
    good = artifact(
        skill_md=SKILL_MD.replace(b"feature-review", b"sql-style"),
        manifest_json=manifest(name="sql-style"),
    )
    listed = [
        ListedSkill.from_json(platform.publish(1, mismatch)),
        ListedSkill.from_json(platform.publish(1, good, "sql-style")),
    ]
    folders, retry = await store.sync(listed)
    assert (folders, retry) == ({"sql-style": tmp_path / "skills/sql-style"}, False)
    assert len(platform.downloads) == 2
    await store.sync(listed)
    assert len(platform.downloads) == 2


async def test_unavailable_bucket_keeps_the_version_and_retries_on_the_next_poll(
    tmp_path: Path, platform: Platform
) -> None:
    harness = MockHarness("mock", {}, tmp_path / "memory")
    platform.setup["skills"] = [platform.publish(1, artifact())]
    setups = 0

    def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal setups
        setups += request.url.path == "/setup"
        return platform.respond(request)

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example",
            transport=httpx2.MockTransport(respond),
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, harness, 30)
        await queue.fetch_setup()
        platform.bucket_status = 503
        platform.setup["skills"] = [platform.publish(2, artifact({"skill/new": b""}))]
        await queue.fetch_setup()
        assert queue.skills_pending
        assert harness.skills == {"feature-review": tmp_path / "skills/feature-review"}
        assert "new" not in files_in(tmp_path / "skills/feature-review")

        platform.bucket_status = 200
        await queue.poll(tasks)
        assert setups == 3
        assert not queue.skills_pending
        assert "new" in files_in(tmp_path / "skills/feature-review")
        await queue.poll(tasks)
        assert setups == 3


async def test_malformed_skills_or_secrets_in_the_setup_are_a_protocol_error(
    tmp_path: Path, platform: Platform
) -> None:
    harness = MockHarness("mock", {}, tmp_path / "memory")
    async with httpx2.AsyncClient(
        base_url="https://platform.example",
        transport=httpx2.MockTransport(platform.respond),
    ) as client:
        queue = MessageQueue(client, harness, 30)
        setups: list[dict[str, object]] = [
            {
                "skills": [
                    {"name": "../escape", "skill_id": "a", "version": 1, "url": None}
                ]
            },
            {"skills": [{**skill_row(1, b"x"), "url": "file:///etc/passwd"}]},
            {"secrets": [{"name": "NO-DASH", "value": "v"}]},
        ]
        for setup in setups:
            platform.setup = setup
            with pytest.raises(httpx2.RemoteProtocolError):
                await queue.fetch_setup()
    assert harness.setup == {}

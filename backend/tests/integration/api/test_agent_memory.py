import asyncio
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4
from xml.etree import ElementTree

import pytest
import uvicorn
from fastapi import FastAPI, Request, Response
from httpx2 import AsyncClient
from luml.api import agent_memory
from luml.clients.base_storage_client import BaseStorageClient
from luml.constants import MAX_FILE_SIZE_BYTES, USE_MULTIPART_BYTES
from luml.infra.encryption import encrypt
from luml.models import AgentCheckpointOrm, AgentOrm, BucketSecretOrm
from luml.repositories.agent_memory import AgentMemoryRepository
from luml.repositories.users import UserRepository
from luml.schemas.bucket_secrets import BucketType
from luml.schemas.organization import OrgRole
from luml.schemas.user import CreateUser
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.api import test_agents
from tests.support.relays import add_organization_user
from tests.support.seeds import OrganizationFixtureData

app = test_agents.app
client = test_agents.client
live_platform = test_agents.live_platform
payload = test_agents.payload
type MemoryAgent = tuple[str, str, dict[str, str]]


@pytest.fixture
async def memory_agent(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> MemoryAgent:
    org = seeded_organization
    monkeypatch.setattr(agent_memory, "memory", AgentMemoryRepository(org.engine))
    agents = f"/v1/organizations/{org.organization.id}/agents"
    body = (await client.post(agents, json=payload)).json()
    return (
        f"{agents}/{body['agent']['id']}",
        body["pairing_key"],
        {"Authorization": f"Bearer {body['pairing_key']}"},
    )


async def test_memory_permissions_capability_and_lifecycle(
    client: AsyncClient,
    memory_agent: MemoryAgent,
    seeded_organization: OrganizationFixtureData,
    new_user: CreateUser,
) -> None:
    profile, _, worker = memory_agent
    memory = profile + "/memory"
    checkpoint = str(uuid4())
    operations = [
        ("PUT", memory, {"schedule": "weekly"}),
        ("POST", memory + "/backup", {}),
        ("POST", f"{memory}/{checkpoint}/restore", {}),
    ]
    data = seeded_organization
    member_id = await add_organization_user(data, new_user, OrgRole.MEMBER)
    member = await UserRepository(data.engine).get_user_by_id(member_id)
    assert member is not None
    for method, path, body in [("GET", memory, {}), *operations]:
        response = await client.request(
            method, path, json=body, headers=test_agents._headers(member)
        )
        assert response.status_code == 403
    for capabilities in (None, {}, {"memory": {"version": 2}}):
        if capabilities is not None:
            response = await client.post(
                "/agents/v1/pair",
                headers=worker,
                json={**test_agents.MOCK_DECLARATION, "capabilities": capabilities},
            )
            assert response.is_success
        for method, path, body in operations:
            assert (await client.request(method, path, json=body)).status_code == 409
        assert (
            await client.post(
                f"/agents/v1/memory/{checkpoint}/transfer", headers=worker
            )
        ).status_code == 409
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    assert (await client.put(memory, json={"schedule": "hourly"})).status_code == 422
    assert (
        await client.post(f"{memory}/{checkpoint}/restore", json={})
    ).status_code == 404
    assert (await client.post(profile + "/retire")).is_success
    assert (await client.get(memory)).json()["schedule"] is None
    for method, path, body in operations:
        assert (await client.request(method, path, json=body)).status_code == 409


async def make_backup_due(engine: AsyncEngine, agent_id: UUID) -> None:
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == agent_id)
            .values(next_backup_at=datetime.now(UTC) - timedelta(seconds=1))
        )


async def test_checkpoint_history_mismatch_and_cancelled_operations(
    client: AsyncClient,
    memory_agent: MemoryAgent,
    engine: AsyncEngine,
) -> None:
    profile, _, worker = memory_agent
    agent_id = UUID(profile.rsplit("/", 1)[1])
    memory = profile + "/memory"
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    assert (await client.get(memory)).json()["schedule"] == "daily"
    assert (await client.put(memory, json={"schedule": "weekly"})).is_success
    ids = []
    for size in (5, 6, 7):
        await make_backup_due(engine, agent_id)
        assert (await client.post(memory + "/backup")).status_code == 409
        [message] = (await client.post("/agents/v1/poll", headers=worker)).json()
        ids.append(message["id"])
        transfer = f"/agents/v1/memory/{ids[-1]}"
        grants = []
        for digest in ("a" * 64, "b" * 64):
            response = await client.post(
                transfer + "/transfer",
                headers=worker,
                json={"size": size, "sha256": digest},
            )
            assert response.is_success
            assert response.headers["Cache-Control"] == "no-store"
            grants.append(response.json()["url"])
        assert grants[0] != grants[1]
        for _ in range(2):
            assert (
                await client.put(
                    transfer + "/checkpoint",
                    headers=worker,
                    json={"size": size, "sha256": "a" * 64},
                )
            ).is_success
        for mismatch in ({"size": size + 1}, {"sha256": "b" * 64}):
            conflict = await client.put(
                transfer + "/checkpoint",
                headers=worker,
                json={"size": size, "sha256": "a" * 64, **mismatch},
            )
            assert conflict.status_code == 409
        assert (
            await client.post(transfer + "/transfer", headers=worker)
        ).status_code == 204
        assert (
            await client.post(
                f"/agents/v1/messages/{ids[-1]}/confirm",
                headers=worker,
                json={"status": "done"},
            )
        ).is_success
    path = f"{memory}/{ids[0]}/restore"
    assert (await client.post(path, json={})).is_success
    replacement = (await client.post(profile + "/re-pair")).json()
    assert (await client.get(memory)).json()["schedule"] is None
    assert (await client.post("/agents/v1/poll", headers=worker)).status_code == 401
    worker = {"Authorization": f"Bearer {replacement['pairing_key']}"}
    await client.post(
        "/agents/v1/pair",
        headers=worker,
        json={**test_agents.MOCK_DECLARATION, "harness": "other"},
    )
    assert (await client.post("/agents/v1/poll", headers=worker)).status_code == 204
    checkpoints = (await client.get(memory)).json()["checkpoints"]
    assert [row["id"] for row in checkpoints] == ids[::-1]
    assert all(
        row["possibly_incompatible"] and row["harness"] == "mock" for row in checkpoints
    )
    assert (await client.post(path, json={})).status_code == 409
    assert (
        await client.post(path, json={"confirmed_harness": "mock"})
    ).status_code == 409
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == agent_id)
            .values(last_seen_at=datetime.now(UTC) - timedelta(minutes=5))
        )
    confirmation = {"confirmed_harness": "other"}
    assert (await client.post(path, json=confirmation)).status_code == 409
    await client.post("/agents/v1/poll", headers=worker)
    assert (await client.post(path, json=confirmation)).status_code == 202
    [restore] = (await client.post("/agents/v1/poll", headers=worker)).json()
    await client.post(
        f"/agents/v1/messages/{restore['id']}/confirm",
        headers=worker,
        json={"status": "failed", "reason": "Bucket unavailable"},
    )
    assert (await client.get(memory)).json()["error"] == "bucket_unavailable"
    assert (await client.post(path, json=confirmation)).status_code == 409
    await make_backup_due(engine, agent_id)
    [attempt] = (await client.post("/agents/v1/poll", headers=worker)).json()
    await client.post(
        f"/agents/v1/messages/{attempt['id']}/confirm",
        headers=worker,
        json={"status": "failed", "reason": "Bucket refused the checkpoint upload"},
    )
    assert (await client.get(memory)).json()["error"] == "backup_failed"
    assert (await client.post(memory + "/backup")).is_success
    [backup] = (await client.post("/agents/v1/poll", headers=worker)).json()
    assert (await client.put(memory, json={"schedule": None})).is_success
    assert (await client.post("/agents/v1/poll", headers=worker)).status_code == 204
    assert (
        await client.post(f"/agents/v1/memory/{backup['id']}/transfer", headers=worker)
    ).status_code == 404
    assert (await client.post(memory + "/backup")).status_code == 409


async def test_multipart_signing_is_bound_to_the_pending_backup(
    client: AsyncClient, memory_agent: MemoryAgent, engine: AsyncEngine
) -> None:
    profile, _, worker = memory_agent
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    agent_id = UUID(profile.rsplit("/", 1)[1])
    await make_backup_due(engine, agent_id)
    [message] = (await client.post("/agents/v1/poll", headers=worker)).json()
    path = f"/agents/v1/memory/{message['id']}"
    receipt = {"size": USE_MULTIPART_BYTES + 1, "sha256": "a" * 64}
    for invalid in (
        {},
        receipt | {"size": 0},
        receipt | {"size": MAX_FILE_SIZE_BYTES + 1},
        receipt | {"sha256": "../invalid"},
        receipt | {"upload_id": ""},
        receipt | {"upload_id": "id", "size": USE_MULTIPART_BYTES},
        receipt | {"bucket_location": "other"},
    ):
        response = await client.post(path + "/transfer", headers=worker, json=invalid)
        assert response.status_code == 422
    grant = await client.post(path + "/transfer", headers=worker, json=receipt)
    assert grant.json()["multipart"] is True
    key = f"agent-memory/{agent_id}/{message['id']}/{'a' * 64}"
    assert urlsplit(grant.json()["url"]).path.endswith(key)
    assert "uploads=" in grant.json()["url"]
    multipart = {**receipt, "upload_id": "id"}
    response = await client.post(path + "/transfer", headers=worker, json=multipart)
    assert response.headers["Cache-Control"] == "no-store"
    details = response.json()
    assert len(details["parts"]) > 1
    for url in [details["complete_url"], *(p["url"] for p in details["parts"])]:
        assert urlsplit(url).path.endswith(key)
        assert "uploadId=id" in url
    assert (await client.post(profile + "/re-pair")).is_success
    assert (
        await client.post(path + "/transfer", headers=worker, json=multipart)
    ).status_code == 401
    assert (
        await client.put(path + "/checkpoint", headers=worker, json=receipt)
    ).status_code == 401
    assert not (await client.get(profile + "/memory")).json()["checkpoints"]


@dataclass
class CheckpointBucket:
    provider: BucketType
    multipart: bool
    objects: dict[str, bytes] = field(default_factory=dict)
    uploads: list[str] = field(default_factory=list)
    downloads: list[str] = field(default_factory=list)
    blocks: dict[str, bytes] = field(default_factory=dict)

    async def object_store(self, key: str, request: Request) -> Response:
        azure = self.provider == BucketType.AZURE
        query = request.query_params
        assert "Authorization" not in request.headers
        assert query.get("sig" if azure else "X-Amz-Signature")
        if request.method == "GET":
            self.downloads.append(key)
            return Response(self.objects[key])
        if request.method == "POST" and "uploads" in query:
            assert self.multipart
            assert not azure
            return Response(
                '<InitiateMultipartUploadResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                "<UploadId>upload</UploadId></InitiateMultipartUploadResult>"
            )
        if request.method == "POST" or query.get("comp") == "blocklist":
            assert self.multipart
            root = ElementTree.fromstring(await request.body())
            if azure:
                assert root.tag == "BlockList"
                order = [node.text for node in root.findall("Latest")]
            else:
                assert query["uploadId"] == "upload"
                assert root.tag == "CompleteMultipartUpload"
                order = [part.findtext("PartNumber") for part in root.findall("Part")]
                assert [part.findtext("ETag") for part in root.findall("Part")] == [
                    f'"etag-{number}"' for number in order
                ]
            self.objects[key] = b"".join(
                self.blocks.pop(block) for block in order if block
            )
            assert not self.blocks
            if azure:
                return Response(status_code=201)
            return Response(
                ' \r\n<?xml version="1.0" encoding="UTF-8"?>'
                "<CompleteMultipartUploadResult><ETag>final</ETag></CompleteMultipartUploadResult>"
            )
        assert request.method == "PUT"
        self.uploads.append(str(request.url))
        body = await request.body()
        if self.multipart:
            if not azure:
                assert query["uploadId"] == "upload"
            part = query["blockid" if azure else "partNumber"]
            self.blocks[part] = body
            return Response(headers={"ETag": f'"etag-{part}"'})
        if azure:
            assert request.headers["x-ms-blob-type"] == "BlockBlob"
        self.objects[key] = body
        return Response(status_code=201)


@pytest.fixture
def checkpoint_bucket(provider: BucketType, multipart: bool) -> CheckpointBucket:
    return CheckpointBucket(provider, multipart)


@pytest.mark.parametrize("multipart", [False, True])
@pytest.mark.parametrize("provider", [BucketType.S3, BucketType.AZURE])
async def test_scheduled_backup_and_restore_transfer_only_between_client_and_bucket(
    provider: BucketType,
    multipart: bool,
    monkeypatch: pytest.MonkeyPatch,
    checkpoint_bucket: CheckpointBucket,
    live_platform: tuple[str, asyncio.Event],
    memory_agent: MemoryAgent,
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    tmp_path: Path,
) -> None:
    profile, key, _ = memory_agent
    platform, polled = live_platform
    agent_id = UUID(profile.rsplit("/", 1)[1])
    bucket = FastAPI()
    bucket.api_route("/{key:path}", methods=["PUT", "POST", "GET", "HEAD", "DELETE"])(
        checkpoint_bucket.object_store
    )
    objects, uploads, downloads = (
        checkpoint_bucket.objects,
        checkpoint_bucket.uploads,
        checkpoint_bucket.downloads,
    )
    data = seeded_organization
    memory = tmp_path / "memory"
    (memory / "nested").mkdir(parents=True)
    (memory / "nested" / "note").write_text("remember this")
    (memory / "empty").mkdir()
    if multipart:
        monkeypatch.setattr(
            "luml.clients.base_storage_client.USE_MULTIPART_BYTES", 1024
        )
        monkeypatch.setattr(
            BaseStorageClient,
            "_calculate_optimal_chunk_size",
            staticmethod(lambda _: 1024),
        )
        (memory / "large").write_bytes(b"m" * 2048)
    async with test_agents.live_server(
        uvicorn.Config(bucket, log_config=None)
    ) as bucket_url:
        endpoint = bucket_url.removeprefix("http://")
        if provider == BucketType.AZURE:
            clock = Mock(wraps=datetime)
            clock.now.return_value = datetime(2026, 1, 1, tzinfo=UTC)
            monkeypatch.setattr("luml.clients.azure_storage_client.datetime", clock)
            endpoint = encrypt(
                f"AccountName=checkpointtest;AccountKey=dGVzdA==;BlobEndpoint={bucket_url}"
            )
        async with AsyncSession(data.engine) as session, session.begin():
            await session.execute(
                update(BucketSecretOrm)
                .where(BucketSecretOrm.id == data.bucket_secret.id)
                .values(
                    type=provider,
                    endpoint=endpoint,
                    secure=False,
                    access_key=encrypt("test-access"),
                    secret_key=encrypt("test-secret"),
                )
            )
        async with (
            asyncio.timeout(30),
            test_agents.live_mock_agent(platform, tmp_path, key, "0.05"),
        ):
            await polled.wait()
            assert (
                await client.put(profile + "/memory", json={"schedule": "weekly"})
            ).is_success
            async with AsyncSession(data.engine) as session, session.begin():
                agent = await session.get(AgentOrm, agent_id)
                assert agent is not None
                assert agent.next_backup_at is not None
                assert agent.next_backup_at > datetime.now(UTC) + timedelta(days=6)
                agent.next_backup_at = datetime.now(UTC) - timedelta(seconds=1)
            while True:
                state = (await client.get(profile + "/memory")).json()
                assert state["error"] is None
                if state["checkpoints"] and not state["pending"]:
                    break
                await asyncio.sleep(0.05)
            [checkpoint] = state["checkpoints"]
            assert len(uploads) > 1 if multipart else len(uploads) == 1
            assert not downloads
            [archive] = objects
            assert checkpoint["size"] == len(objects[archive])
            assert all(urlsplit(url).path == f"/{archive}" for url in uploads)
        restore_path = f"{profile}/memory/{checkpoint['id']}/restore"

        async def restore_and_wait() -> str | None:
            assert (await client.post(restore_path, json={})).is_success
            while (state := (await client.get(profile + "/memory")).json())["pending"]:
                await asyncio.sleep(0.05)
            return state["error"]

        assert (await client.post(restore_path, json={})).is_success
        worker = {"Authorization": f"Bearer {key}"}
        [pending] = (await client.post("/agents/v1/poll", headers=worker)).json()
        grant = (
            await client.post(
                f"/agents/v1/memory/{pending['id']}/transfer", headers=worker
            )
        ).json()["url"]
        expiry = parse_qs(urlsplit(grant).query)
        if provider == BucketType.AZURE:
            assert expiry["se"] == ["2026-01-01T00:15:00Z"]
            assert expiry["sp"] == ["r"]
        else:
            assert expiry["X-Amz-Expires"] == ["900"]
        new_key = (await client.post(profile + "/re-pair")).json()["pairing_key"]
        assert (
            await client.post(
                f"/agents/v1/memory/{pending['id']}/transfer", headers=worker
            )
        ).status_code == 401
        async with AsyncClient(trust_env=False) as former_machine:
            assert (await former_machine.get(grant)).content == objects[archive]
        replacement = tmp_path / "replacement"
        shutil.copytree(memory, replacement / "memory")
        memory = replacement / "memory"
        polled.clear()
        async with (
            asyncio.timeout(30),
            test_agents.live_mock_agent(platform, replacement, new_key, "0.05"),
        ):
            await polled.wait()
            (memory / "nested" / "note").write_text("changed")
            (memory / "empty").rmdir()
            (memory / "later").touch()
            (memory / "large").unlink(missing_ok=True)
            assert await restore_and_wait() is None
            assert (memory / "nested" / "note").read_text() == "remember this"
            assert (memory / "empty").is_dir()
            assert not (memory / "later").exists()
            if multipart:
                assert (memory / "large").read_bytes() == b"m" * 2048
            else:
                (memory / "nested" / "note").write_text("keep this")
                async with AsyncClient(trust_env=False) as uploader:
                    changed = objects[archive].replace(
                        b"remember this", b"altered bytes"
                    )
                    assert changed != objects[archive]
                    headers = (
                        {"x-ms-blob-type": "BlockBlob"}
                        if provider == BucketType.AZURE
                        else {}
                    )
                    overwritten = await uploader.put(
                        uploads[0], content=changed, headers=headers
                    )
                    assert overwritten.is_success
                assert await restore_and_wait() == "restore_failed"
                assert (memory / "nested" / "note").read_text() == "keep this"
        assert (await client.delete(profile)).is_success
        assert downloads == [archive] * (2 if multipart else 3)
        assert list(objects) == [archive]


@pytest.mark.parametrize("action", ["confirm", "re-pair", "retire", "delete"])
async def test_ending_restore_does_not_need_the_bucket(
    action: str,
    client: AsyncClient,
    memory_agent: MemoryAgent,
    engine: AsyncEngine,
) -> None:
    profile, _, worker = memory_agent
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    agent_id = UUID(profile.rsplit("/", 1)[1])
    checkpoint_id = uuid4()
    size = MAX_FILE_SIZE_BYTES + 1
    async with AsyncSession(engine) as session, session.begin():
        session.add(
            AgentCheckpointOrm(
                id=checkpoint_id,
                agent_id=agent_id,
                size=size,
                sha256="a" * 64,
                harness="mock",
            )
        )
    restore = f"{profile}/memory/{checkpoint_id}/restore"
    assert (await client.post(restore, json={})).is_success
    [message] = (await client.post("/agents/v1/poll", headers=worker)).json()
    transfer = await client.post(
        f"/agents/v1/memory/{message['id']}/transfer", headers=worker
    )
    details = transfer.json()
    assert details["receipt"] == {"size": size, "sha256": "a" * 64}
    assert urlsplit(details["url"]).path.endswith(
        f"/agent-memory/{agent_id}/{checkpoint_id}/{'a' * 64}"
    )
    if action == "confirm":
        assert (
            await client.post(
                f"/agents/v1/messages/{message['id']}/confirm",
                headers=worker,
                json={"status": "done"},
            )
        ).is_success
        assert (await client.get(profile + "/memory")).json()["pending"] is False
        assert (await client.post(restore, json={})).is_success
        return
    if action == "delete":
        assert (await client.delete(profile)).status_code == 204
    else:
        assert (await client.post(f"{profile}/{action}")).is_success
    assert (await client.post("/agents/v1/poll", headers=worker)).status_code == 401
    async with AsyncSession(engine) as session:
        agent = await session.get(AgentOrm, agent_id)
        assert agent is None or agent.memory_message_id is None


async def test_bucket_outage_stays_visible_and_backup_is_retried_soon(
    client: AsyncClient,
    memory_agent: MemoryAgent,
    engine: AsyncEngine,
) -> None:
    profile, _, worker = memory_agent
    memory = profile + "/memory"
    agent_id = UUID(profile.rsplit("/", 1)[1])
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    assert (await client.put(memory, json={"schedule": "weekly"})).is_success
    await make_backup_due(engine, agent_id)
    [failed] = (await client.post("/agents/v1/poll", headers=worker)).json()
    await client.post(
        f"/agents/v1/messages/{failed['id']}/confirm",
        headers=worker,
        json={"status": "failed", "reason": "Bucket unavailable"},
    )
    async with AsyncSession(engine) as session, session.begin():
        agent = await session.get(AgentOrm, agent_id)
        assert agent is not None
        assert agent.next_backup_at is not None
        assert agent.next_backup_at - datetime.now(UTC) <= timedelta(minutes=15)
        agent.memory_error_at = datetime.now(UTC) - timedelta(hours=1)
    assert (await client.get(memory)).json()["error"] == "bucket_unavailable"
    assert (await client.post(memory + "/backup")).status_code == 409
    await make_backup_due(engine, agent_id)
    [retry] = (await client.post("/agents/v1/poll", headers=worker)).json()
    state = (await client.get(memory)).json()
    assert (state["pending"], state["error"]) == (True, "bucket_unavailable")
    async with AsyncSession(engine) as session, session.begin():
        session.add(
            AgentCheckpointOrm(
                id=UUID(retry["id"]),
                agent_id=agent_id,
                size=1,
                sha256="a" * 64,
                harness="mock",
            )
        )
    await client.post(
        f"/agents/v1/messages/{retry['id']}/confirm",
        headers=worker,
        json={"status": "done"},
    )
    assert (await client.get(memory)).json()["error"] is None


async def test_changing_the_backup_setting_clears_a_bucket_outage(
    client: AsyncClient,
    memory_agent: MemoryAgent,
    engine: AsyncEngine,
) -> None:
    profile, _, worker = memory_agent
    memory = profile + "/memory"
    agent_id = UUID(profile.rsplit("/", 1)[1])
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    checkpoint_id = uuid4()
    async with AsyncSession(engine) as session, session.begin():
        session.add(
            AgentCheckpointOrm(
                id=checkpoint_id,
                agent_id=agent_id,
                size=1,
                sha256="a" * 64,
                harness="mock",
            )
        )
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == agent_id)
            .values(
                memory_error="bucket_unavailable",
                memory_error_at=datetime.now(UTC) - timedelta(minutes=2),
            )
        )
    restore = f"{memory}/{checkpoint_id}/restore"
    assert (await client.post(restore, json={})).status_code == 202
    assert (await client.get(memory)).json()["error"] == "bucket_unavailable"
    assert (await client.put(memory, json={"schedule": "weekly"})).is_success
    assert (await client.get(memory)).json()["error"] is None

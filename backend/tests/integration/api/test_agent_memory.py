import asyncio
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import Mock
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from xml.etree import ElementTree

import pytest
import uvicorn
from fastapi import FastAPI, Request, Response
from httpx2 import AsyncClient
from luml.api import agent_memory
from luml.clients.s3_storage_client import S3Client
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish = Mock()
    monkeypatch.setattr(S3Client, "copy_object", publish)
    monkeypatch.setattr(S3Client, "delete_object", Mock())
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
        if len(ids) == 1:
            publish.side_effect = OSError("Bucket unavailable")
            failed = await client.put(
                transfer + "/checkpoint",
                headers=worker,
                json={"size": size, "sha256": "a" * 64},
            )
            assert failed.status_code == 503
            assert not (await client.get(memory)).json()["checkpoints"]
            publish.side_effect = None
        for _ in range(2):
            assert (
                await client.put(
                    transfer + "/checkpoint",
                    headers=worker,
                    json={"size": size, "sha256": "a" * 64},
                )
            ).is_success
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


@pytest.mark.parametrize("restore", [False, True])
async def test_repair_during_checkpoint_copy_preserves_queue_access(
    restore: bool,
    client: AsyncClient,
    memory_agent: MemoryAgent,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile, _, worker = memory_agent
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    agent_id = UUID(profile.rsplit("/", 1)[1])
    checkpoint_id = uuid4()
    if restore:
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
        assert (
            await client.post(f"{profile}/memory/{checkpoint_id}/restore", json={})
        ).is_success
    else:
        await make_backup_due(engine, agent_id)
    [message] = (await client.post("/agents/v1/poll", headers=worker)).json()
    copying, finish = asyncio.Event(), Event()
    loop = asyncio.get_running_loop()

    def copy_object(storage: S3Client, source: str, destination: str) -> None:
        loop.call_soon_threadsafe(copying.set)
        assert finish.wait(10)

    monkeypatch.setattr(S3Client, "copy_object", copy_object)
    monkeypatch.setattr(S3Client, "delete_object", Mock())
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        path = f"/agents/v1/memory/{message['id']}"
        transfer = tasks.create_task(
            client.post(path + "/transfer", headers=worker)
            if restore
            else client.put(
                path + "/checkpoint",
                headers=worker,
                json={"size": 1, "sha256": "a" * 64},
            )
        )
        try:
            await copying.wait()
            assert (await client.post("/agents/v1/poll", headers=worker)).is_success
            assert (await client.post(profile + "/re-pair")).is_success
        finally:
            finish.set()
    assert transfer.result().status_code == 401
    checkpoints = (await client.get(profile + "/memory")).json()["checkpoints"]
    assert [row["id"] for row in checkpoints] == (
        [str(checkpoint_id)] if restore else []
    )


@dataclass
class CheckpointBucket:
    provider: BucketType
    multipart: bool
    objects: dict[str, bytes] = field(default_factory=dict)
    uploads: list[str] = field(default_factory=list)
    downloads: list[str] = field(default_factory=list)
    blocks: dict[str, bytes] = field(default_factory=dict)

    async def direct_transfer(self, key: str, request: Request) -> Response:
        assert "Authorization" not in request.headers
        if request.method == "PUT":
            self.uploads.append(key)
            body = await request.body()
            if self.multipart and len(body) > 5 * 1024**2:
                return Response(status_code=413)
            self.objects[key] = body
            return Response(status_code=200)
        assert request.method == "GET"
        if key not in self.objects:
            return Response(status_code=404)
        self.downloads.append(key)
        return Response(self.objects[key])

    async def object_store(self, key: str, request: Request) -> Response:
        signature = "sig" if self.provider == BucketType.AZURE else "X-Amz-Signature"
        if request.query_params.get(signature):
            return await self.direct_transfer(key, request)

        assert request.headers["Authorization"].startswith(
            ("AWS4-HMAC-SHA256 ", "SharedKey ")
        )
        query = request.query_params
        if request.method == "POST" and "uploads" in query:
            return Response(
                "<InitiateMultipartUploadResult><UploadId>upload</UploadId></InitiateMultipartUploadResult>"
            )
        if request.method == "POST" or query.get("comp") == "blocklist":
            root = ElementTree.fromstring(await request.body())
            order = [
                node.text
                for node in root.iter()
                if node.tag.rsplit("}", 1)[-1] in {"Latest", "PartNumber"}
            ]
            self.objects[key] = b"".join(
                self.blocks.pop(block) for block in order if block
            )
            return (
                Response(status_code=201)
                if self.provider == BucketType.AZURE
                else Response(
                    "<CompleteMultipartUploadResult><ETag>copied</ETag></CompleteMultipartUploadResult>"
                )
            )
        assert not await request.body()
        if request.method == "HEAD":
            if key not in self.objects:
                return Response(status_code=404)
            return Response(headers={"Content-Length": str(len(self.objects[key]))})
        if request.method == "DELETE":
            self.objects.pop(key, None)
            return Response(
                status_code=202 if self.provider == BucketType.AZURE else 204
            )
        assert request.method == "PUT"
        return self.copy_source(key, request)

    def copy_source(self, key: str, request: Request) -> Response:
        azure = self.provider == BucketType.AZURE
        source_header = "x-ms-copy-source" if azure else "x-amz-copy-source"
        source = urlsplit(request.headers[source_header]).path.lstrip("/")
        byte_range = request.headers.get(
            "x-ms-source-range" if azure else "x-amz-copy-source-range"
        )
        if byte_range:
            start, end = map(int, byte_range.removeprefix("bytes=").split("-"))
            block = request.query_params["blockid" if azure else "partNumber"]
            self.blocks[block] = self.objects[source][start : end + 1]
        else:
            self.objects[key] = self.objects[source]
        if azure:
            return Response(status_code=201)
        return Response(
            "<CopyObjectResult><ETag>copied</ETag>"
            "<LastModified>2026-01-01T00:00:00.000Z</LastModified></CopyObjectResult>",
            media_type="application/xml",
        )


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
            "luml.repositories.agent_memory.USE_MULTIPART_BYTES", 5 * 1024**2
        )
        (memory / "large").write_bytes(b"m" * (5 * 1024**2))
    async with test_agents.live_server(
        uvicorn.Config(bucket, log_config=None)
    ) as bucket_url:
        endpoint = bucket_url.removeprefix("http://")
        if provider == BucketType.AZURE:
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
            assert checkpoint["size"] == len(next(iter(objects.values())))
        assert (
            await client.post(f"{profile}/memory/{checkpoint['id']}/restore", json={})
        ).is_success
        worker = {"Authorization": f"Bearer {key}"}
        [pending] = (await client.post("/agents/v1/poll", headers=worker)).json()
        grant = (
            await client.post(
                f"/agents/v1/memory/{pending['id']}/transfer", headers=worker
            )
        ).json()["url"]
        new_key = (await client.post(profile + "/re-pair")).json()["pairing_key"]
        async with AsyncClient(trust_env=False) as former_machine:
            assert (await former_machine.get(grant)).status_code == 404
        # A write under the old upload grant can affect only its original object.
        objects[uploads[0]] = b"late upload"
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
            assert (
                await client.post(
                    f"{profile}/memory/{checkpoint['id']}/restore", json={}
                )
            ).is_success
            while (state := (await client.get(profile + "/memory")).json())["pending"]:
                await asyncio.sleep(0.05)
            assert state["error"] is None
            assert (memory / "nested" / "note").read_text() == "remember this"
            assert (memory / "empty").is_dir()
            assert not (memory / "later").exists()
            if multipart:
                assert (memory / "large").read_bytes() == b"m" * (5 * 1024**2)
        assert (await client.delete(profile)).is_success
        assert len(downloads) == 1
        assert downloads[0] != uploads[0]
        assert downloads[0] not in objects
        assert any(len(content) == checkpoint["size"] for content in objects.values())


@pytest.mark.parametrize("action", ["confirm", "re-pair", "retire", "delete"])
async def test_granted_restore_cleanup_does_not_need_the_bucket(
    action: str,
    client: AsyncClient,
    memory_agent: MemoryAgent,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile, _, worker = memory_agent
    await client.post(
        "/agents/v1/pair", headers=worker, json=test_agents.MOCK_DECLARATION
    )
    agent_id = UUID(profile.rsplit("/", 1)[1])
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
    monkeypatch.setattr(S3Client, "copy_object", Mock())
    restore = f"{profile}/memory/{checkpoint_id}/restore"
    assert (await client.post(restore, json={})).is_success
    [message] = (await client.post("/agents/v1/poll", headers=worker)).json()
    assert (
        await client.post(f"/agents/v1/memory/{message['id']}/transfer", headers=worker)
    ).is_success
    monkeypatch.setattr(
        S3Client, "delete_object", Mock(side_effect=OSError("Access denied"))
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

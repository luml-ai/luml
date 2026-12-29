import asyncio
import hashlib
import io
import json
import tarfile
from uuid import UUID

import httpx2

from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message
from luml_prisma.version import __version__


async def handle(harness: MockHarness, message: Message) -> None:
    receipt = harness.memory / str(message.id)
    receipt.write_text(f"{harness.setup['name']}{message.content['text']}")


async def read_role(harness: MockHarness, message: Message) -> None:
    role = harness.setup["role"]
    assert isinstance(role, str)
    (harness.memory / str(message.id)).write_text(role, encoding="utf-8")


async def hold_work(harness: MockHarness, message: Message) -> None:
    (harness.memory / "started").touch()
    while not (harness.memory / "release").exists():
        await asyncio.sleep(0.02)
    (harness.memory / str(message.id)).write_text(__version__, encoding="utf-8")


async def create_artifact(harness: MockHarness, message: Message) -> None:
    assert harness.open_work is not None
    content = message.content
    work = await harness.open_work(UUID(str(content["work_id"])))
    async with work.orbit_client() as client:
        manifest = {
            "artifact_type": "model",
            "variant": "mock",
            "producer_name": "probe",
            "producer_version": "1",
            "producer_tags": [],
            "payload": {},
        }
        manifest_bytes = json.dumps(manifest).encode()
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            info = tarfile.TarInfo("manifest.json")
            info.size = len(manifest_bytes)
            tar.addfile(info, io.BytesIO(manifest_bytes))
        model = archive.getvalue()
        path = f"collections/{UUID(str(content['collection_id']))}/artifacts"
        created = await client.post(
            path,
            json={
                "file_name": "result.luml",
                "file_hash": hashlib.sha256(model).hexdigest(),
                "size": len(model),
                "extra_values": {},
                "manifest": manifest,
                "file_index": {
                    "manifest.json": [tarfile.BLOCKSIZE, len(manifest_bytes)]
                },
            },
        )
        created.raise_for_status()
        body = created.json()
        async with httpx2.AsyncClient(trust_env=False) as storage:
            details = body["upload_details"]
            uploaded = await storage.put(
                details["url"], headers=details.get("headers"), content=model
            )
            uploaded.raise_for_status()
        artifact_id = UUID(body["artifact"]["id"])
        finished = await client.patch(
            f"{path}/{artifact_id}", json={"status": "uploaded"}
        )
        finished.raise_for_status()
        (harness.memory / str(message.id)).write_text(str(artifact_id))

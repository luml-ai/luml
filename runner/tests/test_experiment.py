from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from luml import ExperimentReference
from luml_api import ArtifactStatus
from luml_api.resources.artifacts import AsyncArtifactResource
from luml_prisma.client import WorkAccess

from luml_session_runner.experiment import record


async def test_experiment_upload_uses_the_assigned_orbit_and_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    access = WorkAccess("http://localhost", "work_test", uuid4(), uuid4())
    selected_collection = str(uuid4())
    artifact = SimpleNamespace(id=str(uuid4()), status=ArtifactStatus.UPLOADED)
    uploaded: list[Path] = []

    async def upload(
        resource: AsyncArtifactResource, file_path: str, name: str, collection_id: str
    ) -> SimpleNamespace:
        assert resource._client.organization == str(access.organization_id)
        assert resource._client.orbit == str(access.orbit_id)
        assert resource._client.auth_headers == {"Authorization": "Bearer work_test"}
        assert collection_id == selected_collection
        reference = ExperimentReference(file_path)
        assert reference.validate()
        assert reference.get_manifest().name == name
        assert name.startswith("Scripted run ")
        uploaded.append(Path(file_path))
        return artifact

    monkeypatch.setattr(AsyncArtifactResource, "upload", upload)
    assert await record(access, uuid4(), selected_collection) == artifact.id
    assert len(uploaded) == 1
    assert not uploaded[0].exists()

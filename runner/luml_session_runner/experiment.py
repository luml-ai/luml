import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from luml import save_experiment
from luml.experiments.tracker import ExperimentTracker
from luml_api import ArtifactStatus, AsyncLumlClient
from luml_prisma.client import WorkAccess


def write_experiment(path: Path, name: str) -> None:
    with ExperimentTracker(f"sqlite://{path.parent}/tracker") as tracker:
        experiment_id = tracker.start_experiment(name=name)
        tracker.log_static("runner", "scripted")
    save_experiment(tracker, experiment_id, str(path))


async def record(access: WorkAccess, session_id: UUID, collection_id: str) -> str:
    name = f"Scripted run {session_id}"
    async with AsyncLumlClient(
        base_url=access.platform_url, api_key=access.token
    ) as client:
        # The work token can access this orbit only, so skip account discovery.
        client.organization = str(access.organization_id)
        client.orbit = str(access.orbit_id)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "experiment.luml"
            await asyncio.to_thread(write_experiment, path, name)
            artifact = await client.artifacts.upload(
                file_path=str(path), name=name, collection_id=collection_id
            )
        if artifact.status != ArtifactStatus.UPLOADED:
            raise ValueError("Experiment upload failed")
        return artifact.id

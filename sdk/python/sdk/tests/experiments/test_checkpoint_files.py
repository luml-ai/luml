from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from luml.experiments.checkpoints import Checkpoint, checkpoint_size, save_checkpoint
from luml.experiments.tracker import ExperimentTracker


def test_local_checkpoint_tracks_presence_and_keeps_logged_size(tmp_path: Path) -> None:
    file = tmp_path / "weights.pt"
    file.touch()
    path = str(file)
    checkpoint = Checkpoint(2, path, checkpoint_size(path), None, 123)
    assert checkpoint.size == 0
    assert checkpoint.exists is True
    with pytest.raises(ValueError, match="path"):
        checkpoint.load()
    file.unlink()
    assert checkpoint.exists is False
    assert checkpoint.size == 0
    assert checkpoint_size(path) is None
    assert checkpoint_size(str(tmp_path)) is None
    with pytest.raises(FileNotFoundError):
        Checkpoint(3, path, None, "torch", 456).load()


def test_bucket_checkpoint_is_never_accessed() -> None:
    path = "s3://bucket/model.pt"
    assert checkpoint_size(path) is None
    checkpoint = Checkpoint(2, path, None, "torch", None)
    assert checkpoint.exists is None
    with pytest.raises(ValueError, match="path"):
        checkpoint.load()
    with pytest.raises(ValueError, match="local"):
        save_checkpoint(path, None, None, {})


def test_invalid_checkpoint_preserves_existing_file(tmp_path: Path) -> None:
    file = tmp_path / "state.keras"
    file.write_bytes(b"existing")
    torch_model = SimpleNamespace(state_dict=dict)
    with pytest.raises(TypeError, match="optimizer"):
        save_checkpoint(str(file), torch_model, None, {})
    with pytest.raises(ValueError, match="replace"):
        save_checkpoint(str(file), torch_model, torch_model, {"model": 1})
    assert file.read_bytes() == b"existing"


def test_torch_checkpoint(tracker: ExperimentTracker, tmp_path: Path) -> None:
    torch = pytest.importorskip("torch")
    model = torch.nn.Linear(2, 1)
    optimizer = torch.optim.SGD(model.parameters(), lr=0.1, momentum=0.9)
    model(torch.ones(1, 2)).sum().backward()
    optimizer.step()

    path = str(tmp_path / "train.pt")
    parent = tracker.start_experiment()
    tracker.log_dynamic("loss", 2, step=750)
    tracker.save_checkpoint(path, model, optimizer, step=750, epoch=5)
    tracker.fail_experiment()
    checkpoint = tracker.resume_from(parent)
    assert checkpoint.format == "torch"
    assert checkpoint.size == Path(path).stat().st_size
    assert torch.load(path, weights_only=True)["epoch"] == 5
    state = checkpoint.load("cpu", weights_only=True)
    torch.testing.assert_close(state["model"], model.state_dict())
    torch.testing.assert_close(state["optimizer"], optimizer.state_dict())
    tracker.log_distributions(model, every_n_steps=1)
    child = tracker.current_experiment_id
    assert child
    assert tracker.get_distribution_points(child, "weights/Linear")[0].step == 751
    tracker.end_experiment()
    tracker.delete_experiment(parent)
    assert Path(path).is_file()


def test_keras_checkpoint(tracker: ExperimentTracker, tmp_path: Path) -> None:
    keras = pytest.importorskip("keras")
    model = keras.Sequential([keras.Input(shape=(2,)), keras.layers.Dense(1)])
    model.compile(optimizer="sgd", loss="mse")
    path = str(tmp_path / "train.keras")
    tracker.start_experiment()
    extra = np.array([3, 5], dtype=np.float32)
    tracker.save_checkpoint(path, model, step=8, epoch=5, running_mean=extra)
    (checkpoint,) = tracker.get_checkpoints()
    assert checkpoint.format == "keras"
    tracker.end_experiment()
    assert keras.models.load_model(path).optimizer is not None
    loaded = checkpoint.load(compile=False)
    assert not loaded.compiled
    assert loaded.checkpoint_extra["epoch"] == 5
    np.testing.assert_array_equal(loaded.checkpoint_extra["running_mean"], extra)
    for saved, original in zip(loaded.get_weights(), model.get_weights(), strict=True):
        np.testing.assert_array_equal(saved, original)


def test_failed_framework_save_keeps_previous_file_and_row(
    tracker: ExperimentTracker, tmp_path: Path
) -> None:
    target = tmp_path / "training.keras"
    target.write_bytes(b"complete")
    tracker.start_experiment()
    tracker.log_checkpoint(target, step=0)

    def interrupted(path: str) -> None:
        Path(path).write_bytes(b"partial")
        raise OSError("disk full")

    model = SimpleNamespace(layers=[], save=interrupted)
    with pytest.raises(OSError, match="disk full"):
        tracker.save_checkpoint(target, model, step=0)
    assert target.read_bytes() == b"complete"
    assert tracker.get_checkpoints()[0].format is None
    tracker.end_experiment()

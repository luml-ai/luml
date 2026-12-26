import importlib
import io
import os
import shutil
import sqlite3
import sys
import tarfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from luml.experiments.backends.sqlite import SQLiteBackend
from luml.experiments.tracker import ExperimentTracker


@pytest.fixture
def tracker(tmp_path: Path) -> ExperimentTracker:
    return ExperimentTracker(
        f"sqlite://{tmp_path / 'experiments'}", system_metrics=False
    )


@pytest.fixture
def tracker_with_experiment(
    tracker: ExperimentTracker,
) -> tuple[ExperimentTracker, str]:
    exp_id = tracker.start_experiment(name="scenario_exp")
    return tracker, exp_id


@pytest.fixture
def dummy_model_file(tmp_path: Path) -> Path:
    model_path = tmp_path / "dummy_model.luml"
    with tarfile.open(model_path, "w") as tar:
        data = b"fake model weights"
        info = tarfile.TarInfo(name="model.bin")
        info.size = len(data)
        tar.addfile(info, fileobj=io.BytesIO(data))
    return model_path


@pytest.fixture
def backend(tmp_path: Path) -> SQLiteBackend:
    return SQLiteBackend(str(tmp_path / "experiments"))


@pytest.fixture
def backend_with_experiment(
    tmp_path: Path,
) -> tuple[SQLiteBackend, str]:
    backend = SQLiteBackend(str(tmp_path / "experiments"))
    exp_id = "test-exp-id"
    backend.initialize_experiment(exp_id, "default", "test")
    return backend, exp_id


def _exp_db(tmp_path: Path, exp_id: str) -> sqlite3.Connection:
    return sqlite3.connect(tmp_path / "experiments" / exp_id / "exp.db")


def _meta_db(tmp_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(tmp_path / "experiments" / "meta.db")


def _symlink_dir(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as err:
        if getattr(err, "winerror", None) == 1314:
            pytest.skip("Symlink creation requires admin privileges on Windows")
        raise


class LocalProject:
    """A throwaway project on disk that is the working directory while a test runs."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = root
        self.monkeypatch = monkeypatch

    def write(self, files: dict[str, str]) -> None:
        for name, content in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        importlib.invalidate_caches()

    def load(self, name: str, path_entry: str = ".") -> ModuleType:
        self.monkeypatch.syspath_prepend(str(self.root / path_entry))
        return importlib.import_module(name)

    def run_as_main(self, script: str) -> ModuleType:
        path = (self.root / script).resolve()
        self.monkeypatch.syspath_prepend(str(path.parent))
        module = ModuleType("__main__")
        module.__file__ = str(path)
        self.monkeypatch.setitem(sys.modules, "__main__", module)
        exec(compile(path.read_text(), str(path), "exec"), vars(module))
        return module

    def forget_modules(self) -> None:
        root = os.path.realpath(self.root)
        imported = []
        for name, module in list(sys.modules.items()):
            if name in ("__main__", "__mp_main__"):
                continue
            namespace = getattr(module, "__dict__", {})
            locations = [namespace.get("__file__"), *namespace.get("__path__", [])]
            if any(
                os.path.realpath(location).startswith(root)
                for location in locations
                if location
            ):
                imported.append(name)
        for name in imported:
            del sys.modules[name]
        importlib.invalidate_caches()

    def remove(self) -> None:
        """Make the sources unimportable, as on a machine that only has the artifact."""
        self.forget_modules()
        self.monkeypatch.chdir(self.root.parent)
        shutil.rmtree(self.root)
        importlib.invalidate_caches()


@pytest.fixture
def local_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[LocalProject]:
    root = tmp_path / "project"
    root.mkdir()
    root = root.resolve()
    monkeypatch.chdir(root)
    project = LocalProject(root, monkeypatch)
    try:
        yield project
    finally:
        project.forget_modules()

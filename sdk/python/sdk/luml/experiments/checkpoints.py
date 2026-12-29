"""Checkpoint references and optional framework I/O."""

import json
import os
import re
import stat
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZipFile

_REMOTE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
_KERAS_EXTRA = "assets/luml_checkpoint.json"


def checkpoint_size(path: str) -> int | None:
    """Return a local file's byte count without opening it or probing a bucket."""
    if _REMOTE.match(path):
        return None
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return None
    return info.st_size if stat.S_ISREG(info.st_mode) else None


@dataclass(frozen=True)
class Checkpoint:
    """A reference to training state after the given step."""

    step: int
    path: str
    size: int | None
    format: str | None
    logged_ms: int | None

    @property
    def exists(self) -> bool | None:
        """Check the file now. Bucket addresses have unknown availability."""
        if _REMOTE.match(self.path):
            return None
        return checkpoint_size(self.path) is not None

    def load(self, *args, **kwargs) -> Any:  # noqa: ANN401
        """Load a trusted local file with torch.load or keras.models.load_model."""
        if self.format not in ("torch", "keras") or _REMOTE.match(self.path):
            raise ValueError("Load this checkpoint yourself using its path")
        if not self.exists:
            raise FileNotFoundError(self.path)
        if self.format == "torch":
            return import_module("torch").load(self.path, *args, **kwargs)

        keras = import_module("keras")
        model = keras.models.load_model(self.path, *args, **kwargs)
        if self.path.endswith(".keras"):
            with ZipFile(self.path) as archive:
                if _KERAS_EXTRA in archive.namelist():
                    extra = json.loads(archive.read(_KERAS_EXTRA))
                    model.checkpoint_extra = {
                        key: keras.saving.deserialize_keras_object(value)
                        for key, value in extra.items()
                    }
        return model


def save_checkpoint(
    path: str,
    model: Any,  # noqa: ANN401
    optimizer: Any,  # noqa: ANN401
    extra: dict[str, Any],
) -> str:
    """Write a framework-native checkpoint and return its format."""
    if _REMOTE.match(path):
        raise ValueError("Use a local path to save a checkpoint")

    # Save beside the destination so even a failed overwrite leaves the
    # last complete checkpoint intact. Keras selects its format by suffix.
    destination = Path(path)
    with TemporaryDirectory(dir=destination.parent) as folder:
        temporary = os.path.join(folder, destination.name)
        # Keras models using the torch backend also implement state_dict().
        if hasattr(model, "save") and hasattr(model, "layers"):
            if optimizer is not None:
                raise ValueError("Keras saves the model's compiled optimizer")
            if extra and not path.endswith(".keras"):
                raise ValueError("Keras checkpoint extras require a .keras file")
            model.save(temporary)
            if extra:
                serialize = import_module("keras").saving.serialize_keras_object
                payload = json.dumps(
                    {key: serialize(value) for key, value in extra.items()}
                )
                with ZipFile(temporary, "a") as archive:
                    archive.writestr(_KERAS_EXTRA, payload)
            fmt = "keras"
        else:
            if not hasattr(model, "state_dict"):
                raise TypeError("Expected a PyTorch or Keras model")
            if not hasattr(optimizer, "state_dict"):
                raise TypeError("A PyTorch checkpoint requires an optimizer")
            if "model" in extra or "optimizer" in extra:
                raise ValueError("Checkpoint extras cannot replace model or optimizer")
            state = {
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
                **extra,
            }
            import_module("torch").save(state, temporary)
            fmt = "torch"
        os.replace(temporary, destination)
        return fmt

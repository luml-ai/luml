from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from fnnx.extras.builder import OnnxBuilder, PyfuncBuilder
from luml import ModelCardBuilder
from luml.artifacts.model import ModelReference


def performance_card(
    labels: dict[str, str],
    test: Mapping[str, float | None],
    train: Mapping[str, float | None] | None = None,
) -> ModelCardBuilder:
    card = ModelCardBuilder("Model performance")
    card.write_heading("Model performance")
    card.write_heading(f"Total score {(test['SC_SCORE'] or 0):.0%}", 2)
    metrics = {"Test": test}
    if train is not None:
        metrics["Train"] = train
    table = pd.DataFrame(metrics).loc[list(labels)].rename(index=labels)
    card.write(table.map(lambda value: "—" if pd.isna(value) else f"{value:.4g}"))
    return card


def build_artifact(
    builder: OnnxBuilder | PyfuncBuilder, card: ModelCardBuilder
) -> bytes:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "model.luml"
        builder.save(str(path))
        ModelReference(str(path)).add_model_card(card)
        return path.read_bytes()


def save_artifact(artifact: bytes, path: str | Path | None) -> bytes:
    if path is not None:
        target = Path(path)
        with TemporaryDirectory(dir=target.parent) as directory:
            temporary = Path(directory) / "model.luml"
            temporary.write_bytes(artifact)
            temporary.replace(target)
    return artifact

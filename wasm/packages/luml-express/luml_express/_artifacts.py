from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import pandas as pd
from fnnx.extras.builder import OnnxBuilder, PyfuncBuilder

if TYPE_CHECKING:
    from luml import ModelCardBuilder


def performance_card(
    labels: dict[str, str],
    test: Mapping[str, float | None],
    train: Mapping[str, float | None] | None = None,
) -> ModelCardBuilder:
    from luml import ModelCardBuilder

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
    builder: OnnxBuilder | PyfuncBuilder, card: ModelCardBuilder | None = None
) -> bytes:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "model.luml"
        builder.save(str(path))
        if card is not None:
            from luml.artifacts.model import ModelReference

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

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class EvalMedia:
    """An explicit media field for log_eval_sample, from a file or encoded bytes."""

    kind: Literal["image", "audio", "video"]
    data: bytes | str | Path

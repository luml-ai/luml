from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fnnx.extras.jsonpatcher import apply_patches

from luml.artifacts._base import MANIFEST_PATCH_PATTERN
from luml.artifacts._cache import (
    default_cache_dir_for_archive,
    extract_archive_cached,
)
from luml.artifacts.dataset._manifest import (
    DatasetArtifactManifest,
    HFDatasetPayload,
    TabularDatasetPayload,
)
from luml.artifacts.dataset._reference import DatasetReference

if TYPE_CHECKING:
    import pandas as pd
    import polars as pl
    from datasets import Dataset, DatasetDict

_DEFAULT_CACHE_ROOT = Path.home() / ".cache" / "luml" / "datasets"


def load_dataset(
    reference: DatasetReference,
    cache_dir: str | Path | None = None,
) -> MaterializedDataset:
    tar_path = Path(reference.path).resolve()

    if cache_dir is None:
        cache_dir = default_cache_dir_for_archive(
            archive_path=tar_path,
            cache_root=_DEFAULT_CACHE_ROOT,
            namespace="dataset",
        )
    else:
        cache_dir = Path(cache_dir)

    extract_archive_cached(archive_path=tar_path, cache_dir=cache_dir)

    manifest = reference.get_manifest()
    return MaterializedDataset(manifest, cache_dir)


def _is_newer_version(candidate: str, installed: str) -> bool:
    from packaging.version import InvalidVersion, Version

    try:
        return Version(candidate) > Version(installed)
    except InvalidVersion:
        return False


class MaterializedDataset:
    def __init__(
        self,
        manifest: DatasetArtifactManifest,
        cache_dir: Path,
    ) -> None:
        self._manifest = manifest
        self._cache_dir = cache_dir

    @property
    def variant(self) -> str:
        return self._manifest.variant

    @property
    def subsets(self) -> list[str]:
        return list(self._manifest.payload.subsets.keys())

    def splits(self, subset: str = "default") -> list[str]:
        payload = self._manifest.payload
        if isinstance(payload, TabularDatasetPayload):
            subset_info = payload.subsets.get(subset)
            if subset_info is None:
                available = list(payload.subsets.keys())
                msg = f"Subset '{subset}' not found. Available: {available}"
                raise KeyError(msg)
            return list(subset_info.splits.keys())
        if isinstance(payload, HFDatasetPayload):
            splits = payload.subsets.get(subset)
            if splits is None:
                available = list(payload.subsets.keys())
                msg = f"Subset '{subset}' not found. Available: {available}"
                raise KeyError(msg)
            return splits
        msg = f"Unknown payload type: {type(payload).__name__}"
        raise TypeError(msg)

    def _get_tabular_chunk_paths(
        self,
        subset: str,
        split: str,
    ) -> list[Path]:
        payload = self._manifest.payload
        if not isinstance(payload, TabularDatasetPayload):
            msg = "Not a tabular dataset"
            raise TypeError(msg)

        subset_info = payload.subsets.get(subset)
        if subset_info is None:
            msg = f"Subset '{subset}' not found"
            raise KeyError(msg)

        split_info = subset_info.splits.get(split)
        if split_info is None:
            msg = f"Split '{split}' not found in subset '{subset}'"
            raise KeyError(msg)

        return [self._cache_dir / f for f in split_info.chunk_files]

    def to_pandas(
        self,
        subset: str = "default",
        split: str = "train",
    ) -> pd.DataFrame:
        try:
            import pandas as pd
        except ImportError:
            msg = (
                "pandas is required for this operation. "
                "Install with: pip install luml_sdk[datasets]"
            )
            raise ImportError(msg) from None

        payload = self._manifest.payload

        if isinstance(payload, TabularDatasetPayload):
            chunk_paths = self._get_tabular_chunk_paths(subset, split)
            split_info = payload.subsets[subset].splits[split]
            frames = []
            for path in chunk_paths:
                if split_info.file_format == "csv":
                    frames.append(pd.read_csv(path))
                else:
                    frames.append(pd.read_parquet(path))
            if len(frames) > 1:
                return pd.concat(frames, ignore_index=True)
            return frames[0]

        if isinstance(payload, HFDatasetPayload):
            hf_split = self.to_hf_split(subset, split)
            return self._hf_split_to_pandas(hf_split)

        msg = f"Unknown payload type: {type(payload).__name__}"
        raise TypeError(msg)

    def to_polars(
        self,
        subset: str = "default",
        split: str = "train",
    ) -> pl.DataFrame:
        try:
            import polars as pl
        except ImportError:
            msg = (
                "polars is required for this operation. "
                "Install with: pip install luml_sdk[datasets-polars]"
            )
            raise ImportError(msg) from None

        payload = self._manifest.payload

        if isinstance(payload, TabularDatasetPayload):
            chunk_paths = self._get_tabular_chunk_paths(subset, split)
            split_info = payload.subsets[subset].splits[split]
            frames = []
            for path in chunk_paths:
                if split_info.file_format == "csv":
                    frames.append(pl.read_csv(path))
                else:
                    frames.append(pl.read_parquet(path))
            if len(frames) > 1:
                return pl.concat(frames)
            return frames[0]

        if isinstance(payload, HFDatasetPayload):
            hf_split = self.to_hf_split(subset, split)
            return pl.from_pandas(self._hf_split_to_pandas(hf_split))

        msg = f"Unknown payload type: {type(payload).__name__}"
        raise TypeError(msg)

    def to_hf(self) -> DatasetDict | dict[str, DatasetDict]:
        payload = self._manifest.payload

        if isinstance(payload, HFDatasetPayload):
            configs = {}

            for config_name in payload.subsets:
                splits = payload.subsets[config_name]
                configs[config_name] = self._load_hf_config(config_name, splits)

            if len(configs) == 1 and "default" in configs:
                return configs["default"]

            return configs

        msg = "to_hf() is only supported for HuggingFace dataset variants"
        raise NotImplementedError(msg)

    def _hf_split_to_pandas(self, hf_split: Dataset) -> pd.DataFrame:
        try:
            import pandas as pd
        except ImportError:
            msg = (
                "pandas is required for this operation. "
                "Install with: pip install luml_sdk[datasets]"
            )
            raise ImportError(msg) from None

        result = hf_split.to_pandas()
        if isinstance(result, pd.DataFrame):
            return result
        if isinstance(result, Iterable):
            frames = list(result)
            if not frames:
                return pd.DataFrame()
            return pd.concat(frames, ignore_index=True)

        msg = f"Unsupported pandas conversion type: {type(result).__name__}"
        raise TypeError(msg)

    def _load_hf_config(
        self,
        config: str,
        splits: list[str],
    ) -> DatasetDict:
        try:
            from datasets import (
                Dataset,
                DatasetDict,
                __version__ as installed_version,
                load_from_disk,
            )
        except ImportError:
            msg = (
                "The 'datasets' library is required for this operation. "
                "Install with: pip install luml_sdk[datasets-hf]"
            )
            raise ImportError(msg) from None

        payload = self._manifest.payload
        if not isinstance(payload, HFDatasetPayload):
            msg = (
                "HuggingFace dataset loading is only supported for "
                "HuggingFace dataset variants"
            )
            raise NotImplementedError(msg)

        data_dir = self._cache_dir / payload.data_dir
        config_path = data_dir / config
        try:
            loaded = load_from_disk(str(config_path))
        except ValueError as error:
            saved_version = payload.library_version
            if not _is_newer_version(saved_version, installed_version):
                raise
            msg = (
                f"Config '{config}' was saved with datasets {saved_version} and "
                f"cannot be read by the installed datasets {installed_version}. "
                f"Upgrade with: pip install 'datasets>={saved_version}'"
            )
            raise ValueError(msg) from error

        if isinstance(loaded, DatasetDict):
            return loaded

        if isinstance(loaded, Dataset):
            if len(splits) != 1:
                msg = (
                    f"Config '{config}' expected {len(splits)} splits "
                    "but load_from_disk returned a single dataset"
                )
                raise ValueError(msg)
            return DatasetDict({splits[0]: loaded})

        msg = f"Unsupported HuggingFace dataset type: {type(loaded).__name__}"
        raise TypeError(msg)

    def to_hf_config(self, config: str = "default") -> DatasetDict:
        payload = self._manifest.payload

        if isinstance(payload, HFDatasetPayload):
            if config not in payload.subsets:
                available = list(payload.subsets.keys())
                msg = f"Config '{config}' not found. Available: {available}"
                raise KeyError(msg)

            splits = payload.subsets[config]
            return self._load_hf_config(config, splits)

        msg = "to_hf_config() is only supported for HuggingFace dataset variants"
        raise NotImplementedError(msg)

    def to_hf_split(
        self,
        subset: str = "default",
        split: str = "train",
    ) -> Dataset:
        payload = self._manifest.payload

        if isinstance(payload, HFDatasetPayload):
            subset_splits = payload.subsets.get(subset)
            if subset_splits is None:
                available = list(payload.subsets.keys())
                msg = f"Config '{subset}' not found. Available: {available}"
                raise KeyError(msg)

            if split not in subset_splits:
                msg = f"Split '{split}' not found in config '{subset}'"
                raise KeyError(msg)

            dataset_dict = self.to_hf_config(subset)
            return dataset_dict[split]

        msg = "to_hf_split() is only supported for HuggingFace dataset variants"
        raise NotImplementedError(msg)

    def info(self) -> dict[str, Any]:
        manifest = json.loads((self._cache_dir / "manifest.json").read_text())
        patches = [
            json.loads(path.read_text())
            for path in sorted(self._cache_dir.iterdir())
            if MANIFEST_PATCH_PATTERN.match(path.name)
        ]
        return apply_patches(manifest, patches) if patches else manifest

import tomllib
from pathlib import Path

from packaging.requirements import Requirement

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def test_runtime_dependencies_include_frame_serialization_not_demo_packages() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as file:
        dependencies = tomllib.load(file)["project"]["dependencies"]

    names = {
        dependency.split("[", 1)[0].split("<", 1)[0].split(">", 1)[0]
        for dependency in dependencies
    }

    assert "pyarrow" in names
    assert "scikit-learn" not in names
    assert "matplotlib" not in names


def test_comparison_requires_sdk_with_batch_score_sorting() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as file:
        config = tomllib.load(file)

    for group in (
        config["project"]["dependencies"],
        config["dependency-groups"]["dev"],
    ):
        requirements = [Requirement(item) for item in group]
        sdk = next(req for req in requirements if req.name == "luml-sdk")
        assert "0.6.0" not in sdk.specifier
        assert "0.6.1" in sdk.specifier

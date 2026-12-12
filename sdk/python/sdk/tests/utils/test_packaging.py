import os
import sys
import tarfile
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest
from fnnx.extras.builder import PyfuncBuilder
from scipy import sparse

from luml.integrations.function.packaging._templates.pyfunc import FunctionFunc
from luml.utils.deps import add_local_modules
from luml.utils.packaging import (
    add_dependencies,
    normalize_inputs,
    resolve_dtype,
)
from tests.conftest import LocalProject


@pytest.mark.parametrize(
    ("dtype", "expected"),
    [
        (pd.Int64Dtype(), "int"),
        (pd.UInt32Dtype(), "int"),
        (pd.Float64Dtype(), "float"),
        (pd.StringDtype(), "str"),
        (pd.CategoricalDtype([1, 2]), "str"),
        (pd.BooleanDtype(), "str"),
        (pd.DatetimeTZDtype(tz="UTC"), "str"),
        (np.dtype("float32"), "float"),
        (np.dtype("int32"), "int"),
        (np.dtype("object"), "str"),
    ],
)
def test_resolve_dtype(dtype: Any, expected: str) -> None:  # noqa: ANN401
    assert resolve_dtype(dtype) == expected


def test_normalize_sparse_inputs() -> None:
    matrix = sparse.csr_matrix([[1, 0], [0, 2]])
    result, names, categories = normalize_inputs(matrix, "native")
    assert result is matrix
    assert names == ["x0", "x1"]
    assert categories == {}
    with pytest.raises(ValueError, match="Sparse requires"):
        normalize_inputs(matrix, "unified")


@pytest.mark.parametrize("mode", ["default", "all", ["explicit==1"]])
def test_dependency_defaults_are_supplied_by_integration(
    mode: str | list[str],
    monkeypatch: pytest.MonkeyPatch,
    local_project: LocalProject,
) -> None:
    builder = Mock()
    local_project.write({"helpers.py": ""})
    local_project.load("helpers")
    monkeypatch.setattr("luml.utils.packaging.get_version", lambda name: "1.2.3")
    monkeypatch.setattr(
        "luml.utils.packaging.find_dependencies", lambda: (["detected==2"], [])
    )
    add_dependencies(
        builder, mode, ["extra==3"], "auto", default_packages=["cloudpickle"]
    )
    actual = [call.args[0] for call in builder.add_runtime_dependency.call_args_list]
    expected = {"default": ["cloudpickle==1.2.3"], "all": ["detected==2"]}
    assert actual == (expected[mode] if isinstance(mode, str) else mode) + ["extra==3"]
    assert builder.add_fnnx_runtime_dependency.call_count == (mode == "default")
    builder.add_module.assert_called_once_with(
        (local_project.root / "helpers.py").as_posix()
    )


def _no_scan() -> tuple[list[str], list[str]]:
    raise AssertionError("find_dependencies scans every distribution")


def _sklearn_add_dependencies(builder: Mock) -> None:
    from luml.integrations.sklearn.packaging import _add_dependencies

    _add_dependencies(builder, "default", None, "auto")


def _langgraph_add_dependencies(builder: Mock) -> None:
    from luml.integrations.langgraph.packaging import _add_dependencies

    _add_dependencies(builder, ["fnnx"], None, "auto")


@pytest.mark.parametrize(
    "add",
    [
        lambda builder: add_dependencies(builder, "default", None, "auto", ["numpy"]),
        _sklearn_add_dependencies,
        _langgraph_add_dependencies,
    ],
    ids=["shared", "sklearn", "langgraph"],
)
def test_auto_local_modules_do_not_scan_distributions(
    add: Callable[[Mock], None],
    monkeypatch: pytest.MonkeyPatch,
    local_project: LocalProject,
) -> None:
    for target in (
        "luml.utils.packaging",
        "luml.integrations.sklearn.packaging",
        "luml.integrations.langgraph.packaging",
    ):
        monkeypatch.setattr(f"{target}.find_dependencies", _no_scan)
    local_project.write({"helpers.py": ""})
    local_project.load("helpers")
    builder = Mock()

    add(builder)

    builder.add_module.assert_called_once_with(
        (local_project.root / "helpers.py").as_posix()
    )


def _bundled(builder: PyfuncBuilder, tmp_path: Path) -> set[str]:
    path = tmp_path / "model.luml"
    builder.save(str(path))
    prefix = "variant_artifacts/extra_modules/"
    with tarfile.open(path) as archive:
        return {
            name.removeprefix(prefix)
            for name in archive.getnames()
            if name.startswith(prefix) and not name.endswith(".keep")
        }


def _builder() -> PyfuncBuilder:
    return PyfuncBuilder(FunctionFunc)


_SRC_LAYOUT = {
    "src/mypkg/__init__.py": "",
    "src/mypkg/utils.py": "",
    "src/mypkg/sub/__init__.py": "",
}
_SRC_BUNDLE = {
    "mypkg",
    "mypkg/__init__.py",
    "mypkg/utils.py",
    "mypkg/sub",
    "mypkg/sub/__init__.py",
}


@pytest.mark.parametrize(
    "entry", ["src/mypkg", "src/mypkg/utils.py", "src/mypkg/sub", "absolute"]
)
def test_explicit_entry_bundles_its_package(
    entry: str, local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write(_SRC_LAYOUT)
    if entry == "absolute":
        entry = str(local_project.root / "src" / "mypkg")
    builder = _builder()

    add_local_modules(builder, [entry])

    assert _bundled(builder, tmp_path) == _SRC_BUNDLE


def test_explicit_module_file_bundles_flat_package(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"mypkg/__init__.py": "", "mypkg/utils.py": ""})
    builder = _builder()

    add_local_modules(builder, ["mypkg/utils.py"])

    assert _bundled(builder, tmp_path) == {
        "mypkg",
        "mypkg/__init__.py",
        "mypkg/utils.py",
    }


@pytest.mark.parametrize(
    ("files", "module", "path_entry", "entry", "expected"),
    [
        (
            {"utils/helpers.py": ""},
            "utils.helpers",
            ".",
            "utils/helpers.py",
            {"utils", "utils/helpers.py"},
        ),
        (
            {"src/nspkg/helpers.py": ""},
            "nspkg.helpers",
            "src",
            "src/nspkg/helpers.py",
            {"nspkg", "nspkg/helpers.py"},
        ),
        (
            {"src/nspkg/helpers.py": ""},
            "nspkg.helpers",
            "src",
            "src/../src/nspkg/helpers.py",
            {"nspkg", "nspkg/helpers.py"},
        ),
        (
            {"mypkg/__init__.py": "", "mypkg/utils.py": ""},
            "mypkg.utils",
            ".",
            "mypkg/utils.py",
            {"mypkg", "mypkg/__init__.py", "mypkg/utils.py"},
        ),
    ],
    ids=["namespace", "src-namespace", "dotted-path", "regular-package"],
)
def test_explicit_file_of_loaded_module_uses_its_import_root(
    files: dict[str, str],
    module: str,
    path_entry: str,
    entry: str,
    expected: set[str],
    local_project: LocalProject,
    tmp_path: Path,
) -> None:
    local_project.write(files)
    local_project.load(module, path_entry=path_entry)
    builder = _builder()

    add_local_modules(builder, [entry])

    assert _bundled(builder, tmp_path) == expected


def test_explicit_file_not_loaded_outside_a_package_is_bundled_alone(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"utils/helpers.py": ""})
    builder = _builder()

    add_local_modules(builder, ["utils/helpers.py"])

    assert _bundled(builder, tmp_path) == {"helpers.py"}


def test_explicit_plain_directory_is_taken_as_given(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"src/__init__.py": "", "src/lib/helpers.py": ""})
    builder = _builder()

    add_local_modules(builder, ["src/lib"])

    assert _bundled(builder, tmp_path) == {"lib", "lib/helpers.py"}


def test_missing_entry_is_rejected_before_anything_is_added(
    local_project: LocalProject,
) -> None:
    local_project.write({"helpers.py": ""})
    builder = Mock()

    with pytest.raises(FileNotFoundError, match="missing.py"):
        add_local_modules(builder, ["helpers.py", "missing.py"])

    builder.add_module.assert_not_called()


def test_duplicate_entries_are_bundled_once(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"mypkg/__init__.py": "", "mypkg/utils.py": ""})
    builder = _builder()

    add_local_modules(builder, ["mypkg", "mypkg/utils.py", "./mypkg/"])

    assert _bundled(builder, tmp_path) == {
        "mypkg",
        "mypkg/__init__.py",
        "mypkg/utils.py",
    }


@pytest.mark.parametrize(
    ("first", "second"), [("a/mypkg", "b/mypkg"), ("a/mypkg", "b/mypkg.py")]
)
def test_two_roots_with_one_import_name_are_rejected(
    local_project: LocalProject, first: str, second: str
) -> None:
    local_project.write(
        {"a/mypkg/__init__.py": "", "b/mypkg/__init__.py": "", "b/mypkg.py": ""}
    )
    builder = Mock()

    with pytest.raises(ValueError, match="imported as 'mypkg'") as error:
        add_local_modules(builder, [first, second])

    message = str(error.value)
    for entry in (first, second):
        assert str(local_project.root / entry) in message
    assert "explicit list" not in message
    builder.add_module.assert_not_called()


def test_auto_name_clash_suggests_an_explicit_list(
    local_project: LocalProject,
) -> None:
    local_project.write({"a/nspkg/x.py": "", "b/nspkg/y.py": ""})
    local_project.monkeypatch.syspath_prepend(str(local_project.root / "b"))
    local_project.load("nspkg.x", path_entry="a")
    local_project.load("nspkg.y", path_entry="b")

    with pytest.raises(ValueError, match=r"Pass \[\] to bundle nothing.*only one"):
        add_local_modules(Mock(), "auto")


@pytest.mark.parametrize("value", ["mypkg", ""])
def test_a_string_other_than_auto_is_rejected(
    value: str, local_project: LocalProject
) -> None:
    local_project.write({"mypkg/__init__.py": ""})
    builder = Mock()

    with pytest.raises(TypeError, match="extra_code_modules must be"):
        add_local_modules(builder, value)  # ty: ignore[invalid-argument-type]

    builder.add_module.assert_not_called()


def test_a_tuple_of_paths_is_accepted(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"mypkg/__init__.py": ""})
    builder = _builder()

    add_local_modules(builder, ("mypkg",))  # ty: ignore[invalid-argument-type]

    assert _bundled(builder, tmp_path) == {"mypkg", "mypkg/__init__.py"}


@pytest.mark.parametrize("entry", ["src/mypkg", "src/mypkg/__init__.py"])
def test_explicit_entry_of_loaded_package_inside_a_package_folder(
    entry: str, local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write(
        {"src/__init__.py": "", "src/mypkg/__init__.py": "", "src/mypkg/m.py": ""}
    )
    local_project.load("mypkg.m", path_entry="src")
    builder = _builder()

    add_local_modules(builder, [entry])

    assert _bundled(builder, tmp_path) == {
        "mypkg",
        "mypkg/__init__.py",
        "mypkg/m.py",
    }


@pytest.mark.parametrize("disabled", [None, []])
def test_nothing_is_bundled_when_disabled(
    disabled: list[str] | None, local_project: LocalProject
) -> None:
    local_project.write({"helpers.py": ""})
    local_project.load("helpers")
    builder = Mock()

    add_local_modules(builder, disabled)

    builder.add_module.assert_not_called()


def test_auto_skips_excluded_files_but_not_packages(
    local_project: LocalProject,
) -> None:
    local_project.write(
        {"train.py": "", "helpers.py": "", "mypkg/__init__.py": "", "mypkg/m.py": ""}
    )
    for name in ("train", "helpers", "mypkg.m"):
        local_project.load(name)
    builder = Mock()

    add_local_modules(builder, "auto", exclude=["train.py", "mypkg/m.py"])

    assert [call.args[0] for call in builder.add_module.call_args_list] == [
        (local_project.root / name).as_posix() for name in ("helpers.py", "mypkg")
    ]


_DATA_PACKAGE = {
    "mypkg/__init__.py": "",
    "mypkg/py.typed": "",
    "mypkg/types.pyi": "",
    "mypkg/__pycache__/cached.pyc": "",
}


@pytest.mark.parametrize(
    "bundle",
    [
        lambda: add_local_modules(Mock(), "auto"),
        lambda: add_dependencies(Mock(), [], None, "auto", []),
    ],
    ids=["helper", "through-add-dependencies"],
)
def test_auto_warns_once_about_non_python_files(
    bundle: Callable[[], None], local_project: LocalProject
) -> None:
    local_project.write(
        {
            **_DATA_PACKAGE,
            "mypkg/a.csv": "",
            "mypkg/data/b.json": "",
            "mypkg/data/c.txt": "",
            "mypkg/data/d.bin": "",
        }
    )
    local_project.load("mypkg")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        bundle()

    assert len(caught) == 1
    assert issubclass(caught[0].category, UserWarning)
    assert Path(caught[0].filename) == Path(__file__)
    message = str(caught[0].message)
    assert "mypkg (4 files: a.csv, data/b.json, data/c.txt)" in message


def test_no_warning_for_python_only_packages_or_explicit_lists(
    local_project: LocalProject,
) -> None:
    local_project.write(_DATA_PACKAGE)
    local_project.load("mypkg")
    local_project.write({"other/__init__.py": "", "other/table.csv": ""})

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        add_local_modules(Mock(), "auto")
        add_local_modules(Mock(), ["other"])


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges")
@pytest.mark.parametrize("mode", ["auto", "explicit"])
def test_symlinked_root_warns(mode: str, local_project: LocalProject) -> None:
    real = local_project.root / "real_pkg"
    real.mkdir()
    (real / "__init__.py").write_text("")
    os.symlink(real, local_project.root / "linked", target_is_directory=True)
    local_project.write({"plain/__init__.py": ""})
    local_project.load("linked")
    local_project.load("plain")
    entries = "auto" if mode == "auto" else ["linked", "plain"]

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        add_local_modules(Mock(), entries)

    assert [str(w.message) for w in caught] == [
        "Local modules that are symbolic links will not be importable from the "
        f"artifact: {local_project.root / 'linked'}"
    ]
    assert Path(caught[0].filename) == Path(__file__)


@pytest.mark.parametrize(
    ("package", "version", "public"),
    [
        ("torch", "2.15.0+cpu", "2.15.0"),
        ("torchvision", "0.21.0+cu124", "0.21.0"),
        ("torchaudio", "2.6.0+cu124", "2.6.0"),
        ("numpy", "2.0.0", "2.0.0"),
    ],
)
def test_dependency_pins_use_public_versions(
    package: str, version: str, public: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    builder = Mock()
    monkeypatch.setattr("luml.utils.packaging.get_version", lambda name: version)
    add_dependencies(builder, "default", None, None, [package])
    builder.add_runtime_dependency.assert_called_once_with(f"{package}=={public}")


def test_explicit_and_extra_pins_use_public_versions() -> None:
    builder = Mock()
    add_dependencies(
        builder,
        ['torch==2.15.0+cpu; sys_platform == "linux"'],
        ["torchvision==0.21.0+cu124", "torchaudio==2.6.0+cu124"],
        None,
        [],
    )
    assert [call.args[0] for call in builder.add_runtime_dependency.call_args_list] == [
        'torch==2.15.0; sys_platform == "linux"',
        "torchvision==0.21.0",
        "torchaudio==2.6.0",
    ]

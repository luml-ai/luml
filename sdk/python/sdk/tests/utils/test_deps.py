"""Dependency auto-detection: what a packaged model declares it needs at runtime."""

import importlib
import os
import sys
import sysconfig
from importlib.metadata import version
from pathlib import Path
from types import ModuleType

import pytest

import luml
from luml.utils.deps import (
    _owning_distribution,
    find_dependencies,
    find_local_modules,
)
from tests.conftest import LocalProject

SDK_DIR = Path(__file__).resolve().parents[2]


class TestFindDependencies:
    @pytest.mark.parametrize("listed_files", [True, False])
    def test_distribution_outside_site_directories(
        self,
        local_project: LocalProject,
        monkeypatch: pytest.MonkeyPatch,
        listed_files: bool,
    ) -> None:
        files = {
            "packages/external_package/__init__.py": "",
            "packages/external_dependency-1.2.3.dist-info/METADATA": (
                "Metadata-Version: 2.1\nName: external-dependency\nVersion: 1.2.3\n"
            ),
            "packages/external_dependency-1.2.3.dist-info/top_level.txt": (
                "external_package\n"
            ),
            "unowned.py": "",
        }
        if listed_files:
            files["packages/external_dependency-1.2.3.dist-info/RECORD"] = (
                "external_package/__init__.py,,\n"
            )
        local_project.write(files)
        monkeypatch.setattr("luml.utils.deps._site_packages", set)
        local_project.load("external_package", path_entry="packages")
        local_project.load("unowned")

        requirements, _ = find_dependencies()

        assert "external-dependency==1.2.3" in requirements
        assert not any(
            requirement.startswith("unowned==") for requirement in requirements
        )

    def test_unimported_distribution_is_not_declared(
        self, local_project: LocalProject
    ) -> None:
        local_project.write(
            {
                "unused_package.py": "",
                "unused_dependency-1.0.dist-info/METADATA": (
                    "Metadata-Version: 2.1\nName: unused-dependency\nVersion: 1.0\n"
                ),
                "unused_dependency-1.0.dist-info/RECORD": "unused_package.py,,\n",
            }
        )
        local_project.monkeypatch.syspath_prepend(str(local_project.root))

        requirements, _ = find_dependencies()

        assert "unused-dependency==1.0" not in requirements

    def test_no_discovered_dependencies_warns(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("luml.utils.deps.distributions", lambda: [])

        with pytest.warns(UserWarning, match="No runtime dependencies"):
            requirements, _ = find_dependencies()

        assert requirements == []

    def test_a_module_is_attributed_to_the_distribution_that_ships_its_file(
        self,
    ) -> None:
        """Several distributions may fill in one top-level package; the file decides."""
        file_to_dist = {
            str(Path("/site/langgraph/pregel/__init__.py")): "langgraph",
            str(Path("/site/langgraph/prebuilt/__init__.py")): "langgraph-prebuilt",
        }
        module_to_dist = {
            "langgraph": "langgraph-prebuilt"
        }  # what a name-only map ends up with

        core = _owning_distribution(
            Path("/site/langgraph/pregel/__init__.py"),
            "langgraph",
            file_to_dist,
            module_to_dist,
        )
        prebuilt = _owning_distribution(
            Path("/site/langgraph/prebuilt/__init__.py"),
            "langgraph",
            file_to_dist,
            module_to_dist,
        )

        assert core == "langgraph"
        assert prebuilt == "langgraph-prebuilt"

    def test_a_file_the_metadata_does_not_list_falls_back_to_the_package_name(
        self,
    ) -> None:
        """Compiled extensions and the like: the old behaviour, kept as the fallback."""
        found = _owning_distribution(
            Path("/site/numpy/_core/_multiarray_umath.so"),
            "numpy",
            {},
            {"numpy": "numpy"},
        )

        assert found == "numpy"

    def test_every_distribution_of_the_langgraph_namespace_is_declared(self) -> None:
        """The core `langgraph` distribution used to be dropped in favour of a sibling.

        A packaged graph then failed inside its container with
        ``No module named 'langgraph.pregel'`` while `langgraph-prebuilt` was present.
        """
        importlib.import_module("langgraph.pregel")
        importlib.import_module("langgraph.prebuilt")
        assert "langgraph.pregel" in sys.modules

        pip_requirements, _ = find_dependencies()

        names = {req.split("==")[0].lower() for req in pip_requirements}
        assert "langgraph" in names
        assert "langgraph-prebuilt" in names
        assert f"langgraph=={version('langgraph')}" in pip_requirements


class TestFindLocalModules:
    def test_flat_package(self, local_project: LocalProject) -> None:
        local_project.write(
            {
                "mypkg/__init__.py": "",
                "mypkg/utils.py": "",
                "mypkg/sub/__init__.py": "",
                "mypkg/sub/deep.py": "",
            }
        )
        local_project.load("mypkg.utils")
        local_project.load("mypkg.sub.deep")

        assert find_local_modules() == ["mypkg"]

    def test_src_layout(self, local_project: LocalProject) -> None:
        local_project.write({"src/mypkg/__init__.py": "", "src/mypkg/utils.py": ""})
        local_project.load("mypkg.utils", path_entry="src")

        assert find_local_modules() == ["src/mypkg"]

    def test_src_that_is_itself_the_package(self, local_project: LocalProject) -> None:
        local_project.write(
            {
                "src/__init__.py": "",
                "src/features/__init__.py": "",
                "src/features/build.py": "",
            }
        )
        local_project.load("src.features.build")

        assert find_local_modules() == ["src"]

    def test_namespace_package(self, local_project: LocalProject) -> None:
        local_project.write({"nspkg/helpers.py": ""})
        local_project.load("nspkg.helpers")

        assert find_local_modules() == ["nspkg"]

    def test_single_file_module(self, local_project: LocalProject) -> None:
        local_project.write({"helpers.py": ""})
        local_project.load("helpers")

        assert find_local_modules() == ["helpers.py"]

    def test_module_in_a_subfolder_on_the_path(
        self, local_project: LocalProject
    ) -> None:
        local_project.write({"lib/helpers.py": ""})
        local_project.load("helpers", path_entry="lib")

        assert find_local_modules() == ["lib/helpers.py"]

    def test_main_only_when_asked(
        self, local_project: LocalProject, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local_project.write({"scripts/train.py": "", "helpers.py": ""})
        local_project.load("helpers")
        main = type(sys)("__main__")
        main.__file__ = str(local_project.root / "scripts" / "train.py")
        monkeypatch.setitem(sys.modules, "__main__", main)

        assert find_local_modules() == ["helpers.py"]
        assert find_local_modules(include_main=True) == [
            "helpers.py",
            "scripts/train.py",
        ]

    def test_outside_hidden_and_installed_modules_are_ignored(
        self, local_project: LocalProject
    ) -> None:
        outside = local_project.root.parent / "outside"
        outside.mkdir()
        (outside / "faraway.py").write_text("")
        local_project.write({".hidden/secret.py": "", "helpers.py": ""})
        local_project.load("faraway", path_entry="../outside")
        local_project.load("secret", path_entry=".hidden")
        local_project.load("helpers")
        importlib.import_module("numpy")
        try:
            assert find_local_modules() == ["helpers.py"]
        finally:
            sys.modules.pop("faraway", None)

    def test_the_sdk_never_bundles_itself(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(SDK_DIR)
        assert Path(luml.__file__).resolve().is_relative_to(SDK_DIR)

        assert "luml" not in find_local_modules(include_main=True)

    def test_find_dependencies_reports_the_same_local_modules(
        self, local_project: LocalProject
    ) -> None:
        local_project.write({"src/mypkg/__init__.py": "", "helpers.py": ""})
        local_project.load("mypkg", path_entry="src")
        local_project.load("helpers")

        pip_requirements, local_modules = find_dependencies()

        assert local_modules == find_local_modules() == ["helpers.py", "src/mypkg"]
        assert f"numpy=={version('numpy')}" in pip_requirements

    def test_nested_namespace_package(self, local_project: LocalProject) -> None:
        local_project.write({"a/b/c.py": ""})
        local_project.load("a.b.c")

        assert find_local_modules() == ["a"]

    def test_standard_library_is_found_by_location(
        self, local_project: LocalProject, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delitem(sys.modules, "colorsys", raising=False)
        local_project.write({"pylib/stdmod.py": "", "colorsys.py": ""})
        local_project.load("stdmod", path_entry="pylib")
        local_project.load("colorsys")

        assert find_local_modules() == ["colorsys.py", "pylib/stdmod.py"]

        stdlib = str(local_project.root / "pylib")
        monkeypatch.setattr(
            sysconfig, "get_paths", lambda: {"stdlib": stdlib, "platstdlib": stdlib}
        )
        assert find_local_modules() == ["colorsys.py"]

    def test_multiprocessing_copy_of_the_script(
        self, local_project: LocalProject, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local_project.write({"train.py": "", "helpers.py": ""})
        local_project.load("helpers")
        script = str(local_project.root / "train.py")
        for name in ("__main__", "__mp_main__"):
            module = type(sys)(name)
            module.__file__ = script
            monkeypatch.setitem(sys.modules, name, module)

        assert find_local_modules() == ["helpers.py"]
        assert find_local_modules(include_main=True) == ["helpers.py", "train.py"]

        local_project.load("train")
        assert find_local_modules() == ["helpers.py", "train.py"]


_needs_symlinks = pytest.mark.skipif(
    sys.platform == "win32", reason="symlinks need privileges on Windows"
)


@_needs_symlinks
def test_working_directory_reached_through_a_symlink(
    local_project: LocalProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    local_project.write({"helpers.py": ""})
    link = local_project.root.parent / "link"
    os.symlink(local_project.root, link, target_is_directory=True)
    monkeypatch.chdir(link)
    local_project.load("helpers", path_entry=str(link))
    assert sys.modules["helpers"].__file__ == str(link / "helpers.py")

    assert find_local_modules() == ["helpers.py"]


@_needs_symlinks
def test_path_entry_that_links_into_the_working_directory(
    local_project: LocalProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    local_project.write({"lib/helpers.py": ""})
    link = local_project.root.parent / "liblink"
    os.symlink(local_project.root / "lib", link, target_is_directory=True)
    monkeypatch.syspath_prepend(str(link))
    importlib.import_module("helpers")
    try:
        assert find_local_modules() == ["lib/helpers.py"]
    finally:
        sys.modules.pop("helpers", None)


class TestLocalityGuards:
    def test_working_directory_that_is_the_package(
        self, local_project: LocalProject, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local_project.write({"mypkg/__init__.py": "", "mypkg/m.py": ""})
        local_project.load("mypkg.m")
        monkeypatch.chdir(local_project.root / "mypkg")

        assert find_local_modules() == []

    @pytest.mark.parametrize("stray_file", [False, True])
    def test_installed_package_with_a_relative_module_file(
        self,
        local_project: LocalProject,
        monkeypatch: pytest.MonkeyPatch,
        stray_file: bool,
    ) -> None:
        # torch registers torch.ops with the file "_ops.py", which does not exist
        site_packages = ".venv/lib/python3.12/site-packages"
        local_project.write({f"{site_packages}/fakepkg/__init__.py": ""})
        if stray_file:
            local_project.write({"_ops.py": ""})
        local_project.load("fakepkg", path_entry=site_packages)
        module = ModuleType("fakepkg.ops")
        module.__file__ = "_ops.py"
        monkeypatch.setitem(sys.modules, "fakepkg.ops", module)

        assert find_local_modules() == []

    def test_site_packages_reported_inside_the_working_directory(
        self, local_project: LocalProject, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local_project.write({"deps/installed.py": ""})
        local_project.load("installed", path_entry="deps")
        assert find_local_modules() == ["deps/installed.py"]

        deps = str(local_project.root / "deps")
        monkeypatch.setattr("luml.utils.deps._site_packages", lambda: {deps})
        assert find_local_modules() == []

    def test_site_packages_folder_in_the_working_directory(
        self, local_project: LocalProject
    ) -> None:
        site = "venv/lib/python3.12/site-packages"
        local_project.write({f"{site}/vendored.py": "", "helpers.py": ""})
        local_project.load("vendored", path_entry=site)
        local_project.load("helpers")

        assert find_local_modules() == ["helpers.py"]

    @pytest.mark.parametrize("file_name", ["ext.so", "mod.pyc"])
    def test_module_file_that_is_not_python_source(
        self,
        file_name: str,
        local_project: LocalProject,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        local_project.write({file_name: "", "helpers.py": ""})
        local_project.load("helpers")
        module = type(sys)("compiled_ext")
        module.__file__ = str(local_project.root / file_name)
        monkeypatch.setitem(sys.modules, "compiled_ext", module)

        assert find_local_modules() == ["helpers.py"]


@pytest.mark.parametrize("version", ["2.15.0+cpu", "2.15.0+cu132", "2.15.0"])
def test_detected_dependency_uses_public_version(version: str) -> None:
    from luml.utils.deps import Dependency

    dependency = Dependency("torch", version, 'sys_platform == "linux"')
    assert (
        dependency.to_requirement_string() == 'torch==2.15.0; sys_platform == "linux"'
    )

import os
import re
import site
import sys
import sysconfig
import warnings
from collections.abc import Iterable
from importlib.metadata import distributions, version
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

if TYPE_CHECKING:
    from fnnx.extras.builder import PyfuncBuilder


class Dependency(NamedTuple):
    name: str
    version: str
    marker: str | None = None

    def to_requirement_string(self) -> str:
        req = f"{self.name}=={self.version.split('+', 1)[0]}"
        if self.marker:
            req += f"; {self.marker}"
        return req


WIN32: Final[str] = "sys_platform == 'win32'"
DARWIN: Final[str] = "sys_platform == 'darwin'"
LINUX: Final[str] = "sys_platform == 'linux'"
NOT_DARWIN: Final[str] = "sys_platform != 'darwin'"  # Linux + Windows
NOT_WIN32: Final[str] = "sys_platform != 'win32'"  # Linux + macOS

PLATFORM_MARKERS: dict[str, str] = {
    "pywin32": WIN32,
    "pywinpty": WIN32,
    "wmi": WIN32,
    "pypiwin32": WIN32,
    "windows-curses": WIN32,
    "win32api": WIN32,
    "win32com": WIN32,
    "pythoncom": WIN32,
    "winrt": WIN32,
    "winrt-runtime": WIN32,
    "comtypes": WIN32,
    "pyreadline": WIN32,
    "pyreadline3": WIN32,
    "directml": WIN32,
    "torch-directml": WIN32,
    "onnxruntime-directml": WIN32,
    "tensorflow-directml": WIN32,
    "tensorflow-directml-plugin": WIN32,
    "pyobjc": DARWIN,
    "pyobjc-core": DARWIN,
    "pyobjc-framework-cocoa": DARWIN,
    "pyobjc-framework-quartz": DARWIN,
    "pyobjc-framework-metal": DARWIN,
    "pyobjc-framework-metalperformanceshaders": DARWIN,
    "pyobjc-framework-coreml": DARWIN,
    "pyobjc-framework-vision": DARWIN,
    "mlx": DARWIN,
    "mlx-lm": DARWIN,
    "coremltools": DARWIN,
    "tensorflow-macos": DARWIN,
    "tensorflow-metal": DARWIN,
    "appnope": DARWIN,
    "mac-alias": DARWIN,
    "dmgbuild": DARWIN,
    "py2app": DARWIN,
    "inotify": LINUX,
    "inotify-simple": LINUX,
    "pyinotify": LINUX,
    "python-prctl": LINUX,
    "evdev": LINUX,
    "pynput-linux": LINUX,
    "rocm-smi": LINUX,
    "rocm-smi-lib": LINUX,
    "pytorch-rocm": LINUX,
    "torch-rocm": LINUX,
    "tensorflow-rocm": LINUX,
    "nvidia-cuda-runtime-cu11": NOT_DARWIN,
    "nvidia-cuda-runtime-cu12": NOT_DARWIN,
    "nvidia-cuda-cupti-cu11": NOT_DARWIN,
    "nvidia-cuda-cupti-cu12": NOT_DARWIN,
    "nvidia-cuda-nvcc-cu11": NOT_DARWIN,
    "nvidia-cuda-nvcc-cu12": NOT_DARWIN,
    "nvidia-cuda-nvrtc-cu11": NOT_DARWIN,
    "nvidia-cuda-nvrtc-cu12": NOT_DARWIN,
    "nvidia-cudnn-cu11": NOT_DARWIN,
    "nvidia-cudnn-cu12": NOT_DARWIN,
    "nvidia-nccl-cu11": NOT_DARWIN,
    "nvidia-nccl-cu12": NOT_DARWIN,
    "nvidia-cublas-cu11": NOT_DARWIN,
    "nvidia-cublas-cu12": NOT_DARWIN,
    "nvidia-cusparse-cu11": NOT_DARWIN,
    "nvidia-cusparse-cu12": NOT_DARWIN,
    "nvidia-cufft-cu11": NOT_DARWIN,
    "nvidia-cufft-cu12": NOT_DARWIN,
    "nvidia-curand-cu11": NOT_DARWIN,
    "nvidia-curand-cu12": NOT_DARWIN,
    "nvidia-cusolver-cu11": NOT_DARWIN,
    "nvidia-cusolver-cu12": NOT_DARWIN,
    "nvidia-nvtx-cu11": NOT_DARWIN,
    "nvidia-nvtx-cu12": NOT_DARWIN,
    "nvidia-nvjpeg-cu11": NOT_DARWIN,
    "nvidia-nvjpeg-cu12": NOT_DARWIN,
    "nvidia-ml-py": NOT_DARWIN,
    "nvidia-ml-py3": NOT_DARWIN,
    "pynvml": NOT_DARWIN,
    "nvidia-pyindex": NOT_DARWIN,
    "nvidia-tensorrt": NOT_DARWIN,
    "tensorrt": NOT_DARWIN,
    "tensorrt-llm": NOT_DARWIN,
    "onnxruntime-gpu": NOT_DARWIN,
    "cupy": NOT_DARWIN,
    "cupy-cuda11x": NOT_DARWIN,
    "cupy-cuda12x": NOT_DARWIN,
    "pycuda": NOT_DARWIN,
    "cuda-python": NOT_DARWIN,
    "triton": NOT_DARWIN,
    "triton-nightly": NOT_DARWIN,
    "cudf": LINUX,
    "cuml": LINUX,
    "cugraph": LINUX,
    "cuspatial": LINUX,
    "cupy-cuda": LINUX,
    "dask-cudf": LINUX,
    "rmm": LINUX,
    "intel-openmp": NOT_DARWIN,
    "mkl": NOT_DARWIN,
    "mkl-devel": NOT_DARWIN,
    "mkl-include": NOT_DARWIN,
    "intel-extension-for-pytorch": NOT_DARWIN,
    "intel-extension-for-tensorflow": NOT_DARWIN,
    "openvino": NOT_DARWIN,
    "openvino-dev": NOT_DARWIN,
    "dpctl": NOT_DARWIN,
    "dpnp": NOT_DARWIN,
    "mpi4py-mpich": LINUX,
    "horovod": NOT_DARWIN,
}

_PLATFORM_PREFIXES: dict[str, str] = {
    "pyobjc-framework-": DARWIN,
    "nvidia-cuda-": NOT_DARWIN,
    "nvidia-cu": NOT_DARWIN,
    "nvidia-nv": NOT_DARWIN,
    "cupy-cuda": NOT_DARWIN,
    "rocm-": LINUX,
    "winrt-": WIN32,
}


def _generate_cuda_suffixes() -> dict[str, str]:
    suffixes = {}

    for major in range(11, 16):
        suffixes[f"-cu{major}"] = NOT_DARWIN

        for minor in range(10):
            suffixes[f"-cu{major}{minor}"] = NOT_DARWIN

    return suffixes


_PLATFORM_SUFFIXES: dict[str, str] = {
    **_generate_cuda_suffixes(),
    "-rocm": LINUX,
    "-directml": WIN32,
    "-metal": DARWIN,
    "-macos": DARWIN,
}


def _normalize_package_name(package_name: str) -> str:
    return package_name.lower().replace("_", "-")


def _get_platform_marker(package_name: str) -> str | None:
    pkg_lower = _normalize_package_name(package_name)

    if pkg_lower in PLATFORM_MARKERS:
        return PLATFORM_MARKERS[pkg_lower]

    for prefix, marker in _PLATFORM_PREFIXES.items():
        if pkg_lower.startswith(prefix):
            return marker

    for suffix, marker in _PLATFORM_SUFFIXES.items():
        if pkg_lower.endswith(suffix):
            return marker

    return None


def is_platform_specific(package_name: str) -> bool:
    return _get_platform_marker(package_name) is not None


def get_all_platform_packages() -> dict[str, str]:
    return PLATFORM_MARKERS.copy()


def _normalized(path: object) -> str:
    """A comparable form of a path, whichever path-like the metadata API hands out."""
    return os.path.normcase(os.path.normpath(str(path)))


def _owning_distribution(
    module_file: Path,
    top_level: str,
    file_to_dist: dict[str, str],
    module_to_dist: dict[str, str],
) -> str | None:
    """The distribution that ships a loaded module.

    Looked up by the module's own file first: a top-level package can be shared by
    several distributions — ``langgraph`` is filled in by ``langgraph``,
    ``langgraph-prebuilt``, ``langgraph-sdk`` and ``langgraph-checkpoint`` alike — and
    a mapping keyed on the package name alone can only ever name one of them, so the
    others (the core one included) silently dropped out of the packaged requirements.
    The package-name mapping remains the fallback for modules whose file the metadata
    does not list, such as compiled extensions.
    """
    return file_to_dist.get(_normalized(module_file)) or module_to_dist.get(top_level)


def _site_packages() -> set[str]:
    site_packages: set[str] = set()

    for sp in site.getsitepackages():
        site_packages.add(sp)

    if hasattr(site, "getusersitepackages"):
        user_site = site.getusersitepackages()
        if user_site:
            site_packages.add(user_site)

    if hasattr(sys, "real_prefix") or (
        hasattr(sys, "base_prefix") and sys.base_prefix != sys.prefix
    ):
        for pattern in [
            Path(sys.prefix)
            / "lib"
            / f"python{sys.version_info.major}.{sys.version_info.minor}"
            / "site-packages",
            Path(sys.prefix) / "Lib" / "site-packages",  # Windows
        ]:
            if pattern.exists():
                site_packages.add(str(pattern))

    return site_packages


# multiprocessing and joblib load the script again as `__mp_main__`
_SCRIPT_NAMES: Final = ("__main__", "__mp_main__")
_LUML_DIR: Final = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + os.sep


def _import_root(mod_name: str, mod_path: Path) -> Path | None:
    if mod_name in _SCRIPT_NAMES:
        return mod_path
    top = sys.modules.get(mod_name.split(".")[0])
    top_file = getattr(top, "__file__", None)
    top_path = getattr(top, "__path__", None)
    if top_file is not None:
        return Path(top_file).parent if top_path is not None else Path(top_file)
    for entry in top_path or []:
        if mod_path.is_relative_to(entry):
            return Path(entry)
    return None


def _local_root(
    mod_name: str, mod_file: str, cwd: Path, excluded_dirs: list[Path]
) -> Path | None:
    """The import root of a module, relative to ``cwd``, if the module is local."""
    mod_path = Path(mod_file).resolve()
    if any(mod_path.is_relative_to(directory) for directory in excluded_dirs):
        return None
    try:
        rel_path = mod_path.relative_to(cwd)
    except ValueError:
        return None
    # a package may register a module whose file does not exist, as torch.ops does
    if rel_path.suffix != ".py" or _is_installed(rel_path) or not mod_path.is_file():
        return None
    root = _import_root(mod_name, Path(mod_file))
    if root is None:
        return None
    # resolve the folders but keep the root's own name: that is what is imported
    root = root.parent.resolve() / root.name
    if not root.is_relative_to(cwd) or root == cwd:
        return None
    # the root can lie elsewhere than the file that named it
    return None if _is_installed(root.relative_to(cwd)) else root.relative_to(cwd)


def _is_installed(rel_path: Path) -> bool:
    return (
        any(part.startswith(".") for part in rel_path.parts)
        or "site-packages" in rel_path.parts
    )


def find_local_modules(include_main: bool = False) -> list[str]:
    """Import roots of the loaded modules that live under the working directory.

    A root is the top-level package directory or single-file module a module is
    imported through, so ``src/mypkg/utils.py`` imported as ``mypkg.utils`` yields
    ``src/mypkg``. Paths are relative to the working directory, sorted, in POSIX
    form: fnnx splits module paths on ``/``, also on Windows.
    """
    site_packages = _site_packages()
    paths = sysconfig.get_paths()
    # located, not named: a local module may shadow a standard library name
    stdlib = [Path(paths[key]).resolve() for key in ("stdlib", "platstdlib")]
    cwd = Path.cwd().resolve()
    roots: set[str] = set()

    for mod_name, mod in list(sys.modules.items()):
        mod_file = getattr(mod, "__file__", None)
        if mod_file is None or mod_name in sys.builtin_module_names:
            continue
        # the SDK is installed at runtime and must not ship itself as local code
        if mod_name.split(".")[0] == "luml" or (
            not include_main and mod_name in _SCRIPT_NAMES
        ):
            continue
        if any(str(mod_file).startswith(sp) for sp in site_packages):
            continue
        root = _local_root(mod_name, mod_file, cwd, stdlib)
        if root is not None:
            roots.add(root.as_posix())

    return sorted(roots)


def _loaded_module_files() -> dict[str, tuple[str, Path]]:
    loaded: dict[str, tuple[str, Path]] = {}
    for mod_name, mod in list(sys.modules.items()):
        mod_file = getattr(mod, "__file__", None)
        if mod_file is not None and mod_name not in _SCRIPT_NAMES:
            loaded.setdefault(
                _normalized(os.path.realpath(mod_file)), (mod_name, Path(mod_file))
            )
    return loaded


def _explicit_module_root(entry: str, loaded: dict[str, tuple[str, Path]]) -> Path:
    path = Path(os.path.abspath(entry))
    if not path.exists():
        raise FileNotFoundError(f"extra_code_modules entry not found: {entry}")
    module_file = path / "__init__.py" if path.is_dir() else path
    if not module_file.exists():
        return path
    # a loaded module's import name decides, e.g. for a namespace package
    match = loaded.get(_normalized(os.path.realpath(module_file)))
    if match is not None and (root := _import_root(*match)) is not None:
        return Path(os.path.abspath(root))
    while path.parent != path and (path.parent / "__init__.py").exists():
        path = path.parent
    return path


def _warn_about_data_files(roots: list[Path]) -> None:
    found: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        names = sorted(
            file.relative_to(root).as_posix()
            for file in root.rglob("*")
            if file.is_file()
            and "__pycache__" not in file.relative_to(root).parts
            and file.suffix not in (".py", ".pyi")
            and file.name != "py.typed"
        )
        if names:
            found.append(f"{root} ({len(names)} files: {', '.join(names[:3])})")
    if found:
        _warn_user("Bundling non-Python files with the local code: " + "; ".join(found))


def _warn_user(message: str) -> None:
    warnings.warn(message, UserWarning, stacklevel=2, skip_file_prefixes=(_LUML_DIR,))


def add_local_modules(
    builder: "PyfuncBuilder",
    extra_code_modules: list[str] | Literal["auto"] | None,
    *,
    include_main: bool = False,
    exclude: Iterable[str] = (),
) -> None:
    """Bundle local code into the artifact's ``extra_modules``.

    ``"auto"`` bundles the import roots of the loaded local modules (see
    ``find_local_modules``) except the files in ``exclude``. A list names module
    files or package directories; each is widened to the root it is imported
    through. Errors are raised before anything is added.
    """
    if isinstance(extra_code_modules, str) and extra_code_modules != "auto":
        raise TypeError(
            "extra_code_modules must be 'auto', a list of paths, or None, "
            f"got {extra_code_modules!r}"
        )
    if not extra_code_modules:
        return
    auto = extra_code_modules == "auto"
    if auto:
        cwd = Path.cwd().resolve()
        excluded = {Path(path).resolve() for path in exclude}
        roots = [
            cwd / root
            for root in find_local_modules(include_main)
            if (cwd / root).resolve() not in excluded
        ]
        _warn_about_data_files(roots)
    else:
        loaded = _loaded_module_files()
        roots = [_explicit_module_root(entry, loaded) for entry in extra_code_modules]

    by_name: dict[str, Path] = {}
    for root in roots:
        name = root.stem if root.suffix == ".py" else root.name
        seen = by_name.setdefault(name, root)
        if seen.resolve() != root.resolve():
            hint = (
                " Pass [] to bundle nothing, or an explicit list that names only "
                "one of them."
                if auto
                else ""
            )
            raise ValueError(
                f"Local modules {seen} and {root} are both imported as {name!r}; "
                f"they would overwrite each other in the artifact.{hint}"
            )
    links = [str(root) for root in by_name.values() if root.is_symlink()]
    if links:
        # fnnx stores a link entry without its target
        _warn_user(
            "Local modules that are symbolic links will not be importable from the "
            "artifact: " + ", ".join(links)
        )
    for root in by_name.values():
        # fnnx names the bundled module after the last "/"-separated part
        builder.add_module(root.as_posix())


def find_dependencies() -> tuple[list[str], list[str]]:  # noqa: C901
    module_to_dist: dict[str, str] = {}
    file_to_dist: dict[str, str] = {}

    for dist in distributions():
        dist_name = dist.metadata["Name"]
        if dist_name is None:
            continue

        try:
            top_level = dist.read_text("top_level.txt")
            if top_level:
                for module_name in top_level.strip().split("\n"):
                    module_name = module_name.strip()
                    if module_name:
                        module_to_dist[module_name] = dist_name
        except FileNotFoundError:
            pass

        if dist.files:
            for file in dist.files:
                file_to_dist.setdefault(_normalized(dist.locate_file(file)), dist_name)
                if file.suffix == ".py":
                    parts = file.parts
                    if parts:
                        top_module = parts[0].replace(".py", "")
                        if top_module not in module_to_dist:
                            module_to_dist[top_module] = dist_name

    pip_packages: dict[str, Dependency] = {}

    for mod_name, mod in sys.modules.items():
        if mod is None or not hasattr(mod, "__file__") or mod.__file__ is None:
            continue
        if mod_name in sys.builtin_module_names:
            continue

        mod_path = Path(mod.__file__)

        top_level = mod_name.split(".")[0]

        owner = _owning_distribution(mod_path, top_level, file_to_dist, module_to_dist)
        if owner is None:
            continue

        pkg_version = None
        for name in [owner, top_level]:
            if name is None:
                continue
            try:
                pkg_version = version(name)
                dist_name = name
                break
            except Exception:
                pass

        if pkg_version is None or dist_name is None:
            continue

        key = dist_name.lower().replace("_", "-")

        if key not in pip_packages:
            marker = _get_platform_marker(dist_name)
            pip_packages[key] = Dependency(
                name=dist_name,
                version=pkg_version,
                marker=marker,
            )

    pip_requirements = sorted(
        dep.to_requirement_string() for dep in pip_packages.values()
    )

    if not pip_requirements:
        _warn_user(
            "No runtime dependencies were discovered; the saved artifact may fail "
            "to load in another environment. Provide explicit dependencies."
        )

    return pip_requirements, find_local_modules()


def _dep_pattern(name: str) -> re.Pattern:
    return re.compile(
        rf"""
        ^\s*                               # leading space
        {re.escape(name)}                 # package name
        (?:\[[^\]]+\])?                   # optional extras: [a,b]
        (?:                               # optional version spec(s)
            \s*
            (?:==|!=|<=|>=|<|>|~=)
            \s*
            [^;,\s]+
            (?:\s*,\s*
                (?:==|!=|<=|>=|<|>|~=)
                \s*
                [^;,\s]+
            )*
        )?
        (?:\s*;.*)?                       # optional environment marker
        \s*$                              # trailing space
        """,
        re.IGNORECASE | re.VERBOSE,
    )


def has_dependency(
    dependencies: Iterable[str],
    name: str,
) -> bool:
    pattern = _dep_pattern(name)
    return any(pattern.match(dep) for dep in dependencies)

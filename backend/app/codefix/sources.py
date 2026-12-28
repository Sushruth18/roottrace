"""The settings file: which service's code may be read, and where it is.

A TOML file (app/codefix/code_sources.toml by default; callers and tests may pass their
own path). It is the only place a service, a clone or a file is named.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.config import REPO_ROOT

DEFAULT_SOURCES_FILE = Path(__file__).with_name("code_sources.toml")


@dataclass(frozen=True)
class SourceFile:
    path: str  # inside the clone
    runtime_suffix: str  # the end of the path in a traceback


@dataclass(frozen=True)
class ServiceSource:
    clone: Path  # absolute
    clone_label: str  # for messages: as written in the file, or the folder name
    files: tuple[SourceFile, ...]
    test_file: str | None

    @property
    def readable(self) -> frozenset[str]:
        """Every path that may be read, and no other."""
        paths = {f.path for f in self.files}
        if self.test_file:
            paths.add(self.test_file)
        return frozenset(paths)


@dataclass(frozen=True)
class CodeSources:
    services: dict[str, ServiceSource]

    def get(self, service: str) -> ServiceSource | None:
        return self.services.get(service)


def safe_relative(value: object, what: str) -> str:
    """A plain relative path with forward slashes and no `..`."""
    if not isinstance(value, str) or not value.strip() or "\\" in value:
        raise ValueError(f"{what}: expected a relative path, got {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or str(path) != value:
        raise ValueError(f"{what}: {value!r} is not a plain relative path")
    return value


def _label(clone_text: str) -> str:
    """What to call the clone in a message: never an absolute path of this machine."""
    path = Path(clone_text)
    return (path.name or "clone") if path.is_absolute() else clone_text


def load_sources(path: Path | None = None, repo_root: Path = REPO_ROOT) -> CodeSources:
    """Read and check the settings. Raises ValueError for a file that is wrong."""
    with open(path or DEFAULT_SOURCES_FILE, "rb") as handle:
        data = tomllib.load(handle)
    services: dict[str, ServiceSource] = {}
    for name, entry in (data.get("services") or {}).items():
        clone_text = entry.get("clone")
        if not isinstance(clone_text, str) or not clone_text.strip():
            raise ValueError(f"services.{name}: clone is required")
        clone = Path(clone_text)
        if not clone.is_absolute():
            clone = repo_root / clone
        files = []
        for item in entry.get("files") or []:
            file_path = safe_relative(item.get("path"), f"services.{name}.files.path")
            suffix = safe_relative(
                item.get("runtime_suffix", file_path),
                f"services.{name}.files.runtime_suffix",
            )
            files.append(SourceFile(path=file_path, runtime_suffix=suffix))
        test_file = entry.get("test_file")
        if test_file is not None:
            test_file = safe_relative(test_file, f"services.{name}.test_file")
        services[name] = ServiceSource(
            clone=clone.resolve(),
            clone_label=_label(clone_text),
            files=tuple(files),
            test_file=test_file,
        )
    return CodeSources(services)

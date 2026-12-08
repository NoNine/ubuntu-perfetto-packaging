"""Contract-defined output paths for package generation and builds."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from source_model import filename_version


DEFAULT_OUTPUT_ROOT = Path("out")


@dataclass(frozen=True)
class OutputLayout:
    """A complete package output tree rooted at one caller-selected path."""

    root: Path = DEFAULT_OUTPUT_ROOT

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "root",
            Path(self.root).expanduser().resolve(),
        )

    @property
    def source_dir(self) -> Path:
        return self.root / "debian-source"

    @property
    def source_archive_cache_dir(self) -> Path:
        return self.root / "downloads" / "source"

    @property
    def release_dir(self) -> Path:
        return self.root / "release"

    def target_dir(self, target: str) -> Path:
        return self.root / target

    def build_dir(self, target: str) -> Path:
        return self.target_dir(target) / "debian" / "build"

    def dist_dir(self, target: str) -> Path:
        return self.target_dir(target) / "debian" / "dist"

    def release_archive_path(
        self,
        source: str,
        version: str,
        scope: str,
    ) -> Path:
        return self.release_dir / release_archive_name(source, version, scope)

    def release_checksum_path(
        self,
        source: str,
        version: str,
        scope: str,
    ) -> Path:
        return self.release_dir / release_checksum_name(source, version, scope)


def release_stem(source: str, version: str, scope: str) -> str:
    return f"{source}-{filename_version(version)}-{scope}"


def release_archive_name(source: str, version: str, scope: str) -> str:
    return f"{release_stem(source, version, scope)}.tar.gz"


def release_checksum_name(source: str, version: str, scope: str) -> str:
    return f"{release_archive_name(source, version, scope)}.sha256"

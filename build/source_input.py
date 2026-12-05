"""Acquire, verify, and prepare pinned upstream source for Debian packaging."""

from __future__ import annotations

import gzip
import http.client
import os
import posixpath
import shutil
import stat
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from packaging_common import SourcePackageError, run_checked, sha256_file
from source_model import PerfettoPin


DEFAULT_SOURCE_ARCHIVE_CACHE_DIR = (
    Path(__file__).resolve().parents[1] / "out" / "downloads" / "source"
)


@dataclass(frozen=True)
class PreparedSource:
    build_root: Path
    source_tree: Path
    upstream_archive: Path
    archive_size: int
    archive_sha256: str


def download_archive(pin: PerfettoPin, destination: Path) -> None:
    request = urllib.request.Request(
        pin.archive_url,
        headers={"User-Agent": "ubuntu-perfetto-packaging"},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                raise SourcePackageError(
                    f"upstream archive returned HTTP {status}"
                )
            with destination.open("wb") as output:
                shutil.copyfileobj(response, output, length=1024 * 1024)
    except SourcePackageError:
        raise
    except (OSError, http.client.HTTPException) as error:
        raise SourcePackageError(
            f"cannot download pinned upstream archive: {error}"
        ) from error


def source_archive_cache_path(
    pin: PerfettoPin,
    cache_dir: Path | None = None,
) -> Path:
    root = DEFAULT_SOURCE_ARCHIVE_CACHE_DIR if cache_dir is None else cache_dir
    return root / f"{pin.project}-{pin.commit}.tar.gz"


def acquire_source_archive(
    pin: PerfettoPin,
    *,
    archive_path: Path | None = None,
    refresh_source_archive: bool = False,
    cache_dir: Path | None = None,
) -> Path:
    if archive_path is not None and refresh_source_archive:
        raise SourcePackageError(
            "an explicit source archive cannot be combined with refresh"
        )
    if archive_path is not None:
        verify_archive_identity(archive_path, pin)
        return archive_path

    cache_root = (
        DEFAULT_SOURCE_ARCHIVE_CACHE_DIR if cache_dir is None else cache_dir
    )
    cache_path = source_archive_cache_path(pin, cache_root)
    try:
        cache_stat = cache_path.lstat()
    except FileNotFoundError:
        cache_stat = None
    except OSError as error:
        raise SourcePackageError(
            f"cannot inspect upstream archive cache entry: {error}"
        ) from error

    if cache_stat is not None and not refresh_source_archive:
        if not stat.S_ISREG(cache_stat.st_mode):
            raise SourcePackageError(
                f"upstream archive cache entry is not a regular file: {cache_path}"
            )
        verify_archive_identity(cache_path, pin)
        return cache_path

    if cache_stat is not None and stat.S_ISDIR(cache_stat.st_mode):
        raise SourcePackageError(
            f"upstream archive cache entry is a directory: {cache_path}"
        )

    try:
        cache_root.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{cache_path.name}.",
            suffix=".tmp",
            dir=cache_root,
        )
        os.close(descriptor)
    except OSError as error:
        raise SourcePackageError(
            f"cannot prepare upstream archive cache: {error}"
        ) from error

    temporary_path = Path(temporary_name)
    try:
        download_archive(pin, temporary_path)
        verify_archive_identity(temporary_path, pin)
        os.replace(temporary_path, cache_path)
    except OSError as error:
        raise SourcePackageError(
            f"cannot cache pinned upstream archive: {error}"
        ) from error
    finally:
        temporary_path.unlink(missing_ok=True)
    return cache_path


def verify_archive_identity(path: Path, pin: PerfettoPin) -> None:
    try:
        size = path.stat().st_size
    except OSError as error:
        raise SourcePackageError(
            f"cannot stat upstream archive: {error}"
        ) from error
    if size != pin.archive_size:
        raise SourcePackageError(
            f"upstream archive size mismatch: expected {pin.archive_size}, got {size}"
        )
    actual_sha256 = sha256_file(path)
    if actual_sha256 != pin.archive_sha256:
        raise SourcePackageError(
            "upstream archive SHA-256 mismatch: "
            f"expected {pin.archive_sha256}, got {actual_sha256}"
        )


def _normalized_member_name(name: str) -> str:
    normalized = posixpath.normpath(name)
    pure = PurePosixPath(normalized)
    if (
        normalized in ("", ".")
        or pure.is_absolute()
        or any(part in ("", ".", "..") for part in pure.parts)
    ):
        raise SourcePackageError(f"unsafe archive member path: {name}")
    return normalized


def _validate_link_target(member_name: str, target: str, root: str) -> None:
    target_path = PurePosixPath(target)
    if not target or target_path.is_absolute():
        raise SourcePackageError(
            f"unsafe link target in archive member {member_name}: {target}"
        )
    if member_name == root:
        combined = posixpath.normpath(target)
    else:
        combined = posixpath.normpath(
            posixpath.join(posixpath.dirname(member_name), target)
        )
    if combined != root and not combined.startswith(root + "/"):
        raise SourcePackageError(
            f"link escapes source root in archive member {member_name}: {target}"
        )


def validated_tar_members(
    archive: Path,
    *,
    expected_root: str,
) -> tuple[tarfile.TarFile, list[tarfile.TarInfo]]:
    try:
        tar = tarfile.open(archive, mode="r:*")
    except (OSError, tarfile.TarError) as error:
        raise SourcePackageError(f"cannot open archive {archive}: {error}") from error

    try:
        members = tar.getmembers()
        if not members:
            raise SourcePackageError(f"archive is empty: {archive}")
        seen: set[str] = set()
        validated: list[tarfile.TarInfo] = []
        for member in members:
            name = _normalized_member_name(member.name)
            if name in seen:
                raise SourcePackageError(f"duplicate archive member: {name}")
            seen.add(name)
            if not (name == expected_root or name.startswith(expected_root + "/")):
                raise SourcePackageError(
                    f"archive member outside expected root {expected_root}: {name}"
                )
            if not (
                member.isdir()
                or member.isreg()
                or member.issym()
                or member.islnk()
            ):
                raise SourcePackageError(
                    f"unsupported archive member type: {name}"
                )
            if member.issym():
                _validate_link_target(name, member.linkname, expected_root)
            if member.islnk():
                link = _normalized_member_name(member.linkname)
                if not (
                    link == expected_root or link.startswith(expected_root + "/")
                ):
                    raise SourcePackageError(
                        f"hardlink outside source root: {name} -> {member.linkname}"
                    )
            relative = name[len(expected_root) :].lstrip("/")
            if relative == "debian" or relative.startswith("debian/"):
                raise SourcePackageError(
                    f"upstream archive unexpectedly contains {relative}"
                )
            if relative == ".git" or relative.startswith(".git/"):
                raise SourcePackageError(
                    f"upstream archive unexpectedly contains {relative}"
                )
            validated.append(member)
        return tar, validated
    except Exception:
        tar.close()
        raise


def extract_tar(archive: Path, destination: Path, root: str) -> Path:
    tar, members = validated_tar_members(archive, expected_root=root)
    try:
        tar.extractall(path=destination, members=members)
    except (OSError, tarfile.TarError) as error:
        raise SourcePackageError(
            f"cannot extract archive {archive}: {error}"
        ) from error
    finally:
        tar.close()
    extracted = destination / root
    if not extracted.is_dir():
        raise SourcePackageError(f"archive did not produce expected root: {root}")
    return extracted


def verify_spot_checks(source_tree: Path, pin: PerfettoPin) -> None:
    for relative, expected in pin.spot_checks.items():
        path = source_tree / relative
        if not path.is_file():
            raise SourcePackageError(f"pinned source file is missing: {relative}")
        actual = sha256_file(path)
        if actual != expected:
            raise SourcePackageError(
                f"pinned source hash mismatch for {relative}: "
                f"expected {expected}, got {actual}"
            )


def reject_source_artifacts(source_tree: Path) -> None:
    prohibited_suffixes = {
        ".a",
        ".buildinfo",
        ".changes",
        ".deb",
        ".dsc",
        ".o",
        ".pyc",
        ".so",
    }
    for entry in source_tree.iterdir():
        if entry.name in {".git", "out"}:
            raise SourcePackageError(
                f"upstream source contains prohibited top-level entry: {entry.name}"
            )
    for entry in source_tree.rglob("*"):
        relative = entry.relative_to(source_tree)
        if "__pycache__" in relative.parts:
            raise SourcePackageError(
                f"upstream source contains cache directory: {relative}"
            )
        if entry.is_file() and entry.suffix in prohibited_suffixes:
            raise SourcePackageError(
                f"upstream source contains build artifact: {relative}"
            )


def _copy_packaging_tree(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise SourcePackageError(f"Debian packaging tree not found: {source}")
    destination.mkdir(parents=True)
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        target = destination / relative
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            target.mkdir(exist_ok=True)
            continue
        if not stat.S_ISREG(mode):
            raise SourcePackageError(
                f"Debian packaging tree contains a special file: {relative}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def _make_orig(source_parent: Path, source_directory: str, pin: PerfettoPin) -> Path:
    name = f"{pin.project}_{pin.upstream_version}.orig.tar.gz"
    tar_path = source_parent / f".{name}.tar"
    output_path = source_parent / name
    command = [
        "tar",
        "--sort=name",
        f"--mtime=@{pin.release_epoch}",
        "--owner=0",
        "--group=0",
        "--numeric-owner",
        "--format=gnu",
        "-cf",
        str(tar_path),
        "-C",
        str(source_parent),
        source_directory,
    ]
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    run_checked(command, env=env)
    try:
        with tar_path.open("rb") as source, output_path.open("xb") as raw_output:
            with gzip.GzipFile(
                filename="",
                mode="wb",
                compresslevel=9,
                fileobj=raw_output,
                mtime=0,
            ) as compressed:
                shutil.copyfileobj(source, compressed, length=1024 * 1024)
    finally:
        tar_path.unlink(missing_ok=True)
    return output_path


def prepare_source_tree(
    pin: PerfettoPin,
    packaging_dir: Path,
    work_root: Path,
    *,
    archive_path: Path | None = None,
    refresh_source_archive: bool = False,
) -> PreparedSource:
    download = work_root / "upstream.tar.gz"
    source_archive = acquire_source_archive(
        pin,
        archive_path=archive_path,
        refresh_source_archive=refresh_source_archive,
    )
    shutil.copy2(source_archive, download)
    verify_archive_identity(download, pin)

    extracted_parent = work_root / "extracted"
    extracted_parent.mkdir()
    archive_root = f"{pin.project}-{pin.commit}"
    extracted = extract_tar(download, extracted_parent, archive_root)
    verify_spot_checks(extracted, pin)
    reject_source_artifacts(extracted)

    build_root = work_root / "build"
    build_root.mkdir()
    source_tree = build_root / pin.source_directory
    shutil.move(str(extracted), source_tree)
    _make_orig(build_root, pin.source_directory, pin)
    _copy_packaging_tree(packaging_dir, source_tree / "debian")
    return PreparedSource(
        build_root=build_root,
        source_tree=source_tree,
        upstream_archive=download,
        archive_size=download.stat().st_size,
        archive_sha256=sha256_file(download),
    )

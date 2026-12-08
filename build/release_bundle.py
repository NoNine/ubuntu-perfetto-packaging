"""Create and transactionally publish deterministic release bundles."""

from __future__ import annotations

import gzip
import hashlib
import os
import stat
import tarfile
from pathlib import Path
from typing import Callable, Sequence

from artifact_publication import (
    PublicationError,
    publish_file_set,
    replace_path as _replace_path,
    validate_publication_destination,
)
from packaging_common import PackagingError, sha256_file


def validate_release_stage(
    source_stage: Path,
    owned_names: Sequence[str],
) -> tuple[str, ...]:
    names = tuple(sorted(owned_names))
    if not names or len(names) != len(set(names)):
        raise PackagingError("release bundle inputs must be a non-empty unique set")
    actual = {path.name for path in source_stage.iterdir()}
    if actual != set(names) or len(actual) != len(names):
        raise PackagingError(
            "release bundle inputs do not match the owned file set"
        )
    for name in names:
        path = source_stage / name
        mode = path.lstat().st_mode
        if not stat.S_ISREG(mode):
            raise PackagingError(
                f"release bundle input is not a regular file: {path}"
            )
    return names


def _tar_info(name: str, mode: int, mtime: int, size: int = 0) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.mode = mode
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = mtime
    info.size = size
    return info


def _write_archive(
    source_stage: Path,
    destination: Path,
    *,
    stem: str,
    names: Sequence[str],
    source_date_epoch: int,
) -> None:
    with destination.open("xb") as raw:
        with gzip.GzipFile(
            filename="",
            mode="wb",
            compresslevel=9,
            fileobj=raw,
            mtime=0,
        ) as compressed:
            with tarfile.open(
                fileobj=compressed,
                mode="w",
                format=tarfile.GNU_FORMAT,
            ) as archive:
                root_info = _tar_info(stem, 0o755, source_date_epoch)
                root_info.type = tarfile.DIRTYPE
                archive.addfile(root_info)
                for name in names:
                    path = source_stage / name
                    info = _tar_info(
                        f"{stem}/{name}",
                        0o644,
                        source_date_epoch,
                        path.stat().st_size,
                    )
                    with path.open("rb") as stream:
                        archive.addfile(info, stream)


def validate_release_archive(
    archive_path: Path,
    source_stage: Path,
    *,
    stem: str,
    names: Sequence[str],
    source_date_epoch: int,
) -> None:
    expected_members = [
        stem,
        *(f"{stem}/{name}" for name in names),
    ]
    try:
        with tarfile.open(archive_path, mode="r:gz") as archive:
            members = archive.getmembers()
            if [member.name for member in members] != expected_members:
                raise PackagingError(
                    "release bundle member inventory does not match its inputs"
                )
            root = members[0]
            if (
                not root.isdir()
                or root.mode != 0o755
                or root.uid != 0
                or root.gid != 0
                or root.uname != ""
                or root.gname != ""
                or root.mtime != source_date_epoch
            ):
                raise PackagingError(
                    "release bundle root metadata is not deterministic"
                )
            for member, name in zip(members[1:], names, strict=True):
                source = source_stage / name
                if (
                    not member.isreg()
                    or member.mode != 0o644
                    or member.uid != 0
                    or member.gid != 0
                    or member.uname != ""
                    or member.gname != ""
                    or member.mtime != source_date_epoch
                    or member.size != source.stat().st_size
                ):
                    raise PackagingError(
                        f"release bundle member metadata mismatch: {name}"
                    )
                stream = archive.extractfile(member)
                if stream is None:
                    raise PackagingError(
                        f"release bundle member has no content: {name}"
                    )
                digest = _sha256_stream(stream)
                if digest != sha256_file(source):
                    raise PackagingError(
                        f"release bundle member checksum mismatch: {name}"
                    )
    except (OSError, tarfile.TarError) as error:
        raise PackagingError(
            f"cannot validate release bundle {archive_path.name}: {error}"
        ) from error


def _sha256_stream(stream) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def stage_release_bundle(
    source_stage: Path,
    release_stage: Path,
    *,
    stem: str,
    owned_names: Sequence[str],
    source_date_epoch: int,
) -> tuple[str, str]:
    names = validate_release_stage(source_stage, owned_names)
    release_stage.mkdir(parents=True, exist_ok=True)
    if any(release_stage.iterdir()):
        raise PackagingError(f"release stage is not empty: {release_stage}")
    archive_name = f"{stem}.tar.gz"
    checksum_name = f"{archive_name}.sha256"
    temporary = release_stage / f".{archive_name}.tmp"
    try:
        _write_archive(
            source_stage,
            temporary,
            stem=stem,
            names=names,
            source_date_epoch=source_date_epoch,
        )
        validate_release_archive(
            temporary,
            source_stage,
            stem=stem,
            names=names,
            source_date_epoch=source_date_epoch,
        )
        os.replace(temporary, release_stage / archive_name)
    finally:
        temporary.unlink(missing_ok=True)
    digest = sha256_file(release_stage / archive_name)
    (release_stage / checksum_name).write_text(
        f"{digest}  {archive_name}\n",
        encoding="utf-8",
    )
    return archive_name, checksum_name


def validate_release_publication(
    release_dir: Path,
    owned_names: Sequence[str],
    *,
    no_clobber: bool = False,
) -> None:
    try:
        validate_publication_destination(
            release_dir,
            owned_names,
            no_clobber=no_clobber,
        )
    except PublicationError as error:
        raise PackagingError(str(error)) from error


def publish_release_bundle(
    release_stage: Path,
    release_dir: Path,
    owned_names: Sequence[str],
    *,
    no_clobber: bool = False,
    replace_path: Callable[[Path, Path], None] = _replace_path,
) -> list[str]:
    try:
        return publish_file_set(
            release_stage,
            release_dir,
            owned_names=list(owned_names),
            publication_order=list(owned_names),
            withdrawal_order=list(owned_names),
            no_clobber=no_clobber,
            context="release",
            replace=replace_path,
        )
    except PublicationError as error:
        raise PackagingError(str(error)) from error

"""Shared primitives for Debian package generation and publication."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path


class PackagingError(RuntimeError):
    """A bounded package workflow failure."""


class SourcePackageError(PackagingError):
    """A source-package workflow failure."""


class BinaryPackageError(PackagingError):
    """A binary-package workflow failure."""


class PublicationError(PackagingError):
    """An artifact-set publication failure."""


RELATION_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]*")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_deb822(text: str) -> dict[str, str]:
    fields: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if not line:
            break
        if line[0] in " \t":
            if current is None:
                raise PackagingError("deb822 continuation without a field")
            fields[current].append(line.strip())
            continue
        if ":" not in line:
            raise PackagingError(f"invalid deb822 field: {line}")
        key, value = line.split(":", 1)
        current = key.strip()
        initial = value.strip()
        fields[current] = [initial] if initial else []
    return {key: "\n".join(value) for key, value in fields.items()}


def split_relations(value: str) -> list[str]:
    return [part.strip() for part in re.split(r",(?![^<]*>)", value) if part.strip()]


def relation_name(value: str) -> str:
    match = RELATION_NAME_RE.match(value.strip())
    return match.group(0) if match else ""


def run_checked(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 300,
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PackagingError(
            f"command failed to start: {' '.join(command)}: {error}"
        ) from error
    if result.returncode != 0:
        detail = result.stdout.strip().splitlines()
        tail = " | ".join(detail[-8:])
        raise PackagingError(
            f"command failed ({result.returncode}): {' '.join(command)}"
            + (f": {tail}" if tail else "")
        )
    return result


def parse_checksums_file(path: Path) -> dict[str, str]:
    checksums: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise PackagingError(f"cannot read checksums file: {error}") from error
    for line in lines:
        match = re.fullmatch(r"([0-9a-f]{64})  ([^/\\]+)", line)
        if not match:
            raise PackagingError(f"invalid checksum line: {line}")
        digest, name = match.groups()
        if name in checksums:
            raise PackagingError(f"duplicate checksum entry: {name}")
        checksums[name] = digest
    return checksums


def write_checksums(path: Path, hashes: dict[str, str]) -> None:
    lines = [f"{digest}  {name}" for name, digest in sorted(hashes.items())]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def os_release() -> str:
    try:
        values = {}
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value.strip().strip('"')
        return values.get("PRETTY_NAME", "unknown")
    except OSError:
        return "unknown"

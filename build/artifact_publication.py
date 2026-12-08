"""Transactionally publish a validated set of regular files."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Callable, Sequence

from packaging_common import PublicationError


def replace_path(source: Path, destination: Path) -> None:
    os.replace(source, destination)


def _validate_order(
    owned_names: Sequence[str],
    order: Sequence[str],
    label: str,
) -> None:
    if len(order) != len(owned_names) or set(order) != set(owned_names):
        raise PublicationError(f"{label} does not match the owned file set")


def validate_publication_destination(
    out_dir: Path,
    owned_names: Sequence[str],
    *,
    no_clobber: bool = False,
) -> None:
    names = list(owned_names)
    if not names or len(names) != len(set(names)):
        raise PublicationError("owned file set must contain unique names")

    out_exists = os.path.lexists(out_dir)
    if out_exists:
        out_mode = out_dir.lstat().st_mode
        if not stat.S_ISDIR(out_mode):
            raise PublicationError(
                f"output path exists but is not a directory: {out_dir}"
            )

    existing: list[str] = []
    for name in names:
        destination = out_dir / name
        if not os.path.lexists(destination):
            continue
        mode = destination.lstat().st_mode
        if not stat.S_ISREG(mode):
            raise PublicationError(
                f"owned output path is not a regular file: {destination}"
            )
        if no_clobber:
            existing.append(name)
    if existing:
        raise PublicationError(
            f"refusing to clobber existing owned output: {sorted(existing)}"
        )


def publish_file_set(
    stage: Path,
    out_dir: Path,
    *,
    owned_names: Sequence[str],
    publication_order: Sequence[str],
    withdrawal_order: Sequence[str],
    no_clobber: bool = False,
    context: str,
    replace: Callable[[Path, Path], None] = replace_path,
) -> list[str]:
    _validate_order(owned_names, publication_order, "publication order")
    _validate_order(owned_names, withdrawal_order, "withdrawal order")
    stage_names = {path.name for path in stage.iterdir()}
    if stage_names != set(owned_names) or len(stage_names) != len(owned_names):
        raise PublicationError("staged file set does not match the owned file set")

    validate_publication_destination(
        out_dir,
        owned_names,
        no_clobber=no_clobber,
    )
    out_exists = os.path.lexists(out_dir)

    created_output = False
    if not out_exists:
        out_dir.mkdir(parents=True)
        created_output = True

    try:
        with tempfile.TemporaryDirectory(
            prefix=f".perfetto-{context}-publish-",
            dir=out_dir,
        ) as transaction_name:
            transaction = Path(transaction_name)
            incoming = transaction / "incoming"
            backup = transaction / "backup"
            incoming.mkdir()
            backup.mkdir()
            for name in owned_names:
                shutil.copy2(stage / name, incoming / name)

            existing_names = {
                name for name in owned_names if os.path.lexists(out_dir / name)
            }
            moved_to_backup: list[str] = []
            published: list[str] = []
            try:
                for name in withdrawal_order:
                    if name not in existing_names:
                        continue
                    replace(out_dir / name, backup / name)
                    moved_to_backup.append(name)
                for name in publication_order:
                    replace(incoming / name, out_dir / name)
                    published.append(name)
            except Exception as error:
                rollback_errors: list[str] = []
                for name in reversed(published):
                    try:
                        (out_dir / name).unlink(missing_ok=True)
                    except OSError as rollback_error:
                        rollback_errors.append(str(rollback_error))
                for name in reversed(withdrawal_order):
                    if name not in moved_to_backup:
                        continue
                    try:
                        replace(backup / name, out_dir / name)
                    except OSError as rollback_error:
                        rollback_errors.append(str(rollback_error))
                detail = (
                    f"; rollback errors: {' | '.join(rollback_errors)}"
                    if rollback_errors
                    else "; prior owned set restored"
                )
                raise PublicationError(
                    f"{context} publication failed: {error}{detail}"
                ) from error
    except Exception:
        if created_output:
            shutil.rmtree(out_dir, ignore_errors=True)
        raise

    return list(publication_order)

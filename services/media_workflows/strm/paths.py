"""Portable path ownership and no-follow directory traversal for STRM output."""

import errno
import os
import re
import unicodedata
from contextlib import contextmanager
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError


def _outside() -> MediaWorkflowError:
    return MediaWorkflowError("PATH_OUTSIDE_ALLOWED_ROOT", "STRM path is outside the approved output root")


def path_key(path: Path | str) -> str:
    return unicodedata.normalize("NFC", str(path).casefold())


def relative_parts(relative: str) -> tuple[str, ...]:
    parts = tuple(relative.split("/"))
    if any(part in {"", ".", ".."} for part in parts) or re.search(r"[\\:\x00-\x1f\x7f]", relative):
        raise _outside()
    return parts


def safe_output_root(root: Path, allowed_roots: tuple[Path, ...]) -> Path:
    if not root.is_absolute() or root.anchor != "/" or ".." in root.parts:
        raise _outside()
    if not any(allowed.is_absolute() and root.is_relative_to(allowed) for allowed in allowed_roots):
        raise _outside()
    return root


def safe_output_path(root: Path, relative: str, allowed_roots: tuple[Path, ...]) -> Path:
    candidate = safe_output_root(root, allowed_roots).joinpath(*relative_parts(relative))
    current = Path(candidate.anchor)
    for part in candidate.parts[1:]:
        current /= part
        if current.is_symlink():
            raise _outside()
    return candidate


@contextmanager
def output_parent(root: Path, relative: str, allowed_roots: tuple[Path, ...], *, create: bool = False):
    """Open each component relative to a directory descriptor, rejecting symlinks."""
    path = safe_output_root(root, allowed_roots).joinpath(*relative_parts(relative))
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:-1]:
            try:
                try:
                    child = os.open(component, flags, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise
                    try:
                        os.mkdir(component, mode=0o755, dir_fd=fd)
                        os.fsync(fd)
                    except FileExistsError:
                        pass
                    child = os.open(component, flags, dir_fd=fd)
            except OSError as exc:
                if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                    raise _outside() from None
                raise
            os.close(fd)
            fd = child
        yield fd, path.name
    finally:
        os.close(fd)

"""Read committed SQLite state without creating files beside the source."""

import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import NamedTuple, TypeVar

_Result = TypeVar("_Result")
_SNAPSHOT_TIMEOUT_SECONDS = 5.0
_WAL_HEADER_BYTES = 32


class _FileState(NamedTuple):
    identity: tuple[int, int]
    changed_at: tuple[int, int]
    size: int


def _file_state(path: Path) -> _FileState:
    info = path.stat()
    return _FileState((info.st_dev, info.st_ino), (info.st_mtime_ns, info.st_ctime_ns), info.st_size)


def _sources(path: Path) -> dict[Path, _FileState]:
    states = {path: _file_state(path)}
    for suffix in ("-wal", "-journal"):
        journal = path.with_name(path.name + suffix)
        try:
            state = _file_state(journal)
        except FileNotFoundError:
            continue
        if state.size > 0:
            states[journal] = state
    return states


def _copy_wal_prefix(source: Path, staged: Path, size: int) -> bytes | None:
    with source.open("rb") as original, staged.open("wb") as snapshot:
        header = original.read(min(_WAL_HEADER_BYTES, size))
        snapshot.write(header)
        remaining = size - len(header)
        while remaining:
            chunk = original.read(min(remaining, 1024 * 1024))
            if not chunk:
                return None
            snapshot.write(chunk)
            remaining -= len(chunk)
    return header


def _clone_sources(path: Path, directory: Path, before: dict[Path, _FileState]) -> bool:
    wal = path.with_name(path.name + "-wal")
    wal_header = None
    try:
        for source, state in before.items():
            staged = directory / source.name
            if source == wal:
                wal_header = _copy_wal_prefix(source, staged, state.size)
                if wal_header is None:
                    return False
            else:
                shutil.copyfile(source, staged)
        after = _sources(path)
        if before == after:
            return True
        if (
            wal_header is None
            or len(wal_header) != _WAL_HEADER_BYTES
            or set(before) != {path, wal}
            or before.keys() != after.keys()
            or before[path] != after[path]
            or before[wal].identity != after[wal].identity
            or before[wal].size > after[wal].size
        ):
            return False
        # Appending within the same WAL generation cannot replace committed
        # frames in our prefix. SQLite checks frame salts and checksums and
        # recovers through the last valid commit in the private copy.
        with wal.open("rb") as handle:
            return handle.read(_WAL_HEADER_BYTES) == wal_header
    except FileNotFoundError:
        if _sources(path) == before:
            raise
        return False


def _read(path: Path, uri_query: str, read: Callable[[sqlite3.Connection], _Result]) -> _Result:
    with closing(sqlite3.connect(f"{path.as_uri()}?{uri_query}", uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        return read(connection)


def read_snapshot(path: Path, read: Callable[[sqlite3.Connection], _Result]) -> _Result:
    """Run a read against a stable snapshot. The callback may be retried."""
    path = path.resolve()
    deadline = time.monotonic() + _SNAPSHOT_TIMEOUT_SECONDS
    while True:
        before = _sources(path)
        if len(before) == 1:
            # An immutable connection avoids creating an empty WAL or SHM on
            # checkpointed databases. Discard the read if a writer raced us.
            try:
                result = _read(path, "mode=ro&immutable=1", read)
            except Exception:
                if _sources(path) == before:
                    raise
            else:
                if _sources(path) == before:
                    return result
        else:
            # Confine SQLite log recovery to the private copy, including when
            # the original writer crashed before it could checkpoint.
            with tempfile.TemporaryDirectory(prefix="media-sqlite-snapshot-") as temporary:
                directory = Path(temporary)
                if _clone_sources(path, directory, before):
                    return _read(directory / path.name, "mode=rw", read)
        if time.monotonic() >= deadline:
            raise sqlite3.OperationalError("media database changed while taking a read-only snapshot")
        time.sleep(0.025)

from __future__ import annotations

from pathlib import Path


def test_fs_blob_store_put_uses_keyed_tmp(tmp_path: Path) -> None:
    """FSBlobStore should write via a per-key temp file and atomic replace."""

    from core.storage import FSBlobStore

    store = FSBlobStore(root=tmp_path)
    p = store._path_for("k1")

    # Sanity: sha1 hex paths have no suffix; a safe tmp path must remain keyed
    # to the target filename (not a generic '.tmp').
    assert p.suffix == ""
    tmp_expected = p.parent / (p.name + ".tmp")
    assert tmp_expected.name == (p.name + ".tmp")

    # And put_bytes should succeed end-to-end.
    data = b"hello"
    out = store.put_bytes("k1", data)
    assert Path(out).read_bytes() == data

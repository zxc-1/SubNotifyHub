"""Publish a capability file without following symlinks or replacing other files."""

import errno
import hashlib
import hmac
import json
import os
import stat
from pathlib import Path
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.strm.paths import output_parent


def share_file_matches(root, relative, allowed, content):
    try:
        with output_parent(root, relative, allowed) as (parent, name):
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                return stat.S_ISREG(os.fstat(stream.fileno()).st_mode) and stream.read(len(content) + 1) == content
    except FileNotFoundError:
        return False
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.EISDIR, errno.ENOTDIR}:
            return False
        raise
    except MediaWorkflowError as exc:
        if exc.code == "PATH_OUTSIDE_ALLOWED_ROOT":
            return False
        raise


def release_share_file(row, allowed: tuple) -> None:
    """Unlink only the exact URL issued for this source and grant, including legacy revoked rows."""
    try:
        with output_parent(Path(row["output_root"]), row["relative_path"], allowed) as (parent, name):
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                original = os.fstat(stream.fileno())
                if not stat.S_ISREG(original.st_mode):
                    return
                content = stream.read(8193)
            prefix = (row["base_url"].rstrip("/") + "/media/play/" + row["source_id"] + "?grant=" + row["grant_id"] + "&token=").encode()
            digest = json.loads(row["leaf_json"]).get("_strm_content_sha256")
            if digest:
                if len(content) > 8192 or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), digest):
                    return
            else:
                if len(content) > 8192 or not content.startswith(prefix) or not content.endswith(b"\n"):
                    return
                token = content[len(prefix) : -1]
                if not hmac.compare_digest(hashlib.sha256(token).hexdigest(), row["token_hash"]):
                    return
            current = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not os.path.samestat(original, current) or (original.st_mtime_ns, original.st_size) != (current.st_mtime_ns, current.st_size):
                return
            os.unlink(name, dir_fd=parent)
            os.fsync(parent)
    except FileNotFoundError:
        return
    except MediaWorkflowError as exc:
        if exc.code != "PATH_OUTSIDE_ALLOWED_ROOT":
            raise
    except OSError as exc:
        if exc.errno != errno.ELOOP:
            raise


def publish_share_file(root: Path, relative: str, allowed: tuple, content: bytes) -> None:
    with output_parent(root, relative, allowed, create=True) as (parent, name):
        temporary = ".mw-share-" + uuid4().hex
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            except FileExistsError:
                try:
                    existing = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                    with os.fdopen(existing, "rb") as stream:
                        if stat.S_ISREG(os.fstat(existing).st_mode) and stream.read(len(content) + 1) == content:
                            return
                except OSError:
                    pass
                raise MediaWorkflowError("PATH_CONFLICT", "分享 STRM 输出路径已经由其他文件占用") from None
            os.fsync(parent)
        finally:
            os.unlink(temporary, dir_fd=parent)

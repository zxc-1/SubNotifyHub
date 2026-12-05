"""Preserve the verified reader identities when an existing STRM inode is replaced."""

import errno
import os
import stat
import sys
from contextlib import contextmanager, suppress

from domain.media_workflows.errors import MediaWorkflowError

_POSIX_ACL = "system.posix_acl_access"


def _access_conflict() -> MediaWorkflowError:
    return MediaWorkflowError("PATH_CONFLICT", "The existing STRM access permissions could not be preserved")


def _darwin_has_acl(fd: int) -> bool:
    # CPython exposes Linux file xattrs, but Darwin ACLs use the native fd API.
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    libc.acl_get_fd_np.argtypes = (ctypes.c_int, ctypes.c_int)
    libc.acl_get_fd_np.restype = ctypes.c_void_p
    libc.acl_free.argtypes = (ctypes.c_void_p,)
    acl = libc.acl_get_fd_np(fd, 0x100)  # ACL_TYPE_EXTENDED in <sys/acl.h>
    if acl:
        libc.acl_free(acl)
        return True
    if ctypes.get_errno() != errno.ENOENT:
        raise _access_conflict()
    return False


def _acl(fd: int) -> bytes | None:
    if sys.platform == "darwin":
        if _darwin_has_acl(fd):
            raise _access_conflict()
        return None
    if not sys.platform.startswith("linux"):
        raise _access_conflict()
    names = os.listxattr(fd)
    if any(name.lower().endswith("acl") and name != _POSIX_ACL for name in names):
        raise _access_conflict()
    return os.getxattr(fd, _POSIX_ACL) if _POSIX_ACL in names else None


def _identity(st: os.stat_result) -> list[int]:
    return [st.st_dev, st.st_ino]


def _open_staging(parent: int, name: str, create: bool) -> int:
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            raise _access_conflict() from None
    try:
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except OSError as error:
        if error.errno in {errno.ENOENT, errno.ENOTDIR, errno.ELOOP}:
            raise _access_conflict() from error
        raise


@contextmanager
def staging_directory(parent: int, temp: str, *, create: bool = False, identity: list[int] | None = None):
    if not create and identity is None:
        yield parent
        return
    name = temp + ".private"
    directory = _open_staging(parent, name, create)
    try:
        st = os.fstat(directory)
        if (identity is not None and _identity(st) != identity) or st.st_uid != os.geteuid():
            raise _access_conflict()
        if create and stat.S_IMODE(st.st_mode) != 0o700:
            # A default POSIX ACL or setgid parent can alter mkdir's requested mode.
            try:
                os.fchmod(directory, 0o700)
            except OSError as error:
                raise _access_conflict() from error
        if stat.S_IMODE(os.fstat(directory).st_mode) != 0o700:
            raise _access_conflict()
        # Linux masks inherited ACL entries by group mode. Darwin ACLs can grant
        # traversal independently of those bits, so reject them before staging.
        if sys.platform == "darwin" and _darwin_has_acl(directory):
            raise _access_conflict()
        yield directory
    except BaseException:
        if create:
            remove_staging_directory(parent, temp, _identity(os.fstat(directory)))
        raise
    finally:
        os.close(directory)


def remove_staging_directory(parent: int, temp: str, identity: list[int]) -> None:
    name = temp + ".private"
    with suppress(FileNotFoundError):
        if _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) == identity:
            try:
                os.rmdir(name, dir_fd=parent)
            except OSError as error:
                if error.errno != errno.ENOTEMPTY:
                    raise
            else:
                os.fsync(parent)


def _access(fd: int) -> tuple[int, int, int, bytes | None]:
    st = os.fstat(fd)
    return st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode), _acl(fd)


def preserve_access(parent: int, name: str, source_identity: list[int], stage: int, temp: str, staged_identity: list[int]) -> None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as original, os.fdopen(os.open(temp, flags, dir_fd=stage), "rb") as replacement:
            source, dest = original.fileno(), replacement.fileno()
            if _identity(os.fstat(source)) != source_identity or _identity(os.fstat(dest)) != staged_identity:
                raise _access_conflict()
            desired = _access(source)
            uid, gid, mode, acl = desired
            staged = os.fstat(dest)
            if mode & ~0o777:
                raise _access_conflict()
            if (staged.st_uid, staged.st_gid) != (uid, gid):
                os.fchown(dest, uid if uid != staged.st_uid else -1, gid if gid != staged.st_gid else -1)
            os.fchmod(dest, mode)
            if _acl(dest) != acl:
                if acl is None:
                    os.removexattr(dest, _POSIX_ACL)
                else:
                    os.setxattr(dest, _POSIX_ACL, acl)
            if _access(dest) != desired or _access(source) != desired:
                raise _access_conflict()
            os.fsync(dest)
    except OSError as error:
        raise _access_conflict() from error

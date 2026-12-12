"""Private local storage paths; never chmod unrelated ancestor directories.

The application requires a dedicated, application-owned database directory.
Directory descriptors and O_NOFOLLOW prevent following symlink components.
These controls protect against other OS identities, not a compromised process
running as the same account or a host administrator.
"""

from __future__ import annotations

import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path


class StorageError(ValueError):
    pass


_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_DATABASE_FILE = re.compile(r".+\.(?:db|sqlite|sqlite3)(?:-(?:wal|shm|journal))?$")


def _absolute(path: Path | str) -> Path:
    if ".." in Path(path).parts:
        raise StorageError("Storage paths cannot contain parent-directory traversal")
    result = Path(os.path.abspath(os.fspath(path)))
    if result == result.parent or not result.name or "\x00" in str(result):
        raise StorageError("Choose a database file inside a dedicated private directory")
    return result


@contextmanager
def _parent(path: Path, *, create: bool):
    descriptor = os.open(path.anchor, _DIRECTORY_FLAGS)
    try:
        for part in path.parent.parts[1:]:
            try:
                following = os.open(part, _DIRECTORY_FLAGS, dir_fd=descriptor)
            except FileNotFoundError:
                if not create:
                    raise StorageError("The private storage directory does not exist") from None
                try:
                    os.mkdir(part, 0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
                following = os.open(part, _DIRECTORY_FLAGS, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = following
        yield descriptor
    except OSError as error:
        raise StorageError("Storage paths must use real accessible directories and regular files") from error
    finally:
        os.close(descriptor)


def _private_parent(descriptor: int, filename: str) -> None:
    info = os.fstat(descriptor)
    if info.st_uid != os.getuid():
        raise StorageError("The storage directory must belong to the application account")
    if stat.S_IMODE(info.st_mode) != 0o700:
        allowed = {filename, filename + "-wal", filename + "-shm", filename + "-journal", ".gitkeep"}
        if any(name not in allowed and _DATABASE_FILE.fullmatch(name) is None for name in os.listdir(descriptor)):
            raise StorageError("Use a dedicated private directory; unrelated directory permissions were not changed")
        os.fchmod(descriptor, 0o700)


def _check_regular(descriptor: int, *, private: bool, owned: bool = True) -> None:
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise StorageError("Storage files must be regular files without additional hard links")
    if owned and info.st_uid != os.getuid():
        raise StorageError("The storage file must belong to the application account")
    if private and stat.S_IMODE(info.st_mode) & 0o077:
        raise StorageError("The storage file must be private to its owner")


def prepare_database_path(path: Path | str, *, create: bool = True) -> Path:
    """Prepare only the immediate DB directory, DB and existing SQLite sidecars.

    Existing private directories remain unchanged. A permissive directory is
    tightened only if it contains database-family files and .gitkeep, otherwise
    the operation refuses instead of changing a shared/home/repository directory.
    Call before SQLite opens, after PRAGMAs, and after writes create sidecars.
    """
    path = _absolute(path)
    with _parent(path, create=create) as parent:
        _private_parent(parent, path.name)
        for name in (path.name, path.name + "-wal", path.name + "-shm", path.name + "-journal"):
            try:
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=parent)
            except FileNotFoundError:
                if name != path.name:
                    continue
                if not create:
                    raise StorageError("The database does not exist") from None
                try:
                    descriptor = os.open(
                        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                        0o600, dir_fd=parent,
                    )
                except FileExistsError:
                    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=parent)
            try:
                _check_regular(descriptor, private=False)
                os.fchmod(descriptor, 0o600)
            finally:
                os.close(descriptor)
    return path


def create_private_file(path: Path | str) -> Path:
    """Create one exclusive 0600 file in a dedicated 0700 directory."""
    path = _absolute(path)
    with _parent(path, create=True) as parent:
        _private_parent(parent, path.name)
        descriptor = os.open(
            path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600, dir_fd=parent,
        )
        try:
            _check_regular(descriptor, private=True)
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
    return path


def validate_private_file(path: Path | str) -> Path:
    """Read-only validation: never create a file or change its permissions."""
    path = _absolute(path)
    with _parent(path, create=False) as parent:
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=parent)
        try:
            _check_regular(descriptor, private=True)
        finally:
            os.close(descriptor)
    return path


def read_trusted_checkpoint(path: Path | str) -> bytes:
    """Read an operator-designated external checkpoint without modifying it.

    A different account may control this file. Its trust comes from that
    independent custody, not this permission check or an unkeyed hash.
    """
    path = _absolute(path)
    with _parent(path, create=False) as parent:
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=parent)
        try:
            _check_regular(descriptor, private=False, owned=False)
            if os.fstat(descriptor).st_mode & 0o022:
                raise StorageError("A trusted checkpoint must not be writable by group or other users")
            result = os.read(descriptor, 65537)
            if len(result) > 65536:
                raise StorageError("The checkpoint exceeds the size limit")
            return result
        finally:
            os.close(descriptor)

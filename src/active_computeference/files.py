"""Finite regular-file reads for retained artifacts and execution inputs."""

import errno
import os
import stat
from pathlib import Path


class UnstableReadError(ValueError):
    """The opened regular file's identity or metadata changed during its read."""


def _budget(maximum):
    if type(maximum) is not int or maximum < 0:
        raise ValueError("file read budget must be a nonnegative integer")


def _signature(item):
    return (item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns, item.st_ctime_ns)


def _read_descriptor(descriptor, maximum, *, expected=None):
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if expected is not None and _signature(before) != _signature(expected):
            raise UnstableReadError("opened project file differs from its observed path identity")
        if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
            raise ValueError("input must be a bounded regular file")
        payload = stream.read(maximum + 1)
        after = os.fstat(stream.fileno())
        if len(payload) > maximum or len(payload) != before.st_size:
            raise ValueError("file changed or exceeded its budget while reading")
        if _signature(before) != _signature(after):
            raise UnstableReadError("file changed or exceeded its budget while reading")
        return payload


def read_regular(path: Path | str, maximum: int) -> bytes:
    path = Path(path)
    _budget(maximum)
    if path.is_symlink():
        raise ValueError("regular-file reader refuses symlinks")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    return _read_descriptor(descriptor, maximum)


def read_project_regular(root: Path | str, relative: Path | str, maximum: int) -> bytes:
    """Read below one project descriptor without following any selected link.

    Root resolution selects the explicit project; every descendant directory and
    the final regular file are opened relative to already held descriptors.
    """
    _budget(maximum)
    relative = Path(relative)
    if (
        relative.is_absolute() or not relative.parts or ".." in relative.parts
        or "\\" in str(relative) or len(str(relative).encode()) > 4096
    ):
        raise ValueError("project file must have a safe relative path")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(Path(root).resolve(), directory_flags)
    try:
        for component in relative.parts[:-1]:
            try:
                child = os.open(component, directory_flags, dir_fd=descriptor)
            except OSError as error:
                if error.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise ValueError("project file reader refuses symlinks or non-directory parents") from error
                raise
            os.close(descriptor)
            descriptor = child
        name = relative.parts[-1]
        before = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
        if stat.S_ISLNK(before.st_mode):
            raise ValueError("project file reader refuses symlinks")
        try:
            source = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=descriptor)
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise ValueError("project file reader refuses symlinks") from error
            raise
        payload = _read_descriptor(source, maximum, expected=before)
        after = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
        if _signature(before) != _signature(after):
            raise UnstableReadError("project path changed during its exact read")
        return payload
    finally:
        os.close(descriptor)

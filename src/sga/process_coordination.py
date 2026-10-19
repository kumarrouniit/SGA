import fcntl
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager

from sga.config import Settings


@contextmanager
def single_worker_operation(settings: Settings) -> Iterator[None]:
    configured_workers = os.environ.get("WEB_CONCURRENCY")
    if configured_workers is not None:
        try:
            worker_count = int(configured_workers)
        except ValueError as exc:
            raise RuntimeError("WEB_CONCURRENCY must be the integer 1") from exc
        if worker_count != 1:
            raise RuntimeError(
                "This service requires one worker while budget coordination is process-local"
            )
    if settings.worker_count != 1:
        raise RuntimeError(
            "This service requires one worker while budget coordination is process-local"
        )

    lock_path = settings.coordination_lock_file
    if not lock_path.is_absolute() or not lock_path.parent.is_dir():
        raise RuntimeError(
            "The coordination lock must use an absolute path in an existing directory"
        )
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid():
            raise RuntimeError(
                "The coordination lock must be a regular file owned by this service user"
            )
        os.fchmod(descriptor, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                "Another service worker holds the coordination lock; only one worker is supported"
            ) from exc
        os.ftruncate(descriptor, 0)
        os.write(descriptor, f"{os.getpid()}\n".encode("ascii"))
        yield
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)

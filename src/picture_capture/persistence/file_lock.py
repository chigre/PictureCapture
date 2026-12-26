from __future__ import annotations

"""Cross-process advisory lock released automatically when its owner exits.

A persistent one-byte lock file survives crashes safely: the OS releases locks
when a process exits. No stale PID or timeout-based lock stealing is needed.
"""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import time
from typing import Iterator


@contextmanager
def exclusive_file_lock(
    lock: Path, *, busy_message: str, timeout: float = 15.0,
) -> Iterator[None]:
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with lock.open("a+b") as handle:
        # Never read/write the byte while another Windows process owns its
        # lock: reading a locked region raises PermissionError on Windows.
        # Windows and POSIX byte-range locking allow a region beyond EOF.
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            def acquire() -> None:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            def release() -> None:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            def acquire() -> None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            def release() -> None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        while True:
            try:
                acquire()
                break
            except OSError as exc:
                # Only contention and interrupted acquisition are retryable.
                # Permanent I/O failures must retain their original errno.
                retryable = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR}
                if os.name == "nt":
                    retryable.add(errno.EDEADLK)
                if exc.errno not in retryable:
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{busy_message}：{lock}") from exc
                time.sleep(0.025)
        try:
            yield
        finally:
            release()

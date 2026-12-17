"""One lock helper for every file the platform writes under a lock.

A lock with no timeout means one stuck process (alive but not finishing) blocks
every other writer forever, with no message. Every lock here gives up after
``LOCK_TIMEOUT`` seconds and says which lock file it was waiting for and what
to do. Nothing is read or written before the lock is held, so a timed-out
write leaves the records exactly as they were.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import filelock

#: Seconds to wait for a lock before giving up. Writes under these locks take
#: milliseconds, so a minute means the holder is stuck, not busy.
LOCK_TIMEOUT = 60.0


class LockTimeoutError(filelock.Timeout):
    """The lock stayed held for the whole wait. Still a ``filelock.Timeout``."""

    def __init__(self, lock_file: str, waited: float) -> None:
        super().__init__(lock_file)
        self.waited = waited

    def __str__(self) -> str:
        secs = f"{self.waited:g}"
        return (
            f"Could not get the lock {self.lock_file} within {secs} seconds, so nothing was "
            f"written. Another bbp command is probably still running, or one is stuck "
            f"holding the lock. Wait for it to finish, or find it (for example with "
            f"`fuser {self.lock_file}`) and stop it, then run the command again. "
            f"Deleting the lock file does not free a lock that is held."
        )


class _BoundedFileLock(filelock.FileLock):
    def acquire(self, timeout: float | None = None, *args: Any, **kwargs: Any):  # type: ignore[override]
        wait = self.timeout if timeout is None else timeout
        try:
            return super().acquire(timeout, *args, **kwargs)
        except filelock.Timeout as exc:
            if isinstance(exc, LockTimeoutError):
                raise
            raise LockTimeoutError(self.lock_file, wait) from None


def file_lock(path: str | Path) -> filelock.FileLock:
    """A ``FileLock`` on ``path`` that raises ``LockTimeoutError`` after ``LOCK_TIMEOUT``."""
    return _BoundedFileLock(str(path), timeout=LOCK_TIMEOUT)

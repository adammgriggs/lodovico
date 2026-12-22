"""A per-project lock so two programs never change a project at the same time.

Uses an operating-system file lock, which is released automatically if the
program holding it crashes or is killed, so a stale lock can never block you.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from .errors import ProjectBusy, storage_error_from_oserror

LOCK_NAME = ".lodovico.lock"


class ProjectLock:
    def __init__(self, project_dir: Path, timeout: float = 30.0):
        self.path = Path(project_dir) / LOCK_NAME
        self.timeout = timeout
        self._fd: int | None = None
        self._depth = 0

    def _try_lock(self, fd: int) -> bool:
        if sys.platform == "win32":
            import msvcrt
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                return False
        import fcntl
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        except OSError as e:
            import errno
            if e.errno in (errno.EAGAIN, errno.EACCES):
                return False
            raise

    def acquire(self) -> None:
        if self._depth:
            self._depth += 1
            return
        try:
            fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT, 0o644)
        except OSError as e:
            raise storage_error_from_oserror(e, "change the project") from None
        deadline = time.monotonic() + self.timeout
        delay = 0.005
        try:
            while not self._try_lock(fd):
                if time.monotonic() >= deadline:
                    raise ProjectBusy(
                        "Another Lodovico window or command is busy with this project.",
                        "Wait for it to finish and try again.")
                time.sleep(delay)
                delay = min(delay * 1.5, 0.1)
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        self._depth = 1
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode())
        except OSError:
            pass

    def release(self) -> None:
        if not self._depth:
            return
        self._depth -= 1
        if self._depth:
            return
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def __enter__(self) -> "ProjectLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()

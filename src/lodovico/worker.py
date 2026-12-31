"""Run risky work (decoding images and PDFs) in a separate helper process.

If a damaged file makes a library crash, hang, or eat all memory, only the
helper dies. The main program notices, reports it in plain words, and carries
on. The helper reports progress page by page, so pages finished before a
problem are kept.

The helper stays alive between jobs, so a loaded reader is not started again
for every page. It is replaced after a crash, a cancellation, a memory-limit
breach, or a fixed number of jobs, so a long session cannot keep growing.
"""

from __future__ import annotations

import atexit
import importlib
import logging
import multiprocessing as mp
import os
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from multiprocessing.connection import wait as mp_wait
from typing import Any, Callable

from . import errors as E

log = logging.getLogger("lodovico.worker")

# Restart the helper after this many finished jobs, so memory cannot creep up
# over a long reading session. A crash or cancel already starts a fresh helper.
MAX_JOBS = 32


class WorkerTimeout(E.LimitExceeded):
    pass


class WorkerFailed(E.WorkerCrashed):
    pass


class Cancelled(E.LodovicoError):
    exit_code = E.ExitCode.INTERRUPTED


@dataclass
class WorkerOutcome:
    result: Any = None
    messages: list = field(default_factory=list)


@dataclass
class _Helper:
    """One living helper process and the pipe used to talk to it."""
    proc: Any
    conn: Any
    memory_bytes: int | None
    env: tuple
    jobs: int = 0


_LOCK = threading.Lock()
_HELPER: _Helper | None = None


def _set_memory_limit(nbytes: int | None) -> None:
    if not nbytes:
        return
    if sys.platform.startswith("linux") or sys.platform.startswith("freebsd"):
        try:
            import resource
            soft, hard = resource.getrlimit(resource.RLIMIT_AS)
            want = nbytes if hard == resource.RLIM_INFINITY else min(nbytes, hard)
            resource.setrlimit(resource.RLIMIT_AS, (want, hard))
        except (ValueError, OSError):  # not permitted: run without the cap
            pass
    # macOS ignores RLIMIT_AS and Windows needs job objects; there the pixel
    # limits checked before decoding are the main protection.


def _quiet_native_stderr() -> None:
    """Send C-library chatter (libtiff, libpng...) to a log file instead of the screen."""
    target = None
    try:
        from .logsetup import default_log_dir
        d = default_log_dir()
        d.mkdir(parents=True, exist_ok=True)
        target = os.open(str(d / "helper-stderr.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        if os.fstat(target).st_size > 5_000_000:
            os.ftruncate(target, 0)
    except OSError:
        try:
            target = os.open(os.devnull, os.O_WRONLY)
        except OSError:
            return
    try:
        sys.stderr.flush()
        os.dup2(target, 2)
    except OSError:
        pass
    finally:
        try:
            os.close(target)
        except OSError:
            pass


def _child_loop(conn, memory_bytes: int | None) -> None:
    """Stay alive and run one job at a time until the parent stops this helper."""
    _set_memory_limit(memory_bytes)
    # Library warnings about damaged files are expected here; they must not reach the
    # person's screen. Real problems are reported back as plain-language errors.
    import warnings
    warnings.simplefilter("ignore")
    _quiet_native_stderr()

    def emit(kind: str, payload: Any = None) -> None:
        conn.send(("msg", kind, payload))

    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        if not msg or msg[0] == "stop":
            break
        if msg[0] != "job":
            continue
        _, func_path, kwargs = msg
        try:
            mod_name, _, fn_name = func_path.partition(":")
            fn = getattr(importlib.import_module(mod_name), fn_name)
            result = fn(emit=emit, **kwargs)
            conn.send(("ok", result))
        except E.LodovicoError as e:
            conn.send(("verr", type(e).__name__, e.message, e.hint, e.detail))
        except MemoryError:
            try:
                conn.send(("verr", "LimitExceeded",
                           "The file needs more memory to open than Lodovico allows.",
                           "Try a smaller file, or a lower resolution for PDF pages.", "MemoryError"))
            except Exception:
                pass
            break  # a memory breach: the parent will start a fresh helper
        except BaseException as e:  # noqa: BLE001 - report everything back to the parent
            try:
                conn.send(("exc", repr(e), traceback.format_exc()))
            except Exception:
                pass
    try:
        conn.close()
    except Exception:
        pass


def _rebuild_error(name: str, message: str, hint: str | None, detail: str | None) -> E.LodovicoError:
    cls = getattr(E, name, None)
    if not (isinstance(cls, type) and issubclass(cls, E.LodovicoError)):
        cls = E.InputRejected
    try:
        return cls(message, hint, detail=detail)
    except TypeError:
        return E.InputRejected(message, hint, detail=detail)


def isolation_disabled() -> bool:
    return os.environ.get("LODOVICO_NO_ISOLATION") == "1"


def _crash_hint(code) -> str:
    # killed by SIGABRT/SIGKILL: most often a native allocation refused under the memory cap
    if code is not None and code < 0 and -code in (6, 9):
        return ("The file may need more memory than Lodovico allows, or it is damaged. "
                "Pages finished so far were kept.")
    return "The file is probably damaged. Pages finished so far were kept."


def _stop(proc) -> None:
    try:
        if proc.is_alive():
            proc.terminate()
            proc.join(2)
            if proc.is_alive():
                proc.kill()
                proc.join(2)
        else:
            proc.join(0.5)
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.close()
    except Exception:  # noqa: BLE001
        pass


def stop_helper() -> None:
    """Stop the reusable helper, if one is running. Safe to call more than once."""
    global _HELPER
    helper = _HELPER
    _HELPER = None
    if helper is None:
        return
    try:
        helper.conn.send(("stop",))
    except Exception:
        pass
    try:
        helper.conn.close()
    except Exception:
        pass
    _stop(helper.proc)


def _lodovico_env() -> tuple:
    """Lodovico settings the helper inherited when it started."""
    return tuple(sorted((k, v) for k, v in os.environ.items() if k.startswith("LODOVICO_")))


def _start_helper(memory_bytes: int | None) -> _Helper:
    ctx = mp.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=True)
    proc = ctx.Process(target=_child_loop, args=(child_conn, memory_bytes),
                       daemon=True, name="lodovico-worker")
    try:
        proc.start()
    except Exception as e:  # noqa: BLE001
        raise WorkerFailed("Lodovico could not start its helper process.",
                           "Check that your computer has free memory and try again.",
                           detail=repr(e)) from None
    child_conn.close()
    return _Helper(proc=proc, conn=parent_conn, memory_bytes=memory_bytes, env=_lodovico_env())


def _ensure_helper(memory_bytes: int | None) -> _Helper:
    """Return the living helper, starting one when needed."""
    global _HELPER
    helper = _HELPER
    # A helper keeps the settings it started with. If those settings change
    # (for example a test turns on a crash hook), start a fresh helper.
    if (helper is not None and helper.proc.is_alive()
            and helper.memory_bytes == memory_bytes and helper.jobs < MAX_JOBS
            and helper.env == _lodovico_env()):
        return helper
    stop_helper()
    _HELPER = _start_helper(memory_bytes)
    return _HELPER


def run_isolated(func_path: str, kwargs: dict, *, total_timeout: float, idle_timeout: float,
                 memory_bytes: int | None = None,
                 on_message: Callable[[str, Any], None] | None = None,
                 cancel: threading.Event | None = None) -> WorkerOutcome:
    """Run ``func_path`` ("module:function") in a helper process.

    The function is called as ``fn(emit=..., **kwargs)`` and should call
    ``emit(kind, payload)`` regularly (for example once per page). If nothing
    is heard for ``idle_timeout`` seconds, or the whole job runs longer than
    ``total_timeout``, the helper is stopped.

    The same helper is reused for the next job, so a reader already loaded
    stays in memory. A crash, cancel, timeout or memory breach replaces it.

    Raises :class:`WorkerTimeout`, :class:`WorkerFailed` (crash), :class:`Cancelled`
    or the LodovicoError raised inside the helper. Messages received before a
    failure are attached to the exception as ``.messages``.
    """
    outcome = WorkerOutcome()

    def handle(kind: str, payload: Any) -> None:
        outcome.messages.append((kind, payload))
        if on_message:
            on_message(kind, payload)

    if isolation_disabled():
        mod_name, _, fn_name = func_path.partition(":")
        fn = getattr(importlib.import_module(mod_name), fn_name)
        outcome.result = fn(emit=handle, **kwargs)
        return outcome

    with _LOCK:
        helper = _ensure_helper(memory_bytes)
        proc, parent_conn = helper.proc, helper.conn
        try:
            parent_conn.send(("job", func_path, kwargs))
        except (EOFError, OSError, BrokenPipeError):
            stop_helper()
            helper = _ensure_helper(memory_bytes)
            proc, parent_conn = helper.proc, helper.conn
            parent_conn.send(("job", func_path, kwargs))
        start = time.monotonic()
        last_heard = start
        error: E.LodovicoError | None = None
        finished = False
        try:
            while True:
                now = time.monotonic()
                if cancel is not None and cancel.is_set():
                    raise Cancelled("The job was cancelled.")
                if now - start > total_timeout:
                    raise WorkerTimeout(
                        f"Opening the file took longer than the time limit ({total_timeout:.0f} s), so Lodovico stopped.",
                        "The file may be damaged or unusually complex. Pages finished so far were kept.")
                if now - last_heard > idle_timeout:
                    raise WorkerTimeout(
                        f"A page took longer than the time limit ({idle_timeout:.0f} s), so Lodovico stopped working on it.",
                        "The page may be damaged or unusually complex.")
                ready = mp_wait([parent_conn, proc.sentinel], timeout=0.25)
                if parent_conn in ready:
                    try:
                        msg = parent_conn.recv()
                    except (EOFError, OSError):
                        msg = None
                    if msg is None:
                        proc.join(2)
                        raise WorkerFailed(
                            "The helper process stopped unexpectedly while reading the file.",
                            _crash_hint(proc.exitcode), detail=f"exitcode={proc.exitcode}")
                    last_heard = time.monotonic()
                    tag = msg[0]
                    if tag == "msg":
                        handle(msg[1], msg[2])
                        continue
                    if tag == "ok":
                        outcome.result = msg[1]
                        finished = True
                        helper.jobs += 1
                        if helper.jobs >= MAX_JOBS:
                            stop_helper()
                        return outcome
                    if tag == "verr":
                        error = _rebuild_error(msg[1], msg[2], msg[3], msg[4])
                        raise error
                    if tag == "exc":
                        log.error("worker exception: %s\n%s", msg[1], msg[2])
                        raise WorkerFailed("Something went wrong inside Lodovico while reading the file.",
                                           "The details were written to the log.", detail=msg[2])
                elif proc.sentinel in ready:
                    # Drain anything sent just before exit.
                    if parent_conn.poll(0):
                        continue
                    # the sentinel can fire before the exit code is collected (seen under load:
                    # exitcode=None and a different message for the same crash): wait for it, and
                    # say the same thing as when the pipe closes first
                    proc.join(2)
                    code = proc.exitcode
                    log.error("worker died, exitcode=%s", code)
                    raise WorkerFailed("The helper process stopped unexpectedly while reading the file.",
                                       _crash_hint(code), detail=f"exitcode={code}")
        except E.LodovicoError as e:
            e.messages = outcome.messages  # type: ignore[attr-defined]
            # A refused file leaves the helper healthy. A crash, cancel, timeout
            # or memory breach does not: start again next time.
            if isinstance(e, (WorkerFailed, WorkerTimeout, Cancelled, E.LimitExceeded)):
                stop_helper()
            raise
        finally:
            if not finished and _HELPER is not None and not _HELPER.proc.is_alive():
                stop_helper()


atexit.register(stop_helper)

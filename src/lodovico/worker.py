"""Run risky work (decoding images and PDFs) in a separate helper process.

If a damaged file makes a library crash, hang, or eat all memory, only the
helper dies. The main program notices, reports it in plain words, and carries
on. The helper reports progress page by page, so pages finished before a
problem are kept.
"""

from __future__ import annotations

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


def _child_main(conn, func_path: str, kwargs: dict, memory_bytes: int | None) -> None:
    _set_memory_limit(memory_bytes)
    # Library warnings about damaged files are expected here; they must not reach the
    # person's screen. Real problems are reported back as plain-language errors.
    import warnings
    warnings.simplefilter("ignore")
    _quiet_native_stderr()

    def emit(kind: str, payload: Any = None) -> None:
        conn.send(("msg", kind, payload))

    try:
        mod_name, _, fn_name = func_path.partition(":")
        fn = getattr(importlib.import_module(mod_name), fn_name)
        result = fn(emit=emit, **kwargs)
        conn.send(("ok", result))
    except E.LodovicoError as e:
        conn.send(("verr", type(e).__name__, e.message, e.hint, e.detail))
    except MemoryError:
        conn.send(("verr", "LimitExceeded",
                   "The file needs more memory to open than Lodovico allows.",
                   "Try a smaller file, or a lower resolution for PDF pages.", "MemoryError"))
    except BaseException as e:  # noqa: BLE001 - report everything back to the parent
        try:
            conn.send(("exc", repr(e), traceback.format_exc()))
        except Exception:
            pass
    finally:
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


def run_isolated(func_path: str, kwargs: dict, *, total_timeout: float, idle_timeout: float,
                 memory_bytes: int | None = None,
                 on_message: Callable[[str, Any], None] | None = None,
                 cancel: threading.Event | None = None) -> WorkerOutcome:
    """Run ``func_path`` ("module:function") in a helper process.

    The function is called as ``fn(emit=..., **kwargs)`` and should call
    ``emit(kind, payload)`` regularly (for example once per page). If nothing
    is heard for ``idle_timeout`` seconds, or the whole job runs longer than
    ``total_timeout``, the helper is stopped.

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

    ctx = mp.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child_main, args=(child_conn, func_path, kwargs, memory_bytes),
                       daemon=True, name="lodovico-worker")
    start = time.monotonic()
    try:
        proc.start()
    except Exception as e:  # noqa: BLE001
        raise WorkerFailed("Lodovico could not start its helper process.",
                           "Check that your computer has free memory and try again.",
                           detail=repr(e)) from None
    child_conn.close()
    last_heard = time.monotonic()
    error: E.LodovicoError | None = None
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
        raise
    finally:
        _stop(proc)
        try:
            parent_conn.close()
        except Exception:
            pass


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

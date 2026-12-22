import threading
import time

import pytest

from lodovico import errors as E
from lodovico.worker import Cancelled, WorkerFailed, WorkerTimeout, run_isolated


def test_timeout_kills_worker():
    t = time.monotonic()
    with pytest.raises(WorkerTimeout):
        run_isolated("lodovico.imaging:debug_sleep", {"seconds": 30}, total_timeout=60, idle_timeout=1)
    assert time.monotonic() - t < 5


@pytest.mark.parametrize("how", ["segv", "exit", "raise"])
def test_crash_contained(how):
    with pytest.raises(WorkerFailed) as ei:
        run_isolated("lodovico.imaging:debug_crash", {"how": how}, total_timeout=30, idle_timeout=30)
    assert "Traceback" not in ei.value.message


def test_memory_cap():
    with pytest.raises((E.LimitExceeded, WorkerFailed)):
        run_isolated("lodovico.imaging:debug_crash", {"how": "memory"}, total_timeout=60, idle_timeout=60,
                     memory_bytes=512 * 1024**2)


def test_cancel():
    ev = threading.Event()
    threading.Timer(0.5, ev.set).start()
    t = time.monotonic()
    with pytest.raises(Cancelled):
        run_isolated("lodovico.imaging:debug_sleep", {"seconds": 30}, total_timeout=60, idle_timeout=60, cancel=ev)
    assert time.monotonic() - t < 3


def test_messages_survive_failure():
    with pytest.raises(WorkerFailed) as ei:
        run_isolated("lodovico.imaging:debug_crash", {"how": "segv"}, total_timeout=30, idle_timeout=30)
    assert ("start", 0) in ei.value.messages

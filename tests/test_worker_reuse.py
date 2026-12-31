"""The helper process is reused, and replaced after a crash."""
import os

from lodovico import worker
from lodovico.worker import WorkerFailed, run_isolated


def test_two_jobs_share_one_helper():
    worker.stop_helper()
    run_isolated("lodovico.imaging:debug_sleep", {"seconds": 0}, total_timeout=30, idle_timeout=10)
    first = worker._HELPER.proc.pid if worker._HELPER is not None else None
    run_isolated("lodovico.imaging:debug_sleep", {"seconds": 0}, total_timeout=30, idle_timeout=10)
    second = worker._HELPER.proc.pid if worker._HELPER is not None else None
    assert first is not None and first == second
    worker.stop_helper()


def test_crash_starts_a_fresh_helper():
    worker.stop_helper()
    run_isolated("lodovico.imaging:debug_sleep", {"seconds": 0}, total_timeout=30, idle_timeout=10)
    try:
        run_isolated("lodovico.imaging:debug_crash", {"how": "exit"}, total_timeout=30, idle_timeout=30)
    except WorkerFailed:
        pass
    else:
        raise AssertionError("the crash should have been reported")
    assert worker._HELPER is None
    run_isolated("lodovico.imaging:debug_sleep", {"seconds": 0}, total_timeout=30, idle_timeout=10)
    assert worker._HELPER is not None and worker._HELPER.proc.is_alive()
    worker.stop_helper()


def test_isolation_can_still_be_turned_off(monkeypatch):
    monkeypatch.setenv("LODOVICO_NO_ISOLATION", "1")
    out = run_isolated("lodovico.imaging:debug_sleep", {"seconds": 0}, total_timeout=5, idle_timeout=5)
    assert out.result == {"slept": 0}
    assert os.environ.get("LODOVICO_NO_ISOLATION") == "1"

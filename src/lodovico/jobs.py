"""Background jobs for the local service: imports, pyramids, checks.

Jobs run on a small pool of threads (the heavy decoding itself happens in
helper processes), report progress, can be cancelled, and never take the
service down: every failure becomes a plain message on the job.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from . import errors as E

log = logging.getLogger("lodovico.jobs")


@dataclass
class Job:
    id: str
    kind: str
    title: str
    handle: str | None = None
    status: str = "queued"           # queued, running, done, failed, cancelled
    done: int = 0
    total: int = 0
    message: str = ""
    result: Any = None
    error: dict | None = None
    created: float = field(default_factory=time.time)
    finished: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    key: str | None = None           # de-duplication key (e.g. one pyramid job per page)

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "handle": self.handle,
                "status": self.status, "done": self.done, "total": self.total, "message": self.message,
                "result": self.result, "error": self.error, "created": self.created, "finished": self.finished}


class JobManager:
    def __init__(self, workers: int = 2, keep: int = 200):
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="lodovico-job")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._keep = keep
        self.listeners: list[Callable[[dict], None]] = []

    def _notify(self, job: Job) -> None:
        event = {"type": "job", "job": job.to_dict()}
        for fn in list(self.listeners):
            try:
                fn(event)
            except Exception:  # noqa: BLE001 - a broken listener must not break jobs
                log.exception("job listener failed")

    def notify_event(self, event: dict) -> None:
        for fn in list(self.listeners):
            try:
                fn(event)
            except Exception:  # noqa: BLE001
                log.exception("listener failed")

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self) -> list[Job]:
        return sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)

    def find_active(self, key: str) -> Job | None:
        with self._lock:
            for j in self._jobs.values():
                if j.key == key and j.status in ("queued", "running"):
                    return j
        return None

    def submit(self, kind: str, title: str, fn: Callable[[Job], Any], *, handle: str | None = None,
               key: str | None = None) -> Job:
        if key:
            existing = self.find_active(key)
            if existing:
                return existing
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, title=title, handle=handle, key=key)
        with self._lock:
            self._jobs[job.id] = job
            if len(self._jobs) > self._keep:
                old = [j for j in sorted(self._jobs.values(), key=lambda j: j.created)
                       if j.status in ("done", "failed", "cancelled")]
                for j in old[: len(self._jobs) - self._keep]:
                    self._jobs.pop(j.id, None)
        self._notify(job)
        self._pool.submit(self._run, job, fn)
        return job

    def progress(self, job: Job, done: int | None = None, total: int | None = None, message: str | None = None):
        if done is not None:
            job.done = done
        if total is not None:
            job.total = total
        if message is not None:
            job.message = message[:300]
        self._notify(job)

    def _run(self, job: Job, fn: Callable[[Job], Any]) -> None:
        from .worker import Cancelled
        if job.cancel.is_set():
            job.status, job.finished = "cancelled", time.time()
            self._notify(job)
            return
        job.status = "running"
        self._notify(job)
        try:
            job.result = fn(job)
            job.status = "cancelled" if job.cancel.is_set() else "done"
        except Cancelled:
            job.status = "cancelled"
        except E.LodovicoError as e:
            job.status = "failed"
            job.error = {**{k: v for k, v in e.to_dict().items() if k != "exit_code"}, "error": type(e).__name__}
            log.info("job %s failed: %s | %s", job.id, e.message, e.detail)
        except Exception:  # noqa: BLE001
            log.exception("job %s crashed", job.id)
            job.status = "failed"
            job.error = {"message": "Something unexpected went wrong in this job.",
                         "hint": "The details were written to the log.", "error": "Unexpected"}
        job.finished = time.time()
        self._notify(job)

    def cancel(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if not job or job.status not in ("queued", "running"):
            return False
        job.cancel.set()
        return True

    def shutdown(self) -> None:
        for j in self._jobs.values():
            j.cancel.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

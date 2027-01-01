"""Shared names for the local web service routes.

These are the short id patterns and the HTTP status codes that match
Lodovico's own error kinds.
"""

from __future__ import annotations

import re

from .. import errors as E
from ..symbols.profiles import PROFILE_ID_RE

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
COOKIE = "lodovico_session"
MAX_JSON_BODY = 1024 * 1024
STATUS = {E.ExitCode.USAGE: 400, E.ExitCode.BAD_INPUT: 422, E.ExitCode.PROJECT_PROBLEM: 404,
          E.ExitCode.BUSY: 409, E.ExitCode.PARTIAL: 207, E.ExitCode.STORAGE: 507,
          E.ExitCode.LIMIT: 413, E.ExitCode.INTERRUPTED: 499}
HANDLE_RE = re.compile(r"^[0-9a-f]{12}$")
PAGE_RE = re.compile(r"^p-\d{4,9}$")
REGION_RE = re.compile(r"^r-\d{4,9}$")
BOOK_RE = re.compile(r"^bk-\d{4,9}$")
PIECE_RE = re.compile(r"^pc-\d{4,9}$")
HOLDING_RE = re.compile(r"^so-\d{4,9}$")
TILEKEY_RE = re.compile(r"^p-\d{4,9}-[0-9a-f]{16}$")
PROFILE_RE = PROFILE_ID_RE
SYLLABLE_RE = re.compile(r"^sy-\d{4,9}$")
UPLOAD_RE = re.compile(r"^[0-9a-f]{16}$")


async def write_streamed_upload(request, folder, filename: str, max_bytes: int, too_large):
    """Write a streamed upload to disk, with a size limit and empty-file rejection.

    A partial file is removed if anything goes wrong, including the browser
    cancelling the upload.
    """
    import shutil
    from .. import errors as E
    try:
        folder.mkdir(parents=True, exist_ok=True)
        size = 0
        with open(folder / filename, "xb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > max_bytes:
                    raise too_large
                f.write(chunk)
    except OSError as e:
        shutil.rmtree(folder, ignore_errors=True)
        raise E.storage_error_from_oserror(e, "receive the file") from None
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    if size == 0:
        shutil.rmtree(folder, ignore_errors=True)
        raise E.DamagedFile(f"The file '{filename}' is empty (0 bytes).")
    return size


def run_page_jobs(job, pids, handle, *, progress, work, error_text, jobs, project, changed, log, log_fmt):
    """Walk pages one by one for a background job (find staves, find symbols).

    Each page is opened again, so a change made while the job runs is seen.
    A cancelled job stops between pages. Each caller keeps its own progress
    wording, error text and time limits.
    """
    from .. import errors as E
    rows = []
    for i, pid in enumerate(pids):
        if job.cancel.is_set():
            break
        p = project(handle)
        pg = p.data.page(pid)
        jobs.progress(job, i, len(pids), progress(pg, pid))
        try:
            rows.append(work(p, pid, job))
        except E.LodovicoError as e:
            if job.cancel.is_set():
                break
            log.info(log_fmt, pid, e.message, e.detail)
            rows.append({"page": pid, "error": error_text(e)})
        changed(handle)
        jobs.notify_event({"type": "layout", "handle": handle, "page": pid})
    jobs.progress(job, len(rows), len(pids), "Done")
    return {"pages": rows}

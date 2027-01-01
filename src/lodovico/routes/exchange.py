"""Staff-exchange settings and the background fetch and send jobs."""
from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

from ..jobs import Job
from .context import ServiceContext


class ExchangeSettings(BaseModel):
    repo: str | None = Field(default=None, max_length=200)
    key: str | None = Field(default=None, max_length=400)


def register_exchange(app: FastAPI, ctx: ServiceContext) -> None:
    jobs = ctx.jobs
    _project = ctx.project
    _changed = ctx.changed
    _handle_for = ctx.handle_for
    _remember = ctx.remember
    _queue_thumbs = ctx.queue_thumbs

    @app.get("/api/exchange/settings")
    def get_exchange_settings() -> dict:
        from ..exchange import load_settings
        return load_settings()

    @app.put("/api/exchange/settings")
    def put_exchange_settings(req: ExchangeSettings) -> dict:
        from ..exchange import save_settings
        return save_settings(repo=req.repo, key=req.key)

    @app.post("/api/exchange/test")
    def test_exchange() -> dict:
        def run(job: Job):
            from ..exchange import test_connection
            jobs.progress(job, 0, 1, "Testing the staff-exchange connection")
            out = test_connection()
            jobs.progress(job, 1, 1, "Done")
            return out
        return jobs.submit("exchange-test", "Testing the staff-exchange connection", run).to_dict()

    @app.post("/api/exchange/next")
    def next_exchange_staff() -> dict:
        def run(job: Job):
            from ..exchange import next_staff
            jobs.progress(job, 0, 1, "Fetching the next exchange staff")
            out = next_staff()
            jobs.progress(job, 1, 1, "Done")
            return out
        return jobs.submit("exchange-next", "Fetching the next exchange staff", run,
                           key="exchange-next").to_dict()

    @app.post("/api/p/{h}/exchange/send")
    def send_exchange(h: str) -> dict:
        proj = _project(h)

        def run(job: Job):
            from ..exchange import send_checked
            from ..project import Project
            jobs.progress(job, 0, 1, "Sending checked exchange staves")
            current = Project.open(proj.path)
            out = send_checked(current, partial=True)
            _changed(h, Project.open(proj.path))
            jobs.progress(job, 1, 1, "Done")
            return out
        return jobs.submit("exchange-send", "Sending checked exchange staves", run,
                           handle=h, key=f"exchange-send:{h}").to_dict()

    @app.get("/api/p/{h}/exchange")
    def exchange_status(h: str) -> dict:
        from ..exchange import is_exchange_project, ticked_unsent_pages
        proj = _project(h)
        return {"exchange": is_exchange_project(proj),
                "unsent": len(ticked_unsent_pages(proj)),
                "sent": list(proj.data.exchange_sent or [])}

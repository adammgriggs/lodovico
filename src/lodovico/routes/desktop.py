"""Desktop helpers: native file dialogs, update checks, and closing a project."""
from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

from .. import errors as E
from .context import ServiceContext


class DialogRequest(BaseModel):
    kind: str = Field(description="open-file, open-files, open-folder, or save-as")
    title: str = ""
    filter: str = ""


def register_desktop(app: FastAPI, ctx: ServiceContext) -> None:
    @app.post("/api/dialog")
    def native_dialog(req: DialogRequest) -> dict:
        from ..filedialogs import DialogUnavailable, ask_folder, ask_open_file, ask_open_files, ask_save_as
        kind = (req.kind or "").strip()
        title = (req.title or "").strip() or "Lodovico"
        try:
            if kind == "open-file":
                path = ask_open_file(title)
                return {"ok": True, "path": path, "paths": [path] if path else []}
            if kind == "open-files":
                paths = ask_open_files(title)
                return {"ok": True, "path": paths[0] if paths else None, "paths": paths}
            if kind == "open-folder":
                path = ask_folder(title)
                return {"ok": True, "path": path, "paths": [path] if path else []}
            if kind == "save-as":
                path = ask_save_as(title, defaultextension=".lodovico",
                                   filetypes=[("Lodovico project", "*.lodovico"), ("All files", "*.*")])
                return {"ok": True, "path": path, "paths": [path] if path else []}
        except DialogUnavailable:
            raise E.UsageError(
                "This computer cannot open a file dialog.",
                "Type the path instead, under Type a path instead.",
            ) from None
        raise E.UsageError("That file dialog is not one Lodovico knows.")

    @app.get("/api/update")
    def update_status() -> dict:
        from ..dev_updater import update_available
        return update_available()

    @app.post("/api/update")
    def update_install() -> dict:
        from ..dev_updater import install_latest
        result = install_latest()
        if result.get("ok"):
            # The screens reload after this answer; the process restarts next.
            result["restart"] = True
        return result

    @app.post("/api/update/restart")
    def update_restart() -> dict:
        from ..dev_updater import restart_serve
        import threading
        threading.Timer(0.4, restart_serve).start()
        return {"ok": True}

    @app.post("/api/session/close")
    def session_close() -> dict:
        return {"ok": True}

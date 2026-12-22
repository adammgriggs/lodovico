"""Detailed logging, kept out of the way of the messages people see."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path

_CONFIGURED = False
log = logging.getLogger("lodovico")


def default_log_dir() -> Path:
    env = os.environ.get("LODOVICO_LOG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Lodovico" / "logs"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "Lodovico"
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "lodovico" / "logs"


def log_file_path() -> Path:
    return default_log_dir() / "lodovico.log"


def configure(verbose: bool = False) -> Path | None:
    """Send detailed logs to a rotating file. Never fails: logging problems are not fatal."""
    global _CONFIGURED
    if _CONFIGURED:
        return log_file_path()
    _CONFIGURED = True
    # A failing log file (disk full, permissions) must never print tracebacks or stop work.
    logging.raiseExceptions = False
    log.setLevel(logging.DEBUG)
    path: Path | None = None
    try:
        d = default_log_dir()
        d.mkdir(parents=True, exist_ok=True)
        path = d / "lodovico.log"
        h = logging.handlers.RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3,
                                                 encoding="utf-8", delay=True)
        h.setFormatter(logging.Formatter(
            "%(asctime)s %(process)d %(levelname)s %(name)s: %(message)s"))
        log.addHandler(h)
    except Exception:  # noqa: BLE001 - a broken log folder must never stop the program
        path = None
        log.addHandler(logging.NullHandler())
    if verbose:
        sh = logging.StreamHandler(sys.stderr)
        sh.setLevel(logging.INFO)
        sh.setFormatter(logging.Formatter("lodovico: %(message)s"))
        log.addHandler(sh)
    return path

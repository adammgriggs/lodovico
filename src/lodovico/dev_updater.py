"""TEMPORARY development updater. Easy to remove later.

While Lodovico is changing quickly, this module asks GitHub for the latest
commit on the public main branch, compares it with the commit this install
was built from, and can install that newer zip into the running Python
environment.

No login is used. If GitHub cannot be reached, or the public API rate-limits
the request, the check fails quietly and the screens show no banner.

The installed commit is kept in ``_build_commit.txt`` next to this file.
A hand install with no stamp is treated as "unknown", which counts as an
update being available.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger("lodovico.dev_updater")

REPO = "adammgriggs/lodovico"
COMMITS_URL = f"https://api.github.com/repos/{REPO}/commits/main"
ZIP_URL = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
STAMP_NAME = "_build_commit.txt"
USER_AGENT = "Lodovico-dev-updater"


def stamp_path() -> Path:
    return Path(__file__).resolve().parent / STAMP_NAME


def installed_commit() -> str:
    try:
        text = stamp_path().read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"
    return text or "unknown"


def write_stamp(commit: str) -> None:
    stamp_path().write_text(commit.strip() + "\n", encoding="utf-8")


def latest_commit(timeout: float = 8.0) -> str | None:
    """Latest commit id on GitHub main, or None when the check cannot run."""
    req = urllib.request.Request(
        COMMITS_URL,
        headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        log.info("update check skipped: %s", e)
        return None
    sha = str(data.get("sha") or "").strip()
    return sha or None


def update_available(latest: str | None = None) -> dict:
    """Compare the installed stamp with GitHub. Quiet when offline."""
    current = installed_commit()
    remote = latest if latest is not None else latest_commit()
    if not remote:
        return {"ok": False, "available": False, "current": current, "latest": None, "quiet": True}
    available = current == "unknown" or current != remote
    return {"ok": True, "available": available, "current": current, "latest": remote, "quiet": False}


def install_latest(latest: str | None = None) -> dict:
    """Download main.zip and install it into this Python. Stamp on success."""
    remote = latest or latest_commit()
    if not remote:
        return {"ok": False, "error": "Lodovico could not reach GitHub to download the update."}
    try:
        with tempfile.TemporaryDirectory(prefix="lodovico-update-") as tmp:
            zip_path = Path(tmp) / "lodovico-main.zip"
            req = urllib.request.Request(ZIP_URL, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as out:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    out.write(chunk)
            cmd = [sys.executable, "-m", "pip", "install", "--upgrade", str(zip_path)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or "pip install failed").strip()
                return {"ok": False, "error": "The update did not finish.", "detail": err[-800:]}
        write_stamp(remote)
        return {"ok": True, "latest": remote}
    except Exception as e:  # noqa: BLE001 - the screens need a plain failure
        log.info("update install failed: %s", e)
        return {"ok": False, "error": "The update did not finish.", "detail": str(e)}


def restart_serve() -> None:
    """Replace this process with a fresh ``lodovico serve`` using the same arguments."""
    args = [sys.executable, "-m", "lodovico", "serve"]
    # Keep the port and host the current process was started with, when present.
    argv = sys.argv[1:]
    if "serve" in argv:
        args = [sys.executable, "-m", "lodovico", *argv]
    os.execv(sys.executable, args)

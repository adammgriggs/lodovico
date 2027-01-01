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


def scripts_dir() -> Path:
    """The folder that holds lodovico.exe on this install."""
    import sysconfig
    return Path(sysconfig.get_path("scripts"))


def rename_running_scripts(folder: Path | None = None, *, stamp: str | None = None) -> list[tuple[Path, Path]]:
    """On Windows, rename lodovico*.exe so pip can write a new copy.

    Windows lets a running program rename its own .exe. pip cannot replace
    that file while it is open. Each renamed file is remembered so a failed
    install can put the old names back.
    """
    if sys.platform != "win32":
        return []
    folder = Path(folder) if folder is not None else scripts_dir()
    stamp = stamp or str(int(__import__("time").time()))
    moved: list[tuple[Path, Path]] = []
    try:
        names = sorted(folder.glob("lodovico*.exe"))
    except OSError:
        return []
    for src in names:
        if ".old-" in src.name:
            continue
        dst = src.with_name(f"{src.name}.old-{stamp}")
        try:
            src.rename(dst)
            moved.append((src, dst))
        except OSError as e:
            log.info("could not rename %s: %s", src.name, e)
            restore_running_scripts(moved)
            raise
    return moved


def restore_running_scripts(moved: list[tuple[Path, Path]]) -> None:
    """Put renamed Windows launchers back after a failed install."""
    for src, dst in moved:
        try:
            if dst.exists() and not src.exists():
                dst.rename(src)
        except OSError as e:
            log.info("could not restore %s: %s", src.name, e)


def cleanup_old_scripts(folder: Path | None = None) -> None:
    """Delete leftover lodovico*.exe.old-* files from an earlier update."""
    folder = Path(folder) if folder is not None else scripts_dir()
    try:
        leftovers = list(folder.glob("*.old-*"))
    except OSError:
        return
    for path in leftovers:
        try:
            path.unlink()
        except OSError:
            pass


def install_latest(latest: str | None = None) -> dict:
    """Download main.zip and install it into this Python. Stamp on success."""
    remote = latest or latest_commit()
    if not remote:
        return {"ok": False, "error": "Lodovico could not reach GitHub to download the update."}
    moved: list[tuple[Path, Path]] = []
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
            try:
                moved = rename_running_scripts()
            except OSError as e:
                return {"ok": False, "error": "The update did not finish.", "detail": str(e)}
            cmd = [sys.executable, "-m", "pip", "install", "--upgrade", str(zip_path)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                restore_running_scripts(moved)
                err = (proc.stderr or proc.stdout or "pip install failed").strip()
                return {"ok": False, "error": "The update did not finish.", "detail": err[-800:]}
        write_stamp(remote)
        return {"ok": True, "latest": remote}
    except Exception as e:  # noqa: BLE001 - the screens need a plain failure
        restore_running_scripts(moved)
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

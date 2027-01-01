"""Crash-safe file writing and safe paths.

Writes go to a temporary file in the same folder, are flushed to disk, and
only then renamed over the old file. A power cut or a killed process leaves
either the old file or the new one, never a half-written mix.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sys
import time
import unicodedata
from pathlib import Path

from . import errors as E
from .errors import ProjectDamaged, storage_error_from_oserror

_BINARY = getattr(os, "O_BINARY", 0)


def fault_point(name: str) -> None:
    """Test hook: if LODOVICO_FAULT_INJECT names this point, die instantly.

    Used by the stress tests to simulate a crash or power cut at exact moments.
    Has no effect unless the environment variable is set.
    """
    if os.environ.get("LODOVICO_FAULT_INJECT") == name:
        os._exit(99)


def fsync_dir(path: Path) -> None:
    if sys.platform == "win32":
        return
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _replace_with_retry(src: Path, dst: Path) -> None:
    # On Windows a virus scanner or indexer can hold the target open briefly.
    delay = 0.02
    for attempt in range(8):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if sys.platform != "win32" or attempt == 7:
                raise
            time.sleep(delay)
            delay *= 2


def atomic_write_bytes(path: Path, data: bytes, what: str = "save the project") -> None:
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = None
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, 0o644)
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
        os.close(fd)
        fd = None
        fault_point(f"before_replace:{path.name}")
        _replace_with_retry(tmp, path)
        fsync_dir(path.parent)
    except OSError as e:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink()
        except OSError:
            pass
        raise storage_error_from_oserror(e, what) from None


def copy_with_hash(src: Path, dst: Path, max_bytes: int, what: str = "copy the file") -> tuple[str, int]:
    """Copy ``src`` to a new file ``dst``, returning (sha256, size). Fsyncs the copy."""
    h = hashlib.sha256()
    size = 0
    fd = None
    try:
        with open(src, "rb") as fin:
            fd = os.open(str(dst), os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, 0o644)
            while True:
                chunk = fin.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    from .errors import TooLarge
                    raise TooLarge(f"The file '{src.name}' grew past the size limit while it was being copied.")
                h.update(chunk)
                view = memoryview(chunk)
                while view:
                    n = os.write(fd, view)
                    view = view[n:]
            os.fsync(fd)
    except OSError as e:
        raise storage_error_from_oserror(e, what) from None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    return h.hexdigest(), size


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_limited(path: Path, max_bytes: int) -> bytes:
    with open(path, "rb") as f:
        data = f.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ProjectDamaged(f"'{path.name}' is far larger than expected, so Lodovico did not open it.")
    return data


_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                     *(f"LPT{i}" for i in range(1, 10))}
_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """Make a file name safe on Windows, macOS and Linux. Never returns an empty name."""
    name = unicodedata.normalize("NFC", str(name))
    name = name.replace("\\", "/").split("/")[-1]
    name = _BAD_CHARS.sub("_", name)
    name = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cf", "Cs", "Co", "Cn"))
    name = name.strip().strip(".").strip()
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.upper() in _WINDOWS_RESERVED or name.upper() in _WINDOWS_RESERVED:
        stem = "_" + stem
    ext = ext[:10]
    room = max(1, max_len - (len(ext) + 1 if ext else 0))
    # Trim by UTF-8 bytes as well as characters, for file systems with byte limits.
    while len(stem.encode("utf-8")) > room * 2 or len(stem) > room:
        stem = stem[:-1]
    stem = stem.strip().strip(".") or "file"
    return f"{stem}.{ext}" if ext else stem


def safe_join(root: Path, rel: str) -> Path:
    """Join a relative path from a project file onto the project folder, refusing escapes."""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        raise ProjectDamaged("The project lists a file with an empty or invalid name.")
    if rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel) or ".." in re.split(r"[\\/]", rel):
        raise ProjectDamaged(f"The project lists a file outside its own folder ('{rel[:80]}'), "
                             "which is not allowed.")
    p = root / rel
    try:
        resolved = p.resolve(strict=False)
        root_resolved = root.resolve(strict=False)
    except (OSError, RuntimeError):
        raise ProjectDamaged(f"The project file path '{rel[:80]}' could not be resolved.") from None
    if root_resolved != resolved and root_resolved not in resolved.parents:
        raise ProjectDamaged(f"The project file '{rel[:80]}' points outside the project folder "
                             "(for example through a shortcut or link), which is not allowed.")
    return p


def user_config_dir() -> Path:
    """The settings folder for this user: profiles, LilyPond presets, recent projects.

    ``LODOVICO_CONFIG_DIR`` overrides the usual place, which is useful in tests.
    """
    env = os.environ.get("LODOVICO_CONFIG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Lodovico"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Lodovico"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lodovico"


def same_page_image(path: Path, expected_sha: str) -> bool:
    """True when the file on disk still matches the checksum stored with the page."""
    try:
        return sha256_file(path) == expected_sha
    except OSError:
        return False


def require_page_image(project, page) -> Path:
    """The page image path, or a plain error if the file is missing or was changed."""
    src = project.file(page.image)
    if not same_page_image(src, page.image_sha256):
        raise E.DamagedFile(
            f"The image of page {page.label[:60]} is missing, damaged or was changed outside Lodovico.",
            "Run 'lodovico validate --repair' (or Check and repair in the screens).",
        )
    return src


def projects_dir() -> Path:
    """Where a .lodovico file is opened unless the person names another folder.

    The same folder the screens use (``LODOVICO_PROJECTS_DIR``, or a ``Lodovico``
    folder in the home directory). Lodovico creates this folder itself.
    """
    env = os.environ.get("LODOVICO_PROJECTS_DIR")
    return Path(env).expanduser() if env else Path.home() / "Lodovico"


def check_path_text(path, what: str = "folder") -> None:
    """Refuse path strings that no file system accepts, with a plain message (not a crash)."""
    text = os.fspath(path)
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if not text.strip():
        raise E.UsageError(f"Please give the name of a {what}.")
    if "\x00" in text:
        raise E.UsageError(f"That {what} name contains a null character, which cannot be used in file names.")
    if len(text) > 4000:
        raise E.UsageError(f"That {what} name is too long.")

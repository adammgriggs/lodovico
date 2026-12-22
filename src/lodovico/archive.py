"""The ``.lodovico`` project file: a whole project in one file, packed and opened safely.

A ``.lodovico`` file is a zip. It is recognised by what is inside it, not by its name:

* the first entry is ``mimetype`` (stored, uncompressed) holding ``application/x-lodovico-project``;
* the second is ``lodovico-project.json`` with the file format version (and the title, page
  count and so on, so a program can say what a file holds without unpacking it);
* then ``manifest.json`` and ``project.mei`` (the project and its MEI), the originals in
  ``sources/``, the working images in ``derived/``, and ``autosave/manifest.json`` when there is
  unsaved work in the project.

Older packs (a plain zip with ``manifest.json``, written before this format existed) still open.

Opening is careful. Before anything is written the archive is checked: no path that escapes the
folder, no links, no entry that is not part of a project, no suspicious compression, no more data
than the limits allow, no newer format than this Lodovico reads. Bytes are counted as they are
written, not as the archive claims. The project is unpacked beside its final place and moved into
it only when it checks out; an existing project is never overwritten. The checksums of the
originals and working images recorded in the project are compared with the files, and any mismatch
is reported (and refuses the open unless the person accepts it).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import threading
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import PROJECT_SCHEMA_VERSION, __version__
from . import errors as E
from .fsio import check_path_text, fsync_dir, projects_dir
from .limits import Limits
from .model import now_iso
from .project import MANIFEST, MEI_FILE, SUBDIRS, Project, _parse_manifest

EXTENSION = ".lodovico"
MIMETYPE_NAME = "mimetype"
MIMETYPE = b"application/x-lodovico-project"
INFO_NAME = "lodovico-project.json"
FORMAT_NAME = "lodovico-project-file"
FORMAT_VERSION = 1
AUTOSAVE_FILE = "autosave/manifest.json"
MAX_INFO_BYTES = 64 * 1024
CHUNK = 1024 * 1024

_ALLOWED = re.compile(r"^(manifest\.json|project\.mei|autosave/manifest\.json|(sources|derived)/[^/\\]{1,255})$")
_DIRS = ("sources/", "derived/", "autosave/")
_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f]")

Progress = Callable[[int, int, str], None]


def _cancelled(cancel) -> None:
    if cancel is not None and cancel.is_set():
        from .worker import Cancelled
        raise Cancelled("Cancelled.")


@dataclass
class ArchiveInfo:
    """What a project file is, from a look at its contents (nothing unpacked)."""
    kind: str                        # "lodovico" (this format) or "legacy" (an older plain zip pack)
    format_version: int              # 0 for legacy
    title: str = ""
    pages: int = 0
    sources: int = 0
    size: int = 0                    # the file's size
    unpacked_bytes: int = 0          # what it declares it will unpack to
    has_autosave: bool = False
    schema_version: int | None = None
    lodovico_version: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class OpenedArchive:
    project: Project
    info: ArchiveInfo
    checked: int = 0                                   # originals and images compared with their checksums
    mismatches: list[dict] = field(default_factory=list)   # [{"file", "kind": "changed"|"missing", ...}]
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"info": self.info.to_dict(), "checked": self.checked, "mismatches": self.mismatches,
                "notes": self.notes}


# ------------------------------------------------------------------------------------ packing

def default_archive_name(title: str) -> str:
    from .fsio import sanitize_filename
    return sanitize_filename((title or "project").strip() or "project", 100) + EXTENSION


def pack(project: Project, out: str | os.PathLike, *, progress: Progress | None = None,
         cancel: threading.Event | None = None) -> Path:
    """Write the project (with its unsaved autosave, if any) as one ``.lodovico`` file at `out`.
    Never overwrites; the file appears complete or not at all."""
    out = Path(out)
    check_path_text(out, "archive")
    if out.exists():
        raise E.UsageError(f"'{out}' already exists.", "Choose a new file name for the archive.")
    tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex[:8]}.tmp")
    from .lock import ProjectLock
    try:
        with ProjectLock(project.path):
            fresh = Project.open(project.path, project.limits)
            if fresh.report.recovered_from or fresh.report.problems:
                raise E.ProjectDamaged("The project has problems, so it was not packed.",
                                       "Run 'lodovico validate --repair' first.")
            d = fresh.data
            members = [MANIFEST, MEI_FILE] + sorted({s.stored for s in d.sources} | {p.image for p in d.pages})
            auto = project.path / AUTOSAVE_FILE
            if auto.is_file() and auto.stat().st_size <= project.limits.max_project_json_bytes:
                members.append(AUTOSAVE_FILE)
            sizes = {rel: (project.path / rel).stat().st_size for rel in members}
            total = sum(sizes.values())
            info = {"format": FORMAT_NAME, "format_version": FORMAT_VERSION, "schema_version": d.schema_version,
                    "lodovico_version": __version__, "title": d.title, "project_id": d.project_id,
                    "pages": len(d.pages), "sources": len(d.sources), "has_autosave": AUTOSAVE_FILE in members,
                    "packed": now_iso(), "unpacked_bytes": total}
            done = 0
            with zipfile.ZipFile(tmp, "w", allowZip64=True) as z:
                mi = zipfile.ZipInfo(MIMETYPE_NAME, date_time=(1980, 1, 1, 0, 0, 0))
                mi.compress_type = zipfile.ZIP_STORED
                mi.external_attr = 0o100644 << 16
                z.writestr(mi, MIMETYPE)
                ii = zipfile.ZipInfo(INFO_NAME, date_time=(1980, 1, 1, 0, 0, 0))
                ii.compress_type = zipfile.ZIP_DEFLATED
                ii.external_attr = 0o100644 << 16
                z.writestr(ii, json.dumps(info, indent=1, ensure_ascii=False))
                for rel in members:
                    _cancelled(cancel)
                    src = project.path / rel
                    zi = zipfile.ZipInfo.from_file(src, rel)
                    zi.compress_type = zipfile.ZIP_DEFLATED if rel.endswith((".json", ".mei")) else zipfile.ZIP_STORED
                    zi.external_attr = 0o100644 << 16
                    with open(src, "rb") as f, z.open(zi, "w", force_zip64=sizes[rel] > 2**31) as dst:
                        while True:
                            chunk = f.read(CHUNK)
                            if not chunk:
                                break
                            dst.write(chunk)
                            done += len(chunk)
                            if progress:
                                progress(done, total, rel)
                            _cancelled(cancel)
            with open(tmp, "rb+") as f:
                os.fsync(f.fileno())
        if out.exists():
            raise E.UsageError(f"'{out}' already exists.", "Choose a new file name for the archive.")
        os.replace(tmp, out)
        fsync_dir(out.parent)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise E.storage_error_from_oserror(e, "write the archive") from None
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return out


# ------------------------------------------------------------------------------------ reading

def _open_zip(archive: Path) -> zipfile.ZipFile:
    try:
        with open(archive, "rb") as f:
            head = f.read(4)
    except OSError as e:
        raise E.InputRejected(f"The file '{archive.name}' could not be read.", detail=repr(e)) from None
    if head != b"PK\x03\x04":
        raise E.UnsupportedFile(f"'{archive.name}' is not a Lodovico project file.",
                                "A project file (.lodovico, or an older .zip pack) is what Save as makes; "
                                "this file is something else.")
    try:
        return zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, OSError, ValueError, EOFError) as e:
        raise E.DamagedFile(f"The file '{archive.name}' is damaged or incomplete (it may not have "
                            "been copied or downloaded fully).", detail=repr(e)) from None


def _read_member(z: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int, what: str, name: str) -> bytes:
    if info.file_size > limit:
        raise E.TooLarge(f"The {what} in '{name}' is larger than the limit.")
    try:
        with z.open(info) as f:
            data = f.read(limit + 1)
    except Exception as e:  # noqa: BLE001 - CRC, zlib, unsupported compression
        raise E.DamagedFile(f"The file '{name}' is damaged ({what} cannot be read).", detail=repr(e)) from None
    if len(data) > limit:
        raise E.TooLarge(f"The {what} in '{name}' is larger than the limit.")
    return data


def _scan(z: zipfile.ZipFile, name: str, limits: Limits) -> tuple[list[zipfile.ZipInfo], ArchiveInfo]:
    """Check the archive's entries (names, links, encryption, sizes, ratios, format and version)
    without unpacking anything. Returns the entries to unpack and what the file is."""
    infos = z.infolist()
    if len(infos) > limits.max_archive_members:
        raise E.TooLarge("The file contains far too many parts.")
    kind, version, extra = "legacy", 0, {}
    first = infos[0] if infos else None
    if first is not None and first.filename == MIMETYPE_NAME:
        got = _read_member(z, first, 256, "format marker", name)
        if got.strip() != MIMETYPE:
            raise E.UnsupportedFile(f"'{name}' is a different kind of file ({got[:60].decode('ascii', 'replace')!r}), "
                                    "not a Lodovico project.")
        if first.compress_type != zipfile.ZIP_STORED:
            raise E.UnsupportedFile(f"'{name}' is not a Lodovico project file (its format marker is not in "
                                    "the expected form).")
        kind = "lodovico"
        names_all = [i.filename for i in infos]
        if INFO_NAME not in names_all:
            raise E.DamagedFile(f"'{name}' is damaged: it has no {INFO_NAME}.")
        raw = _read_member(z, infos[names_all.index(INFO_NAME)], MAX_INFO_BYTES, "format description", name)
        try:
            extra = json.loads(raw.decode("utf-8"))
            if not isinstance(extra, dict) or extra.get("format") != FORMAT_NAME:
                raise ValueError("wrong format name")
            version = extra.get("format_version")
            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                raise ValueError("bad version")
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise E.DamagedFile(f"'{name}' is damaged: its {INFO_NAME} cannot be read.") from None
        if version > FORMAT_VERSION:
            raise E.NewerFormat(
                f"'{name}' was saved by a newer version of Lodovico (file format {version}; this version "
                f"opens formats up to {FORMAT_VERSION}).",
                "Update Lodovico to open it. Nothing has been changed.")
    else:
        if any(i.filename == MIMETYPE_NAME for i in infos):
            raise E.UnsupportedFile(f"'{name}' is not a Lodovico project file (its format marker is not first).")
        if not any(i.filename == MANIFEST for i in infos) and not any(i.filename.startswith("sources/") for i in infos):
            raise E.InputRejected(f"'{name}' is not a Lodovico project (it has no manifest.json).")
    names: set[str] = set()
    lowered: set[str] = set()
    todo: list[zipfile.ZipInfo] = []
    declared = 0
    for info in infos:
        fn = info.filename
        raw = info.orig_filename or fn
        if fn in (MIMETYPE_NAME, INFO_NAME) and kind == "lodovico":
            if fn in names:
                raise E.InputRejected(f"The file contains '{fn}' twice, so Lodovico did not open it.")
            names.add(fn)
            continue
        if fn in _DIRS and info.is_dir():
            continue
        # ``filename`` is the name after the zip library rewrites separators.
        # On Windows that turns ``sources\x.png`` into ``sources/x.png``, which
        # would look allowed. The name stored in the file (``orig_filename``)
        # is what was actually packed, and a backslash there is still hostile.
        if any(not _ALLOWED.match(n) or n.rsplit("/", 1)[-1] in (".", "..") or _BAD_CHARS.search(n)
               for n in (fn, raw)) or fn in names or fn.lower() in lowered or raw.lower() in lowered:
            raise E.InputRejected(f"The file contains an unexpected entry ({fn[:80]!r}), "
                                  "so Lodovico did not open it.")
        mode = (info.external_attr >> 16) & 0o170000
        if mode and not stat.S_ISREG(mode):
            raise E.InputRejected("The file contains a link or special file, which is not allowed.")
        if info.flag_bits & 0x1:
            raise E.EncryptedPDF("The file is password-protected.")
        if info.compress_size and info.file_size / max(1, info.compress_size) > limits.max_archive_ratio:
            raise E.TooLarge("The file is compressed in a suspicious way (a possible 'zip bomb').")
        if fn in (MANIFEST, AUTOSAVE_FILE) and info.file_size > limits.max_project_json_bytes:
            raise E.TooLarge("The project description in the file is larger than the limit.")
        if fn == MEI_FILE and info.file_size > limits.max_mei_bytes:
            raise E.TooLarge("The MEI in the file is larger than the limit.")
        names.add(fn)
        lowered.add(fn.lower())
        declared += info.file_size
        todo.append(info)
    if MANIFEST not in names:
        raise E.InputRejected(f"'{name}' is not a Lodovico project (it has no manifest.json).")
    if declared > limits.max_archive_bytes:
        raise E.TooLarge("The file would unpack to more than the size limit.")
    ai = ArchiveInfo(kind=kind, format_version=version, title=str(extra.get("title", ""))[:300],
                     pages=int(extra["pages"]) if isinstance(extra.get("pages"), int) else 0,
                     sources=int(extra["sources"]) if isinstance(extra.get("sources"), int) else 0,
                     unpacked_bytes=declared, has_autosave=AUTOSAVE_FILE in names,
                     schema_version=extra.get("schema_version") if isinstance(extra.get("schema_version"), int) else None,
                     lodovico_version=str(extra.get("lodovico_version", ""))[:40])
    return todo, ai


def inspect(archive: str | os.PathLike, limits: Limits | None = None) -> ArchiveInfo:
    """What a project file is and holds, from its contents; raises the same plain errors as opening.
    Nothing is written."""
    limits = limits or Limits.from_env()
    archive = Path(archive)
    try:
        z = _open_zip(archive)
        with z:
            todo, ai = _scan(z, archive.name, limits)
            mi = next(i for i in todo if i.filename == MANIFEST)
            data = _parse_manifest(_read_member(z, mi, limits.max_project_json_bytes, "project description",
                                                archive.name), "manifest.json in the file")
            ai.title = data.title or ai.title
            ai.pages, ai.sources = len(data.pages), len(data.sources)
            ai.schema_version = data.schema_version
        ai.size = archive.stat().st_size
        return ai
    except E.LodovicoError:
        raise
    except OSError as e:
        raise E.InputRejected(f"The file '{archive.name}' could not be read.", detail=repr(e)) from None
    except Exception as e:  # noqa: BLE001 - zlib errors etc.
        raise E.DamagedFile(f"The file '{archive.name}' is damaged.", detail=repr(e)) from None


def free_name(folder: str | os.PathLike, wanted: str) -> Path:
    """`folder/wanted`, or `folder/wanted 2`, `... 3` when that is taken: a path that does not exist."""
    from .fsio import sanitize_filename
    base = sanitize_filename(wanted or "project", 100)
    folder = Path(folder)
    cand = folder / base
    n = 1
    while cand.exists():
        n += 1
        cand = folder / f"{base} {n}"
        if n > 10_000:
            raise E.StorageError("No free name was found for the project.")
    return cand


def open_archive(archive: str | os.PathLike, dest: str | os.PathLike, limits: Limits | None = None, *,
                 progress: Progress | None = None, cancel: threading.Event | None = None,
                 accept_damaged: bool = False) -> OpenedArchive:
    """Unpack a project file into the NEW folder `dest` and open it. Never overwrites: if `dest`
    exists the open is refused (ProjectExists, carrying a free name). The folder appears complete
    or not at all. Checksums of the originals and working images are compared with the files; a
    mismatch refuses the open (ChecksumMismatch) unless accept_damaged, and is listed either way."""
    limits = limits or Limits.from_env()
    archive, dest = Path(archive), Path(dest)
    check_path_text(dest, "project folder")
    if dest.exists():
        raise E.ProjectExists(f"'{dest}' already exists, so nothing was opened (an existing project is never "
                              "overwritten).", "Choose a new folder name.", suggestion=str(free_name(dest.parent, dest.name)))
    if not dest.parent.is_dir():
        # The projects folder is Lodovico's own. A fresh install does not have it
        # yet, and opening the suggested project must create it. Any other
        # missing folder was named by the person, and is reported as missing
        # rather than created (on macOS, trying to create it can look like a
        # permission error).
        own = projects_dir()
        try:
            chosen = dest.parent.resolve() == own.resolve()
        except OSError:
            chosen = False
        if chosen:
            try:
                own.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise E.storage_error_from_oserror(e, "create the projects folder") from None
        else:
            raise E.UsageError(f"The folder '{dest.parent}' does not exist.",
                               "Choose a folder that exists, or create it first.")
    work = dest.with_name(f".{dest.name}.{uuid.uuid4().hex[:8]}.unpacking")
    try:
        z = _open_zip(archive)
        with z:
            todo, ai = _scan(z, archive.name, limits)
            ai.size = archive.stat().st_size
            mi = next(i for i in todo if i.filename == MANIFEST)
            data = _parse_manifest(_read_member(z, mi, limits.max_project_json_bytes, "project description",
                                                archive.name), "manifest.json in the file")
            ai.title, ai.pages, ai.sources, ai.schema_version = data.title or ai.title, len(data.pages), len(data.sources), data.schema_version
            declared = sum(i.file_size for i in todo)
            notes: list[str] = []
            try:
                work.mkdir(parents=True)
            except FileNotFoundError:
                raise E.UsageError(f"The folder '{dest.parent}' does not exist.",
                                   "Choose a folder that exists, or create it first.") from None
            for sub in SUBDIRS:
                (work / sub).mkdir()
            written = 0
            sums: dict[str, str] = {}
            for info in todo:
                _cancelled(cancel)
                target = work / info.filename
                h = hashlib.sha256()
                try:
                    with z.open(info) as src, open(target, "xb") as out:
                        while True:
                            chunk = src.read(CHUNK)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > limits.max_archive_bytes or written > declared + 1024:
                                raise E.TooLarge("The file unpacks to more data than it declares; "
                                                 "it was refused as unsafe.")
                            out.write(chunk)
                            h.update(chunk)
                            if progress:
                                progress(written, declared, info.filename)
                            _cancelled(cancel)
                except (zipfile.BadZipFile, zlib.error, EOFError) as e:
                    raise E.DamagedFile(f"The file '{archive.name}' is damaged: '{info.filename[:80]}' cannot be "
                                        "read back correctly (it may be incomplete).", detail=repr(e)) from None
                sums[info.filename] = h.hexdigest()
        # checks against the checksums recorded in the project
        mism: list[dict] = []
        checked = 0
        want: dict[str, tuple[str, str]] = {}
        for s in data.sources:
            want[s.stored] = (s.sha256, f"original {s.original_name or s.id}")
        for p in data.pages:
            want.setdefault(p.image, (p.image_sha256, f"image of page {p.label or p.id}"))
        for rel, (sha, what) in sorted(want.items()):
            if rel not in sums:
                mism.append({"file": rel, "kind": "missing", "what": what})
            else:
                checked += 1
                if sums[rel] != sha:
                    mism.append({"file": rel, "kind": "changed", "what": what, "expected": sha, "actual": sums[rel]})
        if mism and not accept_damaged:
            shown = "; ".join(f"{m['what']} ({m['kind']})" for m in mism[:5]) + (" ..." if len(mism) > 5 else "")
            raise E.ChecksumMismatch(
                f"'{archive.name}' does not match its own checksums: {shown}. The file may be damaged, or "
                "changed after it was saved.",
                "Nothing was opened. Get the file again, or open it anyway if you accept this.",
                mismatches=mism)
        if mism:
            notes.append(f"{len(mism)} file(s) do not match their checksums; opened anyway as asked.")
        _parse_manifest((work / MANIFEST).read_bytes(), "manifest.json")
        if AUTOSAVE_FILE in sums:
            try:
                _parse_manifest((work / AUTOSAVE_FILE).read_bytes(), "autosave")
            except E.LodovicoError:
                (work / AUTOSAVE_FILE).unlink(missing_ok=True)
                notes.append("The unsaved work (autosave) in the file was damaged and was left out.")
        if dest.exists():
            raise E.ProjectExists(f"'{dest}' appeared while unpacking, so nothing was opened.", "Choose a new folder name.",
                                  suggestion=str(free_name(dest.parent, dest.name)))
        os.replace(work, dest)
        fsync_dir(dest.parent)
    except E.LodovicoError:
        shutil.rmtree(work, ignore_errors=True)
        raise
    except OSError as e:
        shutil.rmtree(work, ignore_errors=True)
        raise E.storage_error_from_oserror(e, "open the project file") from None
    except BaseException as e:
        shutil.rmtree(work, ignore_errors=True)
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        from .worker import Cancelled
        if isinstance(e, Cancelled):
            raise
        raise E.DamagedFile(f"The file '{archive.name}' is damaged.", detail=repr(e)) from None
    try:
        proj = Project.open(dest, limits)
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return OpenedArchive(project=proj, info=ai, checked=checked, mismatches=mism, notes=notes)


def unpack(archive: str | os.PathLike, dest: str | os.PathLike, limits: Limits | None = None, **kw) -> Project:
    """Open a project file into a new folder; returns the project (see open_archive for the report)."""
    return open_archive(archive, dest, limits, **kw).project


"""Lodovico project folders: create, open, save, recover, check and repair.

A project is a folder::

    MyProject/
      manifest.json     what is in the project (the commit point of every save)
      project.mei       the MEI file: facsimile surfaces and zones (regions)
      sources/          the original files, byte-for-byte as imported
      derived/          working images (PDF pages, TIFF frames, converted images)
      backups/          the previous versions of manifest.json and project.mei
      autosave/         unsaved work from an editing session (used by later screens)
      recovered/        anything set aside by a repair; never deleted automatically

Every save writes project.mei first and manifest.json last, each through a
temporary file that is renamed into place. The manifest carries a generation
number that the MEI repeats, so a save interrupted between the two is
detected and repaired from the manifest.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from pydantic import ValidationError

from . import PROJECT_SCHEMA_VERSION, mei
from . import errors as E
from .fsio import atomic_write_bytes, check_path_text, fault_point, read_limited, safe_join, sha256_file
from .limits import Limits
from .lock import LOCK_NAME, ProjectLock
from .model import ProjectData, Region, Rights, clean_text, now_iso
from .sniff import detect_bytes

log = logging.getLogger("lodovico.project")

MANIFEST = "manifest.json"
MEI_FILE = "project.mei"
SUBDIRS = ("sources", "derived", "backups", "autosave", "recovered", "models")
KEEP_BACKUPS = 20
_BACKUP_RE = re.compile(r"^gen-(\d{8,12})$")


def _dump(data: ProjectData) -> bytes:
    return json.dumps(data.model_dump(mode="json"), indent=2, ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _reject_constant(name: str):
    raise ValueError(f"invalid number {name}")


_GEN_JSON = re.compile(rb'"generation"\s*:\s*(\d+)')


def manifest_generation(raw: bytes) -> int | None:
    """Read the generation number from a manifest without checking every field.

    Saving only needs this number. A full parse is used when the number cannot
    be found, so a damaged file still follows the old path.
    """
    m = _GEN_JSON.search(raw)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def _parse_manifest(raw: bytes, label: str = "manifest.json") -> ProjectData:
    try:
        obj = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as e:
        raise E.ProjectDamaged(f"The project file {label} is damaged (it is not valid JSON).",
                               detail=repr(e)) from None
    if not isinstance(obj, dict) or obj.get("format") != "lodovico-project":
        raise E.ProjectDamaged(f"{label} is not a Lodovico project file.")
    ver = obj.get("schema_version")
    if isinstance(ver, int) and not isinstance(ver, bool) and ver > PROJECT_SCHEMA_VERSION:
        raise E.ProjectError(
            "This project was saved by a newer version of Lodovico.",
            "Update Lodovico to open it. The project has not been changed.")
    try:
        _map_legacy_accidentals(obj)
        return ProjectData.model_validate(obj)
    except (ValidationError, RecursionError, TypeError, ValueError) as e:
        raise E.ProjectDamaged(f"The project file {label} contains inconsistent information.",
                               detail=str(e)[:4000]) from None


def _map_legacy_accidentals(obj: dict) -> None:
    """An older project may still name a double sharp or double flat. Load those as a sharp or a flat."""
    for r in obj.get("regions") or []:
        if not isinstance(r, dict):
            continue
        if r.get("cls") == "accid.dblsharp":
            r["cls"] = "accid.sharp"
        elif r.get("cls") == "accid.dblflat":
            r["cls"] = "accid.flat"
        if r.get("was") == "accid.dblsharp":
            r["was"] = "accid.sharp"
        elif r.get("was") == "accid.dblflat":
            r["was"] = "accid.flat"


@dataclass
class OpenReport:
    recovered_from: str | None = None     # None, "backup gen-…", "autosave", "mei"
    problems: list[str] = field(default_factory=list)
    mei_stale: bool = False
    damaged_files: list[str] = field(default_factory=list)


class Project:
    def __init__(self, path: Path, data: ProjectData, report: OpenReport, limits: Limits):
        self.path = path
        self.data = data
        self.report = report
        self.limits = limits

    # ----------------------------------------------------------------- create
    @classmethod
    def create(cls, path: str | os.PathLike, title: str = "", limits: Limits | None = None) -> "Project":
        limits = limits or Limits.from_env()
        check_path_text(path, "project folder")
        p = Path(path)
        try:
            if p.exists():
                if not p.is_dir():
                    raise E.UsageError(f"'{p}' already exists and is a file.",
                                       "Choose a new folder name for the project.")
                if any(p.iterdir()):
                    raise E.UsageError(f"The folder '{p}' is not empty.",
                                       "Choose a new or empty folder for the project.")
            p.mkdir(parents=True, exist_ok=True)
            for d in SUBDIRS:
                (p / d).mkdir(exist_ok=True)
        except OSError as e:
            raise E.storage_error_from_oserror(e, "create the project folder") from None
        ts = now_iso()
        data = ProjectData(project_id=uuid.uuid4().hex, title=clean_text(title or p.name, 300),
                           created=ts, modified=ts, generation=0)
        # One print, named after the project, so books have a source from the start.
        data = ProjectData.model_validate(data.model_dump(mode="json"))
        proj = cls(p, data, OpenReport(), limits)
        with ProjectLock(p):
            proj._commit(data, previous=None)
        return proj

    # ------------------------------------------------------------------- open
    @classmethod
    def open(cls, path: str | os.PathLike, limits: Limits | None = None) -> "Project":
        limits = limits or Limits.from_env()
        check_path_text(path, "project folder")
        p = Path(path)
        if p.name == MANIFEST and p.is_file():
            p = p.parent
        try:
            is_dir = p.is_dir()
        except OSError:
            is_dir = False
        if not is_dir:
            raise E.ProjectNotFound(f"No Lodovico project was found at '{p}'.",
                                    "Check the folder name, or create one with 'lodovico new'.")
        data, report = cls._load(p, limits)
        return cls(p, data, report, limits)

    @classmethod
    def _load(cls, p: Path, limits: Limits) -> tuple[ProjectData, OpenReport]:
        report = OpenReport()
        mpath = p / MANIFEST
        data: ProjectData | None = None
        if not mpath.exists():
            if not (p / MEI_FILE).exists() and not (p / "backups").is_dir():
                raise E.ProjectNotFound(f"'{p}' is not a Lodovico project folder (it has no {MANIFEST}).",
                                        "Create a project with 'lodovico new'.")
            report.problems.append(f"{MANIFEST} is missing.")
        else:
            try:
                data = _parse_manifest(read_limited(mpath, limits.max_project_json_bytes))
            except E.ProjectDamaged as e:
                log.warning("manifest damaged in %s: %s %s", p, e.message, e.detail)
                report.problems.append(e.message)
                report.damaged_files.append(MANIFEST)
            except OSError as e:
                raise E.ProjectError(f"The project file {MANIFEST} could not be read.",
                                     "Check that you have permission to read the folder.",
                                     detail=repr(e)) from None
        if data is None:
            data = cls._recover(p, limits, report)
        # MEI consistency
        mei_path = p / MEI_FILE
        try:
            raw = read_limited(mei_path, limits.max_mei_bytes) if mei_path.exists() else None
        except (OSError, E.LodovicoError):
            raw = None
        gen = mei.generation_of(raw) if raw else None
        if gen != data.generation:
            report.mei_stale = True
            report.problems.append("project.mei is missing, damaged or out of date; it will be rewritten "
                                   "from the manifest on the next save or repair.")
        # Files
        for s in data.sources:
            try:
                if not safe_join(p, s.stored).is_file():
                    report.problems.append(f"The original file for {s.id} ({s.original_name}) is missing.")
            except E.ProjectDamaged as e:
                report.problems.append(e.message)
        for pg in data.pages:
            try:
                if not safe_join(p, pg.image).is_file():
                    report.problems.append(f"The image for page {pg.id} ({pg.label}) is missing.")
            except E.ProjectDamaged as e:
                report.problems.append(e.message)
        return data, report

    @classmethod
    def _recover(cls, p: Path, limits: Limits, report: OpenReport) -> ProjectData:
        # 1. Backups, newest first.
        for gen_dir in cls._backup_dirs(p):
            try:
                data = _parse_manifest(read_limited(gen_dir / MANIFEST, limits.max_project_json_bytes),
                                       f"backup {gen_dir.name}")
            except (E.LodovicoError, OSError):
                continue
            report.recovered_from = f"backup {gen_dir.name}"
            report.problems.append(f"Recovered the project from its most recent good backup ({gen_dir.name}). "
                                   "Changes after that backup may be missing.")
            # The newest backup holds the state *before* the last save. If the MEI is
            # newer and complete, add back any regions it has for known pages.
            cls._merge_newer_mei_regions(p, data, limits, report)
            return data
        # 2. Rebuild from the MEI file and the sources folder.
        try:
            data = cls._rebuild_from_mei(p, limits)
        except E.LodovicoError as e:
            log.error("recovery from MEI failed: %s %s", e.message, e.detail)
            raise E.ProjectDamaged(
                "This project is damaged and Lodovico could not rebuild it.",
                "Your original files are safe in its 'sources' folder; you can import them into a new "
                "project with 'lodovico new' and 'lodovico import'.") from None
        report.recovered_from = "mei"
        report.problems.append("Rebuilt the project from project.mei and the files in its folders.")
        return data

    @staticmethod
    def _backup_dirs(p: Path) -> list[Path]:
        bdir = p / "backups"
        try:
            dirs = [d for d in bdir.iterdir() if d.is_dir() and _BACKUP_RE.match(d.name)]
        except OSError:
            return []
        return sorted(dirs, key=lambda d: int(_BACKUP_RE.match(d.name).group(1)), reverse=True)

    @classmethod
    def _merge_newer_mei_regions(cls, p: Path, data: ProjectData, limits: Limits, report: OpenReport) -> None:
        try:
            raw = read_limited(p / MEI_FILE, limits.max_mei_bytes)
            gen = mei.generation_of(raw)
            if gen is None or gen <= data.generation:
                return
            fac = mei.facsimile_from_mei(raw)
        except Exception:  # noqa: BLE001
            return
        known = {r.id for r in data.regions}
        pages = {pg.id: pg for pg in data.pages}
        added = 0
        for r in fac["regions"]:
            if r.get("id") in known or r.get("page_id") not in pages:
                continue
            try:
                cand = Region.model_validate(r)
                pg = pages[cand.page_id]
                if cand.x + cand.w > pg.width or cand.y + cand.h > pg.height:
                    continue
            except (ValidationError, ValueError, TypeError):
                continue
            data.regions.append(cand)
            num = int(cand.id.split("-")[1])
            data.counters.region = max(data.counters.region, num)
            added += 1
        if added:
            report.problems.append(f"Restored {added} region(s) from the newer project.mei.")

    @classmethod
    def _rebuild_from_mei(cls, p: Path, limits: Limits) -> ProjectData:
        raw = read_limited(p / MEI_FILE, limits.max_mei_bytes)
        fac = mei.facsimile_from_mei(raw)
        ts = now_iso()
        pid = fac.get("project_id")
        if not (isinstance(pid, str) and re.fullmatch(r"[0-9a-f]{32}", pid)):
            pid = uuid.uuid4().hex
        sources: dict[str, dict] = {}
        try:
            entries = sorted((p / "sources").iterdir())
        except OSError:
            entries = []
        for f in entries:
            m = re.match(r"^(src-\d{4,9})__", f.name)
            if not m or not f.is_file() or f.is_symlink():
                continue
            try:
                with open(f, "rb") as fh:
                    fmt = detect_bytes(fh.read(1024))
                if fmt is None:
                    continue
                sources[f"sources/{f.name}"] = {
                    "id": m.group(1), "stored": f"sources/{f.name}",
                    "original_name": clean_text(f.name.split("__", 1)[1], 300) or f.name,
                    "format": fmt, "size": f.stat().st_size, "sha256": sha256_file(f),
                    "total_pages": 1, "imported_at": ts}
                if m.group(1) in fac.get("rights", {}):
                    try:
                        sources[f"sources/{f.name}"]["rights"] = Rights.model_validate(
                            fac["rights"][m.group(1)]).model_dump(mode="json")
                    except ValidationError:
                        pass
            except OSError:
                continue
        pages = []
        for pg in fac["pages"]:
            orig = pg.get("original") or ""
            stored, _, frag = orig.partition("#page=")
            src = sources.get(stored)
            img = pg.get("image")
            if src is None or not img:
                continue
            try:
                index = max(0, int(frag) - 1) if frag else 0
                img_path = safe_join(p, img)
                if not img_path.is_file():
                    continue
                src["total_pages"] = max(src["total_pages"], index + 1)
                pages.append({"id": pg["id"], "source_id": src["id"], "index_in_source": index,
                              "label": clean_text(pg.get("label", ""), 300), "width": pg["width"],
                              "height": pg["height"], "image": img, "image_sha256": sha256_file(img_path),
                              "derived": img.startswith("derived/"), "original_mode": "unknown",
                              "iiif": pg.get("iiif"), "turned": pg.get("turned", 0)})
            except (OSError, ValueError, TypeError, E.LodovicoError):
                continue
        obj = {"project_id": pid, "title": fac.get("title", ""), "created": ts, "modified": ts,
               "generation": (mei.generation_of(raw) or 0), "sources": list(sources.values()),
               "pages": [], "regions": []}
        if fac.get("piece"):
            obj["piece"] = fac["piece"]
        # Add pages and regions one at a time so a single bad entry is dropped, not everything.
        data = ProjectData.model_validate(obj)
        for pg in pages:
            try:
                trial = ProjectData.model_validate({**data.model_dump(mode="json"),
                                                    "pages": [*data.model_dump(mode="json")["pages"], pg]})
                data = trial
            except ValidationError:
                continue
        for r in fac["regions"]:
            try:
                trial = ProjectData.model_validate({**data.model_dump(mode="json"),
                                                    "regions": [*data.model_dump(mode="json")["regions"], r]})
                data = trial
            except ValidationError:
                continue
        for c in fac.get("corrections", []):
            try:
                trial = ProjectData.model_validate({**data.model_dump(mode="json"),
                                                    "corrections": [*data.model_dump(mode="json")["corrections"], c]})
                data = trial
            except ValidationError:
                continue
        for j in fac.get("rejections", []):
            try:
                trial = ProjectData.model_validate({**data.model_dump(mode="json"),
                                                    "rejections": [*data.model_dump(mode="json")["rejections"], j]})
                data = trial
            except ValidationError:
                continue
        for kind, items, prefix in (("source", data.sources, "src"), ("page", data.pages, "p"),
                                    ("region", data.regions, "r"), ("correction", data.corrections, "c")):
            nums = [int(x.id.split("-")[1]) for x in items]
            setattr(data.counters, kind, max(nums, default=0))
        return data

    # ------------------------------------------------------------------- save
    @contextlib.contextmanager
    def transaction(self, lock_timeout: float = 30.0) -> Iterator[ProjectData]:
        """Lock the project, reload it from disk, let the caller change it, then save.

        Reloading under the lock means two programs changing the same project
        never overwrite each other's work.
        """
        with ProjectLock(self.path, timeout=lock_timeout):
            data, report = self._load(self.path, self.limits)
            work = data.model_copy(deep=True)
            yield work
            if report.recovered_from or report.damaged_files:
                self._set_aside_damaged(report)
            self._commit(work, previous=data)
            self.data = work
            self.report = OpenReport()

    def save(self) -> None:
        """Save the in-memory data (used after a recovery or by `validate --repair`)."""
        with ProjectLock(self.path):
            _, report = self._load(self.path, self.limits)
            if report.recovered_from or report.damaged_files:
                self._set_aside_damaged(report)
            self._commit(self.data, previous=None)
            self.report = OpenReport()

    def _set_aside_damaged(self, report: OpenReport) -> None:
        dest = self.path / "recovered" / f"damaged-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        for name in {MANIFEST, MEI_FILE}:
            src = self.path / name
            if src.is_file():
                try:
                    dest.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest / name)
                except OSError as e:
                    raise E.storage_error_from_oserror(e, "keep a copy of the damaged project files") from None

    def _commit(self, data: ProjectData, previous: ProjectData | None) -> None:
        try:
            checked = ProjectData.model_validate(data.model_dump(mode="json"))
        except ValidationError as e:
            log.error("refusing to save inconsistent data: %s", e)
            raise E.LodovicoError("Lodovico refused to save because the change would make the project "
                                 "inconsistent. Nothing was changed.",
                                 "This is a bug; the details are in the log.", detail=str(e)) from None
        gens = [data.generation, previous.generation if previous is not None else 0]
        try:
            raw = read_limited(self.path / MANIFEST, self.limits.max_project_json_bytes)
            gen = manifest_generation(raw)
            gens.append(gen if gen is not None else _parse_manifest(raw).generation)
        except Exception:  # noqa: BLE001
            pass
        backups = self._backup_dirs(self.path)
        if backups:
            gens.append(int(_BACKUP_RE.match(backups[0].name).group(1)))
        try:
            gens.append(mei.generation_of(read_limited(self.path / MEI_FILE, self.limits.max_mei_bytes)) or 0)
        except Exception:  # noqa: BLE001
            pass
        checked.generation = max(gens) + 1
        checked.modified = now_iso()
        checked.schema_version = PROJECT_SCHEMA_VERSION  # older projects are upgraded on save
        for d in SUBDIRS:
            try:
                (self.path / d).mkdir(exist_ok=True)
            except OSError as e:
                raise E.storage_error_from_oserror(e, "save the project") from None
        self._backup_current()
        mei_bytes = mei.build(checked)
        if os.environ.get("LODOVICO_STRICT_MEI") == "1":
            errs = mei.schema_errors(mei_bytes)
            if errs:
                raise E.LodovicoError("Internal error: the MEI did not pass the MEI schema.", detail="\n".join(errs))
        try:
            old_mei = read_limited(self.path / MEI_FILE, self.limits.max_mei_bytes)
        except Exception:  # noqa: BLE001
            old_mei = None
        atomic_write_bytes(self.path / MEI_FILE, mei_bytes)
        fault_point("after_mei")
        try:
            atomic_write_bytes(self.path / MANIFEST, _dump(checked))
        except BaseException:
            # The manifest could not be written (for example the disk is full): put the previous MEI
            # back so both files still describe the same version. If even that fails, the MEI is
            # simply rewritten from the manifest on the next save or repair.
            if old_mei is not None:
                try:
                    atomic_write_bytes(self.path / MEI_FILE, old_mei)
                except Exception as e:  # noqa: BLE001
                    log.warning("could not put back the previous project.mei: %r", e)
            raise
        fault_point("after_manifest")
        data.generation = checked.generation
        data.modified = checked.modified
        data.schema_version = checked.schema_version
        self._prune_backups()

    def _backup_current(self) -> None:
        mpath = self.path / MANIFEST
        if not mpath.is_file():
            return
        try:
            raw = read_limited(mpath, self.limits.max_project_json_bytes)
            gen = manifest_generation(raw)
            if gen is None:
                gen = _parse_manifest(raw).generation
        except (E.LodovicoError, OSError):
            return  # never back up a damaged manifest over good backups
        bdir = self.path / "backups" / f"gen-{gen:08d}"
        if (bdir / MANIFEST).is_file():
            return
        try:
            bdir.mkdir(parents=True, exist_ok=True)
            mei_path = self.path / MEI_FILE
            if mei_path.is_file():
                atomic_write_bytes(bdir / MEI_FILE, read_limited(mei_path, self.limits.max_mei_bytes),
                                   "back up the project")
            atomic_write_bytes(bdir / MANIFEST, raw, "back up the project")
        except OSError as e:
            raise E.storage_error_from_oserror(e, "back up the project before saving") from None

    def _prune_backups(self) -> None:
        for d in self._backup_dirs(self.path)[KEEP_BACKUPS:]:
            shutil.rmtree(d, ignore_errors=True)

    # --------------------------------------------------------------- autosave
    def write_autosave(self, data: ProjectData) -> None:
        """Save unsaved editing work beside the project without committing it."""
        adir = self.path / "autosave"
        try:
            adir.mkdir(exist_ok=True)
        except OSError as e:
            raise E.storage_error_from_oserror(e, "autosave") from None
        atomic_write_bytes(adir / MANIFEST, _dump(data), "autosave")

    def autosave_data(self) -> ProjectData | None:
        """Return autosaved work newer than the saved project, if there is any."""
        apath = self.path / "autosave" / MANIFEST
        if not apath.is_file():
            return None
        try:
            auto = _parse_manifest(read_limited(apath, self.limits.max_project_json_bytes), "autosave")
        except (E.LodovicoError, OSError):
            return None
        if auto.project_id != self.data.project_id or auto.generation < self.data.generation:
            return None
        if _dump(auto.model_copy(update={"modified": "", "generation": 0})) == \
           _dump(self.data.model_copy(update={"modified": "", "generation": 0})):
            return None
        return auto

    def restore_autosave(self) -> bool:
        auto = self.autosave_data()
        if auto is None:
            return False
        with self.transaction() as d:
            d.title = auto.title
            d.piece = auto.piece.model_copy()
            d.regions = [r.model_copy() for r in auto.regions if d.page(r.page_id)]
            d.openings = [o.model_copy() for o in auto.openings if d.page(o.verso) and d.page(o.recto)]
            d.counters.region = max(d.counters.region, auto.counters.region)
            d.counters.opening = max(d.counters.opening, auto.counters.opening)
        self.clear_autosave()
        return True

    def clear_autosave(self) -> None:
        with contextlib.suppress(OSError):
            (self.path / "autosave" / MANIFEST).unlink()

    # -------------------------------------------------------------- utilities
    def file(self, rel: str) -> Path:
        return safe_join(self.path, rel)

    def summary(self) -> dict:
        d = self.data
        return {"path": str(self.path), "title": d.title, "project_id": d.project_id,
                "schema_version": d.schema_version, "generation": d.generation,
                "created": d.created, "modified": d.modified, "rights": d.rights,
                "piece": d.piece.model_dump(mode="json"),
                "sources": len(d.sources), "pages": len(d.pages), "regions": len(d.regions),
                "books": len(d.books), "pieces": len(d.pieces), "working": len(d.working),
                "holdings": len(d.holdings),
                "openings": len(d.openings),
                "recovered_from": self.report.recovered_from, "problems": list(self.report.problems)}


def is_lock_file(name: str) -> bool:
    return name == LOCK_NAME

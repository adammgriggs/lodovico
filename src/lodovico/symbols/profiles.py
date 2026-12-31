"""Named recognition-model profiles, kept apart so one source cannot spoil another.

A profile is a folder of weights plus a short description. The folder name is
an id that never changes (`base-mensural`, `pr-0001`, …). The display name can change:
renaming only rewrites the description, so every project that points at the
id keeps working.

`base-mensural` is always present and read-only. It holds the shipped readers for early printed mensural music,
the full white-mensural vocabulary, the default staff-strip settings, and the
baseline accuracy card. You branch a new profile from `base-mensural` (or from any
other profile) when a print or a hand needs its own copy. You can also start
blank, with untrained weights, when the script is so different that the
printed-music reader would be a hindrance. The shipped profile was formerly
named `base`. It was renamed because
a second notation family, an orchestral-part reader, is planned. Older saved
work is switched to the new name automatically.

Profiles live in Lodovico's settings folder, not inside one project, so the
same Italian-print profile can be used by several projects. A project, and
each print or manuscript inside it, stores only the profile id.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
from pathlib import Path

from .. import errors as E
from ..fsio import atomic_write_bytes
from ..model import clean_text, now_iso
from .ctc import MODEL_DIR, is_retired_model
from .strips import ABOVE, BELOW, HEIGHT, SPACE

# The single name of the shipped profile. It was renamed from `base` to leave
# room for a planned second notation family, an orchestral-part reader.
BASE_ID = "base-mensural"
# Older projects and profile stores still contain this name, so accept it.
LEGACY_BASE_ID = "base"
PROFILE_ID_RE = re.compile(rf"^(?:{re.escape(BASE_ID)}|{re.escape(LEGACY_BASE_ID)}|pr-\d{{4,9}})$")
INDEX_NAME = "index.json"
PROFILE_JSON = "profile.json"
# Files that belong to a profile's weights. Copied when branching or resetting.
WEIGHT_FILES = (
    "symbols-1.onnx", "symbols-1.json",
    "staff-ctc-2.onnx", "staff-ctc-2.json", "staff-ctc-2.pt",
    "staff-ctc-adapted.onnx", "staff-ctc-adapted.json", "staff-ctc-adapted.pt",
    "staff-ctc-replay.npz", "staff-ctc-replay.json",
    # Retired files are included so that resetting a profile also removes them.
    "staff-ctc-1.onnx", "staff-ctc-1.json", "staff-ctc-1.pt",
)
# The current whole-staff reader. The description is copied last: if an upgrade
# stops halfway, the old description remains and the next start tries again.
STAFF_FILES = ("staff-ctc-2.onnx", "staff-ctc-2.pt",
               "staff-ctc-replay.npz", "staff-ctc-replay.json", "staff-ctc-2.json")
# Names saved by earlier versions for whole-staff readers that have been removed.
RETIRED_READERS = frozenset(("staff-ctc-1", "staff-ctc-2", "staff-ctc-2-2026-12-31"))


def canonical_recogniser(recogniser):
    """Translate the name of a removed whole-staff reader into the current choice.

    The two available choices remain the current whole-staff reader and the
    symbol-box reader. Unknown values are left alone for the caller to refuse.
    """
    if isinstance(recogniser, str) and (
            recogniser in RETIRED_READERS or recogniser.startswith("staff-ctc-1-")
            or (recogniser.startswith("staff-ctc-2-") and recogniser != "staff-ctc")):
        return "staff-ctc"
    return recogniser
_LOCK = threading.RLock()


def user_config_dir() -> Path:
    """The same settings folder the screens use (see ``service.config_dir``)."""
    env = os.environ.get("LODOVICO_CONFIG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Lodovico"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Lodovico"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lodovico"


def profiles_root() -> Path:
    """Folder that holds every profile. Created on first use."""
    root = user_config_dir() / "profiles"
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise E.storage_error_from_oserror(e, "keep the recognition profiles") from None
    return root


def default_strip_prep() -> dict:
    """How a staff is cut out before either reader looks at it.

    These numbers match ``strips.py``: one staff space becomes 10 pixels, and
    the strip keeps three spaces above and below the staff.
    """
    return {
        "space_px": SPACE,
        "above_spaces": ABOVE,
        "below_spaces": BELOW,
        "height_px": HEIGHT,
        "max_width_px": 1536,
    }


def _now() -> str:
    return now_iso()


def canonical_profile_id(profile_id):
    """Return the current shipped-profile id when given its former id."""
    return BASE_ID if profile_id == LEGACY_BASE_ID else profile_id


def _base_folder() -> Path:
    """Locate the shipped profile, moving an older folder on first use.

    The whole folder moves together, preserving its reader files and recorded
    measurements. If a current folder already exists, prefer it and keep the
    older folder as it is. If the filesystem refuses the move, use the old folder.
    """
    root = profiles_root()
    current = root / BASE_ID
    legacy = root / LEGACY_BASE_ID
    if not current.exists() and legacy.is_dir():
        with _LOCK:
            if not current.exists() and legacy.is_dir():
                try:
                    legacy.rename(current)
                except OSError:
                    if not current.exists():
                        return legacy
    return current


def _normalise_record(record: dict) -> dict:
    """Read an older profile record using the shipped profile's current name."""
    if record.get("parent_id") == LEGACY_BASE_ID:
        record = {**record, "parent_id": BASE_ID}
    return record


def _check_id(profile_id: str) -> str:
    pid = str(profile_id or "").strip()
    if not PROFILE_ID_RE.fullmatch(pid):
        raise E.UsageError(f"'{pid[:40]}' is not a profile id.",
                           f"Use '{BASE_ID}', or an id such as pr-0001.")
    return canonical_profile_id(pid)


def _check_name(name: str) -> str:
    cleaned = clean_text(name, 200)
    if not cleaned:
        raise E.UsageError("Give the profile a name.",
                           "For example: 16th-century Italian prints.")
    return cleaned


def _index_path() -> Path:
    return profiles_root() / INDEX_NAME


def _read_index() -> dict:
    path = _index_path()
    if not path.is_file():
        return {"next": 1, "ids": [BASE_ID]}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"next": 1, "ids": [BASE_ID]}
    if not isinstance(obj, dict):
        return {"next": 1, "ids": [BASE_ID]}
    nxt = obj.get("next")
    ids = obj.get("ids")
    if not isinstance(nxt, int) or nxt < 1:
        nxt = 1
    if not isinstance(ids, list):
        ids = [BASE_ID]
    clean = []
    for item in ids:
        if isinstance(item, str) and PROFILE_ID_RE.fullmatch(item):
            item = canonical_profile_id(item)
            if item not in clean:
                clean.append(item)
    if BASE_ID not in clean:
        clean.insert(0, BASE_ID)
    return {"next": nxt, "ids": clean}


def _write_index(index: dict) -> None:
    atomic_write_bytes(_index_path(), json.dumps(index, indent=1).encode(), "save the profile list")


def _profile_dir(profile_id: str) -> Path:
    pid = _check_id(profile_id)
    if pid == BASE_ID:
        return _base_folder()
    return profiles_root() / pid


def _read_json(path: Path) -> dict | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


def _baseline_benchmark() -> dict:
    """The shipped accuracy card, with the whole-staff reader as the default."""
    symbols = _read_json(MODEL_DIR / "symbols-1.json") or {}
    staff = _read_json(MODEL_DIR / "staff-ctc-2.json") or {}
    ev = symbols.get("eval") if isinstance(symbols.get("eval"), dict) else {}
    overall = ev.get("overall") if isinstance(ev.get("overall"), dict) else {}
    return {
        "reader": "staff-ctc",
        "symbols": {
            "model": symbols.get("version") or "symbols-1",
            "tagged": overall.get("tagged"),
            "matched_iou50": None,
            "class_accuracy_on_matched": overall.get("class_accuracy_on_matched"),
            "note": "Frozen eval pages. The symbol-box reader remains available as the second reader.",
        },
        "staff_ctc": {
            "model": staff.get("version") or "staff-ctc-2",
            "clean_token_accuracy": staff.get("clean_token_accuracy"),
            "real_val_token_accuracy": staff.get("real_val_token_accuracy"),
            "note": "The default whole-staff reader included with Lodovico. It will keep being improved.",
        },
        "recorded": _now(),
    }


def _copy_packaged_weights(dest: Path) -> None:
    """Copy the shipped readers into a profile folder. Missing files are skipped."""
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("symbols-1.onnx", "symbols-1.json", "staff-ctc-2.onnx", "staff-ctc-2.json",
                 "staff-ctc-2.pt", "staff-ctc-replay.npz", "staff-ctc-replay.json"):
        src = MODEL_DIR / name
        if src.is_file():
            shutil.copy2(src, dest / name)


def _copy_weights(src_dir: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for name in WEIGHT_FILES:
        src = src_dir / name
        if src.is_file():
            shutil.copy2(src, dest / name)


def _blank_staff_weights(dest: Path) -> bool:
    """Write untrained whole-staff weights when the training libraries are present.

    Returns True when a blank ONNX file was written. Without those libraries the
    profile is still created; the first adaptation will try again.
    """
    try:
        from .crnn_torch import build, export_onnx, save_bytes
        import hashlib
        net = build()
        onnx_bytes = export_onnx(net)
        pt_bytes = save_bytes(net)
    except Exception:  # noqa: BLE001 - missing torch/onnx is a normal install
        return False
    digest = hashlib.sha256(onnx_bytes).hexdigest()
    card = {
        "name": "staff-ctc-blank",
        "version": "staff-ctc-blank",
        "base": "blank",
        "sha256": digest,
        "note": "Untrained whole-staff weights. Train this profile from checked staves.",
    }
    atomic_write_bytes(dest / "staff-ctc-adapted.onnx", onnx_bytes, "save blank staff weights")
    atomic_write_bytes(dest / "staff-ctc-adapted.pt", pt_bytes, "save blank staff weights")
    atomic_write_bytes(dest / "staff-ctc-adapted.json", json.dumps(card, indent=1).encode(),
                       "save blank staff weights")
    return True


def _base_record() -> dict:
    now = _now()
    return {
        "id": BASE_ID,
        "name": f"{BASE_ID} (shipped readers)",
        "description": "The shipped readers for early printed mensural music, the full white-mensural vocabulary, "
                       "and the default staff-strip settings. This profile cannot be changed.",
        "parent_id": None,
        "source_kind": "base",
        "read_only": True,
        "created_at": now,
        "updated_at": now,
        "strip_prep": default_strip_prep(),
        "training_log": [],
        "benchmark": _baseline_benchmark(),
        "vocab": "white-mensural",
    }


def _write_profile(folder: Path, record: dict) -> None:
    atomic_write_bytes(folder / PROFILE_JSON, json.dumps(record, indent=1, ensure_ascii=False).encode(),
                       "save the profile")


def ensure_base() -> dict:
    """Make sure the shipped mensural profile exists, and return its description.

    This is the read-only base-mensural profile (the shipped readers for early printed mensural music).
    """
    with _LOCK:
        return _ensure_base_unlocked()


def _refresh_staff_weights(folder: Path) -> None:
    """Put the installed whole-staff reader into a profile, writing its description last."""
    for name in STAFF_FILES:
        if (MODEL_DIR / name).is_file():
            atomic_write_bytes(folder / name, (MODEL_DIR / name).read_bytes(),
                               "update the shipped staff reader")


def _keep_retired_files(folder: Path, names: list[str]) -> None:
    """Move removed reader files into an unused backup folder within the same profile.

    Personal profiles are never deleted during an upgrade. Keeping these files
    aside means a person's earlier work is still on disk, although Lodovico no
    longer reads music with it.
    """
    present = [folder / name for name in names if (folder / name).is_file()]
    if not present:
        return
    backup = folder / "retired-readers"
    try:
        backup.mkdir(exist_ok=True)
        # Copy everything before removing anything, so an interrupted move can
        # be repeated. Choose another name if an earlier backup used this one.
        moved = []
        for src in present:
            dest = backup / src.name
            n = 1
            while dest.exists():
                if dest.read_bytes() == src.read_bytes():
                    break
                dest = backup / f"{src.stem}-{n}{src.suffix}"
                n += 1
            if not dest.exists():
                shutil.copy2(src, dest)
            moved.append(src)
        for src in moved:
            src.unlink()
    except OSError as e:
        raise E.storage_error_from_oserror(e, "keep the earlier reader files") from None


def _migrate_personal_profiles() -> None:
    """Bring every personal profile up to the current whole-staff reader.

    First find all personal profile folders, including any missing from the
    profile list. Replace copies of earlier shipped readers with the current
    one. A reader that the person adapted using the current kind of network
    stays as it is. A personal reader made with the removed first network is
    moved into a backup folder in that same profile.

    The profile keeps its identifier, name, symbol-box reader and training
    history, so projects continue to use it. Blank profiles remain blank
    because they are meant to learn without printed-music training.
    """
    packaged = _read_json(MODEL_DIR / "staff-ctc-2.json")
    if not packaged or not (MODEL_DIR / "staff-ctc-2.onnx").is_file():
        return
    for folder in sorted(profiles_root().iterdir()):
        if not folder.is_dir() or folder.is_symlink() or not re.fullmatch(r"pr-\d{4,9}", folder.name):
            continue
        record = _read_json(folder / PROFILE_JSON)
        if not record or record.get("id") != folder.name:
            continue
        old_files = ["staff-ctc-1" + suffix for suffix in (".onnx", ".json", ".pt")]
        adapted = folder / "staff-ctc-adapted.onnx"
        retired_adapted = any((folder / ("staff-ctc-adapted" + suffix)).is_file()
                              for suffix in (".onnx", ".json", ".pt")) and is_retired_model(adapted)
        shipped = folder / "staff-ctc-2.onnx"
        has_old = any((folder / name).is_file() for name in old_files)
        has_shipped = any((folder / ("staff-ctc-2" + suffix)).is_file()
                          for suffix in (".onnx", ".json", ".pt"))
        saved = _read_json(folder / "staff-ctc-2.json")
        blank = record.get("source_kind") == "blank"
        needs_current = (
            (has_shipped and (saved != packaged or not shipped.is_file()))
            or (not blank and not has_shipped and (has_old or retired_adapted))
        )
        bench = record.get("benchmark")
        bench_staff = bench.get("staff_ctc") if isinstance(bench, dict) else None
        needs_record = (
            isinstance(bench, dict) and (
                (needs_current and bool(bench_staff))
                or canonical_recogniser(bench.get("reader")) != bench.get("reader")
            )
        )
        if not (has_old or retired_adapted or needs_current or needs_record):
            continue

        # Keep the person's own earlier learning before replacing it.
        if retired_adapted:
            _keep_retired_files(folder, ["staff-ctc-adapted" + suffix for suffix in (".onnx", ".pt", ".json")])
        if needs_current:
            if adapted.is_file():
                # The person adapted the current kind of reader. Keep the
                # reminder examples that belong to that personal adaptation.
                for name in ("staff-ctc-2.onnx", "staff-ctc-2.pt", "staff-ctc-2.json"):
                    if (MODEL_DIR / name).is_file():
                        atomic_write_bytes(folder / name, (MODEL_DIR / name).read_bytes(),
                                           "update the shipped staff reader")
            else:
                _refresh_staff_weights(folder)
        if has_old:
            # These named files were shipped copies, unless the person adapted
            # them; keep them too so the upgrade loses no personal information.
            _keep_retired_files(folder, old_files)

        if needs_current and isinstance(bench, dict) and bench_staff:
            record = dict(record)
            bench = dict(bench)
            # Preserve the accuracy of a personal adaptation that is still used.
            if not adapted.is_file():
                bench["staff_ctc"] = _baseline_benchmark()["staff_ctc"]
            record["benchmark"] = bench
        if isinstance(record.get("benchmark"), dict):
            choice = record["benchmark"].get("reader")
            if canonical_recogniser(choice) != choice:
                record = dict(record)
                record["benchmark"] = {**record["benchmark"], "reader": "staff-ctc"}
        _write_profile(folder, record)


def _ensure_base_unlocked() -> dict:
    """Prepare the shipped profile and then upgrade any older personal profiles."""
    record = _ensure_shipped_base()
    _migrate_personal_profiles()
    return record


def _ensure_shipped_base() -> dict:
    folder = _base_folder()
    card_path = folder / PROFILE_JSON
    existing = _read_json(card_path) if card_path.is_file() else None
    saved_index = _read_json(_index_path())
    old_index = bool(saved_index and isinstance(saved_index.get("ids"), list)
                     and LEGACY_BASE_ID in saved_index["ids"])
    old_record = bool(existing and existing.get("id") == LEGACY_BASE_ID
                      and existing.get("read_only") is True)
    if old_record or old_index:
        # Bring the saved descriptions into line with the renamed folder.
        # Personal profiles keep all their learned work; only the note saying
        # which profile they were copied from changes.
        for path in profiles_root().iterdir():
            if not path.is_dir() or not re.fullmatch(r"pr-\d{4,9}", path.name):
                continue
            child = _read_json(path / PROFILE_JSON)
            if child and child.get("parent_id") == LEGACY_BASE_ID:
                _write_profile(path, _normalise_record(child))
        if old_record:
            fresh = _base_record()
            existing = dict(existing)
            existing["id"] = BASE_ID
            if existing.get("name") == "Base (shipped readers)":
                existing["name"] = fresh["name"]
            if str(existing.get("description") or "").startswith("The shipped general readers, "):
                existing["description"] = fresh["description"]
            _write_profile(folder, existing)
        if old_index:
            _write_index(_read_index())
    if existing and existing.get("id") == BASE_ID and existing.get("read_only") is True:
        # Refresh the shipped files if a reinstall brought newer weights, but
        # never let a caller rewrite the description of base-mensural.
        # New personal profiles, resets and adaptation must start from the
        # reader installed with this version of Lodovico.
        packaged_card = _read_json(MODEL_DIR / "staff-ctc-2.json")
        saved_card = _read_json(folder / "staff-ctc-2.json")
        if packaged_card and (MODEL_DIR / "staff-ctc-2.onnx").is_file():
            changed = (saved_card != packaged_card or not (folder / "staff-ctc-2.onnx").is_file())
            if changed:
                _refresh_staff_weights(folder)
            if changed or (packaged_card.get("date") and (
                    ((existing.get("benchmark") or {}).get("staff_ctc") or {}).get("model")
                    != packaged_card.get("version")
                    or (existing.get("benchmark") or {}).get("reader") != "staff-ctc")):
                # Also finish the upgrade if an earlier start copied the weights
                # but stopped before updating the profile description.
                existing = dict(existing)
                existing["benchmark"] = _baseline_benchmark()
                existing["updated_at"] = _now()
                _write_profile(folder, existing)
        # The protected base profile has no personal weights. Remove any copies
        # of earlier readers left there by an upgrade.
        if (MODEL_DIR / "staff-ctc-2.onnx").is_file():
            for suffix in (".onnx", ".json", ".pt"):
                old = folder / ("staff-ctc-1" + suffix)
                if old.is_file():
                    old.unlink()
            base_adapted = folder / "staff-ctc-adapted.onnx"
            if base_adapted.with_suffix(".json").is_file() and is_retired_model(base_adapted):
                for suffix in (".onnx", ".pt", ".json"):
                    old = folder / ("staff-ctc-adapted" + suffix)
                    if old.is_file():
                        old.unlink()
        if not (folder / "symbols-1.onnx").is_file() and (MODEL_DIR / "symbols-1.onnx").is_file():
            _copy_packaged_weights(folder)
        return existing
    folder.mkdir(parents=True, exist_ok=True)
    _copy_packaged_weights(folder)
    record = _base_record()
    _write_profile(folder, record)
    index = _read_index()
    if BASE_ID not in index["ids"]:
        index["ids"].insert(0, BASE_ID)
        _write_index(index)
    elif not _index_path().is_file():
        _write_index(index)
    return record


def _load(profile_id: str) -> dict:
    _ensure_base_unlocked()
    pid = _check_id(profile_id)
    folder = _profile_dir(pid)
    record = _read_json(folder / PROFILE_JSON)
    if record is None or record.get("id") != pid:
        raise E.UsageError(f"There is no profile '{pid}'.",
                           "List the profiles with: lodovico profiles list")
    return _normalise_record(record)


def _save(record: dict) -> dict:
    pid = _check_id(record["id"])
    if pid == BASE_ID or record.get("read_only"):
        raise E.UsageError("The base-mensural profile cannot be changed.",
                           "Branch a new profile from base-mensural, then adapt that copy.")
    record["updated_at"] = _now()
    folder = profiles_root() / pid
    folder.mkdir(parents=True, exist_ok=True)
    _write_profile(folder, record)
    return record


def _names_taken(except_id: str | None = None) -> set[str]:
    taken = set()
    for rec in list_profiles():
        if except_id and rec["id"] == except_id:
            continue
        taken.add(rec["name"].casefold())
    return taken


def _unique_name(name: str, except_id: str | None = None) -> str:
    cleaned = _check_name(name)
    if cleaned.casefold() in _names_taken(except_id):
        raise E.UsageError(f"A profile is already called '{cleaned}'.",
                           "Choose a different name. The id stays the same when you rename.")
    return cleaned


def _next_id(index: dict) -> str:
    n = int(index.get("next") or 1)
    existing = set(index.get("ids") or [])
    while f"pr-{n:04d}" in existing or (profiles_root() / f"pr-{n:04d}").exists():
        n += 1
    index["next"] = n + 1
    return f"pr-{n:04d}"


def list_profiles() -> list[dict]:
    """Every profile, base-mensural first, then the others in id order."""
    with _LOCK:
        _ensure_base_unlocked()
        index = _read_index()
        found = []
        seen = set()
        for pid in [BASE_ID, *sorted(i for i in index["ids"] if i != BASE_ID)]:
            folder = _profile_dir(pid)
            record = _read_json(folder / PROFILE_JSON)
            if record and record.get("id") == pid:
                found.append(_normalise_record(record))
                seen.add(pid)
        # Folders that exist but were missing from the index still count.
        try:
            extras = sorted(p.name for p in profiles_root().iterdir() if p.is_dir())
        except OSError:
            extras = []
        for pid in extras:
            if pid in seen or not PROFILE_ID_RE.fullmatch(pid):
                continue
            record = _read_json(profiles_root() / pid / PROFILE_JSON)
            if record and record.get("id") == pid:
                found.append(_normalise_record(record))
        return found


def get_profile(profile_id: str) -> dict:
    with _LOCK:
        return dict(_load(profile_id))


def profile_dir(profile_id: str) -> Path:
    """The folder for one profile. Creates base if needed. Does not create other ids."""
    with _LOCK:
        rec = _load(profile_id)
        return _profile_dir(rec["id"])


def create_profile(*, name: str, description: str = "", parent_id: str | None = BASE_ID,
                   blank: bool = False) -> dict:
    """Branch from an existing profile, or start blank.

    Branching copies the parent's weights so the new profile begins where the
    parent left off. Blank writes untrained whole-staff weights when it can,
    so a very different hand is not pulled toward printed music.
    """
    with _LOCK:
        _ensure_base_unlocked()
        display = _unique_name(name)
        desc = clean_text(description, 500)
        index = _read_index()
        pid = _next_id(index)
        folder = profiles_root() / pid
        folder.mkdir(parents=True, exist_ok=True)
        now = _now()
        if blank:
            parent = None
            kind = "blank"
            strip = default_strip_prep()
            bench = {"reader": "staff-ctc", "note": "Blank profile: no accuracy yet.", "recorded": now}
            trained = _blank_staff_weights(folder)
            if not trained:
                bench["note"] = ("Blank profile. Untrained weights will be written when the "
                                 "training libraries are installed.")
        else:
            parent = _check_id(parent_id or BASE_ID)
            parent_rec = _load(parent)
            _copy_weights(_profile_dir(parent), folder)
            if parent == BASE_ID and not (folder / "symbols-1.onnx").is_file():
                _copy_packaged_weights(folder)
            kind = "branched"
            strip = dict(parent_rec.get("strip_prep") or default_strip_prep())
            bench = dict(parent_rec.get("benchmark") or {})
        record = {
            "id": pid,
            "name": display,
            "description": desc,
            "parent_id": parent,
            "source_kind": kind,
            "read_only": False,
            "created_at": now,
            "updated_at": now,
            "strip_prep": strip,
            "training_log": [],
            "benchmark": bench,
            "vocab": "white-mensural",
        }
        _write_profile(folder, record)
        if pid not in index["ids"]:
            index["ids"].append(pid)
        _write_index(index)
        return dict(record)


def rename_profile(profile_id: str, name: str, description: str | None = None) -> dict:
    """Change the display name. The id, and every project link, stay the same."""
    with _LOCK:
        rec = _load(profile_id)
        if rec.get("read_only") or rec["id"] == BASE_ID:
            raise E.UsageError("The base-mensural profile cannot be renamed.",
                               "Branch a new profile if you want a different name.")
        rec["name"] = _unique_name(name, except_id=rec["id"])
        if description is not None:
            rec["description"] = clean_text(description, 500)
        return dict(_save(rec))


def reset_profile(profile_id: str) -> dict:
    """Put a mutable profile back to the shipped base-mensural weights. The id and name stay."""
    with _LOCK:
        rec = _load(profile_id)
        if rec.get("read_only") or rec["id"] == BASE_ID:
            raise E.UsageError("The base-mensural profile is already the shipped readers.",
                               "There is nothing to reset.")
        folder = profiles_root() / rec["id"]
        # Remove adapted copies, then copy base-mensural (or the packaged files) back in.
        for name in WEIGHT_FILES:
            path = folder / name
            try:
                if path.is_file():
                    path.unlink()
            except OSError as e:
                raise E.storage_error_from_oserror(e, "reset the profile") from None
        base_dir = _base_folder()
        if (base_dir / "symbols-1.onnx").is_file() or (base_dir / "staff-ctc-2.onnx").is_file():
            _copy_weights(base_dir, folder)
        else:
            _copy_packaged_weights(folder)
        base = _load(BASE_ID)
        rec["parent_id"] = BASE_ID
        rec["source_kind"] = "branched"
        rec["strip_prep"] = dict(base.get("strip_prep") or default_strip_prep())
        rec["training_log"] = []
        rec["benchmark"] = dict(base.get("benchmark") or _baseline_benchmark())
        rec["read_only"] = False
        return dict(_save(rec))


def delete_profile(profile_id: str) -> dict:
    """Remove a mutable profile. Projects that still name it fall back to base-mensural."""
    with _LOCK:
        rec = _load(profile_id)
        if rec.get("read_only") or rec["id"] == BASE_ID:
            raise E.UsageError("The base-mensural profile cannot be deleted.")
        folder = profiles_root() / rec["id"]
        try:
            shutil.rmtree(folder)
        except OSError as e:
            raise E.storage_error_from_oserror(e, "delete the profile") from None
        index = _read_index()
        index["ids"] = [i for i in index["ids"] if i != rec["id"]]
        _write_index(index)
        return {"deleted": rec["id"], "name": rec["name"],
                "message": f"Profile '{rec['name']}' was deleted. Projects that used it will read with base-mensural."}


def append_training_log(profile_id: str, entry: dict) -> dict:
    """Record one adaptation run on a mutable profile."""
    with _LOCK:
        rec = _load(profile_id)
        if rec.get("read_only") or rec["id"] == BASE_ID:
            raise E.UsageError("The base-mensural profile cannot be trained.",
                               "Branch a new profile from base-mensural first.")
        log = list(rec.get("training_log") or [])
        log.append(entry)
        rec["training_log"] = log[-200:]
        return dict(_save(rec))


def set_benchmark(profile_id: str, benchmark: dict) -> dict:
    with _LOCK:
        rec = _load(profile_id)
        if rec.get("read_only") or rec["id"] == BASE_ID:
            return rec
        rec["benchmark"] = dict(benchmark or {})
        return dict(_save(rec))


def resolve_profile_id(project, source_id: str | None = None) -> str:
    """The profile a project, or one of its sources, is using.

    A source may name its own profile. Otherwise the project's profile is used.
    A missing or unknown id falls back to base-mensural, so a deleted profile cannot
    stop a project from opening.
    """
    ensure_base()
    d = project.data
    pid = ""
    if source_id:
        holding = d.holding(source_id) if hasattr(d, "holding") else None
        if holding is not None:
            pid = getattr(holding, "profile_id", "") or ""
    if not pid:
        pid = getattr(d, "profile_id", "") or BASE_ID
    if not PROFILE_ID_RE.fullmatch(pid):
        return BASE_ID
    pid = canonical_profile_id(pid)
    folder = _profile_dir(pid) / PROFILE_JSON
    if not folder.is_file():
        return BASE_ID
    return pid


def select_profile(project, profile_id: str, *, source_id: str | None = None) -> dict:
    """Point a project, or one source, at a profile. The profile itself is not copied."""
    rec = get_profile(profile_id)
    with project.transaction() as d:
        if source_id:
            holding = d.holding(source_id)
            if holding is None:
                raise E.UsageError(f"There is no source '{str(source_id)[:40]}' in this project.")
            holding.profile_id = rec["id"]
        else:
            d.profile_id = rec["id"]
    return {"profile_id": rec["id"], "name": rec["name"], "source": source_id or "",
            "read_only": bool(rec.get("read_only"))}


def require_mutable(project, source_id: str | None = None, *, auto_branch: bool = False,
                    branch_name: str | None = None) -> dict:
    """Return the mutable profile this source may train.

    If the project is still on read-only base-mensural, either refuse with a plain
    message or, when the caller asked, branch a new profile and point the
    source at it.
    """
    pid = resolve_profile_id(project, source_id)
    rec = get_profile(pid)
    if not rec.get("read_only") and rec["id"] != BASE_ID:
        return rec
    if not auto_branch:
        raise E.UsageError(
            "This project is using the read-only base-mensural profile (the shipped readers for early printed mensural music), so the shipped readers were not changed.",
            "Branch a new profile first (lodovico profiles create --name \"…\"), "
            "or ask to branch automatically.")
    holding = None
    if source_id:
        holding = project.data.holding(source_id)
    label = (branch_name or (holding.name if holding is not None else project.data.title)
             or "Adapted reader")
    # Names must be unique: add a short suffix if needed.
    base_name = clean_text(label, 180) or "Adapted reader"
    name = base_name
    n = 2
    taken = {p["name"].casefold() for p in list_profiles()}
    while name.casefold() in taken:
        name = f"{base_name} ({n})"
        n += 1
    created = create_profile(name=name, description="Branched automatically so adaptation would not change base-mensural.",
                             parent_id=BASE_ID, blank=False)
    select_profile(project, created["id"], source_id=source_id)
    if not source_id:
        select_profile(project, created["id"])
    return created


def detector_weights(profile_id: str) -> Path | None:
    """The symbol-box ONNX file for this profile, or None to use the packaged one."""
    if canonical_profile_id(profile_id) == BASE_ID:
        return None
    folder = _profile_dir(profile_id)
    path = folder / "symbols-1.onnx"
    return path if path.is_file() else None


def staff_weights(profile_id: str) -> Path | None:
    """The whole-staff ONNX file for this profile, preferring an adapted copy."""
    profile_id = _check_id(profile_id)
    folder = _profile_dir(profile_id)
    adapted = folder / "staff-ctc-adapted.onnx"
    if adapted.is_file() and not is_retired_model(adapted):
        return adapted
    shipped = folder / "staff-ctc-2.onnx"
    if profile_id != BASE_ID and shipped.is_file() and not is_retired_model(shipped):
        return shipped
    return None


def staff_train_weights(profile_id: str) -> Path | None:
    """PyTorch weights to start an adaptation from, if this profile has them."""
    folder = _profile_dir(profile_id)
    for name in ("staff-ctc-adapted.pt", "staff-ctc-2.pt"):
        path = folder / name
        if path.is_file() and not is_retired_model(path):
            return path
    return None

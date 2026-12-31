"""Saved LilyPond export templates, kept with the user profile.

A musician's engraving style is usually the same from project to project, so
the saved templates live in one JSON file in the user settings folder, not
inside a project. The built-in default is never written to that file: it is
always listed first and cannot be renamed or deleted.

How a save works:

1. Read the file under a lock. If it is damaged, stop with a plain error and
   leave the file as it is.
2. Change the list in memory: add, rename, save, delete, or choose the active
   preset.
3. Write the whole file in one step, so a crash cannot leave half a save.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
from pathlib import Path

from .. import errors as E
from ..fsio import atomic_write_bytes
from ..symbols.profiles import user_config_dir
from .ly_template import (
    DEFAULT_OPTIONS,
    LyTemplate,
    default_template,
    options_from,
    validate_template,
)

MAX_USER_TEMPLATES = 50
MAX_NAME = 80
STORE_NAME = "lilypond-templates.json"
_LOCK = threading.RLock()
_ID = re.compile(r"^[0-9a-f]{8,32}$")


def store_path() -> Path:
    """The JSON file that holds this user's saved templates."""
    return user_config_dir() / STORE_NAME


def _empty_store() -> dict:
    return {"version": 1, "active": "default", "templates": []}


def _read_unlocked() -> dict:
    """Load the store. A missing file is empty. A damaged file is not overwritten."""
    path = store_path()
    if not path.exists():
        return _empty_store()
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise E.UsageError(
            "The saved LilyPond templates could not be read.",
            "The file was left as it is. Repair or remove lilypond-templates.json in the Lodovico settings folder.",
        ) from None
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("templates"), list):
        raise E.UsageError(
            "The saved LilyPond templates could not be read.",
            "The file was left as it is. Repair or remove lilypond-templates.json in the Lodovico settings folder.",
        )
    templates = []
    seen_ids = set()
    seen_names = set()
    for item in data["templates"]:
        if not isinstance(item, dict):
            raise E.UsageError("The saved LilyPond templates could not be read.")
        ident = str(item.get("id") or "")
        name = str(item.get("name") or "").strip()
        text = item.get("text")
        if not _ID.match(ident) or ident in seen_ids or not name or not isinstance(text, str):
            raise E.UsageError("The saved LilyPond templates could not be read.")
        key = name.casefold()
        if key in seen_names:
            raise E.UsageError("The saved LilyPond templates could not be read.")
        try:
            opts = options_from(item.get("options") or {})
        except E.UsageError:
            raise E.UsageError("The saved LilyPond templates could not be read.") from None
        seen_ids.add(ident)
        seen_names.add(key)
        templates.append({"id": ident, "name": name, "text": text, "options": opts})
    active = str(data.get("active") or "default")
    if active != "default" and active not in seen_ids:
        active = "default"
    return {"version": 1, "active": active, "templates": templates}


def _write_unlocked(data: dict) -> None:
    path = store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise E.storage_error_from_oserror(e, "save the LilyPond templates") from None
    payload = json.dumps(data, indent=1, ensure_ascii=False).encode("utf-8")
    atomic_write_bytes(path, payload, "save the LilyPond templates")


def _clean_name(name: str) -> str:
    text = str(name or "").strip()
    if not text or len(text) > MAX_NAME:
        raise E.UsageError("A template name must be 1 to 80 characters.")
    if text.casefold() == default_template().name.casefold():
        raise E.UsageError("That name is reserved for the built-in template.")
    return text


def _name_taken(templates: list[dict], name: str, *, skip_id: str = "") -> bool:
    key = name.casefold()
    return any(t["name"].casefold() == key and t["id"] != skip_id for t in templates)


def unique_name(name: str, templates: list[dict] | None = None) -> str:
    """Keep the given name, or add (2), (3), … when it is already used."""
    raw = str(name or "").strip() or "Template"
    if len(raw) > MAX_NAME:
        raw = raw[:MAX_NAME]
    rows = templates if templates is not None else _read_unlocked()["templates"]
    reserved = default_template().name.casefold()
    if raw.casefold() != reserved and not _name_taken(rows, raw):
        return raw
    stem = raw
    n = 2
    while True:
        suffix = f" ({n})"
        candidate = (stem[: MAX_NAME - len(suffix)] + suffix) if len(stem) + len(suffix) > MAX_NAME else stem + suffix
        if candidate.casefold() != reserved and not _name_taken(rows, candidate):
            return candidate
        n += 1
        if n > 1000:
            raise E.UsageError("Could not find a free name for that template.")


def _as_template(item: dict) -> LyTemplate:
    opts = item.get("options") or DEFAULT_OPTIONS
    return LyTemplate(
        text=item["text"],
        pitches=opts["pitches"],
        opening_clef=opts["opening_clef"],
        key_time=opts["key_time"],
        breaks=bool(opts["breaks"]),
        tempo=bool(opts["tempo"]),
        name=item["name"],
        id=item["id"],
    )


def _sorted_users(templates: list[dict]) -> list[dict]:
    return sorted(templates, key=lambda t: t["name"].casefold())


def list_templates() -> dict:
    """Built-in default first, then user presets alphabetically, plus the active id."""
    with _LOCK:
        data = _read_unlocked()
    built = default_template().to_dict(read_only=True)
    users = [_as_template(t).to_dict() for t in _sorted_users(data["templates"])]
    return {"active": data["active"], "templates": [built] + users}


def get_template(ident: str) -> LyTemplate:
    """One template by id. ``default`` is the built-in one."""
    if ident == "default":
        return default_template()
    with _LOCK:
        data = _read_unlocked()
    for item in data["templates"]:
        if item["id"] == ident:
            return _as_template(item)
    raise E.UsageError("There is no LilyPond template with that id.")


def resolve_template(name_or_id: str) -> LyTemplate:
    """Find a template by id, or by name ignoring case."""
    key = str(name_or_id or "").strip()
    if not key:
        raise E.UsageError("Say which LilyPond template to use.")
    if key == "default" or key.casefold() == default_template().name.casefold():
        return default_template()
    with _LOCK:
        data = _read_unlocked()
    for item in data["templates"]:
        if item["id"] == key:
            return _as_template(item)
    folded = key.casefold()
    hits = [item for item in data["templates"] if item["name"].casefold() == folded]
    if len(hits) == 1:
        return _as_template(hits[0])
    raise E.UsageError(f"There is no LilyPond template named '{key[:80]}'.")


def active_template() -> LyTemplate:
    """The preset used by ordinary export."""
    with _LOCK:
        data = _read_unlocked()
        ident = data["active"]
    return get_template(ident)


def create_template(*, name: str, text: str, options=None, uniquify: bool = False) -> dict:
    """Add a user template. Duplicate names are refused unless uniquify is set."""
    validate_template(text)
    opts = options_from(options or DEFAULT_OPTIONS)
    with _LOCK:
        data = _read_unlocked()
        if len(data["templates"]) >= MAX_USER_TEMPLATES:
            raise E.UsageError("There are already 50 saved LilyPond templates.")
        cleaned = unique_name(name, data["templates"]) if uniquify else _clean_name(name)
        if not uniquify and _name_taken(data["templates"], cleaned):
            raise E.UsageError("A template with that name already exists.")
        ident = secrets.token_hex(8)
        while ident == "default" or any(t["id"] == ident for t in data["templates"]):
            ident = secrets.token_hex(8)
        item = {"id": ident, "name": cleaned, "text": text, "options": opts}
        data["templates"].append(item)
        _write_unlocked(data)
    return _as_template(item).to_dict()


def update_template(ident: str, *, name: str | None = None, text: str | None = None, options=None) -> dict:
    """Save or rename a user template. The built-in default cannot be changed."""
    if ident == "default":
        raise E.UsageError("The built-in template cannot be changed. Save a copy instead.")
    with _LOCK:
        data = _read_unlocked()
        item = next((t for t in data["templates"] if t["id"] == ident), None)
        if item is None:
            raise E.UsageError("There is no LilyPond template with that id.")
        if name is not None:
            cleaned = _clean_name(name)
            if _name_taken(data["templates"], cleaned, skip_id=ident):
                raise E.UsageError("A template with that name already exists.")
            item["name"] = cleaned
        if text is not None:
            validate_template(text)
            item["text"] = text
        if options is not None:
            item["options"] = options_from(options)
        _write_unlocked(data)
        saved = dict(item)
    return _as_template(saved).to_dict()


def delete_template(ident: str) -> dict:
    """Remove a user template. If it was active, the built-in default becomes active."""
    if ident == "default":
        raise E.UsageError("The built-in template cannot be deleted.")
    with _LOCK:
        data = _read_unlocked()
        before = len(data["templates"])
        data["templates"] = [t for t in data["templates"] if t["id"] != ident]
        if len(data["templates"]) == before:
            raise E.UsageError("There is no LilyPond template with that id.")
        if data["active"] == ident:
            data["active"] = "default"
        _write_unlocked(data)
        active = data["active"]
    return {"removed": ident, "active": active}


def set_active(ident: str) -> dict:
    """Choose which saved template ordinary export uses."""
    if ident != "default":
        get_template(ident)
    with _LOCK:
        data = _read_unlocked()
        if ident != "default" and not any(t["id"] == ident for t in data["templates"]):
            raise E.UsageError("There is no LilyPond template with that id.")
        data["active"] = ident
        _write_unlocked(data)
    return {"active": ident}


def import_template(payload: dict) -> dict:
    """Add a template from an exported .lodovico-lytemplate.json file."""
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise E.UsageError("That file is not a Lodovico LilyPond template.")
    name = str(payload.get("name") or "").strip()
    text = payload.get("text")
    if not isinstance(text, str):
        raise E.UsageError("That file is not a Lodovico LilyPond template.")
    return create_template(name=name or "Template", text=text, options=payload.get("options"), uniquify=True)

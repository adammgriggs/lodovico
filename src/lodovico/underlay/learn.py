"""Remember underlay corrections on the active mutable recognition profile.

Two kinds of correction are stored:

* a spelling pair, ``printed`` OCR text and the reading the person typed;
* an alignment pair, how far the syllable sat from the note the person chose,
  used later as a horizontal offset and a left/right preference.

The files live in the profile folder (``underlay.json``), next to that
profile's other learned material. The read-only ``base-mensural`` profile is never
written. If the project is still on ``base-mensural``, the correction is kept on the
project itself, and learning waits until a mutable profile is selected.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..fsio import atomic_write_bytes
from ..symbols.profiles import BASE_ID, get_profile, profile_dir, resolve_profile_id

UNDERLAY_FILE = "underlay.json"
MAX_PAIRS = 400


def _empty() -> dict:
    return {
        "ocr": [],
        "align": {"offset": 0.0, "prefer_left": 0.0, "n": 0, "samples": []},
        "category": "",
    }


def _read(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return _empty()
    if not isinstance(obj, dict):
        return _empty()
    data = _empty()
    ocr = obj.get("ocr")
    if isinstance(ocr, list):
        data["ocr"] = [p for p in ocr if isinstance(p, dict)][:MAX_PAIRS]
    align = obj.get("align")
    if isinstance(align, dict):
        data["align"]["offset"] = float(align.get("offset") or 0.0)
        data["align"]["prefer_left"] = float(align.get("prefer_left") or 0.0)
        data["align"]["n"] = int(align.get("n") or 0)
        samples = align.get("samples")
        if isinstance(samples, list):
            data["align"]["samples"] = [s for s in samples if isinstance(s, dict)][:MAX_PAIRS]
    data["category"] = str(obj.get("category") or "")
    return data


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, json.dumps(data, indent=1, ensure_ascii=False).encode(),
                       "save the underlay corrections")


def profile_underlay_path(profile_id: str) -> Path:
    return profile_dir(profile_id) / UNDERLAY_FILE


def load_learning(project, source_id: str | None = None) -> dict:
    """Corrections for the profile this project (or source) is using.

    base-mensural has no learned file of its own: the shipped defaults are empty, and
    reading base-mensural never creates a writable copy.
    """
    pid = resolve_profile_id(project, source_id)
    rec = get_profile(pid)
    if rec.get("read_only") or pid == BASE_ID:
        return _empty()
    return _read(profile_underlay_path(pid))


def _mutable_path(project, source_id: str | None) -> Path | None:
    """The underlay file of a mutable profile, or None when base-mensural is active."""
    pid = resolve_profile_id(project, source_id)
    rec = get_profile(pid)
    if rec.get("read_only") or pid == BASE_ID:
        return None
    return profile_underlay_path(pid)


def record_ocr_correction(project, printed: str, corrected: str, *,
                          source_id: str | None = None, category: str = "") -> dict:
    """Store a printed/corrected spelling pair on the mutable profile.

    Returns ``{"saved": bool, "reason": str}``. Base is left untouched.
    """
    printed = str(printed or "").strip()
    corrected = str(corrected or "").strip()
    if not printed or not corrected or printed == corrected:
        return {"saved": False, "reason": "nothing to learn"}
    path = _mutable_path(project, source_id)
    if path is None:
        return {"saved": False, "reason": "base-mensural profile is read-only"}
    data = _read(path)
    # Replace an earlier correction of the same printed form.
    data["ocr"] = [p for p in data["ocr"] if str(p.get("printed") or "").casefold() != printed.casefold()]
    data["ocr"].append({"printed": printed, "corrected": corrected, "category": category or data.get("category") or ""})
    data["ocr"] = data["ocr"][-MAX_PAIRS:]
    if category:
        data["category"] = category
    _write(path, data)
    return {"saved": True, "reason": "", "profile_id": path.parent.name}


def record_align_correction(project, *, syllable_x: float, note_x: float,
                            source_id: str | None = None, category: str = "") -> dict:
    """Store how far a syllable sat from the note the person chose.

    The running average of ``note_x - syllable_x`` becomes the offset used on
    the next automatic alignment. A positive ``prefer_left`` means notes to
    the left of the syllable were chosen more often.
    """
    path = _mutable_path(project, source_id)
    if path is None:
        return {"saved": False, "reason": "base-mensural profile is read-only"}
    data = _read(path)
    delta = float(note_x) - float(syllable_x)
    samples = list(data["align"].get("samples") or [])
    samples.append({"delta": delta, "syllable_x": float(syllable_x), "note_x": float(note_x)})
    samples = samples[-MAX_PAIRS:]
    n = len(samples)
    offset = sum(float(s.get("delta") or 0.0) for s in samples) / n
    # prefer_left > 0 when the chosen note usually sits left of the syllable.
    prefer = sum(1.0 if float(s.get("delta") or 0.0) < 0 else -1.0 if float(s.get("delta") or 0.0) > 0 else 0.0
                 for s in samples) / n
    data["align"] = {"offset": offset, "prefer_left": prefer, "n": n, "samples": samples}
    if category:
        data["category"] = category
    _write(path, data)
    return {"saved": True, "reason": "", "offset": offset, "prefer_left": prefer,
            "profile_id": path.parent.name}


def alignment_bias(project, source_id: str | None = None) -> tuple[float, float]:
    """``(offset, prefer_left)`` learned for this profile, or zeros on base-mensural."""
    data = load_learning(project, source_id)
    align = data.get("align") or {}
    return float(align.get("offset") or 0.0), float(align.get("prefer_left") or 0.0)


def ocr_pairs(project, source_id: str | None = None) -> list[dict]:
    return list(load_learning(project, source_id).get("ocr") or [])

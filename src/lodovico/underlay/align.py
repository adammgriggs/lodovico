"""Attach each underlay syllable to a note on the staff above it.

In this repertory a syllable is sung to a note of minim length or longer:
maxima, longa, breve, semibreve or minim, including the coloured (blackened)
forms of those values. Shorter notes usually carry a melisma on the previous
syllable, so they are not chosen as the home of a new syllable.

The match is horizontal: among the eligible notes on that staff, the one
whose centre is nearest the syllable's centre wins. A learned offset from
earlier corrections can shift the syllable a little before the search, because
some printers set the text slightly left or right of the note heads.
"""
from __future__ import annotations

# Written values that may take a new syllable. Coloured forms are included
# by stripping the ``.colored`` suffix before the check.
MINIM_OR_LONGER = (
    "note.maxima",
    "note.longa",
    "note.brevis",
    "note.semibrevis",
    "note.minima",
)


def is_minim_or_longer(cls: str | None) -> bool:
    """True for a note value that can carry its own underlay syllable."""
    raw = str(cls or "")
    base = raw[:-8] if raw.endswith(".colored") else raw
    return base in MINIM_OR_LONGER


def _centre_x(box) -> float:
    if isinstance(box, dict):
        return float(box.get("x", 0)) + float(box.get("w", 0)) / 2.0
    return float(getattr(box, "x", 0)) + float(getattr(box, "w", 0)) / 2.0


def align_syllables(syllables: list[dict], notes: list[dict], *,
                    offset: float = 0.0, prefer_left: float = 0.0) -> list[dict]:
    """Give each syllable the nearest eligible note on the same staff.

    ``syllables`` need ``staff``, ``x``, ``w``. ``notes`` need ``id``, ``staff``,
    ``cls``, ``x``, ``w``. ``offset`` is added to the syllable centre (positive
    moves the search to the right). ``prefer_left`` is a small extra cost for
    notes to the right of the syllable, learned from earlier corrections.

    Syllables that find no eligible note keep ``note_id`` empty. Notes shorter
    than a minim are ignored even when they sit closer.
    """
    by_staff: dict[int, list[dict]] = {}
    for note in notes:
        if not is_minim_or_longer(note.get("cls")):
            continue
        try:
            staff = int(note.get("staff"))
        except (TypeError, ValueError):
            continue
        by_staff.setdefault(staff, []).append(note)

    out = []
    for syl in syllables:
        rec = dict(syl)
        rec["note_id"] = rec.get("note_id") or ""
        try:
            staff = int(syl.get("staff"))
        except (TypeError, ValueError):
            out.append(rec)
            continue
        candidates = by_staff.get(staff) or []
        if not candidates:
            out.append(rec)
            continue
        sx = _centre_x(syl) + float(offset or 0.0)
        best = None
        best_cost = None
        for note in candidates:
            nx = _centre_x(note)
            dist = abs(nx - sx)
            # A positive prefer_left makes a note to the right slightly dearer.
            if nx > sx:
                dist += max(0.0, float(prefer_left or 0.0))
            elif nx < sx:
                dist += max(0.0, -float(prefer_left or 0.0))
            if best_cost is None or dist < best_cost:
                best_cost = dist
                best = note
        if best is not None:
            rec["note_id"] = str(best.get("id") or "")
        out.append(rec)
    return out

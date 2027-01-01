"""From agnostic tokens to the symbols, pitches and durations Lodovico already uses.

The network only names shapes and staff positions. This step turns that sequence
into the same symbol records the box detector produces, then asks the existing
pitch reader and the late-16th-century rhythm engine what they mean. No musical
rule is reimplemented here.
"""
from __future__ import annotations

from ..model import pitch_position
from .agnostic import parse_token
from .strips import MID, SPACE

# Head-sized boxes, in strip pixels (10 px per staff space). The centre sits on
# the staff position, so the pitch reader measures the position the token named.
_BOX = {
    "note": (14, 12),
    "rest": (8, 18),
    "clef": (22, 32),
    "accid": (10, 20),
    "dot": (6, 6),
    "custos": (12, 16),
    "bar": (4, 42),
    "mensur": (16, 18),
    "other": (12, 16),
}


def _kind(cls: str) -> str:
    if cls.startswith("note."):
        return "note"
    if cls.startswith("rest."):
        return "rest"
    if cls.startswith("clef."):
        return "clef"
    if cls.startswith("accid."):
        return "accid"
    if cls.startswith("barLine") or cls == "repeat.sign":
        return "bar"
    if cls.startswith("mensur."):
        return "mensur"
    if cls in ("dot", "custos"):
        return cls
    return "other"


def strip_y(pos: int | None) -> float:
    """Row of a staff position in a straightened strip (0 = bottom line)."""
    p = 4 if pos is None else int(pos)
    return float(MID + (4 - p) * (SPACE / 2))


def box_for(cls: str, pos: int | None, x_center: float) -> list[float]:
    w, h = _BOX[_kind(cls)]
    y = strip_y(pos) - h / 2
    return [float(x_center - w / 2), float(y), float(w), float(h)]


def symbols_from_spans(spans: list[dict], strip_width: int, *, stride: int = 4) -> list[dict]:
    """CTC spans ``{token, t0, t1, score}`` -> symbol dicts in strip pixels.

    Each box is only a place to draw the sign. The staff position is the one
    named by the token. Spans that are not tokens are skipped. Nothing raises
    on a bad span: it is left out.
    """
    out: list[dict] = []
    width = max(1, int(strip_width))
    for sp in spans or []:
        if not isinstance(sp, dict):
            continue
        parsed = parse_token(str(sp.get("token", "")))
        if parsed is None:
            continue
        cls, pos = parsed
        try:
            t0, t1 = int(sp["t0"]), int(sp["t1"])
            score = float(sp.get("score", 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if t1 < t0 or t0 < 0:
            continue
        x = ((t0 + t1 + 1) / 2.0) * stride
        x = min(max(x, 1.0), float(width - 1))
        box = box_for(cls, pos, x)
        if box[0] + box[2] < 1 or box[0] > width:
            continue
        rec = {
            "cls": cls,
            "score": max(0.0, min(1.0, round(score, 3))),
            "box": [round(v, 2) for v in box],
            "pos": pos,
        }
        if rec["score"] < 0.35:
            rec["unsure"] = True
        out.append(rec)
    return out


def _straight_lines():
    """Five staff lines of a strip, top first, in strip rows."""
    ys = [strip_y(p) for p in (8, 6, 4, 2, 0)]

    def at(_x, ys=ys):
        return list(ys)
    return at


def interpret_staff(symbols: list[dict], *, profile: str = "late16", settings: dict | None = None) -> dict:
    """Pitches and durations for one staff already named as symbols.

    ``symbols`` use strip coordinates (10 px per space) and may carry ``pos``
    from the agnostic token. The pitch reader is given that position as its
    authority (it would otherwise measure the box). The result relabels that
    as ``how: "agnostic"`` so it is not mistaken for a correction by a person.
    A staff that cannot be read comes back with a flag, not an exception.
    """
    from .. import errors as E
    from ..pitch.read import read_staff_pitches
    from ..rhythm.engine import read_voice
    from ..rhythm.from_symbols import tokens_from_symbols

    flags: list[dict] = []
    clean: list[dict] = []
    for i, s in enumerate(symbols or []):
        if not isinstance(s, dict) or "cls" not in s or "box" not in s:
            continue
        item = {"cls": str(s["cls"]), "box": [float(v) for v in s["box"]], "id": s.get("id", f"t{i}")}
        if s.get("intent") in ("reading", "emendation"):
            item["intent"] = s["intent"]
        # A rest's staff position (and a dot's, a fermata's) is where the sign was
        # drawn. It is not a pitch, so it is not handed to the pitch reader. A
        # clef's position is its line, and a note's position is its pitch.
        raw = s.get("pos")
        if isinstance(raw, int) and not isinstance(raw, bool):
            honored = pitch_position(item["cls"], raw)
            if honored is not None:
                item["user_pos"] = honored
        clean.append(item)
    try:
        pitches = read_staff_pitches(clean, _straight_lines(), float(SPACE), None)
    except (E.LodovicoError, ValueError, TypeError, IndexError, FloatingPointError) as e:
        return {"symbols": clean, "pitches": None, "rhythm": None,
                "flags": [{"code": "READ_FAILED", "message": f"This staff could not be read ({e})."[:300]}]}
    for it in pitches.get("items") or []:
        if it.get("how") == "user":
            it["how"] = "agnostic"
    try:
        toks, src, mens = tokens_from_symbols(clean)
        rhythm = read_voice(toks, mens, profile=profile, settings=settings, open_end=True).to_dict()
    except (E.LodovicoError, ValueError, TypeError, IndexError) as e:
        flags.append({"code": "RHYTHM_FAILED", "message": f"The durations could not be read ({e})."[:300]})
        rhythm = None
        src = []
    else:
        flags.extend(pitches.get("flags") or [])
    return {"symbols": clean, "pitches": pitches, "rhythm": rhythm, "token_index": src, "flags": flags}

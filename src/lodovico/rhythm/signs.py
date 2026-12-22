"""Mensuration signs and the proportion figures printed with them.

A class name such as ``mensur.C.slash`` is cut C. ``mensur.C.slash.3`` is cut C
with a figure 3. ``proport.3`` is the figure on its own. The same names are what
the palette stores, what the rhythm engine reads, and what MEI and the MuseScore
file are built from.

The MuseScore tags are the ones MuseScore 3.6 reads from a score file: subtype 1
draws the C glyph and subtype 2 draws cut C. Any other sign is written as the
time signature's displayed text, using the public SMuFL code point for that
mensural sign so a SMuFL music font can draw it.
"""
from __future__ import annotations

# sign code -> (tempus numerator, denominator) for one bar in the MuseScore file.
# A breve is the bar under C and cut C (2/1). O is ternary (3/1).
TIME: dict[str, tuple[int, int]] = {
    "C": (2, 1), "C|": (2, 1), "Cr": (2, 1), "Cr|": (2, 1),
    "O": (3, 1), "O|": (3, 1),
    "C.": (6, 2), "O.": (9, 2),
}

# SMuFL mensural prolation code points (the public character names, not a copied font).
_GLYPH = {
    "O.": "\uE910", "O": "\uE911", "O|": "\uE912",
    "C.": "\uE914", "C": "\uE915", "Cr": "\uE916",
    "C|": "\uE918", "Cr|": "\uE917",
}

# class -> (sign code, proportion text or None)
_MENSUR: dict[str, tuple[str, str | None]] = {
    "mensur.C": ("C", None),
    "mensur.C.slash": ("C|", None),
    "mensur.C.dot": ("C.", None),
    "mensur.C.reversed": ("Cr", None),
    "mensur.C.reversed.slash": ("Cr|", None),
    "mensur.O": ("O", None),
    "mensur.O.slash": ("O|", None),
    "mensur.O.dot": ("O.", None),
    "mensur.C.3": ("C", "3"),
    "mensur.C.slash.3": ("C|", "3"),
    "mensur.C.2": ("C", "2"),
    "mensur.C.slash.2": ("C|", "2"),
    "mensur.C.3_2": ("C", "3/2"),
    "mensur.C.slash.3_2": ("C|", "3/2"),
    "mensur.O.3": ("O", "3"),
    "mensur.O.slash.3": ("O|", "3"),
}

# class -> (numerator, denominator, the text as printed)
_PROPORT: dict[str, tuple[int, int, str]] = {
    "proport.3": (3, 1, "3"),
    "proport.3_2": (3, 2, "3/2"),
    "proport.2": (2, 1, "2"),
    "proport.number": (3, 1, "3"),
}

# Palette order: the common signs, then the figures, then a sign with a figure.
PALETTE: tuple[str, ...] = (
    "mensur.C", "mensur.C.slash", "mensur.O", "mensur.O.slash",
    "mensur.C.dot", "mensur.O.dot", "mensur.C.reversed", "mensur.C.reversed.slash",
    "proport.3", "proport.3_2", "proport.2",
    "mensur.C.3", "mensur.C.slash.3", "mensur.C.3_2", "mensur.C.slash.3_2",
    "mensur.O.3", "mensur.C.2", "mensur.C.slash.2",
)


def parse_class(cls: str) -> dict | None:
    """A symbol class -> ``{"kind": "mensur", "sign", "proport"?}`` or a proport dict.

    Returns None when the class is not a mensuration sign or a proportion figure.
    """
    if not isinstance(cls, str):
        return None
    if cls in _MENSUR:
        sign, prop = _MENSUR[cls]
        out = {"kind": "mensur", "sign": sign}
        if prop:
            out["proport"] = prop
        return out
    if cls in _PROPORT:
        num, base, written = _PROPORT[cls]
        return {"kind": "proport", "num": num, "numbase": base, "written": written}
    return None


def is_time_sign(cls: str) -> bool:
    return parse_class(cls) is not None


def mei_mensur(sign: str, proport: str | None = None) -> dict[str, str]:
    """Attributes for an MEI ``<mensur>`` element."""
    sign = str(sign or "C")
    attrs: dict[str, str] = {}
    if sign in ("C", "C|", "C.", "Cr", "Cr|"):
        attrs["sign"] = "C"
    elif sign in ("O", "O|", "O."):
        attrs["sign"] = "O"
    else:
        attrs["sign"] = "C"
    if sign in ("C|", "O|", "Cr|"):
        attrs["slash"] = "1"
    if sign in ("C.", "O."):
        attrs["dot"] = "true"
    if sign in ("Cr", "Cr|"):
        attrs["orient"] = "reversed"
    if proport:
        num, _, base = str(proport).partition("/")
        if num.isdigit():
            attrs["num"] = num
        if base.isdigit() and base != "1":
            attrs["numbase"] = base
    return attrs


def mei_proport(num: int, numbase: int) -> dict[str, str]:
    attrs = {"num": str(int(num))}
    if int(numbase) != 1:
        attrs["numbase"] = str(int(numbase))
    return attrs


def mscz_time(sign: str | None, proport: str | None = None) -> tuple[int, int, str]:
    """``(numerator, denominator, extra XML inside <TimeSig>)``.

    C and cut C use MuseScore's own glyphs (subtype 1 and 2) when no figure is
    printed with them. Everything else is the displayed text of the time signature,
    and the fraction is still the bar length.
    """
    sign = sign if sign in TIME else "C"
    n, d = TIME[sign]
    if proport:
        glyph = _GLYPH.get(sign, "")
        text = f"{glyph}{proport}"
        extra = f"<textN>{text}</textN>"
        return n, d, extra
    if sign == "C":
        return n, d, "<subtype>1</subtype>"
    if sign == "C|":
        return n, d, "<subtype>2</subtype>"
    glyph = _GLYPH.get(sign)
    if glyph:
        return n, d, f"<textN>{glyph}</textN>"
    return n, d, ""


def near_sign(prev: list | tuple, box: list | tuple, *, factor: float = 1.6) -> bool:
    """True when ``box`` sits just to the right of ``prev`` (a figure beside its sign)."""
    try:
        px, py, pw, ph = (float(v) for v in prev)
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        return False
    if pw <= 0 or w <= 0 or ph <= 0 or h <= 0:
        return False
    gap = x - (px + pw)
    if gap > factor * max(pw, w) or x + w < px - 0.25 * pw:
        return False
    # the two boxes share some of their height
    return min(py + ph, y + h) - max(py, y) > 0.2 * min(ph, h)

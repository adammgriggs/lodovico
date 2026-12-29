"""Turn the recognised symbols of one staff into rhythm tokens.

Each stored class, such as note.minima or rest.semifusa, becomes the short
name the duration reader already understands. A semifusa rest is read as a
semifusa, the same length as a semifusa note. Symbols that have no duration
of their own, such as a clef or a custos, are skipped here.
"""
from __future__ import annotations

NOTE = {"maxima": "Mx", "longa": "L", "brevis": "B", "semibrevis": "S", "minima": "M", "semiminima": "Sm",
        "fusa": "F", "semifusa": "Sf"}
REST = {"rest.maxima": ("Mx", None), "rest.longa.perfecta": ("L", 3), "rest.longa.imperfecta": ("L", 2),
        "rest.brevis": ("B", None), "rest.semibrevis": ("S", None), "rest.minima": ("M", None),
        "rest.semiminima": ("Sm", None), "rest.fusa": ("F", None), "rest.semifusa": ("Sf", None)}
from .signs import near_sign, parse_class
# no duration of their own (pitch, layout or editorial matters)
SILENT = {"clef.C", "clef.F", "clef.G", "accid.flat", "accid.sharp", "accid.natural",
          "accid.dblsharp", "accid.dblflat", "custos", "barLine",
          "barLine.double", "repeat.sign", "fermata", "signum.congruentiae", "stem", "ledger"}


def tokens_from_symbols(symbols: list[dict], *, black_minim: str = "coloured"
                        ) -> tuple[list[dict], list[int | None], dict | None]:
    """symbols: [{"cls", "box": [x, y, w, h], ...}] on one staff. Returns (tokens, symbol index per
    token, the opening mensuration or None). Symbols are taken in order of their centre x.

    black_minim: how a black (filled) minim head without a flag is read. In white notation it
    looks exactly like a coloured minim; "semiminima" reads it as the semiminim (late-16th-century
    usage, Apel p. 87), except straight after a black semibreve (minor colour, which the engine
    reads as a pair); "coloured" keeps it as a coloured minim (coloration)."""
    if black_minim not in ("coloured", "semiminima"):
        raise ValueError("black_minim must be 'coloured' or 'semiminima'")
    # Left edge, then centre. A stemmed note's box is wide, so its centre can
    # sit to the right of the dot that follows the head. The dot still belongs
    # to that note: the note starts further left.
    order = sorted(range(len(symbols)), key=lambda k: (
        float(symbols[k]["box"][0]),
        float(symbols[k]["box"][0]) + float(symbols[k]["box"][2]) / 2))
    toks: list[dict] = []
    src: list[int | None] = []
    mens = None
    _last_box = None
    for k in order:
        c = str(symbols[k].get("cls", ""))
        if c in SILENT:
            continue
        if c.startswith("note."):
            parts = c.split(".")
            sp = NOTE.get(parts[1]) if len(parts) > 1 else None
            if sp is None:
                toks.append({"t": "?" + c})
            else:
                tk = {"t": sp}
                if parts[-1] == "colored":
                    tk["colored"] = True
                    prev = next((t for t in reversed(toks) if t["t"] != "dot"), None)
                    minor = prev is not None and prev.get("t") == "S" and prev.get("colored") is True
                    if sp == "M" and black_minim == "semiminima" and not minor:
                        tk = {"t": "Sm", "black_minim": True}
                toks.append(tk)
        elif c in REST:
            d, spaces = REST[c]
            tk = {"t": "rest", "dur": d}
            if spaces:
                tk["spaces"] = spaces
            toks.append(tk)
        elif c == "dot":
            toks.append({"t": "dot"})
        elif (parsed := parse_class(c)) is not None:
            box = symbols[k].get("box") or (0, 0, 0, 0)
            if parsed["kind"] == "proport":
                written = parsed["written"]
                if mens is not None and not toks and near_sign(_last_box or (0, 0, 0, 0), box):
                    mens["proport"] = written
                    _last_box = box
                    continue
                if toks and toks[-1].get("t") == "mensur" and _last_box is not None and near_sign(_last_box, box):
                    toks[-1]["proport"] = written
                    _last_box = box
                    continue
                toks.append({"t": "proport", "num": parsed["num"], "numbase": parsed["numbase"], "written": written})
            else:
                sign = {"sign": parsed["sign"]}
                if parsed.get("proport"):
                    sign["proport"] = parsed["proport"]
                if mens is None and not any(t["t"] in NOTE.values() or t["t"] == "rest" for t in toks):
                    mens = sign
                    _last_box = box
                    continue
                toks.append({"t": "mensur", **sign})
            _last_box = box
        else:
            toks.append({"t": "?" + c})          # ligatures, figures, 'other': flagged for review
        src.append(k)
    # Consecutive notes that share a ligature group name become one ligature
    # token. Each note keeps its own written value, because a hand-made group
    # has no tails to read.
    grouped: list[dict] = []
    grouped_src: list[int | None] = []
    i = 0
    while i < len(toks):
        k = src[i]
        lig = None
        if isinstance(k, int) and 0 <= k < len(symbols):
            lig = symbols[k].get("ligature") or None
        if lig and toks[i].get("t") in NOTE.values():
            notes = []
            members: list[int] = []
            j = i
            while j < len(toks):
                kj = src[j]
                if not isinstance(kj, int) or kj < 0 or kj >= len(symbols):
                    break
                if (symbols[kj].get("ligature") or None) != lig:
                    break
                if toks[j].get("t") not in NOTE.values():
                    break
                step = symbols[kj].get("user_pos")
                if step is None:
                    step = symbols[kj].get("pos")
                if step is None:
                    step = 0
                notes.append({"step": step, "sp": toks[j]["t"]})
                members.append(kj)
                j += 1
            if len(notes) >= 2:
                grouped.append({"t": "lig", "notes": notes, "symbols": members, "ligature": lig})
                grouped_src.append(members[0])
                i = j
                continue
        grouped.append(toks[i])
        grouped_src.append(src[i])
        i += 1
    return grouped, grouped_src, mens

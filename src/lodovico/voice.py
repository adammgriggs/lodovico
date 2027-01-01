"""Assemble one voice from the recognised symbols of its staves, and write it as MEI.

The voice joins the rhythm reading (lodovico.rhythm, period profile late16) and the pitch
reading (lodovico.pitch) of each staff, in order. The MEI is mensural (white notation):
written values (`dur="minima"`), the signs, clefs, dots, custodes and source accidentals as
printed (`accid`), and the sounding accidental (`accid.ges`). Staves that are not given are
marked with a <gap/>, and the review flags of both readings are kept as <annot>s in the
header so that a reader of the file sees what is unsure.
"""
from __future__ import annotations

from fractions import Fraction as Fr

from lxml import etree

from . import __version__
from . import errors as E
from .mei import MEI_NS, MEI_VERSION, XML_NS, schema_errors
from .pitch import read_staff_pitches
from .rhythm import read_voice
from .rhythm.from_symbols import tokens_from_symbols
from .rhythm.signs import mei_mensur, mei_proport, near_sign, parse_class

DUR = {"Mx": "maxima", "L": "longa", "B": "brevis", "S": "semibrevis", "M": "minima", "Sm": "semiminima",
       "F": "fusa", "Sf": "semifusa"}
CLEFS = {"C": "C", "F": "F", "G": "G"}

# Diplomatic export keeps printed details that the ordinary reading throws away.
# Rest heights use the same allowed lines as the editor (web/src/snap.ts validRestPositions).
_KEEP_SIGNS = {"repeat.sign", "fermata", "signum.congruentiae", "ligature.recta", "ligature.obliqua", "other"}
_IGNORE_SIGNS = {"stem", "ledger"}
_REST_LINES = {
    "rest.semibrevis": (2, 4, 6, 8),
    "rest.brevis": (0, 2, 4, 6),
    "rest.minima": (0, 2, 4, 6, 8),
    "rest.semiminima": (0, 2, 4, 6, 8),
    "rest.fusa": (0, 2, 4, 6, 8),
    "rest.semifusa": (0, 2, 4, 6, 8),
    "rest.longa": (2, 4, 6),
    "rest.longa.perfecta": (2, 4, 6),
    "rest.longa.imperfecta": (2, 4, 6),
    "rest.maxima": (2, 4),
}


def _round_tie_up(x: float) -> int:
    """Nearest integer; a halfway tie chooses the higher staff position."""
    import math
    return int(math.floor(float(x) + 0.5))


def _nearest_kind(x: float, odd: bool) -> int:
    """Nearest even or odd integer; a tie chooses the higher position."""
    n = _round_tie_up(x)
    if (n % 2 == 1) == odd:
        return n
    down, up = n - 1, n + 1
    if abs(x - down) < abs(x - up):
        return down
    if abs(x - up) < abs(x - down):
        return up
    return up


def _rest_base(cls: str) -> str:
    c = cls or ""
    return c[:-8] if c.endswith(".colored") else c


# LilyPond counts Rest.staff-position from the middle line: 0 is the middle
# line, 2 is the next line up, -2 the next line down. Lodovico stores the line
# a rest is drawn from, counting 0 as the bottom line, so the middle line is 4
# and the plain conversion is "stored line minus 4".
#
# That plain conversion is right for every rest except the semibreve rest.
# LilyPond draws a semibreve rest hanging from the line two staff positions
# ABOVE the number it is given. With no override at all it hangs from the
# fourth line from the top (staff position 2), and setting staff-position to 0
# hangs it from that same line. So a semibreve rest must be written two lower
# than the plain conversion, or it lands two positions too high. This was
# measured with LilyPond 2.26 on a MensuralStaff: the other rests (maxima,
# longa, breve, minim and shorter) sit exactly on the line named by the plain
# conversion.
_LY_REST_OFFSET = {
    "rest.semibrevis": -2,
}


def ly_rest_offset(cls: str) -> int:
    """How far LilyPond's rest staff-position differs from Lodovico's stored line minus 4."""
    return _LY_REST_OFFSET.get(_rest_base(cls), 0)


def lilypond_rest_staff_position(cls: str, line: int) -> int:
    """The Rest.staff-position to write so this rest is drawn from Lodovico's stored line."""
    return int(line) - 4 + ly_rest_offset(cls)


def rest_line_from_lilypond(cls: str, staff_position: int) -> int:
    """The reverse: Lodovico's stored line, minus 4, for a Rest.staff-position read from a file."""
    return int(staff_position) - ly_rest_offset(cls)


def valid_rest_positions(cls: str) -> tuple[int, ...]:
    """Allowed rest lines, 0 = bottom line. Copied from web/src/snap.ts validRestPositions."""
    return _REST_LINES.get(_rest_base(cls), ())


def _snap_rest_line(cls: str, pos: int) -> int:
    """Nearest allowed line; a tie chooses the upper line, as the editor does."""
    valid = valid_rest_positions(cls)
    if not valid:
        return pos
    best = valid[0]
    for p in valid:
        if abs(p - pos) <= abs(best - pos):
            best = p
    return best


def _staff_pos_from_y(y: float, line_ys: list[float]) -> float:
    """Continuous staff position from the bottom line (0) to the top line (8)."""
    top, bottom = float(line_ys[0]), float(line_ys[4])
    span = (bottom - top) / 8.0
    if span == 0:
        return 4.0
    return (bottom - float(y)) / span


def measured_rest_staff_position(cls: str, box, line_ys_at) -> int | None:
    """LilyPond rest staff-position from the printed box (0 = middle line)."""
    try:
        x, y, w, h = (float(v) for v in box)
        ys = list(line_ys_at(x + w / 2.0))
    except (TypeError, ValueError):
        return None
    if len(ys) < 5:
        return None
    base = _rest_base(cls)
    top = _staff_pos_from_y(y, ys)
    bot = _staff_pos_from_y(y + h, ys)
    mid = _staff_pos_from_y(y + h / 2.0, ys)
    if base == "rest.semibrevis":
        anchor = _round_tie_up(top)
    elif base in ("rest.minima", "rest.semiminima", "rest.fusa", "rest.semifusa"):
        anchor = _round_tie_up(bot)
    elif base.startswith("rest.longa"):
        anchor = _nearest_kind(mid, odd=False)
    elif base == "rest.brevis":
        anchor = _nearest_kind(mid, odd=True) - 1
    elif base == "rest.maxima":
        anchor = _nearest_kind(mid - 1.0, odd=False)
    else:
        anchor = _round_tie_up(mid)
    return lilypond_rest_staff_position(cls, _snap_rest_line(cls, anchor))


def printed_stem_up(box, head_y, corrected=None) -> bool | None:
    """Which way the printed stem goes. Same rule as web/src/glyphs/draw.tsx printedStemUp."""
    if isinstance(corrected, bool):
        return corrected
    if head_y is None or not box:
        return None
    try:
        y, h = float(box[1]), float(box[3])
        head = float(head_y)
    except (TypeError, ValueError, IndexError):
        return None
    if not (h > 0):
        return None
    above, below = head - y, y + h - head
    if above > below + 2:
        return True
    if below > above + 2:
        return False
    return None


def _letter_signature(signature: dict | None) -> dict[str, str]:
    from .meaning.score import _signature_map
    return _signature_map(signature)


def _opening_signature_from_items(items: list[dict], carried: dict | None) -> dict[str, str]:
    """Signature in force at the start of this staff, from the pitch items before the first note or rest."""
    letters = _letter_signature(carried)
    started_with_clef = False
    seen_clef = False
    for it in items:
        cls = str(it.get("cls") or "")
        if cls.startswith("note.") or cls.startswith("rest."):
            break
        if cls.startswith("clef."):
            if not seen_clef:
                started_with_clef = True
                seen_clef = True
                letters = {}
            continue
        if it.get("role") == "signature" and it.get("accid") in ("f", "s"):
            pitch = str(it.get("pitch") or "")
            letter = pitch[:1].lower()
            if letter in "cdefgab":
                letters[letter] = it["accid"]
    if not started_with_clef:
        # No clef on this staff: keep the carried signature and apply any signature items.
        letters = _letter_signature(carried)
        for it in items:
            cls = str(it.get("cls") or "")
            if cls.startswith("note.") or cls.startswith("rest."):
                break
            if it.get("role") == "signature" and it.get("accid") in ("f", "s"):
                pitch = str(it.get("pitch") or "")
                letter = pitch[:1].lower()
                if letter in "cdefgab":
                    letters[letter] = it["accid"]
    return letters


def _m(t):
    return f"{{{MEI_NS}}}{t}"


def assemble(staves: list[dict], *, gray=None, profile="late16", rhythm_settings=None, pitch_settings=None,
             diplomatic: bool = False) -> dict:
    """staves: [{"n": staff number, "symbols": [...], "line_ys_at": f(x) -> 5 ys, "space": S}] in
    reading order. Returns {"staves": [{"n", "events": [...]}], "flags": [...], "mensuration"}.

    diplomatic=True keeps printed details a LilyPond export needs: staff positions, rest
    heights, stem directions, linked accidentals, key changes and a few other signs.
    The ordinary reading, and the saved project, stay as they were.
    """
    if not isinstance(staves, list) or not staves:
        raise E.UsageError("A voice needs at least one staff.")
    out, flags = [], []
    mens = None
    clef = sig = active = suspended = None
    prev_sig_letters: dict[str, str] | None = None
    for si, st in enumerate(staves):
        gray_here = st.get("gray", gray) if diplomatic else gray
        carried_sig = sig
        syms = st["symbols"]
        toks, src, m = tokens_from_symbols(syms, black_minim="semiminima" if profile == "late16" else "coloured")
        nbm = sum(1 for t in toks if t.get("black_minim"))
        if nbm:
            flags.append({"staff": st["n"], "what": "rhythm", "code": "BLACK_MINIM_SEMIMINIM",
                          "message": f"{nbm} black minim head(s) without a flag read as semiminims (late16), "
                                     "not as coloured minims."})
        mens = mens or m
        last = si == len(staves) - 1
        r = read_voice(toks, m or mens, profile=profile, settings=rhythm_settings, open_end=True)
        p = read_staff_pitches(syms, st["line_ys_at"], st["space"], gray_here, pitch_settings, clef=clef, signature=sig,
                               active=active, suspended=suspended)
        if clef is None and any(f["code"] == "NO_CLEF" for f in p["flags"]):
            # no clef carried over and notes before any clef (a missed first clef): take the
            # first clef read on this staff or on a later one, and say so
            borrowed, frm = _first_clef(staves, si, gray_here, pitch_settings)
            if borrowed is not None:
                p = read_staff_pitches(syms, st["line_ys_at"], st["space"], gray_here, pitch_settings, clef=borrowed,
                                       signature=sig, active=active, suspended=suspended)
                p["flags"].append({"code": "CLEF_BORROWED", "symbol": None,
                                   "message": f"No clef was read before the first notes; the {borrowed['shape']} "
                                              f"clef on line {borrowed['line']} of staff {frm} was used. Check it."})
        clef, sig = p["clef"], p["signature"]
        active, suspended = p.get("active"), p.get("suspended")
        pitch_by_sym = {it["symbol"]: it for it in p["items"]}
        pitch_by_id = {str(it.get("id")): it for it in p["items"] if it.get("id") is not None}
        ent_by_sym = {}
        lig_of_sym: dict[int, int] = {}
        lig_n = 0
        lig_seen: dict[str, int] = {}
        for ti, tk in enumerate(toks):
            if tk.get("t") != "lig":
                continue
            name = str(tk.get("ligature") or f"lig-{ti}")
            if name not in lig_seen:
                lig_n += 1
                lig_seen[name] = lig_n
            for sk in tk.get("symbols") or []:
                if isinstance(sk, int):
                    lig_of_sym[sk] = lig_seen[name]
        for e in r.entries:
            if e["index"] >= len(toks):
                continue
            tk = toks[e["index"]]
            if tk.get("t") == "lig":
                members = tk.get("symbols") or []
                sub = e.get("sub")
                if isinstance(sub, int) and 0 <= sub < len(members):
                    ent_by_sym.setdefault(members[sub], e)
                continue
            if e["index"] < len(src) and src[e["index"]] is not None:
                ent_by_sym.setdefault(src[e["index"]], e)
        order = sorted(range(len(syms)), key=lambda k: (
            float(syms[k]["box"][0]), float(syms[k]["box"][0]) + float(syms[k]["box"][2]) / 2))
        events = []
        first_mens_done = False
        opening_letters = _opening_signature_from_items(p["items"], carried_sig) if diplomatic else None
        if diplomatic and prev_sig_letters is not None and opening_letters != prev_sig_letters:
            events.append({"kind": "keySig", "signature": dict(opening_letters)})
        for k in order:
            c = str(syms[k].get("cls", ""))
            pi, en = pitch_by_sym.get(k, {}), ent_by_sym.get(k)
            ev = {"symbol": k, "cls": c, "id": syms[k].get("id")}
            if diplomatic and "pos" in pi:
                ev["pos"] = pi["pos"]
            if c.startswith("clef.") and pi.get("clef"):
                ev.update(kind="clef", shape=pi["clef"]["shape"], line=pi["clef"]["line"])
            elif (parsed := parse_class(c)) is not None:
                box = syms[k].get("box") or (0, 0, 0, 0)
                if parsed["kind"] == "proport" and events and events[-1].get("kind") == "mensur":
                    prev_i = events[-1].get("symbol")
                    prev_box = syms[prev_i]["box"] if isinstance(prev_i, int) and prev_i < len(syms) else None
                    if prev_box is not None and near_sign(prev_box, box):
                        events[-1]["proport"] = parsed["written"]
                        continue
                if parsed["kind"] == "mensur":
                    ev.update(kind="mensur", sign=parsed["sign"])
                    if parsed.get("proport"):
                        ev["proport"] = parsed["proport"]
                    first_mens_done = True
                else:
                    ev.update(kind="proport", num=parsed["num"], numbase=parsed["numbase"], written=parsed["written"])
            elif c.startswith("note.") and en is not None:
                ev.update(kind="note", dur=DUR.get(e_sp(en)), colored=bool(en.get("colored")),
                          minims=en["minims"], start=en["start"])
                if k in lig_of_sym:
                    ev["ligature"] = lig_of_sym[k]
                if "pname" in pi:
                    ev.update(pname=pi["pname"], oct=pi["oct"], accid=pi.get("accid"), accid_ges=pi.get("accid_ges"),
                              heeded=pi.get("heeded"), pitch_unsure=bool(pi.get("unsure")))
                if diplomatic:
                    if pi.get("editorial"):
                        ev["editorial"] = True
                    if pi.get("accid_from"):
                        ev["accid_from"] = pi["accid_from"]
                    acc_id = pi.get("accid_id")
                    acc_it = pitch_by_id.get(str(acc_id)) if acc_id else None
                    note_id = pi.get("id") or syms[k].get("id")
                    if acc_it is not None and acc_it.get("for") == note_id:
                        ev["accidental_printed"] = acc_it.get("accid")
                        ev["accidental_pos"] = acc_it.get("pos")
                        ev["accidental_editorial"] = bool(acc_it.get("editorial"))
                    stem = printed_stem_up(syms[k].get("box"), pi.get("y"),
                                           corr if isinstance(corr := syms[k].get("stem_up"), bool) else None)
                    if stem is not None:
                        ev["stem_up"] = stem
                    if lyrics := (syms[k].get("lyrics") or pi.get("lyrics")):
                        ev["lyrics"] = lyrics
                    if fb := (syms[k].get("figured_bass") or pi.get("figured_bass")):
                        ev["figured_bass"] = fb
            elif c.startswith("rest.") and en is not None:
                ev.update(kind="rest", dur=DUR.get(e_sp(en)), minims=en["minims"], start=en["start"])
                if diplomatic:
                    if syms[k].get("pos") is not None:
                        ev["rest_staff_position"] = lilypond_rest_staff_position(c, int(syms[k]["pos"]))
                    else:
                        pos = measured_rest_staff_position(c, syms[k].get("box"), st["line_ys_at"])
                        if pos is not None:
                            ev["rest_staff_position"] = pos
            elif c == "dot":
                ev.update(kind="dot")
            elif c == "custos" and pi.get("custos"):
                ev.update(kind="custos", pname=pi["custos"][0], oct=int(pi["custos"][1:]))
            elif c in ("barLine", "barLine.double", "repeat.sign"):
                form = "rptboth" if c == "repeat.sign" else ("dbl" if c.endswith("double") else None)
                ev.update(kind="barLine", form=form)
            elif c.startswith("accid."):
                continue                                # carried by the note (or the signature)
            elif diplomatic and c in _KEEP_SIGNS:
                ev.update(kind=c)
            elif diplomatic and c in _IGNORE_SIGNS:
                continue
            else:
                continue
            events.append(ev)
        # Mark the first and last note of each hand-made ligature so the
        # exporters can draw the bracket.
        lig_members: dict[int, list[int]] = {}
        for i, ev in enumerate(events):
            n = ev.get("ligature")
            if ev.get("kind") == "note" and isinstance(n, int):
                lig_members.setdefault(n, []).append(i)
        for members in lig_members.values():
            if len(members) >= 2:
                events[members[0]]["ligOn"] = True
                events[members[-1]]["ligOff"] = True
        del first_mens_done, last
        for f in r.flags:
            if f.severity != "note":
                flags.append({"staff": st["n"], "what": "rhythm", "code": f.code, "message": f.message})
        for f in p["flags"]:
            flags.append({"staff": st["n"], "what": "pitch", "code": f["code"], "message": f["message"]})
        staff_out = {"n": st["n"], "events": events, "signature": {str(a): b for a, b in (sig or {}).items()}}
        if diplomatic:
            staff_out["signature"] = dict(opening_letters or {})
            staff_out["opening_clef"] = dict(p["clef"]) if p.get("clef") else None
            if st.get("detected") is not None:
                staff_out["detected"] = st["detected"]
            prev_sig_letters = dict(opening_letters or {})
        out.append(staff_out)
    return {"staves": out, "flags": flags, "mensuration": mens, "profile": profile}


def _first_clef(staves, si, gray, pitch_settings):
    """The first clef read on staff si or a later staff: (clef dict, staff number) or (None, None)."""
    for st in staves[si:]:
        if not any(str(q.get("cls", "")).startswith("clef.") for q in st["symbols"]):
            continue
        p = read_staff_pitches(st["symbols"], st["line_ys_at"], st["space"], st.get("gray", gray), pitch_settings)
        for it in p["items"]:
            if it.get("clef"):
                return dict(it["clef"]), st["n"]
    return None, None


def e_sp(en):
    return en.get("species")


def to_mei(voice: dict, *, title: str = "Untitled", label: str = "Voice", source: str = "") -> bytes:
    root = etree.Element(_m("mei"), nsmap={None: MEI_NS})
    root.set("meiversion", MEI_VERSION)
    head = etree.SubElement(root, _m("meiHead"))
    fd = etree.SubElement(head, _m("fileDesc"))
    ts = etree.SubElement(fd, _m("titleStmt"))
    etree.SubElement(ts, _m("title")).text = title
    ps = etree.SubElement(fd, _m("pubStmt"))
    etree.SubElement(ps, _m("unpub")).text = "Transcribed with Lodovico " + __version__ + (f" from {source}" if source else "")
    ed = etree.SubElement(head, _m("encodingDesc"))
    ad = etree.SubElement(ed, _m("appInfo"))
    app = etree.SubElement(ad, _m("application"), version=__version__)
    etree.SubElement(app, _m("name")).text = "Lodovico"
    notes = etree.SubElement(ed, _m("editorialDecl"))
    pd = etree.SubElement(ed, _m("projectDesc"))
    etree.SubElement(pd, _m("p")).text = (
        f"Durations: profile {voice.get('profile')}. Written values and source accidentals as printed; "
        "accid.ges gives the sounding accidental (signature and heeded source accidentals; no musica ficta).")
    music = etree.SubElement(root, _m("music"))
    body = etree.SubElement(music, _m("body"))
    mdiv = etree.SubElement(body, _m("mdiv"))
    score = etree.SubElement(mdiv, _m("score"))
    sd = etree.SubElement(score, _m("scoreDef"))
    sg = etree.SubElement(sd, _m("staffGrp"))
    first_clef = next((e for s in voice["staves"] for e in s["events"] if e["kind"] == "clef"), None)
    sdef = etree.SubElement(sg, _m("staffDef"), n="1", lines="5", **{"notationtype": "mensural.white"})
    if first_clef:
        sdef.set("clef.shape", first_clef["shape"])
        sdef.set("clef.line", str(first_clef["line"]))
    etree.SubElement(sdef, _m("label")).text = label
    section = etree.SubElement(score, _m("section"))
    staff = etree.SubElement(section, _m("staff"), n="1")
    layer = etree.SubElement(staff, _m("layer"), n="1")
    prev_n = None
    gaps: list[str] = []
    nid = 0
    first_clef_used = False
    for s in voice["staves"]:
        if prev_n is not None:
            sb = etree.SubElement(layer, _m("sb"), n=str(s["n"]))
            if s["n"] != prev_n + 1:
                missing = s["n"] - prev_n - 1
                sb.set("type", "after-gap")
                layer.insert(layer.index(sb), etree.Comment(f" {missing} staves not transcribed "))
                gaps.append(f"Staves {prev_n + 1}-{s['n'] - 1} are not transcribed (marked sb type='after-gap').")
        prev_n = s["n"]
        last_note = None
        lig_el = lig_n = None
        for ev in s["events"]:
            nid += 1
            xid = f"v1-s{s['n']}-e{nid}"
            k = ev["kind"]
            lig = ev.get("ligature") if k == "note" else None
            if k == "note" and lig is None or k not in ("note", "dot"):
                lig_el = lig_n = None            # a ligature holds only its notes (and their dots)
            if lig is not None and lig != lig_n:
                lig_el, lig_n = etree.SubElement(layer, _m("ligature")), lig
                lig_el.set(f"{{{XML_NS}}}id", f"{xid}-lig")
            parent = lig_el if lig_el is not None else layer
            if k == "clef":
                if not first_clef_used and first_clef is ev:
                    first_clef_used = True
                    continue
                el = etree.SubElement(layer, _m("clef"), shape=ev["shape"], line=str(ev["line"]))
            elif k == "mensur":
                el = etree.SubElement(layer, _m("mensur"), **mei_mensur(ev.get("sign"), ev.get("proport")))
            elif k == "proport":
                el = etree.SubElement(layer, _m("proport"), **mei_proport(ev.get("num") or 3, ev.get("numbase") or 1))
            elif k == "note":
                el = etree.SubElement(parent, _m("note"), dur=ev["dur"] or "minima")
                if "pname" in ev:
                    el.set("pname", ev["pname"])
                    el.set("oct", str(ev["oct"]))
                    if "accid_elems" in ev:
                        # an edition: printed (diplomatic) and editorial accidentals kept apart
                        for a in ev["accid_elems"]:
                            ae = etree.SubElement(el, _m("accid"))
                            for key in ("accid", "accid.ges", "func", "type"):
                                if a.get(key):
                                    ae.set(key, a[key])
                    elif ev.get("accid"):
                        el.set("accid", ev["accid"])
                    if "accid_elems" in ev:
                        pass
                    elif ev.get("accid_ges"):
                        el.set("accid.ges", ev["accid_ges"])
                    elif ev.get("accid"):
                        el.set("accid.ges", "n")
                if ev.get("colored"):
                    el.set("colored", "true")
                last_note = el
            elif k == "rest":
                el = etree.SubElement(layer, _m("rest"), dur=ev["dur"] or "minima")
                if (ev.get("edition") or {}).get("reconstructed"):
                    el.set("type", "reconstructed")         # rejoined across the edition's barlines
            elif k == "dot":
                el = etree.SubElement(parent, _m("dot"), form="aug" if last_note is not None else "div")
            elif k == "custos":
                el = etree.SubElement(layer, _m("custos"), pname=ev["pname"], oct=str(ev["oct"]))
            elif k == "barLine":
                el = etree.SubElement(layer, _m("barLine"))
                if ev.get("form"):
                    el.set("form", ev["form"])
            else:
                continue
            el.set(f"{{{XML_NS}}}id", xid)
    for g in gaps:
        etree.SubElement(notes, _m("p")).text = g
    for f in voice.get("flags", [])[:500]:
        etree.SubElement(notes, _m("p")).text = f"Staff {f['staff']} ({f['what']}, {f['code']}): {f['message']}"
    if not len(notes):
        etree.SubElement(notes, _m("p")).text = "No review flags."
    data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    errs = schema_errors(data)
    if errs:
        raise E.LodovicoError("The voice could not be written as valid MEI.", detail="; ".join(errs)[:2000])
    return data


def minims_total(voice: dict) -> Fr:
    return sum((ev["minims"] for s in voice["staves"] for ev in s["events"] if ev.get("minims") is not None), Fr(0))

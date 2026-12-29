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


def _m(t):
    return f"{{{MEI_NS}}}{t}"


def assemble(staves: list[dict], *, gray=None, profile="late16", rhythm_settings=None, pitch_settings=None) -> dict:
    """staves: [{"n": staff number, "symbols": [...], "line_ys_at": f(x) -> 5 ys, "space": S}] in
    reading order. Returns {"staves": [{"n", "events": [...]}], "flags": [...], "mensuration"}."""
    if not isinstance(staves, list) or not staves:
        raise E.UsageError("A voice needs at least one staff.")
    out, flags = [], []
    mens = None
    clef = sig = active = suspended = None
    for si, st in enumerate(staves):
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
        p = read_staff_pitches(syms, st["line_ys_at"], st["space"], gray, pitch_settings, clef=clef, signature=sig,
                               active=active, suspended=suspended)
        if clef is None and any(f["code"] == "NO_CLEF" for f in p["flags"]):
            # no clef carried over and notes before any clef (a missed first clef): take the
            # first clef read on this staff or on a later one, and say so
            borrowed, frm = _first_clef(staves, si, gray, pitch_settings)
            if borrowed is not None:
                p = read_staff_pitches(syms, st["line_ys_at"], st["space"], gray, pitch_settings, clef=borrowed,
                                       signature=sig, active=active, suspended=suspended)
                p["flags"].append({"code": "CLEF_BORROWED", "symbol": None,
                                   "message": f"No clef was read before the first notes; the {borrowed['shape']} "
                                              f"clef on line {borrowed['line']} of staff {frm} was used. Check it."})
        clef, sig = p["clef"], p["signature"]
        active, suspended = p.get("active"), p.get("suspended")
        pitch_by_sym = {it["symbol"]: it for it in p["items"]}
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
        for k in order:
            c = str(syms[k].get("cls", ""))
            pi, en = pitch_by_sym.get(k, {}), ent_by_sym.get(k)
            ev = {"symbol": k, "cls": c, "id": syms[k].get("id")}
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
            elif c.startswith("rest.") and en is not None:
                ev.update(kind="rest", dur=DUR.get(e_sp(en)), minims=en["minims"], start=en["start"])
            elif c == "dot":
                ev.update(kind="dot")
            elif c == "custos" and pi.get("custos"):
                ev.update(kind="custos", pname=pi["custos"][0], oct=int(pi["custos"][1:]))
            elif c in ("barLine", "barLine.double"):
                ev.update(kind="barLine", form="dbl" if c.endswith("double") else None)
            elif c.startswith("accid."):
                continue                                # carried by the note (or the signature)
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
        out.append({"n": st["n"], "events": events, "signature": {str(a): b for a, b in (sig or {}).items()}})
    return {"staves": out, "flags": flags, "mensuration": mens, "profile": profile}


def _first_clef(staves, si, gray, pitch_settings):
    """The first clef read on staff si or a later staff: (clef dict, staff number) or (None, None)."""
    for st in staves[si:]:
        if not any(str(q.get("cls", "")).startswith("clef.") for q in st["symbols"]):
            continue
        p = read_staff_pitches(st["symbols"], st["line_ys_at"], st["space"], gray, pitch_settings)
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

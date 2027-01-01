"""An edition's voice back in mensural values.

* **Ties** are merged: a chain of tied notes of the same pitch becomes one value (two tied
  wholes across a barline = one breve). A sum that is no single mensural value (with or
  without a dot) is kept as tied notes and flagged.
* **Rests** split by barlines are rejoined: a run of rests that crosses a barline is added up
  and written as the largest rests first (L, B, S, ...). This is a reconstruction (the source
  may have grouped them otherwise) and is recorded on each rest.
* **Accidentals** follow the editor's tags (staff text on the note):
  ``\\sa`` = printed in the source: written accidental (MEI ``accid``) and sounding;
  ``\\rpt`` = implied by repetition: editorial, sounding only (MEI ``accid.ges``, func="edit");
  no tag = editorial or uncertain: sounding only, and flagged; except a **restatement**: an
  untagged accidental on a note whose previous note of the same letter and octave carried the
  same accidental under a ``\\sa`` or ``\\rpt`` tag (or was itself a restatement) in the same
  or the previous measure. MuseScore writes the accidental again in every bar (modern
  notation); it is no claim about the source, so it is neither a source nor an editorial
  accidental (sounding only, type="restatement"). An accidental MuseScore prints on a ``\\rpt``
  note is such a restatement too, and is counted apart from the printed ones on ``\\sa`` notes.
* **Ligatures**: ``\\ligOn`` on the first note and ``\\ligOff`` on the last mark a ligature
  bracket; the notes between (both included) get ``ligature`` = its number, and the MEI has a
  ``<ligature>`` around them. A bracket that is not closed, closes nothing, or holds a rest is
  flagged.
* Values: by default the edition's half note is the minim (a 1:2 reduction, usual for
  late-16th-century music in 2/2); setting `minim_is`.
"""
from __future__ import annotations

from fractions import Fraction as Fr

from .. import errors as E
from .mscx import Edition

NAME = {Fr(16): ("maxima", False), Fr(8): ("longa", False), Fr(4): ("brevis", False), Fr(2): ("semibrevis", False),
        Fr(1): ("minima", False), Fr(1, 2): ("semiminima", False), Fr(1, 4): ("fusa", False),
        Fr(1, 8): ("semifusa", False)}
for _v, (_n, _d) in list(NAME.items()):
    NAME.setdefault(_v * Fr(3, 2), (_n, True))
REST_SIZES = [Fr(8), Fr(4), Fr(2), Fr(1), Fr(1, 2), Fr(1, 4), Fr(1, 8)]
MINIM_IS = {"half": Fr(1, 2), "quarter": Fr(1, 4), "whole": Fr(1)}
LETTERS_FIFTHS = "FCGDAEB"
RESTATE_BARS = 1          # a restatement follows its tagged note in the same or the next measure
TAGS = ("\\sa", "\\rpt", "\\ligOn", "\\ligOff")
ACC_OF_ALTER = {-2: "ff", -1: "f", 0: "n", 1: "s", 2: "x"}


def rest_parts(onset: Fr, total: Fr) -> list[Fr]:
    """Split a rest of `total` minims starting at `onset` into rest signs the way the prints
    group them: at each point the largest rest that fits and starts on its own grid (a breve
    rest on a breve, a semibreve rest on a semibreve), so a rest that starts mid-breve fills up
    to the breve first (S then B, not B then S)."""
    parts, pos, left = [], onset, total
    while left > 0 and len(parts) < 10_000:
        for sz in REST_SIZES:
            if sz <= left and (pos % sz == 0 or sz == REST_SIZES[-1]):
                parts.append(sz)
                pos += sz
                left -= sz
                break
        else:
            break
    return parts


def spell(midi: int, tpc: int) -> tuple[str, int, int]:
    """MIDI + tonal pitch class -> (letter, octave, alter)."""
    letter = LETTERS_FIFTHS[(tpc + 1) % 7].lower()
    alter = (tpc + 1) // 7 - 2
    nat = midi - alter
    return letter, nat // 12 - 1, alter


def _clef(t: str):
    t = (t or "").upper()
    if t.startswith("C") and t[1:2].isdigit():
        return {"shape": "C", "line": int(t[1])}
    if t.startswith("F"):
        return {"shape": "F", "line": 4 if t in ("F", "F4", "F8VB", "F15MB") else int(t[1]) if t[1:2].isdigit() else 4}
    if t.startswith("G"):
        return {"shape": "G", "line": 2}
    return None


def to_voice(ed: Edition, staff: str | None = None, *, minim_is: str = "half", mensur: str | None = None,
             title: str | None = None) -> dict:
    """title: the right title when the file's own is wrong (kept, with the file's, in the result)."""
    if minim_is not in MINIM_IS:
        raise E.UsageError("minim_is must be 'half', 'quarter' or 'whole'.")
    if staff is None:
        staff = next(iter(ed.staves))
    if staff not in ed.staves:
        raise E.UsageError(f"The edition has no staff '{str(staff)[:20]}'.")
    st = ed.staves[staff]
    unit = MINIM_IS[minim_is]                 # whole-note length of one minim
    evs = st["events"]
    flags: list[dict] = []
    stats = {"notes_in": sum(e.kind == "note" for e in evs), "rests_in": sum(e.kind == "rest" for e in evs),
             "ties_merged": 0, "rest_runs_rejoined": 0, "rests_out": 0, "notes_out": 0,
             "sa": 0, "rpt": 0, "untagged_accidentals": 0, "untagged_in_measure_after_tag": 0,
             "restatements": 0, "printed_in_edition": 0, "printed_on_sa": 0, "printed_on_rpt": 0,
             "printed_untagged": 0, "printed_restatements": 0, "ligatures": 0, "other_texts": []}
    ligatures: list[dict] = []
    lig_open: dict | None = None
    last_of: dict = {}          # (letter, octave) -> (alter, measure, established by a tag)
    out: list[dict] = []
    clef = _clef(st["clefs"][0]["type"]) if st["clefs"] else None
    if clef:
        out.append({"kind": "clef", **clef})
    ts = st["timesigs"][0] if st["timesigs"] else None
    if mensur is None and ts and (ts["n"], ts["d"]) == ("2", "2") and minim_is == "half":
        mensur = "C|"
        flags.append({"code": "MENSUR_ASSUMED", "message": "The edition is in 2/2: cut C assumed for the source."})
    if mensur:
        out.append({"kind": "mensur", "sign": mensur})
    i = 0
    tagged_in_measure: dict = {}
    while i < len(evs):
        e = evs[i]
        if e.kind == "note":
            chain = [e]
            while chain[-1].tie_next and i + len(chain) < len(evs):
                nx = evs[i + len(chain)]
                if nx.kind != "note" or nx.pitch != e.pitch:
                    flags.append({"code": "TIE_BROKEN", "measure": e.measure,
                                  "message": "A tie does not lead to a note of the same pitch."})
                    break
                chain.append(nx)
            total = sum((c.dur for c in chain), Fr(0)) / unit
            i += len(chain)
            if len(chain) > 1:
                stats["ties_merged"] += len(chain) - 1
            pieces = [total] if total in NAME else [c.dur / unit for c in chain]
            if total not in NAME:
                flags.append({"code": "NO_MENSURAL_VALUE", "measure": e.measure,
                              "message": f"Tied notes adding up to {total} minims: no single mensural value; kept tied."})
            letter, octave, alter = spell(e.pitch, e.tpc)
            tags = [t for t in e.tags if t]
            sa, rpt = "\\sa" in tags, "\\rpt" in tags
            stats["other_texts"] += [t for t in tags if t not in TAGS]
            if "\\ligOn" in tags:
                if lig_open is not None:
                    flags.append({"code": "LIGATURE_NOT_CLOSED", "measure": e.measure,
                                  "message": f"A ligature from measure {lig_open['measure']} has no \\ligOff before "
                                             f"the next \\ligOn (measure {e.measure}); it ends there."})
                    lig_open["closed"] = False
                stats["ligatures"] += 1
                lig_open = {"n": stats["ligatures"], "measure": e.measure, "notes": 0}
                ligatures.append(lig_open)
            role = None
            acc_elems = []
            prev = last_of.get((letter, octave))
            restates = (not sa and not rpt and (alter != 0 or e.accid) and prev is not None and prev[0] == alter
                        and prev[2] and e.measure - prev[1] <= RESTATE_BARS)
            if e.accid:
                stats["printed_in_edition"] += 1
                key = "printed_on_sa" if sa else "printed_on_rpt" if rpt else \
                    "printed_restatements" if restates else "printed_untagged"
                stats[key] += 1
                if rpt:
                    stats["printed_restatements"] += 1
            if sa:
                stats["sa"] += 1
                role = "source"
                written = e.accid or ACC_OF_ALTER.get(alter)
                acc_elems.append({"accid": written, "accid.ges": ACC_OF_ALTER.get(alter)})
                tagged_in_measure[(e.measure, letter, octave)] = True
            elif rpt:
                stats["rpt"] += 1
                role = "repetition"
                acc_elems.append({"accid.ges": ACC_OF_ALTER.get(alter), "func": "edit", "type": "repetition"})
            elif restates:
                stats["restatements"] += 1
                role = "restatement"
                acc_elems.append({"accid.ges": ACC_OF_ALTER.get(alter), "func": "edit", "type": "restatement"})
                flags.append({"code": "ACCIDENTAL_RESTATED", "measure": e.measure, "severity": "info",
                              "message": f"{letter}{ACC_OF_ALTER.get(alter)}{octave} in measure {e.measure} restates "
                                         f"the tagged one in measure {prev[1]} (MuseScore's bar rule): no claim "
                                         f"about the source."})
            elif alter != 0 or e.accid:
                stats["untagged_accidentals"] += 1
                role = "untagged"
                carry = tagged_in_measure.get((e.measure, letter, octave))
                if carry:
                    stats["untagged_in_measure_after_tag"] += 1
                acc_elems.append({"accid.ges": ACC_OF_ALTER.get(alter), "func": "edit", "type": "untagged"})
                flags.append({"code": "ACCIDENTAL_UNTAGGED", "measure": e.measure,
                              "message": f"{letter}{ACC_OF_ALTER.get(alter)}{octave} in measure {e.measure} has no "
                                         f"\\sa or \\rpt tag: editorial or uncertain"
                                         + (" (the bar rule after a tagged one)" if carry else "") + "."})
            last_of[(letter, octave)] = (alter, chain[-1].measure, bool(sa or rpt or restates) and alter != 0)
            lig_no = lig_open["n"] if lig_open is not None else None
            if lig_open is not None:
                lig_open["notes"] += 1
            if "\\ligOff" in tags:
                if lig_open is None:
                    flags.append({"code": "LIGATURE_OFF_ALONE", "measure": e.measure,
                                  "message": f"A \\ligOff in measure {e.measure} closes no ligature; ignored."})
                else:
                    if lig_open["notes"] < 2:
                        flags.append({"code": "LIGATURE_ONE_NOTE", "measure": e.measure,
                                      "message": f"The ligature in measure {lig_open['measure']} has one note."})
                    lig_open["closed"] = True
                    lig_open["end_measure"] = e.measure
                    lig_open = None
            onset = e.onset / unit
            for k, v in enumerate(pieces):
                name, dot = NAME.get(v, (None, False))
                ev = {"kind": "note", "dur": name or "minima", "minims": v, "start": onset,
                      "pname": letter, "oct": octave, "alter": alter,
                      "accid_elems": acc_elems if k == 0 else [], "accid_role": role if k == 0 else None,
                      "accid_ges": ACC_OF_ALTER.get(alter) if alter else None,
                      "edition": {"measure": chain[0].measure, "tied": len(chain), "tags": tags}}
                if lig_no is not None:
                    ev["ligature"] = lig_no
                if name is None:
                    ev["unmapped"] = True
                out.append(ev)
                stats["notes_out"] += 1
                if dot:
                    out.append({"kind": "dot"})
                onset += v
            continue
        # rests: a run of rests; rejoin only if it crosses a barline
        run = [e]
        while i + len(run) < len(evs) and evs[i + len(run)].kind == "rest":
            run.append(evs[i + len(run)])
        i += len(run)
        for r in run:
            if any(t in ("\\ligOn", "\\ligOff") for t in r.tags):
                flags.append({"code": "LIGATURE_TAG_ON_REST", "measure": r.measure,
                              "message": f"A ligature tag on a rest in measure {r.measure}; ignored."})
        if lig_open is not None:
            flags.append({"code": "LIGATURE_HAS_REST", "measure": e.measure,
                          "message": f"The ligature from measure {lig_open['measure']} holds a rest (measure "
                                     f"{e.measure}): a ligature joins notes only."})
        crosses = len({r.measure for r in run}) > 1
        groups = [run] if crosses else [[r] for r in run]
        for g in groups:
            total = sum((r.dur for r in g), Fr(0)) / unit
            onset = g[0].onset / unit
            rejoined = len(g) > 1
            if rejoined:
                stats["rest_runs_rejoined"] += 1
            parts = rest_parts(onset, total)
            left = total - sum(parts, Fr(0))
            if left:
                flags.append({"code": "REST_REMAINDER", "measure": g[0].measure,
                              "message": f"A rest of {total} minims leaves {left} that no rest sign gives."})
            for sz in parts:
                out.append({"kind": "rest", "dur": NAME[sz][0], "minims": sz, "start": onset,
                            "edition": {"measure": g[0].measure, "rejoined_from": len(g) if rejoined else 1,
                                        "reconstructed": rejoined}})
                stats["rests_out"] += 1
                onset += sz
    if lig_open is not None:
        lig_open["closed"] = False
        flags.append({"code": "LIGATURE_NOT_CLOSED", "measure": lig_open["measure"],
                      "message": f"The ligature from measure {lig_open['measure']} has no \\ligOff."})
    stats["ligature_list"] = ligatures
    total = sum((x.get("minims") or 0 for x in out if x["kind"] in ("note", "rest")), Fr(0))
    stats["total_minims"] = str(total)
    stats["measures"] = st.get("measures")
    for w in ed.warnings:
        flags.append({"code": "EDITION_WARNING", "message": w})
    for f in flags:
        f.setdefault("staff", 1)
        f.setdefault("what", "edition")
    return {"staves": [{"n": 1, "events": out, "signature": {}}], "flags": flags, "mensuration": {"sign": mensur} if mensur else None,
            "profile": "edition", "stats": stats, "title": (title or ed.title),
            "title_in_file": ed.title, "title_overridden": bool(title and title != ed.title), "meta": ed.meta, "staff_name": st.get("name")}

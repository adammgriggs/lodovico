"""Align an edition's voice with a reading of the source, note by note.

Both sides are lists of events (kind note/rest, value in minims, pitch). The alignment is
global on the reading and free at the ends of the edition (a reading of one staff is found
inside the whole edition). Every pair is classed:

* ``agree``: same kind, value and pitch (letter and octave);
* ``accidental``: same note, but the sounding accidental differs. If the edition's
  accidental is editorial (``\\rpt`` or untagged) and the reading has none printed, this is an
  editorial choice, not a disagreement about the source (``editorial_accidental``);
* ``value`` / ``pitch``: one of the two differs;
* ``final_long_shortened``: the last note is a long in the source and shorter in the edition
  (an editorial convention; counted with the agreements);
* ``reading_only`` / ``edition_only``: a gap on one side.
* ``rests_regrouped``: a run of rests (nothing but rests and gaps on both sides, between the
  same neighbours) that lasts as long in the edition as in the reading but is written with
  other rest signs (the edition writes the 1597 partbooks' semibreve + longa + semibreve rest
  as longa + breve): the same silence, an editorial convention, counted with the agreements.

Ligatures are compared apart (``ligatures``): for each ligature of the edition (``ligature``
on its notes) and of the reading, whether the notes paired with it form the same ligature on
the other side (``agree``), are all outside any ligature (``missed`` / ``extra``), or are
grouped otherwise (``differ``).

Nothing is decided: a difference may be a slip in the edition, an editorial choice, or a
misreading of ours. ``unsure`` marks pairs where our reading was flagged unsure, so a person
can look first where the edition is most likely right.
"""
from __future__ import annotations

from fractions import Fraction as Fr

LET = "cdefgab"


def tokens(events: list[dict]) -> list[dict]:
    out = []
    for i, e in enumerate(events):
        if e.get("kind") not in ("note", "rest") or e.get("minims") is None:
            continue
        t = {"i": i, "kind": e["kind"], "minims": Fr(e["minims"]), "ev": e}
        if e["kind"] == "note" and isinstance(e.get("pname"), str) and e["pname"] in LET and isinstance(e.get("oct"), int):
            t["d"] = e["oct"] * 7 + LET.index(e["pname"])
            t["acc"] = e.get("accid_ges") or None
        out.append(t)
    return out


def _score(a, b):
    if a["kind"] != b["kind"]:
        return -2.0
    if a["kind"] == "rest":
        return 2.0 if a["minims"] == b["minims"] else 0.0
    # a wrong pitch costs a little more than a wrong value: our values are wrong far more often
    # than our pitches (Iubilemus: 99.5 % of paired notes within a step), so where two pairings
    # score the same, the one keeping the pitches together wins
    s = 0.0
    s += 1.0 if a["minims"] == b["minims"] else -0.5
    s += 1.0 if a.get("d") == b.get("d") else -0.75
    return s


def align(reading: list[dict], edition: list[dict], gap: float = -1.0, max_cells: int = 4_000_000) -> dict:
    A, B = tokens(reading), tokens(edition)
    n, m = len(A), len(B)
    if n * m > max_cells:
        from .. import errors as E
        raise E.LimitExceeded("The two voices are too long to align at once.")
    # free gaps at both ends of the edition
    NEG = -1e18
    S = [[0.0] * (m + 1) for _ in range(n + 1)]
    P = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        S[i][0], P[i][0] = S[i - 1][0] + gap, 1
    for i in range(1, n + 1):
        ai = A[i - 1]
        Si, Sp = S[i], S[i - 1]
        Pi = P[i]
        for j in range(1, m + 1):
            best, bp = Sp[j - 1] + _score(ai, B[j - 1]), 0
            v = Sp[j] + gap
            if v > best:
                best, bp = v, 1
            v = Si[j - 1] + (gap if i < n else 0.0)      # edition-only (free after the reading ends)
            if v > best:
                best, bp = v, 2
            Si[j], Pi[j] = best, bp
    j = max(range(m + 1), key=lambda jj: S[n][jj]) if m else 0
    i = n
    pairs = []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and P[i][j] == 0:
            pairs.append((A[i - 1], B[j - 1]))
            i, j = i - 1, j - 1
        elif i > 0 and (j == 0 or P[i][j] == 1):
            pairs.append((A[i - 1], None))
            i -= 1
        else:
            if i == 0:
                break          # free start of the edition
            pairs.append((None, B[j - 1]))
            j -= 1
    pairs.reverse()
    del NEG
    rows, counts = [], {}
    for a, b in pairs:
        r = {"reading": a["i"] if a else None, "edition": b["i"] if b else None}
        if a is None:
            c = "edition_only"
        elif b is None:
            c = "reading_only"
        elif a["kind"] != b["kind"]:
            c = "kind"
        elif a["kind"] == "rest":
            c = "agree" if a["minims"] == b["minims"] else "value"
        else:
            same_v, same_p = a["minims"] == b["minims"], a.get("d") == b.get("d")
            if same_v and same_p:
                if (a.get("acc") or None) == (b.get("acc") or None):
                    c = "agree"
                else:
                    role = b["ev"].get("accid_role")
                    printed = a["ev"].get("accid")
                    c = "editorial_accidental" if role in ("repetition", "untagged", "restatement") and not printed \
                        else "accidental"
            elif same_p:
                c = "value"
            elif same_v:
                c = "pitch"
            else:
                c = "value_and_pitch"
        if c == "value" and a["kind"] == "note" and a["ev"].get("dur") in ("longa", "maxima") and \
                b is pairs[-1][1] and b["minims"] < a["minims"]:
            c = "final_long_shortened"           # an editorial convention for the last note
        if a is not None and (a["ev"].get("pitch_unsure") or a["ev"].get("unsure")):
            r["unsure"] = True
        r["class"] = c
        if b is not None:
            r["measure"] = b["ev"].get("edition", {}).get("measure")
        r["reading_event"] = _brief(a)
        r["edition_event"] = _brief(b)
        rows.append(r)
        r["_m"] = (a["minims"] if a and a["kind"] == "rest" else Fr(0), b["minims"] if b and b["kind"] == "rest" else Fr(0),
                   (a is None or a["kind"] == "rest") and (b is None or b["kind"] == "rest"))
    _regroup_rests(rows)
    for r in rows:
        del r["_m"]
        counts[r["class"]] = counts.get(r["class"], 0) + 1
    both = sum(v for k, v in counts.items() if k not in ("edition_only", "reading_only"))
    agree = (counts.get("agree", 0) + counts.get("editorial_accidental", 0) + counts.get("final_long_shortened", 0)
             + counts.get("rests_regrouped", 0))
    ligs = ligature_agreement(rows, reading, edition)
    return {"pairs": rows, "counts": counts, "reading_events": n, "ligatures": ligs,
            "ligature_counts": {k: sum(1 for x in ligs if x["result"] == k) for k in ("agree", "missed", "extra", "differ")},
            "edition_span": [rows[0].get("measure"), rows[-1].get("measure")] if rows else None,
            "agreement": round(agree / max(1, n), 4), "agreement_of_paired": round(agree / max(1, both), 4)}


def _regroup_rests(rows: list[dict]) -> None:
    """Mark runs of rest-only rows with equal total length on both sides (module doc)."""
    i = 0
    while i < len(rows):
        if not rows[i]["_m"][2]:
            i += 1
            continue
        j = i
        while j < len(rows) and rows[j]["_m"][2]:
            j += 1
        run = rows[i:j]
        if any(r["class"] != "agree" for r in run) and sum(r["_m"][0] for r in run) == sum(r["_m"][1] for r in run) > 0 \
                and any(r["reading"] is not None for r in run) and any(r["edition"] is not None for r in run):
            for r in run:
                if r["class"] != "agree":
                    r["class"] = "rests_regrouped"
        i = j


def ligature_agreement(rows: list[dict], reading: list[dict], edition: list[dict]) -> list[dict]:
    """Ligature membership on both sides (see the module docstring)."""
    r2e = {r["reading"]: r["edition"] for r in rows if r["reading"] is not None}
    e2r = {r["edition"]: r["reading"] for r in rows if r["edition"] is not None}
    out = []
    for side, evs, other, mapping, none_result in (("edition", edition, reading, e2r, "missed"),
                                                   ("reading", reading, edition, r2e, "extra")):
        groups: dict = {}
        for i, e in enumerate(evs):
            if e.get("kind") == "note" and e.get("ligature") is not None:
                groups.setdefault(e["ligature"], []).append(i)
        for lig, members in groups.items():
            paired = [mapping.get(i) for i in members]
            theirs = {other[j].get("ligature") for j in paired if j is not None}
            if side == "reading" and theirs - {None}:
                continue                    # already reported from the edition's side
            if theirs == {None} or not theirs:
                result = none_result
            else:
                mates = [j for j, e in enumerate(other) if e.get("kind") == "note" and e.get("ligature") in theirs]
                result = "agree" if len(theirs) == 1 and None not in paired and sorted(mates) == sorted(paired) \
                    else "differ"
            ed_ev = edition[members[0]] if side == "edition" else (edition[paired[0]] if paired and paired[0] is not None else {})
            out.append({"side": side, "ligature": lig, "notes": len(members), "result": result,
                        "measure": (ed_ev.get("edition") or {}).get("measure"),
                        "members": members, "paired": paired})
    return out


def _brief(t):
    if t is None:
        return None
    e = t["ev"]
    s = f"{e['kind']} {e.get('dur', '')} ({t['minims']})"
    if e["kind"] == "note":
        acc = {"s": "#", "f": "b", "n": "n", None: ""}.get(e.get("accid_ges"), "?")
        s += f" {e.get('pname', '?')}{acc}{e.get('oct', '')}"
    return s

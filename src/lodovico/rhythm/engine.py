"""Read note durations from a sequence of mensural tokens, under a period profile.

Input tokens (dicts, the form used in tests/fixtures/rhythm/):
    {"t": "Mx"|"L"|"B"|"S"|"M"|"Sm"|"F"|"Sf", "colored": true|"half", "final": bool}
    {"t": "rest", "dur": "L"|"B"|"S"|"M"|"Sm"|"F"|"Sf", "spaces": 2|3, "count": n, "perfect": true|false}
    {"t": "dot"}                                     after the dotted note
    {"t": "lig", "notes": [{"step", "tail_left", "tail_right", "oblique_to_next", ...}]}
    {"t": "mensur", "sign": "C"|"C|"|"O"|..., "proport": "3"|"3/2"}
    {"t": "proport", "num": 3, "numbase": 2, "written": "3"}

Output: one entry per note or rest (one per ligature note) with its written value in minims
(``minims``), its value in minims of integer valor after proportions (``sounding``), and its
start; plus flags. Durations that the active profile cannot read are None, with a flag of
severity "review": nothing outside the profile is guessed.

Under a perfect tempus the reading is a small search over the perfection grid (6 minims per
perfect breve): hard constraint, whole perfections; soft preferences, Apel's rule order.
Where a contested setting would change the reading, a "choice" flag says so; where two
readings fit almost equally well, an "ambiguous" flag says so.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction as Fr

from .. import errors as E
from . import ligature
from .profiles import CHOICES, PROFILES, Settings

MAX_TOKENS = 20_000
SPECIES = ("Mx", "L", "B", "S", "M", "Sm", "F", "Sf")
RANK = {s: i for i, s in enumerate(SPECIES)}
DUPLE = {"Mx": Fr(16), "L": Fr(8), "B": Fr(4), "S": Fr(2), "M": Fr(1), "Sm": Fr(1, 2), "F": Fr(1, 4), "Sf": Fr(1, 8)}
SMALL = {"S", "M", "Sm", "F", "Sf"}
MARGIN = Fr(1, 2)          # readings within this cost of the best are reported as ambiguous


@dataclass
class Flag:
    code: str
    severity: str             # "review" (needs a person), "choice" (a setting decides), "note"
    entries: list[int]
    message: str
    rule: str = ""
    alternatives: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "entries": self.entries, "message": self.message,
                "rule": self.rule, "alternatives": self.alternatives}


@dataclass
class Item:
    kind: str                 # "note", "rest", "dot", "dash"
    entry: int | None         # index into the entries (None for dots)
    sp: str | None = None
    colored: object = False
    final: bool = False
    cop2: bool = False
    count: int = 1
    perfect: bool | None = None  # per-rest override; None means the section default
    review: str = ""          # why this item is outside the profile


@dataclass
class Section:
    tempus: int               # 2 or 3 (written breve = 2 or 3 semibreves)
    factor: Fr                # sounding = written * factor
    items: list = field(default_factory=list)
    review: str = ""
    label: str = ""
    bare3: bool = False


@dataclass
class VoiceReading:
    profile: str
    settings: dict
    entries: list[dict]
    flags: list[Flag]

    def to_dict(self) -> dict:
        def s(v):
            return None if v is None else str(v)
        return {"profile": self.profile, "settings": self.settings,
                "entries": [{**e, "minims": s(e["minims"]), "sounding": s(e["sounding"]), "start": s(e["start"])}
                            for e in self.entries],
                "flags": [f.to_dict() for f in self.flags]}

    @property
    def minims(self) -> list:
        return [e["minims"] for e in self.entries]


# ------------------------------------------------------------- tokens -> sections

def _ratio(num, base) -> Fr | None:
    try:
        if isinstance(num, bool) or isinstance(base, bool):
            return None
        n, b = Fr(num), Fr(base)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    if n <= 0 or b <= 0 or n > 64 or b > 64:
        return None
    return n / b


def _sign_state(sign, proport, settings: Settings):
    """A mensuration sign -> (tempus, factor, review reason, label, bare3)."""
    sign = str(sign or "").strip()
    sign = {"C/": "C|", "Ccut": "C|", "C.slash": "C|", "O/": "O|", "O.slash": "O|"}.get(sign, sign)
    pr = str(proport or "").strip()
    if sign in ("C.", "O.", "C·", "O·", "C.|", "O.|"):
        return 2, Fr(1), "prolatio perfecta (a dot in the sign) is outside the late16 profile", sign, False
    if sign in ("O|",):
        return 2, Fr(1), "cut O is read binary or ternary depending on use (Apel pp. 154-155): outside the late16 profile", sign, False
    if sign in ("Cr", "Cr|", "C.reversed", "reversed C"):
        return 2, Fr(1), "a reversed C is outside the late16 profile", sign, False
    base = {"C": (2, Fr(1)), "C|": (2, Fr(1, 2) if settings.cut_c == "dupla" else Fr(1)), "O": (3, Fr(1)),
            "": (2, Fr(1))}.get(sign)
    if base is None:
        return 2, Fr(1), f"the sign '{sign[:20]}' is not known to the late16 profile", sign, False
    tempus, factor = base
    if pr:
        if sign == "O" and pr in ("3", "3/1"):
            return 2, Fr(1), "O3 (perfect prolation in notated values) is outside the late16 profile", sign + pr, False
        r = {"3": Fr(3), "3/1": Fr(3), "3/2": Fr(3, 2), "2": Fr(2), "2/1": Fr(2)}.get(pr)
        if r is None:
            return tempus, factor, f"the proportion {pr[:12]} is outside the late16 profile", sign + pr, False
        # a sign with a figure starts again from integer valor (Apel pp. 161-162); C3 = tripla (p. 147)
        tempus = 3 if r in (3, Fr(3, 2)) else 2
        if sign == "O" and r == Fr(3, 2):
            return 2, Fr(1), "O 3/2 (sesquialtera at the minim level) is outside the late16 profile", sign + pr, False
        if r == 3:
            factor = Fr(1, 3)             # C3 and cut-C 3 are both tripla, not sextupla (Apel p. 157)
        else:
            factor = factor / r           # cut C 3/2 = tripla (p. 159); C 3/2 = sesquialtera; C2 = dupla
    return tempus, factor, "", sign + pr, False


def _parse(tokens, mensuration, settings: Settings):
    flags: list[Flag] = []
    entries: list[dict] = []
    sections: list[Section] = []
    if not isinstance(tokens, (list, tuple)):
        raise E.UsageError("The symbols to read must be a list.")
    if len(tokens) > MAX_TOKENS:
        raise E.UsageError(f"Too many symbols to read at once (more than {MAX_TOKENS}).")
    m = mensuration if isinstance(mensuration, dict) else None
    if m is None:
        tempus, factor, rv, label, b3 = 2, Fr(1), "", "C", False
        flags.append(Flag("NO_SIGN", "note", [], "No mensuration sign given: C (imperfect tempus) assumed.", "MS1"))
    else:
        sign = m.get("sign", "C")
        if m.get("slash") and isinstance(sign, str) and "|" not in sign:
            sign = sign + "|"
        tempus, factor, rv, label, b3 = _sign_state(sign, m.get("proport"), settings)
        if not rv:
            if m.get("prolatio") not in (None, 2):
                rv = "prolatio perfecta is outside the late16 profile"
            elif m.get("modus") not in (None, 2) or m.get("maximodus") not in (None, 2):
                rv = "perfect modus or maximodus is outside the late16 profile"
            elif m.get("tempus") in (2, 3) and not m.get("proport"):
                tempus = m["tempus"]
    sec = Section(tempus, factor, review=rv, label=label, bare3=b3)
    sections.append(sec)

    def new_section(t, f, rv, label, b3=False):
        nonlocal sec
        sec = Section(t, f, review=rv, label=label, bare3=b3)
        sections.append(sec)

    def add_entry(i, sub, sp, kind, colored=False):
        entries.append({"index": i, "sub": sub, "kind": kind, "species": sp,
                        "colored": colored if colored in (True, "half") else False,
                        "minims": None, "sounding": None, "start": None, "section": len(sections) - 1})
        return len(entries) - 1

    for i, tk in enumerate(tokens):
        if not isinstance(tk, dict):
            flags.append(Flag("BAD_TOKEN", "review", [], f"Symbol {i + 1} is not readable and was skipped."))
            continue
        t = tk.get("t")
        if t in SPECIES:
            col = tk.get("colored", False)
            e = add_entry(i, None, t, "note", col)
            it = Item("note", e, t, col if col in (True, "half") else False, bool(tk.get("final")))
            if col == "half":
                it.review = "half-coloration is outside the late16 profile"
            sec.items.append(it)
        elif t == "rest":
            d = tk.get("dur")
            if d not in SPECIES:
                e = add_entry(i, None, None, "rest")
                sec.items.append(Item("rest", e, None, review="a rest of unknown length"))
                continue
            e = add_entry(i, None, d, "rest")
            it = Item("rest", e, d)
            cnt = tk.get("count", 1)
            if isinstance(cnt, bool) or not isinstance(cnt, int) or not 1 <= cnt <= 64:
                it.review = "a rest repeat count that cannot be read"
            else:
                it.count = cnt
            if "perfect" in tk:
                if tk.get("perfect") in (True, False):
                    it.perfect = bool(tk.get("perfect"))
                else:
                    it.review = "a rest perfection override that cannot be read"
            sp_ = tk.get("spaces")
            # A three-space long rest is perfect modus, unless the reader has
            # already been told the perfection of this rest.
            if d == "L" and sp_ == 3 and it.perfect is None:
                it.review = "a three-space long rest (perfect modus) is outside the late16 profile"
            elif d == "L" and sp_ == 3 and it.perfect is True:
                it.perfect = True
            elif d == "Mx":
                it.review = "a maxima rest is outside the late16 profile"
            sec.items.append(it)
        elif t == "dot":
            sec.items.append(Item("dot", None))
        elif t == "lig":
            notes = tk.get("notes")
            if not isinstance(notes, list) or not notes or len(notes) > 16:
                flags.append(Flag("BAD_TOKEN", "review", [], f"Ligature {i + 1} cannot be read and was skipped."))
                continue
            sps, review, cop2 = ligature.species(notes)
            for k, sp in enumerate(sps):
                e = add_entry(i, k, sp, "note")
                it = Item("note", e, sp, cop2=k in cop2)
                if review:
                    it.review = "; ".join(review)
                sec.items.append(it)
        elif t == "mensur":
            new_section(*_sign_state(tk.get("sign"), tk.get("proport"), settings))
        elif t == "proport":
            r = _ratio(tk.get("num"), tk.get("numbase", 1))
            written = str(tk.get("written", ""))
            if r is None:
                new_section(sec.tempus, sec.factor, "a proportion that cannot be read", "?")
                continue
            if r == 3 and written == "3":
                # a bare 3: sesquialtera of integer valor, or tripla (setting bare_3; Apel pp. 157-159, 193-194)
                # 3 S of the new section take the time of 2 (or 1) S of the section before (pp. 193-194)
                new_section(3, sec.factor * (Fr(2, 3) if settings.bare_3 == "sesquialtera" else Fr(1, 3)), "", "3", True)
            elif r in (2, 3, Fr(3, 2)):
                # successive proportions multiply (Apel p. 161)
                new_section(3 if r in (3, Fr(3, 2)) else 2, sec.factor / r, "", f"{tk.get('num')}/{tk.get('numbase', 1)}")
            elif r == 1:
                new_section(sec.tempus, sec.factor, "", "1/1")
            else:
                new_section(sec.tempus, sec.factor / r,
                            f"the proportion {tk.get('num')}/{tk.get('numbase', 1)} is outside the late16 profile", "?")
        elif t == "vertical_dash":
            e = add_entry(i, None, None, "dash")
            sec.items.append(Item("dash", e, None, review="a vertical dash: a rest, a repeat sign or a section mark (Apel p. 94, 136)"))
        else:
            flags.append(Flag("BAD_TOKEN", "review", [], f"Symbol {i + 1} ('{str(t)[:20]}') is not a duration symbol and was skipped."))
    return [s for s in sections if s.items or s is sections[0]], entries, flags


# ------------------------------------------------------------- duple sections

def _read_duple(sec: Section, entries, flags, settings: Settings, open_end: bool):
    items = sec.items
    vals: dict[int, Fr] = {}
    i = 0
    run: list[int] = []          # entries of the current coloured run (not minor colour)

    def close_run():
        if run and len(run) % 3:
            flags.append(Flag("COLOR_GROUP", "note", list(run),
                              f"A group of {len(run)} coloured notes: coloration normally comes in threes (Apel p. 133).", "CO9"))
        run.clear()

    while i < len(items):
        it = items[i]
        if it.kind == "dot":
            prev = items[i - 1] if i else None
            if prev is None or prev.kind != "note" or prev.entry not in vals:
                flags.append(Flag("STRAY_DOT", "review", [prev.entry] if prev and prev.entry is not None else [],
                                  "A dot that does not follow a note: a recognition error or a sign to check."))
            else:
                vals[prev.entry] = vals[prev.entry] * Fr(3, 2)       # punctus additionis (DT1)
            i += 1
            continue
        if it.kind == "note" and it.colored is True and not it.review and any(
                0 <= j < len(items) and items[j].review for j in (i - 1, i + 1)):
            flags.append(Flag("OUT_OF_PROFILE", "review", [it.entry],
                              "A coloured note next to a symbol outside the profile: not read, for review."))
            i += 1
            continue
        if it.kind == "note" and it.colored is True and not it.review:
            nxt = items[i + 1] if i + 1 < len(items) else None
            pair = {"S": "M", "B": "S"}
            if nxt is not None and nxt.kind == "note" and nxt.colored is True and pair.get(it.sp) == nxt.sp and not nxt.review:
                close_run()
                w = DUPLE[it.sp]
                if settings.minor_color == "dotted":         # minor colour: dotted rhythm (CO7)
                    vals[it.entry], vals[nxt.entry] = w * Fr(3, 4), w * Fr(1, 4)
                else:
                    vals[it.entry], vals[nxt.entry] = w * Fr(2, 3), DUPLE[nxt.sp] * Fr(2, 3)
                i += 2
                continue
            vals[it.entry] = DUPLE[it.sp] * Fr(2, 3)          # coloration in imperfect time: 3 for 2 (CO6)
            run.append(it.entry)
            i += 1
            continue
        close_run()
        if it.review or it.sp is None:
            i += 1
            continue
        v = DUPLE[it.sp] * it.count
        # In duple time a breve rest is two semibreves and a long rest is two
        # breves, unless this rest carries its own perfection override.
        if it.kind == "rest" and it.perfect is True and it.sp == "B":
            v = Fr(6) * it.count
        elif it.kind == "rest" and it.perfect is True and it.sp == "L":
            v = Fr(12) * it.count
        elif it.kind == "rest" and it.perfect is False and it.sp == "L":
            v = Fr(8) * it.count
        vals[it.entry] = v
        i += 1
    close_run()
    return vals


# ------------------------------------------------------------- perfect tempus: search over the grid

P = Fr(6)     # minims in a perfect breve (tempus perfectum, prolatio imperfecta)


def _next_item(items, i):
    j = i + 1
    while j < len(items) and items[j].kind == "dot":
        j += 1
    return items[j] if j < len(items) else None


def _prev_item(items, i):
    j = i - 1
    while j >= 0 and items[j].kind == "dot":
        j -= 1
    return items[j] if j >= 0 else None


def _choices(items, i, pos, pa_base, settings: Settings, prefer_imperfect_rest: bool = False):
    """[(label, value, cost, pa_base_after, rule)] for item i at grid position pos."""
    it = items[i]
    if it.kind == "dot":
        out = []
        if pos == 0:
            out.append(("p.d.", Fr(0), Fr(0), None, "DT2"))
        if pa_base is not None:
            out.append(("p.a.", pa_base / 2, Fr(3, 10), None, "DT1"))
        if not out:
            out.append(("stray", Fr(0), Fr(5), None, "?"))
        return out
    sp, nxt, prv = it.sp, _next_item(items, i), _prev_item(items, i)
    if it.kind == "note" and it.colored is True:
        v = {"Mx": Fr(16), "L": Fr(8), "B": Fr(4), "S": Fr(2), "M": Fr(2, 3), "Sm": Fr(1, 3), "F": Fr(1, 6),
             "Sf": Fr(1, 12)}[sp]                                              # CO8
        return [("colored", v, Fr(0), v if sp in SMALL else None, "CO8")]
    off = Fr(6)   # cost of a perfect value that does not start on the grid (syncopation)
    if sp in ("L", "Mx"):
        # In a triple section a long rest stays imperfect: two perfect breves
        # (12 minims), unless this rest is overridden to perfect (18 minims).
        if it.kind == "rest" and it.perfect is True:
            v = Fr(18) if sp == "L" else Fr(24)
        elif it.kind == "rest" and it.perfect is False:
            v = Fr(12) if sp == "L" else Fr(24)
        else:
            v = Fr(12) if sp == "L" else Fr(24)
        v *= it.count
        return [("perfect-level", v, Fr(0) if pos == 0 else off, None, "MO")]
    if sp == "B":
        if it.kind == "rest":
            # A breve rest in triple time is perfect (3 semibreves), unless
            # this rest is overridden to imperfect (2 semibreves).
            if it.perfect is False:
                return [("rest", Fr(4) * it.count, Fr(0) if pos == 0 else off, None, "IM5")]
            return [("rest", P * it.count, Fr(0) if pos == 0 else off, None, "IM5")]
        # similis ante similem: a B before a B (or a B rest) is perfect; a following L allows imperfection
        similar_next = nxt is not None and nxt.sp == "B" and nxt.colored is not True
        perfect_cost = Fr(0) if pos == 0 else off
        # When a first reading does not fill the bar, a second pass makes a
        # perfect breve before a smaller rest expensive, so the breve is read
        # as imperfect and the rest can finish the perfection.
        if prefer_imperfect_rest and pos == 0 and nxt is not None and nxt.kind == "rest" and nxt.sp in SMALL:
            perfect_cost = Fr(2)
        out = [("perfect", P, perfect_cost, None, "IM1/IM2")]
        # A semibreve rest has species S, the same as a semibreve note, so it
        # counts as a smaller value that can imperfect the breve before it.
        nxt_small = nxt is not None and nxt.sp in SMALL
        if pos == 0 and nxt_small:
            out.append(("imperfect a.p.p.", Fr(4), Fr(1, 2) + (Fr(10) if similar_next else 0), None, "IM3"))
        if pos == 2 and prv is not None and prv.sp in SMALL:
            out.append(("imperfect a.p.a.", Fr(4), Fr(3, 2) + (Fr(10) if similar_next else 0), None, "IM3/IM4"))
        return out
    v = {"S": Fr(2), "M": Fr(1), "Sm": Fr(1, 2), "F": Fr(1, 4), "Sf": Fr(1, 8)}[sp] * it.count
    out = [("plain", v, Fr(0), v if it.kind == "note" and it.count == 1 else None, "N2")]
    if (sp == "S" and it.kind == "note" and pos == 2 and nxt is not None and nxt.kind == "note" and nxt.sp == "B"
            and nxt.colored is not True and prv is not None and prv.sp == "S" and prv.colored is not True):
        cost = Fr(0) if it.cop2 else (Fr(0) if settings.bssb == "alteration" else Fr(4))
        out.append(("altered", Fr(4), cost, None, "AL5" if it.cop2 else "AL1"))
    return out


def _item_unreadable(it) -> bool:
    return bool(it.review) or (it.kind in ("note", "rest") and it.sp is None)


def _read_perfect(sec: Section, entries, flags, settings: Settings, open_end: bool):
    items = sec.items
    n = len(items)
    if any(_item_unreadable(it) for it in items):
        # A gap in the middle used to throw the whole section away, and every
        # breve then fell back to perfect. Split at the unread items and still
        # solve each readable run. The run before a gap may end inside a
        # perfection, because the missing symbol might have filled it.
        vals: dict[int, Fr] = {}
        i = 0
        while i < n:
            if _item_unreadable(items[i]):
                i += 1
                continue
            j = i
            while j < n and not _item_unreadable(items[j]):
                j += 1
            run_open = open_end or j < n
            sub = Section(sec.tempus, sec.factor, items=items[i:j], review=sec.review,
                          label=sec.label, bare3=sec.bare3)
            vals.update(_read_perfect_run(sub, entries, flags, settings, run_open))
            i = j
        return vals
    return _read_perfect_run(sec, entries, flags, settings, open_end)


def _read_perfect_run(sec: Section, entries, flags, settings: Settings, open_end: bool):
    first_flags: list = []
    vals, filled = _solve_perfect_run(sec, entries, first_flags, settings, open_end, False)
    items = sec.items
    needs_retry = (not filled) and any(
        it.kind == "note" and it.sp == "B" and (nxt := _next_item(items, i)) is not None
        and nxt.kind == "rest" and nxt.sp in SMALL
        for i, it in enumerate(items)
    )
    if needs_retry:
        second_flags: list = []
        vals2, filled2 = _solve_perfect_run(sec, entries, second_flags, settings, open_end, True)
        if vals2:
            flags.extend(second_flags)
            return vals2
    flags.extend(first_flags)
    return vals


def _solve_perfect_run(sec: Section, entries, flags, settings: Settings, open_end: bool, prefer_imperfect_rest: bool):
    items = sec.items
    n = len(items)
    if any(_item_unreadable(it) for it in items):
        return {}, False
    # forward: layers of states (pos, pa_base) -> best cost; keep every edge for the backward pass
    layers = [{(Fr(0), None): Fr(0)}]
    edges = []          # per item: list of (state, choice, new_state, cost)
    for i in range(n):
        nxt_layer: dict = {}
        ed = []
        for st, c in layers[-1].items():
            pos, pa = st
            for ch in _choices(items, i, pos, pa, settings, prefer_imperfect_rest):
                label, v, cost, pa2, rule = ch
                ns = ((pos + v) % P, pa2)
                ed.append((st, ch, ns, cost))
                tot = c + cost
                if ns not in nxt_layer or tot < nxt_layer[ns]:
                    nxt_layer[ns] = tot
        if len(nxt_layer) > 4000:
            raise E.LimitExceeded("This passage has too many possible readings to check.")
        layers.append(nxt_layer)
        edges.append(ed)
    last = _prev_item(items, n)   # last non-dot item
    elastic = last is not None and last.kind == "note" and last.sp in ("L", "Mx")

    def end_cost(st):
        if st[0] == 0 or open_end or elastic:
            return Fr(0)
        return Fr(20)
    back = [dict() for _ in range(n + 1)]
    for st in layers[n]:
        back[n][st] = end_cost(st)
    for i in range(n - 1, -1, -1):
        for st, ch, ns, cost in edges[i]:
            if ns in back[i + 1]:
                v = cost + back[i + 1][ns]
                if st not in back[i] or v < back[i][st]:
                    back[i][st] = v
    start = (Fr(0), None)
    best = back[0].get(start)
    if best is None:
        return {}, False
    # follow the best path
    path = []
    st = start
    for i in range(n):
        cands = [(cost + back[i + 1][ns], ch, ns) for s0, ch, ns, cost in edges[i] if s0 == st and ns in back[i + 1]]
        cands.sort(key=lambda t: (t[0], t[1][0]))
        tot, ch, ns = cands[0]
        path.append(ch)
        st = ns
    if end_cost(st) > 0 or any(ch[2] >= 6 for ch in path if ch[0] == "perfect-level"):
        big = [k for k, it in enumerate(items) if it.kind == "note" and it.sp in ("L", "Mx") and it.colored is not True
               and any(x is not None and x.sp in SMALL for x in (_prev_item(items, k), _next_item(items, k)))]
        if big:
            flags.append(Flag("OUT_OF_PROFILE", "review", [items[k].entry for k in big],
                              "This passage needs a long imperfected by a smaller note (ad partem; Apel pp. 111-112), "
                              "which is outside the late16 profile: not read, for review.", "IM8"))
            return {}, False
    filled = st[0] == 0 or elastic
    if end_cost(st) > 0:
        flags.append(Flag("TOTAL", "review", [it.entry for it in items if it.entry is not None][-1:],
                          f"The values do not fill whole perfections: the passage ends {st[0]} minim(s) into a perfection. "
                          "A symbol may be missing or misread.", "IM9"))
    # ambiguity: any item where a different value fits almost as well
    for i in range(n):
        if items[i].kind == "dot":
            continue
        chosen = path[i][1]
        alts = {}
        for s0, ch, ns, cost in edges[i]:
            if s0 in layers[i] and ns in back[i + 1] and ch[1] != chosen:
                v = layers[i][s0] + cost + back[i + 1][ns]
                if v - best <= MARGIN and (ch[1] not in alts or v < alts[ch[1]][0]):
                    alts[ch[1]] = (v, ch[0])
        if alts:
            flags.append(Flag("AMBIGUOUS", "review", [items[i].entry],
                              f"Another reading fits almost as well here ({', '.join(f'{lbl}: {val}' for val, (c, lbl) in alts.items())}); "
                              "context or the other voices decide (Apel p. 108).", "IM10",
                              [{"entry": items[i].entry, "minims": str(val), "reading": lbl} for val, (c, lbl) in alts.items()]))
    vals: dict[int, Fr] = {}
    for i, ch in enumerate(path):
        it = items[i]
        if it.kind == "dot":
            pv = _prev_item(items, i)
            if ch[0] == "p.a." and pv is not None and pv.entry in vals:
                vals[pv.entry] += ch[1]
            elif ch[0] == "stray":
                flags.append(Flag("STRAY_DOT", "review", [pv.entry] if pv is not None and pv.entry is not None else [],
                                  "A dot that is neither a dot of division nor of addition here."))
            continue
        vals[it.entry] = ch[1]
        if ch[2] >= 6 and ch[0] in ("perfect", "rest", "perfect-level"):
            flags.append(Flag("SYNCOPATION", "note", [it.entry],
                              "A perfect value that does not start a perfection (syncopation): check it.", "IM9"))
    return vals, filled


# ------------------------------------------------------------- the whole voice

def _read(tokens, mensuration, settings: Settings, open_end: bool):
    sections, entries, flags = _parse(tokens, mensuration, settings)
    for si, sec in enumerate(sections):
        ents = [it.entry for it in sec.items if it.entry is not None]
        if sec.review:
            if ents:
                flags.append(Flag("OUT_OF_PROFILE", "review", ents, sec.review.capitalize() + ": not read, for review."))
            continue
        for it in sec.items:
            if it.review and it.entry is not None:
                flags.append(Flag("OUT_OF_PROFILE", "review", [it.entry], it.review[0].upper() + it.review[1:] + ": not read, for review."))
        last_section = si == len(sections) - 1
        if sec.tempus == 3:
            bad = [it for it in sec.items if it.kind == "note" and it.colored is True]
            # black S + black M (minor colour) in a triple section; black B + black S is plain hemiola (CO8)
            minor = [k for k in range(len(bad) - 1)
                     if bad[k].sp == "S" and bad[k + 1].sp == "M" and bad[k + 1].entry == bad[k].entry + 1]
            if minor:
                flags.append(Flag("OUT_OF_PROFILE", "review", [bad[k].entry for k in minor] + [bad[k + 1].entry for k in minor],
                                  "Minor colour in a triple section is outside the late16 profile: not read, for review."))
                continue
            vals = _read_perfect(sec, entries, flags, settings, open_end or not last_section and False or open_end)
            if not vals and any(it.kind in ("note", "rest") and not it.review for it in sec.items):
                if not any(f.code == "OUT_OF_PROFILE" and set(f.entries) & set(ents) for f in flags):
                    flags.append(Flag("NO_READING", "review", ents, "No reading of this triple passage fits: check the symbols."))
        else:
            vals = _read_duple(sec, entries, flags, settings, open_end)
        for e, v in vals.items():
            entries[e]["minims"] = v
            entries[e]["sounding"] = v * sec.factor
    # starts, and plausibility notes
    t = Fr(0)
    for e in entries:
        if e["minims"] is None:
            t = None if t is not None else None
        e["start"] = t
        if t is not None and e["minims"] is not None:
            t = t + e["minims"]
    fus = [k for k, e in enumerate(entries) if e["species"] == "F" and e["kind"] == "note"]
    lone = [k for k in fus if (k - 1 not in fus) and (k + 1 not in fus)]
    if lone:
        flags.append(Flag("LONE_FUSA", "note", lone, "Fusae normally come in pairs (Apel p. 190): check these.", "TS3"))
    return entries, flags


def read_voice(tokens, mensuration: dict | None = None, *, profile: str = "late16", settings: dict | Settings | None = None,
               open_end: bool = False) -> VoiceReading:
    """Read durations for one voice. ``open_end``: the passage may stop inside a perfection."""
    if profile not in PROFILES:
        raise E.UsageError(f"Unknown rhythm profile '{str(profile)[:40]}'.", f"Known: {', '.join(PROFILES)}.")
    st = settings if isinstance(settings, Settings) else Settings.make(settings)
    if not PROFILES[profile]["implemented"]:
        entries, flags = [], []
        try:
            entries, _ = _parse(tokens, mensuration, st)[1:]
        except E.LodovicoError:
            raise
        return VoiceReading(profile, st.to_dict(), entries,
                            [Flag("PROFILE_STUB", "review", list(range(len(entries))),
                                  f"The '{profile}' profile is not built yet: nothing was read, for review.")])
    entries, flags = _read(tokens, mensuration, st, open_end)
    # where a contested setting changes the reading, say so
    for key, options in CHOICES.items():
        for alt in options:
            if alt == getattr(st, key):
                continue
            other = Settings(**{**st.to_dict(), key: alt})
            e2, _ = _read(tokens, mensuration, other, open_end)
            diff = [k for k, (a, b) in enumerate(zip(entries, e2)) if (a["minims"], a["sounding"]) != (b["minims"], b["sounding"])]
            ratios = {b["sounding"] / a["sounding"] for a, b in zip(entries, e2)
                      if a["sounding"] and b["sounding"] is not None}
            if diff and len(ratios) == 1 and len(diff) == sum(1 for a in entries if a["sounding"]) \
                    and all((a["minims"] is None) == (b["minims"] is None) for a, b in zip(entries, e2)):
                r = next(iter(ratios))
                flags.append(Flag("CHOICE_SCALE", "note", [],
                                  f"The setting '{key}' ('{getattr(st, key)}' or '{alt}') only scales the whole voice "
                                  f"(sounding x{r}); it matters only against other voices.", key))
            elif diff:
                flags.append(Flag("CHOICE", "choice", diff,
                                  f"The setting '{key}' decides here: read as '{getattr(st, key)}'; as '{alt}' the values would differ.",
                                  key, [{"entry": k, "setting": f"{key}={alt}",
                                         "minims": None if e2[k]["minims"] is None else str(e2[k]["minims"]),
                                         "sounding": None if e2[k]["sounding"] is None else str(e2[k]["sounding"])}
                                        for k in diff]))
    return VoiceReading(profile, st.to_dict(), entries, flags)

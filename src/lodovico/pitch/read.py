"""Pitches of the notes on one staff: clef, staff position, key signature, source accidentals.

* A C clef on a line makes that line c' (middle C, c4); an F clef makes its line f (f3);
  a G clef, g' (g4). The clef's line is its centre (the line between the C clef's blocks).
* The key signature is the accidentals between the clef and the first note, rest or sign of
  the staff. A flat in the signature holds for that letter in every octave by default
  (setting `signature_octaves`: "all" or "written"). Signature flats come in order (b, e, a...):
  a flat out of order is flagged SIGNATURE_UNLIKELY and does not flatten the next note.
  The bowl of a flat is read from the ink when the page image is available.
* A source accidental stands before the note it belongs to, on the same staff position (one
  step either way allowed), with at most one other symbol in between. It holds for that note
  and, by default, for immediate repetitions of the same pitch (setting `accidental_scope`:
  "repeats" or "note"), until the pitch changes.
* A rest ends that run. The accidental is remembered as suspended: a later note of the same
  pitch marked ``intent`` ``emendation`` takes it up again (the editor extends it). An
  accidental symbol with ``intent`` ``emendation`` supplies an alteration the source does not
  print: it changes the sounding pitch and is not stored as a written accidental. A custos,
  a barline or a staff break does not end the run. Pass ``active`` and ``suspended`` from the
  previous staff to carry them.
* A natural cancels a sharp or a flat, and that cancellation holds for the repeats too.
* A sharp raises the signature pitch by one semitone and a flat lowers it by one. A sharp on
  a note the signature makes flat sounds natural; a flat on a note the signature makes sharp
  sounds natural. Neither is a modern absolute accidental.
* Each source accidental can be **heeded** (it changes the sounding pitch, the default) or
  **unheeded** (kept as written, the sounding pitch follows the signature only). The toggle is
  per accidental (`unheeded`: a set of accidental ids) or for all (`heed_accidentals`), and
  the person's own choice on one accidental (`user_heeded` on the symbol, F in the screens)
  wins over both.
* The owner can also say whether one accidental is part of the key signature
  (`user_key_signature` on the symbol). True: it enters the signature for its letter, even
  when the automatic rules would not. False: it is never part of the signature, and it acts
  as a source accidental on the note that follows, even when it stands before the first
  note. With no choice, the automatic reading is unchanged.
* A staff position the person set on a note, accidental or custos (`user_pos`) wins
  over the measured one; the item says so (`how` = "user"). On a clef, `user_pos` is
  the clef's line (0 = the bottom line) and it wins over the ink. A rest, dot or
  similar sign may carry `user_pos` only as the place it was drawn; that is not a
  pitch and is ignored here.
* A sharp on a note that the signature makes flat makes it natural (the sharp sign served as
  the cancelling sign); a flat on a note the signature leaves natural makes it flat.

Nothing is inferred: no musica ficta. An emendation the person has recorded can extend an
accidental across a rest, or supply one. Notes whose position or clef is doubtful are
flagged, never silently guessed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .. import errors as E
from ..model import pitch_position
from .staffpos import c_clef_line, head_y, staff_position

LETTERS = "cdefgab"
CLEF_REF = {"clef.C": ("c", 4), "clef.F": ("f", 3), "clef.G": ("g", 4)}
ACC = {"accid.flat": "f", "accid.sharp": "s", "accid.natural": "n",
       "accid.dblsharp": "ss", "accid.dblflat": "ff"}
SIGN = ("mensur.", "proport.")


@dataclass(frozen=True)
class PitchSettings:
    signature_octaves: str = "all"          # "all" | "written"
    accidental_scope: str = "repeats"       # "repeats" | "note"
    heed_accidentals: bool = True
    unheeded: frozenset = field(default_factory=frozenset)

    @classmethod
    def make(cls, d) -> "PitchSettings":
        if isinstance(d, PitchSettings):
            return d
        d = dict(d or {})
        bad = set(d) - {"signature_octaves", "accidental_scope", "heed_accidentals", "unheeded"}
        if bad:
            raise E.UsageError(f"Unknown pitch setting(s): {', '.join(sorted(map(str, bad)))[:200]}.")
        if d.get("signature_octaves", "all") not in ("all", "written"):
            raise E.UsageError("signature_octaves must be 'all' or 'written'.")
        if d.get("accidental_scope", "repeats") not in ("repeats", "note"):
            raise E.UsageError("accidental_scope must be 'repeats' or 'note'.")
        if not isinstance(d.get("heed_accidentals", True), bool):
            raise E.UsageError("heed_accidentals must be true or false.")
        u = d.get("unheeded", ())
        if isinstance(u, (str, bytes)) or not hasattr(u, "__iter__"):
            raise E.UsageError("unheeded must be a list of accidental ids.")
        d["unheeded"] = frozenset(str(v) for v in u)
        return cls(**d)


def diatonic(letter: str, octave: int) -> int:
    return octave * 7 + LETTERS.index(letter)


def name(d: int) -> tuple[str, int]:
    return LETTERS[d % 7], d // 7


def read_staff_pitches(symbols: list[dict], line_ys_at, space: float, gray=None, settings=None,
                       clef: dict | None = None, signature: dict | None = None,
                       active: dict | None = None, suspended: dict | None = None) -> dict:
    """symbols: [{"cls", "box", "id"?}] of one staff. line_ys_at(x) -> the 5 line heights (top
    first) at x. clef/signature: carried over from the staff before when this staff has none.
    Returns {"items": [...], "clef", "signature", "flags", "active", "suspended"}. ``active`` is
    the accidental still in force at the end of this staff (None after a rest or a pitch
    change); ``suspended`` is one a rest has put aside, which an emendation may extend.
    Each note item has pname, oct, accid (written), accid_ges (sounding, None = natural)
    and the staff position."""
    st = PitchSettings.make(settings)
    if not (space and space > 1):
        raise E.UsageError("The staff space must be a positive number.")
    order = sorted(range(len(symbols)), key=lambda k: float(symbols[k]["box"][0]) + float(symbols[k]["box"][2]) / 2)
    flags: list[dict] = []
    items: list[dict] = []
    cur_clef = dict(clef) if clef else None
    sig: dict = dict(signature or {})        # diatonic step (or letter) -> "f" / "s"
    sig_open = True                         # still between clef and first note
    sig_flats: list[str] = []               # letters flatted by this staff's own signature, in order
    pending: list[dict] = []                # source accidentals waiting for their note
    active = _take_chain(active)            # accidental still applying to one pitch
    suspended = _take_chain(suspended)      # put aside by a rest; an emendation may extend it

    def _sharp_on_next_note(i, pos, x_end):
        """A sharp after the clef standing right before a note at its own staff position is
        that note's source accidental, not a signature (Iubilemus Cantus m93: a sharp at the
        staff start read as a C-sharp signature for the whole staff and the next)."""
        for k2 in order[i + 1:]:
            s2 = symbols[k2]
            c2 = str(s2.get("cls", ""))
            if c2 in ACC:
                continue
            if not c2.startswith("note."):
                return False
            try:
                bx = [float(v) for v in s2["box"]]
                if bx[0] - x_end > 2.5 * space:
                    return False
                ys2 = list(line_ys_at(bx[0] + bx[2] / 2))
                p2, _ = staff_position(head_y(gray, c2, s2["box"], space, ys2)[0], ys2)
            except (ValueError, KeyError, TypeError):
                return False
            return p2 == pos
        return False

    for i_k, k in enumerate(order):
        s = symbols[k]
        c = str(s.get("cls", ""))
        x, y, w, h = (float(v) for v in s["box"])
        ys = list(line_ys_at(x + w / 2))
        yref, how = head_y(gray, c, s["box"], space, ys)
        try:
            pos, off = staff_position(yref, ys)
        except ValueError:
            flags.append({"code": "NO_STAFF", "symbol": k, "message": "No staff lines at this symbol."})
            continue
        honored = pitch_position(c, s.get("user_pos"))
        if honored is not None and c not in CLEF_REF:
            # the person set this symbol's staff position: it wins over the measurement
            pos, off, how = honored, 0.0, "user"
            yref = ys[4] - honored * (ys[4] - ys[0]) / 8.0
        it = {"symbol": k, "id": s.get("id", f"s{k}"), "cls": c, "pos": pos, "off": round(off, 2), "y": round(yref, 1),
              "how": how}
        if how == "user":
            it["user_pos"] = True
        if c in CLEF_REF and h < 2.0 * space:
            flags.append({"code": "CLEF_TOO_SMALL", "symbol": k,
                          "message": f"A {c[5:]} clef {h / space:.1f} spaces tall is too small for a clef "
                                     "(a clef spans at least two spaces); it was ignored. Check what this sign is."})
            continue
        if c in CLEF_REF:
            if honored is not None:
                # the line the person chose (0 = bottom line). It is not remeasured from the ink.
                pos = honored
                it["pos"], it["off"], it["how"] = pos, 0.0, "user"
                it["y"] = round(ys[4] - pos * (ys[4] - ys[0]) / 8.0, 1)
                it["user_pos"] = True
            elif c in ("clef.C", "clef.F"):
                prev = cur_clef if cur_clef and cur_clef.get("shape") == c[-1] else None
                li, why = c_clef_line(gray, s["box"], ys, space,
                                      prefer=4 - prev["pos"] // 2 if prev and prev.get("pos", 1) % 2 == 0 else None)
                if li is not None:
                    pos, it["pos"], it["how"] = 2 * (4 - li), 2 * (4 - li), why
                else:
                    flags.append({"code": "CLEF_UNSURE", "symbol": k,
                                  "message": f"The clef's line was taken from the middle of its box ({why})."})
            else:
                flags.append({"code": "CLEF_UNSURE", "symbol": k,
                              "message": "G clef lines are taken from the middle of the box; check them."})
            line = pos / 2 + 1
            if pos % 2:
                flags.append({"code": "CLEF_IN_SPACE", "symbol": k,
                              "message": f"The clef's centre is in a space (position {pos}); its line is unsure."})
            cur_clef = {"shape": c[-1], "pos": pos, "line": int(round(line))}
            it["clef"] = cur_clef
            sig, sig_open, sig_flats = {}, True, []
            items.append(it)
            continue
        if c in ACC:
            it["accid"] = ACC[c]
            if isinstance(s.get("user_heeded"), bool):
                it["user_heeded"] = s["user_heeded"]
            if s.get("intent") == "emendation":
                it["editorial"] = True
            # The owner's choice for this one accidental. True means "this is a
            # key signature". False means "this is not". Anything else means
            # follow the automatic reading below.
            owner_sig = s.get("user_key_signature")
            if isinstance(owner_sig, bool):
                it["user_key_signature"] = owner_sig
            if owner_sig is True and cur_clef is not None and c != "accid.natural":
                # Put this accidental into the signature for its letter, even if
                # the automatic rules would have refused it (wrong order, a sharp
                # sitting on the next note, or a sign after the first note).
                d = _step(cur_clef, pos)
                sig[d] = ACC[c]
                if c == "accid.flat":
                    letter = name(d)[0]
                    if letter not in sig_flats:
                        sig_flats.append(letter)
                it["role"] = "signature"
                it["pitch"] = "".join(map(str, name(d)))
            elif owner_sig is False:
                # Never treat it as a signature. It belongs to the note that
                # follows, even when it stands before the first note of the staff.
                it["role"] = "source"
                it["_at"] = (i_k, x + w)
                pending.append(it)
            elif (sig_open and cur_clef is not None and c != "accid.natural"
                    and not (c == "accid.sharp" and _sharp_on_next_note(i_k, pos, x + w))
                    and _flat_in_order(c, _step(cur_clef, pos), sig_flats, flags, k)):
                d = _step(cur_clef, pos)
                sig[d] = ACC[c]
                it["role"] = "signature"
                it["pitch"] = "".join(map(str, name(d)))
            elif sig_open and c == "accid.flat":
                # A flat between the clef and the first note is a signature
                # candidate. If it is not a signature, it must not flatten the
                # next note as though it were a local accidental. The flag from
                # the order check stays, so the owner can see the problem.
                it["role"] = "unlikely"
            else:
                it["role"] = "source"
                it["_at"] = (i_k, x + w)
                pending.append(it)
            items.append(it)
            continue
        if c.startswith("note.") or c.startswith("rest.") or c.startswith(SIGN) or c.startswith("ligature"):
            sig_open = False
        if c.startswith("note."):
            if cur_clef is None:
                it["flag"] = "NO_CLEF"
                flags.append({"code": "NO_CLEF", "symbol": k, "message": "A note before any clef: no pitch given."})
                items.append(it)
                continue
            if off > 0.35:
                flags.append({"code": "POSITION_UNSURE", "symbol": k,
                              "message": f"The note head is between a line and a space ({off:.2f} steps off)."})
                it["unsure"] = True
            d = _step(cur_clef, pos)
            letter, octave = name(d)
            it.update({"pname": letter, "oct": octave, "accid": None})
            # signature
            sounding = None
            sg = sig.get(d) if st.signature_octaves == "written" else next(
                (v for kk, v in sig.items() if kk % 7 == d % 7), None)
            if sg:
                sounding = "f" if sg == "f" else "s"
            # a source accidental just before, on this position
            attached = None
            for a in list(pending):
                # just before: at most 3 signs earlier in reading order and 4 spaces to the left
                # (the symbol's list index is not the reading order: Iubilemus Quintus m60 took a
                # sharp from half a staff before)
                ai, ax = a.get("_at", (i_k, x))
                if abs(a["pos"] - pos) <= 1 and i_k - ai <= 3 and x - ax <= 4 * space and a.get("for") is None:
                    attached = a
                    a["for"] = it["id"]
                    pending.remove(a)
                    break
            repeats = st.accidental_scope == "repeats"
            extend = s.get("intent") == "emendation"
            acc = attached
            if attached is not None:
                suspended = None
            elif repeats and active and active["d"] == d:
                acc = {**active, "_chain": True}
                it["accid_from"] = active["id"]
            elif repeats and suspended and suspended["d"] == d and extend:
                acc = {**suspended, "_chain": True, "editorial": True}
                it["accid_from"] = suspended["id"]
                it["editorial"] = True
                it["extended"] = True
                active = dict(suspended)
                suspended = None
            else:
                acc = None
                if active and active["d"] != d:
                    active = None
                if suspended and suspended["d"] == d and not extend:
                    suspended = None
            if acc is not None:
                editorial = bool(acc.get("editorial"))
                if acc.get("for") == it["id"] and not editorial:
                    it["accid"] = acc["accid"]          # written on this note
                elif editorial:
                    it["editorial"] = True              # supplied by the editor, not printed
                heeded = _resolved_heeded(st, acc)
                it["heeded"] = heeded
                if heeded:
                    sounding = _apply(acc["accid"], sounding)
                it["source_accid"] = acc
                if repeats and attached is not None:
                    active = {"d": d, "accid": acc["accid"], "id": str(acc.get("id") or ""),
                              "heeded": heeded, "editorial": editorial}
                elif not repeats:
                    active = None
            it["accid_ges"] = sounding
            it["d"] = d
            items.append(it)
            continue
        if c.startswith("rest."):
            it["rest"] = c.split(".", 1)[1]          # rests have no pitch; kept in order
            if active is not None:
                suspended = active                    # a rest ends the run; an emendation may extend it
                active = None
            items.append(it)
            continue
        if c == "custos" and cur_clef is not None:
            d = _step(cur_clef, pos)
            it["custos"] = "".join(map(str, name(d)))
            it["d"] = d
        items.append(it)
    for a in pending:
        flags.append({"code": "ORPHAN_ACCIDENTAL", "symbol": a["symbol"],
                      "message": "A source accidental with no note right after it on its position."})
    for it in items:
        it.pop("_at", None)
        a = it.pop("source_accid", None)
        if a is not None:
            it["accid_id"] = a["id"]
    return {"items": items, "clef": cur_clef, "signature": sig, "flags": flags,
            "active": dict(active) if active else None,
            "suspended": dict(suspended) if suspended else None}


FLAT_ORDER = "beadgcf"


def _flat_in_order(c: str, d: int, sig_flats: list, flags: list, k: int) -> bool:
    """A key signature's flats come in a fixed order: B, then E, then A... A flat on another
    letter (or skipping one) is not a signature: on Iubilemus Tenor staff 9 a semiminim at the
    staff start read as a flat made every a an a-flat for two staves. Such a flat is kept as a
    source accidental and flagged. Records the letter in sig_flats when it fits."""
    if c != "accid.flat":
        return True
    letter = name(d)[0]
    if letter in sig_flats or (len(sig_flats) < len(FLAT_ORDER) and letter == FLAT_ORDER[len(sig_flats)]):
        if letter not in sig_flats:
            sig_flats.append(letter)
        return True
    flags.append({"code": "SIGNATURE_UNLIKELY", "symbol": k,
                  "message": f"A flat on {letter} at the staff start would be a key signature out of order "
                             f"(flats go b, e, a...; this staff has {', '.join(sig_flats) or 'none'}); it was read "
                             "as a source accidental. Check what this sign is."})
    return False


def _step(clef: dict, pos: int) -> int:
    letter, octave = CLEF_REF["clef." + clef["shape"]]
    return diatonic(letter, octave) + (pos - clef["pos"])


def _take_chain(v) -> dict | None:
    """The accidental carried from the previous staff, or None if it is not one."""
    if not isinstance(v, dict):
        return None
    d = v.get("d")
    acc = v.get("accid")
    if isinstance(d, bool) or not isinstance(d, int) or acc not in ("s", "f", "n"):
        return None
    return {"d": d, "accid": acc, "id": str(v.get("id") or "")[:80],
            "heeded": bool(v.get("heeded", True)), "editorial": bool(v.get("editorial", False))}


def _resolved_heeded(st: PitchSettings, acc: dict) -> bool:
    if acc.get("_chain"):
        return bool(acc.get("heeded", True))
    heeded = st.heed_accidentals and str(acc.get("id")) not in st.unheeded
    if isinstance(acc.get("user_heeded"), bool):
        heeded = acc["user_heeded"]
    return heeded


_ALTER = {None: 0, "": 0, "n": 0, "s": 1, "f": -1, "ss": 2, "x": 2, "ff": -2}
_FROM_ALTER = {0: None, 1: "s", -1: "f", 2: "ss", -2: "ff"}


def _apply(acc: str, sounding: str | None) -> str | None:
    """Move the sounding pitch by the written sign.

    A sharp raises one semitone from the key-signature pitch, and a flat lowers
    one. A double sharp or double flat moves two. A natural cancels. A sharp on
    a signature flat therefore sounds natural, which is the older practice.
    """
    if acc == "n":
        return None
    if acc in ("s", "f"):
        if acc == "s":
            return None if sounding == "f" else "s"
        return None if sounding == "s" else "f"
    base = _ALTER.get(sounding or "", 0)
    step = _ALTER.get(acc, 0)
    return _FROM_ALTER.get(max(-2, min(2, base + step)))

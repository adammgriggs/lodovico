"""Cut labelled staff strips from the owner's stored 16th- and 17th-century prints.

    python tools/symbols/real_strips.py --src $LODOVICO_PRIVATE_FIXTURES/training --out /tmp/lodovico-real-strips

The scans, transcriptions and project files stay outside git. This tool only
writes strip pictures and token lists into ``--out``, which should also sit
outside the repository. Training then reads that folder with
``train_ctc.py --real-dir``.

What is labelled
----------------
* Sinfonie 1610: the owner's MuseScore transcription of the canto page, split
  across the ten staves that layout finds on the native-resolution scan.
* Gabrieli *Hoc tegitur* 1597: the owner's LilyPond transcription. ``\\sa``
  marks a printed accidental and is kept. ``\\ed``, ``\\rpt`` and the modern
  edition pictures are never used as labels.
* Promptuarii 1617 part books: the same motet, labelled from the matching
  voice, and only on the scans the owner spot-checked as this piece.

How a staff is cut
------------------
The page is left at its native size. Layout may look at a smaller copy to
find the five lines, but the strip itself is sampled from the full-resolution
page (``lodovico.symbols.strips.extract``). Whole pages are not shrunk before
that crop.

A clean validation split is held out by staff, so a staff used to measure
accuracy is never also used to choose the weights.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from fractions import Fraction as Fr
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lodovico import layout  # noqa: E402
from lodovico.editions.mensural import NAME, spell  # noqa: E402
from lodovico.editions.mscx import read_edition  # noqa: E402
from lodovico.symbols.agnostic import token_for  # noqa: E402
from lodovico.symbols.strips import extract  # noqa: E402

# Printed 1617 scans the owner named as this motet. Neighbour scans stay out.
SPOT_1617 = {
    "C": ("C-scan00012.jpg", "C-scan00013.jpg"),
    "A": ("A-scan00180.jpg", "A-scan00181.jpg"),
    "B": ("B-scan00518.jpg",),
    "5": ("5-scan00684.jpg", "5-scan00686.jpg"),
}

# LilyPond voices of Hoc tegitur, in the usual part-book order.
VOICE_OF_PART = {
    "C": "PartPOneVoiceOne",
    "A": "PartPTwoVoiceOne",
    "T": "PartPThreeVoiceOne",
    "B": "PartPFourVoiceOne",
    "5": "PartPFiveVoiceOne",
    "6": "PartPSixVoiceOne",
    "7": "PartPSevenVoiceOne",
    "8": "PartPEightVoiceOne",
}

DUR_MINIM_HALF = {  # MuseScore value when the half note is the minim
    Fr(2): "note.breve",  # placeholder replaced below
}
NOTE_OF = {
    "maxima": "note.maxima", "longa": "note.longa", "brevis": "note.brevis",
    "semibrevis": "note.semibrevis", "minima": "note.minima",
    "semiminima": "note.semiminima", "fusa": "note.fusa", "semifusa": "note.semifusa",
}
REST_OF = {
    "maxima": "rest.maxima", "longa": "rest.longa.imperfecta", "brevis": "rest.brevis",
    "semibrevis": "rest.semibrevis", "minima": "rest.minima",
    "semiminima": "rest.semiminima", "fusa": "rest.fusa",
}
LETTERS = "cdefgab"
# Diatonic steps from c0. Used to turn a pitch and a clef into a staff position.
STEP = {ch: i for i, ch in enumerate(LETTERS)}


def _diatonic(letter: str, octave: int) -> int:
    return int(octave) * 7 + STEP[letter.lower()]


def staff_pos(letter: str, octave: int, clef: tuple[str, int]) -> int:
    """Staff position of a pitch. Position 0 is the bottom line; 2 is the G line."""
    shape, line = clef
    # Clef line as a staff position: line 1 is the bottom line (pos 0).
    clef_pos = 2 * (int(line) - 1)
    if shape == "G":
        ref = _diatonic("g", 4)
    elif shape == "F":
        ref = _diatonic("f", 3)
    else:
        ref = _diatonic("c", 4)
    return int(clef_pos + (_diatonic(letter, octave) - ref))


def _gray(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("L"))


def _staves(gray: np.ndarray):
    res = layout.analyse(gray, deadline_s=90.0)
    return list(res.staves)


def _clef_from_staff(gray, staff, default=("G", 2)) -> tuple[str, int]:
    """Guess the opening clef from the left of the staff. Falls back to ``default``."""
    try:
        from lodovico.symbols import detector
        from lodovico.symbols.classes import CLASSES
        sess, _ = detector.load()
        strip = extract(gray, staff)
        dets = detector.run_strip(sess, strip.image, 0.25)
        left = sorted(dets, key=lambda d: d[2])
        for c, _sc, x, y, w, h in left[:8]:
            name = CLASSES[c]
            if name == "clef.G":
                return ("G", 2)
            if name == "clef.F":
                # F clef on the second line from the top is F3 (staff position 4).
                return ("F", 3)
            if name == "clef.C":
                # Most of these prints put the C clef on the middle line.
                return ("C", 3)
    except Exception:
        pass
    return default


def _events_to_tokens(events, clef, *, printed_accid_only: bool, minim_is: Fr) -> list[str]:
    """Turn edition events into agnostic tokens (shape and staff position)."""
    tokens: list[str] = []
    shape, line = clef
    tokens.append(token_for({"G": "clef.G", "F": "clef.F", "C": "clef.C"}[shape], 2 * (line - 1)))
    i = 0
    while i < len(events):
        e = events[i]
        if e.kind == "rest":
            dur = e.dur / minim_is
            name = NAME.get(dur, (None, False))[0]
            if e.measure_rest and dur >= 4:
                name = "brevis" if dur < 8 else "longa"
            cls = REST_OF.get(name or "", "rest.semibrevis")
            tok = token_for(cls, 4)
            if tok:
                tokens.append(tok)
            i += 1
            continue
        # merge ties of the same pitch
        chain = [e]
        while chain[-1].tie_next and i + len(chain) < len(events):
            nx = events[i + len(chain)]
            if nx.kind != "note" or nx.pitch != e.pitch:
                break
            chain.append(nx)
        total = sum((c.dur for c in chain), Fr(0)) / minim_is
        i += len(chain)
        name, dotted = NAME.get(total, (None, False))
        if name is None:
            name = NAME.get(chain[0].dur / minim_is, ("semibrevis", False))[0]
        letter, octave, alter = spell(e.pitch, e.tpc if e.tpc is not None else 14)
        pos = staff_pos(letter, octave, clef)
        tags = [t for t in (e.tags or []) if t]
        printed = False
        if printed_accid_only:
            printed = "\\sa" in tags
        else:
            # Only an accidental sign actually written in MuseScore is labelled.
            # A sharpened or flattened pitch may instead come from a key signature
            # or from an earlier accidental, and must not create a new printed sign.
            printed = bool(e.accid) and not any(t in ("\\ed", "\\rpt") for t in tags)
        if printed:
            acc = e.accid or ({1: "s", -1: "f", 0: "n", 2: "x", -2: "ff"}.get(alter))
            cls = {"s": "accid.sharp", "f": "accid.flat", "n": "accid.natural",
                   "x": "accid.sharp", "ff": "accid.flat"}.get(acc or "")
            if cls:
                tok = token_for(cls, pos)
                if tok:
                    tokens.append(tok)
        cls = NOTE_OF.get(name, "note.semibrevis")
        if e.color and cls in ("note.brevis", "note.semibrevis", "note.minima", "note.longa"):
            cls = cls + ".colored"
        tok = token_for(cls, pos)
        if tok:
            tokens.append(tok)
        if dotted:
            tok = token_for("dot", pos if pos % 2 else pos + 1)
            if tok:
                tokens.append(tok)
    return [t for t in tokens if t]


def _staff_weights(gray, staves) -> list[int]:
    """How many signs the box detector sees on each staff. Used only to split a voice.

    The detector's names are not trusted as labels. Its count is a rough guide
    to how full each staff is, which is better than giving every staff the same
    number of tokens.
    """
    weights = []
    try:
        from lodovico.symbols import detector
        sess, _ = detector.load()
        for st in staves:
            strip = extract(gray, st)
            dets = detector.run_strip(sess, strip.image, 0.25)
            weights.append(max(1, len(dets)))
    except Exception:
        weights = [1] * len(staves)
    return weights


def _staff_weights_packed(packed) -> list[int]:
    weights = []
    try:
        from lodovico.symbols import detector
        sess, _ = detector.load()
        for _page, gray, st in packed:
            strip = extract(gray, st)
            dets = detector.run_strip(sess, strip.image, 0.25)
            weights.append(max(1, len(dets)))
    except Exception:
        weights = [1] * len(packed)
    return weights


def _split_tokens(tokens: list[str], n_staves: int, weights: list[int] | None = None) -> list[list[str]]:
    """Share a voice's tokens across its staves, keeping the opening clef on each staff."""
    if n_staves <= 0:
        return []
    body = tokens[1:] if tokens and tokens[0].startswith("clef.") else list(tokens)
    clef = tokens[0] if tokens and tokens[0].startswith("clef.") else None
    if not body:
        return [[clef] if clef else [] for _ in range(n_staves)]
    if not weights or len(weights) != n_staves or sum(weights) <= 0:
        weights = [1] * n_staves
    total_w = float(sum(weights))
    raw = [len(body) * (w / total_w) for w in weights]
    sizes = [max(1, int(round(v))) for v in raw]
    # Fix rounding so the sizes add up to the number of body tokens.
    while sum(sizes) > len(body) and max(sizes) > 1:
        sizes[sizes.index(max(sizes))] -= 1
    while sum(sizes) < len(body):
        sizes[sizes.index(min(sizes))] += 1
    out, k = [], 0
    for i, n in enumerate(sizes):
        chunk = body[k:k + n] if i < n_staves - 1 else body[k:]
        k += len(chunk)
        staff = ([clef] if clef else []) + chunk
        out.append(staff)
    return out


def _write_strip(out: Path, split: str, key: str, image: np.ndarray, tokens: list[str]) -> dict:
    dest = out / split
    dest.mkdir(parents=True, exist_ok=True)
    png = dest / f"{key}.png"
    Image.fromarray(image).save(png)
    rec = {"id": key, "split": split, "file": str(png.relative_to(out)), "tokens": tokens,
           "width": int(image.shape[1]), "height": int(image.shape[0])}
    (dest / f"{key}.json").write_text(json.dumps(rec), encoding="utf-8")
    return rec


# ------------------------------------------------------------------ LilyPond (Hoc tegitur)

_LY_NOTE = re.compile(
    r"(?P<pitch>[a-g](?:is|es)?[,']*)(?P<dur>\\longa|\\breve|\\maxima|\d+\.*)?"
    r"|(?P<rest>r|R1)(?P<rdur>\*\d+|\\longa|\\breve|\d+)?"
    r"|(?P<sa>\\sa)|(?P<rpt>\\rpt)|(?P<ed>\\ed)"
)


def _ly_octave(pitch: str, prev: tuple[str, int] | None, relative: tuple[str, int]) -> tuple[str, int]:
    raw = pitch
    letter = raw[0]
    rest = raw[1:]
    acc = ""
    if rest.startswith("is"):
        acc, rest = "s", rest[2:]
    elif rest.startswith("es"):
        acc, rest = "f", rest[2:]
    marks = rest
    if prev is None:
        octave = relative[1]
        # relative start pitch already includes its octave marks
        base_letter, base_oct = relative
        # choose the octave that puts this letter closest to the relative start
        best = None
        for octv in range(base_oct - 1, base_oct + 2):
            dist = abs(_diatonic(letter, octv) - _diatonic(base_letter, base_oct))
            if best is None or dist < best[0]:
                best = (dist, octv)
        octave = best[1]
    else:
        prev_letter, prev_oct = prev
        best = None
        for octv in range(prev_oct - 1, prev_oct + 2):
            dist = abs(_diatonic(letter, octv) - _diatonic(prev_letter, prev_oct))
            if best is None or dist < best[0] or (dist == best[0] and octv == prev_oct):
                best = (dist, octv)
        octave = best[1]
    octave += marks.count("'") - marks.count(",")
    return letter, octave, acc


def parse_ly_voice(text: str, voice: str) -> list[dict]:
    """Read one Hoc tegitur voice. Only ``\\sa`` accidentals are marked printed."""
    m = re.search(rf"{voice}\s*=\s*\\relative\s+([a-g][,']*)\s*\{{", text)
    if not m:
        return []
    rel_raw = m.group(1)
    rel_letter = rel_raw[0]
    rel_oct = 3 + rel_raw.count("'") - rel_raw.count(",")
    start = m.end()
    # take until the matching closing brace of this voice
    depth, i = 1, start
    while i < len(text) and depth:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
        i += 1
    body = text[start:i - 1]
    # Prefer the parts tag (what the print shows) over the modern score tag.
    body = re.sub(r"\\tag\s+#'score\s*\{(?:[^{}]|\{[^{}]*\})*\}", " ", body)
    body = re.sub(r"\\tag\s+#\'\(parts midi\)\s*\{", " ", body)
    body = body.replace("}", " ")
    events = []
    pending_sa = False
    prev = None
    last_dur = Fr(1)  # LilyPond default: quarter? In this file notes carry durations.
    # This transcription writes 1 = semibreve (whole), so the minim is the half note
    # in LilyPond counts: 1 -> 2 minims.
    dur_map = {"1": Fr(2), "2": Fr(1), "4": Fr(1, 2), "8": Fr(1, 4), "16": Fr(1, 8),
               "\\breve": Fr(4), "\\longa": Fr(8), "\\maxima": Fr(16)}
    pos = 0
    while pos < len(body):
        if body[pos] in " \t\n~|":
            pos += 1
            continue
        if body.startswith("\\sa", pos):
            pending_sa = True
            pos += 3
            continue
        if body.startswith("\\rpt", pos) or body.startswith("\\ed", pos):
            # Implied or editorial accidentals are not printed. Skip the tag;
            # the following note is kept without a written accidental.
            pos += 4 if body.startswith("\\rpt", pos) else 3
            continue
        if body.startswith("\\alternative", pos) or body.startswith("\\repeat", pos):
            # keep the notes inside; skip the command word
            pos += 1
            while pos < len(body) and body[pos] not in " {":
                pos += 1
            continue
        if body[pos] in "{}":
            pos += 1
            continue
        if body.startswith("R1", pos):
            pos += 2
            mult = 1
            if pos < len(body) and body[pos] == "*":
                pos += 1
                n = ""
                while pos < len(body) and body[pos].isdigit():
                    n += body[pos]
                    pos += 1
                mult = int(n or 1)
            for _ in range(mult):
                events.append({"kind": "rest", "minims": Fr(2), "printed": False})
            continue
        if body[pos] == "r":
            pos += 1
            d = last_dur
            if body.startswith("\\longa", pos):
                d, pos = Fr(8), pos + 6
            elif body.startswith("\\breve", pos):
                d, pos = Fr(4), pos + 6
            else:
                n = ""
                while pos < len(body) and (body[pos].isdigit() or body[pos] == "."):
                    n += body[pos]
                    pos += 1
                if n:
                    dots = n.count(".")
                    d = dur_map.get(n.replace(".", ""), last_dur)
                    if dots:
                        d = d * (2 - Fr(1, 2 ** dots))
                    last_dur = dur_map.get(n.replace(".", ""), last_dur)
            events.append({"kind": "rest", "minims": d, "printed": False})
            continue
        mnote = re.match(r"[a-g](?:is|es)?[,']*", body[pos:])
        if not mnote:
            pos += 1
            continue
        pitch = mnote.group(0)
        pos += len(pitch)
        letter, octave, acc = _ly_octave(pitch, prev, (rel_letter, rel_oct))
        prev = (letter, octave)
        d = last_dur
        dotted = False
        if body.startswith("\\longa", pos):
            d, pos = Fr(8), pos + 6
        elif body.startswith("\\breve", pos):
            d, pos = Fr(4), pos + 6
        elif body.startswith("\\maxima", pos):
            d, pos = Fr(16), pos + 7
        else:
            n = ""
            while pos < len(body) and (body[pos].isdigit() or body[pos] == "."):
                n += body[pos]
                pos += 1
            if n:
                dots = n.count(".")
                d = dur_map.get(n.replace(".", ""), last_dur)
                last_dur = d
                if dots:
                    dotted = True
                    d = d * (2 - Fr(1, 2 ** dots))
        events.append({"kind": "note", "letter": letter, "octave": octave, "acc": acc,
                       "minims": d, "dotted": dotted, "printed": pending_sa, "tie": False})
        pending_sa = False
        if pos < len(body) and body[pos] == "~":
            events[-1]["tie"] = True
            pos += 1
    # merge ties
    merged = []
    for ev in events:
        if (merged and ev["kind"] == "note" and merged[-1]["kind"] == "note" and merged[-1].get("tie")
                and merged[-1]["letter"] == ev["letter"] and merged[-1]["octave"] == ev["octave"]):
            merged[-1]["minims"] += ev["minims"]
            merged[-1]["tie"] = ev.get("tie", False)
            merged[-1]["printed"] = merged[-1]["printed"] or ev["printed"]
        else:
            merged.append(ev)
    return merged


def _ly_tokens(events: list[dict], clef: tuple[str, int]) -> list[str]:
    tokens = [token_for({"G": "clef.G", "F": "clef.F", "C": "clef.C"}[clef[0]], 2 * (clef[1] - 1))]
    name_of = {Fr(16): "maxima", Fr(8): "longa", Fr(4): "brevis", Fr(2): "semibrevis",
               Fr(1): "minima", Fr(1, 2): "semiminima", Fr(1, 4): "fusa", Fr(1, 8): "semifusa"}
    for ev in events:
        if ev["kind"] == "rest":
            name = name_of.get(ev["minims"], "semibrevis")
            tok = token_for(REST_OF.get(name, "rest.semibrevis"), 4)
            if tok:
                tokens.append(tok)
            continue
        pos = staff_pos(ev["letter"], ev["octave"], clef)
        if ev.get("printed") and ev.get("acc"):
            cls = {"s": "accid.sharp", "f": "accid.flat"}.get(ev["acc"])
            if cls:
                tok = token_for(cls, pos)
                if tok:
                    tokens.append(tok)
        # LilyPond writes the accidental in the pitch name (fis, bes). Without
        # \sa that spelling is the edition's sounding pitch, not a printed sign.
        dur = ev["minims"]
        dotted = False
        if dur not in name_of:
            # dotted value
            for base, name in name_of.items():
                if dur == base * Fr(3, 2):
                    dur, dotted = base, True
                    break
        name = name_of.get(dur, "semibrevis")
        tok = token_for(NOTE_OF.get(name, "note.semibrevis"), pos)
        if tok:
            tokens.append(tok)
        if dotted or ev.get("dotted"):
            tok = token_for("dot", pos if pos % 2 else pos + 1)
            if tok:
                tokens.append(tok)
    return [t for t in tokens if t]


def _hold_out(n: int, every: int = 5) -> set[int]:
    """Hold out every fifth staff, and always the last one, for validation."""
    held = {i for i in range(n) if i % every == every - 1}
    if n:
        held.add(n - 1)
    if n >= 2:
        held.add(0)  # opening staff of a page is a different picture (clef, custos)
        held.discard(0)  # keep opening staves in train: they carry the clef
    return held


def extract_sinfonie(src: Path, out: Path) -> list[dict]:
    page = src / "sinfonie-1610" / "p13-canto-primo-coro-la-padovana.jpg"
    mscz = src / "sinfonie-1610" / "owner-manual-transcription.mscz"
    if not page.is_file() or not mscz.is_file():
        return []
    gray = _gray(page)
    staves = _staves(gray)
    ed = read_edition(mscz)
    staff_ed = next(iter(ed.staves.values()))
    clef = ("G", 2)
    tokens = _events_to_tokens(staff_ed["events"], clef, printed_accid_only=False, minim_is=Fr(1, 2))
    chunks = _split_tokens(tokens, len(staves), _staff_weights(gray, staves))
    held = _hold_out(len(staves))
    rows = []
    for i, st in enumerate(staves):
        strip = extract(gray, st)  # native page, not a shrunken copy
        split = "val" if i in held else "train"
        rows.append(_write_strip(out, split, f"sinfonie-p13-s{i+1:02d}", strip.image, chunks[i]))
    return rows


def extract_gabrieli_1597(src: Path, out: Path) -> list[dict]:
    folder = src / "gabrieli-hoc-tegitur"
    ly_path = folder / "hoc-tegitur-transcription.ly"
    if not ly_path.is_file():
        return []
    text = ly_path.read_text(encoding="utf-8")
    pages = [folder / f"sc-{i:02d}.png" for i in range(1, 12)]
    pages = [p for p in pages if p.is_file()]
    # Map pages to voices by the opening clef: F-clef pages are the bass voices.
    voices_c = ["PartPOneVoiceOne", "PartPTwoVoiceOne", "PartPThreeVoiceOne",
                "PartPFiveVoiceOne", "PartPSixVoiceOne", "PartPSevenVoiceOne"]
    voices_f = ["PartPFourVoiceOne", "PartPEightVoiceOne"]
    used_c = used_f = 0
    rows = []
    for pi, page in enumerate(pages):
        gray = _gray(page)
        staves = _staves(gray)
        if not staves:
            continue
        clef = _clef_from_staff(gray, staves[0], default=("C", 3))
        if clef[0] == "F":
            voice = voices_f[used_f % len(voices_f)]
            used_f += 1
        else:
            voice = voices_c[used_c % len(voices_c)]
            used_c += 1
        events = parse_ly_voice(text, voice)
        tokens = _ly_tokens(events, clef)
        chunks = _split_tokens(tokens, len(staves), _staff_weights(gray, staves))
        held = _hold_out(len(staves))
        # The last 1597 page is entirely validation, so a whole page stays unseen.
        page_val = pi == len(pages) - 1
        for i, st in enumerate(staves):
            strip = extract(gray, st)
            split = "val" if page_val or i in held else "train"
            rows.append(_write_strip(out, split, f"g1597-{page.stem}-s{i+1:02d}", strip.image, chunks[i]))
    return rows


def extract_gabrieli_1617(src: Path, out: Path) -> list[dict]:
    folder = src / "gabrieli-hoc-tegitur"
    ly_path = folder / "hoc-tegitur-transcription.ly"
    scans = folder / "promptuarii-1617"
    if not ly_path.is_file() or not scans.is_dir():
        return []
    text = ly_path.read_text(encoding="utf-8")
    rows = []
    for part, names in SPOT_1617.items():
        voice = VOICE_OF_PART[part]
        events = parse_ly_voice(text, voice)
        pages = [scans / n for n in names if (scans / n).is_file()]
        if not pages:
            continue
        # Read every staff of this part, then split the voice across all of them.
        packed = []
        for page in pages:
            gray = _gray(page)
            for st in _staves(gray):
                packed.append((page, gray, st))
        if not packed:
            continue
        clef = _clef_from_staff(packed[0][1], packed[0][2], default=("C", 3) if part != "B" else ("F", 3))
        tokens = _ly_tokens(events, clef)
        chunks = _split_tokens(tokens, len(packed), _staff_weights_packed(packed))
        held = _hold_out(len(packed))
        for i, ((page, gray, st), chunk) in enumerate(zip(packed, chunks)):
            strip = extract(gray, st)
            split = "val" if i in held else "train"
            key = f"g1617-{part}-{page.stem}-s{i+1:02d}"
            rows.append(_write_strip(out, split, key, strip.image, chunk))
    return rows


def main() -> None:
    p = argparse.ArgumentParser(description="Cut labelled staff strips from stored print scans")
    p.add_argument("--src", type=Path, default=Path("$LODOVICO_PRIVATE_FIXTURES/training"))
    p.add_argument("--out", type=Path, default=Path("/tmp/lodovico-real-strips"))
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    rows += extract_sinfonie(args.src, args.out)
    rows += extract_gabrieli_1597(args.src, args.out)
    rows += extract_gabrieli_1617(args.src, args.out)
    summary = {
        "n": len(rows),
        "train": sum(1 for r in rows if r["split"] == "train"),
        "val": sum(1 for r in rows if r["split"] == "val"),
        "sources": sorted({r["id"].split("-")[0] for r in rows}),
        "note": "Strips and labels stay outside git. Only this summary may be quoted.",
    }
    (args.out / "INDEX.json").write_text(json.dumps({"summary": summary, "items": rows}, indent=1),
                                         encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()

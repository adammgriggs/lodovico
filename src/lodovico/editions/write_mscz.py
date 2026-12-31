"""Write a MuseScore 3.6.2 score from the shared musical meaning.

This module is a translator. ``meaning.from_voice`` decides dotted values,
accidentals, which clefs and key signatures actually change, ligature groups
and figured-bass entries. The writer then turns that structure into the small
MuseScore 3.02 subset that MuseScore 3.6.2 opens.

A minim is written as a half note (the usual 1:2 reduction). Breves, longs and
maximas stay ``breve``, ``long`` and ``maxima``. Accidentals that are not in
the key signature are coloured with ``ACCIDENTAL_OUTSIDE_KEY_COLOUR`` (red by
default) so an editor can see them. Ligatures get a MuseScore bracket and, for
now, ``\\ligOn`` / ``\\ligOff`` staff texts as well.
"""
from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from fractions import Fraction as Fr
from pathlib import Path
from xml.sax.saxutils import escape

from .. import __version__, errors as E
from ..fsio import check_path_text, fsync_dir, sanitize_filename
from ..meaning import from_voice, metadata_from_project
from ..model import pitch_position
from ..rhythm.signs import mscz_time

MSCX_VERSION = "3.02"
PROGRAM_VERSION = "3.6.2"
DIVISION = 480

# Later screens can offer a different colour; exporters read this one constant.
ACCIDENTAL_OUTSIDE_KEY_COLOUR = (255, 0, 0, 255)

DUR_TYPE = {
    "maxima": "maxima", "longa": "long", "brevis": "breve",
    "semibrevis": "whole", "minima": "half", "semiminima": "quarter",
    "fusa": "eighth", "semifusa": "16th",
}
DUR_WHOLES = {
    "maxima": Fr(8), "longa": Fr(4), "brevis": Fr(2),
    "semibrevis": Fr(1), "minima": Fr(1, 2), "semiminima": Fr(1, 4),
    "fusa": Fr(1, 8), "semifusa": Fr(1, 16),
}
DUR_TYPE.update({"long": "long", "breve": "breve", "whole": "whole", "half": "half",
                 "quarter": "quarter", "eighth": "eighth", "16th": "16th"})
DUR_WHOLES.update({"long": Fr(4), "breve": Fr(2), "whole": Fr(1), "half": Fr(1, 2),
                   "quarter": Fr(1, 4), "eighth": Fr(1, 8), "16th": Fr(1, 16)})

CLEF_TYPE = {
    ("G", 2): "G", ("G", 1): "G8vb", ("G", 3): "G",
    ("F", 4): "F", ("F", 3): "F8va", ("F", 5): "F15mb",
    ("C", 1): "C1", ("C", 2): "C2", ("C", 3): "C3", ("C", 4): "C4", ("C", 5): "C5",
}
TIME_FROM_MENSUR = {
    "C": (2, 1), "C|": (2, 1), "Cr": (2, 1),
    "O": (3, 1), "O|": (3, 1),
    "C.": (6, 2), "O.": (9, 2),
}
STEPS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
TPC0 = {"c": 14, "d": 16, "e": 18, "f": 13, "g": 15, "a": 17, "b": 19}
ALTER = {None: 0, "": 0, "n": 0, "s": 1, "f": -1, "x": 2, "ff": -2, "ss": 2}
ACC_SUB = {"s": "accidentalSharp", "f": "accidentalFlat", "n": "accidentalNatural",
           "x": "accidentalDoubleSharp", "ss": "accidentalDoubleSharp", "ff": "accidentalDoubleFlat"}
FLAT_ORDER = "beadgcf"
SHARP_ORDER = "fcgdaeb"
MAX_EVENTS = 50_000
MAX_TITLE = 300

# MuseScore 3 figured-bass suffix numbers: 1 sharp, 2 flat, 3 natural.
_FB_SUFFIX = {"#": "1", "s": "1", "b": "2", "f": "2", "n": "3"}


@dataclass
class ExportReport:
    """What was written, and anything that could not be represented."""
    path: str
    notes: int = 0
    rests: int = 0
    measures: int = 0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"path": self.path, "notes": self.notes, "rests": self.rests,
                "measures": self.measures, "warnings": self.warnings[:50]}


def _xml(s) -> str:
    return escape(str(s or ""), {"'": "&apos;", '"': "&quot;"})


def _midi_tpc(pname: str, oct_: int, alter: int) -> tuple[int, int]:
    p = (pname or "c").lower()[:1]
    if p not in STEPS:
        raise E.UsageError(f"A note has an unknown pitch letter '{pname}'.")
    try:
        oct_ = int(oct_)
    except (TypeError, ValueError):
        raise E.UsageError("A note has an unreadable octave.") from None
    midi = 12 + oct_ * 12 + STEPS[p] + int(alter)
    tpc = TPC0[p] + int(alter) * 7
    if not (0 <= midi <= 127) or not (-1 <= tpc <= 33):
        raise E.UsageError(f"A note is out of range ({pname}{oct_}).")
    return midi, tpc


def _key_accidental(signature: dict) -> int:
    """MuseScore KeySig ``accidental``: +N sharps or -N flats."""
    if not signature:
        return 0
    letters: dict[str, str] = {}
    for k, v in signature.items():
        if v not in ("f", "s"):
            continue
        if isinstance(k, str) and k.lower() in STEPS and not k.lstrip("-").isdigit():
            letter = k.lower()
        else:
            try:
                letter = "cdefgab"[int(k) % 7]
            except (TypeError, ValueError):
                continue
        letters[letter] = v
    if not letters:
        return 0
    kinds = set(letters.values())
    if kinds == {"f", "s"}:
        return 0
    if kinds == {"f"}:
        n = 0
        for let in FLAT_ORDER:
            if letters.get(let) != "f":
                break
            n += 1
        return -n
    n = 0
    for let in SHARP_ORDER:
        if letters.get(let) != "s":
            break
        n += 1
    return n


def _signature_letters(signature: dict) -> dict[str, str]:
    letters: dict[str, str] = {}
    for k, v in (signature or {}).items():
        if v not in ("f", "s"):
            continue
        if isinstance(k, str) and k.lower() in STEPS and not str(k).lstrip("-").isdigit():
            letters[k.lower()] = v
        else:
            try:
                letters["cdefgab"[int(k) % 7]] = v
            except (TypeError, ValueError):
                continue
    return letters


def _time(voice: dict) -> tuple[int, int, str]:
    mens = voice.get("mensuration") or {}
    sign = mens.get("sign") if isinstance(mens, dict) else None
    proport = mens.get("proport") if isinstance(mens, dict) else None
    for ev in (e for s in voice.get("staves") or [] for e in s.get("events") or []):
        if ev.get("kind") == "mensur" and ev.get("sign"):
            sign = ev["sign"]
            proport = ev.get("proport") or proport
            break
    if sign not in TIME_FROM_MENSUR and sign not in ("Cr|",):
        sign = sign or "C"
    return mscz_time(sign, proport if isinstance(proport, str) else None)


def _duration(ev: dict) -> tuple[str, int, Fr]:
    """(durationType, dots, length in whole notes) from the meaning-layer event."""
    name = ev.get("dur") or ""
    typ = DUR_TYPE.get(name)
    base = DUR_WHOLES.get(name)
    dots = 0
    if typ is None or base is None:
        m = ev.get("minims")
        if m is None:
            raise E.UsageError(f"A {ev.get('kind', 'event')} has no duration.")
        m = Fr(m)
        wholes = m / 2
        for nm, wh in (("maxima", Fr(8)), ("longa", Fr(4)), ("brevis", Fr(2)), ("semibrevis", Fr(1)),
                       ("minima", Fr(1, 2)), ("semiminima", Fr(1, 4)), ("fusa", Fr(1, 8)), ("semifusa", Fr(1, 16))):
            if wholes == wh:
                typ, base, dots = DUR_TYPE[nm], wh, 0
                break
            if wholes == wh * Fr(3, 2):
                typ, base, dots = DUR_TYPE[nm], wh, 1
                break
        else:
            raise E.UsageError(f"A {ev.get('kind', 'event')} has a duration that MuseScore cannot write ({m} minims).")
        return typ, dots, base * (2 - Fr(1, 2 ** dots))
    length = base
    m = ev.get("minims")
    if m is not None:
        wholes = Fr(m) / 2
        if wholes == base * Fr(3, 2):
            dots, length = 1, base * Fr(3, 2)
        elif wholes == base:
            length = base
        elif wholes != base:
            for d in (0, 1, 2):
                cand = base * (2 - Fr(1, 2 ** d))
                if wholes == cand:
                    dots, length = d, cand
                    break
    extra = int(ev.get("_follow_dots") or 0)
    if extra and dots == 0 and ev.get("_duple") and length == base:
        extra = min(extra, 2)
        dots = extra
        length = base * (2 - Fr(1, 2 ** extra))
    return typ, dots, length


def _first_clef(events: list[dict]) -> tuple[str, int] | None:
    for ev in events:
        if ev.get("kind") == "clef" and ev.get("shape") and ev.get("_clef_changed", True):
            try:
                return str(ev["shape"]), int(ev.get("line") or 0)
            except (TypeError, ValueError):
                return str(ev["shape"]), 0
    return None


def _colour_xml() -> str:
    r, g, b, a = ACCIDENTAL_OUTSIDE_KEY_COLOUR
    return f'                <color r="{r}" g="{g}" b="{b}" a="{a}"/>\n'


def _accidental_outside_key(printed: str | None, pname: str, signature: dict) -> bool:
    if printed not in ACC_SUB:
        return False
    key = _signature_letters(signature).get((pname or "c").lower()[:1])
    return printed != key


def _figured_bass_xml(entries: list) -> str:
    if not entries:
        return ""
    parts = []
    for entry in entries:
        figures = entry.get("figures") if isinstance(entry, dict) else getattr(entry, "figures", None)
        if not figures:
            continue
        ticks = 0
        offset = entry.get("offset") if isinstance(entry, dict) else getattr(entry, "offset", 0)
        try:
            ticks = int(Fr(offset) * DIVISION * 4)  # offset in whole notes -> ticks
        except (TypeError, ValueError):
            ticks = 0
        items = []
        for fig in figures:
            if not isinstance(fig, dict):
                fig = getattr(fig, "__dict__", {}) or {}
            digit = str(fig.get("digit") or "")
            acc = str(fig.get("accidental") or "")
            slash = bool(fig.get("slash"))
            dash = bool(fig.get("continue_dash"))
            item = ["              <FiguredBassItem>"]
            if digit:
                item.append(f"                <digit>{_xml(digit)}</digit>")
            if acc:
                item.append(f"                <suffix>{_FB_SUFFIX.get(acc, '1')}</suffix>")
            if slash:
                item.append("                <digit>6</digit>" if not digit else "")
                item.append("                <parentheses>0</parentheses>")
            if dash:
                item.append("                <continuationLine>1</continuationLine>")
            item.append("                </FiguredBassItem>")
            items.append("\n".join(x for x in item if x))
        if items:
            parts.append(
                "          <FiguredBass>\n"
                f"            <ticks>{ticks}</ticks>\n"
                + "\n".join(items) + "\n"
                "            <onNote>1</onNote>\n"
                "            </FiguredBass>"
            )
    return "\n".join(parts)


def write_mscx(voice: dict, *, title: str = "", label: str = "Voice", composer: str = "",
               metadata=None) -> tuple[bytes, ExportReport]:
    """Return the ``.mscx`` bytes (MuseScore 3.02) and a short report."""
    if not isinstance(voice, dict) or not voice.get("staves"):
        raise E.UsageError("There is no voice to export.", "Read a page first (find staves and symbols).")
    meaning = from_voice(voice, metadata=metadata)
    events = meaning.voices[0].events if meaning.voices else []
    if len(events) > MAX_EVENTS:
        raise E.LimitExceeded("The voice has too many notes to export.")
    notes_rests = [e for e in events if e.get("kind") in ("note", "rest")]
    if not notes_rests:
        raise E.UsageError("This reading has no notes or rests to export.")
    meta = meaning.metadata
    title = (title or meta.header_title() or voice.get("title") or "Untitled")[:MAX_TITLE]
    label = (label or meta.part_name or voice.get("part") or "Voice")[:80]
    composer = (composer or meta.composer or voice.get("composer") or "")[:MAX_TITLE]
    sigN, sigD, sig_extra = _time(voice)
    bar = Fr(sigN, sigD) if sigD else Fr(2)
    signature = meaning.voices[0].signature if meaning.voices else {}
    key = _key_accidental(signature)
    clef = _first_clef(events)
    clef_type = CLEF_TYPE.get(clef or ("G", 2), "G")
    if clef and (clef[0], clef[1]) not in CLEF_TYPE:
        clef_type = CLEF_TYPE.get((clef[0], {"G": 2, "F": 4, "C": 3}.get(clef[0], 2)), "G")

    report = ExportReport(path="")
    measures: list[tuple[Fr, list[dict], str | None]] = []
    cur: list[dict] = []
    cur_len = Fr(0)
    pending_bar: str | None = None

    def flush(bar_kind: str | None = None):
        nonlocal cur, cur_len, pending_bar
        if cur:
            measures.append((cur_len, cur, bar_kind or pending_bar))
            cur, cur_len = [], Fr(0)
            pending_bar = None

    for ev in events:
        k = ev.get("kind")
        if k == "custos":
            continue
        if k == "barLine":
            kind = "double" if ev.get("form") in ("dbl", "double") or ev.get("double") else "normal"
            if cur:
                flush(kind if kind == "double" else None)
            elif kind == "double":
                pending_bar = "double"
            continue
        if k == "dot":
            continue
        if k == "clef":
            if ev.get("_clef_changed", True):
                cur.append(ev)
            continue
        if k in ("mensur", "proport", "ligature"):
            if k == "mensur":
                cur.append(ev)
            continue
        if k not in ("note", "rest"):
            report.warnings.append(f"An event of kind '{k}' was left out of the MuseScore file.")
            continue
        try:
            typ, dots, length = _duration(ev)
        except E.UsageError as e:
            report.warnings.append(e.message)
            continue
        ev = {**ev, "_typ": typ, "_dots": dots, "_len": length}
        if cur_len and cur_len + length > bar:
            flush()
        cur.append(ev)
        cur_len += length
        if k == "note":
            report.notes += 1
        else:
            report.rests += 1
    flush("end" if measures or cur else None)
    if not report.notes and not report.rests:
        why = report.warnings[0] if report.warnings else "This reading has no notes or rests that MuseScore can write."
        raise E.UsageError(why)
    report.measures = len(measures)

    # Ligature brackets need the fraction from the first note of the group to the last.
    lig_span: dict[int, Fr] = {}
    running = Fr(0)
    starts: dict[int, Fr] = {}
    for ev in events:
        if ev.get("kind") in ("note", "rest") and ev.get("_len") is None:
            try:
                ev["_len"] = _duration(ev)[2]
            except E.UsageError:
                ev["_len"] = Fr(0)
        if ev.get("kind") == "note" and ev.get("ligature"):
            n = ev["ligature"]
            if ev.get("ligOn"):
                starts[n] = running
            if ev.get("ligOff") and n in starts:
                lig_span[n] = running - starts[n]
        if ev.get("kind") in ("note", "rest"):
            running += ev.get("_len") or Fr(0)

    body = []
    opening_clef_written = False
    for mi, (mlen, evs, bar_kind) in enumerate(measures):
        len_attr = "" if mlen == bar else f' len="{mlen.numerator}/{mlen.denominator}"'
        parts = [f'      <Measure{len_attr}>', "        <voice>"]
        if mi == 0:
            parts.append(
                f"          <Clef>\n"
                f"            <concertClefType>{clef_type}</concertClefType>\n"
                f"            <transposingClefType>{clef_type}</transposingClefType>\n"
                f"            </Clef>\n"
                f"          <TimeSig>\n"
                f"            <sigN>{sigN}</sigN>\n"
                f"            <sigD>{sigD}</sigD>\n"
                + (f"            {sig_extra}\n" if sig_extra else "")
                + f"            </TimeSig>\n"
                f"          <KeySig>\n"
                f"            <accidental>{key}</accidental>\n"
                f"            <concertKey>{key}</concertKey>\n"
                f"            </KeySig>"
            )
            opening_clef_written = True
        for ev in evs:
            k = ev.get("kind")
            if k == "clef":
                if ev.get("_opening_clef") and opening_clef_written:
                    opening_clef_written = False
                    continue
                if not ev.get("_clef_changed", True):
                    continue
                sh, ln = ev.get("shape"), ev.get("line")
                try:
                    ct = CLEF_TYPE.get((str(sh), int(ln)), None)
                except (TypeError, ValueError):
                    ct = None
                if not ct:
                    report.warnings.append(f"A {sh} clef on line {ln} is not a MuseScore clef; it was left out.")
                    continue
                parts.append(
                    f"          <Clef>\n"
                    f"            <concertClefType>{ct}</concertClefType>\n"
                    f"            <transposingClefType>{ct}</transposingClefType>\n"
                    f"            </Clef>"
                )
                continue
            if k == "mensur":
                continue
            typ, dots, length = ev["_typ"], ev["_dots"], ev["_len"]
            # MuseScore (both version 3 and version 4) works out how long a note
            # or rest lasts when it reads <durationType>. It only counts a dot
            # if <dots> has already been read by then. So <dots> is written
            # first. If it came second, MuseScore would time the note without
            # its dot but still draw the dot, and would pad the end of the bar
            # with a rest as long as the missing dot.
            inner = []
            if dots:
                inner.append(f"            <dots>{dots}</dots>")
            inner.append(f"            <durationType>{typ}</durationType>")
            fb = _figured_bass_xml(ev.get("figured_bass") or [])
            if k == "rest":
                parts.append("          <Rest>\n" + "\n".join(inner) + "\n            </Rest>")
                if fb:
                    parts.append(fb)
                continue
            pname = ev.get("pname")
            if not pname:
                report.warnings.append("A note has no pitch; it was written as a rest.")
                parts.append("          <Rest>\n" + "\n".join(inner) + "\n            </Rest>")
                report.notes -= 1
                report.rests += 1
                continue
            if "accid_ges" in ev:
                sounding = ev.get("accid_ges") or "n"
            else:
                sounding = ev.get("accid") or "n"
            try:
                midi, tpc = _midi_tpc(pname, ev.get("oct", 4), ALTER.get(sounding, 0))
            except E.UsageError as e:
                report.warnings.append(e.message + " It was written as a rest.")
                parts.append("          <Rest>\n" + "\n".join(inner) + "\n            </Rest>")
                report.notes -= 1
                report.rests += 1
                continue
            acc_xml = ""
            printed = ev.get("accid")
            if printed in ACC_SUB:
                colour = _colour_xml() if _accidental_outside_key(printed, pname, signature) else ""
                acc_xml = (
                    f"              <Accidental>\n"
                    f"                <subtype>{ACC_SUB[printed]}</subtype>\n"
                    f"{colour}"
                    f"                </Accidental>\n"
                )
            annot = ""
            if ev.get("ligOn"):
                annot += "            <StaffText><text>\\ligOn</text></StaffText>\n"
            if ev.get("ligOff"):
                annot += "            <StaffText><text>\\ligOff</text></StaffText>\n"
            span = ""
            if ev.get("ligOn") and ev.get("ligature") in lig_span:
                frac = lig_span[ev["ligature"]]
                span = (
                    "            <Spanner type=\"TextLine\">\n"
                    "              <TextLine>\n"
                    "                <beginHookType>1</beginHookType>\n"
                    "                <endHookType>1</endHookType>\n"
                    "                <beginHookHeight>1.9</beginHookHeight>\n"
                    "                <endHookHeight>1.9</endHookHeight>\n"
                    "                </TextLine>\n"
                    "              <next>\n"
                    "                <location>\n"
                    f"                  <fractions>{frac.numerator}/{frac.denominator}</fractions>\n"
                    "                  </location>\n"
                    "                </next>\n"
                    "              </Spanner>\n"
                )
            parts.append(
                "          <Chord>\n" + "\n".join(inner) + "\n"
                + annot
                + "            <Note>\n"
                f"{acc_xml}"
                f"              <pitch>{midi}</pitch>\n"
                f"              <tpc>{tpc}</tpc>\n"
                "              </Note>\n"
                + span
                + "            </Chord>"
            )
            if fb:
                parts.append(fb)
        if bar_kind in ("double", "end"):
            subtype = "end" if bar_kind == "end" and mi == len(measures) - 1 else "double"
            if bar_kind == "double":
                subtype = "double"
            parts.append(
                f"          <BarLine>\n"
                f"            <subtype>{subtype}</subtype>\n"
                f"            </BarLine>"
            )
        parts.append("          </voice>")
        parts.append("        </Measure>")
        body.append("\n".join(parts))

    inst_clef = clef_type if clef_type in ("G", "F", "C1", "C2", "C3", "C4", "C5") else "G"
    subtitle = meta.section
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<museScore version="{MSCX_VERSION}">
  <programVersion>{PROGRAM_VERSION}</programVersion>
  <Score>
    <Division>{DIVISION}</Division>
    <Style>
      <Spatium>1.764</Spatium>
      </Style>
    <showInvisible>1</showInvisible>
    <showUnprintable>1</showUnprintable>
    <showFrames>1</showFrames>
    <showMargins>0</showMargins>
    <metaTag name="arranger">{_xml(meta.editor)}</metaTag>
    <metaTag name="composer">{_xml(composer)}</metaTag>
    <metaTag name="copyright"></metaTag>
    <metaTag name="creationDate"></metaTag>
    <metaTag name="lyricist"></metaTag>
    <metaTag name="movementNumber"></metaTag>
    <metaTag name="movementTitle">{_xml(subtitle)}</metaTag>
    <metaTag name="platform">Lodovico {__version__}</metaTag>
    <metaTag name="poet"></metaTag>
    <metaTag name="source">{_xml(meta.source_title or f"Transcribed with Lodovico {__version__}")}</metaTag>
    <metaTag name="translator"></metaTag>
    <metaTag name="workNumber">{_xml(meta.voices)}</metaTag>
    <metaTag name="workTitle">{_xml(title)}</metaTag>
    <Part>
      <Staff id="1">
        <StaffType group="pitched">
          <name>stdNormal</name>
          </StaffType>
        </Staff>
      <trackName>{_xml(label)}</trackName>
      <Instrument>
        <longName>{_xml(label)}</longName>
        <shortName>{_xml(label[:4] or "V.")}</shortName>
        <trackName>{_xml(label)}</trackName>
        <minPitchP>21</minPitchP>
        <maxPitchP>108</maxPitchP>
        <minPitchA>21</minPitchA>
        <maxPitchA>108</maxPitchA>
        <instrumentId>voice.vocals</instrumentId>
        <clef>{inst_clef}</clef>
        <Articulation>
          <velocity>100</velocity>
          <gateTime>100</gateTime>
          </Articulation>
        <Channel>
          <program value="52"/>
          <synti>Fluid</synti>
          </Channel>
        </Instrument>
      </Part>
    <Staff id="1">
      <VBox>
        <height>10</height>
        <Text>
          <style>Title</style>
          <text>{_xml(title)}</text>
          </Text>
        <Text>
          <style>Composer</style>
          <text>{_xml(composer)}</text>
          </Text>
        </VBox>
{chr(10).join(body)}
      </Staff>
    </Score>
  </museScore>
"""
    return xml.encode("utf-8"), report


CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container>
  <rootfiles>
    <rootfile full-path="score.mscx"/>
    </rootfiles>
  </container>
"""


def pack_mscz(mscx: bytes, dest: str | Path) -> Path:
    """Write a ``.mscz`` zip (MuseScore 3 layout) to `dest`. Never overwrites."""
    dest = Path(dest)
    check_path_text(dest, "MuseScore file")
    if dest.exists():
        raise E.UsageError(f"'{dest}' already exists.", "Choose a new file name.")
    tmp = dest.with_name(f".{dest.name}.tmp")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("META-INF/container.xml", CONTAINER)
            z.writestr("score.mscx", mscx)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp.replace(dest)
        fsync_dir(dest.parent)
    except E.LodovicoError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise E.storage_error_from_oserror(e, "write the MuseScore file") from None
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def write_mscz(voice: dict, dest: str | Path, *, title: str = "", label: str = "Voice",
               composer: str = "") -> ExportReport:
    """Write `voice` (as `voice.assemble` returns it) to a MuseScore 3 ``.mscz`` file."""
    dest = Path(dest)
    if dest.suffix.lower() != ".mscz":
        dest = dest.with_suffix(".mscz")
    mscx, report = write_mscx(voice, title=title, label=label, composer=composer)
    pack_mscz(mscx, dest)
    report.path = str(dest)
    return report


def voice_from_pages(project, page_ids: list[str] | None = None, *, diplomatic: bool = False,
                     staff: int | None = None, symbol: str | None = None) -> dict:
    """Assemble the current reading of the given pages, in order, as one voice.

    diplomatic=True keeps printed details for LilyPond. staff (1-based, counting every
    detected staff) or symbol (a region id) then selects one staff of one page. The
    ordinary MuseScore reading is unchanged when diplomatic is false.
    """
    from .. import voice as V
    from ..detect import read_layout
    from ..reading import _gray, _staff_lines, _staff_of

    if staff is not None and symbol is not None:
        raise E.UsageError("Choose either one staff number or one symbol, not both.")
    if (staff is not None or symbol is not None) and not diplomatic:
        raise E.UsageError("Choosing one staff is only available for a diplomatic reading.")

    pages = []
    for pid in (page_ids or [p.id for p in project.data.pages]):
        pg = project.data.page(pid)
        if pg is None:
            raise E.UsageError(f"There is no page '{str(pid)[:40]}' in this project.")
        pages.append(pg)
    if not pages:
        raise E.UsageError("This project has no pages to export.")
    if (staff is not None or symbol is not None) and len(pages) != 1:
        raise E.UsageError("Choose one page when exporting a single staff.")
    staves_in: list[dict] = []
    n = 0
    gray0 = None
    selected_index = None          # 0-based detected staff on the single page
    detected_count = 0
    for pg in pages:
        rec = read_layout(project, pg.id)
        lines = _staff_lines(((rec or {}).get("layout") or {}).get("staves") or [])
        if not lines:
            raise E.UsageError(
                f"Page {pg.label or pg.id} has no staves to export.",
                "Find the staves first (in the screens: Find staves), then export.")
        detected_count = len(lines)
        # Leave out symbols that are still only suggestions. Fair copy shows
        # confirmed symbols only, so the MuseScore file should match it and
        # never contain a suggested symbol the person has not accepted.
        regs = [r for r in project.data.regions
                if r.page_id == pg.id and r.kind == "symbol" and getattr(r, "status", None) != "suggested"]
        if not regs:
            raise E.UsageError(
                f"Page {pg.label or pg.id} has no symbols to export.",
                "Find or add the symbols first, then export.")
        gray = _gray(project, pg)
        gray0 = gray0 if gray0 is not None else gray
        per: list[list] = [[] for _ in lines]
        for r in regs:
            si = _staff_of(lines, (r.x, r.y, r.w, r.h))
            if si is not None:
                per[si].append(r)
        if symbol is not None:
            hit = next((r for r in project.data.regions if r.id == symbol and r.page_id == pg.id), None)
            if hit is None:
                raise E.UsageError("There is no such symbol on this page.")
            si = _staff_of(lines, (hit.x, hit.y, hit.w, hit.h))
            if si is None:
                raise E.UsageError("That symbol does not sit on a staff that was found.")
            selected_index = si
        elif staff is not None:
            if not isinstance(staff, int) or staff < 1 or staff > len(lines):
                raise E.UsageError(f"There is no staff {staff} on this page.")
            selected_index = staff - 1
        used = 0
        for i, (L, rs) in enumerate(zip(lines, per)):
            if selected_index is not None and i > selected_index:
                break
            if not rs:
                if selected_index is not None and i == selected_index:
                    raise E.UsageError(f"Staff {i + 1} on this page has no symbols to export.")
                continue
            used += 1
            n += 1
            extra = {}
            if diplomatic:
                extra["gray"] = gray
            syms = [{"cls": r.cls, "box": [r.x, r.y, r.w, r.h], "id": r.id,
                     **({"user_pos": auth} if (auth := pitch_position(r.cls, r.pos)) is not None else {}),
                     **({"user_heeded": r.heeded} if r.heeded is not None else {}),
                     **({"user_key_signature": r.key_signature} if r.key_signature is not None else {}),
                     **({"intent": r.intent} if r.intent in ("reading", "emendation") else {}),
                     **({"lyrics": r.lyrics} if r.lyrics else {}),
                     **({"figured_bass": r.figured_bass} if r.figured_bass else {}),
                     **({"ligature": r.ligature} if r.ligature else {}),
                     **({"pos": r.pos} if r.pos is not None else {}),
                     **({"stem_up": r.stem_up} if diplomatic and r.stem_up is not None else {})} for r in rs]
            staves_in.append({"n": n, "symbols": syms, "line_ys_at": L["at"], "space": L["space"],
                              "detected": i + 1, **extra})
        if not used:
            raise E.UsageError(
                f"None of the symbols on page {pg.label or pg.id} sit on a staff that was found.",
                "Find the staves again, or move the symbols onto them.")
    assembled = V.assemble(staves_in, gray=gray0, diplomatic=diplomatic)
    if selected_index is not None:
        assembled = _keep_selected_staff(assembled, selected_index + 1, detected_count)
    meta = metadata_from_project(project)
    assembled["title"] = meta.title
    assembled["composer"] = meta.composer
    assembled["part"] = meta.part_name
    assembled["continuo"] = meta.continuo
    return assembled


def _keep_selected_staff(assembled: dict, detected: int, detected_count: int) -> dict:
    """Keep only the chosen staff, but keep the clef, signature and mensuration it inherited."""
    staves = assembled.get("staves") or []
    chosen = next((s for s in staves if s.get("detected") == detected), None)
    if chosen is None and staves:
        # assemble numbers used staves; fall back to the last staff read through the selection
        chosen = staves[-1]
    if chosen is None:
        raise E.UsageError(f"Staff {detected} on this page has no symbols to export.")
    events = list(chosen.get("events") or [])
    opening = chosen.get("opening_clef")
    if opening and not any(e.get("kind") == "clef" for e in events[:3]):
        events.insert(0, {"kind": "clef", "shape": opening.get("shape"), "line": opening.get("line")})
    # Drop a key-signature event that only records the inherited opening signature:
    # the staff's own signature field already carries it.
    if events and events[0].get("kind") == "keySig":
        events = events[1:]
    elif len(events) > 1 and events[0].get("kind") == "clef" and events[1].get("kind") == "keySig":
        events = [events[0]] + events[2:]
    kept = {**chosen, "events": events, "n": 1}
    # Inherited mensuration stays on the voice dict; it is not printed as a new sign
    # unless this staff itself has a mensuration event.
    return {**assembled, "staves": [kept]}

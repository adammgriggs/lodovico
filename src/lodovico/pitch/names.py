"""How to spell a pitch the reader has already decided.

The letter, octave and sounding accidental come from the pitch reader
(the key signature and the accidental-scope rules live there). This module
only turns that pitch into a name. English is the default. The other
names are the ones LilyPond uses:

https://lilypond.org/doc/v2.27/Documentation/notation/note-names-in-other-languages.html
"""
from __future__ import annotations

# (id, label shown in the screens)
LANGUAGES: tuple[tuple[str, str], ...] = (
    ("english", "English"),
    ("nederlands", "Nederlands"),
    ("catalan", "Català"),
    ("deutsch", "Deutsch"),
    ("espanol", "Español"),
    ("francais", "Français"),
    ("italiano", "Italiano"),
    ("norsk", "Norsk"),
    ("portugues", "Português"),
    ("suomi", "Suomi"),
    ("svenska", "Svenska"),
    ("vlaams", "Vlaams"),
)
LANGUAGE_IDS = {k for k, _ in LANGUAGES}

_LETTERS = "cdefgab"
# sounding accidental: None and "n" are natural, "s" sharp, "f" flat,
# "ss"/"x" double sharp, "ff" double flat.
_STEPS = {"n": 0, "": 0, "s": 1, "f": -1, "ss": 2, "x": 2, "ff": -2}


def language_label(language: str) -> str:
    for k, label in LANGUAGES:
        if k == language:
            return label
    return "English"


def spell(pname: str, oct_: int, accid: str | None = None, language: str = "english") -> str:
    """One short name, such as ``C♯4`` or ``cis4``. Unknown languages use English."""
    letter = (pname or "c").lower()[:1]
    if letter not in _LETTERS:
        letter = "c"
    try:
        oct_ = int(oct_)
    except (TypeError, ValueError):
        oct_ = 4
    step = _STEPS.get(accid or "", 0)
    lang = language if language in LANGUAGE_IDS else "english"
    if lang == "english":
        name = letter.upper()
        name += {1: "♯", 2: "𝄪", -1: "♭", -2: "𝄫"}.get(step, "")
        return f"{name}{oct_}"
    return _lily(lang, letter, step) + str(oct_)


def _lily(lang: str, letter: str, step: int) -> str:
    """LilyPond's spelling of one letter at one alteration, without the octave marks."""
    # Syllable languages. Sharp and flat suffixes differ.
    syllables = {
        "espanol": ("do", "re", "mi", "fa", "sol", "la", "si"),
        "catalan": ("do", "re", "mi", "fa", "sol", "la", "si"),
        "francais": ("do", "ré", "mi", "fa", "sol", "la", "si"),
        "italiano": ("do", "re", "mi", "fa", "sol", "la", "si"),
        "portugues": ("do", "re", "mi", "fa", "sol", "la", "si"),
        "vlaams": ("do", "re", "mi", "fa", "sol", "la", "si"),
    }
    if lang in syllables:
        base = syllables[lang][_LETTERS.index(letter)]
        if lang in ("espanol", "portugues"):
            suf = {0: "", 1: "s", 2: "ss", -1: "b", -2: "bb"}
        elif lang == "vlaams":
            suf = {0: "", 1: "k", 2: "kk", -1: "b", -2: "bb"}
        else:
            # catalan, français, italiano: d = sharp, b = flat
            suf = {0: "", 1: "d", 2: "dd", -1: "b", -2: "bb"}
        return base + suf[step]
    # Germanic and Nordic letter names. b-flat has a special name in several of them.
    if lang == "svenska":
        return _swedish(letter, step)
    sharp = {1: "is", 2: "isis"}.get(step, "")
    flat = {-1: "es", -2: "eses"}.get(step, "")
    if lang == "deutsch":
        return _deutsch(letter, step, sharp, flat)
    if lang == "norsk":
        return _deutsch(letter, step, sharp, flat)
    # nederlands and suomi: c d e f g a b, with es/is. e-flat is "es", a-flat "as",
    # b-flat "bes" (the leading e of "ees" is dropped, and likewise for a).
    if step == 0:
        return letter
    if step > 0:
        return letter + sharp
    if letter == "e":
        return "es" if step == -1 else "eses"
    if letter == "a":
        return "as" if step == -1 else "ases"
    if letter == "b":
        return "bes" if step == -1 else "beses"
    return letter + flat


def _deutsch(letter: str, step: int, sharp: str, flat: str) -> str:
    """Deutsch and norsk: h is b, and b is b-flat."""
    if letter == "b":
        return {0: "h", 1: "his", 2: "hisis", -1: "b", -2: "heses"}[step]
    if step == 0:
        return letter
    if step > 0:
        return letter + sharp
    if letter == "e":
        return "es" if step == -1 else "eses"
    if letter == "a":
        return "as" if step == -1 else "ases"
    return letter + flat


def _swedish(letter: str, step: int) -> str:
    """Svenska: -iss / -ess, and h is b."""
    if letter == "b":
        return {0: "h", 1: "hiss", 2: "hississ", -1: "b", -2: "hessess"}[step]
    if step == 0:
        return letter
    if step == 1:
        return letter + "iss"
    if step == 2:
        return letter + "ississ"
    if letter == "e":
        return "ess" if step == -1 else "essess"
    if letter == "a":
        return "ass" if step == -1 else "assess"
    return letter + ("ess" if step == -1 else "essess")

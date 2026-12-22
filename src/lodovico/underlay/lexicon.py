"""Language dictionaries and historical spelling for lyric underlay.

A dictionary is a plain text file: one word per line. Lodovico ships a Latin
starter list. Italian, German, French, English, or a private list for one
print can be dropped in as another ``.txt`` file; no code has to change.

Historical prints do not follow modern spelling. Before a word is looked up,
this module folds the usual early-print habits:

* ``u`` and ``v`` count as the same letter, and so do ``i`` and ``j``;
* ``æ`` and ``œ`` become ``ae`` and ``oe``, then the extra vowel is optional;
* a macron or a nasal mark (the little stroke printers used for a missing
  *n* or *m*) is treated as the plain letter.

The source's own syllable breaks are never rewritten. Neighbouring syllables
are joined only long enough to ask the dictionary whether the joined spelling
is a known word.
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from ..symbols.profiles import user_config_dir

# Folder of shipped dictionaries, next to this module.
_SHIPPED = Path(__file__).resolve().parent / "dicts"

# Names a piece's language field may use, mapped onto a dictionary file stem.
_LANGUAGE_ALIASES = {
    "latin": "latin",
    "lat": "latin",
    "latina": "latin",
    "italian": "italian",
    "italiano": "italian",
    "it": "italian",
    "german": "german",
    "deutsch": "german",
    "de": "german",
    "french": "french",
    "francais": "french",
    "français": "french",
    "fr": "french",
    "english": "english",
    "en": "english",
}

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def language_id(language: str | None) -> str:
    """Turn a piece's language field into a dictionary file stem.

    Unknown names are kept as a lowercase stem, so a custom ``motet-latin.txt``
    can be chosen by writing that name in the piece metadata. An empty field
    means Latin, which is the default for this repertory.
    """
    raw = (language or "").strip()
    if not raw:
        return "latin"
    key = unicodedata.normalize("NFC", raw).casefold()
    if key in _LANGUAGE_ALIASES:
        return _LANGUAGE_ALIASES[key]
    stem = re.sub(r"[^a-z0-9_-]+", "", key.replace(" ", "-"))
    return stem or "latin"


def _user_lexicon_dir() -> Path:
    env = os.environ.get("LODOVICO_LEXICON_DIR")
    if env:
        return Path(env)
    return user_config_dir() / "lexicons"


def _read_words(path: Path) -> set[str]:
    words: set[str] = set()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return words
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for token in _WORD.findall(line):
            words.add(normalise(token))
    return words


def available_lexicons() -> list[dict]:
    """Every dictionary Lodovico can see, shipped first, then the user's folder.

    A user file with the same stem as a shipped one is listed as well, because
    loading joins the two lists.
    """
    found: dict[str, dict] = {}
    for folder, origin in ((_SHIPPED, "shipped"), (_user_lexicon_dir(), "user")):
        try:
            files = sorted(folder.glob("*.txt"))
        except OSError:
            files = []
        for path in files:
            stem = path.stem.casefold()
            rec = found.setdefault(stem, {"id": stem, "name": path.stem, "files": [], "origins": []})
            rec["files"].append(str(path))
            if origin not in rec["origins"]:
                rec["origins"].append(origin)
    if "latin" not in found:
        found["latin"] = {"id": "latin", "name": "latin", "files": [], "origins": ["shipped"]}
    return [found[k] for k in sorted(found)]


def load_lexicon(language: str | None = None) -> set[str]:
    """Load the dictionary for this language, already normalised for matching.

    Latin is always loaded as a fallback when the asked-for language has no
    file yet, so a missing Italian list does not stop the underlay reader.
    """
    stem = language_id(language)
    words: set[str] = set()
    for folder in (_SHIPPED, _user_lexicon_dir()):
        words |= _read_words(folder / f"{stem}.txt")
    if not words and stem != "latin":
        words |= load_lexicon("latin")
    return words


def _strip_marks(text: str) -> str:
    """Remove macrons, nasals and other combining marks, keeping the letter."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def normalise(text: str) -> str:
    """Fold historical spelling so two writings of the same word can meet.

    The printed letters themselves are not changed anywhere else: this form is
    only used when looking a word up.
    """
    s = unicodedata.normalize("NFC", str(text or ""))
    s = s.replace("æ", "ae").replace("Æ", "ae").replace("œ", "oe").replace("Œ", "oe")
    s = s.replace("ß", "ss")
    s = _strip_marks(s).casefold()
    # u/v and i/j were often the same letter in early print.
    s = s.replace("v", "u").replace("j", "i")
    s = re.sub(r"[^a-z]+", "", s)
    return s


def join_syllables(parts: list[str]) -> str:
    """Join printed syllables into one lookup word, dropping printed hyphens."""
    bits = []
    for part in parts:
        token = str(part or "").strip().rstrip("-").rstrip("‐").rstrip("–")
        if token:
            bits.append(token)
    return "".join(bits)


def match_words(syllables: list[str], lexicon: set[str] | None = None, *,
                language: str | None = None) -> list[dict]:
    """Group neighbouring syllables into dictionary words without changing breaks.

    Walk left to right. Try the longest run of following syllables whose joined
    spelling is in the dictionary. If nothing matches, the syllable stands
    alone. Each result keeps the original pieces, so a later editor still sees
    the source's own breaks (``Iu``, ``bi``, ``le``, ``mus``), not a modern
    hyphenation.
    """
    words = lexicon if lexicon is not None else load_lexicon(language)
    out: list[dict] = []
    i = 0
    n = len(syllables)
    while i < n:
        best = 1
        matched = False
        # A word in this repertory is rarely more than eight printed syllables.
        for length in range(min(8, n - i), 0, -1):
            joined = join_syllables(syllables[i:i + length])
            key = normalise(joined)
            if key and key in words:
                best = length
                matched = True
                break
        pieces = [str(s) for s in syllables[i:i + best]]
        out.append({
            "syllables": pieces,
            "joined": join_syllables(pieces),
            "matched": matched,
            "start": i,
            "end": i + best,
        })
        i += best
    return out


def apply_ocr_corrections(text: str, pairs: list[dict] | None) -> str:
    """Replace a printed OCR reading with a spelling the person has already taught.

    ``pairs`` is a list of ``{"printed": ..., "corrected": ...}`` records from
    the active profile. The first exact match wins. Matching ignores case so a
    capital at the start of a staff still finds the correction.
    """
    raw = str(text or "")
    if not raw or not pairs:
        return raw
    folded = raw.casefold()
    for pair in pairs:
        printed = str(pair.get("printed") or "")
        corrected = str(pair.get("corrected") or "")
        if printed and printed.casefold() == folded and corrected:
            return corrected
    return raw

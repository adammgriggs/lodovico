"""Lyric underlay: read the printed syllables, match them to a language list,
and attach each one to a note.

Early printed partbooks put the words under the staff, often broken into
syllables that do not follow modern hyphenation. This package:

1. Cuts a strip of the page just below each staff and asks Tesseract to read it
   (or says plainly that Tesseract is not installed).
2. Keeps the source's own syllable breaks. Neighbouring syllables are joined
   only long enough to look the word up in a dictionary.
3. Attaches each syllable to the nearest note of minim length or longer on
   the staff above it.
4. Remembers spelling and alignment corrections on the active mutable
   recognition profile, never on the read-only ``base-mensural`` profile.
"""
from .align import MINIM_OR_LONGER, align_syllables, is_minim_or_longer
from .lexicon import available_lexicons, language_id, load_lexicon, match_words, normalise
from .ocr import ocr_available, read_strip
from .run import edit_syllable, read_page, reconnect_syllable

__all__ = [
    "MINIM_OR_LONGER",
    "align_syllables",
    "available_lexicons",
    "edit_syllable",
    "is_minim_or_longer",
    "language_id",
    "load_lexicon",
    "match_words",
    "normalise",
    "ocr_available",
    "read_page",
    "read_strip",
    "reconnect_syllable",
]

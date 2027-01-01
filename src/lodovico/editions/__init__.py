"""Import of modern editions (private transcriptions) as training data and as a check.

An edition is evidence, never ground truth: it may contain editorial choices and slips.
`mscx.read_mscx` reads a MuseScore file and `lilypond.read_ly` a LilyPond file (the project
author's authoritative editions) into measures of events; `mensural.to_voice` turns
them back into a mensural voice (ties merged, rests rejoined across barlines, the editor's
accidental tags kept apart); `align.align` compares that voice with a reading of the source.
"""
from .lilypond import read_ly
from .mscx import read_edition, read_mscx, read_mscz
from .mensural import to_voice

__all__ = ["read_edition", "read_ly", "read_mscx", "read_mscz", "to_voice"]

"""Prepare images of staff strips from stored 16th- and 17th-century prints.

The page is left at its native size. Layout may look at a smaller copy to
find the five lines, but the strip itself is sampled from the full-resolution
page (lodovico.symbols.strips.extract). Whole pages are not shrunk before
that crop. The synthetic generator uses these same image helpers.

Automatic division of a whole voice across several staves has been removed.
It guessed where one staff ended and the next began by counting detected
symbols. It also assumed that every C clef was C3 and every F clef was F3,
whichever staff line the clef was actually printed on. The resulting labels
put notes on the wrong staves and at the wrong heights. Prepare each real staff
individually, and convert a LilyPond transcription with
tools/symbols/convert_transcription.py, or a Lodovico transcription with
tools/symbols/convert_lodovico.py.

The scans, transcriptions and labels stay outside git. A validation staff is
never also used for training.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lodovico import layout  # noqa: E402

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


# There is deliberately no command that divides a voice into labelled staves.
# Recreating such labels would put the same unreliable results back into training.
def main() -> None:
    """Stop without changing any files and explain how to label real staves."""
    p = argparse.ArgumentParser(description="Automatic labelling of real printed strips has been disabled")
    p.add_argument("--src", type=Path, help="formerly the folder of stored prints; no longer used")
    p.add_argument("--out", type=Path, default=Path("/tmp/lodovico-real-strips"))
    p.parse_args()
    p.error("automatic division and labelling of real prints is disabled because it produced "
            "incorrect staff boundaries and clefs. Prepare each staff separately and use "
            "tools/symbols/convert_transcription.py or tools/symbols/convert_lodovico.py.")


if __name__ == "__main__":
    main()

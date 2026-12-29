"""Agnostic tokens: what a symbol looks like, and where it sits on the staff.

A whole-staff reader (a CRNN trained with CTC, the approach published by
Calvo-Zaragoza, Valero-Mas and Pertusa and followed in later staff-level work)
is asked only for this. It does not decide the sounding pitch or the mensural
duration. Those are a second, rule-based step (``semantic.py``), using the
pitch reader and the rhythm engine that Lodovico already has.

A token is ``note.minima@6`` (a minim whose head is on staff position 6) or,
for a sign that has no staff position, just ``barLine``. Position 0 is the
bottom line and 8 is the top line, the same counting the rest of Lodovico uses.
The CTC blank is class 0 and is not a token.

A coloured breve is its own shape, ``note.brevis.colored``, not a plain breve
with a flag. The whole-staff reader is trained to name that token.

The second whole-staff reader names the shape and the staff position separately.
Its shape list contains every class in CLASSES, after the blank at index 0.
At the bottom of this module the existing token strings are split into those
two answers. Decoding joins the answers back into the same strings, so the
later musical interpretation is unchanged. The older combined numbering is
kept for callers that still use it.

Nothing here is copied from another optical-music program.
"""
from __future__ import annotations

from .classes import CLASSES

# Staff positions the network is trained to name. Farther ledger lines are
# clamped into this range (the synthetic staves stay inside it).
POS_LO, POS_HI = -4, 12

_BARE = {"barLine", "barLine.double", "repeat.sign"}


def takes_position(cls: str) -> bool:
    """True when the agnostic token carries a staff position as well as the shape."""
    # A proportion figure has no staff position, same as a mensuration sign.
    # New bare classes are appended in classes.py, so they land at the end of
    # this vocabulary and the staff reader's older token numbers do not move.
    if cls in _BARE or cls.startswith("mensur.") or cls.startswith("proport."):
        return False
    return cls in CLASSES


def _positioned() -> tuple[str, ...]:
    return tuple(c for c in CLASSES if takes_position(c))


def _bare() -> tuple[str, ...]:
    return tuple(c for c in CLASSES if not takes_position(c))


def _build() -> tuple[str, ...]:
    out: list[str] = []
    for cls in _positioned():
        for pos in range(POS_LO, POS_HI + 1):
            out.append(f"{cls}@{pos}")
    out.extend(_bare())
    return tuple(out)


VOCAB: tuple[str, ...] = _build()
VOCAB_INDEX: dict[str, int] = {t: i for i, t in enumerate(VOCAB)}
# Model output width: blank, then one column per agnostic token.
N_CLASSES = 1 + len(VOCAB)
BLANK = 0


def clamp_pos(pos: int) -> int:
    return POS_LO if pos < POS_LO else POS_HI if pos > POS_HI else int(pos)


def token_for(cls: str, pos: int | None) -> str | None:
    """The agnostic token for a symbol, or None when the class is unknown."""
    if cls not in CLASSES:
        return None
    if takes_position(cls):
        if pos is None:
            return None
        tok = f"{cls}@{clamp_pos(int(pos))}"
    else:
        tok = cls
    return tok if tok in VOCAB_INDEX else None


def parse_token(token: str) -> tuple[str, int | None] | None:
    """``note.minima@6`` -> (``note.minima``, 6). Unknown tokens return None."""
    if not isinstance(token, str) or not token or len(token) > 80:
        return None
    if "@" in token:
        cls, _, raw = token.rpartition("@")
        if not takes_position(cls):
            return None
        try:
            pos = int(raw)
        except ValueError:
            return None
        if token not in VOCAB_INDEX:
            return None
        return cls, pos
    if token in VOCAB_INDEX and not takes_position(token):
        return token, None
    return None


def class_index(token: str) -> int | None:
    """Model class (blank is 0). None when the token is not in the vocabulary."""
    i = VOCAB_INDEX.get(token)
    return None if i is None else i + 1


def token_at(index: int) -> str | None:
    """Model class -> token. 0 and anything out of range are not tokens."""
    if not isinstance(index, int) or isinstance(index, bool):
        return None
    if index <= 0 or index > len(VOCAB):
        return None
    return VOCAB[index - 1]


# Separate shape vocabulary used by staff-ctc-2. The blank (0) marks gaps
# between signs and separates two identical neighbouring signs.
SHAPES: tuple[str, ...] = tuple(CLASSES)
SHAPE_INDEX: dict[str, int] = {c: i + 1 for i, c in enumerate(SHAPES)}
N_SHAPE_CLASSES = 1 + len(SHAPES)
N_POSITIONS = POS_HI - POS_LO + 1
IGNORE_POSITION = -100  # PyTorch leaves this value out of the position loss


def encode_tokens(tokens) -> tuple[list[int], list[int]]:
    """Split token strings into two matching lists of shapes and positions.

    A position is counted from POS_LO, so -4 becomes 0 and 12 becomes 16.
    Signs such as barlines receive IGNORE_POSITION. Unknown tokens raise an
    error instead of silently disappearing from the training labels.
    """
    shapes, positions = [], []
    for tok in tokens:
        parsed = parse_token(tok)
        if parsed is None:
            raise ValueError(f"Unknown staff token: {tok!r}")
        cls, pos = parsed
        shapes.append(SHAPE_INDEX[cls])
        positions.append(IGNORE_POSITION if pos is None else pos - POS_LO)
    return shapes, positions

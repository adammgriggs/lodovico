"""The classes the symbol detector knows (a subset of vocab.SYMBOL_CLASSES), in model order."""
from __future__ import annotations

CLASSES: tuple[str, ...] = (
    "note.maxima", "note.longa", "note.brevis", "note.semibrevis", "note.minima", "note.semiminima", "note.fusa",
    "note.maxima.colored", "note.longa.colored", "note.brevis.colored", "note.semibrevis.colored",
    "note.minima.colored",
    "rest.maxima", "rest.longa.perfecta", "rest.longa.imperfecta", "rest.brevis", "rest.semibrevis", "rest.minima",
    "rest.semiminima", "rest.fusa",
    "clef.C", "clef.F", "clef.G",
    "mensur.O", "mensur.O.dot", "mensur.C", "mensur.C.dot", "mensur.O.slash", "mensur.C.slash", "mensur.C.reversed",
    "accid.flat", "accid.sharp", "accid.natural",
    "dot", "custos", "barLine", "barLine.double", "repeat.sign",
    # appended so the staff reader's older token numbers stay put
    "mensur.C.reversed.slash", "proport.3", "proport.3_2", "proport.2",
)
INDEX = {c: i for i, c in enumerate(CLASSES)}

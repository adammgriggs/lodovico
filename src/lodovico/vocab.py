"""Vocabularies: region kinds, the mensural symbol classes used for tagging
training data, and known image licences.

A class listed here can be stored on a project even when the reader has not
been trained to find it. The owner can still add that symbol by hand.

The symbol classes follow the MEI mensural module (MEI 5): each class names
the MEI element and attributes it corresponds to, so tagged symbols can later
be turned into MEI directly. Class names are stable identifiers; never rename
one that has been used in a dataset (add a new one instead).
"""

from __future__ import annotations

REGION_KINDS: tuple[str, ...] = (
    "music",      # a staff (or several) with its notation
    "voice",      # all the music of one voice part on the page
    "piece",      # a whole piece
    "text",       # prose, titles, verses printed apart from the music
    "lyrics",     # underlaid text belonging to a staff
    "initial",    # decorated or plain initial letter
    "ornament",   # woodcut, border, printer's device, decoration
    "furniture",  # running head, folio number, signature, catchword
    "custos",     # custos (direct) at a staff end
    "staff",      # one five-line staff, tightly
    "symbol",     # one notation symbol (see SYMBOL_CLASSES)
    "ignore",     # stamps, damage, show-through: leave out of recognition
)

# class id -> (description, MEI mapping)
_S: list[tuple[str, str, str]] = [
    # notes (MEI <note> with @dur; colored = @colored="true")
    ("note.maxima", "Maxima", "note[@dur='maxima']"),
    ("note.longa", "Longa", "note[@dur='longa']"),
    ("note.brevis", "Breve", "note[@dur='brevis']"),
    ("note.semibrevis", "Semibreve", "note[@dur='semibrevis']"),
    ("note.minima", "Minim", "note[@dur='minima']"),
    ("note.semiminima", "Semiminim", "note[@dur='semiminima']"),
    ("note.fusa", "Fusa", "note[@dur='fusa']"),
    ("note.semifusa", "Semifusa", "note[@dur='semifusa']"),
    ("note.maxima.colored", "Coloured maxima", "note[@dur='maxima'][@colored='true']"),
    ("note.longa.colored", "Coloured longa", "note[@dur='longa'][@colored='true']"),
    ("note.brevis.colored", "Coloured breve", "note[@dur='brevis'][@colored='true']"),
    ("note.semibrevis.colored", "Coloured semibreve", "note[@dur='semibrevis'][@colored='true']"),
    ("note.minima.colored", "Coloured minim", "note[@dur='minima'][@colored='true']"),
    # rests (MEI <rest> with @dur; longa rests may span 2 or 3 spaces)
    ("rest.maxima", "Maxima rest", "rest[@dur='maxima']"),
    ("rest.longa.perfecta", "Perfect longa rest (3 spaces)", "rest[@dur='longa'][@num='3']"),
    ("rest.longa.imperfecta", "Imperfect longa rest (2 spaces)", "rest[@dur='longa'][@num='2']"),
    ("rest.brevis", "Breve rest", "rest[@dur='brevis']"),
    ("rest.semibrevis", "Semibreve rest", "rest[@dur='semibrevis']"),
    ("rest.minima", "Minim rest", "rest[@dur='minima']"),
    ("rest.semiminima", "Semiminim rest", "rest[@dur='semiminima']"),
    ("rest.fusa", "Fusa rest", "rest[@dur='fusa']"),
    ("rest.semifusa", "Semifusa rest", "rest[@dur='semifusa']"),
    # ligatures: tag the whole ligature, and optionally each note inside it
    ("ligature.recta", "Ligature (square notes)", "ligature[@form='recta']"),
    ("ligature.obliqua", "Ligature with oblique part", "ligature[@form='obliqua']"),
    # clefs
    ("clef.C", "C clef", "clef[@shape='C']"),
    ("clef.F", "F clef", "clef[@shape='F']"),
    ("clef.G", "G clef", "clef[@shape='G']"),
    # mensuration signs (MEI <mensur>)
    ("mensur.O", "Tempus perfectum (O)", "mensur[@sign='O']"),
    ("mensur.O.dot", "O with dot", "mensur[@sign='O'][@dot='true']"),
    ("mensur.C", "Tempus imperfectum (C)", "mensur[@sign='C']"),
    ("mensur.C.dot", "C with dot", "mensur[@sign='C'][@dot='true']"),
    ("mensur.O.slash", "Cut O", "mensur[@sign='O'][@slash='1']"),
    ("mensur.C.slash", "Cut C", "mensur[@sign='C'][@slash='1']"),
    ("mensur.C.reversed", "Reversed C", "mensur[@sign='C'][@orient='reversed']"),
    ("mensur.C.reversed.slash", "Cut reversed C", "mensur[@sign='C'][@orient='reversed'][@slash='1']"),
    ("mensur.C.3", "C with 3", "mensur[@sign='C'][@num='3']"),
    ("mensur.C.slash.3", "Cut C with 3", "mensur[@sign='C'][@slash='1'][@num='3']"),
    ("mensur.C.2", "C with 2", "mensur[@sign='C'][@num='2']"),
    ("mensur.C.slash.2", "Cut C with 2", "mensur[@sign='C'][@slash='1'][@num='2']"),
    ("mensur.C.3_2", "C with 3/2", "mensur[@sign='C'][@num='3'][@numbase='2']"),
    ("mensur.C.slash.3_2", "Cut C with 3/2", "mensur[@sign='C'][@slash='1'][@num='3'][@numbase='2']"),
    ("mensur.O.3", "O with 3", "mensur[@sign='O'][@num='3']"),
    ("mensur.O.slash.3", "Cut O with 3", "mensur[@sign='O'][@slash='1'][@num='3']"),
    ("proport.3", "Proportion 3", "proport[@num='3']"),
    ("proport.3_2", "Proportion 3/2", "proport[@num='3'][@numbase='2']"),
    ("proport.2", "Proportion 2", "proport[@num='2']"),
    ("proport.number", "Proportion number (e.g. 3)", "proport"),
    # other signs
    ("accid.flat", "Flat", "accid[@accid='f']"),
    ("accid.sharp", "Sharp", "accid[@accid='s']"),
    ("accid.natural", "Natural", "accid[@accid='n']"),
    ("accid.dblsharp", "Double sharp", "accid[@accid='ss']"),
    ("accid.dblflat", "Double flat", "accid[@accid='ff']"),
    ("dot", "Dot (division or addition)", "dot"),
    ("custos", "Custos (direct)", "custos"),
    ("barLine", "Bar line / division stroke", "barLine"),
    ("barLine.double", "Double bar / final", "barLine[@form='dbl']"),
    ("repeat.sign", "Repeat sign (dots)", "barLine[@form='rptboth']"),
    ("fermata", "Fermata (corona)", "fermata"),
    ("signum.congruentiae", "Signum congruentiae", "dir[@type='signum-congruentiae']"),
    ("stem", "Stem (separately tagged)", "note/@stem.dir"),
    ("ledger", "Ledger line", "note/@loc"),
    ("other", "Other / unsure", ""),
]
SYMBOL_CLASSES: dict[str, dict] = {cid: {"label": label, "mei": mei} for cid, label, mei in _S}

# Known licences: id -> (name, url, allows commercial use?, needs attribution?)
LICENCES: dict[str, dict] = {
    "PDM-1.0": {"name": "Public Domain Mark 1.0", "url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "commercial": True, "attribution": False},
    "CC0-1.0": {"name": "CC0 1.0", "url": "https://creativecommons.org/publicdomain/zero/1.0/",
                "commercial": True, "attribution": False},
    "CC-BY-4.0": {"name": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/",
                  "commercial": True, "attribution": True},
    "CC-BY-SA-4.0": {"name": "CC BY-SA 4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/",
                     "commercial": True, "attribution": True},
    "CC-BY-ND-4.0": {"name": "CC BY-ND 4.0", "url": "https://creativecommons.org/licenses/by-nd/4.0/",
                     "commercial": True, "attribution": True},
    "CC-BY-NC-4.0": {"name": "CC BY-NC 4.0", "url": "https://creativecommons.org/licenses/by-nc/4.0/",
                     "commercial": False, "attribution": True},
    "CC-BY-NC-SA-4.0": {"name": "CC BY-NC-SA 4.0", "url": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
                        "commercial": False, "attribution": True},
    "CC-BY-NC-ND-4.0": {"name": "CC BY-NC-ND 4.0", "url": "https://creativecommons.org/licenses/by-nc-nd/4.0/",
                        "commercial": False, "attribution": True},
    "NoC-NC": {"name": "No Copyright - Non-Commercial Use Only",
               "url": "http://rightsstatements.org/vocab/NoC-NC/1.0/", "commercial": False, "attribution": True},
    "NoC-OKLR": {"name": "No Copyright - Other Known Legal Restrictions",
                 "url": "http://rightsstatements.org/vocab/NoC-OKLR/1.0/", "commercial": False, "attribution": True},
    "InC": {"name": "In Copyright", "url": "http://rightsstatements.org/vocab/InC/1.0/",
            "commercial": False, "attribution": True},
    "InC-EDU": {"name": "In Copyright - Educational Use Permitted",
                "url": "http://rightsstatements.org/vocab/InC-EDU/1.0/", "commercial": False, "attribution": True},
    "owner": {"name": "Owner's own material", "url": "", "commercial": True, "attribution": False},
    "unknown": {"name": "Unknown", "url": "", "commercial": None, "attribution": True},
}


def licence_from_url(url: str | None) -> str | None:
    """Recognise a licence or rights-statement link (any version / language / http(s))."""
    if not url or not isinstance(url, str):
        return None
    u = url.strip().lower().replace("https://", "http://").rstrip("/")
    for frag, lid in (("publicdomain/mark", "PDM-1.0"), ("publicdomain/zero", "CC0-1.0"),
                      ("licenses/by-nc-nd", "CC-BY-NC-ND-4.0"), ("licenses/by-nc-sa", "CC-BY-NC-SA-4.0"),
                      ("licenses/by-nc", "CC-BY-NC-4.0"), ("licenses/by-nd", "CC-BY-ND-4.0"),
                      ("licenses/by-sa", "CC-BY-SA-4.0"), ("licenses/by", "CC-BY-4.0"),
                      ("vocab/noc-nc", "NoC-NC"), ("vocab/noc-oklr", "NoC-OKLR"), ("vocab/inc-edu", "InC-EDU"),
                      ("vocab/inc", "InC")):
        if frag in u:
            return lid
    return None

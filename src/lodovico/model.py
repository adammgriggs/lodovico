"""The project data model, checked strictly with Pydantic.

Nothing can be saved with a missing or impossible value: a region outside its
page, a page pointing at a source that does not exist, a duplicate id, and so on.

The project, and each print or manuscript in it, can name a recognition
profile. The profile id is stored here; the weights themselves live in the
profile folder, so renaming a profile never breaks these links.

Lyric underlay syllables are stored as their own list: each one has a box
under a staff, the printed text, continuation flags, and the note it belongs
to. The same syllable is also copied onto that note's lyric slot.
"""

from __future__ import annotations

import math
import re
import unicodedata
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import PROJECT_SCHEMA_VERSION, __version__

ID_RE = r"^[a-z]{1,8}-[0-9]{4,9}$"
SHA_RE = r"^[0-9a-f]{64}$"
REL_RE = r"^(sources|derived)/[^/\\]+$"
from .vocab import LICENCES, REGION_KINDS, SYMBOL_CLASSES  # noqa: E402,F401


def _default_profile() -> str:
    """The shipped profile for early printed mensural music.

    Load the profile settings only when a project is read or created, because
    the profile settings module itself uses the project definitions in this file.
    """
    from .symbols.profiles import BASE_ID
    return BASE_ID


def _normalise_profile(v: str) -> str:
    """Check a saved profile id and translate the shipped profile's former name.

    The shipped profile was renamed to distinguish it from a planned second
    notation family, an orchestral-part reader.
    """
    from .symbols.profiles import PROFILE_ID_RE, canonical_profile_id
    if not PROFILE_ID_RE.fullmatch(v):
        raise ValueError("bad profile id")
    return canonical_profile_id(v)
Format = Literal["png", "jpeg", "tiff", "pdf"]


_BIDI = re.compile("[\u202a-\u202e\u2066-\u2069\u200e\u200f\ufeff]")


def edit_time() -> str:
    """UTC time of a correction, as 2026-12-01T14:59:20Z (an MEI NMTOKEN: no '+')."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def clean_text(value: str, max_chars: int = 200) -> str:
    """Normalise user-supplied text: NFC, no control characters, trimmed, length-limited."""
    if value is None:
        return ""
    s = unicodedata.normalize("NFC", str(value))
    s = "".join(" " if ch in "\t\n\r" else ch for ch in s
                if ch in "\t\n\r" or unicodedata.category(ch) not in ("Cc", "Cs", "Co", "Cn"))
    s = _BIDI.sub("", s)  # bidirectional overrides can disguise text
    s = re.sub(r"\s+", " ", s).strip()
    return s[:max_chars]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=True, str_max_length=2000)


def _web_url(v: str | None) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > 4096 or not re.match(r"^https?://[^\s]+$", v):
        raise ValueError("not a web link")
    return v


class Rights(_Strict):
    """Licence and attribution of a source's images (they travel with any exported dataset)."""
    licence: str = Field(default="unknown", max_length=40)
    licence_url: str | None = None
    attribution: str = Field(default="", max_length=500)
    source_url: str | None = None
    commercial: bool | None = None     # None: follow the licence
    note: str = Field(default="", max_length=500)

    @field_validator("licence")
    @classmethod
    def _lic(cls, v: str) -> str:
        v = clean_text(v, 40)
        if v not in LICENCES and v != "custom":
            raise ValueError("unknown licence")
        return v

    @field_validator("licence_url", "source_url")
    @classmethod
    def _urls(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return _web_url(v)

    @field_validator("attribution", "note")
    @classmethod
    def _txt(cls, v: str) -> str:
        return clean_text(v, 500)

    def allows_commercial(self) -> bool:
        if self.commercial is not None:
            return self.commercial
        return bool(LICENCES.get(self.licence, {}).get("commercial", False))


class SourceFile(_Strict):
    id: str = Field(pattern=ID_RE)
    stored: str = Field(pattern=REL_RE)
    original_name: str = Field(min_length=1, max_length=300)
    format: Format
    size: int = Field(gt=0)
    sha256: str = Field(pattern=SHA_RE)
    total_pages: int = Field(ge=1)
    imported_at: str
    rights: Rights | None = None


class IIIFOrigin(_Strict):
    """Where a page came from, when it was imported from a IIIF manifest."""
    manifest: str | None = None
    canvas: str | None = None
    image: str | None = None
    canvas_label: str = Field(default="", max_length=300)

    @field_validator("manifest", "canvas", "image")
    @classmethod
    def _urls(cls, v):
        return _web_url(v)


class Page(_Strict):
    id: str = Field(pattern=ID_RE)
    source_id: str = Field(pattern=ID_RE)
    index_in_source: int = Field(ge=0)
    label: str = Field(max_length=300)   # printed page number or folio, such as 13 or 13v
    book_id: str = Field(default="", max_length=20)
    kind: Literal["music", "title", "index", "blank", "other"] = "music"
    width: int = Field(gt=0, le=1_000_000)
    height: int = Field(gt=0, le=1_000_000)
    image: str = Field(pattern=REL_RE)
    image_sha256: str = Field(pattern=SHA_RE)
    derived: bool
    original_mode: str = Field(max_length=20)
    orientation: int = Field(ge=1, le=8, default=1)
    turned: Literal[0, 90, 180, 270] = 0   # turned in Lodovico (clockwise) after import, at the person's request
    dpi: float | None = None
    notes: list[str] = Field(default_factory=list)
    iiif: IIIFOrigin | None = None
    # The exchange item this page was fetched from, or empty on an ordinary page.
    exchange_id: str = Field(default="", max_length=16)

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        return clean_text(v, 300)

    @field_validator("book_id")
    @classmethod
    def _book(cls, v: str) -> str:
        if v and not re.fullmatch(ID_RE, v):
            raise ValueError("bad book id")
        return v

    @field_validator("dpi")
    @classmethod
    def _dpi_ok(cls, v):
        if v is not None and (not math.isfinite(v) or v <= 0 or v > 100_000):
            raise ValueError("impossible resolution")
        return v

    @field_validator("exchange_id")
    @classmethod
    def _exchange_id(cls, v: str) -> str:
        v = (v or "").strip()
        if v and not re.fullmatch(r"[0-9a-f]{16}", v):
            raise ValueError("bad exchange id")
        return v


POS_MIN, POS_MAX = -12, 20      # staff positions: 0 = bottom line, 8 = top line, ledger lines beyond


def found_by_reader(origin: str) -> bool:
    """A region a detector made (origin such as "symbols-1"), not one the person added
    ("" for drawn, "user", "user-click", ...)."""
    return bool(origin) and origin != "user" and not origin.startswith("user-")


def has_position(cls: str) -> bool:
    """Symbol classes whose staff position is a pitch the person may set and step."""
    return cls.startswith("note.") or cls.startswith("accid.") or cls == "custos"


def has_stem(cls: str) -> bool:
    """A note that carries a stem the person can turn: maxima, longa, minim,
    semiminim, fusa or semifusa, including a coloured one."""
    base = cls[:-8] if (cls or "").endswith(".colored") else (cls or "")
    return base in ("note.maxima", "note.longa", "note.minima", "note.semiminima", "note.fusa", "note.semifusa")


def _accidental_cls(cls: str) -> bool:
    return (cls or "").startswith("accid.")


# Optional yes/no marks the person can set on a symbol. Each row names the
# stored field, the MEI token prefix, which classes may keep the mark, and
# the error texts used when a value is refused.
BOOL_SYMBOL_ATTRS = (
    {
        "field": "heeded",
        "mei": "heeded",
        "allowed": _accidental_cls,
        "model_error": "only accidentals are heeded or unheeded",
        "type_error": "Heeded must be true or false.",
        "class_error": "Only accidentals can be heeded or unheeded.",
    },
    {
        "field": "key_signature",
        "mei": "key-signature",
        "allowed": _accidental_cls,
        "model_error": "only accidentals can be marked as a key signature or not",
        "type_error": "Say whether this accidental is a key signature: true, false, or leave it unset.",
        "class_error": "Only accidentals can be marked as a key signature or not.",
    },
    {
        "field": "stem_up",
        "mei": "stem-up",
        "allowed": has_stem,
        "model_error": "only a stemmed note can record which way the stem goes",
        "type_error": "Say whether the stem goes up: true, false, or leave it unset.",
        "class_error": "Only a maxima, longa, minim, semiminim, fusa or semifusa can record which way the stem goes.",
    },
)
BOOL_SYMBOL_ATTR = {row["field"]: row for row in BOOL_SYMBOL_ATTRS}


def stores_place(cls: str) -> bool:
    """The person may record the line or space this symbol is drawn on.

    For a note, accidental or custos that record is also the pitch. For a clef
    it is the clef's line. For a rest, dot, fermata or similar sign it is only
    where the sign sits. A ligature is several notes and is not one staff step.
    """
    if not cls or cls.startswith("ligature"):
        return False
    return cls in SYMBOL_CLASSES


def pitch_position(cls: str, pos: int | None) -> int | None:
    """A stored staff position the pitch reader should obey.

    A rest, dot, fermata or similar sign stores a position only so it can be
    drawn on the line or space the person chose. That position is not a pitch,
    so this returns None. A clef's position is its line, and it is obeyed.
    """
    if isinstance(pos, bool) or not isinstance(pos, int):
        return None
    if not POS_MIN <= pos <= POS_MAX:
        return None
    if has_position(cls) or (cls or "").startswith("clef."):
        return pos
    return None


class Region(_Strict):
    id: str = Field(pattern=ID_RE)
    page_id: str = Field(pattern=ID_RE)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)
    rotate: float = 0.0
    label: str = Field(default="", max_length=200)
    kind: str = "music"
    status: Literal["confirmed", "suggested"] = "confirmed"
    confidence: float | None = None    # 0..1 for automatic suggestions
    origin: str = Field(default="", max_length=40)   # e.g. "layout-1" for the layout detector
    cls: str = Field(default="", max_length=40)      # symbol class, for kind "symbol"
    # Corrections by the person (kind "symbol" only; see docs/CORRECTIONS.md):
    pos: int | None = Field(default=None, ge=POS_MIN, le=POS_MAX)  # staff position set by hand (0 = bottom line)
    heeded: bool | None = None                       # accidental heeded / unheeded, set by hand (None = default)
    # The user's say on whether this accidental belongs to the key signature.
    # None = follow Lodovico's reading. True = it is part of the signature.
    # False = it is not; it is a source accidental on the note that follows.
    key_signature: bool | None = None
    # The user's say on which way a stemmed note's stem goes.
    # None = follow the printed box (or the usual rule). True = stem up.
    # False = stem down. Only minima, semiminima, fusa and semifusa keep this.
    stem_up: bool | None = None
    # Notes the person has joined into one ligature share this group name.
    # Empty means the note stands alone. Only a note may carry a group name.
    ligature: str | None = Field(default=None, max_length=40)
    edited: str = Field(default="", max_length=40)   # when the person last corrected this symbol (UTC, ...Z)
    was: str = Field(default="", max_length=40)      # the class the reader gave, before the person changed it
    # "reading": Lodovico misread the page (may train the staff reader).
    # "emendation": the source itself is wrong (never trains the reader).
    intent: Literal["", "reading", "emendation"] = ""
    # A clef the person has marked as a real change of clef. Linking the
    # opening clefs of a voice does not overwrite it.
    clef_change: bool = False
    # Lyric syllables attached to this note (copied from the underlay list).
    lyrics: list[dict] = Field(default_factory=list, max_length=32)
    # Reserved for later figured bass: stacked figures on this bass note.
    figured_bass: list[dict] = Field(default_factory=list, max_length=32)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in REGION_KINDS:
            raise ValueError("unknown region kind")
        return v

    @field_validator("confidence")
    @classmethod
    def _conf(cls, v):
        if v is None:
            return v
        if not math.isfinite(v) or not 0 <= v <= 1:
            raise ValueError("confidence must be between 0 and 1")
        return round(float(v), 3)

    @field_validator("origin")
    @classmethod
    def _origin(cls, v: str) -> str:
        if v and not re.fullmatch(r"[a-z0-9._-]{1,40}", v):
            raise ValueError("bad origin")
        return v

    @model_validator(mode="after")
    def _cls_ok(self):
        if self.kind == "symbol":
            if self.cls and self.cls not in SYMBOL_CLASSES:
                raise ValueError("unknown symbol class")
            if self.was and self.was not in SYMBOL_CLASSES:
                raise ValueError("unknown original symbol class")
            if self.pos is not None and not stores_place(self.cls):
                raise ValueError("this symbol cannot record a staff position")
            for spec in BOOL_SYMBOL_ATTRS:
                if getattr(self, spec["field"]) is not None and not spec["allowed"](self.cls):
                    raise ValueError(spec["model_error"])
            if self.intent not in ("", "reading", "emendation"):
                raise ValueError("intent must be reading or emendation")
            if self.ligature:
                if not str(self.cls or "").startswith("note."):
                    raise ValueError("only a note can belong to a ligature group")
                if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", self.ligature):
                    raise ValueError("bad ligature group name")
        elif (self.cls or self.was or self.pos is not None
              or any(getattr(self, spec["field"]) is not None for spec in BOOL_SYMBOL_ATTRS)
              or self.intent or self.clef_change or self.lyrics or self.figured_bass
              or self.ligature):
            raise ValueError("only symbol regions have a symbol class, position or accidental setting")
        if self.clef_change and not (self.kind == "symbol" and str(self.cls).startswith("clef.")):
            raise ValueError("only a clef can be marked as a deliberate clef change")
        if self.edited and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", self.edited):
            raise ValueError("bad edit time")
        return self

    @field_validator("rotate")
    @classmethod
    def _rot(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("rotation must be a number")
        v = round(float(v) % 360.0, 4)
        return 0.0 if v == 360.0 else v

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        return clean_text(v, 200)


class Opening(_Strict):
    id: str = Field(pattern=ID_RE)
    verso: str = Field(pattern=ID_RE)
    recto: str = Field(pattern=ID_RE)


CORRECTION_TYPES = ("accidental-position", "accidental-side", "clef-shift", "pitch", "duration", "other")


class Correction(_Strict):
    """An editorial correction of an error in the source (sic / corr).

    The diplomatic reading (what the print or manuscript actually shows) is never
    changed: the recognised symbols stay as they are, and this record says what the
    editor reads instead, who says so, and why. Examples: an accidental printed a step
    too high or on the wrong side of its note; a passage under a wrong clef, shifted by
    a constant interval (``interval`` in diatonic steps, + = up).
    """
    id: str = Field(pattern=ID_RE)
    page_id: str = Field(pattern=ID_RE)
    targets: list[str] = Field(default_factory=list, max_length=500)   # region ids (symbols, music areas)
    type: Literal[CORRECTION_TYPES] = "other"  # type: ignore[valid-type]
    sic: str = Field(default="", max_length=500)       # the source's reading, described
    corr: str = Field(default="", max_length=500)      # the editorial reading
    interval: int | None = Field(default=None, ge=-14, le=14)
    resp: str = Field(default="", max_length=200)      # who is responsible (name or initials)
    note: str = Field(default="", max_length=2000)     # why
    status: Literal["proposed", "accepted", "rejected"] = "proposed"
    origin: str = Field(default="manual", max_length=40, pattern=r"^[a-z0-9._-]{0,40}$")
    created: str = Field(default="", max_length=40)

    @field_validator("targets")
    @classmethod
    def _targets(cls, v: list[str]) -> list[str]:
        out = []
        for t in v:
            if not isinstance(t, str) or not re.fullmatch(ID_RE, t):
                raise ValueError("a correction target is not a valid region id")
            if t not in out:
                out.append(t)
        return out

    @field_validator("sic", "corr", "resp", "note")
    @classmethod
    def _text(cls, v: str) -> str:
        return clean_text(v, 2000)


class Rejection(_Strict):
    """A suggestion the person rejected. Later detections do not suggest it again (matched by
    kind and overlap). Kept per page; also useful later as a 'not this' example."""
    page_id: str = Field(pattern=ID_RE)
    kind: str = Field(max_length=20)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)
    origin: str = Field(default="", max_length=40, pattern=r"^[a-z0-9._-]{0,40}$")
    rejected: str = Field(default="", max_length=40)


class StaffCheck(_Strict):
    """A staff the person has explicitly marked as checked.

    Checked staves are positive examples for the optional staff reader. A staff
    that merely has no edits is not checked. ``staff`` is 0-based, in the order
    the staff finder saved. ``checked`` is the UTC time, or empty when cleared.
    """
    page_id: str = Field(pattern=ID_RE)
    staff: int = Field(ge=0, le=400)
    checked: str = Field(default="", max_length=40)

    @field_validator("checked")
    @classmethod
    def _when(cls, v: str) -> str:
        if v and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", v):
            raise ValueError("bad check time")
        return v


class PieceInfo(_Strict):
    """What the piece is, kept with the project and written into the MEI header
    and the MuseScore file. Empty strings mean 'not filled in'.

    The older names ``part``, ``imprint`` and ``place`` stay so existing screens
    still save; the meaning layer also reads ``part_name``, ``source_title``
    and ``printer_place``.
    """
    composer: str = Field(default="", max_length=300)
    parts: int | None = Field(default=None, ge=1, le=64)
    part: str = Field(default="", max_length=200)
    part_name: str = Field(default="", max_length=200)
    imprint: str = Field(default="", max_length=300)
    source_title: str = Field(default="", max_length=300)
    year: str = Field(default="", max_length=40)
    place: str = Field(default="", max_length=200)
    printer_place: str = Field(default="", max_length=200)
    library: str = Field(default="", max_length=300)
    shelfmark: str = Field(default="", max_length=200)
    source_url: str = Field(default="", max_length=4096)
    language: str = Field(default="Latin", max_length=80)
    editor: str = Field(default="", max_length=300)
    section: str = Field(default="", max_length=200)
    voices: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)
    continuo: bool = False

    @field_validator("composer", "part", "part_name", "imprint", "source_title", "year", "place",
                     "printer_place", "library", "shelfmark", "language", "editor", "section",
                     "voices", "notes")
    @classmethod
    def _text(cls, v: str) -> str:
        return clean_text(v, 2000)

    @field_validator("source_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            return ""
        if not _web_url(v):
            raise ValueError("not a web link")
        return v


PAGE_KINDS = ("music", "title", "index", "blank", "other")
SOURCE_KINDS = ("print", "manuscript")
#: First format that stores sources, books, pieces and a working set.
COLLATION_SCHEMA = 8


class Source(_Strict):
    """A print or a manuscript in the project. Its partbooks belong to it.

    This is not an imported file (those stay in ``sources`` as ``SourceFile``).
    The adapted staff reader for this source is stored apart from the others,
    so a print and a manuscript never teach each other.
    """
    id: str = Field(pattern=ID_RE)
    name: str = Field(min_length=1, max_length=200)
    siglum: str = Field(default="", max_length=200)  # siglum or library shelfmark
    kind: Literal["print", "manuscript"] = "print"
    # Which recognition profile this print or manuscript uses. Empty means
    # "use the project's profile". The id never changes when the profile is renamed.
    profile_id: str = Field(default="", max_length=20)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = clean_text(v, 200)
        if not v:
            raise ValueError("a source needs a name")
        return v

    @field_validator("siglum")
    @classmethod
    def _siglum(cls, v: str) -> str:
        return clean_text(v, 200)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in SOURCE_KINDS:
            raise ValueError("a source is a print or a manuscript")
        return v

    @field_validator("profile_id")
    @classmethod
    def _profile(cls, v: str) -> str:
        v = (v or "").strip()
        # An empty value still means that this source follows the project's choice.
        return _normalise_profile(v) if v else v


class Book(_Strict):
    """A partbook or other named group of pages (Canto, Alto, Basso per l'organo, …)."""
    id: str = Field(pattern=ID_RE)
    name: str = Field(min_length=1, max_length=200)
    holding_id: str = Field(default="", max_length=20)  # the print or manuscript this book belongs to

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = clean_text(v, 200)
        if not v:
            raise ValueError("a book needs a name")
        return v

    @field_validator("holding_id")
    @classmethod
    def _holding(cls, v: str) -> str:
        if v and not re.fullmatch(ID_RE, v):
            raise ValueError("bad source id")
        return v


class Piece(_Strict):
    """A named set of pages across books, such as one piece in a collection of partbooks.

    A page may belong to more than one piece: pieces often start or end mid-page.
    This is not the bibliographic record (that is ``PieceInfo`` on the project).
    """
    id: str = Field(pattern=ID_RE)
    name: str = Field(min_length=1, max_length=200)
    pages: list[str] = Field(default_factory=list, max_length=5000)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = clean_text(v, 200)
        if not v:
            raise ValueError("a piece needs a name")
        return v

    @field_validator("pages")
    @classmethod
    def _pages(cls, v: list[str]) -> list[str]:
        out = []
        for pid in v:
            if not isinstance(pid, str) or not re.fullmatch(ID_RE, pid):
                raise ValueError("a piece page is not a valid page id")
            if pid not in out:
                out.append(pid)
        return out


class UnderlaySyllable(_Strict):
    """One printed lyric syllable sitting under a staff.

    ``text`` is what the person currently reads. ``printed`` is what OCR (or
    the first reading) saw. ``extends_word`` and ``hyphen_after`` keep the
    source's own breaks so a later LilyPond export can write ``--`` at a
    confirmed continuation. ``note_id`` is the note this syllable belongs to.
    """
    id: str = Field(pattern=ID_RE)
    page_id: str = Field(pattern=ID_RE)
    staff: int = Field(ge=0, le=400)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)
    text: str = Field(default="", max_length=80)
    printed: str = Field(default="", max_length=80)
    note_id: str = Field(default="", max_length=20)
    extends_word: bool = False
    hyphen_after: bool = False
    word_end: bool = False
    editorial: bool = False
    status: Literal["confirmed", "suggested"] = "suggested"
    confidence: float | None = None
    origin: str = Field(default="", max_length=40)
    language: str = Field(default="latin", max_length=40)
    edited: str = Field(default="", max_length=40)

    @field_validator("text", "printed")
    @classmethod
    def _txt(cls, v: str) -> str:
        return clean_text(v, 80)

    @field_validator("note_id")
    @classmethod
    def _note(cls, v: str) -> str:
        if v and not re.fullmatch(ID_RE, v):
            raise ValueError("bad note id")
        return v

    @field_validator("origin")
    @classmethod
    def _origin(cls, v: str) -> str:
        if v and not re.fullmatch(r"[a-z0-9._-]{1,40}", v):
            raise ValueError("bad origin")
        return v

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str) -> str:
        return clean_text(v, 40) or "latin"

    @field_validator("confidence")
    @classmethod
    def _conf(cls, v):
        if v is None:
            return v
        if not math.isfinite(v) or not 0 <= v <= 1:
            raise ValueError("confidence must be between 0 and 1")
        return round(float(v), 3)

    @field_validator("edited")
    @classmethod
    def _when(cls, v: str) -> str:
        if v and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", v):
            raise ValueError("bad edit time")
        return v


class Counters(_Strict):
    source: int = 0
    page: int = 0
    region: int = 0
    opening: int = 0
    correction: int = 0
    book: int = 0
    piece: int = 0
    holding: int = 0
    syllable: int = 0


class ProjectData(_Strict):
    # Whole-project consistency is checked on every save (Project._commit), not on each
    # assignment, so a change touching several lists can be made step by step.
    model_config = ConfigDict(extra="ignore", validate_assignment=False, str_max_length=2000)

    format: Literal["lodovico-project"] = "lodovico-project"
    schema_version: int = PROJECT_SCHEMA_VERSION
    app_version: str = __version__
    project_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    title: str = Field(default="", max_length=300)
    piece: PieceInfo = Field(default_factory=PieceInfo)
    rights: str = "All rights reserved by the project author. Private and unpublished."
    created: str
    modified: str
    generation: int = Field(ge=0, default=0)
    counters: Counters = Field(default_factory=Counters)
    sources: list[SourceFile] = Field(default_factory=list)  # imported files
    holdings: list[Source] = Field(default_factory=list)    # prints and manuscripts
    books: list[Book] = Field(default_factory=list)
    pieces: list[Piece] = Field(default_factory=list)
    # Pages recognition, learning and training export may use, in reading order.
    working: list[str] = Field(default_factory=list)
    pages: list[Page] = Field(default_factory=list)
    regions: list[Region] = Field(default_factory=list)
    openings: list[Opening] = Field(default_factory=list)
    corrections: list[Correction] = Field(default_factory=list)
    rejections: list[Rejection] = Field(default_factory=list)
    # Which reader Find symbols uses, and whether this project may adapt a private copy.
    # New projects read each whole staff. The symbol-box reader remains available.
    recogniser: Literal["detector", "staff-ctc"] = "staff-ctc"
    learn_recogniser: bool = False
    staff_checks: list[StaffCheck] = Field(default_factory=list)
    # Named recognition profile. The default is the read-only base-mensural
    # profile (the shipped readers for early printed mensural music).
    # The longer name leaves room for the planned orchestral-part reader.
    profile_id: str = Field(default_factory=_default_profile, max_length=20)
    # Printed lyric syllables, each linked to a note when alignment has run.
    underlay: list[UnderlaySyllable] = Field(default_factory=list)
    # Exchange item ids already uploaded from this project.
    exchange_sent: list[str] = Field(default_factory=list)

    @field_validator("exchange_sent")
    @classmethod
    def _exchange_sent(cls, v):
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("sent exchange ids must be a list")
        out = []
        for item in v:
            if not isinstance(item, str) or not re.fullmatch(r"[0-9a-f]{16}", item):
                raise ValueError("bad sent exchange id")
            if item not in out:
                out.append(item)
        return out

    @field_validator("recogniser", mode="before")
    @classmethod
    def _recogniser(cls, v):
        # A saved project that names a removed whole-staff reader opens with
        # the current one. A project that chose symbol boxes keeps that choice.
        # Opening changes nothing on disk; the next save records the new name.
        from .symbols.profiles import canonical_recogniser
        return canonical_recogniser(v)

    @field_validator("profile_id")
    @classmethod
    def _profile_id(cls, v: str) -> str:
        default = _default_profile()
        v = (v or default).strip() or default
        # Older projects naming the former shipped profile open on the renamed
        # one. The project file itself changes the next time it is saved.
        return _normalise_profile(v)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        return clean_text(v, 300)

    def _migrate_collation(self) -> bool:
        """Give an older project one print, one book, and put every page in the working set.

        Returns True when pages had to be filed into a book. The file on disk
        is left alone until the next save, which writes the current format.
        The adapted reader, if the project already has one, is claimed by this
        print when the project is saved.
        """
        if not self.holdings:
            name = clean_text(self.title, 200) or "Source"
            siglum = clean_text(self.piece.shelfmark, 200) if self.piece else ""
            self.holdings.append(Source(id=self.next_id("holding"), name=name, siglum=siglum, kind="print"))
        home_holding = self.holdings[0].id
        filed = False
        if self.pages and (not self.books or any(not p.book_id for p in self.pages)):
            if not self.books:
                bname = clean_text(self.title, 200) or "Pages"
                self.books.append(Book(id=self.next_id("book"), name=bname, holding_id=home_holding))
            for p in self.pages:
                if not p.book_id:
                    p.book_id = self.books[0].id
            filed = True
        for b in self.books:
            if not b.holding_id:
                b.holding_id = home_holding
        return filed

    @model_validator(mode="after")
    def _consistent(self) -> "ProjectData":
        assigned = self._migrate_collation()
        # Pages that had never been filed (an older project, or one rebuilt from
        # its MEI) were all being read. A working set the user has already
        # narrowed is left as it is.
        if assigned and not self.working:
            self.working = [p.id for p in self.pages]
        ids: set[str] = set()
        for coll in (self.sources, self.holdings, self.books, self.pieces, self.pages,
                     self.regions, self.openings, self.corrections, self.underlay):
            for item in coll:
                if item.id in ids:
                    raise ValueError(f"duplicate id {item.id}")
                ids.add(item.id)
        src = {s.id: s for s in self.sources}
        pages = {p.id: p for p in self.pages}
        book_ids = {b.id for b in self.books}
        holding_ids = {h.id for h in self.holdings}
        if not holding_ids:
            raise ValueError("the project has no source")
        for b in self.books:
            if b.holding_id not in holding_ids:
                raise ValueError(f"book {b.name} refers to missing source {b.holding_id}")
        seen_pages: set[tuple[str, int]] = set()
        for p in self.pages:
            if p.source_id not in src:
                raise ValueError(f"page {p.id} refers to missing source {p.source_id}")
            if p.index_in_source >= src[p.source_id].total_pages:
                raise ValueError(f"page {p.id} index beyond its source")
            key = (p.source_id, p.index_in_source)
            if key in seen_pages:
                raise ValueError(f"page {p.id} duplicates another page")
            seen_pages.add(key)
            if p.book_id not in book_ids:
                raise ValueError(f"page {p.id} refers to missing book {p.book_id}")
        per_page: dict[str, int] = {}
        for r in self.regions:
            pg = pages.get(r.page_id)
            if pg is None:
                raise ValueError(f"region {r.id} refers to missing page {r.page_id}")
            if r.x + r.w > pg.width or r.y + r.h > pg.height:
                raise ValueError(f"region {r.id} lies outside page {pg.id}")
            per_page[r.page_id] = per_page.get(r.page_id, 0) + 1
        for o in self.openings:
            if o.verso not in pages or o.recto not in pages:
                raise ValueError(f"opening {o.id} refers to a missing page")
            if o.verso == o.recto:
                raise ValueError(f"opening {o.id} uses the same page twice")
        reg_page = {r.id: r.page_id for r in self.regions}
        for c in self.corrections:
            if c.page_id not in pages:
                raise ValueError(f"correction {c.id} refers to missing page {c.page_id}")
            for t in c.targets:
                if reg_page.get(t) != c.page_id:
                    raise ValueError(f"correction {c.id} refers to region {t}, which is not on its page")
        for j in self.rejections:
            if j.page_id not in pages:
                raise ValueError(f"a rejected suggestion refers to missing page {j.page_id}")
        seen_staff: set[tuple[str, int]] = set()
        for sc in self.staff_checks:
            if sc.page_id not in pages:
                raise ValueError(f"a checked staff refers to missing page {sc.page_id}")
            key = (sc.page_id, sc.staff)
            if key in seen_staff:
                raise ValueError(f"staff {sc.staff} on {sc.page_id} is marked twice")
            seen_staff.add(key)
        seen_w: set[str] = set()
        working: list[str] = []
        for pid in self.working:
            if pid not in pages:
                raise ValueError(f"the working set refers to missing page {pid}")
            if pid not in seen_w:
                seen_w.add(pid)
                working.append(pid)
        self.working = working
        for pc in self.pieces:
            for pid in pc.pages:
                if pid not in pages:
                    raise ValueError(f"piece {pc.name} refers to missing page {pid}")
        notes = {r.id: r for r in self.regions if r.kind == "symbol"}
        for syl in self.underlay:
            pg = pages.get(syl.page_id)
            if pg is None:
                raise ValueError(f"underlay syllable {syl.id} refers to missing page {syl.page_id}")
            if syl.x + syl.w > pg.width or syl.y + syl.h > pg.height:
                raise ValueError(f"underlay syllable {syl.id} lies outside page {pg.id}")
            if syl.note_id:
                note = notes.get(syl.note_id)
                if note is None or note.page_id != syl.page_id:
                    raise ValueError(f"underlay syllable {syl.id} refers to missing note {syl.note_id}")
        return self

    def page(self, page_id: str) -> Page | None:
        return next((p for p in self.pages if p.id == page_id), None)

    def source(self, source_id: str) -> SourceFile | None:
        return next((s for s in self.sources if s.id == source_id), None)

    def holding(self, holding_id: str) -> Source | None:
        return next((h for h in self.holdings if h.id == holding_id), None)

    def next_id(self, kind: Literal["source", "page", "region", "opening", "correction", "book", "piece", "holding", "syllable"]) -> str:
        n = getattr(self.counters, kind) + 1
        existing = {x.id for x in (*self.sources, *self.holdings, *self.books, *self.pieces, *self.pages,
                                   *self.regions, *self.openings, *self.corrections, *self.underlay)}
        prefix = {"source": "src", "page": "p", "region": "r", "opening": "op", "correction": "c",
                  "book": "bk", "piece": "pc", "holding": "so", "syllable": "sy"}[kind]
        while f"{prefix}-{n:04d}" in existing:
            n += 1
        setattr(self.counters, kind, n)
        return f"{prefix}-{n:04d}"

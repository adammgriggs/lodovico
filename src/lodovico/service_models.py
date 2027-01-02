"""Request bodies for the local web service.

Each class is one JSON shape the screens send.
The checks here only look at types and sizes; the project rules live elsewhere.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class NewProject(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    title: str = Field(default="", max_length=300)


class OpenProject(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class ImportRequest(BaseModel):
    project: str = Field(min_length=1, max_length=4096)
    files: list[str] = Field(min_length=1, max_length=1000)
    pages: str | None = Field(default=None, max_length=10_000)
    dpi: int | None = Field(default=None, ge=10, le=1200)
    holding: str | None = Field(default=None, max_length=20)


class PathImport(BaseModel):
    files: list[str] = Field(min_length=1, max_length=1000)
    pages: str | None = Field(default=None, max_length=10_000)
    dpi: int | None = Field(default=None, ge=10, le=1200)
    holding: str | None = Field(default=None, max_length=20)


class UploadImport(BaseModel):
    uploads: list[str] = Field(min_length=1, max_length=1000)
    pages: str | None = Field(default=None, max_length=10_000)
    dpi: int | None = Field(default=None, ge=10, le=1200)
    holding: str | None = Field(default=None, max_length=20)


class IIIFImport(BaseModel):
    url: str = Field(min_length=1, max_length=4096)
    pages: str | None = Field(default=None, max_length=10_000)
    max_width: int | None = Field(default=None, ge=100, le=100_000)
    holding: str | None = Field(default=None, max_length=20)


class RegionRequest(BaseModel):
    project: str = Field(min_length=1, max_length=4096)
    page: str = Field(min_length=1, max_length=40)
    box: list[float] = Field(min_length=4, max_length=4)
    rotate: float = 0.0
    label: str = Field(default="", max_length=200)
    kind: str = Field(default="music", max_length=20)
    clip: bool = False


class RegionCreate(BaseModel):
    page: str = Field(min_length=1, max_length=40)
    box: list[float] = Field(min_length=4, max_length=4)
    rotate: float = 0.0
    label: str = Field(default="", max_length=200)
    kind: str = Field(default="music", max_length=20)
    clip: bool = False
    id: str | None = Field(default=None, max_length=20)
    cls: str = Field(default="", max_length=60)
    status: str = Field(default="confirmed", max_length=20)
    confidence: float | None = Field(default=None, ge=0, le=1)
    origin: str = Field(default="", max_length=40)
    pos: int | None = Field(default=None, ge=-12, le=20)
    heeded: bool | None = None
    key_signature: bool | None = None                         # null = follow Lodovico's reading
    stem_up: bool | None = None                               # null = follow the printed stem
    ligature: str | None = Field(default=None, max_length=40)  # shared group name, or null
    edited: str | None = Field(default=None, max_length=40)
    was: str = Field(default="", max_length=60)
    intent: str = Field(default="", max_length=20)
    clef_change: bool = False


class RestoreFields(BaseModel):
    status: str | None = Field(default=None, max_length=20)
    edited: str | None = Field(default=None, max_length=40)
    was: str | None = Field(default=None, max_length=60)
    intent: str | None = Field(default=None, max_length=20)


class RegionUpdate(BaseModel):
    project: str | None = Field(default=None, max_length=4096)
    box: list[float] | None = Field(default=None, min_length=4, max_length=4)
    rotate: float | None = None
    label: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=20)
    clip: bool = False
    cls: str | None = Field(default=None, max_length=60)
    status: str | None = Field(default=None, max_length=20)
    pos: int | None = Field(default=None, ge=-12, le=20)      # null = back to the measured position
    heeded: bool | None = None                                # null = back to the default
    key_signature: bool | None = None                         # true / false / null = follow the reading
    stem_up: bool | None = None                               # true / false / null = follow the printed stem
    ligature: str | None = Field(default=None, max_length=40)  # shared group name, empty or null to clear
    step: int | None = Field(default=None, ge=-8, le=8)       # pitch step from the current position
    restore: RestoreFields | None = None                      # undo: put provenance back exactly
    intent: str | None = Field(default=None, max_length=20)   # reading (misread) or emendation (source is wrong)
    clef_change: bool | None = None                           # a clef marked as a real change of clef


class PieceUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    composer: str | None = Field(default=None, max_length=300)
    parts: int | None = Field(default=None, ge=1, le=64)
    part: str | None = Field(default=None, max_length=200)
    imprint: str | None = Field(default=None, max_length=300)
    year: str | None = Field(default=None, max_length=40)
    place: str | None = Field(default=None, max_length=200)
    library: str | None = Field(default=None, max_length=300)
    shelfmark: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)
    language: str | None = Field(default=None, max_length=80)


class TrainingExport(BaseModel):
    out: str = Field(min_length=1, max_length=4096)
    allow_non_commercial: bool = False
    include_unknown: bool = False
    include_suggested: bool = False


class Suggestions(BaseModel):
    action: str = Field(pattern="^(accept|reject)$")
    ids: list[str] | None = Field(default=None, max_length=10_000)
    page: str | None = Field(default=None, max_length=40)
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    kind: str | None = Field(default=None, max_length=20)


class DetectRequest(BaseModel):
    pages: list[str] | None = Field(default=None, max_length=10_000)
    suggest: bool = True


class SymbolsRequest(BaseModel):
    pages: list[str] | None = Field(default=None, max_length=10_000)
    threshold: float = Field(default=0.3, ge=0.05, le=0.95)
    recogniser: str | None = Field(default=None, max_length=20)


class ReaderUpdate(BaseModel):
    recogniser: str | None = Field(default=None, max_length=20)
    learn: bool | None = None


class StaffCheckRequest(BaseModel):
    page: str = Field(min_length=1, max_length=40)
    staff: int = Field(ge=1, le=400)
    checked: bool = True


def _default_parent() -> str:
    """Use the shipped mensural profile when a new copy names no starting profile."""
    from .symbols.profiles import BASE_ID
    return BASE_ID


class ProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)
    parent_id: str | None = Field(default_factory=_default_parent, max_length=20)
    blank: bool = False


class ProfileRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class ProfileSelect(BaseModel):
    profile_id: str = Field(min_length=1, max_length=20)
    source_id: str | None = Field(default=None, max_length=20)


class TuneRequest(BaseModel):
    auto_branch: bool = False


class UnderlayRead(BaseModel):
    language: str | None = Field(default=None, max_length=80)


class UnderlayEdit(BaseModel):
    text: str | None = Field(default=None, max_length=80)
    hyphen_after: bool | None = None
    extends_word: bool | None = None
    split_at: int | None = Field(default=None, ge=1, le=79)


class UnderlayReconnect(BaseModel):
    note_id: str = Field(min_length=1, max_length=20)


class TurnRequest(BaseModel):
    degrees: Literal[90, 180, 270]


class RightsUpdate(BaseModel):
    licence: str = Field(min_length=1, max_length=40)
    licence_url: str = Field(default="", max_length=2000)
    attribution: str = Field(default="", max_length=500)
    source_url: str = Field(default="", max_length=2000)
    commercial: bool | None = None
    note: str = Field(default="", max_length=500)
    sources: list[str] | None = Field(default=None, max_length=10_000)


class ExportLodovico(BaseModel):
    name: str = Field(default="", max_length=200)


class ExportMscz(BaseModel):
    page: str | None = Field(default=None, max_length=40)
    piece: str | None = Field(default=None, max_length=200)
    working: bool = False
    name: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=300)
    label: str = Field(default="Voice", max_length=80)


class LyTemplateOptions(BaseModel):
    pitches: str = Field(default="relative", max_length=20)
    opening_clef: str = Field(default="parallel", max_length=20)
    key_time: str = Field(default="inside", max_length=20)
    breaks: bool = True
    tempo: bool = True


class LyTemplateBody(BaseModel):
    name: str = Field(default="", max_length=80)
    text: str = Field(min_length=1, max_length=64 * 1024)
    options: LyTemplateOptions | dict | None = None
    uniquify: bool = False


class LyTemplatePatch(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    text: str | None = Field(default=None, max_length=64 * 1024)
    options: LyTemplateOptions | dict | None = None


class LyTemplateActive(BaseModel):
    id: str = Field(min_length=1, max_length=40)


class LyTemplateImport(BaseModel):
    version: int = 1
    name: str = Field(default="", max_length=80)
    text: str = Field(min_length=1, max_length=64 * 1024)
    options: LyTemplateOptions | dict | None = None


class ExportLy(ExportMscz):
    label: str = Field(default="", max_length=80)
    breaks: bool | None = None
    staff: int | None = Field(default=None, ge=1)
    symbol: str | None = Field(default=None, max_length=40)
    template_id: str | None = Field(default=None, max_length=40)
    template: dict | None = None


class PreviewLy(BaseModel):
    page: str | None = Field(default=None, max_length=40)
    staff: int | None = Field(default=None, ge=1)
    symbol: str | None = Field(default=None, max_length=40)
    template: dict | None = None
    template_id: str | None = Field(default=None, max_length=40)


class BookCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    holding: str | None = Field(default=None, max_length=20)


class HoldingCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="print", max_length=20)
    siglum: str = Field(default="", max_length=200)
    profile_id: str = Field(default="", max_length=20)


class HoldingPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=20)
    siglum: str | None = Field(default=None, max_length=200)
    profile_id: str | None = Field(default=None, max_length=20)


class BookRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class BookMove(BaseModel):
    holding: str = Field(min_length=1, max_length=20)


class BookOrder(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


class PageMeta(BaseModel):
    label: str | None = Field(default=None, max_length=300)
    kind: str | None = Field(default=None, max_length=20)


class PageMove(BaseModel):
    pages: list[str] = Field(min_length=1, max_length=5000)
    book: str = Field(min_length=1, max_length=20)
    index: int | None = Field(default=None, ge=0, le=100_000)


class PagesRemove(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=10_000)


class PageOrder(BaseModel):
    book: str = Field(min_length=1, max_length=20)
    pages: list[str] = Field(min_length=1, max_length=5000)


class PieceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    pages: list[str] | None = Field(default=None, max_length=5000)


class PiecePatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    pages: list[str] | None = Field(default=None, max_length=5000)
    add: list[str] | None = Field(default=None, max_length=5000)
    remove: list[str] | None = Field(default=None, max_length=5000)


class WorkingUpdate(BaseModel):
    pages: list[str] | None = Field(default=None, max_length=20000)
    add: list[str] | None = Field(default=None, max_length=5000)
    remove: list[str] | None = Field(default=None, max_length=5000)
    piece: str | None = Field(default=None, max_length=200)


class ArchiveRef(BaseModel):
    upload: str = Field(min_length=1, max_length=40)


class ArchiveOpen(BaseModel):
    upload: str = Field(min_length=1, max_length=40)
    path: str = Field(min_length=1, max_length=4096)
    accept_damaged: bool = False


class ValidateRequest(BaseModel):
    repair: bool = False


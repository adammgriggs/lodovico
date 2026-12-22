"""The demo library: a few public sources that are good for trying Lodovico out.

Each entry records where the images come from, how they may be used, and how many pages
may be fetched at once. Some libraries ask that items are not bulk-downloaded, so an
entry can cap the pages per import; the cap also applies when the same manifest link is
pasted into an ordinary IIIF import. Nothing here is downloaded until you import it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class LibraryEntry:
    id: str
    title: str
    creator: str
    date: str
    holder: str
    shelfmark: str
    manifest: str
    viewer: str
    pages: int                      # canvases in the manifest when it was checked
    default_pages: str              # what an import takes when no pages are given
    max_pages: int                  # most pages one import may take
    rights: dict = field(default_factory=dict)   # recorded on the imported source (model.Rights)
    notes: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


ENTRIES: tuple[LibraryEntry, ...] = (
    LibraryEntry(
        id="gabrieli-1597-cantus-onb",
        title="Giovanni Gabrieli, Sacrae Symphoniae (Venice: Angelo Gardano, 1597), Cantus partbook, colour",
        creator="Giovanni Gabrieli (1554/57-1612)",
        date="1597",
        holder="Austrian National Library (ÖNB), Department of Music",
        shelfmark="SA.79.C.8/1 (the other partbooks are SA.79.C.8/2-12)",
        manifest="https://api.onb.ac.at/iiif/presentation/v3/manifest/13219345",
        viewer="https://viewer.onb.ac.at/13219345",
        pages=74,
        default_pages="32,36",
        max_pages=10,
        rights={"licence": "custom", "licence_url": "https://www.onb.ac.at/nutzung",
                "attribution": "Austrian National Library",
                "source_url": "https://api.onb.ac.at/iiif/presentation/v3/manifest/13219345",
                "commercial": None,
                "note": "reuse with credit (ÖNB); commercial use unconfirmed"},
        notes=("Google partnership (ABO) scan: the ÖNB asks that it is not bulk-downloaded, so one import "
               "takes at most 10 pages. Canvas n shows printed page n-5 (checked on canvases 10, 32, 36, 65). "
               "Commercial use is unconfirmed, so datasets leave these pages out unless you ask for "
               "non-commercial images. The IMSLP scan of this partbook is the same photograph, binarised."),
    ),
    LibraryEntry(
        id="petrucci-frottole-1-bsb",
        title="Ottaviano Petrucci (printer), Frottole libro primo (Venice, 1504)",
        creator="Various composers; printed by Ottaviano Petrucci",
        date="1504",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="bsb00082307",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00082307/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00082307",
        pages=0,
        default_pages="8-9",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00082307/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. Four pages of it are Lodovico's own test pages.",
    ),
)


def entries() -> list[LibraryEntry]:
    return list(ENTRIES)


def get(entry_id: str) -> LibraryEntry | None:
    return next((e for e in ENTRIES if e.id == entry_id), None)


def _norm(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    return u.split("://", 1)[-1].lower()


def find_by_manifest(url: str) -> LibraryEntry | None:
    n = _norm(url)
    return next((e for e in ENTRIES if _norm(e.manifest) == n), None)

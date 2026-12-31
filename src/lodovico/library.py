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
               "non-commercial images."),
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
    # Printed part-books from different printers and periods, oldest first.
    # They let users try the reader on different note shapes, layouts and paper conditions.
    # Several of these digitised volumes contain every part-book; the default pages are
    # from the part-book named in the title. Page numbers count the scanned images from 1.
    LibraryEntry(
        id="arcadelt-1539-cantus-bsb",
        title="Jacques Arcadelt, Il primo libro di madrigali d'Archadelt a quatro (Venice: Antonio Gardano, 1539), Cantus partbook",
        creator="Jacques Arcadelt (1504-1568)",
        date="1539",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="4 Mus.pr. 95 (bsb00071893)",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071893/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00071893",
        pages=267,
        default_pages="9-10",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071893/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. An early Venetian print in which the notes and staff lines were printed together. The madrigals open with large decorated initials, and the Italian words are printed beneath the music.",
    ),
    LibraryEntry(
        id="susato-1544-superius-bsb",
        title="Nicolas Gombert and others, Le cincquiesme livre contenant trente & deux chansons a cincq et a six parties (Antwerp: Tylman Susato, 1544), Superius partbook",
        creator="Nicolas Gombert and others; printed by Tylman Susato",
        date="1544",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="4 Mus.pr. 201#Beibd.4 (bsb00078695)",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00078695/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00078695",
        pages=169,
        default_pages="5-6",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00078695/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. Widely spaced staves with diamond-shaped notes and decorated initials. The French words sit well below the staves, on slightly yellowed paper.",
    ),
    LibraryEntry(
        id="scotto-1571-canto-bsb",
        title="Girolamo Scotto, Corona, il terzo libro delle canzoni alla napolitana a tre voci (Venice: Girolamo Scotto, 1571), Canto partbook",
        creator="Girolamo Scotto and others",
        date="1571",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="Mus.pr. 10#Beibd.6 (bsb00087018)",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00087018/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00087018",
        pages=98,
        default_pages="5-6",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00087018/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. A small upright page with heavy, dark printing. The note heads are thick and angular, and many short notes end in broad, dark flags.",
    ),
    LibraryEntry(
        id="lechner-1576-cantus-bsb",
        title="Leonhard Lechner, Motectae sacrae quatuor, quinque et sex vocum (Nuremberg: Katharina Gerlach & heirs of Johann von Berg, 1576), Cantus partbook",
        creator="Leonhard Lechner (1553-1606)",
        date="1576",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="4 Mus.pr. 105#Beibd.4 (bsb00094077)",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00094077/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00094077",
        pages=365,
        default_pages="7-8",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00094077/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. German music type on strongly browned, aged paper, with Latin words beneath the staves. This print uses printed natural signs.",
    ),
    LibraryEntry(
        id="raverii-1608-canto-bsb",
        title="Giovanni Gabrieli and others, Canzoni per sonare con ogni sorte di stromenti, libro primo (Venice: Alessandro Raverii, 1608), Canto partbook",
        creator="Giovanni Gabrieli and others; collected by Alessandro Raverii",
        date="1608",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="4 Mus.pr. 527 (bsb00074352)",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00074352/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00074352",
        pages=381,
        default_pages="10",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00074352/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. Crowded instrumental pages with many small notes and no sung words. Music printed on the other side of the paper shows through faintly between the staves.",
    ),
    LibraryEntry(
        id="viadana-1615-cantus-bsb",
        title="Lodovico Viadana, Centum sacri concentus (Frankfurt: Nikolaus Stein, 1615), Cantus partbook",
        creator="Lodovico Viadana (c. 1560-1627)",
        date="1615",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="4 Mus.pr. 830 (bsb00065876)",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00065876/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00065876",
        pages=247,
        default_pages="8-9",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00065876/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. A vocal partbook of sacred concertos for one voice, headed Cantus voce sola. The default pages are clean music pages with diamond-shaped notes and Latin words under the staves.",
    ),
    LibraryEntry(
        id="praetorius-1616-discantus-bsb",
        title="Bartholomaeus Praetorius, Newe liebliche Paduanen und Galliarden mit fünff Stimmen (Berlin: Martin Guth & Georg Runge, 1616), Discantus partbook",
        creator="Bartholomaeus Praetorius (c. 1590-1623)",
        date="1616",
        holder="Bayerische Staatsbibliothek, München (BSB)",
        shelfmark="Mus.pr. 9891 (bsb00091042)",
        manifest="https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00091042/manifest",
        viewer="https://www.digitale-sammlungen.de/view/bsb00091042",
        pages=141,
        default_pages="5-6",
        max_pages=10,
        rights={"licence": "PDM-1.0", "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "attribution": "München, Bayerische Staatsbibliothek",
                "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00091042/manifest",
                "commercial": True, "note": ""},
        notes="Public Domain Mark. Spacious dance pages with large diamond-shaped notes, elaborate clefs and a few empty staves at the end. The default pages are headed Cantus, another name for the same upper voice.",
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

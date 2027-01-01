"""Look up a printed source in docs/SOURCES.md and read its licence."""
from __future__ import annotations

import re
from pathlib import Path

OPEN = {"PDM-1.0", "CC0-1.0"}


def _licence_of(block: str) -> str:
    text = block.lower()
    if "cc0" in text:
        return "CC0-1.0"
    if "public domain" in text or "pdm" in text:
        return "PDM-1.0"
    m = re.search(r"licence:\s*([^\n]+)", block, re.I)
    return (m.group(1).strip() if m else "unknown")


def load_sources(path: Path) -> list[dict]:
    """Each ### heading in SOURCES.md, with holding, url and licence."""
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"\n### ", text)
    out = []
    for part in parts[1:]:
        title = part.splitlines()[0].strip()
        holding = ""
        url = ""
        shelf = ""
        hm = re.search(r"Holding:\s*(.+)", part)
        if hm:
            holding = hm.group(1).strip()
            sm = re.search(r"shelfmark\s+(.+)$", holding)
            if sm:
                shelf = sm.group(1).strip()
        um = re.search(r"\((https?://[^)]+)\)", part)
        if um:
            url = um.group(1)
        out.append({
            "title": title,
            "holding_library": holding.split(",")[0].strip() if holding else "",
            "shelfmark": shelf,
            "url": url,
            "licence": _licence_of(part),
            "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/"
            if _licence_of(part) == "PDM-1.0" else (
                "https://creativecommons.org/publicdomain/zero/1.0/" if _licence_of(part) == "CC0-1.0" else ""),
            "block": part,
        })
    return out


def _copy_ids(text: str) -> set[str]:
    """Read the library's identifier for each digital copy mentioned in the text.

    The same copy can have different links (for example with or without /en/),
    but its identifier stays the same.
    """
    text = text.lower()
    found = set(re.findall(r"(?<![a-z0-9])(?:bsb[0-9]+|e-rara-[0-9]+)(?![0-9])", text))
    for number in re.findall(r"(?:viewer\.onb\.ac\.at/|api\.onb\.ac\.at/iiif/presentation/v3/manifest/)([0-9]+)", text):
        found.add("onb:" + number)
    return found


def find_source(sources: list[dict], name: str, printed: str = "") -> dict | None:
    """Find the documented book that a staff came from, or return nothing.

    A detailed page description usually names the library's digital copy; that
    identifier must point to exactly one documented book. If it has no such
    identifier, use the print's title, year and holding library instead. This
    only identifies the book: the licence always comes from docs/SOURCES.md,
    never from the description supplied with the staff.
    """
    needle = (name or "").strip().lower()
    if not needle:
        return None

    ids = _copy_ids(needle)
    if ids:
        matches = [src for src in sources if ids <= _copy_ids(src["block"])]
        return matches[0] if len(matches) == 1 else None

    for src in sources:
        if needle in src["title"].lower() or needle in src["block"].lower():
            return src

    # Some detailed descriptions (Petrucci 1504, for example) have no link.
    # Do not fall back to the print name when a link points to an unknown copy.
    printed = (printed or "").strip().lower()
    if not printed or ";" not in needle or "http://" in needle or "https://" in needle:
        return None
    matches = []
    for src in sources:
        # Headings have the form: Author, *Book title* (Place: Publisher, year).
        heading = re.search(r"\*([^*]+)\*\s*\(([^)]*)\)", src["title"].lower())
        holding = src["holding_library"].lower()
        if not heading or not holding or not needle.startswith(holding):
            continue
        title, edition = heading.groups()
        has_title = re.search(r"(?<!\w)" + re.escape(title) + r"(?!\w)", printed)
        years = re.findall(r"\b[0-9]{4}\b", edition)
        has_year = any(re.search(r"\b" + year + r"\b", printed) for year in years)
        if has_title and has_year:
            matches.append(src)
    return matches[0] if len(matches) == 1 else None

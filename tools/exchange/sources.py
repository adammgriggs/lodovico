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


def find_source(sources: list[dict], name: str) -> dict | None:
    needle = (name or "").strip().lower()
    if not needle:
        return None
    for src in sources:
        if needle in src["title"].lower() or needle in src["block"].lower():
            return src
    return None

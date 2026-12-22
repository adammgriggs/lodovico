"""Page selections such as "3-7, 12" or "all". Page numbers are 1-based for people."""

from __future__ import annotations

import re

from .errors import BadPageSelection

_MAX_TEXT = 10_000
_PART = re.compile(r"^(\d+)?\s*(-)?\s*(\d+)?$")


def parse_pages(text: str | None, total: int) -> list[int]:
    """Parse a selection into sorted, unique, 0-based page indices.

    Accepts ``all`` (or empty/None), single pages ``5``, ranges ``3-7``,
    open ranges ``10-`` (to the end) and ``-4`` (from the start), separated by
    commas or spaces. En and em dashes count as hyphens.
    """
    if not isinstance(total, int) or total < 1:
        raise BadPageSelection("The file has no pages to choose from.")
    if text is None:
        return list(range(total))
    if not isinstance(text, str):
        raise BadPageSelection("The page selection must be text, such as 3-7, 12.")
    if len(text) > _MAX_TEXT:
        raise BadPageSelection("The page selection is too long.")
    t = text.strip().replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    if t == "" or t.lower() in ("all", "*"):
        return list(range(total))
    joined = re.sub(r"\s*-\s*", "-", t)
    parts = [p for p in re.split(r"[,;\s]+", joined) if p]
    chosen: set[int] = set()
    for part in parts:
        m = _PART.match(part)
        if not m or (m.group(1) is None and m.group(3) is None):
            raise BadPageSelection(f"'{part[:40]}' is not a page number or range.",
                                   "Use numbers and ranges such as 3-7, 12.")
        a, dash, b = m.group(1), m.group(2), m.group(3)
        if not dash:
            if b is not None and a is not None:  # pragma: no cover - regex prevents
                raise BadPageSelection(f"'{part}' is not a page number or range.")
            start = end = int(a or b)
        else:
            start = int(a) if a is not None else 1
            end = int(b) if b is not None else total
        if start < 1 or end < 1:
            raise BadPageSelection("Page numbers start at 1.")
        if start > end:
            raise BadPageSelection(f"The range {start}-{end} runs backwards.", f"Did you mean {end}-{start}?")
        if start > total or end > total:
            raise BadPageSelection(
                f"Page {start if start > total else end} does not exist; the file has {total} page{'s' if total != 1 else ''}.",
                f"Choose pages between 1 and {total}.")
        chosen.update(range(start - 1, end))
    if not chosen:
        raise BadPageSelection("No pages were chosen.")
    return sorted(chosen)


def format_pages(indices: list[int]) -> str:
    """Turn 0-based indices back into a compact 1-based selection, e.g. '1-3, 7'."""
    if not indices:
        return ""
    s = sorted(set(indices))
    out, start, prev = [], s[0], s[0]
    for i in s[1:] + [None]:  # type: ignore[operator]
        if i is not None and i == prev + 1:
            prev = i
            continue
        out.append(f"{start + 1}" if start == prev else f"{start + 1}-{prev + 1}")
        if i is not None:
            start = prev = i
    return ", ".join(out)

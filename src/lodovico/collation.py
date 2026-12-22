"""Sources, books, pieces and the working set.

A project can hold several sources (a printed edition and a manuscript, for
example). Each source has its own partbooks. A piece may use pages from more
than one source. The working set is the handful of pages being read now:
recognition, learning and training export use only those pages, and a source's
adapted reader learns only from its own pages. Results already stored on other
pages are kept.
"""

from __future__ import annotations

from . import errors as E
from .model import PAGE_KINDS, SOURCE_KINDS, Book, Piece, ProjectData, Source, clean_text
from .project import Project


def _name(value: str, what: str) -> str:
    name = clean_text(value, 200)
    if not name:
        raise E.UsageError(f"Give the {what} a name.",
                           "For a book, Canto, Alto, Tenore, Basso or Basso per l'organo. "
                           "For a piece, the title, such as La Padovana.")
    return name


def _ids(d: ProjectData, page_ids, *, what: str = "page") -> list[str]:
    out: list[str] = []
    for pid in page_ids or []:
        if not isinstance(pid, str):
            raise E.UsageError(f"That is not a {what}.")
        if d.page(pid) is None:
            raise E.UsageError(f"There is no page '{pid[:40]}' in this project.")
        if pid not in out:
            out.append(pid)
    return out


def book(d: ProjectData, book_id: str) -> Book:
    found = next((b for b in d.books if b.id == book_id), None)
    if found is None:
        raise E.UsageError(f"There is no book '{str(book_id)[:40]}' in this project.")
    return found


def find_piece(d: ProjectData, text: str) -> Piece:
    """A piece id (pc-0001) or its name. Names are matched ignoring case."""
    raw = clean_text(text or "", 200)
    if not raw:
        raise E.UsageError("Say which piece.", "Use its name, or its id such as pc-0001.")
    by_id = next((p for p in d.pieces if p.id == raw), None)
    if by_id is not None:
        return by_id
    matches = [p for p in d.pieces if p.name.casefold() == raw.casefold()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise E.UsageError(f"There is no piece called '{raw}'.",
                           "Create it in the page browser, then try again.")
    raise E.UsageError(f"More than one piece is called '{raw}'.",
                       "Use the piece's id, such as pc-0001.")


def require_working_page(project: Project, page_id: str):
    """Refuse to read a page that is not in the working set. The page is left as it is."""
    d = project.data
    pg = d.page(page_id)
    if pg is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    if page_id in d.working:
        return pg
    bk = next((b.name for b in d.books if b.id == pg.book_id), "")
    where = f"{bk} {pg.label}".strip() or pg.id
    raise E.UsageError(
        f"{where} is not in the working set, so it was left as an image.",
        "Add it to the working set, or choose a piece, before reading the music on it.")


def detach_page(d: ProjectData, page_id: str) -> None:
    """Drop a page from books' membership lists, pieces, the working set and staff checks.

    The page record itself is removed by the caller. Regions already stored are
    the caller's concern; leaving the working set does not call this.
    """
    d.working = [i for i in d.working if i != page_id]
    for pc in d.pieces:
        pc.pages = [i for i in pc.pages if i != page_id]
    d.staff_checks = [c for c in d.staff_checks if c.page_id != page_id]


def holding_of_page(d: ProjectData, page_id: str) -> str | None:
    """The print or manuscript a page belongs to, via its book."""
    pg = d.page(page_id)
    if pg is None:
        return None
    bk = next((b for b in d.books if b.id == pg.book_id), None)
    return bk.holding_id if bk else None


def pages_of_holding(d: ProjectData, holding_id: str) -> set[str]:
    books = {b.id for b in d.books if b.holding_id == holding_id}
    return {p.id for p in d.pages if p.book_id in books}


def require_holding(d: ProjectData, holding_id: str | None) -> Source:
    if not d.holdings:
        raise E.UsageError("This project has no source yet.", "Create one, then add the books to it.")
    if not holding_id:
        return d.holdings[0]
    found = d.holding(holding_id)
    if found is None:
        raise E.UsageError(f"There is no source '{str(holding_id)[:40]}' in this project.")
    return found


def fresh_book(d: ProjectData, name: str, *, unique: bool = False, holding_id: str | None = None) -> Book:
    """Append a book. When ``unique`` is set, a taken name becomes 'Name (2)'."""
    base = _name(name, "book")
    chosen = base
    if unique:
        taken = {b.name for b in d.books}
        n = 2
        while chosen in taken:
            suffix = f" ({n})"
            chosen = base[: 200 - len(suffix)] + suffix
            n += 1
    parent = require_holding(d, holding_id)
    b = Book(id=d.next_id("book"), name=chosen, holding_id=parent.id)
    d.books.append(b)
    return b


def book_title_for_file(display_name: str) -> str:
    from pathlib import Path
    stem = Path(display_name).stem
    return clean_text(stem or display_name, 200) or "Book"


# ------------------------------------------------------------------- books

def create_book(project: Project, name: str, holding_id: str | None = None) -> Book:
    with project.transaction() as d:
        b = fresh_book(d, name, holding_id=holding_id)
        return b.model_copy()


def create_holding(project: Project, name: str, *, kind: str = "print", siglum: str = "",
                   profile_id: str = "") -> Source:
    if kind not in SOURCE_KINDS:
        raise E.UsageError("A source is either a print or a manuscript.")
    with project.transaction() as d:
        h = Source(id=d.next_id("holding"), name=_name(name, "source"), siglum=clean_text(siglum, 200),
                   kind=kind, profile_id=profile_id or "")
        d.holdings.append(h)
        return h.model_copy()


def update_holding(project: Project, holding_id: str, *, name: str | None = None,
                   kind: str | None = None, siglum: str | None = None,
                   profile_id: str | None = None) -> Source:
    if kind is not None and kind not in SOURCE_KINDS:
        raise E.UsageError("A source is either a print or a manuscript.")
    with project.transaction() as d:
        h = require_holding(d, holding_id)
        if name is not None:
            h.name = _name(name, "source")
        if kind is not None:
            h.kind = kind
        if siglum is not None:
            h.siglum = clean_text(siglum, 200)
        if profile_id is not None:
            h.profile_id = profile_id
        return h.model_copy()


def delete_holding(project: Project, holding_id: str) -> None:
    with project.transaction() as d:
        h = require_holding(d, holding_id)
        if len(d.holdings) == 1:
            raise E.UsageError("A project keeps at least one source.",
                               "Rename this one, or add another source first.")
        if any(b.holding_id == h.id for b in d.books):
            raise E.UsageError(f"'{h.name}' still has books.",
                               "Move the books to another source first.")
        d.holdings = [x for x in d.holdings if x.id != h.id]


def move_book(project: Project, book_id: str, holding_id: str) -> Book:
    """Move a whole partbook to another print or manuscript. Its pages go with it."""
    with project.transaction() as d:
        b = book(d, book_id)
        parent = require_holding(d, holding_id)
        b.holding_id = parent.id
        return b.model_copy()


def rename_book(project: Project, book_id: str, name: str) -> Book:
    name = _name(name, "book")
    with project.transaction() as d:
        b = book(d, book_id)
        b.name = name
        return b.model_copy()


def reorder_books(project: Project, book_ids: list[str]) -> list[Book]:
    with project.transaction() as d:
        if len(book_ids) != len(d.books) or set(book_ids) != {b.id for b in d.books}:
            raise E.UsageError("The new order must list every book, once.")
        by = {b.id: b for b in d.books}
        d.books = [by[i] for i in book_ids]
        return [b.model_copy() for b in d.books]


def delete_book(project: Project, book_id: str) -> None:
    with project.transaction() as d:
        b = book(d, book_id)
        if any(p.book_id == b.id for p in d.pages):
            raise E.UsageError(f"'{b.name}' still has pages.",
                               "Move the pages to another book first.")
        d.books = [x for x in d.books if x.id != b.id]


# ------------------------------------------------------------------- pages

def set_page(project: Project, page_id: str, *, label: str | None = None, kind: str | None = None):
    if kind is not None and kind not in PAGE_KINDS:
        raise E.UsageError("A page is music, a title, an index, blank, or other.")
    with project.transaction() as d:
        pg = d.page(page_id)
        if pg is None:
            raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
        if label is not None:
            pg.label = clean_text(label, 300)
        if kind is not None:
            pg.kind = kind
        return pg.model_copy()


def reorder_pages(project: Project, book_id: str, page_ids: list[str]) -> None:
    """Put this book's pages in ``page_ids`` order. Other books stay where they are."""
    with project.transaction() as d:
        b = book(d, book_id)
        current = [p.id for p in d.pages if p.book_id == b.id]
        if len(page_ids) != len(current) or set(page_ids) != set(current):
            raise E.UsageError(f"The new order must list every page of '{b.name}', once.")
        _place(d, b.id, page_ids)


def move_pages(project: Project, page_ids: list[str], book_id: str, index: int | None = None) -> None:
    """Move pages into a book, at ``index`` (0 is the first page) or at the end."""
    with project.transaction() as d:
        b = book(d, book_id)
        moving = _ids(d, page_ids)
        if not moving:
            raise E.UsageError("No pages were chosen to move.")
        moving_set = set(moving)
        for pid in moving:
            d.page(pid).book_id = b.id
        rest = [p.id for p in d.pages if p.book_id == b.id and p.id not in moving_set]
        at = len(rest) if index is None else max(0, min(int(index), len(rest)))
        _place(d, b.id, rest[:at] + moving + rest[at:])


def _place(d: ProjectData, book_id: str, order: list[str]) -> None:
    """Write ``order`` into this book's slots in the project page list.

    A page just moved here may still sit among another book's pages. Filling
    those slots in order makes this book's own sequence match ``order``.
    """
    slots = [i for i, p in enumerate(d.pages) if p.book_id == book_id]
    if len(slots) != len(order):
        raise E.UsageError("The pages could not be reordered.", "Try again. Nothing else was changed.")
    by_id = {p.id: p for p in d.pages}
    for slot, pid in zip(slots, order):
        d.pages[slot] = by_id[pid]


# ------------------------------------------------------------------ pieces

def create_piece(project: Project, name: str, page_ids: list[str] | None = None) -> Piece:
    with project.transaction() as d:
        pc = Piece(id=d.next_id("piece"), name=_name(name, "piece"), pages=_ids(d, page_ids or []))
        d.pieces.append(pc)
        return pc.model_copy()


def rename_piece(project: Project, piece_id: str, name: str) -> Piece:
    name = _name(name, "piece")
    with project.transaction() as d:
        pc = find_piece(d, piece_id)
        pc.name = name
        return pc.model_copy()


def delete_piece(project: Project, piece_id: str) -> None:
    with project.transaction() as d:
        pc = find_piece(d, piece_id)
        d.pieces = [p for p in d.pieces if p.id != pc.id]


def set_piece_pages(project: Project, piece_id: str, page_ids: list[str] | None = None, *,
                    add: list[str] | None = None, remove: list[str] | None = None) -> Piece:
    """Replace the piece's pages, or add and remove some. A page may stay in other pieces."""
    if page_ids is not None and (add or remove):
        raise E.UsageError("Replace the piece's pages, or add and remove some, not both.")
    if page_ids is None and add is None and remove is None:
        raise E.UsageError("No pages were given for this piece.")
    with project.transaction() as d:
        pc = find_piece(d, piece_id)
        if page_ids is not None:
            pc.pages = _ids(d, page_ids)
        else:
            pages = list(pc.pages)
            for pid in _ids(d, add or []):
                if pid not in pages:
                    pages.append(pid)
            drop = set(_ids(d, remove or []))
            pc.pages = [pid for pid in pages if pid not in drop]
        return pc.model_copy()


# ------------------------------------------------------------- working set

def set_working(project: Project, page_ids: list[str]) -> list[str]:
    with project.transaction() as d:
        d.working = _ids(d, page_ids)
        return list(d.working)


def add_working(project: Project, page_ids: list[str]) -> list[str]:
    with project.transaction() as d:
        for pid in _ids(d, page_ids):
            if pid not in d.working:
                d.working.append(pid)
        return list(d.working)


def remove_working(project: Project, page_ids: list[str]) -> list[str]:
    """Take pages out of the working set. Their readings, if any, are kept."""
    drop = set(page_ids or [])
    with project.transaction() as d:
        unknown = [pid for pid in drop if d.page(pid) is None]
        if unknown:
            raise E.UsageError(f"There is no page '{unknown[0][:40]}' in this project.")
        d.working = [pid for pid in d.working if pid not in drop]
        return list(d.working)


def use_piece(project: Project, piece_id: str) -> Piece:
    """Make this piece's pages the working set, in the piece's order. One step."""
    with project.transaction() as d:
        pc = find_piece(d, piece_id)
        if not pc.pages:
            raise E.UsageError(f"'{pc.name}' has no pages yet.",
                               "Add the pages from each partbook, then make it the working set.")
        d.working = list(pc.pages)
        return pc.model_copy()


def pages_for_export(project: Project, *, page: str | None = None, piece: str | None = None,
                     working: bool = False) -> list[str] | None:
    """Which pages an export should include.

    ``None`` means every page, which is what exports did before pieces existed.
    A piece, the working set, or one page narrows it. Only one of those at a time.
    """
    chosen = [bool(page), bool(piece), bool(working)]
    if sum(chosen) > 1:
        raise E.UsageError("Choose one export: one page, one piece, or the working set.")
    d = project.data
    if piece:
        pc = find_piece(d, piece)
        if not pc.pages:
            raise E.UsageError(f"'{pc.name}' has no pages to export.")
        return list(pc.pages)
    if working:
        if not d.working:
            raise E.UsageError("The working set is empty, so there is nothing to export.",
                               "Choose the pages of the piece you are editing.")
        return list(d.working)
    if page:
        if d.page(page) is None:
            raise E.UsageError(f"There is no page '{str(page)[:40]}' in this project.")
        return [page]
    return None

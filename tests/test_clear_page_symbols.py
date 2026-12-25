"""Clearing every symbol on one page, so Find symbols can read it again."""
import pytest

from lodovico import errors as E, ops
from lodovico.importer import import_files
from lodovico.model import Rejection, StaffCheck, edit_time, now_iso
from lodovico.project import Project

from conftest import png_bytes


@pytest.fixture
def proj(project, write):
    import_files(project, [write("a.png", png_bytes(400, 300)), write("b.png", png_bytes(400, 300, color=40))])
    return Project.open(project.path)


def test_clear_page_symbols_keeps_staves_and_other_pages(proj):
    staff = ops.add_region(proj, "p-0001", (10, 20, 200, 40), kind="staff")
    note = ops.add_region(proj, "p-0001", (30, 24, 12, 12), kind="symbol", cls="note.minima")
    other = ops.add_region(proj, "p-0002", (30, 24, 12, 12), kind="symbol", cls="note.minima")
    with proj.transaction() as d:
        d.rejections.append(Rejection(page_id="p-0001", kind="symbol", x=50, y=24, w=12, h=12,
                                      origin="symbols-1", rejected=now_iso()))
        d.rejections.append(Rejection(page_id="p-0002", kind="symbol", x=50, y=24, w=12, h=12,
                                      origin="symbols-1", rejected=now_iso()))
        d.staff_checks.append(StaffCheck(page_id="p-0001", staff=0, checked=edit_time()))
        d.staff_checks.append(StaffCheck(page_id="p-0002", staff=0, checked=edit_time()))

    result = ops.clear_page_symbols(proj, "p-0001")
    assert result == {"symbols": 1, "rejections": 1}

    saved = Project.open(proj.path)
    ids = {r.id for r in saved.data.regions}
    assert staff.id in ids
    assert note.id not in ids
    assert other.id in ids
    assert [j.page_id for j in saved.data.rejections] == ["p-0002"]
    assert [c.page_id for c in saved.data.staff_checks] == ["p-0002"]


def test_clear_page_symbols_unknown_page(proj):
    with pytest.raises(E.UsageError, match="no page"):
        ops.clear_page_symbols(proj, "p-9999")

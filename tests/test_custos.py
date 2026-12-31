"""A custos names the first pitch of the next staff of the same voice."""
import json

from lodovico.custos import custos_flags, lock_from_edit
from lodovico.detect import analysis_file
from lodovico.importer import import_files
from lodovico import ops
from lodovico.project import Project
from lodovico.reading import page_reading

from conftest import png_bytes

W, H = 400, 260
SP = 12


def _staff(top):
    return {"lines": [[[0, top + i * SP], [W, top + i * SP]] for i in range(5)],
            "x0": 0, "x1": W, "spacing": SP, "confidence": 1}


def _y(top, pos):
    return top + 4 * SP - pos * SP / 2


def _box(x, top, pos, w=14, h=12):
    return [x, int(_y(top, pos) - h / 2), w, h]


def _page(project, write, name, staves):
    import_files(project, [write(name, png_bytes(W, H, color=255))])
    p = Project.open(project.path)
    pg = p.data.pages[-1]
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"image_sha256": pg.image_sha256, "layout": {"staves": staves}}))
    return p, pg.id


def test_plain_lock_and_edit_both_ways(project, write):
    p, pid = _page(project, write, "a.png", [_staff(40), _staff(150)])
    ops.add_region(p, pid, tuple(_box(16, 40, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    custos = ops.add_region(p, pid, tuple(_box(300, 40, 2)), kind="symbol", cls="custos", pos=2)
    ops.add_region(p, pid, tuple(_box(16, 150, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    note = ops.add_region(p, pid, tuple(_box(50, 150, 4)), kind="symbol", cls="note.semibrevis", pos=4)
    lock_from_edit(p, note.id)
    assert next(r for r in p.data.regions if r.id == custos.id).pos == 4
    ops.update_region(p, custos.id, pos=1)
    lock_from_edit(p, custos.id)
    assert next(r for r in p.data.regions if r.id == note.id).pos == 1
    ops.update_region(p, note.id, pos=6)
    lock_from_edit(p, note.id)
    assert next(r for r in p.data.regions if r.id == custos.id).pos == 6


def test_lock_across_a_page(project, write):
    import_files(project, [write("a.png", png_bytes(W, H, color=255)), write("b.png", png_bytes(W, H, color=240))])
    p = Project.open(project.path)
    pid1, pid2 = p.data.pages[0].id, p.data.pages[1].id
    for pid in (pid1, pid2):
        pg = p.data.page(pid)
        f = analysis_file(p, pg)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"image_sha256": pg.image_sha256, "layout": {"staves": [_staff(40)]}}))
    ops.add_region(p, pid1, tuple(_box(16, 40, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    custos = ops.add_region(p, pid1, tuple(_box(300, 40, 3)), kind="symbol", cls="custos", pos=3)
    ops.add_region(p, pid2, tuple(_box(16, 40, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    note = ops.add_region(p, pid2, tuple(_box(50, 40, 5)), kind="symbol", cls="note.minima", pos=5)
    lock_from_edit(p, note.id)
    assert next(r for r in p.data.regions if r.id == custos.id).pos == 5


def test_deliberate_clef_change_at_the_next_staff(project, write):
    p, pid = _page(project, write, "a.png", [_staff(40), _staff(150)])
    ops.add_region(p, pid, tuple(_box(16, 40, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    custos = ops.add_region(p, pid, tuple(_box(300, 40, 4)), kind="symbol", cls="custos", pos=4)
    ops.add_region(p, pid, tuple(_box(16, 150, 2, 16, 28)), kind="symbol", cls="clef.G", pos=2, clef_change=True)
    # Under G2, position 2 is G4. The custos must follow that new clef.
    note = ops.add_region(p, pid, tuple(_box(50, 150, 2)), kind="symbol", cls="note.semibrevis", pos=2)
    lock_from_edit(p, note.id)
    assert next(r for r in p.data.regions if r.id == custos.id).pos == 2


def test_leading_rests_with_and_without_a_custos(project, write):
    p, pid = _page(project, write, "a.png", [_staff(40), _staff(150)])
    ops.add_region(p, pid, tuple(_box(16, 40, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    custos = ops.add_region(p, pid, tuple(_box(300, 40, 1)), kind="symbol", cls="custos", pos=1)
    ops.add_region(p, pid, tuple(_box(16, 150, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    ops.add_region(p, pid, tuple(_box(40, 150, 4)), kind="symbol", cls="rest.semibrevis", pos=4)
    note = ops.add_region(p, pid, tuple(_box(70, 150, 6)), kind="symbol", cls="note.semibrevis", pos=6)
    lock_from_edit(p, note.id)
    assert next(r for r in p.data.regions if r.id == custos.id).pos == 6
    ops.remove_regions(p, [custos.id])
    flags = custos_flags(p, pid)
    assert not any(f["code"] == "CUSTOS_MISSING" for f in flags)


def test_mismatch_is_flagged_rather_than_rewritten(project, write):
    p, pid = _page(project, write, "a.png", [_staff(40), _staff(150)])
    ops.add_region(p, pid, tuple(_box(16, 40, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    custos = ops.add_region(p, pid, tuple(_box(300, 40, 2)), kind="symbol", cls="custos", pos=2,
                            origin="symbols-1", status="suggested")
    ops.add_region(p, pid, tuple(_box(16, 150, 4, 16, 28)), kind="symbol", cls="clef.C", pos=4)
    ops.add_region(p, pid, tuple(_box(50, 150, 5)), kind="symbol", cls="note.semibrevis", pos=5)
    flags = page_reading(p, pid)["flags"]
    assert any(f["code"] == "CUSTOS_MISMATCH" and f["region"] == custos.id for f in flags)
    assert next(r for r in p.data.regions if r.id == custos.id).pos == 2

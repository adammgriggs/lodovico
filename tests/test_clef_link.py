"""Opening clefs of one voice stay linked when the person changes type, line or place."""
import json

from lodovico.clefs import inherit_reader_opening_clefs, link_opening_clefs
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


def _box(x, top, pos, w=16, h=28):
    return [x, int(_y(top, pos) - h / 2), w, h]


def _project(project, write, pages=1):
    files = [write(f"p{i}.png", png_bytes(W, H, color=255)) for i in range(pages)]
    import_files(project, files)
    p = Project.open(project.path)
    for i, pg in enumerate(p.data.pages):
        f = analysis_file(p, pg)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"image_sha256": pg.image_sha256, "layout": {
            "staves": [_staff(40), _staff(150)]}}))
    return p


def test_link_on_type_change(project, write):
    p = _project(project, write)
    a = ops.add_region(p, "p-0001", tuple(_box(20, 40, 4)), kind="symbol", cls="clef.C", pos=4)
    b = ops.add_region(p, "p-0001", tuple(_box(20, 150, 4)), kind="symbol", cls="clef.C", pos=4)
    ops.update_region(p, a.id, cls="clef.G", pos=2)
    changed = link_opening_clefs(p, a.id)
    assert any(r.id == b.id for r in changed)
    now = next(r for r in p.data.regions if r.id == b.id)
    assert now.cls == "clef.G" and now.pos == 2


def test_link_on_move_and_on_alt_move(project, write):
    p = _project(project, write)
    a = ops.add_region(p, "p-0001", tuple(_box(20, 40, 4)), kind="symbol", cls="clef.C", pos=4)
    b = ops.add_region(p, "p-0001", tuple(_box(20, 150, 4)), kind="symbol", cls="clef.C", pos=4)
    ops.update_region(p, a.id, box=tuple(_box(20, 40, 6)), pos=6)
    link_opening_clefs(p, a.id)
    now = next(r for r in p.data.regions if r.id == b.id)
    assert now.pos == 6
    # An Alt move can leave the line empty. Linking still measures it from the box.
    ops.update_region(p, a.id, box=tuple(_box(24, 40, 2)), pos=None)
    link_opening_clefs(p, a.id)
    moved = next(r for r in p.data.regions if r.id == a.id)
    other = next(r for r in p.data.regions if r.id == b.id)
    assert moved.pos == 2
    assert other.pos == 2


def test_deliberate_clef_is_not_overwritten(project, write):
    p = _project(project, write)
    a = ops.add_region(p, "p-0001", tuple(_box(20, 40, 4)), kind="symbol", cls="clef.C", pos=4)
    b = ops.add_region(p, "p-0001", tuple(_box(20, 150, 2)), kind="symbol", cls="clef.G", pos=2, clef_change=True)
    ops.update_region(p, a.id, cls="clef.F", pos=6)
    link_opening_clefs(p, a.id)
    kept = next(r for r in p.data.regions if r.id == b.id)
    assert kept.cls == "clef.G" and kept.pos == 2
    ops.update_region(p, b.id, cls="clef.F", pos=6)
    assert link_opening_clefs(p, b.id) == []


def test_reader_clef_inherits_and_person_clef_is_flagged(project, write):
    p = _project(project, write)
    ops.add_region(p, "p-0001", tuple(_box(20, 40, 4)), kind="symbol", cls="clef.C", pos=4)
    reader = ops.replace_suggestions(p, "p-0001", [
        {"kind": "symbol", "cls": "clef.G", "box": _box(20, 150, 2), "confidence": 0.8},
    ], origin="symbols-1")[0]
    inherit_reader_opening_clefs(p, "p-0001")
    now = next(r for r in p.data.regions if r.id == reader.id)
    assert now.cls == "clef.C" and now.pos == 4
    person = ops.add_region(p, "p-0001", tuple(_box(20, 150, 6)), kind="symbol", cls="clef.F", pos=6, origin="user-click")
    # The inherited reader clef is still there; replace it with a person-entered one for the flag.
    ops.remove_regions(p, [now.id])
    flags = page_reading(p, "p-0001")["flags"]
    assert any(f["code"] == "CLEF_UNLINKED" and f["region"] == person.id for f in flags)

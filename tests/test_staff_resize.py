"""Resizing or moving a staff box keeps the saved staff lines with it."""
import json

from lodovico import ops
from lodovico.detect import analysis_file, read_layout
from lodovico.importer import import_files
from lodovico.project import Project
from lodovico.reading import measured_position

from conftest import png_bytes

W, H = 600, 200
TOP, SP = 60, 12


def _lines(x0, x1):
    return [[[x0, TOP + i * SP], [x1, TOP + i * SP]] for i in range(5)]


def test_staff_resize_extends_layout_and_measures_notes(project, write):
    import_files(project, [write("page.png", png_bytes(W, H, color=255))])
    p = Project.open(project.path)
    pg = p.data.page("p-0001")
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "staves": [{"lines": _lines(40, 200), "x0": 40, "x1": 200, "spacing": SP, "confidence": 1}]}}))
    staff = ops.add_region(p, "p-0001", (40, 50, 160, 70), kind="staff")
    # A note in the stretch the staff box does not yet cover has no staff.
    note = ops.add_region(p, "p-0001", (280, int(TOP + 4 * SP - 5), 12, 10), kind="symbol", cls="note.minima")
    assert measured_position(p, note) is None
    ops.update_region(p, staff.id, box=(40, 50, 320, 70), measure=lambda r: measured_position(p, r))
    lay = read_layout(p, "p-0001")["layout"]["staves"][0]
    assert lay["x0"] == 40
    assert lay["x1"] == 360
    kept = next(r for r in p.data.regions if r.id == note.id)
    assert kept.pos is not None
    assert measured_position(p, kept) is not None


def test_music_resize_extends_layout_and_measures_notes(project, write):
    import_files(project, [write("page.png", png_bytes(W, H, color=255))])
    p = Project.open(project.path)
    pg = p.data.page("p-0001")
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "staves": [{"lines": _lines(40, 200), "x0": 40, "x1": 200, "spacing": SP, "confidence": 1}]}}))
    # Find staves stores the staff as a music box, half a space past each end.
    music = ops.add_region(p, "p-0001", (34, 48, 172, 72), kind="music")
    note = ops.add_region(p, "p-0001", (280, int(TOP + 4 * SP - 5), 12, 10), kind="symbol", cls="note.minima")
    assert measured_position(p, note) is None
    ops.update_region(p, music.id, box=(34, 48, 332, 72), measure=lambda r: measured_position(p, r))
    lay = read_layout(p, "p-0001")["layout"]["staves"][0]
    assert lay["x0"] == 34 + 0.5 * SP
    assert lay["x1"] == 34 + 332 - 0.5 * SP
    assert lay["lines"][0][0][1] == TOP
    kept = next(r for r in p.data.regions if r.id == note.id)
    assert kept.pos is not None
    assert measured_position(p, kept) is not None


def test_staff_move_translates_lines(project, write):
    import_files(project, [write("page.png", png_bytes(W, H, color=255))])
    p = Project.open(project.path)
    pg = p.data.page("p-0001")
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "staves": [{"lines": _lines(40, 200), "x0": 40, "x1": 200, "spacing": SP, "confidence": 1}]}}))
    staff = ops.add_region(p, "p-0001", (40, 50, 160, 70), kind="staff")
    ops.update_region(p, staff.id, box=(40, 70, 160, 70))
    lay = read_layout(p, "p-0001")["layout"]["staves"][0]
    assert lay["lines"][0][0][1] == TOP + 20

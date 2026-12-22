"""One sign, one box, and faint ink from the other side of the page."""
import numpy as np

from lodovico.symbols.detector import collapse_same_sign, drop_show_through


def test_two_boxes_on_one_note_become_one_even_if_the_staff_ids_differ():
    # The same head, read once as a minim and once as a semibreve. The boxes
    # overlap heavily. A different staff number must not keep both.
    minima = {"cls": "note.minima", "score": 0.72, "box": [100, 100, 48, 86], "staff": 0}
    semibreve = {"cls": "note.semibrevis", "score": 0.55, "box": [96, 124, 56, 74], "staff": 1}
    out = collapse_same_sign([dict(minima), dict(semibreve)])
    assert len(out) == 1
    assert out[0]["cls"] == "note.minima"
    assert "note.semibrevis" in out[0]["duplicates"]


def test_a_dot_or_a_neighbour_is_not_the_same_sign():
    note = {"cls": "note.minima", "score": 0.8, "box": [100, 100, 40, 80], "staff": 0}
    dot = {"cls": "dot", "score": 0.9, "box": [146, 150, 10, 10], "staff": 0}
    nxt = {"cls": "note.minima", "score": 0.8, "box": [220, 100, 40, 80], "staff": 0}
    assert len(collapse_same_sign([note, dot, nxt])) == 3


def _staff(y0=80, space=20, x0=20, x1=500):
    lines = [[[x0, y0 + i * space], [x1, y0 + i * space]] for i in range(5)]
    return {"lines": lines, "x0": x0, "x1": x1}


def _box(x, y, w, h):
    return [x, y, w, h]


def test_faint_ink_and_the_empty_staff_after_the_barline_are_left_out():
    g = np.full((260, 560), 235, np.uint8)
    # real ink: a note, and the five staff lines
    g[80:160, 40:70] = 25
    for i in range(5):
        g[80 + i * 20:82 + i * 20, 20:500] = 30
    # show-through in a space (not on a staff line): much lighter than the notes
    g[105:116, 120:145] = 175
    # a barline, then a dark note that is real, then a faint mark on the empty staff
    g[80:160, 300:306] = 25
    g[90:150, 330:355] = 28
    g[105:116, 430:455] = 175
    st = _staff()
    dets = [
        {"cls": "note.minima", "score": 0.9, "box": _box(40, 90, 30, 70), "staff": 0},
        {"cls": "note.semibrevis", "score": 0.4, "box": _box(120, 104, 25, 14), "staff": 0},
        {"cls": "barLine", "score": 0.8, "box": _box(300, 80, 6, 80), "staff": 0},
        {"cls": "note.minima", "score": 0.85, "box": _box(330, 90, 25, 60), "staff": 0},
        {"cls": "note.semibrevis", "score": 0.3, "box": _box(430, 104, 25, 14), "staff": 0},
    ]
    out = drop_show_through([dict(d) for d in dets], g, [st])
    classes_x = sorted((d["cls"], d["box"][0]) for d in out)
    assert ( "note.minima", 40) in classes_x
    assert ("note.minima", 330) in classes_x          # dark, so it stays even after a barline
    assert ("barLine", 300) in classes_x
    assert all(x not in (120, 430) for _, x in classes_x)


def test_without_an_image_nothing_is_dropped():
    dets = [{"cls": "note.minima", "score": 0.2, "box": [1, 1, 10, 10], "staff": 0}]
    assert drop_show_through(dets, None, None) == dets

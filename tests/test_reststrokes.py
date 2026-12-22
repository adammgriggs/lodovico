"""Rest strokes the model left out or misnamed (lodovico.symbols.reststrokes), on synthetic staves."""
import numpy as np

from lodovico.symbols.reststrokes import recover_rests

S = 20
LINES = [100 + S * i for i in range(5)]


def _page():
    g = np.full((300, 800), 235, np.uint8)
    for y in LINES:
        g[y - 1:y + 1, 20:780] = 40
    return g


def _staff():
    return {"lines": [[[20, y], [780, y]] for y in LINES], "x0": 20, "x1": 780}


def _stroke(g, x, y0, y1, w=6):
    g[y0:y1, x:x + w] = 30


def test_free_strokes_become_rests_by_place():
    g = _page()
    _stroke(g, 200, LINES[1] - 4, LINES[1] + 14)     # hangs from line 4 (from the bottom): semibreve
    _stroke(g, 300, LINES[2] - 14, LINES[2] + 4)     # stands on line 3: minim
    _stroke(g, 400, LINES[1] - 4, LINES[2] + 4)      # fills a space: breve
    _stroke(g, 500, LINES[1] - 2, LINES[3] + 2)      # two spaces: longa imperfecta
    dets = [{"cls": "clef.C", "box": [25, 95, 15, 90], "staff": 0}]
    out = recover_rests(dets, g, [_staff()])
    got = sorted((d["box"][0], d["cls"]) for d in out if d.get("found_by") == "rest strokes")
    assert [c for _, c in got] == ["rest.semibrevis", "rest.minima", "rest.brevis", "rest.longa.imperfecta"], got
    for d in out:
        if d.get("found_by"):
            assert d["rest_check"].startswith("a stroke the model left out")


def test_strokes_inside_detections_or_joined_to_heads_are_left_alone():
    g = _page()
    _stroke(g, 200, LINES[1] - 4, LINES[1] + 14)
    # a stem joined to a head (not free-standing) and one covered by a detection
    _stroke(g, 300, LINES[0], LINES[2] + 2, w=3)
    g[LINES[2]:LINES[2] + 14, 290:304] = 30
    _stroke(g, 450, LINES[1] - 4, LINES[1] + 14)
    dets = [{"cls": "note.minima", "box": [440, 80, 25, 60], "staff": 0}]
    out = recover_rests(dets, g, [_staff()])
    new = [d for d in out if d.get("found_by")]
    assert [round(d["box"][0]) for d in new] == [200]


def test_short_bar_line_is_a_longa_rest_and_a_dot_on_a_stroke_is_replaced():
    g = _page()
    _stroke(g, 300, LINES[1] - 2, LINES[3] + 2)
    _stroke(g, 500, LINES[1] - 4, LINES[1] + 14)
    _stroke(g, 700, LINES[0] - 1, LINES[4] + 1, w=4)  # a real bar line through the staff
    dets = [{"cls": "barLine", "box": [299, LINES[1] - 3, 8, 46], "staff": 0},
            {"cls": "dot", "box": [499, LINES[1], 8, 8], "staff": 0},
            {"cls": "barLine", "box": [699, LINES[0] - 2, 6, 84], "staff": 0}]
    out = recover_rests(dets, g, [_staff()])
    bars = [d for d in out if d.get("cls_model") == "barLine"]
    assert len(bars) == 1 and bars[0]["cls"] == "rest.longa.imperfecta" and "no bar line" in bars[0]["rest_check"]
    assert not any(d["cls"] == "dot" for d in out)
    assert any(d["cls"] == "rest.semibrevis" and "read as a dot" in d["rest_check"] for d in out)
    assert sum(d["cls"] == "barLine" for d in out) == 1


def test_never_raises():
    g = _page()
    assert recover_rests([], None, None) == []
    assert recover_rests([{"cls": "barLine", "box": [1, 2, 3, 4], "staff": 0}], g, [{"lines": []}])
    assert recover_rests([], np.zeros((5, 5), np.uint8), [_staff()]) == []
    bad = {"lines": [[[20, float("nan")], [780, 100]]] * 5, "x0": 20, "x1": 780}
    recover_rests([], g, [bad])

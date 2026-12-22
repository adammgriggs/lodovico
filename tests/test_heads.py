"""Note heads the model left out (lodovico.symbols.heads), on a synthetic staff."""
import numpy as np

from lodovico.symbols.heads import find_square_heads

S = 20
LINES = [100 + S * i for i in range(5)]


def _page():
    g = np.full((300, 900), 235, np.uint8)
    for y in LINES:
        g[y - 1:y + 1, 20:880] = 40
    return g


def _staff():
    return {"lines": [[[20, y], [880, y]] for y in LINES], "x0": 20, "x1": 880}


def _square(g, x, y, stem=0):
    """A black square head 20 px (a space) with its middle at (x, y), stem px below its right side."""
    g[y - 10:y + 10, x - 10:x + 10] = 30
    if stem:
        g[y:y + 10 + stem, x + 8:x + 11] = 30


def _lozenge(g, x, y, stem=0):
    """A filled head as printed: a lozenge rounded by the ink (narrow at its points)."""
    for dy in range(-10, 11):
        half = int(round(10 * (1 - (abs(dy) / 10.5) ** 2) ** 0.5))
        g[y + dy, x - half:x + half + 1] = 30
    if stem:
        g[y - 10 - stem:y - 8, x - 1:x + 2] = 30          # from its top point


def _found(out):
    return sorted((d["cls"], round(d["box"][0])) for d in out if d.get("found_by") == "heads")


def test_square_heads_and_stemmed_lozenges_are_found():
    g = _page()
    y = LINES[2] - S // 2
    _square(g, 200, y, stem=60)          # a long
    _square(g, 320, y)                   # a breve
    _lozenge(g, 440, y, stem=60)         # a semiminim
    _lozenge(g, 560, y)                  # a lozenge with no stem: left to the model
    out = find_square_heads([], g, [_staff()])
    assert [c for c, _ in _found(out)] == ["note.brevis", "note.longa", "note.semiminima"]
    assert [abs(x - want) <= 2 for (_, x), want in zip(_found(out), [310, 190, 430])] == [True] * 3
    assert all("left out" in d["why"] for d in out)


def test_covered_custos_and_clef_heads_are_left_alone():
    g = _page()
    y = LINES[2] - S // 2
    _square(g, 200, y, stem=60)
    _square(g, 865, y)                                   # at the staff end: a custos
    _square(g, 500, y)
    clef = {"cls": "clef.c", "box": [470, LINES[0], 20, 80], "staff": 0}
    known = {"cls": "note.longa", "box": [188, y - 12, 24, 80], "staff": 0}
    out = find_square_heads([known, clef], g, [_staff()])
    assert _found(out) == []


def test_never_raises():
    assert find_square_heads([], None, None) == []
    find_square_heads([], _page(), [{"lines": []}])
    find_square_heads([], np.zeros((5, 5), np.uint8), [_staff()])
    find_square_heads([{"cls": "x", "box": [1, 2, 3, 4], "staff": 9}], _page(), [_staff()])

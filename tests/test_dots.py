"""Augmentation dots (lodovico.symbols.dots), on a synthetic staff."""
import numpy as np

from lodovico.symbols.dots import check_dots, find_dots

S = 20
LINES = [100 + S * i for i in range(5)]


def _page():
    g = np.full((300, 800), 235, np.uint8)
    for y in LINES:
        g[y - 1:y + 1, 20:780] = 40
    return g


def _staff():
    return {"lines": [[[20, y], [780, y]] for y in LINES], "x0": 20, "x1": 780}


def _note(g, x, y):
    """A semibreve-sized head (a filled lozenge) with its middle at (x, y); -> its box."""
    for dy in range(-9, 10):
        half = 9 - abs(dy)
        g[y + dy, x - half:x + half + 1] = 30
    return [x - 9, y - 9, 19, 19]


def test_dot_on_a_line_or_far_away_is_left_out():
    g = _page()
    a = {"cls": "note.semibrevis", "box": _note(g, 200, LINES[2] - S // 2), "staff": 0}
    b = {"cls": "note.semibrevis", "box": _note(g, 400, LINES[2] - S // 2), "staff": 0}
    good = {"cls": "dot", "box": [212, LINES[1] + 7, 6, 6], "staff": 0}          # in the space, next to the head
    on_line = {"cls": "dot", "box": [412, LINES[2] - 3, 6, 6], "staff": 0}       # on a line
    far = {"cls": "dot", "box": [300, LINES[1] + 7, 6, 6], "staff": 0}            # 4.5 spaces right of a
    out = check_dots([a, b, good, on_line, far], g, [_staff()])
    assert good in out and on_line not in out and far not in out
    assert [x["why"][:7] for x in b["loose_dots"]] == ["on a st"]
    assert "spaces right of the note" in a["loose_dots"][0]["why"]


def test_missed_dot_right_of_the_head_is_found():
    g = _page()
    y = LINES[2] - S // 2
    a = {"cls": "note.semibrevis", "box": _note(g, 200, y), "staff": 0}
    g[y - 3:y + 4, 213:220] = 30                     # a round dot 7 px (0.35 space) in the space
    b = {"cls": "note.semibrevis", "box": _note(g, 400, y), "staff": 0}
    g[y - 3:y + 4, 470:477] = 30                     # a blob far from b: not its dot
    out = find_dots([a, b], g, [_staff()])
    new = [d for d in out if d.get("found_by") == "dots"]
    assert len(new) == 1 and 212 <= new[0]["box"][0] <= 214
    # nothing to find: no change; never raises on bad input
    assert len(find_dots([b], _page(), [_staff()])) == 1
    assert find_dots([], None, None) == [] and check_dots([], None, None) == []
    find_dots([a], g, [{"lines": []}])
    check_dots([{"cls": "dot", "box": [1, 2, 3, 4], "staff": 3}], g, [_staff()])

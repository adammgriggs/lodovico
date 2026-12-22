"""Rest identity by shape and position (lodovico.symbols.rests), on the tagged Gabrieli page."""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lodovico.symbols.rests import RestShape, classify, measure

ROOT = Path(__file__).resolve().parents[1]
P = "onb/gabrieli_ss1597_c32.jpg"


def _rests():
    syms = json.loads((ROOT / "tests/fixtures/symbols/symbols.json").read_text(encoding="utf-8"))["pages"][P]["symbols"]
    gt = json.loads((ROOT / "tests/fixtures/staffgt/gabrieli_ss1597_c32.json").read_text(encoding="utf-8"))
    g = np.asarray(Image.open(ROOT / "tests/fixtures" / P).convert("L"))
    for s in syms:
        if s["cls"].startswith("rest."):
            x, y, w, h = s["box"]
            st = min(gt["staves"], key=lambda st: abs(np.interp(x + w / 2, *zip(*st["lines"][2])) - y))
            ly = [float(np.interp(x + w / 2, *zip(*ln))) for ln in st["lines"]]
            yield s, measure(g, s["box"], ly, gt["staff_space"])


def test_every_tagged_rest_is_recognised_by_shape():
    got = [(s["cls"], classify(sh, "rest.minima")) for s, sh in _rests()]
    assert len(got) == 7
    for want, (cls, why, sure) in got:
        assert cls == want and sure, (want, cls, why)


def test_semiminim_rest_is_not_a_minim_rest():
    # the model says minim rest; the flag says semiminim (owner review t72u)
    for s, sh in _rests():
        if s["cls"] == "rest.semiminima":
            assert classify(sh, "rest.minima")[0] == "rest.semiminima"
            assert sh.hook_right >= 0.25


@pytest.mark.parametrize("box", [(0, 0, 0, 0), (1e9, 1e9, 5, 5), (float("nan"), 0, 4, 4), (-50, -50, 10, 10)])
def test_bad_boxes_do_not_crash(box):
    g = np.full((200, 200), 230, np.uint8)
    sh = measure(g, box, [50, 60, 70, 80, 90], 10)
    cls, why, sure = classify(sh, "rest.semibrevis")
    assert cls == "rest.semibrevis" and not sure


def test_long_rests_kept():
    assert classify(RestShape(3, 0.3, 0, 3, 0, 0), "rest.longa.perfecta")[0] == "rest.longa.perfecta"


def test_check_rest_on_model_output_keeps_the_model_class():
    from lodovico.symbols.detector import check_rest
    gt = json.loads((ROOT / "tests/fixtures/staffgt/gabrieli_ss1597_c32.json").read_text(encoding="utf-8"))
    g = np.asarray(Image.open(ROOT / "tests/fixtures" / P).convert("L"))
    staff = {"lines": gt["staves"][8]["lines"], "x0": 100, "x1": 1300}
    d = check_rest(g, staff, {"cls": "rest.minima", "box": [377, 1590, 16, 24], "score": 0.5})
    assert d["cls"] == "rest.semiminima" and d["cls_model"] == "rest.minima"
    assert d["rest_check"].startswith("changed from rest.minima")
    bad = check_rest(g, {"lines": []}, {"cls": "rest.minima", "box": [1, 2, 3, 4]})
    assert bad["cls"] == "rest.minima" and bad["rest_check"].startswith("not checked")


def test_print_sharp_read_as_a_rest_is_a_sharp():
    """Iubilemus partbooks (1597): the sharp, a small hourglass free in a space, was read as a
    semiminim or fusa rest (then a minim rest by the check), losing the source accidental."""
    sh = RestShape(height=0.66, width=0.6, top=2.22, bottom=2.88, hook_right=0.05, hook_left=0.0)
    cls, why, sure = classify(sh, "rest.fusa")
    assert cls == "accid.sharp" and sure and "sharp" in why
    # rest strokes are thin, or touch a line: never a sharp
    for s in (RestShape(0.66, 0.3, 2.22, 2.88, 0.05, 0.0),            # thin stroke
              RestShape(0.97, 0.7, -0.15, 0.82, 0.16, 0.16),           # wide block hanging from the top line
              RestShape(0.95, 0.6, 1.0, 1.95, 0.0, 0.0)):              # a block filling a space
        assert classify(s, "rest.minima")[0] != "accid.sharp", s


def test_minim_rest_whose_foot_runs_through_the_line():
    """Iubilemus (1597 partbooks): minim rests measured with their foot 0.2-0.3 spaces below the
    line were left as the model's breve or semiminim rest (rest_value 37 -> 13 in the alignment)."""
    for sh in (RestShape(0.91, 0.27, 1.39, 2.31, 0.05, 0.05),     # Cantus m17
               RestShape(0.93, 0.27, 3.40, 4.33, 0.06, 0.0),      # Tenor m41, on the bottom line
               RestShape(0.56, 0.33, 2.28, 2.84, 0.06, 0.11)):    # Octavus m54, short
        cls, why, sure = classify(sh, "rest.brevis")
        assert cls == "rest.minima" and sure, (sh, cls, why)
    # a semibreve rest hangs from a line: not swallowed by the looser foot
    for sh in (RestShape(0.95, 0.28, 1.78, 2.73, 0.06, 0.06), RestShape(0.71, 0.27, 1.88, 2.59, 0, 0)):
        assert classify(sh, "rest.minima")[0] == "rest.semibrevis", sh
    # a flagged stroke in the same place is still a semiminim rest
    assert classify(RestShape(0.95, 0.28, 1.33, 2.28, 0.39, 0.06), "rest.minima")[0] == "rest.semiminima"


def test_long_rests_by_height():
    """In C a longa is 8 minims: a stroke across two spaces is a longa imperfecta, across three
    a longa perfecta; a breve fills one space."""
    assert classify(RestShape(2.05, 0.3, 1.0, 3.05, 0, 0), "rest.brevis")[:2][0] == "rest.longa.imperfecta"
    assert classify(RestShape(3.0, 0.3, 0.0, 3.0, 0, 0), "rest.brevis")[0] == "rest.longa.perfecta"
    assert classify(RestShape(1.45, 0.3, 0.8, 2.25, 0, 0), "rest.minima")[0] == "rest.brevis"


def test_print_sharp_filling_a_space_is_a_sharp():
    """Iubilemus: the sharp (an X filling a space, touching both lines) read as a semiminim or
    fusa rest; the 'sharp in space' rule needs it free of the lines. Its body is about twice as
    wide as a rest stroke all the way down, with no flag."""
    for sh in (RestShape(0.65, 0.43, 2.25, 2.89, 0.05, 0.05, body_width=0.43),
               RestShape(0.81, 0.65, 0.03, 0.83, 0.0, 0.16, body_width=0.51),
               RestShape(0.99, 0.66, 2.16, 3.15, 0.0, 0.05, body_width=0.66)):
        cls, why, sure = classify(sh, "rest.semiminima")
        assert cls == "accid.sharp" and sure, (sh, why)
    # a semiminim rest's flag makes it wide at the top: still a rest
    assert classify(RestShape(0.78, 0.28, 0.31, 1.10, 0.34, 0.0, body_width=0.5), "rest.semiminima")[0] == "rest.semiminima"
    # a thin stroke, even with a smudge widening it, is a rest
    assert classify(RestShape(0.9, 0.28, 1.36, 2.31, 0.22, 0.06, body_width=0.45), "rest.semiminima")[0] == "rest.minima"


def test_x_sharp_with_arms_on_both_sides():
    """Iubilemus Quintus m60: the sharp read as a black semibreve measured as a thin diagonal
    with ink on both sides alike (0.28 / 0.34), 0.76 wide all the way down."""
    from lodovico.symbols.rests import is_x_sharp
    assert is_x_sharp(RestShape(1.07, 0.22, 1.46, 2.53, 0.28, 0.34, body_width=0.76))
    # a semiminim rest's flag is on one side only
    assert not is_x_sharp(RestShape(0.98, 0.38, 1.42, 2.39, 0.33, 0.11, body_width=0.73))
    assert not is_x_sharp(RestShape(1.07, 0.22, 1.46, 2.53, 0.28, 0.34, ok=False, body_width=0.76))


def test_small_semibreve_shaped_like_the_sharp_is_a_sharp():
    from lodovico.symbols.detector import check_small_head
    S = 20
    lines = [100 + S * i for i in range(5)]
    g = np.full((300, 400), 235, np.uint8)
    for y in lines:
        g[y - 1:y + 1, 20:380] = 40
    # the print's sharp as scanned: a dark X-ish blob filling the space between lines 2 and 3
    # (from the top), 15 px wide, its side notches showing
    x0, y0, y1 = 200, lines[1] + 1, lines[2] - 1
    g[y0:y1, x0:x0 + 15] = 30
    g[y0 + 6:y1 - 6, x0:x0 + 3] = 235
    g[y0 + 6:y1 - 6, x0 + 12:x0 + 15] = 235
    staff = {"lines": [[[20, y], [380, y]] for y in lines], "x0": 20, "x1": 380}
    d = check_small_head(g, staff, {"cls": "note.semibrevis.colored", "box": [x0, y0, 15, y1 - y0]})
    assert d["cls"] == "accid.sharp" and d["cls_model"] == "note.semibrevis.colored", d
    # a real head (a filled lozenge a space wide) is left alone
    g2 = np.full((300, 400), 235, np.uint8)
    for y in lines:
        g2[y - 1:y + 1, 20:380] = 40
    for dy in range(-9, 10):
        half = 9 - abs(dy)
        g2[lines[1] + 10 + dy, 200 - half:200 + half + 1] = 30
    d2 = check_small_head(g2, staff, {"cls": "note.semibrevis", "box": [191, lines[1] + 1, 19, 19]})
    assert d2["cls"] == "note.semibrevis"
    assert check_small_head(g, {"lines": []}, {"cls": "note.semibrevis", "box": [1, 2, 3, 4]})["cls"] == "note.semibrevis"

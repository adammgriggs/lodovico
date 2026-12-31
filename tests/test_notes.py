"""Minim / semiminim / fusa by head and stem end (lodovico.symbols.notes)."""
import json
from pathlib import Path

import numpy as np
from hypothesis import given, settings, strategies as st
from PIL import Image

from lodovico.symbols import detector
from lodovico.symbols.notes import check_note, measure

ROOT = Path(__file__).resolve().parents[1]
SP = 18.0
LINES = [100.0, 118.0, 136.0, 154.0, 172.0]


def _page():
    g = np.full((260, 120), 230, np.uint8)
    for ly in LINES:
        g[int(ly), :] = 60
    return g


def _note(g, cx, head_y, filled, flag, stem_up=True):
    """A rhomb head (half-width 0.55 space) with a stem 3.5 spaces long; a flag is a loop to the
    right of the stem's end, as printed in the 1597 partbooks."""
    hw, hh = int(0.55 * SP), int(0.55 * SP)
    for dy in range(-hh, hh + 1):
        half = int(hw * (1 - abs(dy) / hh))
        row = head_y + dy
        g[row, cx - half:cx + half + 1] = 40
        if not filled and half > 3:
            g[row, cx - half + 2:cx + half - 1] = 230
    sx = cx
    y0, y1 = (head_y - int(3.5 * SP), head_y - hh) if stem_up else (head_y + hh, head_y + int(3.5 * SP))
    g[y0:y1, sx - 1:sx + 2] = 40
    if flag:
        end = y0 if stem_up else y1
        r = range(end, end + int(0.8 * SP)) if stem_up else range(end - int(0.8 * SP), end)
        for i, yy in enumerate(r):
            g[yy, sx:sx + int(0.6 * SP) - abs(i - int(0.4 * SP)) // 2] = 40
    top = (y0 if stem_up else head_y - hh) - 1
    bot = (head_y + hh if stem_up else y1) + 1
    return [cx - hw - 1, top, 2 * hw + 3 + (int(0.6 * SP) if flag else 0), bot - top]


def test_synthetic_minim_semiminim_fusa():
    for filled, flag, want in ((False, False, "note.minima"), (True, False, "note.semiminima"),
                               (True, True, "note.fusa")):
        for up in (True, False):
            g = _page()
            box = _note(g, 50, 145 if up else 127, filled, flag, stem_up=up)
            for model in ("note.minima", "note.semiminima", "note.fusa", "note.minima.colored"):
                r = check_note(g, box, LINES, SP, model)
                if want == "note.semiminima" and model == "note.minima.colored":
                    assert r["cls"] == "note.minima.colored" and r["sure"], r      # same shape, kept
                    continue
                assert r["cls"] == want and r["sure"], (filled, flag, up, model, r)


def test_hollow_head_with_a_neighbour_in_the_box_is_still_a_minim():
    g = _page()
    box = _note(g, 50, 145, False, False)
    g[150:160, box[0] + box[2] - 3:box[0] + box[2] + 6] = 40        # a neighbour's ink at the edge
    assert check_note(g, box, LINES, SP, "note.fusa")["cls"] == "note.minima"


def test_unmeasurable_keeps_the_models_class():
    g = _page()
    r = check_note(g, [10, 10, 2, 2], LINES, SP, "note.fusa")
    assert r["cls"] == "note.fusa" and not r["sure"]
    r = check_note(g, [10, 120, 30, 40], LINES, SP, "note.semiminima")     # only staff lines, no stem
    assert r["cls"] == "note.semiminima" and not r["sure"]
    assert check_note(g, [0, 0, 10, 10], LINES, SP, "note.semibrevis")["cls"] == "note.semibrevis"


@settings(max_examples=150, deadline=None)
@given(st.integers(0, 255), st.integers(-30, 140), st.integers(-30, 280), st.integers(0, 80), st.integers(0, 200),
       st.floats(1.0, 40.0), st.sampled_from(detector.NOTE_CHECKED))
def test_fuzz_never_raises(fill, x, y, w, h, sp, cls):
    rng = np.random.default_rng(fill)
    g = (rng.random((240, 120)) * 255).astype(np.uint8)
    r = check_note(g, [x, y, w, h], LINES, sp, cls)
    assert r["cls"] in detector.NOTE_CHECKED and isinstance(r["sure"], bool)


def test_detector_check_note_keeps_the_model_class_and_reason():
    g = _page()
    box = _note(g, 50, 145, True, False)
    staff = type("S", (), {})()
    d = {"cls": "note.minima", "box": box}
    # a staff object as the detector sees it is not needed for the reason text when the check fails
    detector.check_note(g, staff, d)
    assert d["note_check"].startswith("not checked") and d["cls"] == "note.minima"


def test_gabrieli_c32_small_notes():
    """The tagged 1597 page (ÖNB, ~22 px a space): no hollow minim is changed and at most two
    sure calls are wrong (semiminims read as fusae)."""
    P = "onb/gabrieli_ss1597_c32.jpg"
    syms = json.loads((ROOT / "tests/fixtures/symbols/symbols.json").read_text(encoding="utf-8"))["pages"][P]["symbols"]
    gt = json.loads((ROOT / "tests/fixtures/staffgt/gabrieli_ss1597_c32.json").read_text(encoding="utf-8"))
    g = np.asarray(Image.open(ROOT / "tests/fixtures" / P).convert("L"))
    n = wrong = sure = 0
    for s in syms:
        if s["cls"] not in ("note.minima", "note.semiminima", "note.fusa"):
            continue
        x, y, w, h = s["box"]
        stv = min(gt["staves"], key=lambda t: abs(np.interp(x + w / 2, *zip(*t["lines"][2])) - (y + h / 2)))
        ly = [float(np.interp(x + w / 2, *zip(*ln))) for ln in stv["lines"]]
        for model in ("note.minima", "note.semiminima", "note.fusa"):
            r = check_note(g, s["box"], ly, gt["staff_space"], model)
            n += 1
            if r["sure"]:
                sure += 1
                wrong += r["cls"] != s["cls"]
                if s["cls"] == "note.minima":
                    assert r["cls"] == "note.minima", (s, r)
    assert n == 3 * 39 and sure >= 0.8 * n and wrong <= 6, (n, sure, wrong)  # measured 6 on the staff lines re-marked on the ÖNB photograph, 2026-12-31


def test_measure_reports_fill_light_and_flag():
    g = _page()
    m = measure(g, _note(g, 50, 145, False, False), LINES, SP)
    assert m["fill"] < 0.72 and m["light"] > 0.45 and m["flag"] < 0.26
    g = _page()
    m = measure(g, _note(g, 50, 145, True, True), LINES, SP)
    assert m["fill"] > 0.9 and m["light"] < 0.3 and m["flag"] > 0.37


def test_semibreve_on_a_minims_head_is_one_note():
    """Iubilemus partbooks: the model often reports a minim and a semibreve on the same head."""
    g = _page()
    box = _note(g, 50, 145, False, False)             # a minim, stem up
    head = [50 - 10, 145 - 10, 21, 21]
    dets = [{"cls": "note.minima", "score": 0.4, "box": box, "staff": 0},
            {"cls": "note.semibrevis", "score": 0.6, "box": head, "staff": 0}]

    class St:                                         # only the staff space is needed
        pass
    import lodovico.symbols.strips as strips
    old = strips.staff_geometry
    strips.staff_geometry = lambda st: (0, 0, SP)
    try:
        out = detector.drop_duplicate_notes([dict(d) for d in dets], g, [St()])
        assert [d["cls"] for d in out] == ["note.minima"] and out[0]["duplicates"] == ["note.semibrevis"]
        # a semibreve with no stem: the semibreve stays, the 'minim' goes
        g2 = _page()
        for dy in range(-9, 10):
            half = int(10 * (1 - abs(dy) / 9))
            g2[145 + dy, 50 - half:50 + half + 1] = 40
        out = detector.drop_duplicate_notes([dict(d) for d in dets], g2, [St()])
        assert [d["cls"] for d in out] == ["note.semibrevis"]
    finally:
        strips.staff_geometry = old
    # no image: the more confident reading stays; different staves are never merged
    out = detector.drop_duplicate_notes([dict(d) for d in dets])
    assert [d["cls"] for d in out] == ["note.semibrevis"]
    other = [dict(dets[0]), {**dets[1], "staff": 1}]
    assert len(detector.drop_duplicate_notes(other)) == 2


def test_downward_stem_on_the_middle_line_is_still_a_note():
    """A note on the middle line usually has its stem up, but a downward stem is
    still that note. The head, not the stem direction, gives the staff position."""
    g = _page()
    head = int(LINES[2])  # middle line, position 4
    box = _note(g, 50, head, filled=False, flag=False, stem_up=False)
    from lodovico.pitch.staffpos import head_y, staff_position
    y, _how = head_y(g, "note.minima", box, SP, LINES)
    pos, off = staff_position(y, LINES)
    assert pos == 4 and off < 0.35
    checked = check_note(g, box, LINES, SP, "note.minima")
    assert checked["cls"] == "note.minima"
    # The head sits at the top of the box when the stem goes down.
    assert checked["measures"]["head"] == "top"


def test_two_stemmed_boxes_on_one_note_keep_the_stronger():
    a = {"cls": "note.minima", "score": 0.5, "box": [10, 10, 20, 70], "staff": 0}
    b = {"cls": "note.fusa", "score": 0.3, "box": [11, 12, 20, 68], "staff": 0}
    out = detector.drop_duplicate_notes([a, b])
    assert [d["cls"] for d in out] == ["note.minima"]


def test_head_found_when_the_box_cuts_the_head():
    # Iubilemus Cantus m57: the model's box was 12 px wide on a 16 px diamond and started 8 px
    # below its top; the head read a step high (c5 for b4). The narrow box is widened.
    from lodovico.pitch.staffpos import head_y, staff_position
    g = _page()
    box = _note(g, 50, int(LINES[1]), False, False, stem_up=False)     # head on the 2nd line
    x, y, w, h = box
    cut = [x + 0.3 * w, y + 0.45 * SP, 0.4 * w, h - 0.45 * SP]      # narrow, top cut off
    yy, how = head_y(g, "note.minima", cut, SP, LINES)
    pos, off = staff_position(yy, LINES)
    assert pos == 6 and off < 0.3, (yy, how)
    yy2, _ = head_y(g, "note.minima", box, SP, LINES)               # the full box: unchanged
    assert staff_position(yy2, LINES)[0] == 6


def _tilted_head_on_line(g, cx, cy, shift=4):
    """A hollow rhomb centred on a staff line whose upper half sits `shift` px right of its
    lower half (a slanted, worn head as in the 1597 partbooks), with a stem going up."""
    hh = int(0.6 * SP)
    for dy in range(-hh, hh + 1):
        half = int(0.55 * SP * (1 - abs(dy) / hh))
        off = shift if dy < 0 else 0
        row = cy + dy
        g[row, cx - half + off:cx + half + off + 1] = 40
        if half > 3:
            g[row, cx - half + off + 2:cx + half + off - 1] = 230
    g[cy - int(3.5 * SP):cy - hh, cx + shift // 2 - 1:cx + shift // 2 + 2] = 40
    return [cx - int(0.55 * SP) - 1, cy - int(3.5 * SP), int(1.1 * SP) + shift + 3, int(3.5 * SP) + hh + 2]


def test_head_on_a_line_whose_edges_slant_is_not_split():
    # Iubilemus Octavus m112: up & dn of the line kept almost nothing of a slanted head, the
    # head split in two at the line and the upper half was read (a step high)
    from lodovico.pitch.staffpos import head_y, staff_position
    for shift in (3, 4, 5):
        g = _page()
        box = _tilted_head_on_line(g, 50, int(LINES[3]), shift)
        yy, how = head_y(g, "note.minima", box, SP, LINES)
        pos, off = staff_position(yy, LINES)
        assert pos == 2 and off < 0.3, (shift, yy, how)


def test_fusa_flag_is_not_taken_for_the_head():
    # Iubilemus Septimus m50: a fusa's flag (a filled loop right of the stem's top) was as
    # wide as the head; it was read as the head (d5 for e4)
    from lodovico.pitch.staffpos import head_y, staff_position
    g = _page()
    box = _note(g, 50, int(LINES[3]), True, False, stem_up=True)     # head on the 4th line
    top = box[1] + 1
    fl = int(1.0 * SP)
    g[top:top + fl + 2, 50:50 + fl] = 40                              # a big filled flag
    box = [box[0], box[1], box[2] + fl, box[3]]
    yy, how = head_y(g, "note.fusa", box, SP, LINES)
    assert staff_position(yy, LINES)[0] == 2, (yy, how)

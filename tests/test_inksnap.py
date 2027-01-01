"""Reader boxes slide onto the printed ink, and left-to-right order stays."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from lodovico import layout
from lodovico.symbols.ctc import load, read_strip
from lodovico.symbols.inksnap import snap_boxes, suppress_staff_lines
from lodovico.symbols.semantic import symbols_from_spans
from lodovico.symbols.strips import extract

FIXTURE = Path(__file__).parent / "fixtures" / "onb" / "gabrieli_ss1597_c32.jpg"


def _notehead_ink_x(strip: np.ndarray, cy: float) -> list[float]:
    cleaned = suppress_staff_lines(strip)
    ink = cleaned < 128
    xs = []
    y0 = max(0, int(cy) - 6)
    y1 = min(strip.shape[0], int(cy) + 7)
    cols = ink[y0:y1].any(axis=0)
    in_run = False
    start = 0
    for x, v in enumerate(cols):
        if v and not in_run:
            in_run, start = True, x
        elif not v and in_run:
            xs.append((start + x - 1) / 2.0)
            in_run = False
    if in_run:
        xs.append((start + len(cols) - 1) / 2.0)
    return xs


def _median_dx(symbols, strip) -> float:
    notes = [s for s in symbols if str(s.get("cls", "")).startswith("note.")]
    if not notes:
        return 0.0
    dists = []
    for s in notes:
        x, y, w, h = s["box"]
        cx, cy = x + w / 2.0, y + h / 2.0
        heads = _notehead_ink_x(strip, cy)
        if not heads:
            continue
        dists.append(min(abs(cx - hx) for hx in heads))
    return float(np.median(dists)) if dists else 0.0


def test_snap_moves_note_boxes_closer_to_ink_and_keeps_order():
    gray = np.asarray(Image.open(FIXTURE).convert("L"))
    found = layout.analyse(gray, deadline_s=40.0)
    assert found.staves
    sess, _card = load()
    before_all = []
    after_all = []
    strip_img = None
    for staff in found.staves[:3]:
        strip = extract(gray, staff)
        strip_img = strip.image
        from lodovico.symbols.ctc import prepare_strip, decode_two_heads, WIDTH_STRIDE, _separate_breve_and_sharp
        x = prepare_strip(strip.image)
        outputs = sess.run(None, {"strip": x})
        spans = decode_two_heads(outputs[0], outputs[1], floor=0.15)
        spans = _separate_breve_and_sharp(spans, strip.image)
        raw = symbols_from_spans(spans, strip.image.shape[1], stride=WIDTH_STRIDE)
        snapped = snap_boxes(raw, strip.image)
        before_all.append(_median_dx(raw, strip.image))
        after_all.append(_median_dx(snapped, strip.image))
        xs_raw = [s["box"][0] + s["box"][2] / 2 for s in raw]
        xs_snap = [s["box"][0] + s["box"][2] / 2 for s in snapped]
        assert xs_snap == sorted(xs_snap)
        assert len(xs_snap) == len(xs_raw)
        # read_strip now snaps as well
        via_read = read_strip(sess, strip.image)
        assert [s["cls"] for s in via_read] == [s["cls"] for s in snapped]
    assert strip_img is not None
    assert np.median(after_all) <= np.median(before_all)
    # On a real page the snap should not make the median worse, and usually improves it.
    if np.median(before_all) > 1.0:
        assert np.median(after_all) < np.median(before_all)

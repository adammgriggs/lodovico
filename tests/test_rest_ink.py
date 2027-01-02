"""Reader rests move onto the ink under them, and take that ink's staff line."""
from __future__ import annotations

import numpy as np

from lodovico.symbols.inksnap import snap_boxes
from lodovico.symbols.semantic import strip_y
from lodovico.symbols.strips import HEIGHT, SPACE


def _strip_with_minim_rest(pos: int) -> np.ndarray:
    """A blank staff strip with one minim-rest stroke standing on ``pos``."""
    img = np.full((HEIGHT, 80), 255, dtype=np.uint8)
    for line in (8, 6, 4, 2, 0):
        y = int(round(strip_y(line)))
        img[y, :] = 40
    # A compact blob whose centre sits on the rest's line.
    y_line = int(round(strip_y(pos)))
    img[y_line - 5:y_line + 6, 38:43] = 20
    return img


def test_rest_box_moves_onto_the_ink_and_takes_its_line():
    strip = _strip_with_minim_rest(6)
    # The reader labelled the rest at the middle line, so the box sits too low.
    box = [36.0, strip_y(4) - 9.0, 8.0, 18.0]
    found = [{"cls": "rest.minima", "score": 0.9, "box": box, "pos": 4}]
    out = snap_boxes(found, strip)
    assert out[0]["pos"] == 6
    cy = out[0]["box"][1] + out[0]["box"][3] / 2.0
    assert abs(cy - strip_y(6)) < SPACE


def test_rest_without_a_nearby_blob_keeps_its_box():
    strip = np.full((HEIGHT, 80), 255, dtype=np.uint8)
    box = [36.0, strip_y(4) - 9.0, 8.0, 18.0]
    found = [{"cls": "rest.minima", "score": 0.9, "box": list(box), "pos": 4}]
    out = snap_boxes(found, strip)
    assert out[0]["box"] == box
    assert out[0]["pos"] == 4

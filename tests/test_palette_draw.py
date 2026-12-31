"""Palette and clef drawings: the G clef curl sits on the line the clef names."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    "boxes_keep_the_head_as_the_anchor",
    "fitted_clef_shadows_stay_inside_the_class_box",
    "g_clef_curl_lands_on_the_anchor_line",
]


@pytest.mark.parametrize("name", CASES)
def test_palette_draw(name):
    subprocess.run(["node", "web/run-palette-test.mjs", name], cwd=ROOT, check=True)

"""Placement snap: the geometry in the screens, and that a rest's place is not a pitch."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    "rest_high",
    "rest_low",
    "clef_line",
    "g_on_its_line",
    "g_clef_near_g_line",
    "custos_and_accidental",
    "grid",
    "snap_from_left_neighbour",
    "snap_falls_back_to_staff_end",
    "magnet",
    "alt_free",
    "mensur_on_middle_line",
    "accidental_on_note_head",
    "ligature_unchanged",
    "note_names_and_review_order",
    "midi_spelling_and_menu",
    "staff_band_from_any_step",
    "staff_follow_centres_the_real_band",
    "inset_click_uses_the_page_not_the_margins",
    "bad_input",
]


@pytest.fixture(scope="module")
def snap_bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("snap") / "snap.test.mjs"
    subprocess.run(["node", "web/run-snap-test.mjs", "--bundle", str(out)], cwd=ROOT, check=True)
    return out


@pytest.mark.parametrize("name", CASES)
def test_placement_snap(name, snap_bundle):
    subprocess.run(["node", str(snap_bundle), name], check=True)

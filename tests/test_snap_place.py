"""Placement snap: the geometry in the screens, and that a rest's place is not a pitch."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    "rest_high",
    "rest_low",
    "rests_only_use_allowed_lines",
    "clef_line",
    "g_on_its_line",
    "g_clef_near_g_line",
    "breve_snaps_as_reliably_as_a_semibreve",
    "custos_and_accidental",
    "flat_bowl_lands_on_the_hovered_step",
    "keeps_click_x",
    "alt_keeps_x_and_snaps_y",
    "mensur_on_middle_line",
    "accidental_on_note_head",
    "ligature_unchanged",
    "note_names_and_review_order",
    "midi_spelling_and_menu",
    "staff_band_from_any_step",
    "staff_follow_centres_the_real_band",
    "inset_click_uses_the_page_not_the_margins",
    "rest_carry_snaps_firmly_to_its_own_lines",
    "rest_capture_is_at_least_as_wide_as_a_note",
    "placement_anchors",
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

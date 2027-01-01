"""Ink fit and page-tile crops used when a symbol snaps onto the printed ink."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    "notehead_moves_onto_the_ink",
    "stem_does_not_pull_the_head",
    "no_ink_keeps_the_click",
    "stem_up_when_ink_is_above",
    "stem_down_when_ink_is_below",
    "blob_centres_on_the_ink",
    "score_is_higher_on_the_head",
    "head_on_a_staff_line",
    "head_in_a_space",
    "fusa_flag_does_not_pull_the_head",
    "image_crop_finds_the_head_at_page_coords",
    "breve_head_stays_on_its_middle",
    "darkness_is_one_byte_per_pixel",
    "crop_near_a_tile_edge_matches_the_full_page",
    "crop_asks_only_for_nearby_tiles",
    "hover_keeps_the_last_head_until_the_cursor_moves",
    "rest_placed_off_the_ink_snaps_on",
    "stemmed_note_placed_off_the_ink_snaps_on",
    "rest_moved_off_the_ink_snaps_on",
    "stemmed_note_moved_off_the_ink_snaps_on",
]


@pytest.fixture(scope="module")
def inkfit_bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("inkfit") / "inkfit.test.mjs"
    subprocess.run(["node", "web/run-inkfit-test.mjs", "--bundle", str(out)], cwd=ROOT, check=True)
    return out


@pytest.mark.parametrize("name", CASES)
def test_ink_fit(name, inkfit_bundle):
    subprocess.run(["node", str(inkfit_bundle), name], check=True)

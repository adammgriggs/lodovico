"""Palette settings: default set, edits, bad data, and search."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    "default_set_matches_todays_groups",
    "reset_restores_the_default_set",
    "move_hide_and_delete",
    "add_from_more_and_put_down",
    "invalid_data_uses_the_default_and_drops_unknown_classes",
    "search_filters_by_label_or_short_name",
]


@pytest.mark.parametrize("name", CASES)
def test_palette_model(name):
    subprocess.run(["node", "web/run-palettemodel-test.mjs", name], cwd=ROOT, check=True)

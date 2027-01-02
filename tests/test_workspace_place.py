"""A reopened pane uses its saved place, or the standard place."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    "saved_place_wins_when_the_neighbour_is_open",
    "missing_neighbour_falls_back_to_the_default_place",
    "palette_and_pages_share_the_left_group",
]


@pytest.mark.parametrize("name", CASES)
def test_workspace_place(name):
    subprocess.run(["node", "web/run-workspace-test.mjs", name], cwd=ROOT, check=True)

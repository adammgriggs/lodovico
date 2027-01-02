"""Fair copy layout: key signatures, suggestion preview, and related geometry."""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    "key_signature_accidental_keeps_its_spacing",
    "key_signature_accidentals_stack_like_lilypond",
    "selected_suggestion_is_previewed_on_the_fair_copy",
    "clef_flat_time_and_rest_keep_clear_spacing",
]


@pytest.mark.parametrize("name", CASES)
def test_staff_pane(name):
    subprocess.run(["node", "web/run-staff-test.mjs", name], cwd=ROOT, check=True)

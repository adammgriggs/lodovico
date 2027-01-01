"""Unsaved-changes dialog: Enter saves, Escape cancels."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_unsaved_dialog_keys():
    subprocess.run(["node", "web/run-unsaved-test.mjs", "enter_is_save_escape_is_cancel"], cwd=ROOT, check=True)

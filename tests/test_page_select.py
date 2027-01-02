"""Pages pane: click, Shift-click and Ctrl-click selection."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_page_list_selection():
    subprocess.run(["node", "web/run-browser-test.mjs", "click_selects_one_shift_range_ctrl_toggles"], cwd=ROOT, check=True)

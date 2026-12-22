"""Staff-detection accuracy on the hand-marked pages.

    python tools/eval_staff.py [--gt tests/fixtures/staffgt] [--images tests/fixtures] [--overlays DIR] [--json OUT]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lodovico.evaluate import evaluate_dir  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gt", default=str(ROOT / "tests/fixtures/staffgt"))
    ap.add_argument("--images", default=str(ROOT / "tests/fixtures"))
    ap.add_argument("--overlays")
    ap.add_argument("--json")
    a = ap.parse_args()
    rep = evaluate_dir(Path(a.gt), Path(a.images), Path(a.overlays) if a.overlays else None)
    cols = ["page", "true_staves", "detected_staves", "matched", "precision", "recall", "line_mae_px",
            "line_mae_spaces", "within_quarter_space", "line_max_px", "extent_iou", "spacing_err_px", "seconds"]
    print("  ".join(f"{c:>12s}" for c in cols))
    for r in rep["pages"]:
        print("  ".join(f"{str(r.get(c)):>12s}" for c in cols))
    print("overall:", json.dumps(rep["overall"]))
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Export a trained checkpoint to src/lodovico/symbols/models/symbols-1.onnx and write its model card.

    python tools/symbols/install_model.py CHECKPOINT --run-dir RUN_DIR [--threshold 0.3]

The card (symbols-1.json) records the checksum, the classes, the input shape, how the model
was trained and chosen, and its figures from tools/symbols/eval_symbols.py on the frozen eval
split and on all tagged pages. tests/test_symbols.py checks that the card still matches.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))


def main(argv=None):
    import torch

    import eval_symbols
    import train
    from lodovico.symbols.classes import CLASSES
    ap = argparse.ArgumentParser()
    ap.add_argument("checkpoint", type=Path)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--threshold", type=float, default=0.3)
    ap.add_argument("--chosen-by", default="")
    a = ap.parse_args(argv)
    dest = ROOT / "src" / "lodovico" / "symbols" / "models"
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        sha, n_params = train.export(a.checkpoint, Path(td) / "m.onnx")
        shutil.copy(Path(td) / "m.onnx", dest / "symbols-1.onnx")
    step = torch.load(a.checkpoint, map_location="cpu").get("step")
    log = [json.loads(x) for x in (a.run_dir / "train_log.jsonl").read_text().splitlines() if x.strip()]
    synth_src = (HERE / "synth.py").read_bytes()
    card = {
        "name": "symbols-1", "version": f"symbols-1 (step {step})", "sha256": sha,
        "bytes": (dest / "symbols-1.onnx").stat().st_size, "parameters": n_params,
        "format": "ONNX opset 17, CPU (onnxruntime)",
        "input": {"name": "strip", "height": 112, "width_multiple": 16},
        "input_note": "a straightened staff strip (100 px = 10 px per staff space, 3 spaces above and below), "
                      "padded by 6 px top and bottom with white; grey 0..1, ink dark",
        "outputs": {"heatmap": "1 x classes x 28 x W/4 (sigmoid)", "size": "log width, log height (strip px)",
                    "offset": "sub-cell centre offset"},
        "classes": CLASSES, "threshold": a.threshold,
        "training": {
            "data": "synthetic strips only (tools/symbols/synth.py: Bravura glyphs, OFL; Cormorant Garamond lyrics, "
                    "OFL; our own drawing code and degradations). No real page, no IMSLP page and no private file "
                    "was used for training.",
            "synth_sha256": hashlib.sha256(synth_src).hexdigest(),
            "steps": step, "batch": 16, "strip_width": 512, "optimizer": "AdamW, one-cycle lr 2e-3",
            "seed": 0, "hardware": "CPU (8 cores)", "seconds": log[-1].get("s") if log else None,
            "final_loss": log[-1].get("loss") if log else None,
            "chosen_by": a.chosen_by or "last checkpoint",
        },
        "eval": None, "eval_all": None,
        "licence_of_eval_pages": "BSB pages PDM-1.0; the Gabrieli ÖNB page: reuse with credit (ÖNB), commercial use unconfirmed",
    }
    (dest / "symbols-1.json").write_text(json.dumps(card, indent=1, ensure_ascii=False) + "\n")
    card["eval"] = eval_symbols.evaluate(dest / "symbols-1.onnx", "eval", threshold=a.threshold)
    card["eval_all"] = eval_symbols.evaluate(dest / "symbols-1.onnx", "all", threshold=a.threshold)
    (dest / "symbols-1.json").write_text(json.dumps(card, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(card["eval"]["overall"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

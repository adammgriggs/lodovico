#!/usr/bin/env python3
"""Score saved readers on one or more labelled sets of staff strips.

    python tools/symbols/score_ctc.py CHECKPOINT [CHECKPOINT ...] --data DIR [--data DIR ...] [--out scores.json]

For every picture, the reader lists the symbols it sees. The scorer counts the
smallest number of inserted, deleted and changed symbols needed to reach the
correct answer. The full score requires both the shape and the staff position;
the shape score ignores position. Each strip's score is never below zero, and
longer strips count for more. A separate count gives the number of strips read
completely correctly. Scoring never trains the reader.

A folder given as a checkpoint means the best-checkpoint.pt inside it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "symbols"))


def score_sequences(pairs) -> dict:
    """Summarise pairs of correct and predicted symbol lists."""
    from train_ctc import _shape, _token_error

    full = shapes = 0.0
    total = exact = count = 0
    for truth, pred in pairs:
        n = max(len(truth), 1)
        full += max(0, n - _token_error(truth, pred)[0])
        shapes += max(0, n - _token_error([_shape(t) for t in truth], [_shape(t) for t in pred])[0])
        total += n
        exact += int(list(truth) == list(pred))
        count += 1
    if not count:
        raise ValueError("no strips to score")
    return {"n": count, "full": round(full / total, 4), "shapes": round(shapes / total, 4),
            "exact": exact}


def main() -> None:
    """Read each chosen checkpoint and picture, then print and optionally save scores."""
    ap = argparse.ArgumentParser(description="Score whole-staff reader checkpoints")
    ap.add_argument("checkpoints", nargs="+", type=Path)
    ap.add_argument("--data", type=Path, action="append", required=True,
                    help="folder with INDEX.json; may be repeated")
    ap.add_argument("--split", choices=("all", "train", "val"), default="all",
                    help="score only this split; use val for a folder of real printed strips")
    ap.add_argument("--threads", type=int, default=5)
    ap.add_argument("--out", type=Path, help="also write the scores to this JSON file")
    args = ap.parse_args()

    import numpy as np
    import torch
    from PIL import Image
    from lodovico.symbols.crnn_torch import load_bytes
    from lodovico.symbols.ctc import decode_two_heads, prepare_strip

    torch.set_num_threads(max(1, args.threads))
    sets = []
    for root in args.data:
        items = json.loads((root / "INDEX.json").read_text(encoding="utf-8"))["items"]
        entries = []
        for item in sorted(items, key=lambda r: str(r["file"])):
            if args.split != "all" and item.get("split") != args.split:
                continue
            with Image.open(root / item["file"]) as im:
                x = prepare_strip(np.asarray(im.convert("L")))
            entries.append((torch.from_numpy(x), list(item["tokens"])))
        if not entries:
            ap.error(f"no strips selected in {root}")
        sets.append((root, entries))

    results = []
    for checkpoint in args.checkpoints:
        if checkpoint.is_dir():
            checkpoint = checkpoint / "best-checkpoint.pt"
        net = load_bytes(checkpoint.read_bytes())
        net.eval()
        scores = {}
        for root, entries in sets:
            pairs = []
            for x, truth in entries:
                with torch.no_grad():
                    sh, ps = net(x)
                pred = [s["token"] for s in decode_two_heads(sh.numpy()[:, 0, :], ps.numpy()[:, 0, :], floor=0.05)]
                pairs.append((truth, pred))
            scores[str(root)] = score_sequences(pairs)
        results.append({"checkpoint": str(checkpoint), "scores": scores})
        print(json.dumps(results[-1]), flush=True)
    if args.out:
        args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

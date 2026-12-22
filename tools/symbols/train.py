"""Train the symbol detector on synthetic strips (CPU), and export it to ONNX.

    python tools/symbols/train.py OUT_DIR [--steps 6000] [--batch 32] [--workers 5]

Training data is made on the fly by synth.make_strip from seeds 0, 1, 2 ...; the seeds
1_000_000_000 and up are kept for a synthetic validation loss. No real page is used for
training. Checkpoints are written every --save-every steps; pick one with
tools/symbols/eval_symbols.py on the *train-split* pages only (the frozen eval pages are
never used to choose a model), then export it with --export CHECKPOINT.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, IterableDataset

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))
import synth  # noqa: E402
from model import IN_H, PAD, STRIDE, Detector  # noqa: E402
from lodovico.symbols.classes import CLASSES  # noqa: E402

WIDTH = 512


def targets(boxes, width=WIDTH):
    C = len(CLASSES)
    Ho, Wo = IN_H // STRIDE, width // STRIDE
    hm = np.zeros((C, Ho, Wo), np.float32)
    wh = np.zeros((2, Ho, Wo), np.float32)
    off = np.zeros((2, Ho, Wo), np.float32)
    mask = np.zeros((Ho, Wo), np.float32)
    yy, xx = np.mgrid[0:Ho, 0:Wo].astype(np.float32)
    for c, x, y, w, h in boxes:
        cx, cy = (x + w / 2) / STRIDE, (y + h / 2 + PAD) / STRIDE
        ix, iy = int(cx), int(cy)
        if not (0 <= ix < Wo and 0 <= iy < Ho):
            continue
        sx, sy = max(0.6, w / STRIDE / 6), max(0.6, h / STRIDE / 6)
        g = np.exp(-((xx - ix) ** 2 / (2 * sx * sx) + (yy - iy) ** 2 / (2 * sy * sy)))
        np.maximum(hm[c], g, out=hm[c])
        hm[c, iy, ix] = 1.0
        wh[:, iy, ix] = (math.log(max(w, 1.0)), math.log(max(h, 1.0)))
        off[:, iy, ix] = (cx - ix, cy - iy)
        mask[iy, ix] = 1.0
    return hm, wh, off, mask


def to_input(img):
    x = np.full((IN_H, img.shape[1]), 1.0, np.float32)
    x[PAD:PAD + img.shape[0]] = img.astype(np.float32) / 255.0
    return x[None]


class Synthetic(IterableDataset):
    def __init__(self, start=0, step=1):
        self.start, self.step = start, step

    def __iter__(self):
        info = torch.utils.data.get_worker_info()
        wid, nw = (info.id, info.num_workers) if info else (0, 1)
        seed = self.start + wid
        while True:
            img, boxes = synth.make_strip(seed, WIDTH)
            hm, wh, off, mask = targets(boxes)
            yield to_input(img), hm, wh, off, mask
            seed += nw


def focal(pred, gt):
    pos = gt.eq(1).float()
    neg = 1 - pos
    pred = pred.clamp(1e-4, 1 - 1e-4)
    pl = torch.log(pred) * (1 - pred) ** 2 * pos
    nl = torch.log(1 - pred) * pred ** 2 * (1 - gt) ** 4 * neg
    n = pos.sum()
    return -(pl.sum() + nl.sum()) / n.clamp(min=1)


def loss_fn(out, hm, wh, off, mask):
    phm, pwh, poff = out
    m = mask[:, None]
    n = mask.sum().clamp(min=1)
    l_hm = focal(phm, hm)
    l_wh = (torch.abs(pwh - wh) * m).sum() / n
    l_off = (torch.abs(poff - off) * m).sum() / n
    return l_hm + 0.2 * l_wh + l_off, (l_hm.item(), l_wh.item(), l_off.item())


def val_set(n=96):
    items = []
    for s in range(n):
        img, boxes = synth.make_strip(1_000_000_000 + s, WIDTH)
        items.append((to_input(img), *targets(boxes)))
    return [torch.tensor(np.stack([it[k] for it in items])) for k in range(5)]


def _drop_identity(model):
    """Current PyTorch inserts Identity nodes. The NumPy runner does not implement them,
    so they are removed and their inputs are wired straight through."""
    repl: dict[str, str] = {}
    keep = []
    for node in model.graph.node:
        if node.op_type == "Identity" and len(node.input) == 1 and len(node.output) == 1:
            repl[node.output[0]] = node.input[0]
        else:
            keep.append(node)

    def resolve(name: str) -> str:
        seen: set[str] = set()
        while name in repl and name not in seen:
            seen.add(name)
            name = repl[name]
        return name

    del model.graph.node[:]
    for node in keep:
        for i, src in enumerate(node.input):
            node.input[i] = resolve(src)
        model.graph.node.append(node)


def export(ckpt: Path, out: Path):
    import hashlib
    st = torch.load(ckpt, map_location="cpu")
    net = Detector(len(CLASSES))
    net.load_state_dict(st["model"])
    net.eval()
    x = torch.ones(1, 1, IN_H, 512)
    torch.onnx.export(net, x, str(out), input_names=["strip"], output_names=["heatmap", "size", "offset"],
                      dynamic_axes={"strip": {0: "n", 3: "width"}, "heatmap": {0: "n", 3: "w4"},
                                    "size": {0: "n", 3: "w4"}, "offset": {0: "n", 3: "w4"}},
                      opset_version=17, dynamo=False)
    import onnx
    m = onnx.load(str(out))
    _drop_identity(m)
    onnx.checker.check_model(m)
    onnx.save(m, str(out))
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    return sha, sum(p.numel() for p in net.parameters())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--save-every", type=int, default=1000)
    ap.add_argument("--export", type=Path, help="export this checkpoint to OUT/symbols.onnx and stop")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.export:
        sha, n = export(a.export, a.out / "symbols.onnx")
        print(json.dumps({"onnx": str(a.out / "symbols.onnx"), "sha256": sha, "parameters": n}))
        return 0
    torch.manual_seed(0)
    torch.set_num_threads(a.threads)
    net = Detector(len(CLASSES))
    print("parameters", sum(p.numel() for p in net.parameters()), flush=True)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=a.steps, pct_start=0.05)
    dl = DataLoader(Synthetic(), batch_size=a.batch, num_workers=a.workers, prefetch_factor=4,
                    persistent_workers=True)
    val = val_set()
    log = open(a.out / "train_log.jsonl", "a")
    t0 = time.time()
    it = iter(dl)
    for step in range(1, a.steps + 1):
        x, hm, wh, off, mask = next(it)
        net.train()
        loss, parts = loss_fn(net(x), hm, wh, off, mask)
        opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
        opt.step()
        sched.step()
        if step % 100 == 0 or step == 1:
            rec = {"step": step, "loss": round(loss.item(), 4), "hm": round(parts[0], 4), "wh": round(parts[1], 4),
                   "off": round(parts[2], 4), "s": round(time.time() - t0, 1)}
            if step % 500 == 0:
                net.eval()
                with torch.no_grad():
                    vl = sum(loss_fn(net(val[0][i:i + 32]), *[v[i:i + 32] for v in val[1:]])[0].item()
                             for i in range(0, len(val[0]), 32)) / 3
                rec["val"] = round(vl, 4)
            print(json.dumps(rec), flush=True)
            log.write(json.dumps(rec) + "\n")
            log.flush()
        if step % a.save_every == 0 or step == a.steps:
            torch.save({"model": net.state_dict(), "step": step}, a.out / f"ckpt_{step:06d}.pt")
    return 0


if __name__ == "__main__":
    sys.exit(main())

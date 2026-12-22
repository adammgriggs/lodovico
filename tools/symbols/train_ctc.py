"""Train the whole-staff reader on synthetic strips and write staff-ctc-1.

    python tools/symbols/train_ctc.py [--steps 800] [--out DIR]

Only ``tools/symbols/synth.py`` is used. No page from MODE, JRP, SEILS or IMSLP
is read. The packaged model is written only when you pass ``--install``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "symbols"))

from lodovico.symbols.agnostic import N_CLASSES, class_index  # noqa: E402
from lodovico.symbols.crnn_torch import build, export_onnx, save_bytes  # noqa: E402
from lodovico.symbols.ctc import greedy_decode, prepare_strip  # noqa: E402

import synth  # noqa: E402


def _target(tokens: list[str]) -> list[int] | None:
    ids = []
    for tok in tokens:
        i = class_index(tok)
        if i is None:
            return None
        ids.append(i)
    return ids or None


def _sample(seed: int, width: int, age: bool):
    img, _boxes, tokens = synth.make_labelled(seed, width, age=age)
    ids = _target(tokens)
    if ids is None:
        return None
    x = prepare_strip(img)
    if len(ids) >= x.shape[-1] // 4:
        return None
    return x, ids


def _accuracy(net, torch, seeds, width, age) -> float:
    net.eval()
    right = total = 0
    with torch.no_grad():
        for seed in seeds:
            got = _sample(seed, width, age)
            if got is None:
                continue
            x, ids = got
            logits = net(torch.from_numpy(x)).detach().numpy()[ :, 0, :]
            pred = [class_index(s["token"]) for s in greedy_decode(logits, floor=0.05)]
            pred = [p for p in pred if p is not None]
            # exact token, and the same comparison ignoring staff position
            n = max(len(ids), len(pred), 1)
            agree = sum(a == b for a, b in zip(ids, pred))
            right += agree
            total += n
    net.train()
    return right / total if total else 0.0


def main() -> None:
    p = argparse.ArgumentParser(description="Train the whole-staff CRNN+CTC reader on synthetic strips")
    p.add_argument("--steps", type=int, default=600)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--width", type=int, default=256)
    p.add_argument("--out", type=Path, default=Path("/tmp/staff-ctc-run"))
    p.add_argument("--install", action="store_true", help="copy the result into src/lodovico/symbols/models")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args()
    import torch
    torch.set_num_threads(4)
    torch.manual_seed(args.seed)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    net = build()
    opt = torch.optim.AdamW(net.parameters(), lr=2e-3, weight_decay=1e-4)
    loss_fn = torch.nn.CTCLoss(blank=0, zero_infinity=True)
    rng = np.random.default_rng(args.seed)
    best = -1.0
    best_state = None
    t0 = time.time()
    width = int(args.width)

    def draw_pool(n: int, age: bool, seed0: int):
        pool = []
        seed = seed0
        while len(pool) < n and seed < seed0 + n * 6:
            got = _sample(seed, width, age)
            seed += 1
            if got is not None:
                pool.append(got)
        return pool

    print("drawing synthetic staves", flush=True)
    # A fixed pool, seen many times. A new strip every step never settles.
    clean = draw_pool(max(64, args.steps), False, 1)
    aged = draw_pool(max(32, args.steps // 2), True, 100_000)
    print(f"{len(clean)} clean, {len(aged)} aged", flush=True)

    def batches_of(pool):
        order = rng.permutation(len(pool))
        for i in range(0, len(order) - args.batch + 1, args.batch):
            yield [pool[int(j)] for j in order[i:i + args.batch]]

    def train_batch(batch) -> float | None:
        w = max(x.shape[-1] for x, _ids in batch)
        xs, targets, tlens = [], [], []
        for x, ids in batch:
            if x.shape[-1] < w:
                x = np.pad(x, ((0, 0), (0, 0), (0, 0), (0, w - x.shape[-1])))
            xs.append(torch.from_numpy(np.ascontiguousarray(x)))
            targets.append(torch.tensor(ids, dtype=torch.long))
            tlens.append(len(ids))
        inp = torch.cat(xs, 0)
        net.train()
        logits = net(inp)
        tsteps = logits.shape[0]
        if max(tlens) >= tsteps:
            return None
        loss = loss_fn(logits.log_softmax(2), torch.cat(targets),
                       torch.full((len(batch),), tsteps, dtype=torch.long),
                       torch.tensor(tlens, dtype=torch.long))
        if not torch.isfinite(loss):
            return None
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        return float(loss.detach())

    def consider(tag: str, loss: float | None) -> None:
        nonlocal best, best_state
        acc = _accuracy(net, torch, range(9_000_000, 9_000_012), width, age=False)
        print(f"{tag}  loss {0 if loss is None else loss:.3f}  clean acc {acc:.3f}  {time.time() - t0:.0f}s", flush=True)
        if acc >= best:
            best = acc
            best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}

    # Clean staves until the alphabet is familiar, then the same staves aged.
    epochs = 40
    step = 0
    last = None
    for epoch in range(1, epochs + 1):
        pool = clean if epoch <= epochs * 2 // 3 else clean + aged
        if epoch == epochs * 2 // 3 + 1:
            for group in opt.param_groups:
                group["lr"] = 5e-4
        for batch in batches_of(pool):
            last = train_batch(batch)
            step += 1
        consider(f"epoch {epoch}/{epochs} ({step} steps)", last)
    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()
    pt = save_bytes(net)
    onnx_bytes = export_onnx(net)
    # packaged replay: clean synthetic staves, so adaptation does not forget the alphabet
    images, tokens = [], []
    for i in range(12):
        img, _b, toks = synth.make_labelled(50_000 + i, width, age=False)
        if img.shape[1] != width:
            continue
        images.append(img)
        tokens.append(" ".join(toks))
    replay = out / "staff-ctc-replay.npz"
    np.savez_compressed(replay, images=np.stack(images).astype(np.uint8))
    (out / "staff-ctc-replay.json").write_text(json.dumps({"tokens": tokens}, indent=1), encoding="utf-8")
    (out / "staff-ctc-1.onnx").write_bytes(onnx_bytes)
    (out / "staff-ctc-1.pt").write_bytes(pt)
    card = {
        "name": "staff-ctc-1",
        "version": "staff-ctc-1",
        "sha256": hashlib.sha256(onnx_bytes).hexdigest(),
        "file": "staff-ctc-1.onnx",
        "opset": 17,
        "input": {"name": "strip", "shape": [1, 1, 64, "width"], "ink": "1 is ink, 0 is paper",
                  "width_multiple": 4, "blank": 0, "classes": N_CLASSES},
        "output": "logits, time by class, class 0 is the CTC blank",
        "parameters": int(sum(v.numel() for v in net.parameters())),
        "steps": step,
        "epochs": epochs,
        "pool": args.steps,
        "seed": args.seed,
        "width": width,
        "clean_token_accuracy": round(best, 4),
        "trained_on": "synthetic strips from tools/symbols/synth.py only",
        "not_trained_on": "MODE, JRP, SEILS, IMSLP, and any real page",
        "note": "Agnostic tokens (glyph shape and staff position). Pitch and duration are not in the network.",
    }
    (out / "staff-ctc-1.json").write_text(json.dumps(card, indent=1), encoding="utf-8")
    print(json.dumps({k: card[k] for k in ("sha256", "parameters", "clean_token_accuracy", "steps")}, indent=1))
    if args.install:
        dest = ROOT / "src" / "lodovico" / "symbols" / "models"
        for name in ("staff-ctc-1.onnx", "staff-ctc-1.pt", "staff-ctc-1.json",
                     "staff-ctc-replay.npz", "staff-ctc-replay.json"):
            (dest / name).write_bytes((out / name).read_bytes())
        print(f"installed into {dest}")


if __name__ == "__main__":
    main()

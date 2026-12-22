"""Train the whole-staff reader and write staff-ctc-1.

    python tools/symbols/train_ctc.py [--max-steps 3000] [--patience 4] [--real-dir DIR] [--install]

The curriculum has two parts. First the network learns clean synthetic staves
from ``tools/symbols/synth.py``, including the four shapes the Sinfonie 1610
trial mixed up (fusa flags, rests, coloured breves, breves beside sharps).
Then, if ``--real-dir`` holds strips cut by ``real_strips.py``, those printed
staves are mixed in. A held-out split of real staves is used only to measure
accuracy, never to choose a training example.

Training always stops: at ``--max-steps`` (never more than 3000), after about
ten minutes, or when the validation token-error rate has not improved for
``--patience`` checks (default 4). No page from MODE, JRP, SEILS or IMSLP is
read. The packaged model is written only when you pass ``--install``.
"""
from __future__ import annotations

import argparse
import hashlib
import io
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

HARD_MAX_STEPS = 3000
HARD_MAX_SECONDS = 600
FOCUS = (None, None, None, "fusa", "rests", "colored_breve", "breve_sharp")


def _target(tokens: list[str]) -> list[int] | None:
    ids = []
    for tok in tokens:
        i = class_index(tok)
        if i is None:
            return None
        ids.append(i)
    return ids or None


def _sample(seed: int, width: int, age: bool, focus: str | None = None):
    img, _boxes, tokens = synth.make_labelled(seed, width, age=age, focus=focus)
    ids = _target(tokens)
    if ids is None:
        return None
    x = prepare_strip(img)
    if len(ids) >= x.shape[-1] // 4:
        return None
    return x, ids


def _token_error(ids, pred) -> tuple[int, int]:
    """Edit distance and the longer length, so a rate can be formed later."""
    n, m = len(ids), len(pred)
    dp = list(range(m + 1))
    for i, a in enumerate(ids, 1):
        prev, dp[0] = dp[0], i
        for j, b in enumerate(pred, 1):
            cur = dp[j]
            dp[j] = prev if a == b else 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return dp[m], max(n, m, 1)


def _eval_synth(net, torch, seeds, width, age) -> tuple[float, float]:
    """Return (token accuracy, token error rate) on synthetic staves."""
    net.eval()
    right = total = 0
    err = den = 0
    with torch.no_grad():
        for seed in seeds:
            got = _sample(seed, width, age)
            if got is None:
                continue
            x, ids = got
            logits = net(torch.from_numpy(x)).detach().numpy()[:, 0, :]
            pred = [class_index(s["token"]) for s in greedy_decode(logits, floor=0.05)]
            pred = [p for p in pred if p is not None]
            n = max(len(ids), len(pred), 1)
            right += sum(a == b for a, b in zip(ids, pred))
            total += n
            e, d = _token_error(ids, pred)
            err += e
            den += d
    net.train()
    acc = right / total if total else 0.0
    ter = err / den if den else 1.0
    return acc, ter


def _load_real(real_dir: Path | None) -> tuple[list, list]:
    """Load pre-extracted strips. Train and val stay apart."""
    if real_dir is None:
        return [], []
    index = real_dir / "INDEX.json"
    items = []
    if index.is_file():
        blob = json.loads(index.read_text(encoding="utf-8"))
        items = blob.get("items") or []
    else:
        for split in ("train", "val"):
            folder = real_dir / split
            if not folder.is_dir():
                continue
            for meta in sorted(folder.glob("*.json")):
                items.append(json.loads(meta.read_text(encoding="utf-8")))
    train, val = [], []
    for rec in items:
        path = real_dir / rec["file"]
        if not path.is_file():
            continue
        from PIL import Image
        img = np.asarray(Image.open(path).convert("L"))
        ids = _target(list(rec.get("tokens") or []))
        if ids is None:
            continue
        x = prepare_strip(img)
        if len(ids) >= max(8, x.shape[-1] // 4):
            # still keep shorter strips; skip only impossible CTC lengths
            if len(ids) >= x.shape[-1] // 2:
                continue
        pair = (x, ids)
        (val if rec.get("split") == "val" else train).append(pair)
    return train, val


def _eval_real(net, torch, pool) -> tuple[float, float]:
    if not pool:
        return 0.0, 1.0
    net.eval()
    right = total = 0
    err = den = 0
    with torch.no_grad():
        for x, ids in pool:
            logits = net(torch.from_numpy(x)).detach().numpy()[:, 0, :]
            pred = [class_index(s["token"]) for s in greedy_decode(logits, floor=0.05)]
            pred = [p for p in pred if p is not None]
            n = max(len(ids), len(pred), 1)
            right += sum(a == b for a, b in zip(ids, pred))
            total += n
            e, d = _token_error(ids, pred)
            err += e
            den += d
    net.train()
    return (right / total if total else 0.0), (err / den if den else 1.0)


def main() -> None:
    p = argparse.ArgumentParser(description="Train the whole-staff CRNN+CTC reader")
    p.add_argument("--steps", type=int, default=None, help="alias of --max-steps")
    p.add_argument("--max-steps", type=int, default=HARD_MAX_STEPS)
    p.add_argument("--patience", type=int, default=4,
                   help="stop after this many checks with no better validation token-error rate")
    p.add_argument("--max-seconds", type=float, default=HARD_MAX_SECONDS)
    p.add_argument("--eval-every", type=int, default=150)
    p.add_argument("--min-steps", type=int, default=1500,
                   help="do not early-stop before this many steps; the hard caps still apply")
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--width", type=int, default=256)
    p.add_argument("--real-dir", type=Path, default=None,
                   help="folder of pre-extracted real strips from real_strips.py")
    p.add_argument("--out", type=Path, default=Path("/tmp/staff-ctc-run"))
    p.add_argument("--install", action="store_true", help="copy the result into src/lodovico/symbols/models")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--from-installed", action="store_true",
                   help="start from the packaged staff-ctc-1.pt weights when they exist")
    p.add_argument("--from-checkpoint", type=Path, default=None,
                   help="start from a .pt file; a smaller final layer is lifted into the current alphabet")
    args = p.parse_args()
    max_steps = int(args.max_steps if args.steps is None else args.steps)
    max_steps = max(1, min(HARD_MAX_STEPS, max_steps))
    patience = max(1, int(args.patience))
    min_steps = max(0, min(max_steps, int(args.min_steps)))
    max_seconds = min(float(HARD_MAX_SECONDS), max(30.0, float(args.max_seconds)))

    import torch
    torch.set_num_threads(4)
    torch.manual_seed(args.seed)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    net = build()
    installed = ROOT / "src" / "lodovico" / "symbols" / "models" / "staff-ctc-1.pt"
    ckpt = args.from_checkpoint
    if ckpt is None and args.from_installed and installed.is_file():
        ckpt = installed
    if ckpt is not None and Path(ckpt).is_file():
        raw = Path(ckpt).read_bytes()
        try:
            from lodovico.symbols.crnn_torch import load_bytes
            net = load_bytes(raw)
        except Exception:
            # An older reader may have a smaller alphabet. Keep every matching
            # weight and copy the old output rows into the new final layer.
            blob = torch.load(io.BytesIO(raw), map_location="cpu", weights_only=True)
            state = blob.get("state") if isinstance(blob, dict) else None
            if not isinstance(state, dict):
                raise
            cur = net.state_dict()
            for k, v in state.items():
                if k in cur and tuple(cur[k].shape) == tuple(v.shape):
                    cur[k] = v
                elif k in cur and cur[k].ndim == v.ndim and cur[k].shape[1:] == v.shape[1:] and cur[k].shape[0] >= v.shape[0]:
                    cur[k][: v.shape[0]] = v
            net.load_state_dict(cur)
        net.train()
    opt = torch.optim.AdamW(net.parameters(), lr=2e-3, weight_decay=1e-4)
    loss_fn = torch.nn.CTCLoss(blank=0, zero_infinity=True)
    rng = np.random.default_rng(args.seed)
    best_ter = 9.0
    best_acc = -1.0
    best_state = None
    stale = 0
    t0 = time.time()
    width = int(args.width)

    def draw_pool(n: int, age: bool, seed0: int):
        pool = []
        seed = seed0
        while len(pool) < n and seed < seed0 + n * 8:
            focus = FOCUS[seed % len(FOCUS)]
            got = _sample(seed, width, age, focus=focus)
            seed += 1
            if got is not None:
                pool.append(got)
        return pool

    print("drawing synthetic staves", flush=True)
    clean = draw_pool(256, False, 1)
    aged = draw_pool(128, True, 100_000)
    real_train, real_val = _load_real(args.real_dir)
    print(f"{len(clean)} clean, {len(aged)} aged, {len(real_train)} real train, {len(real_val)} real val",
          flush=True)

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

    def draw_batch(step: int):
        batch = []
        # Learn the alphabet on synthetic staves first. Real printed strips
        # join only in the last third, and then only as a minority of each
        # batch, so a rough staff split cannot wash out the synthetic shapes.
        use_real = bool(real_train) and step > max_steps * 2 // 3
        for _ in range(args.batch):
            if use_real and rng.random() < 0.20:
                batch.append(real_train[int(rng.integers(0, len(real_train)))])
            elif step > max_steps // 2 and aged:
                batch.append(aged[int(rng.integers(0, len(aged)))])
            else:
                batch.append(clean[int(rng.integers(0, len(clean)))])
        return batch

    def consider(tag: str, loss: float | None) -> bool:
        """Measure validation error. Return True when patience is exhausted."""
        nonlocal best_ter, best_acc, best_state, stale
        acc, ter = _eval_synth(net, torch, range(9_000_000, 9_000_024), width, age=False)
        racc, rter = _eval_real(net, torch, real_val) if real_val else (acc, ter)
        # Early stopping watches the synthetic validation token-error rate,
        # which is stable. The held-out real rate is printed beside it and
        # written on the model card; those staves are never used as training
        # examples.
        watch = ter
        print(f"{tag}  loss {0 if loss is None else loss:.3f}  synth acc {acc:.3f} ter {ter:.3f}  "
              f"real acc {racc:.3f} ter {rter:.3f}  {time.time() - t0:.0f}s", flush=True)
        improved = watch < best_ter - 1e-4
        if improved or best_state is None:
            best_ter = watch
            best_acc = acc
            best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
            stale = 0
        elif watch < 0.995:
            stale += 1
        # Give the small network time to leave the blank-output stage before
        # patience is allowed to stop the run. The step and time caps still hold.
        if step < min_steps:
            return False
        return stale >= patience

    step = 0
    last = None
    stop_reason = "max-steps"
    while step < max_steps:
        if time.time() - t0 >= max_seconds:
            stop_reason = "max-seconds"
            break
        last = train_batch(draw_batch(step))
        step += 1
        if step == max_steps * 2 // 3:
            for group in opt.param_groups:
                group["lr"] = 4e-4
        if step % max(1, args.eval_every) == 0 or step == max_steps:
            if consider(f"step {step}/{max_steps}", last):
                stop_reason = "patience"
                break
    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()
    pt = save_bytes(net)
    onnx_bytes = export_onnx(net)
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
    synth_acc, synth_ter = _eval_synth(net, torch, range(9_000_000, 9_000_024), width, age=False)
    # If the chosen checkpoint never learned to emit tokens, say so honestly.
    if synth_acc == 0.0 and best_acc <= 0.0:
        print("warning: validation accuracy is still zero; the installed reader may be weak", flush=True)
    real_acc, real_ter = _eval_real(net, torch, real_val) if real_val else (None, None)
    trained_on = "synthetic strips from tools/symbols/synth.py"
    if real_train:
        trained_on += ("; real printed staff strips from the stored 1610 Sinfonie and "
                       "1597/1617 Gabrieli prints (scans themselves are not in git)")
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
        "max_steps": max_steps,
        "patience": patience,
        "stop_reason": stop_reason,
        "seed": args.seed,
        "width": width,
        "clean_token_accuracy": round(synth_acc, 4),
        "clean_token_error_rate": round(synth_ter, 4),
        "real_val_token_accuracy": None if real_acc is None else round(real_acc, 4),
        "real_val_token_error_rate": None if real_ter is None else round(real_ter, 4),
        "trained_on": trained_on,
        "not_trained_on": "MODE, JRP, SEILS, IMSLP, editorial accidentals (\\ed, \\rpt), modern edition pictures",
        "note": "Agnostic tokens (glyph shape and staff position). Pitch and duration are not in the network.",
    }
    (out / "staff-ctc-1.json").write_text(json.dumps(card, indent=1), encoding="utf-8")
    print(json.dumps({k: card[k] for k in ("sha256", "parameters", "clean_token_accuracy",
                                           "real_val_token_error_rate", "steps", "stop_reason")}, indent=1))
    if args.install:
        dest = ROOT / "src" / "lodovico" / "symbols" / "models"
        for name in ("staff-ctc-1.onnx", "staff-ctc-1.pt", "staff-ctc-1.json",
                     "staff-ctc-replay.npz", "staff-ctc-replay.json"):
            (dest / name).write_bytes((out / name).read_bytes())
        print(f"installed into {dest}")


if __name__ == "__main__":
    main()

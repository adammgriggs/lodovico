"""Train the whole-staff reader and write staff-ctc-2.

    python tools/symbols/train_ctc.py [--max-steps 25000] [--patience 6] [--real-dir DIR] [--install]

How training proceeds:
1. Load the real printed strips, already cut into separate training and
   validation groups, and draw a fixed set of 400 synthetic validation strips.
2. In phase A, learn from newly drawn synthetic strips. Several worker processes
   draw the next batches while the main process trains, so neither waits long.
3. In phase B, replace one fifth of each batch with real printed strips. This
   begins when synthetic validation accuracy reaches 60%, or after 8,000 steps.
4. At regular checks, measure accuracy on both untouched validation sets by
   counting the corrections needed to match the right symbols, and save the
   model whenever the sum of the two accuracies is the best so far.
5. Stop at the step limit, the time limit, or after six checks without improvement,
   and export the best saved model.

Fresh drawings prevent the network from memorising a small collection of
pictures. Real validation strips are never used for a training step.
Continuation options:
- --from-checkpoint copies the learned weights of an earlier run and starts a
  new set of steps. Its learning rate begins at 0.0005 and falls along a cosine
  curve. The earlier checkpoint itself is not overwritten when another output
  folder is used.
- --phase-b-from-start includes real printed strips immediately.
- --real-fraction sets their share of each phase B batch; the default is 20%.
- --paper-dir places 60% of synthetic training strips on real blank paper.
- --lily-only trains exclusively on saved default-style LilyPond strips from
  the very first step, starting with new weights unless a checkpoint is given.
  It accepts no real printed strips.
- --save-every saves the current weights at a fixed interval. Every run also
  keeps last-checkpoint.pt, the weights at its final step, so a series of short
  runs can continue where the previous one ended rather than from its best check.
The fixed validation pictures remain unchanged so runs can be compared.

The packaged model changes only when --install is passed.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import multiprocessing
import signal
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "symbols"))

from lodovico.symbols.agnostic import (  # noqa: E402
    N_POSITIONS, N_SHAPE_CLASSES, SHAPES, encode_tokens,
)
from lodovico.symbols.crnn_torch import (  # noqa: E402
    build, export_onnx, frame_count, load_bytes, required_frames, save_bytes, training_loss,
)
from lodovico.symbols.ctc import decode_two_heads, prepare_strip  # noqa: E402

import synth  # noqa: E402

HARD_MAX_STEPS = 25000
HARD_MAX_SECONDS = 150 * 60
PHASE_A_STEPS = 8000
PHASE_A_ACCURACY = 0.60
MODEL_NAME = "staff-ctc-2"
FOCUS = (None, None, None, "fusa", "rests", "colored_breve", "breve_sharp")

# Each purpose has its own range of random seeds. A validation picture therefore
# cannot also appear as a training picture.
TRAIN_SEED = 1
TRAIN_RANGE = 1_000_000_000
VAL_SEED = 2_000_000_000
REPLAY_SEED = 3_000_000_000


def _target(tokens: list[str]):
    """Split a strip's labels into shape and position answers; reject unknown labels."""
    if not tokens:
        return None
    try:
        return encode_tokens(tokens)
    except ValueError:
        return None


def _sample(seed: int, width: int, age: bool, focus: str | None = None, paper_dir=None):
    """Draw one varied synthetic staff and prepare it for the network.

    An optional paper folder places 60% of these drawings on real paper
    textures. Validation leaves this option off so successive runs are measured
    on exactly the same synthetic pictures.
    """
    img, _boxes, tokens = synth.make_labelled(seed, width, age=age, focus=focus, varied=True,
                                             paper_dir=paper_dir)
    target = _target(tokens)
    if target is None:
        return None
    x = prepare_strip(img)
    if frame_count(x.shape[-1]) < required_frames(target[0]):
        return None
    return x, target, list(tokens)


def _token_error(ids, pred) -> tuple[int, int]:
    """Count insertions, deletions and substitutions between two token sequences."""
    n, m = len(ids), len(pred)
    dp = list(range(m + 1))
    for i, a in enumerate(ids, 1):
        prev, dp[0] = dp[0], i
        for j, b in enumerate(pred, 1):
            cur = dp[j]
            dp[j] = prev if a == b else 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return dp[m], max(n, m, 1)


def _shape(token: str) -> str:
    """Return only the kind of symbol, ignoring its position on the staff."""
    return token.rpartition("@")[0] if "@" in token else token


def _evaluate_detail(net, torch, pool) -> tuple[float, int, int, int, float]:
    """Measure how well the reader matches the correct symbols on held-out strips.

    Count the smallest number of corrections needed to turn the reader's answer
    into the correct answer: adding a missing symbol, removing an extra one, or
    changing a wrong one. Divide by the number of correct symbols and subtract
    from one. The result never goes below zero. A single missed or extra symbol
    therefore costs only that mistake, rather than making every later symbol
    look wrong. Longer strips count for more, in proportion to their length.

    The full score requires both the shape and the staff position to be right.
    A second score compares shapes alone. The separate error count keeps all
    corrections, even when there are more corrections than correct symbols.
    """
    if not pool:
        return 0, 0, 0, 0, 0.0
    net.eval()
    right = 0.0
    shapes = 0.0
    total = err = den = 0
    # Only strips of the same width run together, so evaluation adds no padding
    # and gives the same result as reading each strip by itself.
    groups: dict[int, list] = {}
    for item in pool:
        groups.setdefault(int(item[0].shape[-1]), []).append(item)
    with torch.no_grad():
        for width in sorted(groups):
            group = groups[width]
            for start in range(0, len(group), 16):
                chunk = group[start:start + 16]
                x = torch.from_numpy(np.concatenate([item[0] for item in chunk], axis=0))
                sh, ps = net(x)
                sh, ps = sh.numpy(), ps.numpy()
                for b, (_x, _target_, truth) in enumerate(chunk):
                    pred = [s["token"] for s in decode_two_heads(sh[:, b, :], ps[:, b, :], floor=0.05)]
                    e, d = _token_error(truth, pred)
                    n = max(len(truth), 1)
                    right += max(0.0, n - e)
                    shape_e, _ = _token_error([_shape(t) for t in truth], [_shape(t) for t in pred])
                    shapes += max(0.0, n - shape_e)
                    total += n
                    err += e
                    den += d
    net.train()
    return right, total, err, den, shapes


def _rates(counts) -> tuple[float, float]:
    """Convert accumulated counts into accuracy and error rate."""
    right, total, err, den = counts[:4]
    return (max(0.0, right / total) if total else 0.0), (err / den if den else 1.0)


def _shape_rate(counts) -> float:
    """Convert accumulated counts into accuracy for symbol shapes alone."""
    return max(0.0, counts[4] / counts[1]) if len(counts) > 4 and counts[1] else 0.0


def _evaluate(net, torch, pool) -> tuple[float, float]:
    """Measure accuracy and error rate over a complete validation set."""
    return _rates(_evaluate_detail(net, torch, pool))


def _load_real(real_dir: Path | None):
    """Load previously cut real strips in a fixed order, keeping the splits apart."""
    if real_dir is None:
        return [], [], []
    if not real_dir.is_dir():
        raise SystemExit(f"Real-strip folder does not exist: {real_dir}")
    index = real_dir / "INDEX.json"
    items = []
    if index.is_file():
        items = json.loads(index.read_text(encoding="utf-8")).get("items") or []
    else:
        for split in ("train", "val"):
            folder = real_dir / split
            if folder.is_dir():
                for meta in sorted(folder.glob("*.json")):
                    items.append(json.loads(meta.read_text(encoding="utf-8")))
    from PIL import Image
    train, val, train_records = [], [], []
    for rec in sorted(items, key=lambda r: str(r["file"])):
        path = real_dir / rec["file"]
        if not path.is_file():
            continue
        tokens = list(rec.get("tokens") or [])
        target = _target(tokens)
        if target is None:
            continue
        with Image.open(path) as im:
            img = np.asarray(im.convert("L"))
        x = prepare_strip(img)
        if frame_count(x.shape[-1]) < required_frames(target[0]):
            continue
        item = (x, target, tokens)
        if rec.get("split") == "val":
            val.append(item)
        else:
            train.append(item)
            train_records.append(rec)
    return train, val, train_records


def _save_checkpoint(torch, net, step: int, phase: str, path: Path) -> None:
    """Save the current weights and the step they came from.

    The file is first written under a temporary name and then moved into place,
    so anyone reading the folder sees either the previous file or a complete one.
    """
    temporary = path.with_suffix(".tmp")
    torch.save({"state": {k: v.detach().cpu().clone() for k, v in net.state_dict().items()},
                "step": step, "phase": phase}, temporary)
    temporary.replace(path)


def _worker_init(_worker_id: int) -> None:
    """Keep each drawing worker to one processor thread to avoid competing for cores."""
    import cv2
    import torch
    cv2.setNumThreads(1)
    torch.set_num_threads(1)
    # The main process, rather than its workers, handles the time limit.
    signal.signal(signal.SIGALRM, signal.SIG_IGN)



class SyntheticBatches:
    """An indexed source of fresh synthetic batches.

    Each batch index determines its own random seeds. Half the pictures are
    clean and half imitate aged paper. Nothing is stored between calls: every
    training step receives newly drawn strips, and the same index always gives
    the same strips, whichever worker happens to draw them.
    """

    def __init__(self, steps: int, batch: int, width: int, seed: int, paper_dir=None):
        self.steps = steps
        self.batch = batch
        self.width = width
        self.seed = seed
        self.paper_dir = str(paper_dir) if paper_dir is not None else None

    def __len__(self):
        return self.steps

    def __getitem__(self, index: int):
        out = []
        for j in range(self.batch):
            base = ((self.seed % 10) * 100_000_000
                    + (index * self.batch + j) * 8) % (TRAIN_RANGE - 8)
            # Alternate clean and aged pictures. With an odd batch size the
            # starting kind also alternates between batches.
            age = bool((j + (index if self.batch % 2 else 0)) % 2)
            for attempt in range(8):
                seed = TRAIN_SEED + base + attempt
                focus = FOCUS[(index + j + attempt) % len(FOCUS)]
                got = _sample(seed, self.width, age, focus, self.paper_dir)
                if got is not None:
                    out.append(got)
                    break
            else:
                raise RuntimeError("Could not draw a usable synthetic staff.")
        return out


def _identity(batch):
    """Pass an already assembled batch through the loader unchanged."""
    return batch


class _TimeLimit(Exception):
    """Raised by the timer when the allowed training time has elapsed."""


def _trained_on(records, count: int) -> str:
    """Describe only the sources that actually contributed training pictures."""
    text = f"fresh synthetic strips from tools/symbols/synth.py ({count} strips drawn for training)"
    if not records:
        return text
    names = {
        "sinfonie": "the 1610 Sinfonie",
        "g1597": "the 1597 Gabrieli print (Hoc tegitur)",
        "g1617": "the 1617 Gabrieli print (Promptuarii musici)",
    }
    found = sorted({str(r.get("id", "")).split("-")[0] for r in records})
    sources = [names.get(k, k or "provided printed strips") for k in found]
    return text + (f"; {len(records)} real printed staff strips from " + ", ".join(sources)
                   + " (scans and labels themselves are not in git)")


def install_card_path() -> Path:
    """Locate the description of the packaged whole-staff reader."""
    return ROOT / "src" / "lodovico" / "symbols" / "models" / f"{MODEL_NAME}.json"


def main() -> None:
    p = argparse.ArgumentParser(description="Train the two-headed whole-staff CRNN+CTC reader")
    p.add_argument("--steps", type=int, default=None, help="alias of --max-steps")
    p.add_argument("--max-steps", type=int, default=HARD_MAX_STEPS)
    p.add_argument("--patience", type=int, default=6,
                   help="stop after this many checks without a better sum of synthetic and real accuracy")
    p.add_argument("--max-seconds", type=float, default=HARD_MAX_SECONDS)
    p.add_argument("--eval-every", type=int, default=500)
    p.add_argument("--batch", type=int, default=16)
    p.add_argument("--width", type=int, default=512)
    p.add_argument("--workers", type=int, default=6, help="parallel processes drawing synthetic strips")
    p.add_argument("--threads", type=int, default=8)
    p.add_argument("--lily-dir", type=Path, default=None,
                   help="Folder of LilyPond-rendered strips (same INDEX.json format as --real-dir). "
                        "They are only ever used for training, never for the real-print score.")
    p.add_argument("--lr", type=float, default=None,
                   help="starting learning rate (default 0.0005 when continuing, 0.001 when fresh)")
    p.add_argument("--lily-fraction", type=float, default=0.25,
                   help="Average share of each phase-B batch taken from --lily-dir.")
    p.add_argument("--real-dir", type=Path, default=None,
                   help="folder of pre-extracted real strips from real_strips.py")
    p.add_argument("--out", type=Path, default=Path("/tmp/staff-ctc-run"))
    p.add_argument("--install", action="store_true", help="copy the result into src/lodovico/symbols/models")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--from-installed", action="store_true",
                   help="start from the packaged staff-ctc-2.pt weights when they exist")
    p.add_argument("--from-checkpoint", type=Path, default=None,
                   help="continue from compatible staff-ctc-2 weights, starting a new cosine schedule at 0.0005")
    p.add_argument("--paper-dir", type=Path, default=None,
                   help="folder of prepared paper crops or facsimile pages; texture 60 percent of synthetic training strips")
    p.add_argument("--phase-b-from-start", action="store_true",
                   help="mix real printed strips into training from the first step")
    p.add_argument("--real-fraction", type=float, default=None,
                   help="fraction of each phase B training batch taken from real printed strips (default: 0.2; 0 with --lily-only)")
    p.add_argument("--lily-only", action="store_true",
                   help="train only on saved strips from --lily-dir, beginning at the first step; no real strips")
    p.add_argument("--save-every", type=int, default=0, metavar="N",
                   help="save step-NNNN.pt every N steps and record training loss in losses.csv (default: 0, off)")
    explicit = list(sys.argv[1:])
    args = p.parse_args()
    if args.lily_only:
        # Choosing the exclusive mode settles the mixture, but conflicting
        # explicit choices are refused rather than silently ignored.
        if args.lily_dir is None:
            p.error("--lily-only requires --lily-dir")
        if args.real_dir is not None or args.real_fraction not in (None, 0):
            p.error("--lily-only cannot use real printed strips")
        if args.paper_dir is not None:
            p.error("--lily-only cannot use --paper-dir; prepare textures with degrade_strips.py instead")
        given_fraction = any(x == "--lily-fraction" or x.startswith("--lily-fraction=") for x in explicit)
        if given_fraction and args.lily_fraction != 1:
            p.error("--lily-only requires --lily-fraction 1")
        args.lily_fraction = 1.0
        args.phase_b_from_start = True
        args.real_fraction = 0.0
    if args.real_fraction is None:
        args.real_fraction = 0.2
    if not math.isfinite(args.real_fraction) or not 0.0 <= args.real_fraction <= 1.0:
        p.error("--real-fraction must be between 0 and 1")
    if not math.isfinite(args.lily_fraction) or not 0.0 <= args.lily_fraction <= 1.0:
        p.error("--lily-fraction must be between 0 and 1")
    if args.lr is not None and (not math.isfinite(args.lr) or args.lr <= 0):
        p.error("--lr must be a positive number")
    if args.save_every < 0:
        p.error("--save-every cannot be negative")
    max_steps = int(args.max_steps if args.steps is None else args.steps)
    max_steps = max(1, min(HARD_MAX_STEPS, max_steps))
    patience = max(1, int(args.patience))
    max_seconds = min(float(HARD_MAX_SECONDS), max(1.0, float(args.max_seconds)))
    if args.batch < 2 or args.width < 16 or args.workers < 0:
        p.error("batch must be at least 2, width at least 16, and workers cannot be negative")

    t0 = time.time()
    import torch
    from torch.utils.data import DataLoader
    torch.set_num_threads(max(1, args.threads))
    torch.manual_seed(args.seed)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    width = int(args.width)
    net = build()
    installed = ROOT / "src" / "lodovico" / "symbols" / "models" / f"{MODEL_NAME}.pt"
    ckpt = args.from_checkpoint
    if ckpt is None and args.from_installed and installed.is_file():
        ckpt = installed
    if ckpt is not None:
        # Prevent a continuation from replacing the checkpoint it is reading.
        protected = {
            (out / "best-checkpoint.pt").resolve(),
            (out / "last-checkpoint.pt").resolve(),
            (out / f"{MODEL_NAME}.pt").resolve(),
        }
        if args.save_every:
            protected.update((out / f"step-{n:04d}.pt").resolve()
                             for n in range(args.save_every, max_steps + 1, args.save_every))
        if Path(ckpt).resolve() in protected:
            p.error("choose an output folder that will not overwrite the starting checkpoint")
        net = load_bytes(Path(ckpt).read_bytes())
        print(f"loaded starting weights from {ckpt}", flush=True)
    # Continuing an already trained reader uses smaller changes to its weights.
    # Both kinds of run gradually reduce the learning rate to zero.
    starting_step = None
    if ckpt is not None:
        starting_step = torch.load(io.BytesIO(Path(ckpt).read_bytes()), map_location="cpu",
                                   weights_only=True).get("step")
    initial_lr = 5e-4 if args.from_checkpoint is not None else 1e-3
    if args.lr is not None:
        # A chosen starting rate, e.g. a gentler one for short top-up runs.
        initial_lr = args.lr
    opt = torch.optim.Adam(net.parameters(), lr=initial_lr)
    rng = np.random.default_rng(args.seed)

    real_train, real_val, real_records = _load_real(args.real_dir)
    # LilyPond strips: rendered from the owner's mensural template, so every
    # symbol is labelled exactly. They join training only; any 'val' items are
    # folded into training so the real-print score stays purely real.
    lily_a, lily_b, _ = _load_real(args.lily_dir)
    lily_train = lily_a + lily_b
    if lily_train:
        print(f"LilyPond strips: {len(lily_train)} for training, fraction {args.lily_fraction:.2f}", flush=True)
    print(f"loaded real strips: {len(real_train)} train, {len(real_val)} val", flush=True)
    if args.lily_dir is not None and not lily_train:
        p.error(f"no usable LilyPond strips found in {args.lily_dir}")
    if args.phase_b_from_start and not (real_train or lily_train):
        p.error("--phase-b-from-start requires a folder containing real or LilyPond training strips")
    if args.paper_dir is not None:
        # Open the paper collection before starting workers so they all share it.
        try:
            paper = synth._paper_data(str(args.paper_dir.resolve()))
        except ValueError as e:
            p.error(str(e))
        print(f"loaded paper crops: {len(paper)}; 60% of synthetic training strips use paper texture",
              flush=True)

    # Build the fixed validation set in parallel. Each validation index is one
    # strip; retrying with another index keeps exactly 200 of each kind.
    val_clean, val_aged = [], []
    # Start drawing workers from a fresh process rather than copying this one.
    # The main process has already started several library threads while loading
    # the model and pictures. Copying it can leave a worker waiting forever for
    # a thread that no longer exists in that worker. Fresh workers avoid this,
    # and each picture still depends only on its seed, so the drawings are unchanged.
    context = multiprocessing.get_context("forkserver") if sys.platform.startswith("linux") else None
    pool = (multiprocessing.get_context('forkserver').Pool(args.workers, initializer=_worker_init, initargs=(0,))
            if context is not None and args.workers else None)
    try:
        for age, dest in ((False, val_clean), (True, val_aged)):
            offset = 0
            while len(dest) < 200:
                jobs = [(VAL_SEED + (100_000 if age else 0) + offset + i, width, age,
                         FOCUS[(offset + i) % len(FOCUS)]) for i in range(200 - len(dest))]
                offset += len(jobs)
                got = pool.starmap(_sample, jobs, chunksize=4) if pool else [_sample(*job) for job in jobs]
                dest.extend(item for item in got if item is not None)
    finally:
        if pool is not None:
            pool.close()
            pool.join()
    validation = val_clean + val_aged
    print(f"fixed synthetic validation: {len(val_clean)} clean, {len(val_aged)} aged; "
          f"workers {args.workers}; preparation {time.time() - t0:.0f}s", flush=True)

    dataset = SyntheticBatches(max_steps, args.batch, width, args.seed, paper_dir=args.paper_dir)
    loader_args = dict(batch_size=None, shuffle=False, num_workers=args.workers, collate_fn=_identity)
    if args.workers:
        loader_args.update(worker_init_fn=_worker_init, prefetch_factor=2,
                           multiprocessing_context=multiprocessing.get_context("forkserver"))
    if args.lily_only:
        # Every place in each training batch will be filled from the saved
        # LilyPond strips. Supply empty places so no discarded pictures are
        # drawn. The fixed validation pictures are still drawn as before.
        dataset = [[None] * args.batch] * max_steps
        loader_args = dict(batch_size=None, shuffle=False, num_workers=0, collate_fn=_identity)
    loader = DataLoader(dataset, **loader_args)

    phase = "B" if args.phase_b_from_start else "A"
    print(f"starting phase {phase}; real fraction in phase B {args.real_fraction:.2f}; "
          f"initial learning rate {initial_lr:.6f}; limits {max_steps} steps, {max_seconds:.0f} seconds",
          flush=True)
    step = 0
    stale = 0
    best_score = -1.0
    best = None
    stop_reason = "max-steps"
    last = None
    synthetic_count = 0
    real_fraction = 0.0
    lily_carry = 0.0
    lily_seen = 0
    evaluated_step = -1
    recent: list[float] = []


    def evaluate_all():
        """Return clean, aged, combined synthetic, and real validation results."""
        # Evaluate once per set. The combined synthetic score weights each
        # strip by its number of symbols, matching an evaluation of the whole set.
        clean = _evaluate_detail(net, torch, val_clean)
        aged = _evaluate_detail(net, torch, val_aged)
        real = _evaluate_detail(net, torch, real_val)
        both = tuple(a + b for a, b in zip(clean, aged))
        # Remember the shape-only scores for the written progress report.
        shape_scores.update(clean=_shape_rate(clean), aged=_shape_rate(aged),
                            synthetic=_shape_rate(both), real=_shape_rate(real))
        return _rates(clean), _rates(aged), _rates(both), _rates(real)

    shape_scores: dict[str, float] = {}

    def consider() -> bool:
        """Evaluate both validation sets, save an improvement, and report exhaustion."""
        nonlocal stale, best_score, best, evaluated_step, phase
        clean, aged, combined, real = evaluate_all()
        evaluated_step = step
        # Choose the saved reader by adding the synthetic and real-print
        # accuracies. Both are based on the number of corrections needed.
        score = combined[0] + real[0]
        improved = score > best_score or best is None
        if improved:
            best_score = score
            stale = 0
            best = {
                "state": {k: v.detach().cpu().clone() for k, v in net.state_dict().items()},
                "step": step, "phase": phase, "clean": clean, "aged": aged,
                "combined": combined, "real": real,
                "shape_scores": dict(shape_scores),
                "synthetic_count": synthetic_count,
                "used_real": phase == "B" and real_seen > 0,
            }
            torch.save(best, out / "best-checkpoint.pt")
        else:
            stale += 1
        lr = opt.param_groups[0]["lr"]
        print(f"step {step}/{max_steps} phase {phase} loss {0 if last is None else last:.3f} "
              f"lr {lr:.6f} synth acc {combined[0]:.4f} ter {combined[1]:.4f} "
              f"clean acc {clean[0]:.4f} aged acc {aged[0]:.4f} "
              f"real acc {real[0]:.4f} ter {real[1]:.4f} "
              f"shapes synth {shape_scores['synthetic']:.4f} real {shape_scores['real']:.4f} "
              f"sum {score:.4f} "
              f"stale {stale}/{patience} {'saved ' if improved else ''}"
              f"{time.time() - t0:.0f}s", flush=True)
        if phase == "A" and (combined[0] >= PHASE_A_ACCURACY or step >= PHASE_A_STEPS):
            phase = "B"
            # Give the new mixture its own chance to improve. The best checkpoint
            # is retained, and both hard limits continue unchanged.
            stale = 0
            print(f"entering phase B at step {step}: "
                  + ("synthetic validation reached 60%" if combined[0] >= PHASE_A_ACCURACY
                     else "phase A step limit reached"), flush=True)
        return stale >= patience

    real_seen = 0

    def on_timer(_signum, _frame):
        raise _TimeLimit()

    def on_term(_signum, _frame):
        raise _TimeLimit()

    # Leave a little time before the hard limit to write the finished model.
    reserve = min(30.0, max_seconds * 0.1)
    old_alarm = signal.signal(signal.SIGALRM, on_timer)
    old_term = signal.signal(signal.SIGTERM, on_term)
    remaining = max_seconds - reserve - (time.time() - t0)
    signal.setitimer(signal.ITIMER_REAL, max(0.01, remaining))
    try:
        iterator = iter(loader)
        while step < max_steps:
            elapsed = time.time() - t0
            if elapsed >= max_seconds - reserve:
                stop_reason = "max-seconds"
                break
            batch = list(next(iterator))
            if phase == "B" and real_train:
                # Carry any fractional number of real strips into the next
                # batch so the requested average is maintained over time.
                real_fraction += args.real_fraction * args.batch
                n_real = min(args.batch, int(real_fraction + 1e-9))
                real_fraction -= n_real
                # Choose distinct places, leaving the clean and aged synthetic
                # pictures as evenly represented as possible.
                clean_places = [j for j in range(args.batch) if j % 2 == 0]
                aged_places = [j for j in range(args.batch) if j % 2 == 1]
                n_clean = n_real // 2 + (n_real % 2 if step % 4 < 2 else 0)
                n_clean = max(0, min(n_clean, len(clean_places), n_real))
                n_clean = max(n_clean, n_real - len(aged_places))
                places = [clean_places[(step + j) % len(clean_places)] for j in range(n_clean)]
                places += [aged_places[(step + j) % len(aged_places)] for j in range(n_real - n_clean)]
                for pos in places:
                    batch[pos] = real_train[int(rng.integers(0, len(real_train)))]
                real_seen += n_real
            n_lily = 0
            if phase == "B" and lily_train and args.lily_fraction > 0:
                # Same carrying rule as the real strips, filling places the real
                # strips did not take.
                lily_carry += args.lily_fraction * args.batch
                used = set(places) if real_train else set()
                free = [j for j in range(args.batch) if j not in used]
                n_lily = min(len(free), int(lily_carry + 1e-9))
                lily_carry -= n_lily
                for k in range(n_lily):
                    batch[free[(step + k) % len(free)]] = lily_train[int(rng.integers(0, len(lily_train)))]
                lily_seen += n_lily
            synthetic_count += len(batch) - (n_real if phase == "B" and real_train else 0) - n_lily

            # Cosine decay follows whichever limit is closer, so the learning
            # rate still declines if the time limit arrives before the step limit.
            progress = min(1.0, max(step / max_steps, elapsed / max(1.0, max_seconds - reserve)))
            lr = initial_lr * 0.5 * (1.0 + math.cos(math.pi * progress))
            for group in opt.param_groups:
                group["lr"] = lr

            net.train()
            step_started = time.time()
            loss = training_loss(net, [b[0] for b in batch], [b[1] for b in batch])
            if loss is not None and bool(torch.isfinite(loss)):
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
                opt.step()
                last = float(loss.detach())
                recent.append(last)
                if len(recent) > 100:
                    recent.pop(0)
            step += 1
            if args.save_every:
                avg_now = sum(recent) / len(recent) if recent else float("nan")
                # Record the training error so later checks can show when the
                # reader began to memorise its pictures.
                if step % 50 == 0 or step == max_steps or step % args.save_every == 0:
                    loss_path = out / "losses.csv"
                    new_log = not loss_path.exists()
                    with loss_path.open("a", encoding="utf-8") as loss_file:
                        if new_log:
                            loss_file.write("step,loss,average_last_100,learning_rate,elapsed_seconds\n")
                        current = float("nan") if loss is None else float(loss.detach())
                        loss_file.write(f"{step},{current:.6f},{avg_now:.6f},{lr:.6f},{time.time() - t0:.1f}\n")
                if step % args.save_every == 0:
                    checkpoint_path = out / f"step-{step:04d}.pt"
                    _save_checkpoint(torch, net, step, phase, checkpoint_path)
                    print(f"saved checkpoint {checkpoint_path.name} at step {step}; "
                          f"average loss {avg_now:.4f}; {time.time() - t0:.0f}s", flush=True)
            # Report any unusually slow step with the widths of its strips, so a
            # stall can be traced to the pictures that caused it.
            took = time.time() - step_started
            if took > 20:
                widths = sorted(int(b[0].shape[-1]) for b in batch)
                print(f"slow step {step}: {took:.0f}s, strip widths {widths}", flush=True)
            if (step in (1, 10) or step % 50 == 0) and step % max(1, args.eval_every) != 0:
                if step == 1:
                    print(f"first batch: {n_real if phase == 'B' and real_train else 0} real strips, "
                          f"{len(batch) - (n_real if phase == 'B' and real_train else 0)} synthetic strips",
                          flush=True)
                avg = sum(recent) / len(recent) if recent else float("nan")
                print(f"train step {step}/{max_steps} phase {phase} loss {avg:.3f} "
                      f"lr {lr:.6f} {time.time() - t0:.0f}s", flush=True)
            if step % max(1, args.eval_every) == 0:
                if consider():
                    stop_reason = "patience"
                    break
    except _TimeLimit:
        stop_reason = "max-seconds"
        print("time limit reached; keeping the best saved checkpoint", flush=True)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_alarm)
        signal.signal(signal.SIGTERM, old_term)

    # For a short run ending between regular checks, evaluate the final weights
    # if time remains. A run stopped by the timer uses the checkpoints already saved.
    if stop_reason != "max-seconds" and evaluated_step != step:
        consider()
    if best is None:
        # The shipped file should still be usable if time ran out very early.
        # Do not invent validation results: save and evaluate as a last resort.
        print("no checkpoint saved yet; evaluating current weights", flush=True)
        consider()
    # Keep the final weights before restoring the best ones for export. The
    # next short run continues from these final weights.
    _save_checkpoint(torch, net, step, phase, out / "last-checkpoint.pt")
    assert best is not None
    net.load_state_dict(best["state"])
    net.eval()
    pt = save_bytes(net)
    onnx_bytes = export_onnx(net)

    # Keep a small set of synthetic reminders for later adaptation of a profile.
    images, tokens = [], []
    i = 0
    replay_width = min(width, 256)
    while len(images) < 16:
        age = bool(len(images) % 2)
        img, _b, toks = synth.make_labelled(REPLAY_SEED + i, replay_width, age=age,
                                           focus=FOCUS[i % len(FOCUS)], varied=True)
        i += 1
        target = _target(toks)
        if target is None or img.shape[1] != replay_width:
            continue
        if frame_count(prepare_strip(img).shape[-1]) < required_frames(target[0]):
            continue
        images.append(img)
        tokens.append(" ".join(toks))
    np.savez_compressed(out / "staff-ctc-replay.npz", images=np.stack(images).astype(np.uint8))
    (out / "staff-ctc-replay.json").write_text(json.dumps({"tokens": tokens}, indent=1), encoding="utf-8")
    (out / f"{MODEL_NAME}.onnx").write_bytes(onnx_bytes)
    (out / f"{MODEL_NAME}.pt").write_bytes(pt)

    clean, aged, combined, real = best["clean"], best["aged"], best["combined"], best["real"]
    card = {
        "name": MODEL_NAME,
        "version": MODEL_NAME,
        "sha256": hashlib.sha256(onnx_bytes).hexdigest(),
        "file": f"{MODEL_NAME}.onnx",
        "opset": 17,
        "input": {"name": "strip", "shape": [1, 1, 64, "width"], "ink": "1 is ink, 0 is paper",
                  "width_multiple": 4, "blank": 0, "classes": N_SHAPE_CLASSES},
        "output": "shape_logits, time by shape class, class 0 is the CTC blank; "
                  "pos_logits, time by staff position, 17 positions from -4 to 12",
        "parameters": int(sum(v.numel() for v in net.parameters())),
        "steps": step,
        "max_steps": max_steps,
        "patience": patience,
        "stop_reason": stop_reason,
        "seed": args.seed,
        "width": width,
        "clean_token_accuracy": round(clean[0], 4),
        "clean_token_error_rate": round(clean[1], 4),
        "real_val_token_accuracy": round(real[0], 4) if real_val else None,
        "real_val_token_error_rate": round(real[1], 4) if real_val else None,
        "trained_on": ("only default-style synthetic strips generated by make_default_strips.py"
                       if args.lily_only else
                       _trained_on(real_records if best["used_real"] else [], best["synthetic_count"])),
        "not_trained_on": "MODE, JRP, SEILS, IMSLP, editorial accidentals, modern edition pictures; "
                          "handwritten manuscripts; held-out validation strips",
        "note": "Agnostic tokens (glyph shape and staff position). Pitch and duration are not in the network.",
        "phase": best["phase"],
        "final_phase": phase,
        "best_step": best["step"],
        "synthetic_val_token_accuracy": round(combined[0], 4),
        "synthetic_val_token_error_rate": round(combined[1], 4),
        "aged_token_accuracy": round(aged[0], 4),
        "aged_token_error_rate": round(aged[1], 4),
        "position_classes": N_POSITIONS,
        "shapes": list(SHAPES),
        "wall_seconds": round(time.time() - t0, 1),
        "architecture": {"conv_channels": [32, 64, 96, 128, 128], "gru_layers": 2,
                         "hidden": 192, "bidirectional": True},
    }
    if ckpt is not None:
        # A continuation inherits everything the earlier model learned.
        # Carry forward the neighbouring model description when it exists.
        previous = None
        for candidate in (Path(ckpt).with_name(f"{MODEL_NAME}.json"), install_card_path()):
            if candidate.is_file():
                candidate_card = json.loads(candidate.read_text(encoding="utf-8"))
                exported = candidate.with_suffix(".pt")
                if ((exported.is_file() and exported.read_bytes() == Path(ckpt).read_bytes())
                        or (Path(ckpt).name == "best-checkpoint.pt"
                            and candidate.parent == Path(ckpt).parent
                            and candidate_card.get("best_step") == starting_step)
                        or (Path(ckpt).name == "last-checkpoint.pt"
                            and candidate.parent == Path(ckpt).parent
                            and candidate_card.get("steps") == starting_step)):
                    previous = candidate_card
                    break
        earlier = previous.get("trained_on") if previous else "previous training recorded by the starting checkpoint"
        card["trained_on"] = f"continued from an earlier staff-ctc-2 model [{earlier}]; this run: " + card["trained_on"]
        card["continued_from_step"] = starting_step
        card["initial_learning_rate"] = initial_lr
    card["accuracy_method"] = (
        "One minus the number of added, missing and wrong symbols, divided by the number of "
        "correct symbols; never below zero for each strip.")
    card["shape_accuracy"] = {k: round(v, 4) for k, v in best.get("shape_scores", {}).items()}
    if args.paper_dir is not None:
        card["trained_on"] += "; 60% of this run's synthetic strips placed on blank paper cropped from public-domain facsimiles (scans are not in git)"
        card["paper_texture_fraction"] = synth.PAPER_FRACTION
    card["real_fraction"] = args.real_fraction
    card["lily_strips"] = len(lily_train)
    card["lily_fraction"] = args.lily_fraction if lily_train else 0.0
    card["lily_seen"] = lily_seen
    if lily_train:
        card["trained_on"] += (f"; {len(lily_train)} staff strips rendered by LilyPond from the owner's "
                               "mensural template (labels exact, generated music)")
    (out / f"{MODEL_NAME}.json").write_text(json.dumps(card, indent=1), encoding="utf-8")
    print(json.dumps(card, indent=1), flush=True)
    if args.install:
        dest = ROOT / "src" / "lodovico" / "symbols" / "models"
        for name in (f"{MODEL_NAME}.onnx", f"{MODEL_NAME}.pt", f"{MODEL_NAME}.json",
                     "staff-ctc-replay.npz", "staff-ctc-replay.json"):
            (dest / name).write_bytes((out / name).read_bytes())
        for suffix in (".onnx", ".pt", ".json"):
            old = dest / ("staff-ctc-1" + suffix)
            if old.is_file():
                old.unlink()
        print(f"installed into {dest}", flush=True)


if __name__ == "__main__":
    main()

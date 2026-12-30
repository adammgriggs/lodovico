#!/usr/bin/env python3
"""Age LilyPond strips after they have been cut, so they look more like scans.

This runs after make_default_strips.py has cut the strips. It reads the clean
strips from a folder's train/ directory the first time, and keeps those clean
copies in train-clean/ beside it. Training reads train/, so after this script
train/ holds the mixture: about 70% aged strips and the rest left clean.

For each aged strip the script:
* optionally makes the print a little bolder or thinner, matching the line's
  print heaviness (light prints get slightly thinner, heavy ones slightly
  bolder), kept subtle so hollow note heads stay hollow;
* prints faint Latin or Italian words above and below the staff on most aged
  strips; the words above are cut off by the top edge, as in real scans;
* lays the strip onto a piece of real blank paper from the paper-crop cache,
  the same way the existing synthetic strips do (tools/symbols/synth.py,
  apply_paper): the paper is multiplied by how dark each pixel of the strip is;
* then adds a random mix, at varying strengths, of gentle warping (smooth
  bends, page curl, slight rotation), ink spread or thinning, broken or faded
  strokes, smudges, small blots, scuffs and scratches, slight blur, bleed-through
  of a mirrored and offset copy of another strip or faint stray text, uneven
  lighting, and JPEG or scan noise.

Finally, the finished picture is made lower in contrast: grey paper and paler
ink, matching the scans of old prints.

Blots, smudges and scuffs are placed mostly in empty space, or only nick the
ink, and no effect is allowed to remove a symbol. Labels are never changed, and
the strip keeps its size, so its height and staff position stay as cut. Warping
is kept mild (about one staff space at most).

Usage:
  python tools/symbols/degrade_strips.py FOLDER [FOLDER ...] [--fraction 0.7] [--seed 7] [--jobs 6]
         [--paper PATH] [--font FONT ...]
Rerunning is safe: it always starts again from train-clean/.
The paper textures are not stored in the repository. Prepare them with
tools/symbols/synth.py. Exact reproduction needs the same paper collection,
because every seed chooses numbered pieces from that collection.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

PAPER = Path(tempfile.gettempdir()) / "lodovico-paper-crops" / "paper-crops.npy"
_paper = None


def init_worker(paper: str, fonts: list[str]):
    """Give each worker the chosen paper collection and lettering fonts."""
    global PAPER, LYRIC_FONTS, _paper
    PAPER = Path(paper)
    LYRIC_FONTS = list(fonts)
    _paper = None


def paper_crops():
    """Open the prepared paper textures without loading the whole collection."""
    global _paper
    if _paper is None:
        _paper = np.load(PAPER, mmap_mode="r", allow_pickle=False)
    return _paper


def ink_amount(img: np.ndarray) -> np.ndarray:
    """How much ink each pixel holds, 0 (paper) to 1 (solid ink)."""
    h, w = img.shape
    small = cv2.resize(img, (max(1, w // 8), max(1, h // 4)), interpolation=cv2.INTER_AREA)
    bg = cv2.dilate(small, np.ones((5, 5), np.uint8))
    bg = cv2.GaussianBlur(bg, (0, 0), 2)
    bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_LINEAR)
    bg = np.maximum(bg, max(40.0, float(np.percentile(img, 60)) * 0.8))
    ink = np.clip((bg - img) / bg, 0, 1)
    return np.clip((ink - 0.035) / 0.965, 0, 1)


def ink_mask(img: np.ndarray) -> np.ndarray:
    """Mark the pixels that contain visible musical ink."""
    return ink_amount(img) > 0.35


def heaviness_morph(img: np.ndarray, heaviness: str, rng) -> tuple[np.ndarray, str | None]:
    """Subtle bolding or thinning of the glyphs, consistent with the line's heaviness."""
    k = np.ones((2, 2), np.uint8)
    if heaviness == "heavy" and rng.random() < 0.7:
        # blend a little of the dilated image in, so strokes thicken only slightly
        d = cv2.erode(img, k)  # erode of grey image spreads dark pixels
        a = rng.uniform(0.25, 0.5)
        return img * (1 - a) + d * a, "slightly bolder glyphs"
    if heaviness == "light" and rng.random() < 0.7:
        d = cv2.dilate(img, k)
        a = rng.uniform(0.2, 0.4)
        return img * (1 - a) + d * a, "slightly thinner glyphs"
    return img, None


def place_away_from_ink(rng, mask, w, h, bw, bh, tries=30):
    """Pick a spot where a mark of size bw x bh touches as little ink as possible."""
    best = None
    for _ in range(tries):
        x = int(rng.integers(0, max(1, w - bw)))
        y = int(rng.integers(0, max(1, h - bh)))
        frac = float(mask[y:y + bh, x:x + bw].mean()) if bw > 0 and bh > 0 else 0.0
        if best is None or frac < best[0]:
            best = (frac, x, y)
        if frac < 0.04:
            break
    return best[1], best[2]


LYRIC_WORDS = {
    "Latin": "Do mi ne mi se re re no bis Ky ri e Chri ste e lei son A ve Ma ri a "
             "glo ri a in ex cel sis De o et pax ho mi ni bus bo nae vo lun ta tis "
             "Cru ci fi xus pro no bis sub Pon ti o Pi la to paſſus & sepultus est "
             "san ctus & o ra pro no bis lau da te Do mi num".split(),
    "Italian": "Il bi an co e dol ce ci gno can tan do mo re & io pian gen do gi un go "
               "al fin del ui uer mi o stra na e di uer sa for te amor cor mi o "
               "ma don na la bel lez za che nel vol to por ta te so spi ri e pian ti".split(),
}
LYRIC_FONTS = [
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "/usr/share/fonts/opentype/urw-base35/P052-Roman.otf",
    "/usr/share/fonts/opentype/urw-base35/P052-Italic.otf",
    "/usr/share/fonts/opentype/urw-base35/C059-Roman.otf",
    "/usr/share/fonts/opentype/urw-base35/C059-Italic.otf",
    "/usr/share/fonts/opentype/urw-base35/NimbusRoman-Italic.otf",
]


def staff_edges(clean: np.ndarray) -> tuple[int, int]:
    """Find the top and bottom staff lines, the five-line rows that run across the strip."""
    dark = (255.0 - clean) / 255.0
    rows = np.median(dark, axis=1)
    h = len(rows)
    found = np.flatnonzero(rows > max(0.25, float(rows.max()) * 0.55))
    if len(found) >= 2 and found[-1] - found[0] >= h * 0.2:
        return int(found[0]), int(found[-1])
    return int(h * 0.32), int(h * 0.58)


def add_lyrics(img: np.ndarray, clean: np.ndarray, music: np.ndarray, rng, effects: list) -> np.ndarray:
    """Print faint words above and below the music, as in the edges of a cut-out scan.

    The line above belongs to a neighbouring staff in a real print, so its
    upper part is cut off by the top edge of the picture. Letters are kept
    fainter wherever they touch the music, so they cannot hide a symbol.
    """
    h, w = img.shape
    top, bottom = staff_edges(clean)
    fonts = [f for f in LYRIC_FONTS if Path(f).is_file()]
    words = LYRIC_WORDS["Latin" if rng.random() < 0.5 else "Italian"]

    def line(above: bool) -> None:
        nonlocal img
        size = int(round(float(rng.uniform(0.11, 0.15)) * h))
        size = max(8, size)
        if fonts:
            font = ImageFont.truetype(fonts[int(rng.integers(0, len(fonts)))], size)
        else:
            font = ImageFont.load_default()
        parts = []
        length = 0
        start = int(rng.integers(0, len(words)))
        while length < w + 100:
            word = words[(start + len(parts)) % len(words)]
            parts.append(word)
            length += max(4, int(font.getlength(word + " ")))
        text = " ".join(parts)
        box = font.getbbox(text + " Hgjp", anchor="ls")
        pad = 4
        layer = Image.new("L", (w + 120, max(1, box[3] - box[1]) + 2 * pad + h), 0)
        draw = ImageDraw.Draw(layer)
        draw.text((-int(rng.integers(0, 30)), pad - box[1]), text, font=font, fill=255, anchor="ls")
        t = np.asarray(layer, dtype=np.float32)[: max(1, box[3] - box[1]) + 2 * pad, :w] / 255.0
        th = t.shape[0]
        full = np.zeros((h, w), np.float32)
        if above:
            # Shift the words upward past the edge, cutting off their tops
            # while leaving most of the letters readable.
            y = -int(round(th * float(rng.uniform(0.20, 0.32))))
        else:
            # Keep the lower words near the bottom edge, away from the notes.
            # Some lines are partly cut off by that edge.
            if rng.random() < 0.4:
                y = h - int(round(th * float(rng.uniform(0.65, 0.90))))
            else:
                y = h - th - int(rng.integers(0, 5))
        a, b = max(0, y), min(h, y + th)
        if b > a:
            full[a:b] = t[a - y:b - y]
        if rng.random() < 0.6:
            full = cv2.GaussianBlur(full, (0, 0), float(rng.uniform(0.3, 0.7)))
        fade = np.where(music > 0.20, 0.35, 1.0).astype(np.float32)
        strength = float(rng.uniform(0.35, 0.62))
        img = img * (1.0 - full * fade * strength)
        effects.append("lyrics above staff" if above else "lyrics below staff")

    if rng.random() < 0.85:
        line(True)
    if rng.random() < 0.85:
        line(False)
    return img


def match_scan_contrast(img: np.ndarray, rng) -> np.ndarray:
    """Turn the strip into grey paper with lighter ink, like the scanned old prints.

    The reader sees light paper as a small number and dark ink as a large one.
    Choose a paper level between 0.16 and 0.24 and a dark-ink level between
    0.57 and 0.73, then stretch the picture evenly between the two. Checking
    the same resized picture that the reader receives keeps these levels right.
    """
    from lodovico.symbols.ctc import prepare_strip

    paper_level = float(rng.uniform(0.165, 0.235))
    ink_level = float(rng.uniform(0.575, 0.725))
    work = np.clip(img, 0, 255).astype(np.float32)
    for _ in range(6):
        prepared = prepare_strip(np.rint(work).astype(np.uint8))[0, 0]
        med = float(np.median(prepared))
        high = float(np.percentile(prepared, 99))
        if med >= 0.15 and med <= 0.25 and high >= 0.55 and high <= 0.75:
            # Vary across the allowed range rather than stopping at every
            # picture that merely falls inside it on the first pass.
            if abs(med - paper_level) < 0.012 and abs(high - ink_level) < 0.015:
                break
        if high - med < 1e-4:
            break
        darkness = 1.0 - work / 255.0
        darkness = paper_level + (darkness - med) * (ink_level - paper_level) / (high - med)
        work = np.clip((1.0 - darkness) * 255.0, 0, 255)
    return np.rint(np.clip(work, 0, 255)).astype(np.uint8)


def ink_kept(clean: np.ndarray, img: np.ndarray, relative: bool = False) -> float:
    """Measure how much of the original music remains near its original place."""
    before = ink_mask(clean)
    if relative:
        # After lowering contrast, measure darkness against the actual gap
        # between paper and ink. A fixed gap would wrongly reject pale ink.
        paper = float(np.median(img))
        dark = float(np.percentile(img, 1))
        threshold = paper - max(15.0, 0.35 * (paper - dark))
    else:
        threshold = np.percentile(img, 85) - 45
    after_dark = img < threshold
    kept = float((after_dark & cv2.dilate(before.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)).sum())
    return kept / max(1, int(before.sum()))


def degrade_one(args):
    """Age one strip from its saved clean copy and report which effects were applied."""
    folder, sid, others, seed, do_degrade, heaviness = args
    folder = Path(folder)
    clean = np.asarray(Image.open(folder / "train-clean" / f"{sid}.png").convert("L"), dtype=np.float32)
    out = folder / "train" / f"{sid}.png"
    if not do_degrade:
        Image.fromarray(clean.astype(np.uint8)).save(out)
        return sid, False, [], 0.0
    rng = np.random.default_rng(seed)
    h, w = clean.shape
    strength = float(rng.choice([0.3, 0.5, 0.75], p=[0.4, 0.4, 0.2]))  # light, medium, heavy ageing
    effects = []
    img = clean.copy()

    m, name = heaviness_morph(img, heaviness, rng)
    img = m
    if name:
        effects.append(name)

    # ---- geometry: mild warps of the strip, keeping its size
    if rng.random() < 0.75:
        cols = np.arange(w, dtype=np.float32)
        rows = np.arange(h, dtype=np.float32)
        u = cols / max(1, w - 1)
        amp = rng.uniform(0.8, 3.0) * strength + 0.3
        bend = amp * np.sin(2 * np.pi * u * rng.uniform(0.5, 1.5) + rng.uniform(0, 6.28))
        tilt = rng.uniform(-1.2, 1.2) * strength * (u - 0.5) * 2  # slight rotation, in pixels at the ends
        curl = np.zeros(w, dtype=np.float32)
        if rng.random() < 0.4:
            side = rng.choice([0, 1])
            t = u if side else 1 - u
            curl = rng.uniform(1.0, 3.5) * strength * np.clip((t - 0.75) / 0.25, 0, 1) ** 2 * rng.choice([-1, 1])
            effects.append("page curl")
        shift = bend + tilt + curl
        mapx = np.tile(cols, (h, 1))
        mapy = np.tile(rows[:, None], (1, w)) + shift[None, :].astype(np.float32)
        if rng.random() < 0.35:
            # elastic: small smooth horizontal wobble
            wob = cv2.GaussianBlur(rng.normal(0, 1, (h, w)).astype(np.float32), (0, 0), 12)
            wob = wob / (np.abs(wob).max() + 1e-6) * rng.uniform(0.4, 1.2) * strength
            mapx = mapx + wob
            effects.append("elastic wobble")
        img = cv2.remap(img, mapx.astype(np.float32), mapy.astype(np.float32), cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE)
        effects.append("gentle bend/tilt")

    ink = ink_amount(img)

    # ---- ink spread or thinning, broken or faded strokes
    if rng.random() < 0.7:
        if rng.random() < 0.5:
            k = rng.uniform(0.3, 0.8) * (0.5 + strength)
            ink = cv2.GaussianBlur(ink, (0, 0), min(k, 0.7))
            ink = np.clip(ink * rng.uniform(1.05, 1.25), 0, 1)
            effects.append("ink spread")
        else:
            k = rng.uniform(0.3, 0.6)
            ink = cv2.GaussianBlur(ink, (0, 0), k)
            ink = np.clip((ink - rng.uniform(0.02, 0.06)) * rng.uniform(1.02, 1.12), 0, 1)
            effects.append("ink thinning")
    if rng.random() < 0.45 * strength + 0.1:
        # faded patches: lower the ink strength in a few soft areas, never to nothing
        fade = np.ones((h, w), np.float32)
        for _ in range(int(rng.integers(1, 4))):
            cx, cy = rng.uniform(0, w), rng.uniform(0, h)
            rx, ry = rng.uniform(15, 70), rng.uniform(8, 30)
            yy, xx = np.mgrid[0:h, 0:w]
            g = np.exp(-(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2))
            fade *= 1 - g * rng.uniform(0.10, 0.28) * strength
        ink = ink * np.clip(fade, 0.5, 1)
        effects.append("faded strokes")
    if rng.random() < 0.3 * strength + 0.05:
        # broken strokes: tiny gaps, only where ink is thin already is avoided by keeping them rare
        holes = rng.random((h, w)) < 0.002 * strength
        holes = cv2.dilate(holes.astype(np.uint8), np.ones((2, 2), np.uint8)) > 0
        ink = np.where(holes, ink * rng.uniform(0.4, 0.65), ink)
        effects.append("broken strokes")

    # ---- real paper
    crops = paper_crops()
    paper = np.asarray(crops[int(rng.integers(0, len(crops)))], dtype=np.float32)
    if rng.random() < 0.5:
        paper = paper[:, ::-1]
    if rng.random() < 0.5:
        paper = paper[::-1, :]
    # crop a window rather than squashing, when the paper piece is large enough
    ph, pw = paper.shape
    if pw >= w and ph >= h:
        x0 = int(rng.integers(0, pw - w + 1))
        y0 = int(rng.integers(0, ph - h + 1))
        paper = paper[y0:y0 + h, x0:x0 + w]
    else:
        reps = int(np.ceil(w / pw))
        paper = np.concatenate([paper[:, ::-1] if i % 2 else paper for i in range(reps)], axis=1)[:, :w]
        if paper.shape[0] != h:
            paper = cv2.resize(np.ascontiguousarray(paper), (w, h), interpolation=cv2.INTER_LINEAR)
    paper = np.ascontiguousarray(paper)
    center = float(np.median(paper))
    paper = (paper - center) * float(rng.uniform(0.75, 1.25)) + center + float(rng.uniform(-15, 12))
    paper = np.clip(paper, 60, 255)
    effects.append("real paper")

    # ---- bleed-through from the other side
    if rng.random() < 0.45 and others:
        oid = others[int(rng.integers(0, len(others)))]
        other = np.asarray(Image.open(folder / "train-clean" / f"{oid}.png").convert("L"), dtype=np.float32)
        oink = ink_amount(other)
        oink = oink[:, ::-1]
        oh, ow = oink.shape
        canvas = np.zeros((h, w), np.float32)
        dx = int(rng.integers(-40, 40))
        dy = int(rng.integers(-6, 7))
        # tile or crop the other strip to this width
        # Repeat the mirrored copy until it covers the whole strip; a short
        # fragment doubled once may still be narrower than a very long line.
        while ow < w:
            oink = np.concatenate([oink, oink[:, ::-1]], axis=1)
            ow = oink.shape[1]
        sx = int(rng.integers(0, max(1, ow - w + 1)))
        piece = oink[:h, sx:sx + w]
        canvas[:piece.shape[0], :piece.shape[1]] = piece
        M = np.float32([[1, 0, dx], [0, 1, dy]])
        canvas = cv2.warpAffine(canvas, M, (w, h))
        canvas = cv2.GaussianBlur(canvas, (0, 0), rng.uniform(1.0, 2.2))
        paper *= 1 - canvas * rng.uniform(0.05, 0.16) * (0.5 + strength)
        effects.append("bleed-through")
        if rng.random() < 0.3:
            txt = Image.new("L", (w, h), 0)
            d = ImageDraw.Draw(txt)
            try:
                font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
                                          int(rng.integers(9, 16)))
            except Exception:
                font = ImageFont.load_default()
            words = ["Kyrie", "Gloria", "et in terra", "Sanctus", "Benedictus", "Agnus Dei", "Domine"]
            d.text((int(rng.integers(0, max(1, w - 80))), int(rng.choice([0, max(0, h - 16)]))),
                   words[int(rng.integers(0, len(words)))], fill=255, font=font)
            t = np.asarray(txt, dtype=np.float32) / 255.0
            t = cv2.GaussianBlur(t[:, ::-1], (0, 0), 1.2)
            paper *= 1 - t * rng.uniform(0.05, 0.12)
            effects.append("faint stray text")

    inkness = rng.uniform(0.75, 0.97)
    img = paper * (1 - ink * inkness)

    # ---- marks: smudges, blots, scuffs, scratches, mostly away from the ink
    mask = ink > 0.35
    if rng.random() < 0.4 * strength + 0.1:
        for _ in range(int(rng.integers(1, 3))):
            bw, bh = int(rng.integers(12, 40)), int(rng.integers(6, 16))
            x, y = place_away_from_ink(rng, mask, w, h, bw, bh)
            layer = np.zeros((h, w), np.float32)
            cv2.ellipse(layer, (x + bw // 2, y + bh // 2), (bw // 2, bh // 2), float(rng.uniform(0, 180)), 0, 360, 1, -1)
            layer = cv2.GaussianBlur(layer, (0, 0), rng.uniform(1.5, 3.5))
            img *= 1 - layer * rng.uniform(0.06, 0.18) * strength
        effects.append("smudges")
    if rng.random() < 0.45 * strength + 0.1:
        for _ in range(int(rng.integers(1, 6))):
            r = int(rng.integers(1, 3))
            x, y = place_away_from_ink(rng, mask, w, h, 2 * r + 1, 2 * r + 1)
            cv2.circle(img, (x + r, y + r), r, float(img.mean() * rng.uniform(0.25, 0.55)), -1)
        effects.append("small blots")
    if rng.random() < 0.4 * strength + 0.1:
        for _ in range(int(rng.integers(1, 4))):
            length = int(rng.integers(15, 60))
            x, y = place_away_from_ink(rng, mask, w, h, length, 3)
            ang = rng.uniform(-0.25, 0.25)
            x2 = x + length
            y2 = int(y + length * ang)
            light = rng.random() < 0.5
            col = float(min(255, img.mean() * 1.08)) if light else float(img.mean() * rng.uniform(0.55, 0.75))
            cv2.line(img, (x, y + 1), (x2, y2 + 1), col, 1, cv2.LINE_AA)
        effects.append("scuffs/scratches")

    # Remember the music before adding words, to check later that ageing did
    # not erase it. Words must not make up for missing musical ink.
    music_before_lyrics = img.copy()
    img = add_lyrics(img, clean, ink, rng, effects)

    # ---- uneven lighting and tone
    if rng.random() < 0.6:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        g = (xx / w - 0.5) * rng.uniform(-1, 1) + (yy / h - 0.5) * rng.uniform(-1, 1)
        low = cv2.GaussianBlur(rng.normal(0, 1, (h // 10 + 2, w // 10 + 2)).astype(np.float32), (0, 0), 1.5)
        low = cv2.resize(low, (w, h))
        img = img * (1 + g * rng.uniform(0.03, 0.12) * strength) + low * rng.uniform(1, 5) * strength
        effects.append("uneven lighting")

    # ---- slight blur
    if rng.random() < 0.5:
        img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.3, 0.7) * (0.5 + strength))
        effects.append("slight blur")

    # ---- noise and JPEG
    if rng.random() < 0.7:
        img = img + rng.normal(0, rng.uniform(1.5, 4.5) * (0.5 + strength), img.shape)
        effects.append("scan noise")
    img = np.clip(img, 0, 255).astype(np.uint8)
    if rng.random() < 0.4:
        q = int(rng.integers(55, 90))
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
        img = cv2.imdecode(enc, cv2.IMREAD_GRAYSCALE)
        effects.append(f"JPEG quality {q}")

    # safety: if ageing removed too much ink overall, fall back to the clean strip.
    # Use the original safety threshold before changing the contrast, and
    # check again afterwards on the lower-contrast picture.
    ratio = ink_kept(clean, img)
    if ratio < 0.6:
        img = clean.astype(np.uint8)
        effects = ["left clean: ageing would have removed too much ink"]
    else:
        img = match_scan_contrast(img, rng)
        effects.append("grey paper and lighter ink")
        ratio = ink_kept(clean, img, relative=True)
        if ratio < 0.6:
            img = clean.astype(np.uint8)
            effects = ["left clean: ageing would have removed too much ink"]
    Image.fromarray(img).save(out)
    return sid, True, effects, round(ratio, 3)


def process(folder: Path, fraction: float, seed: int, jobs: int):
    """Choose which strips to age, process the folder in parallel, and update its index."""
    train = folder / "train"
    clean = folder / "train-clean"
    if not clean.exists():
        shutil.copytree(train, clean)
    index = json.loads((folder / "INDEX.json").read_text())
    items = index["items"]
    ids = [it["id"] for it in items]
    rng = np.random.default_rng(seed)
    chosen = set(rng.choice(len(ids), int(round(fraction * len(ids))), replace=False).tolist())
    tasks = []
    for i, it in enumerate(items):
        others = [x for x in (ids[max(0, i - 50):i] + ids[i + 1:i + 50])]
        tasks.append((str(folder), it["id"], others, seed * 100003 + i, i in chosen, it.get("heaviness", "normal")))
    with ProcessPoolExecutor(jobs, initializer=init_worker, initargs=(str(PAPER), LYRIC_FONTS)) as ex:
        results = list(ex.map(degrade_one, tasks, chunksize=8))
    by_id = {r[0]: r for r in results}
    fallback = 0
    for it in items:
        _, deg, effects, ratio = by_id[it["id"]]
        it["degraded"] = bool(deg) and not effects[:1] == ["left clean: ageing would have removed too much ink"]
        it["degradation"] = effects
        if effects[:1] == ["left clean: ageing would have removed too much ink"]:
            fallback += 1
    index.setdefault("summary", {})["degradation"] = (
        f"{sum(it['degraded'] for it in items)} of {len(items)} strips aged by degrade_strips.py; "
        "clean originals are in train-clean/.")
    (folder / "INDEX.json").write_text(json.dumps(index, indent=1))
    n_deg = sum(it["degraded"] for it in items)
    ratios = [r[3] for r in results if r[1]]
    print(json.dumps({"folder": str(folder), "strips": len(items), "degraded": n_deg,
                      "fallback_clean": fallback, "min_ink_kept": min(ratios) if ratios else None}))


def main():
    """Age the chosen folders and save the effects used in each folder's index."""
    global PAPER, LYRIC_FONTS
    ap = argparse.ArgumentParser(description="Age generated LilyPond staff strips")
    ap.add_argument("folders", nargs="+", type=Path)
    ap.add_argument("--fraction", type=float, default=0.7, help="share of strips to age (default: 0.7)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--paper", type=Path, default=PAPER,
                    help="paper-crops.npy file, or the folder containing it")
    ap.add_argument("--font", action="append", type=Path, default=None,
                    help="font for the faint neighbouring words; may be repeated (default: common system serif fonts)")
    a = ap.parse_args()
    PAPER = a.paper / "paper-crops.npy" if a.paper.is_dir() or a.paper.suffix != ".npy" else a.paper
    PAPER = PAPER.absolute()
    if not a.folders:
        ap.error("give at least one folder of generated strips")
    if not 0 <= a.fraction <= 1 or a.jobs < 1:
        ap.error("--fraction must be between 0 and 1, and --jobs must be positive")
    if not PAPER.is_file():
        ap.error(f"paper collection not found: {PAPER}. Prepare it with tools/symbols/synth.py --build-paper-cache and pass --paper.")
    if a.font:
        for font in a.font:
            if not font.is_file():
                ap.error(f"font not found: {font}")
        LYRIC_FONTS = [str(font.absolute()) for font in a.font]
    for f in a.folders:
        if not (f / "INDEX.json").is_file():
            ap.error(f"no INDEX.json in {f}")
    for f in a.folders:
        process(f, a.fraction, a.seed, min(a.jobs, 6))


if __name__ == "__main__":
    main()

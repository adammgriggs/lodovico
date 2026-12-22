"""Is one scan derived from another? Compare a few pages of two copies of the same print.

Usage:
  python tools/cross_copy.py PDF MANIFEST --pairs 27:32,31:36 [--width 1600] [--out report.json]

Each pair is PDF page : IIIF canvas. The canvas is fetched once at the given width (through
Lodovico's own fetcher, so it is cached and polite); the PDF page is rendered at 600 dpi.
For each pair the tool:

1. finds ORB features on both (the IIIF image binarised with Otsu) and fits one homography;
2. measures what is left after that single homography, tile by tile (240 px tiles at 600 dpi,
   searched +-30 px). Two photographs of a page, even of the same copy, differ by the bend of
   the paper and the lens, which leaves several pixels of uneven shift. Only the same
   photograph lines up to about a pixel everywhere;
3. counts small specks (20-400 px of ink) on each side that have ink on the other within 3 px.
   Specks, flecks and broken type differ between copies; the same copy keeps them.

It does not decide anything by itself; it reports the numbers and a plain reading of them.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def fetch_canvas(manifest: str, canvas: int, width: int) -> np.ndarray:
    """One canvas through Lodovico's IIIF downloader (cached: a second run fetches nothing)."""
    from lodovico.iiif import download_pages, load_manifest
    from lodovico.limits import Limits
    from lodovico.net import Fetcher
    with Fetcher() as f:
        info = load_manifest(manifest, f)
        dp = download_pages(info, [canvas - 1], f, Limits(), max_width=width)[0]
    if dp.path is None:
        raise SystemExit(f"canvas {canvas}: {dp.error}")
    return cv2.imread(str(dp.path), cv2.IMREAD_GRAYSCALE)


def render_pdf_page(pdf: Path, page: int) -> np.ndarray:
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-r", "600", "-gray", "-png",
                        str(pdf), f"{d}/p"], check=True)
        return cv2.imread(str(next(Path(d).glob("p*.png"))), cv2.IMREAD_GRAYSCALE)


def compare(a: np.ndarray, b: np.ndarray) -> dict:
    """a: the 600 dpi page (reference frame); b: the other scan, any size."""
    _, bb = cv2.threshold(cv2.GaussianBlur(b, (3, 3), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    fa = 1200 / a.shape[1]
    fb = 1200 / b.shape[1]
    orb = cv2.ORB_create(20000)
    ka, da = orb.detectAndCompute(cv2.resize(a, None, fx=fa, fy=fa, interpolation=cv2.INTER_AREA), None)
    kb, db = orb.detectAndCompute(cv2.resize(bb, None, fx=fb, fy=fb, interpolation=cv2.INTER_AREA), None)
    m = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(da, db)
    pa = np.float32([ka[x.queryIdx].pt for x in m]) / fa
    pb = np.float32([kb[x.trainIdx].pt for x in m]) / fb
    H, inl = cv2.findHomography(pb, pa, cv2.RANSAC, 8.0)
    w = cv2.warpPerspective(b, H, (a.shape[1], a.shape[0]), flags=cv2.INTER_CUBIC, borderValue=255)
    _, wb = cv2.threshold(cv2.GaussianBlur(w, (5, 5), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ia, iw = a < 128, wb < 128
    sa = cv2.GaussianBlur(ia.astype(np.float32), (0, 0), 2)
    sw = cv2.GaussianBlur(iw.astype(np.float32), (0, 0), 2)
    T, R, rows = 240, 30, []
    for y in range(300, a.shape[0] - 300 - T, T):
        for x in range(300, a.shape[1] - 300 - T, T):
            t = sa[y:y + T, x:x + T]
            if t.mean() < 0.08:
                continue
            r = cv2.matchTemplate(sw[y - R:y + T + R, x - R:x + T + R], t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mx >= 0.6:
                rows.append((loc[0] - R, loc[1] - R, mx))
    d = np.array(rows, float)
    ys, xs = np.where(ia)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    ca, cw = ia[y0:y1, x0:x1], iw[y0:y1, x0:x1]
    k = np.ones((7, 7), np.uint8)
    da_, dw_ = cv2.dilate(ca.astype(np.uint8), k) > 0, cv2.dilate(cw.astype(np.uint8), k) > 0

    def specks(src, other):
        n, lab, st, _ = cv2.connectedComponentsWithStats(src.astype(np.uint8))
        small = [i for i in range(1, n) if 20 <= st[i, 4] <= 400]
        hit = 0
        for i in small:
            x, y, ww, hh = st[i, :4]
            sl = lab[y:y + hh, x:x + ww] == i
            hit += other[y:y + hh, x:x + ww][sl].mean() > 0.5
        return len(small), int(hit)
    n_a, hit_a = specks(ca, dw_)
    n_b, hit_b = specks(cw, da_)
    scale = float(np.sqrt(abs(np.linalg.det(H[:2, :2]))))
    return {"matches": len(m), "inliers": int(inl.sum()), "scale_to_600dpi": round(scale, 4),
            "other_dpi_estimate": round(600 / scale),
            "tiles": len(d), "tile_ncc_mean": round(float(d[:, 2].mean()), 4),
            "residual_shift_px": {"dx_sd": round(float(d[:, 0].std()), 2), "dy_sd": round(float(d[:, 1].std()), 2),
                                  "max_abs": float(np.abs(d[:, :2]).max())},
            "residual_shift_other_px": {"sd": round(float(np.hypot(d[:, 0].std(), d[:, 1].std()) / scale), 2),
                                        "max_abs": round(float(np.abs(d[:, :2]).max() / scale), 2)},
            "ink_iou": round(float((ca & cw).sum() / (ca | cw).sum()), 4),
            "pdf_ink_found_in_other": round(float((ca & dw_).sum() / ca.sum()), 4),
            "other_ink_found_in_pdf": round(float((cw & da_).sum() / cw.sum()), 4),
            "pdf_specks": n_a, "pdf_specks_in_other": hit_a, "other_specks": n_b, "other_specks_in_pdf": hit_b}


def reading(r: dict) -> str:
    # shifts are judged in the pixels of the coarser (IIIF) image: the 600 dpi side is upsampled
    same_photo = r["residual_shift_other_px"]["max_abs"] <= 1.5 and r["tile_ncc_mean"] >= 0.95
    specks_kept = r["pdf_specks"] and r["pdf_specks_in_other"] / r["pdf_specks"] >= 0.95
    if same_photo and specks_kept:
        return "same photograph (one homography fits to a pixel; the specks match)"
    if specks_kept:
        return "a different photograph, probably of the same copy (the specks match)"
    return "a different photograph; whether of the same copy, this cannot tell"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("manifest")
    ap.add_argument("--pairs", required=True, help="PDF page:canvas, comma separated, e.g. 27:32,31:36")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    out = []
    for pair in a.pairs.split(","):
        p, c = (int(v) for v in pair.split(":"))
        r = compare(render_pdf_page(a.pdf, p), fetch_canvas(a.manifest, c, a.width))
        r = {"pdf_page": p, "canvas": c, "width": a.width, **r}
        r["reading"] = reading(r)
        out.append(r)
        print(json.dumps(r, ensure_ascii=False))
    if a.out:
        a.out.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

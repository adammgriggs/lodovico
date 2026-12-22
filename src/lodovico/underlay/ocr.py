"""Read printed lyric underlay with Tesseract, or say plainly that it is missing.

Tesseract is an optional helper. Headless installs and the test machines often
do not have it. This module never crashes in that case: it returns an empty
reading and a sentence a person can act on.

When Tesseract is present, the page is not read as a whole. Each staff has a
strip of paper just below the bottom line, where the syllables sit. That strip
is cut out, enlarged a little so the letters are easier to see, and handed to
Tesseract as a single line of text. The word boxes that come back become
syllable records, keeping any hyphen the printer actually set.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

# A missing engine is a normal install, not a bug. Tests rely on this flag.
MISSING_HINT = (
    "Tesseract OCR is not installed, so the printed underlay could not be read. "
    "Install Tesseract (and, if you wish, the Latin language data), then try again. "
    "The rest of Lodovico still works."
)


def ocr_available() -> bool:
    """True when the ``tesseract`` program is on this computer."""
    return shutil.which("tesseract") is not None


def _prepare_strip(gray: np.ndarray) -> np.ndarray:
    """Make a lyric strip easier for Tesseract: dark ink on a pale ground, larger."""
    if gray.ndim == 3:
        gray = gray.mean(axis=2)
    img = np.asarray(gray, dtype=np.uint8)
    if img.size == 0:
        return img
    # Stretch contrast so faint print still stands out from the paper.
    lo, hi = int(img.min()), int(img.max())
    if hi > lo:
        img = ((img.astype(np.float32) - lo) * (255.0 / (hi - lo))).astype(np.uint8)
    # Enlarge small strips. Tesseract likes letters around 30 pixels tall.
    h, w = img.shape[:2]
    scale = 2 if h < 48 else 1
    if scale > 1:
        img = np.repeat(np.repeat(img, scale, axis=0), scale, axis=1)
    return img


def _run_tesseract(image: np.ndarray, *, lang: str = "eng") -> list[dict]:
    """Ask the Tesseract program for word boxes. Empty list on any failure."""
    if image.size == 0 or not ocr_available():
        return []
    try:
        from PIL import Image
    except ImportError:
        return []
    tess_lang = lang if lang else "eng"
    with tempfile.TemporaryDirectory(prefix="lodovico-ocr-") as tmp:
        src = Path(tmp) / "strip.png"
        out = Path(tmp) / "out"
        Image.fromarray(image).save(src)
        cmd = ["tesseract", str(src), str(out), "-l", tess_lang, "--psm", "7", "tsv"]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired):
            # Latin traineddata may be missing; English still reads most letters.
            if tess_lang != "eng":
                return _run_tesseract(image, lang="eng")
            return []
        tsv = Path(str(out) + ".tsv")
        if proc.returncode != 0 or not tsv.is_file():
            if tess_lang != "eng":
                return _run_tesseract(image, lang="eng")
            return []
        # ``image`` is already the prepared (possibly enlarged) strip, so TSV
        # boxes are already in that image's pixels. The caller maps them back
        # onto the page using the strip origin, not this scale.
        return _parse_tsv(tsv.read_text(encoding="utf-8", errors="replace"), scale=1)


def _parse_tsv(text: str, *, scale: int) -> list[dict]:
    """Turn Tesseract's TSV into word boxes in the strip's own pixels."""
    rows = text.splitlines()
    if not rows:
        return []
    header = rows[0].split("\t")
    idx = {name: i for i, name in enumerate(header)}
    need = ("text", "left", "top", "width", "height", "conf")
    if any(k not in idx for k in need):
        return []
    words = []
    for line in rows[1:]:
        cols = line.split("\t")
        if len(cols) < len(header):
            continue
        token = (cols[idx["text"]] or "").strip()
        if not token:
            continue
        try:
            conf = float(cols[idx["conf"]])
            left = int(float(cols[idx["left"]])) // max(1, scale)
            top = int(float(cols[idx["top"]])) // max(1, scale)
            width = max(1, int(float(cols[idx["width"]])) // max(1, scale))
            height = max(1, int(float(cols[idx["height"]])) // max(1, scale))
        except (TypeError, ValueError):
            continue
        if conf < 0:
            continue
        words.append({
            "text": token,
            "x": left,
            "y": top,
            "w": width,
            "h": height,
            "confidence": max(0.0, min(1.0, conf / 100.0)),
        })
    return words


def read_strip(gray: np.ndarray, *, lang: str = "lat", ocr_fn=None) -> dict:
    """Read one underlay strip.

    ``ocr_fn`` is a test hook: a function that takes the prepared image and
    returns the same word-box list Tesseract would. When it is omitted, the
    real engine is used, or a plain-language fallback if Tesseract is absent.

    Returns ``{"ok", "words", "message", "engine"}``.
    """
    prepared = _prepare_strip(gray)
    # Word boxes come back in the prepared image. Map them onto the original strip.
    scale = 2 if gray is not None and getattr(gray, "ndim", 0) >= 2 and gray.shape[0] < 48 else 1

    def _unscale(words):
        if scale == 1:
            return words
        out = []
        for w in words:
            rec = dict(w)
            for key in ("x", "y", "w", "h"):
                if key in rec:
                    rec[key] = int(rec[key]) // scale
            rec["w"] = max(1, int(rec.get("w") or 1))
            rec["h"] = max(1, int(rec.get("h") or 1))
            out.append(rec)
        return out

    if ocr_fn is not None:
        # The hook sees the original strip and returns boxes in those pixels,
        # so tests do not have to know about the enlargement step.
        try:
            words = list(ocr_fn(gray) or [])
        except Exception:  # noqa: BLE001 - a bad hook must not crash a page
            words = []
        return {"ok": True, "words": words, "message": "", "engine": "hook"}
    if not ocr_available():
        return {"ok": False, "words": [], "message": MISSING_HINT, "engine": ""}
    # Prefer Latin traineddata when it is installed; English is the fallback
    # inside _run_tesseract.
    words = _unscale(_run_tesseract(prepared, lang=lang or "eng"))
    return {"ok": True, "words": words, "message": "", "engine": "tesseract"}


def split_printed_token(token: str) -> list[tuple[str, bool]]:
    """Keep the printer's own breaks inside one OCR token.

    A hyphen at the end of a token means the word continues. Spaces inside a
    token are treated as printed gaps, not as modern word division. The flag
    is True when a hyphen followed that piece.
    """
    raw = str(token or "").strip()
    if not raw:
        return []
    pieces: list[tuple[str, bool]] = []
    buf = ""
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch in "-‐–—":
            if buf:
                pieces.append((buf, True))
                buf = ""
            i += 1
            continue
        if ch.isspace():
            if buf:
                pieces.append((buf, False))
                buf = ""
            i += 1
            continue
        buf += ch
        i += 1
    if buf:
        pieces.append((buf, False))
    return pieces

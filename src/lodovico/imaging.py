"""Decoding images and PDF pages. Runs inside the helper process.

Each page is checked against the pixel limits *before* it is decoded, fully
decoded to prove it is intact, and, when needed, turned into a plain 8-bit
PNG "working image" for display and recognition:

* multi-page TIFF frames, TIFF in general, and PDF pages (screens cannot show these directly)
* 16-bit and 32-bit images, CMYK, palette, alpha and other unusual colour modes
* images whose EXIF data says they should be rotated or mirrored

The original file is never altered. Coordinates of regions refer to the
working image (upright, as the page is meant to be seen).
"""

from __future__ import annotations

import math
import os
import warnings
from pathlib import Path
from typing import Any, Callable

from . import errors as E
from .limits import Limits
from .sniff import JPEG, PDF, PNG, TIFF

Emit = Callable[[str, Any], None]

_PIL_FORMAT = {PNG: "PNG", JPEG: "JPEG", TIFF: "TIFF"}


def _configure_pillow(limits: Limits):
    from PIL import Image, ImageFile
    Image.MAX_IMAGE_PIXELS = limits.max_pixels
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    # Between 1x and 2x the limit Pillow only warns; our own size check then gives the
    # clearer message. Beyond 2x Pillow refuses at once (DecompressionBombError).
    warnings.simplefilter("ignore", Image.DecompressionBombWarning)
    return Image


def _check_size(w: int, h: int, limits: Limits, where: str) -> None:
    if w <= 0 or h <= 0:
        raise E.DamagedFile(f"{where} has an impossible size ({w} x {h} pixels).")
    if w > limits.max_side or h > limits.max_side or w * h > limits.max_pixels:
        raise E.TooLarge(
            f"{where} is too large to open safely ({w:,} x {h:,} pixels). "
            f"The limit is {limits.max_pixels:,} pixels and {limits.max_side:,} pixels per side.",
            "This protects against files built to fill your memory. If it is a genuine scan, "
            "reduce its resolution or raise the limit in the settings.")


def _to_display(im, notes: list[str]):
    """Return (image in L or RGB, changed?)."""
    import numpy as np
    from PIL import Image

    mode = im.mode
    if mode in ("L", "RGB"):
        return im, False
    if mode == "1":
        return im.convert("L"), True
    if mode == "P":
        if "transparency" in im.info:
            im = im.convert("RGBA")
            mode = "RGBA"
        else:
            return im.convert("RGB"), True
    if mode in ("RGBA", "LA", "PA", "RGBa", "La"):
        if mode == "PA":
            im = im.convert("RGBA")
        elif mode in ("RGBa", "La"):
            im = im.convert("RGBA" if mode == "RGBa" else "LA")
        notes.append("transparent areas were placed on a white background")
        base_mode = "L" if im.mode == "LA" else "RGB"
        bg = Image.new(base_mode, im.size, 255 if base_mode == "L" else (255, 255, 255))
        bg.paste(im.convert(base_mode), mask=im.getchannel("A"))
        return bg, True
    if mode in ("CMYK", "YCbCr", "LAB", "HSV"):
        return im.convert("RGB"), True
    if mode.startswith("I;16") or mode in ("I", "F"):
        arr = np.asarray(im)
        if arr.ndim != 2:
            raise E.DamagedFile("The image has an unusual layout of colour channels that Lodovico cannot read.")
        if mode.startswith("I;16") or (arr.dtype.kind in "iu" and arr.size and arr.min() >= 0 and arr.max() <= 65535):
            out = (arr.astype(np.uint32) >> 8).astype(np.uint8) if arr.dtype != np.uint8 else arr
            notes.append("16-bit image reduced to 8-bit for display")
        else:
            a = arr.astype(np.float64)
            finite = np.isfinite(a)
            if not finite.any():
                out = np.zeros(a.shape, np.uint8)
            else:
                lo, hi = float(a[finite].min()), float(a[finite].max())
                scale = 255.0 / (hi - lo) if hi > lo else 0.0
                a = np.where(finite, a, lo)
                out = ((a - lo) * scale).clip(0, 255).astype(np.uint8)
            notes.append("high-bit-depth image scaled to 8-bit for display")
        return Image.fromarray(out, "L"), True
    # Anything else Pillow can decode: try RGB.
    try:
        return im.convert("RGB"), True
    except Exception as e:  # noqa: BLE001
        raise E.UnsupportedFile(f"The image uses a colour mode ('{mode}') Lodovico cannot convert.",
                                detail=repr(e)) from None


def _exif_orientation(im) -> int:
    try:
        o = im.getexif().get(0x0112, 1)
        o = int(o)
        return o if 1 <= o <= 8 else 1
    except Exception:  # noqa: BLE001 - broken EXIF is common; ignore it
        return 1


def _apply_orientation(im, orientation: int):
    from PIL import Image
    T = Image.Transpose
    ops = {2: [T.FLIP_LEFT_RIGHT], 3: [T.ROTATE_180], 4: [T.FLIP_TOP_BOTTOM],
           5: [T.TRANSPOSE], 6: [T.ROTATE_270], 7: [T.TRANSVERSE], 8: [T.ROTATE_90]}
    for op in ops.get(orientation, []):
        im = im.transpose(op)
    return im


def _dpi(im) -> float | None:
    try:
        d = im.info.get("dpi")
        if d:
            v = float(d[0])
            if math.isfinite(v) and 1 <= v <= 100_000:
                return round(v, 2)
    except Exception:  # noqa: BLE001
        pass
    return None


def _translate_decode_error(e: BaseException, where: str) -> E.LodovicoError:
    from PIL import Image
    if isinstance(e, E.LodovicoError):
        return e
    if isinstance(e, (Image.DecompressionBombError, Image.DecompressionBombWarning)):
        return E.TooLarge(f"{where} claims to be far larger than a real scan, so Lodovico did not open it.",
                          "This protects against files built to fill your memory.", detail=repr(e))
    if isinstance(e, MemoryError):
        return E.LimitExceeded(f"{where} needs more memory to open than Lodovico allows.", detail=repr(e))
    text = str(e).lower()
    if "truncated" in text or "premature end" in text or isinstance(e, EOFError):
        return E.DamagedFile(f"{where} is incomplete: the file seems to be cut short.",
                             "It may not have finished downloading or copying. Try getting it again.",
                             detail=repr(e))
    return E.DamagedFile(f"{where} is damaged and could not be read.",
                         "Try opening it in another program, or get a fresh copy.", detail=repr(e))


def _test_hooks(i: int) -> None:
    """Stress-test hooks (no effect unless LODOVICO_FAULT_INJECT is set)."""
    hook = os.environ.get("LODOVICO_FAULT_INJECT")
    if not hook:
        return
    if hook == f"crash_page:{i}":
        os._exit(77)
    if hook == f"hang_page:{i}":
        import time
        time.sleep(3600)


def _wanted(explicit: list[int] | None, selection: str | None, n: int, lim: Limits, name: str) -> list[int]:
    from .pagesel import parse_pages
    if explicit is not None:
        wanted = sorted(set(int(i) for i in explicit))
        for i in wanted:
            if not 0 <= i < n:
                raise E.BadPageSelection(f"'{name}' has {n} page(s); page {i + 1} does not exist.")
    else:
        wanted = parse_pages(selection, n)
    if len(wanted) > lim.max_import_pages:
        raise E.BadPageSelection(
            f"That is {len(wanted):,} pages at once; the limit for one import is {lim.max_import_pages:,}.",
            "Import the file in several parts, for example 1-1000 and then 1001-2000.")
    return wanted


def _save_png(im, path: Path) -> None:
    im.save(path, format="PNG", compress_level=3)


def turn_image(*, emit: Emit, src: str, out: str, degrees: int, limits: dict) -> dict:
    """Write the page image turned clockwise by 90, 180 or 270 degrees as a PNG."""
    lim = Limits.from_dict(limits)
    Image = _configure_pillow(lim)
    if degrees not in (90, 180, 270):
        raise E.UsageError("A page can be turned by 90, 180 or 270 degrees.")
    try:
        im = Image.open(src)
        w, h = im.size
        _check_size(w, h, lim, "The page image")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im.load()
    except E.LodovicoError:
        raise
    except Exception as e:  # noqa: BLE001
        raise _translate_decode_error(e, "The page image") from None
    emit("progress", 1)
    op = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}[degrees]
    turned = im.transpose(op)
    _save_png(turned, Path(out))
    emit("progress", 2)
    return {"width": turned.size[0], "height": turned.size[1]}


def decode_image_file(*, emit: Emit, path: str, fmt: str, out_dir: str, limits: dict,
                      frames: list[int] | None = None, selection: str | None = None,
                      name: str = "the image") -> dict:
    """Check and decode a PNG, JPEG or TIFF file (all frames, or the listed ones)."""
    lim = Limits.from_dict(limits)
    Image = _configure_pillow(lim)
    out = Path(out_dir)
    pil_fmt = _PIL_FORMAT[fmt]
    try:
        im = Image.open(path, formats=[pil_fmt])
    except Exception as e:  # noqa: BLE001
        raise _translate_decode_error(e, f"'{name}'") from None
    with im:
        try:
            n = int(getattr(im, "n_frames", 1) or 1)
        except Exception as e:  # noqa: BLE001
            raise _translate_decode_error(e, f"'{name}'") from None
        if fmt == PNG and getattr(im, "is_animated", False):
            n = 1  # only the first frame of an animated PNG is a page
        if n > lim.max_pages:
            raise E.TooLarge(f"'{name}' contains {n:,} pages; the limit is {lim.max_pages:,}.",
                             "Split the file into smaller parts.")
        emit("total", n)
        # A page selection only applies to multi-page files.
        wanted = [0] if (n == 1 and frames is None) else _wanted(frames, selection, n, lim, name)
        emit("wanted", wanted)
        results = []
        for i in wanted:
            emit("start", i)
            _test_hooks(i)
            where = f"Page {i + 1} of '{name}'" if n > 1 else f"'{name}'"
            try:
                if n > 1 or i:
                    im.seek(i)
                w, h = im.size
                _check_size(w, h, lim, where)
                orig_mode = im.mode
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    im.load()
                orientation = _exif_orientation(im) if i == 0 or fmt == TIFF else 1
                notes: list[str] = []
                frame = im
                disp, changed = _to_display(frame, notes)
                if orientation != 1:
                    disp = _apply_orientation(disp, orientation)
                    notes.append(f"turned upright using the camera's orientation tag ({orientation})")
                    changed = True
                need_derived = changed or n > 1 or fmt == TIFF
                derived = None
                if need_derived:
                    derived = f"frame-{i:05d}.png"
                    if disp is frame:
                        disp = frame.copy()
                    _save_png(disp, out / derived)
                pw, ph = disp.size
                rec = {"index": i, "status": "ok", "width": pw, "height": ph,
                       "original_mode": orig_mode, "orientation": orientation,
                       "dpi": _dpi(frame), "derived": derived, "notes": notes}
            except E.BadPageSelection:
                raise
            except BaseException as e:  # noqa: BLE001
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
                err = _translate_decode_error(e, where)
                rec = {"index": i, "status": "failed", "message": err.message, "hint": err.hint,
                       "error": type(err).__name__, "detail": repr(e)[:500]}
                if n == 1:
                    raise err from None
            emit("page", rec)
            results.append(rec)
    return {"total": n, "pages": results}


def _open_pdf(path: str, name: str):
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(path)
    except pdfium.PdfiumError as e:
        text = str(e).lower()
        if "password" in text or "security" in text:
            raise E.EncryptedPDF(f"The PDF '{name}' is protected by a password, so Lodovico cannot open it.",
                                 "Open it in a PDF reader with the password and save an unprotected copy.",
                                 detail=repr(e)) from None
        if "format" in text or "data" in text or "file" in text:
            raise E.DamagedFile(f"The PDF '{name}' is damaged and could not be opened.",
                                "Try re-downloading the file.", detail=repr(e)) from None
        raise E.DamagedFile(f"The PDF '{name}' could not be opened.", detail=repr(e)) from None
    except Exception as e:  # noqa: BLE001
        raise E.DamagedFile(f"The PDF '{name}' could not be opened.", detail=repr(e)) from None


def inspect_pdf(*, emit: Emit, path: str, limits: dict, name: str = "the PDF") -> dict:
    lim = Limits.from_dict(limits)
    pdf = _open_pdf(path, name)
    try:
        n = len(pdf)
        if n <= 0:
            raise E.DamagedFile(f"The PDF '{name}' has no pages.")
        if n > lim.max_pages:
            raise E.TooLarge(f"The PDF '{name}' has {n:,} pages; the limit is {lim.max_pages:,}.",
                             "Split it into smaller files.")
        sizes = []
        for i in range(min(n, 50_000)):
            try:
                w, h = pdf.get_page_size(i)
                sizes.append([round(float(w), 2), round(float(h), 2)])
            except Exception:  # noqa: BLE001
                sizes.append(None)
        return {"total": n, "page_sizes_pt": sizes}
    finally:
        try:
            pdf.close()
        except Exception:  # noqa: BLE001
            pass


def render_pdf(*, emit: Emit, path: str, out_dir: str, limits: dict, pages: list[int] | None = None,
               selection: str | None = None, dpi: int = 300, name: str = "the PDF") -> dict:
    """Render the chosen PDF pages (0-based) to 8-bit PNG working images."""
    lim = Limits.from_dict(limits)
    _configure_pillow(lim)
    out = Path(out_dir)
    pdf = _open_pdf(path, name)
    try:
        n = len(pdf)
        if n <= 0:
            raise E.DamagedFile(f"The PDF '{name}' has no pages.")
        if n > lim.max_pages:
            raise E.TooLarge(f"The PDF '{name}' has {n:,} pages; the limit is {lim.max_pages:,}.",
                             "Split it into smaller files.")
        emit("total", n)
        if not (isinstance(dpi, int) and 10 <= dpi <= lim.pdf_dpi_max):
            raise E.UsageError(f"The resolution must be between 10 and {lim.pdf_dpi_max} dpi.")
        wanted = _wanted(pages, selection, n, lim, name)
        emit("wanted", wanted)
        results = []
        for i in wanted:
            emit("start", i)
            _test_hooks(i)
            where = f"Page {i + 1} of '{name}'"
            page = bitmap = None
            try:
                page = pdf[i]
                wpt, hpt = page.get_size()
                if not (math.isfinite(wpt) and math.isfinite(hpt)) or wpt <= 0 or hpt <= 0:
                    raise E.DamagedFile(f"{where} has an impossible page size.")
                scale = dpi / 72.0
                notes: list[str] = []
                wpx, hpx = wpt * scale, hpt * scale
                shrink = min(1.0, lim.max_side / max(wpx, hpx), math.sqrt(lim.max_pixels / (wpx * hpx)))
                if shrink < 1.0:
                    scale *= shrink * 0.999
                    notes.append(f"page is very large; rendered at {dpi * shrink:.0f} dpi instead of {dpi}")
                if wpt * scale < 1 or hpt * scale < 1:
                    raise E.DamagedFile(f"{where} is too small to show.")
                bitmap = page.render(scale=scale, rotation=0, may_draw_forms=True)
                img = bitmap.to_pil()
                if img.mode not in ("L", "RGB"):
                    img = img.convert("RGB")
                derived = f"page-{i:05d}.png"
                _save_png(img, out / derived)
                rec = {"index": i, "status": "ok", "width": img.width, "height": img.height,
                       "original_mode": "pdf", "orientation": 1, "dpi": round(dpi * min(shrink, 1.0), 2),
                       "derived": derived, "notes": notes, "page_size_pt": [round(wpt, 2), round(hpt, 2)]}
            except BaseException as e:  # noqa: BLE001
                if isinstance(e, (KeyboardInterrupt, SystemExit)):
                    raise
                if isinstance(e, E.LodovicoError):
                    err = e
                elif isinstance(e, MemoryError):
                    err = E.LimitExceeded(f"{where} needs more memory than Lodovico allows.")
                else:
                    err = E.DamagedFile(f"{where} is damaged and could not be drawn.",
                                        "The other pages are not affected.")
                rec = {"index": i, "status": "failed", "message": err.message, "hint": err.hint,
                       "error": type(err).__name__, "detail": repr(e)[:500]}
            finally:
                for obj in (bitmap, page):
                    try:
                        if obj is not None:
                            obj.close()
                    except Exception:  # noqa: BLE001
                        pass
            emit("page", rec)
            results.append(rec)
        return {"total": n, "pages": results}
    finally:
        try:
            pdf.close()
        except Exception:  # noqa: BLE001
            pass


def debug_sleep(*, emit: Emit, seconds: float) -> dict:  # pragma: no cover - used by tests
    import time
    emit("start", 0)
    time.sleep(seconds)
    return {"slept": seconds}


def debug_crash(*, emit: Emit, how: str = "segv") -> dict:  # pragma: no cover - used by tests
    emit("start", 0)
    if how == "segv":
        import ctypes
        ctypes.string_at(0)
    elif how == "exit":
        os._exit(3)
    elif how == "memory":
        blocks = []
        while True:
            blocks.append(bytearray(64 * 1024 * 1024))
    elif how == "raise":
        raise RuntimeError("boom")
    return {}

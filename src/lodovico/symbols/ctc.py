"""Read one staff strip with the CRNN+CTC model (``staff-ctc-2``).

The strip is the same straightened staff the box detector sees. The network
returns a sequence of agnostic tokens (shape and staff position). This module
turns that sequence into symbol boxes on the page. Pitch and duration are left
to ``semantic.py`` and the rest of the reader.

The model file is checked against its SHA-256 before it is loaded. A missing
or damaged file is a plain message. The original packaged model is never
written to.

The network gives two answers for every small step across the staff: a shape and
a position. Decoding merges neighbouring repetitions of the same shape and drops
the blank steps between signs. For each remaining sign that has a staff position,
it looks at the step where that shape was most certain and takes the position
named there. The result is the same kind of token the rest of Lodovico already
understands.

After the network names each sign, a short check looks at how wide the span
is. A breve is a wide rectangle; a sharp is a narrow lattice. That check
stops the two from being swapped, which happened on the Sinfonie 1610 trial.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from .agnostic import N_POSITIONS, N_SHAPE_CLASSES, POS_LO, SHAPES, takes_position, token_for
from .detector import ModelError, _runtime
from .semantic import symbols_from_spans
from .strips import HEIGHT

MODEL_DIR = Path(__file__).resolve().parent / "models"
BASE_NAME = "staff-ctc-2.onnx"
IN_H = 64
WIDTH_STRIDE = 4
MAX_WIDTH = 4096


def card_path(model: Path) -> Path:
    return model.with_suffix(".json")


def read_card(path: Path) -> dict:
    card = card_path(path)
    try:
        obj = json.loads(card.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ModelError("The staff reader is not installed.",
                         "Reinstall Lodovico, or see docs/STAFF_CTC.md.") from None
    except (OSError, ValueError) as e:
        raise ModelError("The staff reader's description file is damaged.",
                         "Reinstall Lodovico, or see docs/STAFF_CTC.md.", detail=repr(e)[:200]) from None
    if not isinstance(obj, dict) or not isinstance(obj.get("sha256"), str):
        raise ModelError("The staff reader's description file is damaged.",
                         "Reinstall Lodovico, or see docs/STAFF_CTC.md.")
    return obj


def retired_reader(card: dict | None) -> bool:
    """True when a description names the first whole-staff reader, which was removed."""
    if not isinstance(card, dict):
        return False
    for key in ("base", "name", "version"):
        value = card.get(key)
        if isinstance(value, str) and (value == "staff-ctc-1" or value.startswith("staff-ctc-1-")):
            return True
    return False


def is_retired_model(path: Path) -> bool:
    """Recognise a saved copy of the removed first whole-staff reader.

    Most copies say which reader they came from in their description. Older
    untrained copies did not, so the saved weights are also checked for the
    names of the two output layers used by the current reader. This check only
    identifies the file; it never runs the removed reader.
    """
    try:
        card = json.loads(card_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        card = None
    if retired_reader(card):
        return True
    if not isinstance(card, dict):
        return False
    onnx_path = path.with_suffix(".onnx")
    key = None
    try:
        if onnx_path.is_file():
            st = onnx_path.stat()
            key = (str(onnx_path), st.st_mtime_ns, st.st_ctime_ns, st.st_size)
            if key not in _RETIRED_CACHE:
                data = onnx_path.read_bytes()
                # Only an actual older network is retired; damaged files keep
                # their usual warning about damaged readers.
                old = b"shape_head.weight" not in data and b"shape_head_w" not in data \
                    and b"staff-ctc" in data and b"shape_logits" not in data
                if len(_RETIRED_CACHE) > 128:
                    _RETIRED_CACHE.clear()
                _RETIRED_CACHE[key] = old
            return _RETIRED_CACHE[key]
    except OSError:
        return False
    return False


_RETIRED_CACHE: dict = {}
# One loaded reader, kept so the helper does not start the model again for every page.
# A different file (for example an adapted copy) replaces this one.
_LOADED: tuple | None = None


def load(path: Path | None = None, threads: int = 2):
    """Return (session, card). The checksum must match. A bad file is a ModelError."""
    global _LOADED
    path = path or (MODEL_DIR / BASE_NAME)
    if not path.is_file():
        raise ModelError("The staff reader is not installed.",
                         "Reinstall Lodovico, or see docs/STAFF_CTC.md.")
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is not None and _LOADED is not None and _LOADED[:3] == key:
        return _LOADED[3], _LOADED[4]
    card = read_card(path)
    try:
        data = path.read_bytes()
    except OSError as e:
        raise ModelError("The staff reader could not be read.",
                         "Reinstall Lodovico, or see docs/STAFF_CTC.md.", detail=repr(e)[:200]) from None
    if hashlib.sha256(data).hexdigest() != card.get("sha256"):
        raise ModelError("The staff reader file is damaged (its checksum does not match).",
                         "Reinstall Lodovico, or reset the adapted reader. See docs/STAFF_CTC.md.")
    retired = ModelError("This saved reader belongs to an earlier version of Lodovico and is no longer supported.",
                         "Lodovico uses the current whole-staff reader instead. See docs/STAFF_CTC.md.")
    if retired_reader(card):
        raise retired
    try:
        sess = _runtime(data, threads)
    except ModelError:
        raise
    except Exception as e:  # noqa: BLE001 - a broken runtime becomes a plain message
        raise ModelError("The staff reader could not be loaded.",
                         "Reinstall Lodovico, or see docs/STAFF_CTC.md.", detail=repr(e)[:300]) from None
    # Refuse a removed reader before any staff is read, so the caller can turn
    # to the reader that comes with Lodovico.
    if hasattr(sess, "get_outputs"):
        outputs = sess.get_outputs()
    else:
        outputs = getattr(sess, "outputs", None)
    if outputs is not None and len(outputs) != 2:
        raise retired
    if key is not None:
        _LOADED = (*key, sess, card)
    return sess, card


def prepare_strip(image) -> np.ndarray:
    """A staff picture -> ``1 x 1 x 64 x W`` float, ink = 1 and paper = 0.

    ``W`` is rounded up to a multiple of 4. The height is resized to 64. A
    picture that is empty, not an image, or wider than the limit is refused
    with a plain message.
    """
    import cv2
    a = np.asarray(image)
    if a.ndim == 3 and a.shape[2] in (1, 3, 4):
        a = a[:, :, 0]
    if a.ndim != 2:
        raise ModelError("The staff image must be a flat gray picture.")
    h, w = int(a.shape[0]), int(a.shape[1])
    if h < 8 or w < 8:
        raise ModelError("The staff image is too small to read.")
    if h > 2000 or w > MAX_WIDTH:
        raise ModelError("The staff image is too large to read in one go.",
                         "This reader looks at one staff at a time, up to about 4000 pixels wide.")
    if np.issubdtype(a.dtype, np.floating):
        if not np.isfinite(a).all():
            raise ModelError("The staff image contains a number that is not usable.")
        a = np.clip(a, 0, 255)
    a = np.clip(a, 0, 255).astype(np.uint8)
    if h != IN_H:
        try:
            a = cv2.resize(a, (w, IN_H), interpolation=cv2.INTER_AREA)
        except cv2.error as e:
            raise ModelError("The staff image could not be prepared.", detail=str(e)[:200]) from None
    pad = (WIDTH_STRIDE - (w % WIDTH_STRIDE)) % WIDTH_STRIDE
    if pad:
        a = np.pad(a, ((0, 0), (0, pad)), constant_values=255)
    x = (1.0 - a.astype(np.float32) / 255.0)
    return x[None, None]


def _array2(logits) -> np.ndarray:
    """Reduce an exported or training array to one staff: time by answer."""
    arr = np.asarray(logits, dtype=np.float32)
    if arr.ndim == 3:
        if arr.shape[1] == 1:
            arr = arr[:, 0, :]
        elif arr.shape[0] == 1:
            arr = arr[0]
        else:
            raise ModelError("The staff reader returned more than one staff at once.")
    return arr


def decode_two_heads(shape_logits, pos_logits, *, floor: float = 0.0) -> list[dict]:
    """Join separate shape and position answers into ordinary staff tokens.

    First choose the most likely shape at every step. Consecutive equal shapes
    form one sign, and a blank ends that sign. Next, for a sign with a position,
    find the step within its run where the shape probability is highest, and
    use the position predicted at that step. Barlines and similar signs remain
    bare tokens. Weak signs are dropped using the same average certainty as before.
    """
    sh, ps = _array2(shape_logits), _array2(pos_logits)
    if (sh.ndim != 2 or ps.ndim != 2 or sh.shape[1] != N_SHAPE_CLASSES
            or ps.shape != (sh.shape[0], N_POSITIONS)):
        raise ModelError("The staff reader returned something unexpected.")
    if sh.shape[0] > 8192:
        raise ModelError("The staff is too long for the reader.")
    if not np.isfinite(sh).all() or not np.isfinite(ps).all():
        raise ModelError("The staff reader returned a number it cannot use.")
    z = sh - sh.max(axis=1, keepdims=True) if len(sh) else sh
    prob = np.exp(z)
    if len(sh):
        prob /= np.maximum(prob.sum(axis=1, keepdims=True), 1e-12)
    chosen = sh.argmax(axis=1).tolist()
    out = []
    t = 0
    while t < len(chosen):
        c = chosen[t]
        if c == 0:
            t += 1
            continue
        start = t
        while t < len(chosen) and chosen[t] == c:
            t += 1
        run = prob[start:t, c]
        score = float(np.mean(run))
        if score < floor:
            continue
        cls = SHAPES[c - 1]
        best = start + int(np.argmax(run))
        pos = int(np.argmax(ps[best])) + POS_LO if takes_position(cls) else None
        tok = token_for(cls, pos)
        if tok:
            out.append({"token": tok, "t0": int(start), "t1": int(t - 1), "score": score})
    return out


def read_strip(sess, strip: np.ndarray, *, floor: float = 0.15) -> list[dict]:
    """One uint8 strip (the 100-px staff picture) -> symbol dicts on that picture."""
    if not isinstance(strip, np.ndarray) or strip.ndim != 2:
        raise ModelError("The staff image must be a flat gray picture.")
    x = prepare_strip(strip)
    try:
        outputs = sess.run(None, {"strip": x})
    except Exception as e:  # noqa: BLE001 - the runner's own errors become a plain message
        raise ModelError("The staff reader could not read this staff.", detail=str(e)[:300]) from None
    if len(outputs) != 2:
        raise ModelError("The staff reader returned something unexpected.")
    spans = decode_two_heads(outputs[0], outputs[1], floor=floor)
    spans = _separate_breve_and_sharp(spans, strip)
    found = symbols_from_spans(spans, strip.shape[1], stride=WIDTH_STRIDE)
    from .inksnap import snap_boxes
    # Sideways first, then each rest onto the ink under it.
    return snap_boxes(found, strip)


def _separate_breve_and_sharp(spans: list[dict], strip: np.ndarray) -> list[dict]:
    """Keep a breve from being read as a sharp, and the other way round.

    A printed sharp is a narrow lattice. A breve is a wider rectangle sitting
    on a staff step. After the network names a span, this looks at how wide
    that span is on the strip. A wide "sharp" becomes a breve; a narrow
    "breve" becomes a sharp. Staff position is kept.
    """
    from .agnostic import parse_token, token_for
    if not spans or not isinstance(strip, np.ndarray) or strip.ndim != 2:
        return spans
    width = max(1, int(strip.shape[1]))
    out = []
    for sp in spans:
        parsed = parse_token(str(sp.get("token", "")))
        if parsed is None:
            out.append(sp)
            continue
        cls, pos = parsed
        t0, t1 = int(sp.get("t0", 0)), int(sp.get("t1", 0))
        # WIDTH_STRIDE is 4: each time step covers about 4 strip pixels.
        span_w = max(1, (t1 - t0 + 1) * WIDTH_STRIDE)
        new_cls = cls
        if cls == "accid.sharp" and span_w >= 16:
            new_cls = "note.brevis"
        elif cls == "note.brevis" and span_w <= 9:
            new_cls = "accid.sharp"
        if new_cls != cls:
            tok = token_for(new_cls, pos if pos is not None else 4)
            if tok:
                sp = {**sp, "token": tok}
        out.append(sp)
    return out


def recognise_page(gray: np.ndarray, staves, sess, *, floor: float = 0.15, emit=None, deadline=None,
                   skip: set[int] | None = None) -> list[dict]:
    """Every staff (except those in ``skip``) -> symbol dicts with page boxes."""
    import time

    from .. import errors as E
    from .strips import extract
    out: list[dict] = []
    skip = skip or set()
    for si, st in enumerate(staves):
        if emit:
            emit("staff", si)
        if si in skip:
            continue
        if deadline is not None and time.monotonic() > deadline:
            raise E.LimitExceeded("Reading the staves took longer than the time limit, so Lodovico stopped.")
        try:
            s = extract(gray, st)
        except (ValueError, TypeError, IndexError):
            continue
        try:
            found = read_strip(sess, s.image, floor=floor)
        except ModelError:
            raise
        except (ValueError, TypeError):
            continue
        for det in found:
            try:
                bx, by, bw, bh = s.box_to_page(tuple(det["box"]))
            except (ValueError, TypeError):
                continue
            if not all(np.isfinite(v) for v in (bx, by, bw, bh)) or bw < 1 or bh < 1:
                continue
            d = {"cls": det["cls"], "score": det["score"], "box": [float(bx), float(by), float(bw), float(bh)],
                 "staff": si}
            if det.get("pos") is not None:
                d["pos"] = int(det["pos"])
            if det.get("unsure"):
                d["unsure"] = True
            out.append(d)
    return out


def recognise_file(*, emit, src: str, staves: list, limits: dict, model: str | None = None,
                   threshold: float = 0.15, deadline_s: float = 90.0, skip: list | None = None,
                   fallback: str | None = None):
    """Helper-process entry. ``model`` may be an adapted file; ``fallback`` is the base model."""
    import time

    from PIL import Image

    from ..limits import Limits
    lim = Limits.from_dict(limits)
    t0 = time.monotonic()
    Image.MAX_IMAGE_PIXELS = lim.max_pixels
    note = ""
    try:
        with Image.open(src) as im:
            if im.width * im.height > lim.max_pixels:
                raise E_too_large()
            gray = np.asarray(im.convert("L"))
    except ModelError:
        raise
    except Exception as e:  # noqa: BLE001
        from .. import errors as E
        raise E.DamagedFile("The page image could not be read.", detail=repr(e)[:200]) from None
    emit("start", 1)
    path = Path(model) if model else None
    try:
        sess, card = load(path, threads=2)
    except ModelError as e:
        if path is None or not fallback:
            raise
        note = e.message
        sess, card = load(Path(fallback), threads=2)
        note = note or "The adapted staff reader could not be loaded, so Lodovico used the original."
    found = recognise_page(gray, staves, sess, floor=float(threshold), emit=emit,
                           deadline=t0 + float(deadline_s), skip=set(skip or []))
    return {"symbols": found, "model": card.get("version") or card.get("name") or "staff-ctc-2",
            "model_sha256": card.get("sha256"), "note": note}


def E_too_large():
    from .. import errors as E
    return E.TooLarge("The page image is larger than the pixel limit.")

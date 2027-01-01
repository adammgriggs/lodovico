"""Run the symbol detector (ONNX, CPU) on staff strips and turn its output into boxes.

The model file is checked against its SHA-256 before it is loaded. Everything here runs in
Lodovico's helper process (see detect_symbols_file), so a slow or broken model cannot hang
or crash the app.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from .classes import CLASSES
from .strips import HEIGHT

PAD = 6
STRIDE = 4
MODEL_DIR = Path(__file__).resolve().parent / "models"


from .. import errors as E


class ModelError(E.UsageError):
    """The model file is missing or damaged (a plain message, not a crash)."""


def model_card(path: Path | None = None) -> dict:
    path = path or (MODEL_DIR / "symbols-1.onnx")
    card = path.with_suffix(".json")
    try:
        obj = json.loads(card.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ModelError("The symbol model is not installed.", "Reinstall Lodovico, or see docs/SYMBOL_MODEL.md.") from None
    except (OSError, ValueError) as e:
        raise ModelError("The symbol model's description file is damaged.", "Reinstall Lodovico, or see docs/SYMBOL_MODEL.md.",
                         detail=repr(e)[:200]) from None
    if not isinstance(obj, dict) or not isinstance(obj.get("sha256"), str):
        raise ModelError("The symbol model's description file is damaged.", "Reinstall Lodovico, or see docs/SYMBOL_MODEL.md.")
    return obj


def _runtime(data: bytes, threads: int):
    """ONNX Runtime when it is installed; otherwise Lodovico's NumPy runner."""
    from .numpy_onnx import OnnxError
    from .runner import open_session
    try:
        return open_session(data, threads)
    except OnnxError as e:
        raise ModelError("The symbol model could not be loaded.", "Reinstall Lodovico, or see docs/SYMBOL_MODEL.md.",
                         detail=str(e)[:300]) from None


# One loaded detector, kept so the helper does not start the model again for every page.
# A different weights file replaces this one.
_LOADED: tuple | None = None


def load(path: Path | None = None, threads: int = 2):
    global _LOADED
    path = path or (MODEL_DIR / "symbols-1.onnx")
    if not path.is_file():
        raise ModelError("The symbol model is not installed.", "Reinstall Lodovico, or see docs/SYMBOL_MODEL.md.")
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is not None and _LOADED is not None and _LOADED[:3] == key:
        return _LOADED[3], _LOADED[4]
    card = model_card(path)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != card.get("sha256"):
        raise ModelError("The symbol model file is damaged (its checksum does not match).", "Reinstall Lodovico, or see docs/SYMBOL_MODEL.md.")
    try:
        sess = _runtime(data, threads)
    except ModelError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ModelError("The symbol model could not be loaded.", "Reinstall Lodovico, or see docs/SYMBOL_MODEL.md.",
                         detail=repr(e)[:300]) from None
    if key is not None:
        _LOADED = (*key, sess, card)
    return sess, card


def prepare(strip: np.ndarray) -> np.ndarray:
    """uint8 strip (100 x W) -> float input 1 x 1 x 112 x W16 (ink dark, 0..1)."""
    h, w = strip.shape
    w16 = int(np.ceil(w / 16) * 16)
    x = np.full((HEIGHT + 2 * PAD, w16), 1.0, np.float32)
    x[PAD:PAD + h, :w] = strip.astype(np.float32) / 255.0
    return x[None, None]


# Classes whose scores are pooled when the model splits one sign between them (a flat scored
# 0.28 flat + 0.27 natural, neither above the threshold, so the sign was lost: Iubilemus Cantus
# m57). The pooled peak gives the sign; the class is the best one at that cell, marked rescued.
# Only the first classes of a group can be given by pooling: a pooled "natural" was a missed
# breve on the tagged pages (the model already confuses the two), and naturals are rare in
# the late-16th-century prints, so the natural only adds its score.
GROUPS = (("accid.flat", "accid.sharp", "accid.natural"),)
POOL_GIVES = {"accid.flat", "accid.sharp"}


class Rescued(tuple):
    """A detection found only by pooling a class group (see GROUPS)."""


def _peaks(m, threshold):
    """3x3 local maxima of a (C, H, W) map at or above threshold."""
    C, H, W = m.shape
    pad = np.pad(m, ((0, 0), (1, 1), (1, 1)), constant_values=0)
    mx = np.max(np.stack([pad[:, dy:dy + H, dx:dx + W] for dy in range(3) for dx in range(3)]), axis=0)
    return np.argwhere((m >= mx) & (m >= threshold))


def decode(hm, wh, off, *, threshold=0.3, max_det=400, nms_iou=0.5, groups=GROUPS):
    """Heatmap peaks -> list of (class_index, score, x, y, w, h) in strip pixels (unpadded).
    A pooled group peak whose best class is below the threshold is added as a Rescued tuple
    (score = that best class score, so it ranks below every ordinary detection)."""
    C, H, W = hm.shape

    def box(c, s, y, x, kind=tuple):
        cx = (x + float(off[0, y, x])) * STRIDE
        cy = (y + float(off[1, y, x])) * STRIDE - PAD
        bw, bh = float(np.exp(np.clip(wh[0, y, x], -3, 6))), float(np.exp(np.clip(wh[1, y, x], -3, 6)))
        return kind((int(c), s, cx - bw / 2, cy - bh / 2, bw, bh))
    out = [box(c, float(hm[c, y, x]), y, x) for c, y, x in _peaks(hm, threshold)]
    for g in groups or ():
        idx = [CLASSES.index(c) for c in g if c in CLASSES and CLASSES.index(c) < C]
        if len(idx) < 2:
            continue
        sub = hm[idx]
        pooled = sub.sum(axis=0, keepdims=True)
        for _, y, x in _peaks(pooled, threshold):
            best = int(np.argmax(sub[:, y, x]))
            if sub[best, y, x] >= threshold:
                continue                       # already found as itself
            if CLASSES[idx[best]] not in POOL_GIVES:
                continue
            # ranked by its best class score, so a real detection overlapping it wins the NMS
            out.append(box(idx[best], float(sub[best, y, x]), y, x, Rescued))
    out.sort(key=lambda t: -t[1])
    keep = []
    for d in out:     # one symbol, one class: suppress overlapping boxes whatever their class
        if all(_iou(d[2:], k[2:]) < nms_iou for k in keep):
            keep.append(d)
        if len(keep) >= max_det:
            break
    return keep


def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    u = aw * ah + bw * bh - inter
    return inter / u if u > 0 else 0.0


def run_strip(sess, strip: np.ndarray, threshold=0.3):
    x = prepare(strip)
    hm, wh, off = sess.run(None, {"strip": x})
    dets = decode(hm[0], wh[0], off[0], threshold=threshold)
    w = strip.shape[1]
    return [d for d in dets if -2 <= d[2] + d[4] / 2 <= w + 2]


def detect_page(gray: np.ndarray, staves, sess, threshold=0.3, emit=None, deadline=None):
    """All staves of one page -> list of dicts with page boxes."""
    import time

    from .strips import extract
    out = []
    for si, st in enumerate(staves):
        if emit:
            emit("staff", si)
        if deadline is not None and time.monotonic() > deadline:
            raise E.LimitExceeded("Finding the symbols took longer than the time limit, so Lodovico stopped.")
        try:
            s = extract(gray, st)
        except ValueError:
            continue
        for det in run_strip(sess, s.image, threshold):
            c, score, x, y, w, h = det
            bx, by, bw, bh = s.box_to_page((x, y, w, h))
            d = {"cls": CLASSES[c], "score": round(score, 3), "box": [bx, by, bw, bh], "staff": si}
            if isinstance(det, Rescued):
                d["rescued"] = "pooled " + "/".join(c2.split(".")[-1] for c2 in GROUPS[0])
                d["unsure"] = True
            if d["cls"].startswith("rest."):
                check_rest(gray, st, d)
            elif d["cls"] in NOTE_CHECKED:
                check_note(gray, st, d)
            elif d["cls"] in ("note.semibrevis", "note.semibrevis.colored"):
                check_small_head(gray, st, d)
            out.append(d)
    from .dots import check_dots, find_dots
    from .reststrokes import recover_rests
    out = drop_margin_symbols(suppress_overlaps(out), staves)
    out = recover_rests(drop_off_staff_notes(drop_duplicate_notes(out, gray, staves), gray, staves), gray, staves)
    from .heads import find_square_heads
    out = find_square_heads(out, gray, staves)
    out = find_dots(check_dots(out, gray, staves), gray, staves)
    # heads and dots can land on a sign the model already has, and two note
    # classes on one head are not always caught above. One sign, one box,
    # then the faint ink from the other side of the leaf.
    return drop_show_through(collapse_same_sign(out), gray, staves)


def _has_ledger(gray, ly: float, hx0: float, hx1: float, space: float) -> bool:
    """A ledger line at height ly through a head from hx0 to hx1: a row of ink running past
    the head on both sides (the head's own top or bottom row does not)."""
    from .notes import _otsu
    H, W = gray.shape[:2]
    a, b = int(max(0, ly - 0.2 * space)), int(min(H, ly + 0.2 * space + 1))
    c0, c1 = int(max(0, hx0 - space)), int(min(W, hx1 + space))
    if b <= a or c1 - c0 < 2:
        return False
    win = gray[int(max(0, ly - space)):int(min(H, ly + space)), c0:c1]
    t = _otsu(win) if win.size else 128
    L, R = hx0 - 0.15 * space - c0, hx1 + 0.15 * space - c0
    for r in range(a, b):
        row = gray[r, c0:c1] <= t
        start = None
        for k, v in enumerate(list(row) + [False]):
            if v and start is None:
                start = k
            elif not v and start is not None:
                if start <= L and k - 1 >= R:
                    return True
                start = None
    return False


def _family(cls: str) -> str:
    if cls.startswith("mensur.") or cls.startswith("proport."):
        return "time"
    if cls.startswith("accid."):
        return "accid"
    if cls.startswith("clef."):
        return "clef"
    return ""


def suppress_overlaps(dets: list[dict], *, iou_cut: float = 0.45, contain: float = 0.65) -> list[dict]:
    """Drop a lower-scoring box that sits on the same sign.

    Notes keep their own check. For everything else, two boxes of the same class,
    or of the same family (two mensuration signs, two accidentals, two clefs), are
    one sign when they overlap heavily or one is mostly inside the other.
    """
    order = sorted(range(len(dets)), key=lambda i: -float(dets[i].get("score") or 0))
    drop: set[int] = set()
    for n, i in enumerate(order):
        if i in drop or str(dets[i].get("cls", "")).startswith("note."):
            continue
        fi = _family(str(dets[i].get("cls", "")))
        bi = dets[i].get("box")
        if not fi or not bi:
            continue
        ai = max(1e-6, float(bi[2]) * float(bi[3]))
        for j in order[n + 1:]:
            if j in drop or dets[j].get("staff") != dets[i].get("staff"):
                continue
            cj = str(dets[j].get("cls", ""))
            if cj.startswith("note."):
                continue
            if cj != dets[i].get("cls") and _family(cj) != fi:
                continue
            bj = dets[j].get("box")
            if not bj:
                continue
            inter = _inter(bi, bj)
            aj = max(1e-6, float(bj[2]) * float(bj[3]))
            union = ai + aj - inter
            inside = inter / min(ai, aj)
            if (union > 0 and inter / union >= iou_cut) or inside >= contain:
                drop.add(j)
                dets[i].setdefault("duplicates", []).append(cj)
    if not drop:
        return dets
    return [d for i, d in enumerate(dets) if i not in drop]


def drop_margin_symbols(dets: list[dict], staves) -> list[dict]:
    """A sign whose centre is in the page margin, or far off the staff, is not music.

    Notes are left for the ledger-line check. A clef or a custos may sit a little
    past the staff ends; a symbol further out (the gutter, a page number) is dropped.
    """
    if not staves:
        return dets
    from .strips import _line, staff_geometry
    keep = []
    for d in dets:
        cls = str(d.get("cls", ""))
        si = d.get("staff")
        box = d.get("box")
        if cls.startswith("note.") or not isinstance(si, int) or not box or not 0 <= si < len(staves):
            keep.append(d)
            continue
        try:
            st = staves[si]
            x0, x1, sp, _mx, _my = staff_geometry(st)
            x, y, w, h = (float(v) for v in box)
            cx, cy = x + w / 2, y + h / 2
            top = float(np.interp(cx, *_line(st, 0)))
            bot = float(np.interp(cx, *_line(st, 4)))
        except Exception:  # noqa: BLE001 - a check only
            keep.append(d)
            continue
        past = 2.2 * sp if cls.startswith(("clef.", "custos")) else 1.4 * sp
        if cx < x0 - past or cx > float(x1) + past:
            continue
        if cy < top - 3.2 * sp or cy > bot + 3.2 * sp:
            continue
        keep.append(d)
    return keep


def drop_off_staff_notes(dets: list[dict], gray=None, staves=None) -> list[dict]:
    """A 'note' whose box lies wholly more than 0.9 of a space below the bottom line (or
    above the top line) needs a ledger line; without one it is not a note (Iubilemus Octavus
    m157: a capital C of the text under the last staff read as a semibreve g2). It is left
    out; the note kept nearest before it lists it in 'off_staff'."""
    if gray is None or staves is None:
        return dets
    from .strips import _line, staff_geometry
    drop = set()
    for i, d in enumerate(dets):
        si = d.get("staff")
        if not str(d.get("cls", "")).startswith("note.") or not isinstance(si, int) or not 0 <= si < len(staves):
            continue
        try:
            st = staves[si]
            sp = staff_geometry(st)[2]
            x, y, w, h = (float(v) for v in d["box"])
            top = float(np.interp(x + w / 2, *_line(st, 0)))
            bot = float(np.interp(x + w / 2, *_line(st, 4)))
        except Exception:  # noqa: BLE001 - a check only
            continue
        if y > bot + 0.9 * sp:
            ledger = bot + sp
        elif y + h < top - 0.9 * sp:
            ledger = top - sp
        else:
            continue
        if not _has_ledger(gray, ledger, x, x + w, sp):
            drop.add(i)
    if not drop:
        return dets
    for i in drop:
        d = dets[i]
        near = [j for j, e in enumerate(dets) if j not in drop and e.get("staff") == d.get("staff")
                and str(e.get("cls", "")).startswith("note.") and e["box"][0] <= d["box"][0]]
        if near:
            k = max(near, key=lambda j: dets[j]["box"][0])
            dets[k].setdefault("off_staff", []).append({"cls": d["cls"], "box": [round(float(v), 1) for v in d["box"]]})
    return [d for i, d in enumerate(dets) if i not in drop]


def _inter(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    w = min(ax + aw, bx + bw) - max(ax, bx)
    h = min(ay + ah, by + bh) - max(ay, by)
    return max(0.0, w) * max(0.0, h)


def _stem_on_head(gray, head, outer, space) -> bool | None:
    """Is there a stem on this head: a vertical stroke, at least 1.5 spaces long, leaving the
    head box above or below near its middle, inside the outer box? None when unmeasurable."""
    try:
        hx, hy, hw, hh = (float(v) for v in head)
        ox, oy, ow, oh = (float(v) for v in outer)
        H, W = gray.shape[:2]
        c0, c1 = int(max(0, hx + 0.25 * hw)), int(min(W, hx + 0.75 * hw + 1))
        if c1 <= c0:
            return None
        win = gray[int(max(0, oy - space)):int(min(H, oy + oh + space)), int(max(0, ox - space)):int(min(W, ox + ow + space))]
        from .notes import _otsu
        t = _otsu(win) if win.size else 128
        best = 0
        for a, b in ((int(max(0, oy)), int(max(0, hy))), (int(min(H, hy + hh)), int(min(H, oy + oh)))):
            if b - a < 2:
                continue
            col = (gray[a:b, c0:c1] <= t).any(axis=1)
            # the run of ink rows touching the head
            run = 0
            seq = col if a >= hy else col[::-1]
            for v in seq:
                if not v:
                    break
                run += 1
            best = max(best, run)
        return best >= 1.5 * space
    except Exception:  # noqa: BLE001 - a tie-breaker only
        return None


def drop_duplicate_notes(dets: list[dict], gray=None, staves=None) -> list[dict]:
    """The model sometimes reports one note twice: a semibreve on the head of a minim (the
    stem missed in one detection), or two stemmed boxes on one note. A semibreve box lying
    mostly (60 %) inside a stemmed note's box is the same note: the less confident of
    the two is dropped; of two stemmed boxes overlapping by
    more than half (IoU), the lower-scoring one is dropped. Each kept note lists what it took
    over in 'duplicates' (Iubilemus partbooks: 74 semibreves and 27 minims found only by us)."""
    stemmed = [i for i, d in enumerate(dets) if d["cls"] in NOTE_CHECKED]
    drop = set()
    for i, d in enumerate(dets):
        if d["cls"] != "note.semibrevis":
            continue
        a = max(1e-6, float(d["box"][2]) * float(d["box"][3]))
        for j in stemmed:
            e = dets[j]
            if j in drop or e.get("staff") != d.get("staff") or _inter(d["box"], e["box"]) < 0.6 * a:
                continue
            # one note read twice: a stem on the head decides; else the more confident reading
            stem = None
            if gray is not None and staves is not None and isinstance(d.get("staff"), int) \
                    and 0 <= d["staff"] < len(staves):
                from .strips import staff_geometry
                stem = _stem_on_head(gray, d["box"], e["box"], staff_geometry(staves[d["staff"]])[2])
            if stem is True:
                lo, hi = i, j
            elif stem is False:
                lo, hi = j, i
            else:
                lo, hi = (i, j) if d.get("score", 0) <= e.get("score", 0) else (j, i)
            drop.add(lo)
            dets[hi].setdefault("duplicates", []).append(dets[lo]["cls"])
            break
    for x in range(len(stemmed)):
        for y in range(x + 1, len(stemmed)):
            i, j = stemmed[x], stemmed[y]
            if i in drop or j in drop or dets[i].get("staff") != dets[j].get("staff"):
                continue
            a, b = dets[i]["box"], dets[j]["box"]
            inter = _inter(a, b)
            union = float(a[2]) * float(a[3]) + float(b[2]) * float(b[3]) - inter
            if union > 0 and inter / union > 0.5:
                lo, hi = (i, j) if dets[i].get("score", 0) < dets[j].get("score", 0) else (j, i)
                drop.add(lo)
                dets[hi].setdefault("duplicates", []).append(dets[lo]["cls"])
    return [d for k, d in enumerate(dets) if k not in drop]


NOTE_CHECKED = ("note.minima", "note.minima.colored", "note.semiminima", "note.fusa")


def _staff_check_setup(staff, d):
    """Staff-line heights and spacing at the centre of a found box."""
    from .strips import _line, staff_geometry
    x, y, w, h = d["box"]
    cx = x + w / 2
    lys = [float(np.interp(cx, *_line(staff, i))) for i in range(5)]
    return lys, staff_geometry(staff)[2]


def _apply_shape_check(d: dict, field: str, new_cls: str, why: str, sure: bool, agrees: bool) -> dict:
    """Keep the model's class unless the shape is clear, and write the reason."""
    d["cls_model"] = d["cls"]
    if sure and new_cls != d["cls"]:
        d["cls"] = new_cls
        d[field] = f"changed from {d['cls_model']}: {why}"
    else:
        d[field] = ("agrees: " if agrees else "kept the model's class: ") + why
    return d


def check_note(gray: np.ndarray, staff, d: dict) -> dict:
    """Check a minim / semiminim / fusa found by the model against its head (hollow or filled)
    and stem end (flag or not) on the page (lodovico.symbols.notes). A clear shape overrides the
    model's class; the model's class is kept in 'cls_model' and the reason in 'note_check'."""
    from . import notes
    try:
        lys, space = _staff_check_setup(staff, d)
        r = notes.check_note(gray, d["box"], lys, space, d["cls"])
    except Exception as e:  # noqa: BLE001 - a check, never a reason to fail the page
        d["note_check"] = f"not checked ({type(e).__name__})"
        return d
    return _apply_shape_check(d, "note_check", r["cls"], r["why"], r["sure"], r["sure"])


def check_small_head(gray: np.ndarray, staff, d: dict) -> dict:
    """A 'semibreve' whose box is clearly narrower than a head (under 0.8 of a space) and whose
    ink has the shape of this print's sharp (an X filling a space) is that sharp (Iubilemus
    Quintus m60: a sharp read as a black semibreve). Never raises."""
    from . import rests
    from .strips import _line, staff_geometry
    try:
        x, y, w, h = d["box"]
        space = staff_geometry(staff)[2]
        if not (space > 2 and w < 0.8 * space and h < 1.2 * space):
            return d
        lys = [float(np.interp(x + w / 2, *_line(staff, i))) for i in range(5)]
        sh = rests.measure(gray, d["box"], lys, space)
    except Exception:  # noqa: BLE001 - a check only
        return d
    if rests.is_x_sharp(sh):
        d["cls_model"] = d["cls"]
        d["cls"] = "accid.sharp"
        d["note_check"] = (f"changed from {d['cls_model']}: {w / space:.2f} spaces wide, narrower than a head, "
                           f"and an X {sh.body_width:.2f} wide all the way down, the shape of this print's sharp")
    return d


def check_rest(gray: np.ndarray, staff, d: dict) -> dict:
    """Check a rest found by the model against its shape and position on the staff
    (lodovico.symbols.rests). A clear shape overrides the model's class; the model's own class is
    kept in 'cls_model' and the reason in 'rest_check'. Never raises."""
    from . import rests
    try:
        lys, space = _staff_check_setup(staff, d)
        cls, why, sure = rests.classify(rests.measure(gray, d["box"], lys, space), d["cls"])
    except Exception as e:  # noqa: BLE001 - a check, never a reason to fail the page
        d["rest_check"] = f"not checked ({type(e).__name__})"
        return d
    return _apply_shape_check(d, "rest_check", cls, why, sure, cls == d["cls"] and sure)


def collapse_same_sign(dets: list[dict]) -> list[dict]:
    """One physical sign keeps one box.

    A note and its dot, or a note and its accidental, are different signs and
    both stay. Two notes are the same sign when the smaller box lies mostly
    inside the larger one, even if the model gave them different staff numbers.
    The same rule joins two boxes of one class, or of one family (two clefs,
    two accidentals, two time signs).
    """
    order = sorted(range(len(dets)), key=lambda i: -float(dets[i].get("score") or 0))
    drop: set[int] = set()
    for n, i in enumerate(order):
        if i in drop:
            continue
        for j in order[n + 1:]:
            # Boxes that do not touch cannot be the same sign. Skipping them
            # keeps the same winners and avoids most of the pair checks.
            if j in drop or _boxes_apart(dets[i], dets[j]) or not _same_physical_sign(dets[i], dets[j]):
                continue
            keep, lose = _prefer_sign(dets[i], dets[j])
            loser = j if lose is dets[j] else i
            winner = i if keep is dets[i] else j
            drop.add(loser)
            dets[winner].setdefault("duplicates", []).append(str(dets[loser].get("cls", "")))
            if loser == i:
                break
    if not drop:
        return dets
    return [d for i, d in enumerate(dets) if i not in drop]


def _boxes_apart(a: dict, b: dict) -> bool:
    """True when the two boxes cannot overlap, so they cannot be one sign."""
    ba, bb = a.get("box"), b.get("box")
    if not ba or not bb or len(ba) < 4 or len(bb) < 4:
        return False
    try:
        ax, ay, aw, ah = (float(v) for v in ba[:4])
        bx, by, bw, bh = (float(v) for v in bb[:4])
    except (TypeError, ValueError):
        return False
    return ax + aw < bx or bx + bw < ax or ay + ah < by or by + bh < ay


def _same_physical_sign(a: dict, b: dict) -> bool:
    ca, cb = str(a.get("cls", "")), str(b.get("cls", ""))
    notes = ca.startswith("note.") and cb.startswith("note.")
    same = ca == cb
    fam = _family(ca) and _family(ca) == _family(cb)
    if not (notes or same or fam):
        return False
    ba, bb = a.get("box"), b.get("box")
    if not ba or not bb or len(ba) < 4 or len(bb) < 4:
        return False
    try:
        inter = _inter(ba, bb)
        aa = max(1e-6, float(ba[2]) * float(ba[3]))
        ab = max(1e-6, float(bb[2]) * float(bb[3]))
    except (TypeError, ValueError):
        return False
    if inter / min(aa, ab) >= 0.55:
        return True
    try:
        cax, cay = float(ba[0]) + float(ba[2]) / 2, float(ba[1]) + float(ba[3]) / 2
        cbx, cby = float(bb[0]) + float(bb[2]) / 2, float(bb[1]) + float(bb[3]) / 2
        reach = 0.45 * min(float(ba[2]), float(ba[3]), float(bb[2]), float(bb[3]))
    except (TypeError, ValueError):
        return False
    return inter > 0 and abs(cax - cbx) <= reach and abs(cay - cby) <= reach


def _prefer_sign(a: dict, b: dict):
    """(keep, drop). A stemmed note wins a close call against a semibreve on the same head."""
    sa, sb = float(a.get("score") or 0), float(b.get("score") or 0)
    if abs(sa - sb) > 0.05:
        return (a, b) if sa >= sb else (b, a)

    def rank(d):
        c = str(d.get("cls", ""))
        if c in NOTE_CHECKED:
            return 2
        if c.startswith("note."):
            return 1
        return 0

    if rank(a) != rank(b):
        return (a, b) if rank(a) > rank(b) else (b, a)
    return (a, b) if sa >= sb else (b, a)


def _dark_level(gray, box, line_ys=None, space: float = 0) -> float | None:
    """How dark the ink in a box is (low means black).

    The median of the darkest eighth of the pixels, so a thin stem still counts
    and the paper does not. Staff-line rows are painted out first: a faint note
    showing through an empty staff would otherwise look as black as the lines.
    """
    try:
        H, W = gray.shape[:2]
        x, y, w, h = (int(round(float(v))) for v in box)
    except (TypeError, ValueError, AttributeError):
        return None
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + max(1, w)), min(H, y + max(1, h))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    sl = gray[y0:y1, x0:x1]
    if line_ys:
        sl = sl.copy()
        band = max(1, int(round(0.12 * space))) if space and space > 1 else 2
        for ly in line_ys:
            try:
                r = int(round(float(ly) - y0))
            except (TypeError, ValueError):
                continue
            a, b = max(0, r - band), min(sl.shape[0], r + band + 1)
            if b > a:
                sl[a:b, :] = 255
    flat = sl.reshape(-1)
    if flat.size < 4:
        return None
    k = max(3, min(flat.size - 1, int(0.08 * flat.size)))
    darkest = np.partition(flat, k - 1)[:k]
    return float(np.median(darkest))


def drop_show_through(dets: list[dict], gray=None, staves=None) -> list[dict]:
    """Leave out ink that has come through from the other side of the leaf.

    Two conservative rules, and only at recognition time:

    * a box whose ink is much lighter than the page's own ink is left out;
    * on a staff, a faint or unsure box after the final barline (or after the
      last dark note, when there is no barline) is left out.

    A dark note is kept even after a barline: a missed false reading is better
    than losing a real note. Clefs and time signs at the start of a staff are
    not treated as 'after the music'. Never raises.
    """
    if gray is None or not dets:
        return dets
    from .strips import _line, staff_geometry

    # Staff spacing and line points do not change while this page is filtered.
    geom: dict[int, tuple] = {}
    lines: dict[int, list] = {}

    def _staff_ready(si: int):
        if si not in geom:
            geom[si] = staff_geometry(staves[si])
            lines[si] = [_line(staves[si], i) for i in range(5)]
        return geom[si], lines[si]

    def _lines_at(d):
        si = d.get("staff")
        box = d.get("box")
        if not staves or not isinstance(si, int) or not box or not 0 <= si < len(staves):
            return None, 0.0
        try:
            cx = float(box[0]) + float(box[2]) / 2.0
            _g, staff_lines = _staff_ready(si)
            ys = [float(np.interp(cx, *staff_lines[i])) for i in range(5)]
            space = float(_g[2])
        except Exception:  # noqa: BLE001
            return None, 0.0
        return ys, space

    try:
        levels = []
        for d in dets:
            cls = str(d.get("cls", ""))
            if not cls.startswith(("note.", "clef.", "rest.", "mensur.")):
                continue
            ys, space = _lines_at(d)
            lv = _dark_level(gray, d.get("box"), ys, space)
            if lv is not None:
                levels.append(lv)
        if len(levels) < 4:
            return dets
        levels.sort()
        ref = float(np.median(levels[: max(3, len(levels) // 3)]))
        # mild: light enough to distrust after the music has ended.
        # very: much lighter than the page's own ink, wherever it sits.
        mild_cut, very_cut = ref + 55.0, ref + 80.0
    except Exception:  # noqa: BLE001 - a filter only
        return dets

    faint: set[int] = set()
    very: set[int] = set()
    for i, d in enumerate(dets):
        ys, space = _lines_at(d)
        lv = _dark_level(gray, d.get("box"), ys, space)
        if lv is None:
            continue
        if lv > mild_cut and lv > 95:
            faint.add(i)
        if lv > very_cut and lv > 110:
            very.add(i)

    end_x: dict = {}
    if staves:
        by: dict = {}
        for i, d in enumerate(dets):
            si = d.get("staff")
            if isinstance(si, int):
                by.setdefault(si, []).append(i)
        for si, idxs in by.items():
            if not 0 <= si < len(staves):
                continue
            try:
                space = float(_staff_ready(si)[0][2])
            except Exception:  # noqa: BLE001
                continue
            if not space > 1:
                continue
            bar_right = []
            solid_right = []
            for i in idxs:
                d = dets[i]
                box = d.get("box")
                if not box:
                    continue
                right = float(box[0]) + float(box[2])
                cls = str(d.get("cls", ""))
                if cls.startswith("barLine"):
                    bar_right.append(right)
                if i in faint:
                    continue
                if cls.startswith(("note.", "rest.", "clef.", "mensur.", "proport.")):
                    if float(d.get("score") or 0) >= 0.35 or d.get("found_by"):
                        solid_right.append(right)
            last_bar = max(bar_right) if bar_right else None
            last_solid = max(solid_right) if solid_right else None
            if last_bar is None and last_solid is None:
                continue
            if last_bar is not None and (last_solid is None or last_solid <= last_bar + 0.4 * space):
                end_x[si] = (last_bar, space, True)
            elif last_solid is not None:
                end_x[si] = (last_solid, space, False)

    drop: set[int] = set()
    for i, d in enumerate(dets):
        cls = str(d.get("cls", ""))
        if cls.startswith("barLine"):
            continue
        si = d.get("staff")
        box = d.get("box") or [0, 0, 0, 0]
        try:
            cx = float(box[0]) + float(box[2]) / 2.0
        except (TypeError, ValueError):
            continue
        # Only ink much fainter than the page is dropped in the middle of the
        # music. A clef or a time sign is often thinner, so it is kept here.
        if i in very and not cls.startswith(("clef.", "mensur.", "proport.")):
            drop.add(i)
            continue
        if not isinstance(si, int) or si not in end_x:
            continue
        end, space, at_bar = end_x[si]
        if cx <= end + 0.8 * space:
            continue
        score = float(d.get("score") or 0)
        # Past the end: drop the faint ones and the unsure ones. A dark,
        # confident note is kept (the barline may not have been the last).
        if i in faint or score < (0.45 if at_bar else 0.4):
            drop.add(i)
    if not drop:
        return dets
    return [d for i, d in enumerate(dets) if i not in drop]


def detect_symbols_file(*, emit, src: str, staves: list, limits: dict, model: str | None = None,
                        threshold: float = 0.3, deadline_s: float = 90.0):
    """Helper-process entry: decode the page image, run the model on each staff strip."""
    import time

    from PIL import Image

    from ..limits import Limits
    lim = Limits.from_dict(limits)
    t0 = time.monotonic()
    Image.MAX_IMAGE_PIXELS = lim.max_pixels
    with Image.open(src) as im:
        if im.width * im.height > lim.max_pixels:
            raise E.TooLarge("The page image is larger than the pixel limit.")
        gray = np.asarray(im.convert("L"))
    emit("start", 1)
    sess, card = load(Path(model) if model else None, threads=2)
    res = detect_page(gray, staves, sess, threshold, emit=emit, deadline=t0 + deadline_s)
    return {"symbols": res, "model": card.get("version"), "model_sha256": card.get("sha256")}

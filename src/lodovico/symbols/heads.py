"""Note heads the model left out: square heads (breves, longs) and filled lozenges with a stem.

Iubilemus Octavus m157: the final long, a square head framed in black against the final
double bar, was not found at all. The model is weak on rare shapes; a breve or long head is
the one solid square block of ink about a space wide on the staff, which a classical look
finds well:

* ink inside and next to the staff, staff lines taken out, small white gaps closed (a framed
  head) and everything thinner than about half a space opened away (stems, lines, bar lines);
* a block 0.7-1.6 spaces wide and tall that no detection covers, not next to a clef (whose
  blocks look the same) and not at the staff end (the custos);
* its outline decides: as wide at the top and bottom as in the middle (0.8 of it or more) it is square: a stem (a run of ink more than a space up or down from its side)
  makes it a long, else a breve. Otherwise it is a filled lozenge: with a stem of 1.5 spaces
  or more from its point (a stem at its side is a long's whose head printed faint, left
  alone) it is a semiminim, and the note check (hollow or filled head, flag) names it;
  without a stem it is left alone.

On Iubilemus the model's missed notes were mostly semiminims and minims whose heads this
finds (missed notes 45 -> 28).

Each head found carries ``found_by: "heads"`` and the reason in ``why``. Never raises.
"""
from __future__ import annotations

import numpy as np


def _over(a, b, pad=0.0):
    return a[0] - pad < b[0] + b[2] and b[0] - pad < a[0] + a[2] and a[1] - pad < b[1] + b[3] and b[1] - pad < a[1] + a[3]


def find_square_heads(dets: list[dict], gray=None, staves=None) -> list[dict]:
    if gray is None or staves is None:
        return dets
    import cv2

    from .notes import _otsu
    from .strips import _line, staff_geometry
    out = list(dets)
    H, W = gray.shape[:2]
    for si, st in enumerate(staves):
        try:
            x0, x1, S = staff_geometry(st)[:3]
            if not S > 2:
                continue
            X0, X1 = int(max(0, x0)), int(min(W, x1 + S))
            xs = np.arange(X0, X1)
            lines = np.array([np.interp(xs, *_line(st, i)) for i in range(5)])
            Y0 = int(max(0, np.floor(lines[0].min() - 1.5 * S)))
            Y1 = int(min(H, np.ceil(lines[4].max() + 1.5 * S)))
            if X1 - X0 < 4 * S or Y1 - Y0 < 4 * S:
                continue
            win = gray[Y0:Y1, X0:X1]
            ink = win < _otsu(win)
            th = max(1, int(round(0.12 * S)))
            cols = np.arange(X1 - X0)
            hgt = ink.shape[0]
            for i in range(5):
                r = np.round(lines[i] - Y0).astype(int)
                above = ink[np.clip(r - th - 1, 0, hgt - 1), cols] & (r - th - 1 >= 0)
                below = ink[np.clip(r + th + 1, 0, hgt - 1), cols] & (r + th + 1 < hgt)
                keep = above & below
                for k in range(-th, th + 1):
                    rr = r + k
                    ok = (rr >= 0) & (rr < hgt)
                    ink[rr[ok], cols[ok]] &= keep[ok]
            m = ink.astype(np.uint8)
            c = max(2, int(round(0.35 * S)))
            m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((c, c), np.uint8))
            o = max(3, int(round(0.5 * S)))
            blocks = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((o, o), np.uint8))
            n, lab, stats, _ = cv2.connectedComponentsWithStats(blocks, connectivity=8)
            if n > 2000:
                continue
            nlab = cv2.connectedComponents(m, connectivity=8)[1]
            mine = [d for d in out if d.get("staff") == si]
            clefs = [d["box"] for d in mine if str(d.get("cls", "")).startswith("clef.")]
            for k in range(1, n):
                bx, by, bw, bh, area = (int(v) for v in stats[k])
                if not (0.7 * S <= bw <= 1.6 * S and 0.7 * S <= bh <= 1.6 * S and 0.6 <= bw / bh <= 1.6):
                    continue
                if area < 0.75 * bw * bh:
                    continue
                box = [float(bx + X0), float(by + Y0), float(bw), float(bh)]
                cy = box[1] + bh / 2 - float(np.interp(box[0] + bw / 2, xs, lines[0]))
                if cy < -0.8 * S or cy > 4.8 * S:
                    continue
                if any(_over(box, d["box"]) for d in mine if not str(d.get("cls", "")).startswith("barLine")):
                    continue
                if any(_over(box, cb, 2 * S) for cb in clefs):
                    continue
                if box[0] + bw > x1 - 2.0 * S:
                    continue            # the custos at the staff end looks the same
                # the whole sign: the closed ink joined to this block (head and stem)
                ys_, xs_ = np.where(blocks[by:by + bh, bx:bx + bw] > 0)
                cid = int(nlab[by + ys_[len(ys_) // 2], bx + xs_[len(xs_) // 2]])
                comp = nlab == cid
                # only near the head: a stem, not what the ink runs on into (a beam of lines, text)
                cpad = int(round(0.4 * S))
                comp[:, :max(0, bx - cpad)] = False
                comp[:, bx + bw + cpad:] = False
                # the stem: the longest unbroken run of the sign straight up or down from the
                # head, in a column at or near its sides
                best = (0, 0, None)            # (run up, run down, column)
                for x in range(max(0, bx - int(0.2 * S)), min(comp.shape[1], bx + bw + int(0.2 * S))):
                    colm = comp[:, x]
                    u = by - 1
                    while u >= 0 and colm[u]:
                        u -= 1
                    dn = by + bh
                    while dn < hgt and colm[dn]:
                        dn += 1
                    up_n, dn_n = by - 1 - u, dn - (by + bh)
                    if max(up_n, dn_n) > max(best[0], best[1]):
                        best = (up_n, dn_n, x)
                ext_up, ext_dn = best[0] / S, best[1] / S
                rows = np.array([by - (best[0] if best[0] >= best[1] else 0),
                                 by + bh - 1 + (best[1] if best[1] > best[0] else 0)])
                # the head's outline row by row (wider than a stem): square or lozenge
                pad = int(round(0.35 * S))
                hb = comp[by:by + bh, max(0, bx - pad):bx + bw + pad]
                widths = np.array([(np.where(r)[0].max() - np.where(r)[0].min() + 1) if r.any() else 0 for r in hb], float)
                q = max(1, len(widths) // 5)
                ends = min(np.median(widths[:q]), np.median(widths[-q:]))
                mid = float(np.max(widths))
                square = ends >= 0.8 * mid     # a lozenge closed up by the kernel can reach 0.7
                reach = max(ext_up, ext_dn)
                side = "above" if ext_up >= ext_dn else "below"
                if square and reach > 1.0:
                    top, bot = rows.min(), rows.max() + 1
                    full = [box[0], float(top + Y0), box[2], float(bot - top)]
                    nd = {"cls": "note.longa", "box": full, "why": f"a square head {bw / S:.2f} x {bh / S:.2f} spaces with a "
                                                                   f"stroke {reach:.1f} spaces long {side} it"}
                elif square:
                    nd = {"cls": "note.brevis", "box": box, "why": f"a square head {bw / S:.2f} x {bh / S:.2f} spaces "
                                                                   "with no stem"}
                elif reach >= 1.5 and best[2] is not None and abs(best[2] - (bx + bw / 2)) <= 0.3 * bw:
                    # a filled lozenge with a stem: a semiminim (the note check decides on a flag)
                    top, bot = rows.min(), rows.max() + 1
                    c0 = min(bx, best[2]) if best[2] is not None else bx
                    c1 = max(bx + bw, best[2] + 1) if best[2] is not None else bx + bw
                    full = [float(c0 + X0), float(top + Y0), float(c1 - c0), float(bot - top)]
                    nd = {"cls": "note.semiminima", "box": full, "why": f"a filled head with a stem {reach:.1f} spaces "
                                                                        f"long {side} it"}
                else:
                    continue
                nd.update(staff=si, score=0.5, found_by="heads")
                nd["why"] += ", which the model left out"
                if nd["cls"] == "note.semiminima":
                    from .detector import check_note
                    check_note(gray, st, nd)
                out.append(nd)
                mine.append(nd)
        except Exception:  # noqa: BLE001 - a recovery pass, never a reason to fail the page
            continue
    return out

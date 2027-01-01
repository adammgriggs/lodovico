"""Full-page, colour-coded pictures of an edition aligned with the part pages it was read from.

    python tools/annotate_parts.py EDITION.mscz PARTS.json --out DIR [--marks MARKS.json]
                                   [--title T] [--scale 1.6] [--note PAGE=TEXT ...]

PARTS.json is the one tools/align_parts.py takes. For every page: each symbol of the voice's
staves gets a box coloured by its alignment class; every disagreement gets a label with what
Lodovico read and what the edition has ("V: e5 / Ed: d5"); a note the edition has and the
reading lacks gets a caret where it should be. Staves of the page that belong to no voice are
greyed out. MARKS.json numbers chosen spots so a reader can find them:
    [{"n": 1, "voice": "Altus", "measure": 14, "ed": "g4", "text": "..."}, ...]
("ed" = the edition's pitch there and "val" its value, e.g. "F", to pick one of several notes
in the measure). Writes
DIR/annotated-<page>.png, DIR/marks.png (each numbered spot enlarged) and DIR/marks.json (the
numbers that were found, with what both sides have there).
"""
from __future__ import annotations

import argparse
import json
import sys
from fractions import Fraction as Fr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

DUR = {"maxima": ("Mx", 16), "longa": ("L", 8), "brevis": ("B", 4), "semibrevis": ("S", 2), "minima": ("M", 1),
       "semiminima": ("Sm", Fr(1, 2)), "fusa": ("F", Fr(1, 4)), "semifusa": ("Sf", Fr(1, 8))}
ACC = {"f": "\u266d", "s": "\u266f", "n": "\u266e", "ff": "\u266d\u266d", "x": "x"}
ROLE = {"source": "\\sa", "repetition": "\\rpt", "untagged": "untagged", "restatement": "restated"}
# class -> (colour RGB, legend text, labelled?)
STYLE = {
    "agree": ((20, 150, 40), "agrees", False),
    "editorial": ((0, 110, 235), "agrees (editorial accidental / final long)", False),
    "pitch": ((225, 0, 0), "pitch differs", True),
    "value": ((245, 130, 0), "value differs (pitch the same)", True),
    "rest_value": ((205, 150, 0), "rest value differs", True),
    "kind": ((140, 70, 20), "note vs rest", True),
    "accidental": ((0, 170, 170), "accidental differs", True),
    "reading_only": ((170, 0, 210), "only in Lodovico's reading", True),
    "edition_only": ((235, 0, 150), "only in the edition (Lodovico missed it): caret", True),
}
FONT = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def font(size):
    from PIL import ImageFont
    for f in FONT:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def style_of(cls, a, b):
    if cls in ("agree",):
        return "agree"
    if cls in ("editorial_accidental", "final_long_shortened"):
        return "editorial"
    if cls == "value" and a is not None and a.get("kind") == "rest":
        return "rest_value"
    if cls == "value_and_pitch":
        return "pitch"
    return cls


def val(e):
    if e.get("kind") not in ("note", "rest"):
        return "?"
    name, base = DUR.get(e.get("dur") or "", ("?", None))
    m = Fr(e["minims"]) if e.get("minims") is not None else None
    if base is not None and m is not None and m != base:
        name = name + "." if m == Fr(base) * Fr(3, 2) else f"{name}({m})"
    return name


def pitch(e):
    if e.get("kind") != "note" or not isinstance(e.get("pname"), str):
        return "rest" if e.get("kind") == "rest" else "?"
    return f"{e['pname']}{ACC.get(e.get('accid_ges') or '', '')}{e.get('oct', '')}"


def label(st, a, b):
    if st == "pitch":
        same_v = a is not None and b is not None and Fr(a["minims"]) == Fr(b["minims"])
        if same_v:
            return f"V: {pitch(a)} / Ed: {pitch(b)}"
        return f"V: {pitch(a)} {val(a)} / Ed: {pitch(b)} {val(b)}"
    if st in ("value",):
        return f"V: {val(a)} / Ed: {val(b)}"
    if st == "rest_value":
        return f"V: rest {val(a)} / Ed: rest {val(b)}"
    if st == "kind":
        return f"V: {pitch(a)} {val(a)} / Ed: {pitch(b)} {val(b)}"
    if st == "accidental":
        role = ROLE.get(b.get("accid_role") or "", "")
        return f"V: {pitch(a)} / Ed: {pitch(b)} {role}".rstrip()
    if st == "reading_only":
        return f"V: {pitch(a)} {val(a)} / Ed: \u2014"
    if st == "edition_only":
        return f"Ed: {pitch(b)} {val(b)} / V: \u2014"
    return ""


def run(edition, parts, out, marks_path=None, title="Untitled", scale=1.6, notes=None, voices=None):
    import numpy as np
    from PIL import Image, ImageDraw
    from align_parts import voice_events
    from read_parts import read_page
    from lodovico.editions import read_edition, to_voice
    from lodovico.editions.align import align
    from lodovico.symbols import detector

    spec = json.loads(Path(parts).read_text())
    base = Path(parts).parent
    ed = read_edition(edition)
    names = {s["name"]: sid for sid, s in ed.staves.items()}
    sess, card = detector.load()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    marks = json.loads(Path(marks_path).read_text()) if marks_path else []
    voices = voices or list(spec)
    reads, voices_on = {}, {}
    for v in voices:
        for page, staves in spec[v]:
            if page not in reads:
                reads[page] = read_page(base / page, sess, card, title, v)
            voices_on.setdefault(page, []).append((v, staves))
    spots = {p: [] for p in reads}            # page -> [(si, box or None, x, style, text, mark n)]
    found = []
    summary = {}
    for v in voices:
        ev = to_voice(ed, staff=names[v], title=title)
        eds = ev["staves"][0]["events"]
        evs, refs = voice_events(reads, spec[v], base)
        al = align(evs, eds)
        summary[v] = al["agreement"]
        pairs = al["pairs"]
        locs = []
        for p in pairs:
            loc = None
            if p["reading"] is not None:
                page, si, sym = refs[p["reading"]]
                if sym is not None:
                    q = reads[page]["staves"][si]["symbols"][sym]
                    loc = (page, si, q["box"])
            locs.append(loc)
        for k, p in enumerate(pairs):
            a = evs[p["reading"]] if p["reading"] is not None else None
            b = eds[p["edition"]] if p["edition"] is not None else None
            st = style_of(p["class"], a, b)
            loc = locs[k]
            if loc is None and p["reading"] is None:
                prev = next((locs[j] for j in range(k - 1, -1, -1) if locs[j]), None)
                nxt = next((locs[j] for j in range(k + 1, len(locs)) if locs[j]), None)
                if prev and nxt and prev[:2] == nxt[:2]:
                    x = (prev[2][0] + prev[2][2] + nxt[2][0]) / 2
                    loc = (prev[0], prev[1], None, x)
                elif prev:
                    loc = (prev[0], prev[1], None, prev[2][0] + prev[2][2] + 12)
                elif nxt:
                    loc = (nxt[0], nxt[1], None, nxt[2][0] - 12)
            if loc is None:
                continue
            page, si, box = loc[:3]
            x = loc[3] if len(loc) > 3 else box[0] + box[2] / 2
            n = None
            for mk in marks:
                if mk.get("voice") == v and mk.get("measure") == p.get("measure") and "_hit" not in mk and b is not None \
                        and not mk.get("rect") \
                        and b.get("kind") == "note" and (not mk.get("ed") or pitch(b).replace("\u266d", "b")
                                                         .replace("\u266f", "#") == mk["ed"]) \
                        and (not mk.get("val") or val(b) == mk["val"]):
                    mk["_hit"] = True
                    n = mk["n"]
                    found.append({**{kk: vv for kk, vv in mk.items() if kk != "_hit"}, "page": page,
                                  "staff": reads[page]["voice"]["staves"][si]["n"], "class": p["class"],
                                  "lodovico": f"{pitch(a)} {val(a)}" if a else None,
                                  "edition": f"{pitch(b)} {val(b)}" if b else None,
                                  "box": [round(float(t)) for t in box] if box else None, "x": round(float(x))})
                    break
            txt = label(st, a, b) if STYLE[st][2] else ""
            spots[page].append((si, box, x, st, txt, n))
        # a numbered note of the edition past the end of the reading (the alignment leaves the
        # edition's end free): shown after the reading's last symbol
        last = next((l for l in reversed(locs) if l), None)
        for mk in marks:
            if mk.get("voice") != v or "_hit" in mk or mk.get("rect") or last is None:
                continue
            for b in eds:
                if b.get("kind") == "note" and (b.get("edition") or {}).get("measure") == mk.get("measure") \
                        and (not mk.get("ed") or pitch(b).replace("\u266d", "b").replace("\u266f", "#") == mk["ed"]):
                    page, si, box = last
                    x = box[0] + box[2] + 1.5 * reads[page]["staves"][si]["space"]
                    mk["_hit"] = True
                    found.append({**{kk: vv for kk, vv in mk.items() if kk != "_hit"}, "page": page,
                                  "staff": reads[page]["voice"]["staves"][si]["n"], "class": "edition_only",
                                  "lodovico": None, "edition": f"{pitch(b)} {val(b)}", "box": None, "x": round(float(x))})
                    spots[page].append((si, None, x, "edition_only", label("edition_only", None, b), mk["n"]))
                    break

    for page, r in reads.items():
        img = Image.open(base / page).convert("RGB")
        W0, H0 = img.size
        img = img.resize((int(W0 * scale), int(H0 * scale)), Image.LANCZOS)
        S = scale
        geo = []
        for st in r["staves"]:
            xs = [q["box"][0] for q in st["symbols"]] or [0]
            x_mid = W0 / 2
            ys = st["line_ys_at"](x_mid)
            geo.append((ys[0], ys[4], st["space"]))
        used = {}
        for v, staves in voices_on[page]:
            for i, st in enumerate(r["voice"]["staves"]):
                if staves == "all" or st["n"] in staves:
                    used[i] = v
        over = Image.new("RGBA", img.size, (0, 0, 0, 0))
        dr = ImageDraw.Draw(over)
        f_lab, f_num, f_head, f_small = font(int(13 * S)), font(int(15 * S)), font(int(17 * S)), font(int(12 * S))
        # staves of no voice: grey
        for i, (top, bot, sp) in enumerate(geo):
            if i not in used:
                dr.rectangle([0, (top - 1.2 * sp) * S, img.size[0], (bot + 2.2 * sp) * S], fill=(120, 120, 120, 150))
        bands = [((top - 0.4 * sp) * S, (bot + 0.4 * sp) * S) for i, (top, bot, sp) in enumerate(geo) if i in used]
        placed = []

        def free(rect):
            x0, y0, x1, y1 = rect
            if x0 < 0 or x1 > img.size[0] or y0 < 0 or y1 > img.size[1]:
                return False
            if any(not (y1 < b0 or y0 > b1) for b0, b1 in bands):
                return False
            return all(x1 < p[0] or x0 > p[2] or y1 < p[1] or y0 > p[3] for p in placed)

        sp_list = sorted(spots[page], key=lambda t: (t[0], t[2]))
        for si, box, x, st, txt, n in sp_list:
            col = STYLE[st][0]
            top, bot, sp = geo[si]
            if box is not None:
                bx, by, bw, bh = (float(t) * S for t in box)
                wdt = 2 if st in ("agree", "editorial") else 4
                dr.rectangle([bx, by, bx + bw, by + bh], outline=col + (255,), width=wdt)
                ax, ay = bx + bw / 2, by
            else:
                cx = x * S
                dr.polygon([(cx - 9 * S / 1.6, (top - 0.9 * sp) * S), (cx + 9 * S / 1.6, (top - 0.9 * sp) * S),
                            (cx, (top - 0.1 * sp) * S)], fill=col + (255,))
                dr.line([cx, top * S, cx, bot * S], fill=col + (200,), width=3)
                ax, ay = cx, (top - 0.9 * sp) * S
            if n is not None:
                r0 = 14 * S
                cx0, cy0 = (bx + bw + r0 + 2) if box is not None else ax + r0 + 4, ((by + bh) if box is not None else bot * S) + r0 * 0.2
                dr.ellipse([cx0 - r0, cy0 - r0, cx0 + r0, cy0 + r0], fill=(255, 225, 0, 255), outline=(0, 0, 0, 255), width=3)
                tw = dr.textlength(str(n), font=f_num)
                dr.text((cx0 - tw / 2, cy0 - 9.5 * S), str(n), font=f_num, fill=(0, 0, 0, 255))
                placed.append((cx0 - r0, cy0 - r0, cx0 + r0, cy0 + r0))
            if not txt:
                continue
            if n is not None:
                txt = f"#{n}  " + txt
            tw = dr.textlength(txt, font=f_lab) + 8
            lh = 17 * S
            rows = [(top - 0.6 * sp) * S - (k + 1) * (lh + 2) for k in range(4)] + \
                   [(bot + 0.7 * sp) * S + k * (lh + 2) for k in range(4)]
            spot = None
            for dx in (0, 1, -1, 2, -2, 3, -3, 4, -4, 6, -6):
                for ry in rows:
                    x0 = ax - tw / 2 + dx * 0.45 * tw
                    rect = (x0, ry, x0 + tw, ry + lh)
                    if free(rect):
                        spot = rect
                        break
                if spot:
                    break
            if spot is None:
                x0 = min(max(0, ax - tw / 2), img.size[0] - tw)
                spot = (x0, rows[0], x0 + tw, rows[0] + lh)
            placed.append(spot)
            lx = min(max(ax, spot[0]), spot[2])
            ly = spot[3] if spot[1] < ay else spot[1]
            dr.line([ax, ay if spot[1] < ay else (by + bh if box is not None else bot * S), lx, ly], fill=col + (230,), width=2)
            dr.rectangle(spot, fill=(255, 255, 255, 235), outline=col + (255,), width=2)
            dr.text((spot[0] + 4, spot[1] + 1), txt, font=f_lab, fill=(0, 0, 0, 255) if st != "pitch" else (180, 0, 0, 255))
        for mk in marks:
            if mk.get("page") == page and mk.get("rect"):
                x0, y0, x1, y1 = (float(t) * S for t in mk["rect"])
                for k in range(0, int(x1 - x0), 16):
                    dr.line([x0 + k, y0, min(x1, x0 + k + 9), y0], fill=(230, 180, 0, 255), width=4)
                    dr.line([x0 + k, y1, min(x1, x0 + k + 9), y1], fill=(230, 180, 0, 255), width=4)
                dr.line([x0, y0, x0, y1], fill=(230, 180, 0, 255), width=4)
                dr.line([x1, y0, x1, y1], fill=(230, 180, 0, 255), width=4)
                r0 = 14 * S
                dr.ellipse([x0 - 2 * r0, y0 - r0, x0, y0 + r0], fill=(255, 225, 0, 255), outline=(0, 0, 0, 255), width=3)
                tw = dr.textlength(str(mk["n"]), font=f_num)
                dr.text((x0 - r0 - tw / 2, y0 - 9.5 * S), str(mk["n"]), font=f_num, fill=(0, 0, 0, 255))
                if mk.get("label"):
                    t2 = mk["label"]
                    w2 = dr.textlength(t2, font=f_lab) + 8
                    lx = min(max(0, x0), img.size[0] - w2)
                    dr.rectangle([lx, y1 + 4, lx + w2, y1 + 4 + 17 * S], fill=(255, 250, 210, 240), outline=(230, 180, 0, 255), width=2)
                    dr.text((lx + 4, y1 + 5), t2, font=f_lab, fill=(0, 0, 0, 255))
                mk["_hit"] = True
                found.append({"n": mk["n"], "voice": mk.get("voice", ""), "measure": mk.get("measure"), "page": page,
                              "text": mk.get("text", ""), "rect": mk["rect"], "class": "region"})
        img = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")
        # header: title, legend, numbered spots on this page
        vs = ", ".join(f"{v} ({'staff ' + ','.join(map(str, s)) if s != 'all' else 'all staves'}; agreement {summary[v]:.3f})"
                       for v, s in voices_on[page])
        lines = [f"{page}: {vs}"]
        if notes and page in notes:
            lines.append(notes[page])
        legend = [(STYLE[k][0], STYLE[k][1]) for k in STYLE]
        here = [m for m in found if m["page"] == page]
        lh = int(19 * S)
        rows_leg = (len(legend) + 2) // 3
        hh = int(lh * (len(lines) + rows_leg + len(here) + 1.6)) + int(10 * S)
        canvas = Image.new("RGB", (img.size[0], img.size[1] + hh), "white")
        canvas.paste(img, (0, hh))
        d2 = ImageDraw.Draw(canvas)
        y = 6 * S
        for t in lines:
            d2.text((10 * S, y), t, font=f_head, fill="black")
            y += lh
        colw = img.size[0] / 3
        for k, (c, t) in enumerate(legend):
            cx, cy = 10 * S + (k % 3) * colw, y + (k // 3) * lh
            d2.rectangle([cx, cy + 3 * S, cx + 22 * S, cy + 15 * S], outline=c, width=4)
            d2.text((cx + 28 * S, cy), t, font=f_small, fill="black")
        y += rows_leg * lh
        d2.text((10 * S, y), "Labels: V = Lodovico's reading, Ed = the edition. Values: L B S M Sm F (a dot after = dotted). "
                "Yellow numbers = the spots asked about.", font=f_small, fill="black")
        y += lh
        for m in here:
            d2.text((10 * S, y), f"#{m['n']} {m['voice']} m{m['measure']}: {m.get('text', '')}", font=f_small, fill="black")
            y += lh
        canvas.save(out / f"annotated-{Path(page).stem}.png", compress_level=3)
        r["_canvas"] = (canvas, hh)
    # enlarged numbered spots
    tiles = []
    for m in sorted(found, key=lambda m: m["n"]):
        if m.get("class") == "region":
            continue
        canvas, hh = reads[m["page"]]["_canvas"]
        si = next(i for i, st in enumerate(reads[m["page"]]["voice"]["staves"]) if st["n"] == m["staff"])
        st = reads[m["page"]]["staves"][si]
        bx = (m["box"][0] + m["box"][2] / 2) if m["box"] else m["x"]
        ys = st["line_ys_at"](bx)
        sp = st["space"]
        x0, x1 = (bx - 14 * sp) * scale, (bx + 14 * sp) * scale
        y0, y1 = (ys[0] - 6.5 * sp) * scale + hh, (ys[4] + 6.5 * sp) * scale + hh
        t = canvas.crop((int(max(0, x0)), int(max(hh, y0)), int(min(canvas.size[0], x1)), int(min(canvas.size[1], y1))))
        cap = Image.new("RGB", (t.size[0], int(24 * scale)), "white")
        ImageDraw.Draw(cap).text((6, 2), f"#{m['n']} {m['voice']} m{m['measure']} ({m['page']}, staff {m['staff']}): "
                                 f"V {m['lodovico']} / Ed {m['edition']}", font=font(int(13 * scale)), fill="black")
        tile = Image.new("RGB", (t.size[0], t.size[1] + cap.size[1]), "white")
        tile.paste(cap, (0, 0))
        tile.paste(t, (0, cap.size[1]))
        tiles.append(tile)
    if tiles:
        cols = 2
        tw = max(t.size[0] for t in tiles)
        th = max(t.size[1] for t in tiles)
        sheet = Image.new("RGB", (cols * tw + (cols - 1) * 8, ((len(tiles) + cols - 1) // cols) * (th + 8)), (200, 200, 200))
        for k, t in enumerate(tiles):
            sheet.paste(t, ((k % cols) * (tw + 8), (k // cols) * (th + 8)))
        sheet.save(out / "marks.png", compress_level=3)
    missing = [m for m in marks if "_hit" not in m]
    (out / "marks.json").write_text(json.dumps({"found": found, "not_found": missing, "agreement": summary},
                                               indent=1, default=str) + "\n")
    return found, missing, summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("edition", type=Path)
    ap.add_argument("parts", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--marks", type=Path)
    ap.add_argument("--title", default="Untitled")
    ap.add_argument("--scale", type=float, default=1.6)
    ap.add_argument("--note", action="append", default=[], help="PAGE=TEXT, a line for that page's header")
    ap.add_argument("--voices", nargs="*")
    a = ap.parse_args(argv)
    notes = dict(n.split("=", 1) for n in a.note)
    found, missing, summary = run(a.edition, a.parts, a.out, a.marks, a.title, a.scale, notes, a.voices)
    print(json.dumps({"found": [(m["n"], m["voice"], m["measure"], m["class"]) for m in found],
                      "not_found": missing, "agreement": summary}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Symbol detector: synthetic data, staff strips, the ONNX model in the helper process."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

from conftest import FIXTURES
from lodovico import errors as E
from lodovico.symbols import detector
from lodovico.symbols.classes import CLASSES

ROOT = FIXTURES.parent.parent
sys.path.insert(0, str(ROOT / "tools" / "symbols"))
MODEL = detector.MODEL_DIR / "symbols-1.onnx"


# ------------------------------------------------------------- synthetic strips

def test_synthetic_strips_are_deterministic_and_labelled():
    synth = pytest.importorskip("synth")
    for seed in (0, 7, 123):
        a, ba = synth.make_strip(seed, 384)
        b, bb = synth.make_strip(seed, 384)
        assert a.shape == (100, 384) and a.dtype == np.uint8
        assert np.array_equal(a, b) and ba == bb
        assert ba, "every strip has symbols"
        for c, x, y, w, h in ba:
            assert 0 <= c < len(CLASSES)
            assert w >= 1 and h >= 1 and -1 <= x and x + w <= 385
            # there is ink under every label (symbols wiped out by ink spread are dropped)
            x0, y0 = max(0, int(x)), max(0, int(y))
            assert a[y0:int(y + h) + 1, x0:int(x + w) + 1].min() < 160, (seed, CLASSES[c])


def test_synthetic_strips_differ_between_seeds():
    synth = pytest.importorskip("synth")
    a, _ = synth.make_strip(1, 256)
    b, _ = synth.make_strip(2, 256)
    assert not np.array_equal(a, b)


# ------------------------------------------------------------- strips

def _curved_staff(x0=100, x1=900, y=300, space=18.0, bend=6.0):
    xs = np.linspace(x0, x1, 30)
    return {"x0": x0, "x1": x1, "lines": [[(float(x), float(y + i * space + bend * np.sin((x - x0) / 300)))
                                            for x in xs] for i in range(5)]}


def test_strip_boxes_round_trip():
    from lodovico.symbols.strips import extract
    g = np.full((800, 1000), 230, np.uint8)
    st = _curved_staff()
    s = extract(g, st)
    assert s.image.shape[0] == 100 and s.image.shape[1] % 8 == 0
    for box in [(20, 30, 12, 40), (300, 10, 20, 60), (600, 45, 8, 8)]:
        back = s.page_to_strip_box(s.box_to_page(box))
        assert np.allclose(back[:2], box[:2], atol=1.5) and np.allclose(back[2:], box[2:], atol=2.5)


# ------------------------------------------------------------- decoding

def test_decode_finds_a_planted_peak():
    C, H, W = len(CLASSES), 28, 32
    hm = np.zeros((C, H, W), np.float32)
    wh = np.zeros((2, H, W), np.float32)
    off = np.zeros((2, H, W), np.float32)
    c = CLASSES.index("note.minima")
    hm[c, 14, 10] = 0.9
    hm[c, 14, 11] = 0.5          # a neighbour, not a peak
    wh[:, 14, 10] = (np.log(12), np.log(40))
    off[:, 14, 10] = (0.5, 0.25)
    d = detector.decode(hm, wh, off, threshold=0.3)
    assert len(d) == 1
    k, score, x, y, w, h = d[0]
    assert k == c and abs(score - 0.9) < 1e-6
    assert abs(x + w / 2 - 42) < 1e-4 and abs(y + h / 2 - (14.25 * 4 - detector.PAD)) < 1e-4
    assert abs(w - 12) < 1e-3 and abs(h - 40) < 1e-3


def test_decode_suppresses_overlaps_across_classes():
    C, H, W = len(CLASSES), 28, 32
    hm = np.zeros((C, H, W), np.float32)
    wh = np.full((2, H, W), np.log(16), np.float32)
    off = np.zeros((2, H, W), np.float32)
    hm[CLASSES.index("note.minima"), 10, 10] = 0.8
    hm[CLASSES.index("note.semiminima"), 10, 10] = 0.6
    d = detector.decode(hm, wh, off, threshold=0.3)
    assert [CLASSES[t[0]] for t in d] == ["note.minima"]


def test_prepare_pads_to_the_model_shape():
    x = detector.prepare(np.zeros((100, 250), np.uint8))
    assert x.shape == (1, 1, 112, 256) and x.dtype == np.float32
    assert x[0, 0, 0].min() == 1.0 and x[0, 0, 6, 0] == 0.0


# ------------------------------------------------------------- the model file

def test_shipped_model_matches_its_card():
    card = detector.model_card()
    data = MODEL.read_bytes()
    assert hashlib.sha256(data).hexdigest() == card["sha256"]
    assert len(data) < 20 * 1024 * 1024
    assert card["classes"] == list(CLASSES)
    assert card["input"] == {"name": "strip", "height": 112, "width_multiple": 16}
    sess, _ = detector.load()
    out = sess.run(None, {"strip": detector.prepare(np.full((100, 64), 255, np.uint8))})
    assert out[0].shape == (1, len(CLASSES), 28, 16)


def test_missing_or_damaged_model_gives_plain_messages(tmp_path):
    with pytest.raises(detector.ModelError, match="not installed"):
        detector.load(tmp_path / "none.onnx")
    m = tmp_path / "m.onnx"
    shutil.copy(MODEL, m)
    card = detector.model_card()
    (tmp_path / "m.json").write_text(json.dumps(card))
    m.write_bytes(MODEL.read_bytes()[:-10] + b"0123456789")
    with pytest.raises(detector.ModelError, match="damaged"):
        detector.load(m)
    m.write_bytes(b"not a model")
    (tmp_path / "m.json").write_text(json.dumps({**card, "sha256": hashlib.sha256(b"not a model").hexdigest()}))
    with pytest.raises(detector.ModelError, match="could not be loaded"):
        detector.load(m)
    (tmp_path / "m.json").write_text("{broken")
    with pytest.raises(detector.ModelError, match="description file is damaged"):
        detector.load(m)
    assert issubclass(detector.ModelError, E.LodovicoError)


# ------------------------------------------------------------- in a project

def _page_with_staves(project, name="bsb/frottole1-2r.jpg"):
    from lodovico.detect import detect_page
    from lodovico.importer import import_files
    import_files(project, [FIXTURES / name])
    pid = project.data.pages[-1].id
    detect_page(project, pid)
    return pid


def test_symbols_need_staves_first(project):
    from lodovico.importer import import_files
    from lodovico.symbols.run import detect_symbols
    import_files(project, [FIXTURES / "bsb" / "frottole1-2r.jpg"])
    with pytest.raises(E.UsageError, match="no staves found yet"):
        detect_symbols(project, project.data.pages[0].id)


def test_symbols_become_suggestions_in_the_helper_process(project):
    from lodovico import ops
    from lodovico.detect import read_layout
    from lodovico.symbols.run import ORIGIN, detect_symbols
    pid = _page_with_staves(project)
    layout_sugg = {r.id for r in project.data.regions if r.status == "suggested"}
    assert layout_sugg
    r = detect_symbols(project, pid, recogniser="detector")
    assert r["found"] > 20 and r["suggested"] > 20 and r["staves"] == 5
    syms = [x for x in project.data.regions if x.origin == ORIGIN]
    assert syms and all(x.kind == "symbol" and x.status == "suggested" and x.cls in CLASSES for x in syms)
    assert all(0 < x.confidence <= 1 for x in syms)
    # the staff finder's suggestions are untouched
    assert layout_sugg <= {x.id for x in project.data.regions}
    assert read_layout(project, pid)["symbols"]["model"] == detector.model_card()["version"]
    # a rejected symbol is not suggested again; an accepted one stays and is not duplicated
    rej, acc = syms[0], syms[1]
    ops.remove_regions(project, [rej.id])
    ops.set_status(project, [acc.id], "confirmed")
    detect_symbols(project, pid, recogniser="detector")
    again = [x for x in project.data.regions if x.origin == ORIGIN]
    assert not any(ops._iou((x.x, x.y, x.w, x.h), (rej.x, rej.y, rej.w, rej.h)) > 0.9 and x.status == "suggested"
                   for x in again)
    assert sum(1 for x in again if ops._iou((x.x, x.y, x.w, x.h), (acc.x, acc.y, acc.w, acc.h)) > 0.6) == 1
    # finding staves again keeps the symbol suggestions
    from lodovico.detect import detect_page
    detect_page(project, pid)
    assert [x.id for x in project.data.regions if x.origin == ORIGIN] == [x.id for x in again]


def test_symbol_time_limit_stops_cleanly(project):
    from lodovico.symbols.run import detect_symbols
    pid = _page_with_staves(project)
    with pytest.raises(E.LimitExceeded):
        detect_symbols(project, pid, deadline_s=0.0)
    assert not [x for x in project.data.regions if x.kind == "symbol"]


def test_bad_threshold_refused(project):
    from lodovico.symbols.run import detect_symbols
    pid = _page_with_staves(project)
    with pytest.raises(E.UsageError, match="threshold"):
        detect_symbols(project, pid, threshold=2)


def test_symbols_cli(tmp_path):
    import subprocess
    proj = tmp_path / "p"

    def run(*a):
        return subprocess.run([sys.executable, "-m", "lodovico", *map(str, a)], capture_output=True, text=True,
                              timeout=300)
    assert run("new", proj).returncode == 0
    assert run("import", proj, FIXTURES / "bsb" / "frottole1-28v.jpg").returncode == 0
    r = run("symbols", proj)
    assert r.returncode != 0 and "Find the staves first" in r.stderr
    assert run("detect", proj).returncode == 0
    r = run("symbols", proj, "--recogniser", "detector", "--json")
    assert r.returncode == 0, r.stderr
    rows = json.loads(r.stdout)
    assert rows[0]["found"] > 10


def test_eval_figures_match_the_model_card():
    """The figures in the model card are what tools/symbols/eval_symbols.py gives today."""
    sys.path.insert(0, str(ROOT / "tools" / "symbols"))
    import eval_symbols
    card = detector.model_card()
    r = eval_symbols.evaluate(MODEL, "eval", threshold=card["threshold"])
    for k in ("tagged", "detections", "detection_recall_iou50", "detection_precision_iou50", "right_class_recall"):
        assert r["overall"][k] == card["eval"]["overall"][k], k


@pytest.mark.stress
def test_symbols_stress_big_noisy_pages_under_a_small_memory_cap(tmp_path):
    """A 4x enlarged page, a noise page and a page with no staves, under a 2.5 GB address-space
    cap: each finishes within its time limit or stops with a plain message, never a crash."""
    import time

    from PIL import Image

    from lodovico.detect import detect_page
    from lodovico.importer import import_files
    from lodovico.limits import Limits
    from lodovico.project import Project
    from lodovico.symbols.run import detect_symbols
    src = Image.open(FIXTURES / "bsb" / "frottole1-28v.jpg").convert("L")
    big = tmp_path / "big.png"
    src.resize((src.width * 4, src.height * 4), Image.BICUBIC).save(big)
    rng = np.random.default_rng(3)
    noise = tmp_path / "noise.png"
    Image.fromarray((rng.random((2000, 1500)) * 255).astype(np.uint8)).save(noise)
    blank = tmp_path / "blank.png"
    Image.new("L", (1200, 1600), 235).save(blank)
    import dataclasses
    proj = Project.create(tmp_path / "p")
    import_files(proj, [big, noise, blank, FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg"])
    for pg in proj.data.pages:
        detect_page(proj, pg.id)            # the staff finder, under the usual limits
    # the symbol finder alone under a much smaller cap (the staff finder needs more on the big page)
    lim = dataclasses.replace(Limits.from_env(), worker_memory_bytes=int(2.5 * 1024 ** 3))
    proj = Project.open(proj.path, limits=lim)
    out = {}
    for pg in proj.data.pages:
        t = time.monotonic()
        try:
            r = detect_symbols(proj, pg.id, recogniser="detector")
            out[pg.label] = (r["found"], r["staves"], round(time.monotonic() - t, 1))
        except E.LodovicoError as e:
            assert not isinstance(e, E.WorkerCrashed), e.message
            out[pg.label] = ("stopped", e.message)
    labels = list(out)
    assert out[labels[0]][0] > 10 and out[labels[0]][1] == 5           # the big page: 5 staves, symbols found
    assert out[labels[2]][0] == 0                                       # blank: nothing
    assert out[labels[3]][1] == 9 and out[labels[3]][0] > 50            # the ÖNB colour page
    for v in out.values():
        if v[0] != "stopped":
            assert v[2] < 60


def _maps():
    C, H, W = len(CLASSES), 28, 32
    return (np.zeros((C, H, W), np.float32), np.full((2, H, W), np.log(10), np.float32),
            np.zeros((2, H, W), np.float32))


def test_decode_pools_an_accidental_split_between_classes():
    # Iubilemus Cantus m57: a flat scored 0.28 flat + 0.27 natural, neither over 0.3: lost
    hm, wh, off = _maps()
    hm[CLASSES.index("accid.flat"), 12, 8] = 0.28
    hm[CLASSES.index("accid.natural"), 12, 8] = 0.27
    d = detector.decode(hm, wh, off, threshold=0.3)
    assert len(d) == 1 and CLASSES[d[0][0]] == "accid.flat" and isinstance(d[0], detector.Rescued)
    assert abs(d[0][1] - 0.28) < 1e-6                  # ranked by its own class score
    assert detector.decode(hm, wh, off, threshold=0.3, groups=()) == []


def test_decode_pooling_adds_nothing_when_a_class_is_sure():
    hm, wh, off = _maps()
    hm[CLASSES.index("accid.sharp"), 12, 8] = 0.6
    hm[CLASSES.index("accid.natural"), 12, 8] = 0.2
    d = detector.decode(hm, wh, off, threshold=0.3)
    assert len(d) == 1 and CLASSES[d[0][0]] == "accid.sharp" and not isinstance(d[0], detector.Rescued)


def test_decode_pooled_sign_loses_to_an_overlapping_detection():
    hm, wh, off = _maps()
    hm[CLASSES.index("note.minima"), 12, 8] = 0.5
    hm[CLASSES.index("accid.flat"), 12, 8] = 0.2
    hm[CLASSES.index("accid.natural"), 12, 8] = 0.2
    d = detector.decode(hm, wh, off, threshold=0.3)
    assert [CLASSES[t[0]] for t in d] == ["note.minima"]


def test_decode_pooled_sign_far_from_others_and_below_pool_is_dropped():
    hm, wh, off = _maps()
    hm[CLASSES.index("accid.flat"), 12, 8] = 0.14
    hm[CLASSES.index("accid.natural"), 12, 8] = 0.14
    assert detector.decode(hm, wh, off, threshold=0.3) == []


def test_detect_page_marks_a_pooled_sign_unsure(monkeypatch):
    from lodovico.symbols import strips

    class S:
        image = np.zeros((100, 64), np.uint8)

        def box_to_page(self, b):
            return list(b)
    monkeypatch.setattr(strips, "extract", lambda g, st: S())
    monkeypatch.setattr(detector, "run_strip",
                        lambda sess, im, th: [detector.Rescued((CLASSES.index("accid.flat"), 0.28, 5, 5, 8, 27))])
    d = detector.detect_page(np.zeros((100, 64), np.uint8), [object()], None)
    assert d[0]["cls"] == "accid.flat" and d[0]["unsure"] and d[0]["rescued"].startswith("pooled")


def test_decode_pooling_never_gives_a_natural():
    # on the tagged pages a pooled "natural" was a missed breve
    hm, wh, off = _maps()
    hm[CLASSES.index("accid.natural"), 12, 8] = 0.25
    hm[CLASSES.index("accid.flat"), 12, 8] = 0.1
    assert detector.decode(hm, wh, off, threshold=0.3) == []


def _staff_page(ledger=False):
    g = np.full((300, 400), 230, np.uint8)
    ys = [100, 118, 136, 154, 172]
    for y in ys:
        g[y, 20:380] = 50
    st = {"lines": [[(20, y), (380, y)] for y in ys], "x0": 20, "x1": 380}
    g[200:224, 200:220] = 60                       # a blob 1.6 spaces under the staff
    if ledger:
        g[190, 190:232] = 50                       # its ledger line (one space below)
    return g, st


def test_a_note_far_under_the_staff_without_a_ledger_line_is_dropped():
    # Iubilemus Octavus m157: a capital C of the text read as a semibreve g2
    for ledger, kept in ((False, False), (True, True)):
        g, st = _staff_page(ledger)
        dets = [{"cls": "note.minima", "score": 0.9, "box": [100, 110, 20, 70], "staff": 0},
                {"cls": "note.semibrevis", "score": 0.5, "box": [200, 200, 20, 24], "staff": 0},
                {"cls": "dot", "score": 0.5, "box": [300, 205, 5, 5], "staff": 0}]
        out = detector.drop_off_staff_notes([dict(d) for d in dets], g, [st])
        assert [d["cls"] for d in out].count("note.semibrevis") == (1 if kept else 0)
        assert any(d["cls"] == "dot" for d in out)        # only notes are checked
        if not kept:
            assert out[0]["off_staff"][0]["cls"] == "note.semibrevis"


def test_a_note_above_the_staff_with_its_ledger_line_is_kept():
    g, st = _staff_page()
    g[55:79, 100:120] = 60                         # well above the top line
    d = [{"cls": "note.semibrevis", "score": 0.5, "box": [100, 55, 20, 24], "staff": 0}]
    assert detector.drop_off_staff_notes([dict(x) for x in d], g, [st]) == []
    g[82, 90:132] = 50                             # ledger one space above
    assert len(detector.drop_off_staff_notes([dict(x) for x in d], g, [st])) == 1

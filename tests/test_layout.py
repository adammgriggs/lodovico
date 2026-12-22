"""Staff and layout detection: accuracy on hand-marked pages, and robustness on odd input."""
from __future__ import annotations

import json
import time

import numpy as np
import pytest
from PIL import Image

from conftest import FIXTURES
from lodovico import layout
from lodovico.evaluate import compare_page, evaluate_dir

GAB = FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg"


@pytest.fixture(scope="module")
def gab():
    return np.asarray(Image.open(GAB).convert("L"))


@pytest.fixture(scope="module")
def gab_result(gab):
    return layout.analyse(gab).to_dict()


# ---------------------------------------------------------------- accuracy

def test_accuracy_on_hand_marked_pages():
    rep = evaluate_dir(FIXTURES / "staffgt", FIXTURES)
    o = rep["overall"]
    assert o["true_staves"] >= 24 and o["pages"] >= 5        # ÖNB colour page plus the Frottole pages
    assert o["precision"] == 1.0 and o["recall"] == 1.0
    assert o["line_mae_px"] < 0.5                # measured 0.29 px
    assert o["within_quarter_space"] >= 0.995    # measured 1.0
    assert o["line_max_px"] < 4.5                # measured 3.88 px (ÖNB colour page, 1.33x larger)
    assert o["extent_iou"] > 0.985               # measured 0.996
    for p in rep["pages"]:
        if p["true_staves"]:
            assert p["spacing_err_px"] < 1.0


def test_onb_colour_page_same_staves_as_imslp_copy():
    """The ÖNB colour photograph of page 27 (the source of IMSLP's binarised copy)."""
    from PIL import Image
    g = np.asarray(Image.open(FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg").convert("L"))
    r = layout.analyse(g)
    assert len(r.staves) == 9 and len(r.systems) == 9
    assert 21 <= r.staff_space <= 23
    assert r.orientation.get("suggest") != 180 and not any("upside down" in w for w in r.warnings)
    meta = json.loads((FIXTURES / "onb" / "gabrieli_ss1597_c32.SOURCE.json").read_text(encoding="utf-8"))
    assert meta["commercial"] is None and "ÖNB" in meta["licence"] and "Austrian National Library" in meta["attribution"]


def test_gabrieli_staves(gab_result):
    r = gab_result
    assert len(r["staves"]) == 9 and len(r["systems"]) == 9
    assert 21 <= r["staff_space"] <= 23
    assert -0.5 <= r["skew_deg"] <= 0.5
    assert all(len(st["lines"]) == 5 for st in r["staves"])
    kinds = {x["kind"] for x in r["regions"]}
    assert {"music", "lyrics", "initial"} <= kinds
    ini = [x for x in r["regions"] if x["kind"] == "initial"]
    assert len(ini) == 1
    x, y, w, h = ini[0]["box"]
    assert 110 < x < 160 and 140 < y < 180 and 220 < w < 290 and 220 < h < 290   # the woodcut I


def test_evaluate_counts_misses_and_false_staves(gab_result):
    truth = json.loads((FIXTURES / "staffgt" / "gabrieli_ss1597_c32.json").read_text())
    det = dict(gab_result)
    det["staves"] = gab_result["staves"][1:] + [{"lines": [[(0, 5), (100, 5)]] * 5, "x0": 0, "x1": 100, "spacing": 15}]
    m = compare_page(det, truth)
    assert m["matched"] == 8 and m["recall"] == pytest.approx(8 / 9, abs=1e-4) and m["precision"] == pytest.approx(8 / 9, abs=1e-4)
    # one staff space too low: must not match
    shifted = [{**st, "lines": [[(x, y + 16.5) for x, y in ln] for ln in st["lines"]]} for st in gab_result["staves"]]
    assert compare_page({**gab_result, "staves": shifted}, truth)["matched"] == 0
    assert compare_page({"staves": []}, {"staves": []})["f1"] == 1.0


def _staff_bands(r):
    return [(st["x0"], st["x1"], min(y for _, y in st["lines"][0]), max(y for _, y in st["lines"][4]))
            for st in r["staves"]]


@pytest.mark.parametrize("name", ["frottole1-2r.jpg", "frottole1-13v.jpg", "frottole1-28v.jpg"])
def test_no_initial_made_of_music(name):
    """Clefs and notes at a staff start merged into one blob are not an initial (2r, 13v did this)."""
    r = layout.analyse(Image.open(FIXTURES / "bsb" / name)).to_dict()
    for reg in r["regions"]:
        if reg["kind"] != "initial":
            continue
        x, y, w, h = reg["box"]
        inside = 0
        for x0, x1, top, bot in _staff_bands(r):
            inside += max(0, min(x + w, x1) - max(x, x0 + 40)) * max(0, min(y + h, bot) - max(y, top))
        assert inside < 0.4 * w * h, (name, reg)


@pytest.mark.parametrize("name,boxes", [
    # the woodcut initials, hand-read from the page (x, y, w, h), at least half covered
    ("frottole1-2r.jpg", [(133, 102, 201, 201)]),
    ("frottole1-28v.jpg", [(227, 68, 249, 185)]),
])
def test_initials_overlapping_staff_starts(name, boxes):
    r = layout.analyse(Image.open(FIXTURES / "bsb" / name)).to_dict()
    ini = [x["box"] for x in r["regions"] if x["kind"] == "initial"]
    assert len(ini) == len(boxes)
    for b in boxes:
        assert any(_overlap(b, i) > 0.5 for i in ini), (b, ini)


def _overlap(a, b):
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy / float(a[2] * a[3])


@pytest.mark.parametrize("name,labels", [
    # sideways voice labels TENOR, ALTUS, BASSUS, hand-read from 3x crops (x, y, w, h)
    ("frottole1-13v.jpg", [(200, 231, 47, 175), (198, 525, 47, 170), (198, 695, 47, 200)]),
    ("frottole1-2r.jpg", [(135, 430, 45, 170), (135, 600, 45, 165), (135, 765, 45, 205)]),
    ("frottole1-28v.jpg", [(230, 537, 50, 163)]),
])
def test_sideways_voice_labels_one_box_each(name, labels):
    r = layout.analyse(Image.open(FIXTURES / "bsb" / name)).to_dict()
    side = [x["box"] for x in r["regions"] if x["kind"] == "text" and x["rotate"] in (90, 270)]
    for lb in labels:
        hits = [b for b in side if _overlap(lb, b) > 0.25]
        assert len(hits) == 1, (lb, hits)           # found, and as one region, not in pieces
        assert _overlap(lb, hits[0]) > 0.6, (lb, hits[0])
    # and they read downwards (a quarter turn clockwise), as printed
    assert {x["rotate"] for x in r["regions"] if x["kind"] == "text" and x["label"] == "voice label"
            and x["box"][3] > 100} == {90}


def test_no_staves_on_text_pages():
    for name in ("frottole1-1v.jpg",):
        r = layout.analyse(Image.open(FIXTURES / "bsb" / name))
        assert r.staves == [] and r.warnings


@pytest.mark.parametrize("name,n", [("frottole1-2r.jpg", 5), ("frottole1-13v.jpg", 5), ("frottole1-28v.jpg", 5)])
def test_bsb_pages(name, n):
    r = layout.analyse(Image.open(FIXTURES / "bsb" / name))
    assert len(r.staves) == n
    # no staff in the poem block at the bottom of 28v, no staves over text
    assert all(st.confidence > 0.6 for st in r.staves)


def test_bsb_fixture_provenance():
    meta = json.loads((FIXTURES / "bsb" / "SOURCE.json").read_text())
    assert meta["licence"] == "PDM-1.0" and "bsb00082307" in meta["manifest"]
    import hashlib
    for im in meta["images"]:
        assert hashlib.sha256((FIXTURES / "bsb" / im["file"]).read_bytes()).hexdigest() == im["sha256"]
        assert im["canvas"].startswith("https://api.digitale-sammlungen.de/")


# -------------------------------------------------------------- robustness

def _cases(g):
    rng = np.random.default_rng(1)
    return {
        "white": np.full((900, 700), 255, np.uint8), "black": np.zeros((900, 700), np.uint8),
        "noise": rng.integers(0, 256, (900, 700), dtype=np.uint8),
        "speckle": np.where(rng.random((900, 700)) < 0.02, 0, 255).astype(np.uint8),
        "tiny": np.zeros((5, 5), np.uint8), "one": np.zeros((1, 1), np.uint8), "line": np.zeros((2, 3000), np.uint8),
        "empty": np.zeros((0, 0), np.uint8),
        "rot90": np.ascontiguousarray(np.rot90(g)), "inverted": 255 - g,
        "rot12": np.asarray(Image.fromarray(g).rotate(12, expand=True, fillcolor=255)),
        "low_contrast": (g // 8 + 120).astype(np.uint8),
        "noisy": np.clip(g.astype(int) + rng.normal(0, 60, g.shape), 0, 255).astype(np.uint8),
        "float01": g.astype(np.float32) / 255, "nan": np.where(rng.random(g.shape) < 0.1, np.nan, g.astype(float)),
        "inf": np.where(rng.random(g.shape) < 0.01, np.inf, g.astype(float)),
        "bool": g > 128, "int64": g.astype(np.int64) * 1000, "rgba": np.dstack([g, g, g, np.full_like(g, 255)]),
        "stripes": np.tile(np.where((np.arange(900) % 9) < 2, 0, 255).astype(np.uint8)[:, None], (1, 700)),
        "checker": ((np.indices((700, 700)).sum(0) // 3) % 2 * 255).astype(np.uint8),
        "huge": np.asarray(Image.fromarray(g).resize((4000, 5333))),
        "half": np.asarray(Image.fromarray(g).resize((max(1, g.shape[1] // 2), max(1, g.shape[0] // 2)))),
    }


def test_never_crashes_and_stays_fast(gab):
    for name, arr in _cases(gab).items():
        t = time.monotonic()
        r = layout.analyse(arr, deadline_s=30)
        dt = time.monotonic() - t
        json.dumps(r.to_dict())                     # always serialisable
        assert dt < 10, (name, dt)
        assert len(r.regions) <= layout.MAX_REGIONS
        for st in r.staves:
            assert len(st.lines) == 5
        if name in ("white", "black", "tiny", "one", "line", "empty", "speckle"):
            assert not r.staves, name
        if name in ("inverted", "rot12", "low_contrast", "noisy", "float01", "inf", "bool", "int64",
                    "rgba", "huge", "half"):
            assert len(r.staves) == 9, name
        if name == "nan":
            assert isinstance(r.staves, list)
        if name == "rot90":
            assert not r.staves and "90 degrees" in r.warnings[0]
        if name == "rot12":
            assert 11 < r.skew_deg < 12.5 and "tilted" in r.warnings[0]


def test_deadline_is_enforced(gab):
    with pytest.raises(TimeoutError):
        layout.analyse(gab, deadline_s=0.0)


def test_results_map_back_to_page_coordinates(gab):
    big = np.asarray(Image.fromarray(gab).resize((gab.shape[1] * 4, gab.shape[0] * 4)))
    small = layout.analyse(gab).to_dict()
    large = layout.analyse(big).to_dict()          # scaled down internally, results scaled back
    assert large["width"] == big.shape[1]
    for a, b in zip(small["staves"], large["staves"]):
        assert abs(b["lines"][0][0][1] - 4 * a["lines"][0][0][1]) < 8


def test_overlay_renders(gab, gab_result):
    truth = json.loads((FIXTURES / "staffgt" / "gabrieli_ss1597_c32.json").read_text())
    im = layout.render_overlay(Image.fromarray(gab), gab_result, truth=truth, scale=0.5)
    assert im.size == (gab.shape[1] // 2, gab.shape[0] // 2)


# ------------------------------------------------------------------- fuzz
from hypothesis import HealthCheck, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402
from hypothesis.extra import numpy as hnp  # noqa: E402


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
@given(hnp.arrays(dtype=st.sampled_from([np.uint8, np.uint16, np.float32, np.float64, np.int32, bool]),
                  shape=hnp.array_shapes(min_dims=2, max_dims=3, min_side=1, max_side=160)))
def test_fuzz_any_array(arr):
    r = layout.analyse(arr, deadline_s=20)
    json.dumps(r.to_dict())


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.integers(0, 2**31 - 1), st.floats(-8, 8), st.integers(6, 40), st.integers(1, 6))
def test_fuzz_synthetic_staves(seed, angle, space, thick):
    """Random synthetic pages with ruled staves: right count, never more than drawn."""
    from PIL import ImageDraw
    rng = np.random.default_rng(seed)
    W, Hh = 1200, 1600
    im = Image.new("L", (W, Hh), 235)
    d = ImageDraw.Draw(im)
    n = int(min(6, (Hh - 200) // (space * 9)))
    for k in range(n):
        top = 100 + k * space * 9
        for i in range(5):
            y = top + i * space
            x = 80
            while x < W - 80:                       # broken lines, as in old prints
                seg = int(rng.integers(20, 80))
                d.line([(x, y), (min(W - 80, x + seg), y)], fill=20, width=thick)
                x += seg + int(rng.integers(0, 4))
        for _ in range(30):                          # note heads
            cx, cy = int(rng.integers(100, W - 100)), top + int(rng.integers(0, 4)) * space + space // 2
            d.ellipse([cx - space // 2, cy - space // 2, cx + space // 2, cy + space // 2], fill=20)
    im = im.rotate(angle, expand=True, fillcolor=235)
    r = layout.analyse(im, deadline_s=30)
    assert len(r.staves) <= n
    if thick < space / 2.5 and space >= 8:
        assert len(r.staves) == n, (n, len(r.staves), r.warnings)


def test_gabrieli_fixture_provenance():
    import hashlib
    meta = json.loads((FIXTURES / "onb/gabrieli_ss1597_c32.SOURCE.json").read_text())
    assert meta["licence"] == "reuse with credit (ÖNB); commercial use unconfirmed"
    assert hashlib.sha256(GAB.read_bytes()).hexdigest() == meta["sha256"]
    assert not (FIXTURES / "removed_page.png").exists()     # licence unknown: removed


@pytest.mark.parametrize("name,k,truth", [("frottole1-13v.jpg", 0, 262), ("frottole1-28v.jpg", 0, 292)])
def test_staff_start_under_a_woodcut(name, k, truth):
    """Staff 1 on these pages starts under a woodcut initial: the lines either side of it carry it through."""
    r = layout.analyse(Image.open(FIXTURES / "bsb" / name))
    st = sorted(r.staves, key=lambda s: s.lines[0][0][1])[k]
    assert abs(st.x0 - truth) <= 12, st.x0          # measured 260 and 282; before bridging 310 and 372


ORIENT_PAGES = ["onb/gabrieli_ss1597_c32.jpg", "bsb/frottole1-2r.jpg", "bsb/frottole1-13v.jpg", "bsb/frottole1-28v.jpg",
                "bsb/frottole1-1v.jpg"]


@pytest.mark.parametrize("name", ORIENT_PAGES)
def test_upside_down_suggested_never_applied(name):
    g = Image.open(FIXTURES / name).convert("L")
    up = layout.analyse(g)
    assert up.orientation.get("suggest") == 0 and not any("upside down" in w for w in up.warnings)
    down = layout.analyse(g.transpose(Image.Transpose.ROTATE_180))
    assert down.orientation.get("suggest") == 180
    assert any("upside down" in w for w in down.warnings)
    assert (down.width, down.height) == g.size      # reported, not turned


def _ruled_page(seed, angle, space, thick):
    from PIL import ImageDraw
    rng = np.random.default_rng(seed)
    W, Hh = 1200, 1600
    im = Image.new("L", (W, Hh), 235)
    d = ImageDraw.Draw(im)
    n = int(min(6, (Hh - 200) // (space * 9)))
    for k in range(n):
        top = 100 + k * space * 9
        for i in range(5):
            y, x = top + i * space, 80
            while x < W - 80:
                seg = int(rng.integers(20, 80))
                d.line([(x, y), (min(W - 80, x + seg), y)], fill=20, width=thick)
                x += seg + int(rng.integers(0, 4))
    return im.rotate(angle, expand=True, fillcolor=235), n


@pytest.mark.parametrize("angle,space", [(1.0625, 22), (1.0, 30), (-1.06, 22), (0.7, 35)])
def test_one_pixel_lines_slightly_tilted(angle, space):
    """Found by the fuzz test: one-pixel lines tilted about a degree are staircases whose steps
    are shorter than the line filter, so no staff was found at all."""
    im, n = _ruled_page(0, angle, space, 1)
    r = layout.analyse(im, deadline_s=30)
    assert len(r.staves) == n, (len(r.staves), r.warnings)


def test_extreme_values_no_numpy_warnings():
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for arr in (np.array([[1.7e308, -1.7e308] * 80] * 80), np.array([[3.4e38, -3.4e38] * 80] * 80, np.float32),
                    np.array([[np.inf, -np.inf, 0] * 60] * 80)):
            json.dumps(layout.analyse(arr).to_dict())


@pytest.mark.parametrize("name", ORIENT_PAGES)
def test_orientation_never_wrong_at_lower_resolutions(name):
    """At 85, 70 and 50 % size the answer may be 'unsure', but never the wrong way round."""
    g = Image.open(FIXTURES / name).convert("L")
    for f in (0.85, 0.7, 0.5):
        im = g.resize((int(g.width * f), int(g.height * f)), Image.LANCZOS)
        for rot in (0, 180):
            o = layout.analyse(im.transpose(Image.Transpose.ROTATE_180) if rot else im).orientation
            assert o.get("suggest") in (None, rot), (f, rot, o)


def test_text_cue_ignores_staff_lines_and_columns():
    """Frottole 28v: lyrics touch the staff below, and the verse under the music stands in four
    columns whose baselines differ. Both used to turn the text cue the wrong way."""
    g = Image.open(FIXTURES / "bsb" / "frottole1-28v.jpg").convert("L")
    up = layout.analyse(g).orientation
    down = layout.analyse(g.transpose(Image.Transpose.ROTATE_180)).orientation
    assert up["text"] > 0.05 and down["text"] < -0.05 and up["text_lines"] >= 10, (up, down)   # was -0.36 and +0.36

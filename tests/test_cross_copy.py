"""tools/cross_copy.py: the 'same photograph?' reading, checked on made-up pairs (no network)."""
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cross_copy", ROOT / "tools" / "cross_copy.py")
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)


@pytest.fixture(scope="module")
def page():
    g = cv2.imread(str(ROOT / "tests" / "fixtures" / "onb/gabrieli_ss1597_c32.jpg"), cv2.IMREAD_GRAYSCALE)
    big = cv2.resize(g, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)    # stands in for the 600 dpi page
    return np.where(big < 140, 0, 255).astype(np.uint8)


def _other(page, warp_px=0.0):
    """A second 'scan': smaller, grey, a little turned and, if asked, with the paper bent."""
    h, w = page.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    mx = xx + warp_px * np.sin(yy / h * np.pi * 2) * np.sin(xx / w * np.pi)
    my = yy + warp_px * np.sin(xx / w * np.pi * 1.5)
    bent = cv2.remap(page, mx, my, cv2.INTER_LINEAR, borderValue=255)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), 0.4, 0.5)
    M[:, 2] -= (w / 4, h / 4)                    # keep the whole page in the half-size frame
    small = cv2.warpAffine(bent, M, (w // 2, h // 2), borderValue=255)
    return cv2.GaussianBlur(small, (3, 3), 0)


def test_same_photograph(page):
    r = cc.compare(page, _other(page))
    assert cc.reading(r).startswith("same photograph"), r
    assert r["other_dpi_estimate"] == pytest.approx(300, abs=10)


def test_a_bent_rephotograph_is_not_the_same_photograph(page):
    r = cc.compare(page, _other(page, warp_px=14))        # 14 px at "600 dpi": 7 px in the other image
    assert not cc.reading(r).startswith("same photograph"), r
    assert r["residual_shift_other_px"]["max_abs"] > 1.5


def test_recorded_finding_is_consistent():
    rec = json.loads((ROOT / "docs" / "cross_copy_gabrieli_1597.json").read_text())
    assert [(r["pdf_page"], r["canvas"]) for r in rec] == [(27, 32), (31, 36)]
    assert all(r["reading"].startswith("same photograph") for r in rec)

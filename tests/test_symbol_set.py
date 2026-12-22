"""The small hand-tagged symbol set (tests/fixtures/symbols/) and its frozen evaluation split."""
from __future__ import annotations

import hashlib
import json

import pytest
from PIL import Image

from conftest import FIXTURES
from lodovico.vocab import SYMBOL_CLASSES

D = FIXTURES / "symbols"
DATA = json.loads((D / "symbols.json").read_text(encoding="utf-8"))
SPLIT = json.loads((D / "SPLIT.json").read_text(encoding="utf-8"))
ALLOWED = {"PDM-1.0", "reuse with credit (ÖNB); commercial use unconfirmed"}


def _digest(pages):
    h = hashlib.sha256()
    for p in sorted(pages):
        h.update(p.encode())
        h.update(json.dumps(DATA["pages"][p]["symbols"], sort_keys=True).encode())
    return h.hexdigest()


def test_split_is_frozen():
    ev, tr = set(SPLIT["eval"]), set(SPLIT["train"])
    assert not ev & tr and ev | tr == set(DATA["pages"])
    assert SPLIT["eval"] == ["bsb/frottole1-28v.jpg", "onb/gabrieli_ss1597_c32.jpg"]
    # changing an eval symbol needs a note in CHANGES and a new checksum
    assert _digest(SPLIT["eval"]) == SPLIT["eval_sha256"]


def test_only_public_domain_pages():
    for page, v in DATA["pages"].items():
        assert v["licence"] in ALLOWED, page
        assert (FIXTURES / page).is_file()
        assert "private fixtures" not in page and "removed_page" not in page


@pytest.mark.parametrize("page", sorted(DATA["pages"]))
def test_symbols_are_valid_and_on_their_staves(page):
    v = DATA["pages"][page]
    W, H = Image.open(FIXTURES / page).size
    gt = json.loads((FIXTURES / "staffgt" / (page.split("/")[-1].rsplit(".", 1)[0] + ".json")).read_text())
    S = float(gt.get("staff_space", 16))
    bands = []
    for k in v["staves"]:
        st = gt["staves"][k - 1]
        bands.append((st["x0"] - S, st["x1"] + S, min(p[1] for p in st["lines"][0]) - 4 * S,
                      max(p[1] for p in st["lines"][4]) + 4 * S))
    seen = set()
    for s in v["symbols"]:
        assert s["cls"] in SYMBOL_CLASSES
        x, y, w, h = s["box"]
        assert w >= 3 and h >= 3 and x >= 0 and y >= 0 and x + w <= W and y + h <= H
        assert w <= 6 * S and h <= 8 * S                      # one symbol, not a group
        cx, cy = x + w / 2, y + h / 2
        assert any(a <= cx <= b and c <= cy <= d for a, b, c, d in bands), (page, s)
        assert tuple(s["box"]) not in seen
        seen.add(tuple(s["box"]))


def test_set_has_the_main_classes():
    classes = {s["cls"] for v in DATA["pages"].values() for s in v["symbols"]}
    for c in ("note.minima", "note.semiminima", "note.semibrevis", "note.brevis", "note.longa", "clef.C", "dot",
              "custos", "barLine.double", "accid.flat", "accid.sharp", "mensur.C.slash"):
        assert c in classes, c
    eval_n = sum(len(DATA["pages"][p]["symbols"]) for p in SPLIT["eval"])
    assert eval_n >= 70


def test_refined_boxes_come_from_hand_json(tmp_path):
    import subprocess
    import sys
    out = tmp_path / "r.json"
    root = FIXTURES.parent.parent
    subprocess.run([sys.executable, str(root / "tools" / "refine_symbol_boxes.py"), str(D / "hand.json"),
                    str(FIXTURES), str(out)], check=True, capture_output=True, timeout=300)
    ref = json.loads(out.read_text())
    for page, v in DATA["pages"].items():
        assert [s["box"] for s in ref["pages"][page]["symbols"]] == [s["box"] for s in v["symbols"]]
        assert [s["cls"] for s in ref["pages"][page]["symbols"]] == [s["cls"] for s in v["symbols"]]

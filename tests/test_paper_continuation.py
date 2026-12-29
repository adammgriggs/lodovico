"""Check optional real-paper textures without needing downloaded facsimile scans."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "symbols"), str(ROOT / "src")]
import synth  # noqa: E402
import train_ctc  # noqa: E402


def test_paper_cache_and_optional_texture(tmp_path):
    """Cache blank paper, preserve labels, and reject pages covered with ink."""
    source = tmp_path / "pages"
    (source / "book").mkdir(parents=True)
    rng = np.random.default_rng(0)
    page = np.clip(rng.normal(225, 3, (400, 900)), 0, 255).astype(np.uint8)
    page[180:220, 100:800] = 30
    cv2.imwrite(str(source / "book" / "page.png"), page)
    cache = tmp_path / "cache"
    assert synth.build_paper_cache(source, cache, count=4, workers=1) == 4
    records = json.loads((cache / synth.PAPER_INDEX).read_text())["crops"]
    assert all(r["dark_fraction"] <= 0.03 for r in records)

    choices = [synth.use_paper(seed, cache) for seed in range(1000)]
    assert 0.55 < sum(choices) / len(choices) < 0.65
    textured = choices.index(True)
    plain = choices.index(False)
    for seed in (textured, plain):
        original = synth.make_labelled(seed, 256, age=False, varied=True)
        result = synth.make_labelled(seed, 256, age=False, varied=True, paper_dir=cache)
        assert original[1:] == result[1:]
        assert np.array_equal(original[0], result[0]) == (seed == plain)

    batch = train_ctc.SyntheticBatches(2, 2, 256, 0, paper_dir=cache)[0]
    assert len(batch) == 2

    cv2.imwrite(str(source / "book" / "page.png"), np.zeros((400, 900), np.uint8))
    crops, _ = synth._cut_paper_page((str(source / "book" / "page.png"), "book/page.png", 1, 0))
    assert not crops

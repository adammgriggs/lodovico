"""Synthetic staves used to retrain the whole-staff reader."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

from lodovico.symbols.agnostic import parse_token, token_for
from lodovico.symbols.classes import CLASSES

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "symbols"))
synth = pytest.importorskip("synth")


def test_colored_breve_is_in_the_alphabet_and_can_be_drawn():
    assert "note.brevis.colored" in CLASSES
    assert token_for("note.brevis.colored", 4) == "note.brevis.colored@4"
    img, boxes, tokens = synth.make_labelled(21, 256, age=False, focus="colored_breve")
    assert img.shape[0] == 100
    assert any(t.startswith("note.brevis.colored@") for t in tokens)
    for tok in tokens:
        assert parse_token(tok) is not None


def test_fusa_and_minim_are_both_drawn():
    _img, _boxes, tokens = synth.make_labelled(22, 256, age=False, focus="fusa")
    kinds = {parse_token(t)[0] for t in tokens if parse_token(t)}
    assert "note.fusa" in kinds
    assert "note.minima" in kinds


def test_rest_runs_and_contrast_appear():
    _img, _boxes, tokens = synth.make_labelled(23, 256, age=False, focus="rests")
    rests = [t for t in tokens if t.startswith("rest.")]
    assert len(rests) >= 3


def test_breve_and_sharp_hard_negatives():
    _img, _boxes, tokens = synth.make_labelled(24, 320, age=False, focus="breve_sharp")
    kinds = [parse_token(t)[0] for t in tokens if parse_token(t)]
    assert "note.brevis" in kinds
    assert "accid.sharp" in kinds
    # the pair sits next to itself at least once
    pairs = list(zip(kinds, kinds[1:]))
    assert ("note.brevis", "accid.sharp") in pairs or ("accid.sharp", "note.brevis") in pairs


def test_ordinary_strip_still_matches_its_boxes():
    img, boxes, tokens = synth.make_labelled(3, 320, age=False)
    assert img.dtype == np.uint8 and tokens and len(tokens) == len(boxes)

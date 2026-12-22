"""The whole-staff reader: agnostic tokens, the semantic step, and the ONNX file."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

from lodovico.symbols import agnostic, ctc, semantic
from lodovico.symbols.classes import CLASSES
from lodovico.symbols.detector import ModelError
from lodovico.symbols.numpy_onnx import NumpySession

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "symbols"))
MODEL = ctc.MODEL_DIR / "staff-ctc-1.onnx"


def test_vocabulary_is_shape_plus_position_and_stable():
    assert agnostic.BLANK == 0
    assert agnostic.token_at(0) is None
    assert agnostic.class_index("note.minima@0") == 1 or agnostic.VOCAB[0].startswith("note.")
    tok = agnostic.token_for("note.minima", 6)
    assert tok == "note.minima@6"
    assert agnostic.parse_token(tok) == ("note.minima", 6)
    assert agnostic.token_for("barLine", 4) == "barLine"
    assert agnostic.parse_token("barLine") == ("barLine", None)
    assert agnostic.token_for("not.a.class", 1) is None
    assert agnostic.parse_token("note.minima@99") is None
    # every detector class is either positioned or bare, and the blank is extra
    assert agnostic.N_CLASSES == len(agnostic.VOCAB) + 1
    positioned = [c for c in CLASSES if agnostic.takes_position(c)]
    bare = [c for c in CLASSES if not agnostic.takes_position(c)]
    assert len(agnostic.VOCAB) == len(positioned) * (agnostic.POS_HI - agnostic.POS_LO + 1) + len(bare)


def test_labelled_synthetic_strips_name_the_drawn_position():
    synth = pytest.importorskip("synth")
    img, boxes, tokens = synth.make_labelled(3, 320, age=False)
    again = synth.make_labelled(3, 320, age=False)
    assert img.shape == (100, 320) and np.array_equal(img, again[0]) and tokens == again[2]
    assert tokens and len(tokens) == len(boxes)
    for tok in tokens:
        assert agnostic.parse_token(tok) is not None


def test_semantic_step_uses_the_existing_pitch_and_rhythm_rules():
    # C clef on the middle line (position 4), then a semibreve on the bottom line, in C.
    spans = [
        {"token": "clef.C@4", "t0": 2, "t1": 4, "score": 0.9},
        {"token": "mensur.C", "t0": 8, "t1": 10, "score": 0.8},
        {"token": "note.semibrevis@0", "t0": 14, "t1": 16, "score": 0.95},
    ]
    symbols = semantic.symbols_from_spans(spans, strip_width=200)
    assert [s["cls"] for s in symbols] == ["clef.C", "mensur.C", "note.semibrevis"]
    assert symbols[0]["pos"] == 4 and symbols[2]["pos"] == 0
    read = semantic.interpret_staff(symbols)
    notes = [it for it in read["pitches"]["items"] if str(it["cls"]).startswith("note.")]
    assert notes and notes[0]["pname"] == "f" and notes[0]["oct"] == 3  # bottom line, C clef on the middle line
    assert notes[0]["how"] == "agnostic"
    assert read["rhythm"]["entries"][0]["species"] == "S"
    assert read["rhythm"]["entries"][0]["minims"] == "2"


def test_semantic_step_ignores_a_rest_position_for_pitch():
    """A rest token names where the rest was drawn. That must not become a pitch,
    and the rest stays a minim."""
    spans = [
        {"token": "clef.C@0", "t0": 2, "t1": 4, "score": 0.9},
        {"token": "rest.minima@12", "t0": 8, "t1": 10, "score": 0.9},
        {"token": "note.semibrevis@0", "t0": 14, "t1": 16, "score": 0.95},
    ]
    symbols = semantic.symbols_from_spans(spans, strip_width=200)
    assert symbols[1]["pos"] == 12 and symbols[1]["cls"] == "rest.minima"
    read = semantic.interpret_staff(symbols)
    notes = [it for it in read["pitches"]["items"] if str(it["cls"]).startswith("note.")]
    rests = [it for it in read["pitches"]["items"] if str(it["cls"]).startswith("rest.")]
    assert notes and notes[0]["pname"] == "c" and notes[0]["oct"] == 4
    assert notes[0]["how"] == "agnostic"
    assert rests and "pname" not in rests[0]
    assert rests[0]["how"] not in ("user", "agnostic")
    species = [e["species"] for e in read["rhythm"]["entries"]]
    assert species == ["M", "S"]


def test_greedy_decode_collapses_repeats_and_keeps_a_repeated_note():
    # blank, then minima@4 twice with a blank between, so CTC keeps both
    v = agnostic.N_CLASSES
    a = agnostic.class_index("note.minima@4")
    logits = np.full((6, v), -8.0, np.float32)
    logits[0, 0] = 5
    logits[1, a] = 5
    logits[2, a] = 5
    logits[3, 0] = 5
    logits[4, a] = 4
    logits[5, 0] = 5
    spans = ctc.greedy_decode(logits, floor=0.2)
    assert [s["token"] for s in spans] == ["note.minima@4", "note.minima@4"]


def test_prepare_refuses_bad_pictures():
    with pytest.raises(ModelError):
        ctc.prepare_strip(np.zeros((2, 2), np.uint8))
    with pytest.raises(ModelError):
        ctc.prepare_strip(np.zeros((10, 10, 10), np.uint8))
    with pytest.raises(ModelError):
        ctc.prepare_strip(np.full((100, 5000), 255, np.uint8))
    x = ctc.prepare_strip(np.full((100, 30), 255, np.uint8))
    assert x.shape[0:3] == (1, 1, 64) and x.shape[3] % 4 == 0
    assert float(x.max()) == 0.0  # white paper is no ink


def test_staff_reader_matches_onnxruntime():
    ort = pytest.importorskip("onnxruntime")
    if not MODEL.is_file():
        pytest.skip("staff-ctc-1 is not installed")
    data = MODEL.read_bytes()
    ref = ort.InferenceSession(data, providers=["CPUExecutionProvider"])
    mine = NumpySession(data)
    rng = np.random.RandomState(0)
    for w in (16, 64, 200):
        x = rng.rand(1, 1, 64, w).astype(np.float32)
        a = ref.run(None, {"strip": x})
        b = mine.run(None, {"strip": x})
        assert len(a) == len(b)
        for left, right in zip(a, b):
            assert left.shape == right.shape
            assert float(np.abs(left - right).max()) < 1e-5


def test_blank_and_ink_strips_do_not_crash():
    if not MODEL.is_file():
        pytest.skip("staff-ctc-1 is not installed")
    sess, card = ctc.load()
    assert card["sha256"]
    for img in (np.full((100, 128), 255, np.uint8), np.zeros((100, 128), np.uint8)):
        found = ctc.read_strip(sess, img, floor=0.2)
        assert isinstance(found, list)

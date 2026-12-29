"""Tests for the staff reader that predicts shapes and positions separately.

These tests build small examples to check encoding, alignment, decoding and
export. They do not need real scans and do not start a full training run.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

from lodovico.symbols import agnostic, ctc, learn
from lodovico.symbols.numpy_onnx import NumpySession

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "symbols"))


def test_split_encoding_keeps_the_existing_token_strings():
    tokens = ["note.minima@-4", "barLine", "accid.natural@12", "mensur.C"]
    shapes, positions = agnostic.encode_tokens(tokens)
    assert [agnostic.SHAPES[i - 1] for i in shapes] == [
        "note.minima", "barLine", "accid.natural", "mensur.C"]
    assert positions == [0, agnostic.IGNORE_POSITION, 16, agnostic.IGNORE_POSITION]
    with pytest.raises(ValueError):
        agnostic.encode_tokens(["unknown@2"])


def test_decoding_uses_the_most_certain_frame_of_each_sign():
    sh = np.full((8, agnostic.N_SHAPE_CLASSES), -10.0, np.float32)
    ps = np.full((8, agnostic.N_POSITIONS), -10.0, np.float32)
    shapes, _ = agnostic.encode_tokens(["note.minima@0", "barLine"])
    for t, c in enumerate([shapes[0], shapes[0], shapes[0], 0, shapes[0], shapes[1], 0, 0]):
        sh[t, c] = 5.0
    sh[1, shapes[0]] = 8.0
    for t, pos in enumerate([1, 6, 2, 0, 9, 3, 0, 0]):
        ps[t, pos - agnostic.POS_LO] = 5.0
    spans = ctc.decode_two_heads(sh, ps)
    assert [s["token"] for s in spans] == ["note.minima@6", "note.minima@9", "barLine"]
    assert (spans[0]["t0"], spans[0]["t1"]) == (0, 2)


def test_forced_alignment_and_loss_ignore_bare_signs_and_padding():
    torch = pytest.importorskip("torch")
    from lodovico.symbols import crnn_torch as C

    target = agnostic.encode_tokens(["note.minima@3", "barLine", "note.brevis@8"])
    second = agnostic.encode_tokens(["note.minima@5", "note.minima@5"])
    logits = torch.full((8, 2, agnostic.N_SHAPE_CLASSES), -8.0)
    logits[:, :, 0] = 8.0
    for t, c in [(1, target[0][0]), (3, target[0][1]), (5, target[0][2])]:
        logits[t, 0] = -8.0
        logits[t, 0, c] = 8.0
    for t in (1, 3):
        logits[t, 1] = -8.0
        logits[t, 1, second[0][0]] = 8.0
    # The second strip ends at frame 6. A strong sign in its padding must not
    # change the alignment of its actual picture.
    logits[7, 1] = -8.0
    logits[7, 1, 0] = 8.0
    logits.requires_grad_()
    aligned = C.forced_positions(logits, [target, second], [8, 6])
    x = agnostic.IGNORE_POSITION
    assert aligned[:, 0].tolist() == [x, 7, x, x, x, 12, x, x]
    assert aligned[:, 1].tolist() == [x, 9, x, 9, x, x, x, x]
    assert not aligned.requires_grad

    torch.manual_seed(0)
    net = C.build()
    loss = C.training_loss(net, [np.zeros((1, 1, 64, 64), np.float32),
                                 np.zeros((1, 1, 64, 48), np.float32)], [target, second])
    assert loss is not None and bool(torch.isfinite(loss))
    loss.backward()
    assert net.shape_head.weight.grad is not None
    assert float(net.pos_head.weight.grad.abs().sum()) > 0

    bare = agnostic.encode_tokens(["barLine", "mensur.C"])
    net.zero_grad()
    bare_loss = C.training_loss(net, [np.zeros((1, 1, 64, 64), np.float32)], [bare])
    assert bare_loss is not None and bool(torch.isfinite(bare_loss))
    assert C.training_loss(net, [np.zeros((1, 1, 64, 4), np.float32)], [target]) is None


def test_two_head_export_matches_pytorch_and_available_runtimes():
    torch = pytest.importorskip("torch")
    onnx = pytest.importorskip("onnx")
    from lodovico.symbols import crnn_torch as C
    import synth

    torch.manual_seed(1)
    net = C.build()
    data = C.export_onnx(net)
    graph = onnx.load_from_string(data).graph
    assert [o.name for o in graph.output] == ["shape_logits", "pos_logits"]
    assert {n.op_type for n in graph.node} <= {
        "Conv", "Relu", "Squeeze", "Transpose", "GRU", "Reshape", "Gemm"}
    assert sum(n.op_type == "GRU" for n in graph.node) == 2

    img, _boxes, _tokens = synth.make_labelled(7, 128, age=False, varied=True)
    x = ctc.prepare_strip(img)
    mine = NumpySession(data).run(None, {"strip": x})
    with torch.no_grad():
        expected = [v[:, 0, :].numpy() for v in net(torch.from_numpy(x))]
    for a, b in zip(mine, expected):
        np.testing.assert_allclose(a, b, atol=2e-4, rtol=2e-4)
    # ONNX Runtime is optional in the installed application. When it is present,
    # both output layers are compared with Lodovico's built-in runner.
    try:
        import onnxruntime as ort
    except ImportError:
        ort = None
    if ort is not None:
        ref = ort.InferenceSession(data, providers=["CPUExecutionProvider"]).run(None, {"strip": x})
        assert len(ref) == len(mine)
        for a, b in zip(ref, mine):
            np.testing.assert_allclose(a, b, atol=2e-4, rtol=2e-4)


def test_varied_synthetic_drawings_include_period_accidentals():
    import period
    import synth

    found = set()
    for seed in range(12):
        img, boxes, tokens = synth.make_labelled(seed, 512, age=bool(seed % 2), varied=True)
        assert len(boxes) == len(tokens)
        assert all(agnostic.parse_token(t) is not None for t in tokens)
        found.update(t.split("@")[0] for t in tokens)
    assert set(period.ACCID) <= found
    mask = period.period_mask("accid.natural", 20, np.random.default_rng(0), historical=True)
    assert mask is not None and mask.shape[0] > 3 * 20
    modern = period.period_mask("accid.natural", 20, np.random.default_rng(0))
    assert mask.shape != modern.shape


def test_fresh_batches_and_validation_use_separate_seeds():
    import train_ctc

    data = train_ctc.SyntheticBatches(2, 2, 128, seed=0)
    first = data[0]
    again = data[0]
    other = data[1]
    assert np.array_equal(first[0][0], again[0][0])
    assert not np.array_equal(first[0][0], other[0][0])
    assert train_ctc.TRAIN_SEED + train_ctc.TRAIN_RANGE < train_ctc.VAL_SEED


def test_adaptation_saves_a_readable_two_head_network():
    torch = pytest.importorskip("torch")
    pytest.importorskip("onnx")
    from lodovico.symbols import crnn_torch as C

    folder = ctc.MODEL_DIR
    replay = json.loads((folder / "staff-ctc-replay.json").read_text())["tokens"]
    torch.manual_seed(2)
    result = learn.tune_worker(
        emit=lambda *_: None, examples=[], init_pt=C.save_bytes(C.build()), steps=1, seed=1,
        replay_npz=(folder / "staff-ctc-replay.npz").read_bytes(), replay_tokens=replay)
    assert result["loss"] is not None
    net = C.load_bytes(result["pt"])
    assert net.pos_head.out_features == agnostic.N_POSITIONS
    out = NumpySession(result["onnx"]).run(None, {"strip": np.zeros((1, 1, 64, 32), np.float32)})
    assert [o.shape[1] for o in out] == [agnostic.N_SHAPE_CLASSES, agnostic.N_POSITIONS]

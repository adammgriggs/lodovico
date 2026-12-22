"""The NumPy fallback for the symbol model (used when ONNX Runtime has no package, e.g. on the
newest Python). It must agree with ONNX Runtime and refuse bad files politely."""
from __future__ import annotations

import numpy as np
import pytest

from lodovico.symbols import detector
from lodovico.symbols.numpy_onnx import NumpySession, OnnxError

MODEL = detector.MODEL_DIR / "symbols-1.onnx"


def _strip(w, seed=0):
    return np.random.RandomState(seed).rand(1, 1, 112, w).astype(np.float32)


def test_agrees_with_onnxruntime():
    ort = pytest.importorskip("onnxruntime")
    data = MODEL.read_bytes()
    ref = ort.InferenceSession(data, providers=["CPUExecutionProvider"])
    mine = NumpySession(data)
    for w in (16, 96, 400):
        x = _strip(w, w)
        for a, b in zip(ref.run(None, {"strip": x}), mine.run(None, {"strip": x})):
            assert a.shape == b.shape
            assert float(np.abs(a - b).max()) < 1e-4


def test_forced_fallback_loads_and_runs(monkeypatch):
    monkeypatch.setenv("LODOVICO_NO_ONNXRUNTIME", "1")
    sess, _ = detector.load()
    assert isinstance(sess, NumpySession)
    hm, wh, off = sess.run(None, {"strip": detector.prepare(np.full((100, 64), 255, np.uint8))})
    assert np.isfinite(hm).all() and hm.shape[1] > 5 and wh.shape[1] == 2 and off.shape[1] == 2


@pytest.mark.parametrize("cut", [0, 1, 10, 500, 100_000])
def test_damaged_files_are_refused_not_crashed(cut):
    data = MODEL.read_bytes()
    with pytest.raises(OnnxError):
        NumpySession(data[:cut])


def test_garbage_is_refused():
    for blob in (b"", b"\xff" * 64, bytes(range(256)) * 4, b"\x3a\x05hello"):
        with pytest.raises(OnnxError):
            NumpySession(blob)

"""The ONNX runner prefers onnxruntime and falls back to NumPy."""
from pathlib import Path

import numpy as np
import pytest

from lodovico.symbols.detector import MODEL_DIR, prepare
from lodovico.symbols.runner import open_session, runtime_name


def test_runner_loads_the_packaged_symbol_model():
    data = (MODEL_DIR / "symbols-1.onnx").read_bytes()
    sess = open_session(data, threads=1)
    strip = prepare(np.full((100, 64), 255, np.uint8))
    out = sess.run(None, {"strip": strip})
    assert out and np.all(np.isfinite(out[0]))
    assert runtime_name(sess) in ("onnxruntime", "numpy")


def test_numpy_fallback_when_forced(monkeypatch):
    monkeypatch.setenv("LODOVICO_NO_ONNXRUNTIME", "1")
    data = (MODEL_DIR / "symbols-1.onnx").read_bytes()
    sess = open_session(data, threads=1)
    assert runtime_name(sess) == "numpy"
    strip = prepare(np.full((100, 64), 255, np.uint8))
    out = sess.run(None, {"strip": strip})
    assert np.all(np.isfinite(out[0]))

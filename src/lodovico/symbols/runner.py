"""One door for running an ONNX model on the CPU.

A musician can think of this file as the person who plays the trained reader.
If the faster official player (ONNX Runtime) is installed, it is used. If it
is not — for example on a brand-new Python — Lodovico's own NumPy player
reads the same model file and gives the same answers.


Lodovico ships a small NumPy runner so a new Python can still read music
before ONNX Runtime has a package for it. When ``onnxruntime`` is installed,
this module uses it. When it is missing or fails to load, the NumPy runner
takes over and gives the same answers, a little more slowly.

Set ``LODOVICO_NO_ONNXRUNTIME=1`` to force the NumPy runner (used by tests).
"""
from __future__ import annotations

import os
from typing import Any

from .numpy_onnx import NumpySession, OnnxError


def runtime_name(session: Any) -> str:
    """A short name for logs and the install check."""
    mod = type(session).__module__ or ""
    if mod.endswith("numpy_onnx"):
        return "numpy"
    return "onnxruntime"


def open_session(data: bytes, threads: int = 2):
    """Load ONNX bytes. Prefer ONNX Runtime; fall back to the NumPy runner."""
    threads = max(1, int(threads or 1))
    force_numpy = os.environ.get("LODOVICO_NO_ONNXRUNTIME", "") in ("1", "true", "yes")
    if not force_numpy:
        try:
            import onnxruntime as ort
        except Exception:  # noqa: BLE001 - missing, or a broken library: use NumPy
            ort = None
        if ort is not None:
            so = ort.SessionOptions()
            so.intra_op_num_threads = threads
            so.inter_op_num_threads = 1
            so.log_severity_level = 3
            try:
                return ort.InferenceSession(data, sess_options=so, providers=["CPUExecutionProvider"])
            except Exception:  # noqa: BLE001 - fall through to the built-in runner
                pass
    try:
        return NumpySession(data)
    except OnnxError:
        raise

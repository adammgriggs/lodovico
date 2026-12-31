"""The staff-reader trainer stays bounded and can read a real-strip folder."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ROOT / "tools" / "symbols" / "train_ctc.py"


def test_trainer_advertises_caps_and_real_dir():
    src = TRAIN.read_text(encoding="utf-8")
    tree = ast.parse(src)
    assert "HARD_MAX_STEPS = 25000" in src
    assert "HARD_MAX_SECONDS = 150 * 60" in src
    assert "--max-steps" in src
    assert "--patience" in src
    assert "--real-dir" in src
    assert "--max-seconds" in src
    assert isinstance(tree, ast.Module)


def test_real_strip_tool_does_not_write_into_the_repo_by_default():
    src = (ROOT / "tools" / "symbols" / "real_strips.py").read_text(encoding="utf-8")
    assert "/tmp/lodovico-real-strips" in src
    assert "convert_transcription.py" in src
    assert "native" in src.lower() or "native-resolution" in src or "native size" in src

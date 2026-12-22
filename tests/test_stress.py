"""Stress tests (moderate sizes). Run with:  pytest -m stress
For the full-size run with a printed report:  python tools/stress_report.py
"""
import sys

import pytest

pytestmark = pytest.mark.stress

# Importing the helper pulls in the Unix ``resource`` module. Pytest still
# imports this file when those tests are deselected, so on Windows the import
# has to stop here or the whole suite fails to start.
if sys.platform == "win32":
    pytest.skip("These checks need Unix process limits, which Windows does not have.", allow_module_level=True)

import stress_lib as S


def test_mutation_fuzz(tmp_path):
    r = S.mutation_fuzz(tmp_path / "fz", per_seed=40)
    assert r["unexpected"] == 0


def test_large_inputs(tmp_path):
    S.large_inputs(tmp_path / "large", big_side=(8000, 6000))


def test_many_pages(tmp_path):
    S.many_pages(tmp_path / "many", pdf_pages=200, tiff_frames=100, over_limit=5001)


def test_concurrency(tmp_path):
    S.concurrency(tmp_path / "c", procs=6, per_proc=10, import_procs=2)


def test_kill_mid_save(tmp_path):
    S.kill_mid_save(tmp_path / "k", kills=15)


def test_storage_failures(tmp_path):
    S.storage_failures(tmp_path / "s")


def test_odd_paths(tmp_path):
    S.odd_paths(tmp_path / "o")


def test_limits(tmp_path):
    S.limits(tmp_path / "l")


def test_web_service(tmp_path):
    r = S.web_service(tmp_path / "web", big_side=(6000, 4000), threads=8, seconds=8)
    assert r["regions_kept"] >= 0 and r["tiles"] > 50


def test_layout_detection(tmp_path):
    S.layout_detection(tmp_path / "ld", big_side=(4500, 6000), kills=3)

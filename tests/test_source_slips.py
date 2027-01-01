"""Privately supplied source-error cases (files kept outside git; skipped when absent)."""
import hashlib
import json
import os
from pathlib import Path

import pytest

HERE = Path(__file__).parent / "fixtures" / "source_slips"
CASES = sorted(p for p in HERE.iterdir() if (p / "expected.json").is_file())


def _locate(spec):
    d = os.environ.get(spec["env"])
    if not d:
        return None
    p = Path(d) / spec["name"]
    return p if p.is_file() else None


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_expected_note_is_consistent(case):
    exp = json.loads((case / "expected.json").read_text())
    c = exp["case"]
    assert exp["file"]["committed"] is False and "private" in exp["file"]["licence"]
    n = len(c["printed"]["pitches"])
    for alt in [c["accepted"], *c["rejected"]]:
        assert len(alt["pitches"]) == n
        a, b = alt["span"]
        changed = [i + 1 for i in range(n) if alt["pitches"][i] != c["printed"]["pitches"][i]]
        assert changed == list(range(a, b + 1)), (alt, changed)
    assert c["accepted"]["resp"] == "editor"
    # the private file must never be committed
    assert not list(case.glob("*.pdf")) and not list(case.glob("*.png"))


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_page_reads_and_staves_found(case, tmp_path):
    from lodovico.detect import detect_page
    from lodovico.importer import import_files
    from lodovico.project import Project
    exp = json.loads((case / "expected.json").read_text())
    f = _locate(exp["file"])
    if f is None:
        pytest.skip(f"privately supplied file {exp['file']['name']} is not on this machine")
    assert hashlib.sha256(f.read_bytes()).hexdigest() == exp["file"]["sha256"], "the private file has changed"
    proj = Project.create(tmp_path / "slip")
    import_files(proj, [f], pages=str(exp["case"]["page"]))
    proj = Project.open(proj.path)
    rec = detect_page(proj, proj.data.pages[0].id)
    assert rec["staves"] == exp["case"]["staves_on_page"] and rec["warnings"] == []


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_all_partbook_pages(case, tmp_path, monkeypatch):
    """Every page of the private file: staves per page as counted by eye, no warnings, upright
    pages not flagged, and the same pages turned upside down flagged (never turned)."""
    from PIL import Image

    from lodovico import layout
    from lodovico.detect import detect_page
    from lodovico.importer import import_files
    from lodovico.project import Project
    exp = json.loads((case / "expected.json").read_text())
    gt = exp.get("pages_ground_truth")
    f = _locate(exp["file"])
    if f is None or gt is None:
        pytest.skip(f"privately supplied file {exp['file']['name']} is not on this machine")
    # other tests (and the app) lower Pillow's pixel limit in this process; these pages are big
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", None)
    proj = Project.create(tmp_path / "all")
    import_files(proj, [f])
    proj = Project.open(proj.path)
    assert len(proj.data.pages) == len(gt["staves"])
    flagged = []
    for i, pg in enumerate(proj.data.pages):
        rec = detect_page(proj, pg.id, replace=False)
        assert rec["staves"] == gt["staves"][i], (i + 1, rec["staves"])
        assert rec["warnings"] == [] and rec["orientation"].get("suggest") == 0, (i + 1, rec)
        with Image.open(proj.file(pg.image)) as im:
            down = im.convert("L").transpose(Image.Transpose.ROTATE_180)
        r = layout.analyse(down).to_dict()
        assert r["orientation"].get("suggest") != 0, (i + 1, r["orientation"])     # never called upright
        if r["orientation"].get("suggest") == 180:
            assert any("upside down" in w for w in r["warnings"])
            flagged.append(i + 1)
    assert len(flagged) >= 10, flagged          # unsure is allowed on a page or two, a wrong answer is not

"""Labels from a tiny synthetic .lodovico transcription. No private scans."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "symbols"))

import convert_lodovico as convert  # noqa: E402

from lodovico import ops  # noqa: E402
from lodovico.archive import pack  # noqa: E402
from lodovico.importer import import_files  # noqa: E402
from lodovico.project import Project  # noqa: E402


def _staff_png() -> bytes:
    """A small picture with five staff lines, enough for the staff finder."""
    im = Image.new("L", (480, 160), 255)
    draw = ImageDraw.Draw(im)
    for i in range(5):
        y = 40 + i * 16
        draw.line([(20, y), (460, y)], fill=0, width=2)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _project_with_symbols(tmp_path, symbols):
    proj = Project.create(tmp_path / "proj", title="strip")
    png = tmp_path / "strip.png"
    png.write_bytes(_staff_png())
    import_files(proj, [png])
    page = Project.open(proj.path).data.pages[0]
    for spec in symbols:
        ops.add_region(proj, page.id, spec["box"], kind="symbol", cls=spec["cls"],
                       status=spec.get("status", "confirmed"), origin=spec.get("origin", "user-click"),
                       pos=spec.get("pos"), key_signature=spec.get("key_signature"),
                       intent=spec.get("intent", ""))
    return Project.open(proj.path)


def test_confirmed_symbols_become_transcription_tokens(tmp_path):
    proj = _project_with_symbols(tmp_path, [
        {"box": (30, 50, 18, 40), "cls": "clef.C", "pos": 4},
        {"box": (70, 70, 16, 16), "cls": "note.semibrevis", "pos": 4},
        {"box": (110, 70, 12, 20), "cls": "rest.minima", "pos": 6},
        {"box": (150, 62, 10, 20), "cls": "accid.sharp", "pos": 7, "key_signature": True},
        {"box": (170, 54, 16, 16), "cls": "note.semibrevis", "pos": 7},
        {"box": (190, 50, 8, 8), "cls": "dot", "pos": 7},
        {"box": (230, 54, 16, 16), "cls": "note.minima", "pos": 6, "ligature": None},
        {"box": (260, 54, 16, 16), "cls": "note.minima", "pos": 5},
        {"box": (300, 40, 12, 20), "cls": "custos", "pos": 4},
        {"box": (330, 40, 12, 12), "cls": "signum.congruentiae", "pos": 9},
        {"box": (360, 54, 10, 20), "cls": "accid.flat", "pos": 5, "intent": "emendation"},
        {"box": (400, 70, 16, 16), "cls": "note.brevis", "pos": 3, "status": "suggested",
         "origin": "staff-ctc-2"},
        {"box": (430, 40, 4, 80), "cls": "barLine.double"},
    ])
    archive = pack(proj, tmp_path / "0042_example-s03.lodovico")
    result = convert.convert_one(archive)
    assert result["skipped_suggestions"] == 1
    assert len(result["labels"]) == 1
    assert result["labels"][0]["id"] == "0042_example-s03"
    assert result["labels"][0]["tokens"] == [
        "clef.C@4",
        "note.semibrevis@4",
        "rest.minima@4",
        "note.semibrevis@7",
        "dot@7",
        "note.minima@6",
        "note.minima@5",
        "barLine.double",
    ]


def test_writes_json_and_summary_outside_the_repo(tmp_path, monkeypatch, capsys):
    proj = _project_with_symbols(tmp_path, [
        {"box": (30, 50, 18, 40), "cls": "clef.G", "pos": 2},
        {"box": (80, 70, 16, 16), "cls": "note.semibrevis", "pos": 4},
    ])
    archive = pack(proj, tmp_path / "0007_demo-s01.lodovico")
    out = tmp_path / "labels"
    monkeypatch.setattr(sys, "argv", ["convert_lodovico", str(archive), "--out", str(out)])
    convert.main()
    rec = json.loads((out / "0007_demo-s01.json").read_text(encoding="utf-8"))
    assert rec["tokens"][0] == "clef.G@2"
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["files"][0]["ok"] is True
    printed = json.loads(capsys.readouterr().out)
    assert printed["skipped_suggestions"] == 0


def test_hostile_archive_is_refused(tmp_path):
    bad = tmp_path / "0042_bad.lodovico"
    bad.write_bytes(b"not a zip")
    try:
        convert.convert_one(bad)
    except Exception as e:
        assert "not a Lodovico project" in str(e) or "damaged" in str(e).lower() or "not a" in str(e).lower()
    else:
        raise AssertionError("a hostile file should not convert")

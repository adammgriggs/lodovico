"""An older project that still names a double sharp or double flat opens as a sharp or a flat."""
from __future__ import annotations

import json

from lodovico.importer import import_files
from lodovico.ops import add_region
from lodovico.project import MANIFEST, Project

from conftest import png_bytes


def test_double_accidentals_load_as_sharp_or_flat(project, write):
    import_files(project, [write("p.png", png_bytes(80, 60))], dpi=72)
    p = Project.open(project.path)
    page = p.data.pages[0]
    add_region(p, page.id, (10, 10, 12, 16), kind="symbol", cls="accid.sharp", status="confirmed")
    add_region(p, page.id, (30, 10, 12, 16), kind="symbol", cls="accid.flat", status="confirmed")
    raw = json.loads((p.path / MANIFEST).read_text(encoding="utf-8"))
    raw["regions"][0]["cls"] = "accid.dblsharp"
    raw["regions"][1]["cls"] = "accid.dblflat"
    (p.path / MANIFEST).write_text(json.dumps(raw), encoding="utf-8")
    opened = Project.open(p.path)
    classes = [r.cls for r in opened.data.regions if r.kind == "symbol"]
    assert classes == ["accid.sharp", "accid.flat"]

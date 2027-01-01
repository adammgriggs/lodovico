"""After Clear page, a hand-drawn music box traces staves so Find symbols can run."""
from __future__ import annotations

from pathlib import Path

from lodovico import ops
from lodovico.detect import ensure_staves_in_region, read_layout
from lodovico.importer import import_files
from lodovico.project import Project
from lodovico.symbols.run import detect_symbols

FIXTURE = Path(__file__).parent / "fixtures" / "onb" / "gabrieli_ss1597_c32.jpg"


def test_music_box_after_clear_traces_staves(tmp_path):
    proj = Project.create(tmp_path / "proj", title="Clear")
    import_files(proj, [FIXTURE])
    proj = Project.open(proj.path)
    page = proj.data.pages[0]
    ops.clear_page(proj, page.id)
    proj = Project.open(proj.path)
    assert read_layout(proj, page.id) is None
    box = ops.add_region(proj, page.id, (40, 40, page.width - 80, min(220, page.height - 80)), kind="music")
    ensure_staves_in_region(proj, box)
    rec = read_layout(proj, page.id)
    assert rec is not None
    assert rec["layout"].get("staves")
    # Find symbols should no longer fail for want of staves. The reader may
    # still find nothing useful; the missing-staves error must not appear.
    try:
        detect_symbols(proj, page.id, replace=False, deadline_s=60)
    except Exception as e:
        assert "no staves found" not in str(e).lower()

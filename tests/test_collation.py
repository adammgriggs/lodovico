"""Sources, books, pieces, the working set, and what is allowed to learn."""
from __future__ import annotations

import json
import time

import pytest

from lodovico import PROJECT_SCHEMA_VERSION, errors as E
from lodovico import collation, ops
from lodovico.dataset import export
from lodovico.detect import detect_page
from lodovico.importer import import_files
from lodovico.project import MANIFEST, Project
from lodovico.symbols import learn
from lodovico.symbols.run import detect_symbols

from conftest import png_bytes, tiff_bytes


def _old_manifest(project):
    """Rewrite the saved project as a schema-7 file with no sources, books or working set."""
    m = project.path / MANIFEST
    raw = json.loads(m.read_text(encoding="utf-8"))
    raw["schema_version"] = 7
    for key in ("holdings", "books", "pieces", "working"):
        raw.pop(key, None)
    for pg in raw.get("pages", []):
        pg.pop("book_id", None)
        pg.pop("kind", None)
    for key in ("book", "piece", "holding"):
        raw.get("counters", {}).pop(key, None)
    m.write_text(json.dumps(raw), encoding="utf-8")
    return m.read_bytes()


def test_new_project_has_one_print(project):
    assert project.data.schema_version == 8
    assert len(project.data.holdings) == 1
    assert project.data.holdings[0].kind == "print"
    assert project.data.holdings[0].name == "Test project"
    assert project.data.books == [] and project.data.working == []


def test_old_project_migrates_on_open_and_saves_as_current(project, write):
    import_files(project, [write("a.png", png_bytes()), write("b.png", png_bytes())])
    # a reader adapted before sources existed
    legacy = project.path / "models"
    legacy.mkdir(exist_ok=True)
    (legacy / learn.ADAPTED_ONNX).write_bytes(b"adapted-onnx")
    (legacy / learn.ADAPTED_PT).write_bytes(b"adapted-pt")
    disk = _old_manifest(project)
    opened = Project.open(project.path)
    assert (project.path / MANIFEST).read_bytes() == disk
    assert len(opened.data.holdings) == 1
    assert opened.data.holdings[0].kind == "print"
    assert len(opened.data.books) == 1
    assert {p.book_id for p in opened.data.pages} == {opened.data.books[0].id}
    assert opened.data.books[0].holding_id == opened.data.holdings[0].id
    assert opened.data.working == [p.id for p in opened.data.pages]
    assert all(p.kind == "music" for p in opened.data.pages)
    with opened.transaction():
        pass
    saved = json.loads((project.path / MANIFEST).read_text(encoding="utf-8"))
    assert saved["schema_version"] == PROJECT_SCHEMA_VERSION
    sid = saved["holdings"][0]["id"]
    assert (project.path / "models" / sid / learn.ADAPTED_ONNX).read_bytes() == b"adapted-onnx"
    assert not (legacy / learn.ADAPTED_ONNX).exists()
    again = Project.open(project.path)
    assert again.data.working == opened.data.working
    assert len(again.data.books) == 1


def test_import_makes_one_book_per_file(project, write):
    files = [write("Canto.png", png_bytes(color=180)), write("Alto.png", png_bytes(color=140)),
             write("Tenore.tif", tiff_bytes(3, w=16, h=16))]
    rep = import_files(project, files)
    assert rep.exit_code == 0 and rep.pages_added == 5
    p = Project.open(project.path)
    assert [b.name for b in p.data.books] == ["Canto", "Alto", "Tenore"]
    assert len({b.holding_id for b in p.data.books}) == 1
    labels = {}
    for b in p.data.books:
        labels[b.name] = [pg.label for pg in p.data.pages if pg.book_id == b.id]
    assert labels == {"Canto": ["1"], "Alto": ["1"], "Tenore": ["1", "2", "3"]}
    assert p.data.working == [pg.id for pg in p.data.pages]
    again = import_files(project, [files[0]])
    assert again.files[0].status == "duplicate"
    assert len(Project.open(project.path).data.books) == 3


def test_books_pieces_and_working_set(project, write):
    import_files(project, [write("Canto.png", png_bytes(color=180)), write("Basso.png", png_bytes(color=90))])
    p = Project.open(project.path)
    other = collation.create_holding(p, "Hand copy", kind="manuscript", siglum="Mus.ms.1")
    assert other.kind == "manuscript" and other.siglum == "Mus.ms.1"
    basso = next(b for b in p.data.books if b.name == "Basso")
    collation.move_book(p, basso.id, other.id)
    p = Project.open(p.path)
    assert p.data.holding(other.id) and next(b for b in p.data.books if b.id == basso.id).holding_id == other.id
    canto_page = next(pg.id for pg in p.data.pages if pg.book_id != basso.id)
    basso_page = next(pg.id for pg in p.data.pages if pg.book_id == basso.id)
    renamed = collation.rename_book(p, basso.id, "Basso continuo")
    assert renamed.name == "Basso continuo"
    pg = collation.set_page(p, canto_page, label="13v", kind="music")
    assert pg.label == "13v"
    piece = collation.create_piece(p, "La Padovana", [canto_page, basso_page])
    other_piece = collation.create_piece(p, "Also this", [canto_page])
    assert canto_page in piece.pages and canto_page in other_piece.pages
    used = collation.use_piece(p, "La Padovana")
    assert used.name == "La Padovana"
    assert Project.open(p.path).data.working == [canto_page, basso_page]
    collation.remove_working(p, [basso_page])
    assert Project.open(p.path).data.working == [canto_page]
    # the page that left the working set is still in the project
    assert Project.open(p.path).data.page(basso_page) is not None
    with pytest.raises(E.UsageError, match="working set"):
        detect_page(p, basso_page)
    with pytest.raises(E.UsageError, match="working set"):
        detect_symbols(p, basso_page)


def test_learning_stays_inside_one_source(project, tmp_path):
    """A manuscript must not be taught by a print, and earlier pieces of the same source still count."""
    import numpy as np
    from PIL import Image
    from lodovico.detect import analysis_file

    def add_page(name, holding_id):
        img = tmp_path / name
        Image.fromarray(np.full((200, 400), 240 if "print" in name else 200, np.uint8)).save(img)
        import_files(project, [str(img)], holding=holding_id)
        pg = project.data.pages[-1]
        lines = [[[20, 80 + i * 10], [380, 80 + i * 10]] for i in range(5)]
        rec = {"image_sha256": pg.image_sha256, "layout": {
            "version": "test", "width": 400, "height": 200, "skew_deg": 0, "staff_space": 10,
            "warnings": [], "systems": [[0]],
            "staves": [{"lines": lines, "x0": 20, "x1": 380, "spacing": 10, "confidence": 1}]}}
        f = analysis_file(project, pg)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rec), encoding="utf-8")
        return pg

    print_id = project.data.holdings[0].id
    hand = collation.create_holding(project, "Hand copy", kind="manuscript")
    printed = add_page("print.png", print_id)
    written = add_page("hand.png", hand.id)
    ops.add_region(project, printed.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                   origin="symbols-1", status="confirmed")
    learn.set_staff_checked(project, printed.id, 1, True)
    ops.add_region(project, written.id, (40, 90, 16, 12), kind="symbol", cls="note.semibrevis",
                   origin="symbols-1", status="confirmed")
    collation.remove_working(project, [written.id])
    with pytest.raises(E.UsageError, match="working set"):
        learn.set_staff_checked(project, written.id, 1, True)
    # the print's checked staff still teaches the print, including after it leaves the working set
    collation.remove_working(project, [printed.id])
    printed_examples = learn.collect_examples(project, source_id=print_id)
    written_examples = learn.collect_examples(project, source_id=hand.id)
    assert printed_examples and printed_examples[0]["page"] == printed.id
    assert written_examples == []
    # putting the manuscript back does not make it learn the print's staff
    collation.add_working(project, [written.id])
    learn.set_staff_checked(project, written.id, 1, True)
    again = learn.collect_examples(project, source_id=hand.id)
    assert again and all(ex["page"] == written.id for ex in again)
    assert all(ex["page"] != written.id for ex in learn.collect_examples(project, source_id=print_id))


def test_training_export_skips_pages_outside_the_working_set(project, write, tmp_path):
    import_files(project, [write("a.png", png_bytes(color=180)), write("b.png", png_bytes(color=40))])
    p = Project.open(project.path)
    for pg in p.data.pages:
        ops.add_region(p, pg.id, (4, 4, 10, 10), kind="symbol", cls="note.minima", origin="user", status="confirmed")
    ops.set_rights(p, None, {"licence": "PDM-1.0", "commercial": True})
    p = Project.open(p.path)
    out = tmp_path / "ds"
    rep = export([p], out, include_unknown=True)
    assert rep["images"] == 2
    collation.remove_working(p, [p.data.pages[1].id])
    out2 = tmp_path / "ds2"
    rep2 = export([Project.open(p.path)], out2, include_unknown=True)
    assert rep2["images"] == 1
    assert rep2["skipped"].get("not in the working set") == 1


def test_export_can_be_limited_to_a_piece_or_the_working_set(project, write):
    import_files(project, [write("a.png", png_bytes(color=180)), write("b.png", png_bytes(color=40))])
    p = Project.open(project.path)
    ids = [pg.id for pg in p.data.pages]
    collation.create_piece(p, "Padovana", [ids[0]])
    assert collation.pages_for_export(p, piece="Padovana") == [ids[0]]
    collation.remove_working(p, [ids[1]])
    assert collation.pages_for_export(p, working=True) == [ids[0]]
    assert collation.pages_for_export(p) is None
    with pytest.raises(E.UsageError, match="one export"):
        collation.pages_for_export(p, piece="Padovana", working=True)


def test_hundreds_of_pages_stay_within_bounds(project, write):
    n = 300
    src = write("part.tif", tiff_bytes(n, w=16, h=16))
    t0 = time.monotonic()
    rep = import_files(project, [src])
    elapsed = time.monotonic() - t0
    assert rep.pages_added == n
    assert elapsed < 90, elapsed
    p = Project.open(project.path)
    assert len(p.data.pages) == n
    assert len(p.data.books) == 1
    assert p.data.books[0].name == "part"
    # no zoom pyramid was built up front
    tiles = p.path / "tiles"
    assert not tiles.exists() or not any(tiles.iterdir())
    cancel = __import__("threading").Event()
    seen = {"n": 0}

    def progress(done, total):
        seen["n"] = done
        if done >= 8:
            cancel.set()

    t1 = time.monotonic()
    out = learn_thumbs(p, cancel, progress)
    assert time.monotonic() - t1 < 30
    assert out["cancelled"] or out["made"] < n
    assert seen["n"] >= 8
    made = list((p.path / "thumbs").glob("p-*.jpg"))
    assert 0 < len(made) < n
    assert all(f.stat().st_size < 20_000 for f in made)


def learn_thumbs(project, cancel, progress):
    from lodovico.thumbs import generate
    return generate(project, cancel=cancel, progress=progress)


def test_unreadable_file_is_plain_and_does_not_stop_the_rest(project, write):
    rep = import_files(project, [write("broken.png", b"not-an-image"), write("ok.png", png_bytes())])
    assert rep.files[0].status == "failed"
    assert "Traceback" not in rep.files[0].message
    assert rep.files[1].status == "ok"
    assert len(Project.open(project.path).data.pages) == 1

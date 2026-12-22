"""Detection in projects (suggestions), editorial corrections, licences and dataset export."""
from __future__ import annotations

import hashlib
import json
import os

import pytest

from conftest import FIXTURES
from lodovico import errors as E
from lodovico import mei, ops
from lodovico.detect import analysis_file, detect_page, read_layout
from lodovico.importer import import_files
from lodovico.project import Project


@pytest.fixture
def gproj(project):
    import_files(project, [FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg", FIXTURES / "bsb" / "frottole1-2r.jpg"])
    return Project.open(project.path)


def test_detect_adds_suggestions_and_keeps_confirmed(gproj):
    mine = ops.add_region(gproj, "p-0001", (5, 5, 50, 50), kind="ignore", label="mine")
    rep = detect_page(gproj, "p-0001")
    assert rep["staves"] == 9 and rep["suggested"] > 10
    p = Project.open(gproj.path)
    sug = [r for r in p.data.regions if r.status == "suggested"]
    assert sug and all(r.origin == "layout-2" and r.confidence is not None for r in sug)
    assert p.data.regions[0].id == mine.id and p.data.regions[0].status == "confirmed"
    assert read_layout(p, "p-0001")["layout"]["staves"]
    # accept the music areas, then detect again: no duplicates of what was accepted, mine untouched
    music = [r.id for r in sug if r.kind == "music"]
    assert ops.set_status(p, music, "confirmed") == len(music)
    rep2 = detect_page(p, "p-0001")
    p = Project.open(gproj.path)
    assert sum(1 for r in p.data.regions if r.kind == "music") == len(music)
    assert any(r.id == mine.id for r in p.data.regions)
    assert rep2["suggested"] == rep["suggested"] - len(music)
    assert mei.schema_errors((p.path / "project.mei").read_bytes()) == []


def test_analysis_cache_follows_page(gproj):
    detect_page(gproj, "p-0002", replace=False)
    p = Project.open(gproj.path)
    f = analysis_file(p, p.data.page("p-0002"))
    assert f.is_file()
    assert not [r for r in p.data.regions if r.status == "suggested"]
    f.write_text("{broken")
    assert read_layout(p, "p-0002") is None            # unreadable cache is ignored, not an error
    detect_page(p, "p-0002", replace=False)
    ops.remove_page(p, "p-0002")
    assert not f.exists()
    (p.path / "analysis" / "p-0099-0000000000000000.json").write_text("{}")
    res = ops.validate(Project.open(p.path), repair=True)
    assert res["ok"] and not (p.path / "analysis" / "p-0099-0000000000000000.json").exists()


def test_detect_unknown_page(gproj):
    with pytest.raises(E.UsageError):
        detect_page(gproj, "p-0042")


def test_symbol_classes_and_kind_changes(gproj):
    r = ops.add_region(gproj, "p-0001", (100, 100, 20, 20), kind="symbol", cls="note.semibrevis")
    assert r.cls == "note.semibrevis"
    with pytest.raises(E.BadRegion):
        ops.add_region(gproj, "p-0001", (100, 100, 20, 20), kind="symbol", cls="note.quaver")
    r2 = ops.update_region(gproj, r.id, kind="music")
    assert r2.cls == ""
    r3 = ops.update_region(gproj, r.id, kind="symbol")
    assert r3.cls == "other"
    r4 = ops.update_region(gproj, r.id, cls="accid.flat")
    assert r4.cls == "accid.flat"
    p = Project.open(gproj.path)
    assert p.data.regions[-1].cls == "accid.flat"
    assert mei.schema_errors((p.path / "project.mei").read_bytes()) == []


# ------------------------------------------------------------ corrections

def test_corrections_keep_diplomatic_reading(gproj):
    a = ops.add_region(gproj, "p-0001", (300, 80, 12, 14), kind="symbol", cls="accid.flat")
    n = ops.add_region(gproj, "p-0001", (320, 80, 12, 14), kind="symbol", cls="note.semibrevis")
    c = ops.add_correction(gproj, "p-0001", type="accidental-position", targets=[a.id, n.id],
                           sic="flat on the middle line", corr="flat in the space above", resp="Editor",
                           note="type set one step low")
    k = ops.add_correction(gproj, "p-0001", type="clef-shift", targets=[n.id], interval=-2,
                           sic="C3 clef", corr="read a third lower", resp="Editor")
    p = Project.open(gproj.path)
    assert [x.id for x in p.data.corrections] == [c.id, k.id]
    # the symbols themselves are untouched
    assert {r.cls for r in p.data.regions if r.id in (a.id, n.id)} == {"accid.flat", "note.semibrevis"}
    raw = (p.path / "project.mei").read_bytes()
    assert mei.schema_errors(raw) == []
    back = mei.facsimile_from_mei(raw)["corrections"]
    assert back[1]["interval"] == -2 and back[0]["sic"] == "flat on the middle line"
    ops.update_correction(p, c.id, status="accepted")
    with pytest.raises(E.UsageError):
        ops.update_correction(p, c.id, status="maybe")
    with pytest.raises(E.UsageError):
        ops.update_correction(p, c.id, colour="red")
    with pytest.raises(E.BadRegion):
        ops.add_correction(p, "p-0001", targets=["r-9999"])
    with pytest.raises(E.UsageError):
        ops.add_correction(p, "p-0001", type="clef-shift", interval=99)
    ops.remove_region(p, a.id)
    p = Project.open(gproj.path)
    assert p.data.corrections[0].targets == [n.id] and p.data.corrections[0].status == "accepted"
    ops.remove_page(p, "p-0001")
    assert Project.open(gproj.path).data.corrections == []


def test_corrections_survive_manifest_loss(gproj):
    n = ops.add_region(gproj, "p-0001", (320, 80, 12, 14), kind="symbol", cls="note.semibrevis")
    ops.add_correction(gproj, "p-0001", type="accidental-side", targets=[n.id], sic="sharp after the note",
                       corr="sharp before the note", resp="E")
    p = Project.open(gproj.path)
    for b in (p.path / "backups").iterdir():
        import shutil
        shutil.rmtree(b)
    (p.path / "manifest.json").write_text("not json")
    q = Project.open(p.path)
    assert q.report.recovered_from
    assert [c.type for c in q.data.corrections] == ["accidental-side"]
    assert q.data.counters.correction >= 1


# ----------------------------------------------------------------- rights

def test_rights_and_dataset_export(gproj, tmp_path):
    detect_page(gproj, "p-0001")
    detect_page(gproj, "p-0002")
    p = Project.open(gproj.path)
    ops.set_status(p, [r.id for r in p.data.regions if r.confidence and r.confidence >= 0.6], "confirmed")
    ops.add_region(p, "p-0001", (300, 80, 12, 14), kind="symbol", cls="accid.flat")
    out = tmp_path / "ds"
    with pytest.raises(E.UsageError):          # no licences recorded yet
        from lodovico.dataset import export
        export([Project.open(p.path)], out)
    ops.set_rights(p, ["src-0002"], {"licence": "PDM-1.0", "attribution": "München, Bayerische Staatsbibliothek",
                                     "source_url": "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00082307/manifest",
                                     "commercial": True})
    ops.set_rights(p, ["src-0001"], {"licence": "CC-BY-NC-4.0", "commercial": False})
    p = Project.open(p.path)
    assert mei.schema_errors((p.path / "project.mei").read_bytes()) == []
    from lodovico.dataset import export
    rep = export([p], out)
    assert rep["images"] == 1 and rep["skipped"] == {"non-commercial licence": 1} and rep["commercial_safe"]
    rep = export([p], out, allow_non_commercial=True)
    assert rep["images"] == 2 and not rep["commercial_safe"]
    meta = json.loads((out / "dataset.json").read_text())
    by = {i["licence"]: i for i in meta["images"]}
    assert by["CC-BY-NC-4.0"]["commercial_use"] is False and by["PDM-1.0"]["commercial_use"] is True
    for i in meta["images"]:
        assert hashlib.sha256((out / i["file_name"]).read_bytes()).hexdigest() == i["sha256"]
    lines = (out / "CHECKSUMS.sha256").read_text().splitlines()
    for ln in lines:
        sha, rel = ln.split("  ", 1)
        assert hashlib.sha256((out / rel).read_bytes()).hexdigest() == sha
    coco = json.loads((out / "annotations-train.json").read_text())
    ev = json.loads((out / "annotations-eval.json").read_text())
    cats = {c["id"]: c["name"] for c in coco["categories"]}
    names = {cats[a["category_id"]] for a in coco["annotations"] + ev["annotations"]}
    assert "music" in names and "accid.flat" in names
    assert "NOT allowed" in (out / "LICENCES.md").read_text()
    # the split is frozen: change the seed/fraction, re-export, groups stay where they were
    split1 = json.loads((out / "SPLIT.json").read_text())
    export([p], out, allow_non_commercial=True, eval_fraction=0.9)
    split2 = json.loads((out / "SPLIT.json").read_text())
    assert split1["groups"] == split2["groups"]
    # an unrelated existing folder is refused
    (tmp_path / "other").mkdir()
    with pytest.raises(E.UsageError):
        export([p], tmp_path / "other")
    assert not [x for x in tmp_path.iterdir() if x.name.endswith(".tmp")]


def test_split_is_grouped_and_deterministic():
    from lodovico.dataset import _split_for
    a = [_split_for(f"g{i}", "s", 0.2) for i in range(2000)]
    assert a == [_split_for(f"g{i}", "s", 0.2) for i in range(2000)]
    assert 0.15 < a.count("eval") / len(a) < 0.25


def test_iiif_rights_recorded(tmp_path):
    """The Bodleian fixture's manifest carries a licence link: it lands on every imported source."""
    import iiif_mock
    from lodovico.importer import import_iiif
    lib = iiif_mock.Library()
    url = iiif_mock.bodleian(lib)
    p = Project.create(tmp_path / "p")
    import_iiif(p, url, pages="1-2", fetcher=lib.fetcher())
    p = Project.open(p.path)
    assert p.data.sources and all(s.rights is not None for s in p.data.sources)
    r = p.data.sources[0].rights
    assert r.source_url == url
    assert mei.schema_errors((p.path / "project.mei").read_bytes()) == []


def _lose_manifest(p):
    import shutil
    for b in (p.path / "backups").iterdir():
        shutil.rmtree(b)
    (p.path / "manifest.json").write_text("not json")
    q = Project.open(p.path)
    assert q.report.recovered_from
    return q


@pytest.mark.parametrize("commercial", [None, True, False])
def test_rights_survive_manifest_loss(gproj, commercial):
    ops.set_rights(gproj, ["src-0002"], {"licence": "PDM-1.0", "attribution": "München, Bayerische Staatsbibliothek",
                                         "licence_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                                         "source_url": "https://www.digitale-sammlungen.de/view/bsb00082307",
                                         "commercial": commercial, "note": "test; with ; semicolons"})
    ops.set_rights(gproj, ["src-0001"], {"licence": "CC-BY-NC-4.0", "attribution": "A & B <c>"})
    before = {s.id: s.rights.model_dump() for s in Project.open(gproj.path).data.sources}
    assert mei.schema_errors((gproj.path / "project.mei").read_bytes()) == []
    q = _lose_manifest(Project.open(gproj.path))
    after = {s.id: s.rights.model_dump() for s in q.data.sources}
    assert after == before


# ------------------------------------------------------------ rejections

def test_rejected_suggestions_stay_rejected(gproj):
    detect_page(gproj, "p-0001")
    p = Project.open(gproj.path)
    sug = [r for r in p.data.regions if r.status == "suggested"]
    cust = [r for r in sug if r.kind == "custos"]
    one = next(r for r in sug if r.kind == "lyrics")
    ops.remove_region(p, one.id)                       # reject one
    ops.remove_regions(p, [r.id for r in cust])        # and all the custos areas
    drawn = ops.add_region(p, "p-0001", (5, 5, 40, 40), kind="ignore")
    ops.remove_region(p, drawn.id)                     # deleting a drawn region is not a rejection
    p = Project.open(gproj.path)
    assert len(p.data.rejections) == 1 + len(cust)
    rep = detect_page(p, "p-0001")
    p = Project.open(gproj.path)
    now = [r for r in p.data.regions if r.status == "suggested"]
    assert rep["suggested"] == len(sug) - 1 - len(cust)
    assert not any(r.kind == "custos" for r in now)
    assert not any(r.kind == "lyrics" and ops._iou((r.x, r.y, r.w, r.h), (one.x, one.y, one.w, one.h)) > 0.5
                   for r in now)
    # matched by overlap: a slightly shifted box (as a newer detector might give) is still rejected
    shifted = {"kind": "lyrics", "box": (one.x + 3, one.y - 2, one.w - 4, one.h + 2), "confidence": 0.9}
    assert ops.replace_suggestions(p, "p-0001", [shifted], "layout-x") == []
    other_kind = {**shifted, "kind": "text"}
    assert len(ops.replace_suggestions(p, "p-0001", [other_kind], "layout-x")) == 1
    # putting it back (undo in the screens) clears the rejection
    ops.add_region(p, "p-0001", (one.x, one.y, one.w, one.h), kind="lyrics", status="suggested",
                   confidence=one.confidence, origin=one.origin)
    p = Project.open(gproj.path)
    assert len(p.data.rejections) == len(cust)
    # kept through a rebuild from the MEI
    assert mei.schema_errors((p.path / "project.mei").read_bytes()) == []
    q = _lose_manifest(p)
    assert [(j.page_id, j.kind, j.x, j.y, j.w, j.h) for j in q.data.rejections] == \
           [(j.page_id, j.kind, j.x, j.y, j.w, j.h) for j in p.data.rejections]
    # forget them: detection suggests them again
    assert ops.forget_rejections(q, "p-0002") == 0
    assert ops.forget_rejections(q, "p-0001") == len(cust)
    detect_page(q, "p-0001")
    q = Project.open(gproj.path)
    assert any(r.kind == "custos" and r.status == "suggested" for r in q.data.regions)
    # removing the page removes its rejections
    ops.remove_regions(q, [r.id for r in q.data.regions if r.kind == "custos"])
    assert Project.open(gproj.path).data.rejections
    ops.remove_page(Project.open(gproj.path), "p-0001")
    assert Project.open(gproj.path).data.rejections == []


def test_rejections_are_bounded(gproj, monkeypatch):
    monkeypatch.setattr(ops, "MAX_REJECTIONS_PER_PAGE", 5)
    for i in range(8):
        r = ops.add_region(gproj, "p-0001", (10 * i, 10, 8, 8), kind="symbol", status="suggested", confidence=0.5)
        ops.remove_region(gproj, r.id)
    rej = Project.open(gproj.path).data.rejections
    assert len(rej) == 5 and rej[-1].x == 70 and rej[0].x == 30


# ------------------------------------------------------------------ upside-down pages

def _upside_down(src, dst):
    from PIL import Image
    with Image.open(src) as im:
        im.convert("L").transpose(Image.Transpose.ROTATE_180).save(dst)
    return dst


@pytest.mark.parametrize("name", ["onb/gabrieli_ss1597_c32.jpg", "bsb/frottole1-13v.jpg"])
def test_upside_down_page_is_flagged_not_turned(project, tmp_path, name):
    src = FIXTURES / name
    import_files(project, [src, _upside_down(src, tmp_path / "turned.png")])
    p = Project.open(project.path)
    up = detect_page(p, "p-0001")
    down = detect_page(p, "p-0002")
    assert up["orientation"].get("suggest") == 0
    assert not any("upside down" in w for w in up["warnings"])
    assert down["orientation"].get("suggest") == 180
    assert any("upside down" in w for w in down["warnings"])
    p = Project.open(project.path)
    assert p.data.page("p-0002").turned == 0           # flagged only: never turned by itself


def test_turn_page_turns_regions_and_keeps_original(project, tmp_path):
    src = FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg"
    import_files(project, [_upside_down(src, tmp_path / "turned.png")])
    p = Project.open(project.path)
    pg = p.data.page("p-0001")
    W, H = pg.width, pg.height
    orig_sha = hashlib.sha256(p.file(p.data.sources[0].stored).read_bytes()).hexdigest()
    mine = ops.add_region(p, "p-0001", (10, 20, 100, 50), kind="text", label="mine", rotate=3)
    rep = detect_page(p, "p-0001")
    assert rep["orientation"]["suggest"] == 180
    rej = next(r for r in Project.open(p.path).data.regions if r.status == "suggested")
    ops.remove_region(p, rej.id)
    res = ops.turn_page(Project.open(p.path), "p-0001", 180)
    assert (res["width"], res["height"]) == (W, H)
    p = Project.open(p.path)
    pg = p.data.page("p-0001")
    assert pg.turned == 180 and pg.image.startswith("derived/") and p.file(pg.image).is_file()
    r = next(r for r in p.data.regions if r.id == mine.id)
    assert (r.x, r.y, r.w, r.h) == (W - 110, H - 70, 100, 50) and abs(r.rotate - 183) < 1e-6
    j = p.data.rejections[0]
    assert (j.x, j.y, j.w, j.h) == (W - rej.x - rej.w, H - rej.y - rej.h, rej.w, rej.h)
    assert hashlib.sha256(p.file(p.data.sources[0].stored).read_bytes()).hexdigest() == orig_sha
    rep = detect_page(p, "p-0001")
    assert rep["orientation"]["suggest"] == 0 and rep["staves"] == 9
    assert not any("upside down" in w for w in rep["warnings"])
    # a quarter turn swaps the sides; a quarter turn back undoes it
    ops.turn_page(p, "p-0001", 90)
    p = Project.open(p.path)
    assert (p.data.page("p-0001").width, p.data.page("p-0001").height) == (H, W)
    r = next(r for r in p.data.regions if r.id == mine.id)
    assert (r.x, r.y, r.w, r.h) == (20, W - 110, 50, 100)
    ops.turn_page(p, "p-0001", 270)
    p = Project.open(p.path)
    r = next(r for r in p.data.regions if r.id == mine.id)
    assert (r.x, r.y, r.w, r.h) == (W - 110, H - 70, 100, 50) and p.data.page("p-0001").turned == 180
    assert abs(r.rotate - 183) < 1e-6
    # only the current working image is kept in derived/
    assert [f.name for f in (p.path / "derived").iterdir()] == [p.data.page("p-0001").image.split("/")[1]]
    # the turn survives losing the manifest
    _lose_manifest(p)
    q = Project.open(p.path)
    assert q.data.page("p-0001").image == p.data.page("p-0001").image
    assert mei.schema_errors((q.path / "project.mei").read_bytes()) == []
    with pytest.raises(E.UsageError):
        ops.turn_page(q, "p-0001", 45)


def test_turn_survives_manifest_loss(project, tmp_path):
    import_files(project, [FIXTURES / "bsb" / "frottole1-2r.jpg"])
    p = Project.open(project.path)
    ops.turn_page(p, "p-0001", 180)
    _lose_manifest(p)
    q = Project.open(p.path)
    assert q.data.page("p-0001").turned == 180 and q.data.page("p-0001").derived

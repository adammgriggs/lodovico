"""Project format: atomic saves, backups, schema version, recovery of damaged projects."""
import json

import pytest

from lodovico import errors as E, mei, ops
from lodovico.importer import import_files
from lodovico import PROJECT_SCHEMA_VERSION
from lodovico.project import MANIFEST, MEI_FILE, Project

from conftest import pdf_bytes, png_bytes


def _with_pages(project, write, n=2):
    import_files(project, [write("d.pdf", pdf_bytes(n))], dpi=72)
    return Project.open(project.path)


def test_create_layout(project):
    p = project.path
    for name in (MANIFEST, MEI_FILE, "sources", "derived", "backups", "autosave", "recovered"):
        assert (p / name).exists()
    data = json.loads((p / MANIFEST).read_text())
    assert data["schema_version"] == PROJECT_SCHEMA_VERSION == 10 and data["generation"] == 1
    assert len(data["holdings"]) == 1 and data["holdings"][0]["kind"] == "print"
    assert "All rights reserved" in data["rights"]
    assert mei.schema_errors((p / MEI_FILE).read_bytes()) == []


def test_create_refuses_nonempty(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "f").write_text("hi")
    with pytest.raises(E.UsageError, match="not empty"):
        Project.create(tmp_path / "x")
    (tmp_path / "file").write_text("hi")
    with pytest.raises(E.UsageError, match="is a file"):
        Project.create(tmp_path / "file")


def test_open_missing_and_not_a_project(tmp_path):
    with pytest.raises(E.ProjectNotFound):
        Project.open(tmp_path / "nothing")
    (tmp_path / "empty").mkdir()
    with pytest.raises(E.ProjectNotFound, match="not a Lodovico project"):
        Project.open(tmp_path / "empty")


def test_generation_and_backups(project, write):
    proj = _with_pages(project, write)
    for i in range(3):
        ops.add_region(proj, "p-0001", (0, 0, 10, 10), label=f"R{i}")
    proj = Project.open(project.path)
    assert proj.data.generation == 5
    assert mei.generation_of((proj.path / MEI_FILE).read_bytes()) == 5
    backups = sorted(d.name for d in (proj.path / "backups").iterdir())
    assert backups == [f"gen-{g:08d}" for g in range(1, 5)]


def test_backup_pruning(project, write):
    proj = _with_pages(project, write, 1)
    for i in range(30):
        ops.add_region(proj, "p-0001", (0, 0, 5, 5))
    assert len(list((proj.path / "backups").iterdir())) == 20


def test_newer_schema_refused_without_touching(project):
    m = project.path / MANIFEST
    d = json.loads(m.read_text())
    d["schema_version"] = 99
    m.write_text(json.dumps(d))
    before = m.read_bytes()
    with pytest.raises(E.ProjectError, match="newer version"):
        Project.open(project.path)
    assert m.read_bytes() == before


@pytest.mark.parametrize("damage", ["garbage", "truncate", "empty", "nan", "deep", "bad_ref", "traversal"])
def test_recovers_from_damaged_manifest(project, write, damage):
    proj = _with_pages(project, write)
    ops.add_region(proj, "p-0001", (1, 1, 20, 20), label="Cantus")
    ops.add_region(proj, "p-0002", (2, 2, 20, 20), label="Tenor")
    m = proj.path / MANIFEST
    good = json.loads(m.read_text())
    if damage == "garbage":
        m.write_bytes(b"\x00\xff garbage")
    elif damage == "truncate":
        m.write_bytes(m.read_bytes()[:100])
    elif damage == "empty":
        m.write_bytes(b"")
    elif damage == "nan":
        m.write_text(m.read_text().replace('"rotate": 0.0', '"rotate": NaN', 1))
    elif damage == "deep":
        m.write_text("[" * 100_000 + "]" * 100_000)
    elif damage == "bad_ref":
        good["regions"][0]["page_id"] = "p-9999"
        m.write_text(json.dumps(good))
    elif damage == "traversal":
        good["pages"][0]["image"] = "derived/../../../etc/passwd"
        m.write_text(json.dumps(good))
    p2 = Project.open(proj.path)
    assert p2.report.recovered_from and p2.report.recovered_from.startswith("backup")
    # The newest backup predates the last region; it comes back from the newer MEI.
    assert {r.label for r in p2.data.regions} == {"Cantus", "Tenor"}
    res = ops.validate(p2, repair=True)
    assert res["ok"], res
    p3 = Project.open(proj.path)
    assert not p3.report.problems and len(p3.data.regions) == 2
    assert list((proj.path / "recovered").glob("damaged-*/manifest.json"))


def test_rebuild_from_mei_when_no_backups(project, write):
    import shutil
    proj = _with_pages(project, write)
    ops.add_region(proj, "p-0002", (5, 5, 30, 30), rotate=270, label="Bassus", kind="voice")
    shutil.rmtree(proj.path / "backups")
    (proj.path / MANIFEST).unlink()
    p2 = Project.open(proj.path)
    assert p2.report.recovered_from == "mei"
    assert len(p2.data.pages) == 2 and p2.data.regions[0].rotate == 270
    assert p2.data.sources[0].sha256
    ops.validate(p2, repair=True)
    assert Project.open(proj.path).report.problems == []


def test_unrecoverable_gives_plain_message(project):
    import shutil
    shutil.rmtree(project.path / "backups")
    (project.path / MANIFEST).write_text("{")
    (project.path / MEI_FILE).write_text("<<<")
    with pytest.raises(E.ProjectDamaged) as ei:
        Project.open(project.path)
    assert "sources" in ei.value.hint


def test_stale_mei_rewritten(project, write):
    proj = _with_pages(project, write, 1)
    (proj.path / MEI_FILE).write_text("not xml")
    p2 = Project.open(proj.path)
    assert p2.report.mei_stale
    ops.validate(p2, repair=True)
    assert mei.schema_errors((proj.path / MEI_FILE).read_bytes()) == []


def test_missing_page_image_repair_keeps_record(project, write):
    proj = _with_pages(project, write)
    ops.add_region(proj, "p-0001", (0, 0, 5, 5))
    (proj.path / proj.data.pages[0].image).unlink()
    res = ops.validate(Project.open(proj.path))
    assert not res["ok"]
    res = ops.validate(Project.open(proj.path), repair=True)
    assert res["ok"], res
    p = Project.open(proj.path)
    assert [pg.id for pg in p.data.pages] == ["p-0002"] and not p.data.regions
    rec = list((proj.path / "recovered").glob("repair-*/removed-pages.json"))
    assert rec and "p-0001" in rec[0].read_text()


def test_checksum_mismatch_detected(project, write):
    proj = _with_pages(project, write, 1)
    src = proj.path / proj.data.sources[0].stored
    b = bytearray(src.read_bytes())
    b[-10] ^= 0xFF
    src.write_bytes(bytes(b))
    res = ops.validate(Project.open(proj.path))
    assert any("checksum" in e for e in res["errors"])


def test_orphans_and_tmp_cleanup(project, write):
    import os, time
    proj = _with_pages(project, write, 1)
    (proj.path / "derived" / "p-0099.png").write_bytes(png_bytes())
    tmp = proj.path / ".manifest.json.123.abcd.tmp"
    tmp.write_text("x")
    os.utime(tmp, (time.time() - 7200, time.time() - 7200))
    res = ops.validate(Project.open(proj.path), repair=True)
    assert not tmp.exists()
    assert list((proj.path / "recovered").rglob("derived__p-0099.png"))
    assert not res["warnings"]


def test_autosave_roundtrip(project, write):
    proj = _with_pages(project, write, 1)
    d = proj.data.model_copy(deep=True)
    from lodovico.model import Region
    d.regions.append(Region(id="r-0050", page_id="p-0001", x=0, y=0, w=3, h=3, label="unsaved"))
    proj.write_autosave(d)
    assert Project.open(proj.path).autosave_data() is not None
    assert proj.restore_autosave()
    p = Project.open(proj.path)
    assert [r.label for r in p.data.regions] == ["unsaved"] and p.autosave_data() is None


def test_symlink_escape_refused(project, write, tmp_path):
    import os
    proj = _with_pages(project, write, 1)
    secret = tmp_path / "secret.png"
    secret.write_bytes(png_bytes())
    img = proj.path / proj.data.pages[0].image
    img.unlink()
    os.symlink(secret, img)
    p = Project.open(proj.path)
    assert any("outside the project" in x for x in p.report.problems)


def test_title_sanitised(tmp_path):
    p = Project.create(tmp_path / "t", title="  Missa\x00 \u202eevil\n\tPange  lingua " + "x" * 1000)
    assert "\x00" not in p.data.title and "\u202e" not in p.data.title and len(p.data.title) <= 300


def test_v1_project_opens_and_upgrades(project):
    m = project.path / MANIFEST
    d = json.loads(m.read_text())
    d["schema_version"] = 1
    m.write_text(json.dumps(d))
    p = Project.open(project.path)
    assert not p.report.recovered_from
    with p.transaction():
        pass
    assert json.loads(m.read_text())["schema_version"] == PROJECT_SCHEMA_VERSION


def test_piece_details_round_trip_through_the_mei(project):
    ops.set_piece(project, {
        "title": "La Padovana", "composer": "Lodovico", "parts": 8, "part": "Canto",
        "imprint": "Sinfonie musicali", "year": "1610", "place": "Venice",
        "library": "Example Library", "shelfmark": "Mus.1", "notes": "A partbook.",
    })
    p = Project.open(project.path)
    assert p.data.title == "La Padovana"
    assert p.data.piece.composer == "Lodovico" and p.data.piece.parts == 8
    assert p.data.piece.part == "Canto" and p.data.piece.shelfmark == "Mus.1"
    raw = (p.path / MEI_FILE).read_bytes()
    assert mei.schema_errors(raw) == []
    text = raw.decode()
    assert 'role="composer"' in text and "lodovico-piece" in text and "Canto" in text
    fac = mei.facsimile_from_mei(raw)
    assert fac["title"] == "La Padovana"
    assert fac["piece"]["composer"] == "Lodovico" and fac["piece"]["parts"] == 8
    assert fac["piece"]["shelfmark"] == "Mus.1"


def test_failed_manifest_write_puts_back_mei(project, write, monkeypatch):
    import lodovico.project as P
    proj = _with_pages(project, write, 1)
    before = (proj.path / MEI_FILE).read_bytes()
    real = P.atomic_write_bytes

    def flaky(path, data, *a, **k):
        if path.name == MANIFEST:
            raise OSError(28, "No space left on device")
        return real(path, data, *a, **k)
    monkeypatch.setattr(P, "atomic_write_bytes", flaky)
    with pytest.raises(Exception):
        ops.add_region(proj, "p-0001", (0, 0, 5, 5))
    monkeypatch.undo()
    assert (proj.path / MEI_FILE).read_bytes() == before
    assert Project.open(proj.path).report.problems == []

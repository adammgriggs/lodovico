"""Upgrading to the single whole-staff reader while keeping personal profiles.

These tests recreate the settings saved by earlier versions. They use small
stand-in files for removed readers, so the repository does not need to keep
those old weights.
"""
from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest

from lodovico import errors as E
from lodovico.project import Project
from lodovico.symbols import ctc, learn, profiles
from lodovico.symbols.detector import ModelError
from test_staff_learn import _page_with_staff

VERSION = "staff-ctc-2-real05-chunk17"


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def put_reader(folder, stem, data, **description):
    """Save a stand-in reader and the matching description."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stem}.onnx").write_bytes(data)
    (folder / f"{stem}.pt").write_bytes(b"training " + data)
    write_json(folder / f"{stem}.json",
               {"sha256": hashlib.sha256(data).hexdigest(), **description})


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def test_new_projects_default_to_whole_staff_and_symbol_boxes_remain(project):
    assert project.data.recogniser == "staff-ctc"
    base = profiles.ensure_base()
    assert base["benchmark"]["reader"] == "staff-ctc"
    assert base["benchmark"]["staff_ctc"]["model"] == VERSION
    _, card = ctc.load()
    assert card["version"] == VERSION
    assert not list(ctc.MODEL_DIR.glob("staff-ctc-1*"))
    assert (ctc.MODEL_DIR / "symbols-1.onnx").is_file()

    assert learn.set_reader(project, recogniser="detector")["recogniser"] == "detector"
    assert Project.open(project.path).data.recogniser == "detector"
    with pytest.raises(E.UsageError):
        learn.set_reader(project, recogniser="unknown-reader")


@pytest.mark.parametrize("saved,expected", [
    ("staff-ctc-1", "staff-ctc"),
    ("staff-ctc-2", "staff-ctc"),
    ("staff-ctc-2-2026-12-31", "staff-ctc"),
    ("staff-ctc", "staff-ctc"),
    ("detector", "detector"),
    (None, "staff-ctc"),
])
def test_saved_project_reader_choice_is_migrated(project, saved, expected):
    manifest = project.path / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if saved is None:
        data.pop("recogniser", None)
    else:
        data["recogniser"] = saved
    write_json(manifest, data)
    opened = Project.open(project.path)
    assert opened.data.recogniser == expected
    opened.save()
    assert json.loads(manifest.read_text(encoding="utf-8"))["recogniser"] == expected


def test_upgrade_refreshes_base_and_migrates_personal_profiles(project):
    """Every saved profile survives; only removed or copied shipped readers change."""
    _page_with_staff(project, project.path)
    profiles.ensure_base()
    copied = profiles.create_profile(name="Copied reader", description="Keep this description")
    first = profiles.create_profile(name="First reader")
    adapted = profiles.create_profile(name="My corrections")
    old_adapted = profiles.create_profile(name="My old corrections")
    blank = profiles.create_profile(name="Blank hand", blank=True)
    base = profiles.profile_dir(profiles.BASE_ID)

    old_card = json.loads((base / "staff-ctc-2.json").read_text(encoding="utf-8"))
    old_card["version"] = "staff-ctc-2"
    old_card.pop("date", None)
    old_card["sha256"] = hashlib.sha256(b"earlier reader").hexdigest()

    folders = {p["id"]: profiles.profile_dir(p["id"])
               for p in (copied, adapted, old_adapted, first, blank)}
    for folder in (base, folders[copied["id"]], folders[adapted["id"]], folders[old_adapted["id"]]):
        (folder / "staff-ctc-2.onnx").write_bytes(b"earlier reader")
        (folder / "staff-ctc-2.pt").write_bytes(b"earlier training reader")
        write_json(folder / "staff-ctc-2.json", old_card)
        record = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
        record["benchmark"]["reader"] = "detector"
        record["benchmark"]["staff_ctc"]["model"] = "staff-ctc-2"
        record["training_log"] = [{"summary": "Earlier work"}]
        write_json(folder / "profile.json", record)

    put_reader(base, "staff-ctc-1", b"first reader", name="staff-ctc-1")

    # A personal profile created before the first reader was removed.
    f = folders[first["id"]]
    for suffix in (".onnx", ".pt", ".json"):
        (f / ("staff-ctc-2" + suffix)).unlink()
    put_reader(f, "staff-ctc-1", b"first reader", name="staff-ctc-1")

    put_reader(folders[adapted["id"]], "staff-ctc-adapted",
               b"shape_logits personal corrections", name="staff-ctc-adapted", base="staff-ctc-2")
    put_reader(folders[old_adapted["id"]], "staff-ctc-adapted",
               b"old personal corrections", name="staff-ctc-adapted", base="staff-ctc-1")

    # Older untrained profiles did not name the network in their description.
    old_blank = b"staff-ctc old untrained reader"
    put_reader(folders[blank["id"]], "staff-ctc-adapted", old_blank,
               name="staff-ctc-blank", base="blank")

    before_symbols = {}
    for pid, folder in folders.items():
        p = folder / "symbols-1.onnx"
        before_symbols[pid] = p.read_bytes() if p.is_file() else None
    compatible_before = {
        p.name: p.read_bytes()
        for p in folders[adapted["id"]].glob("staff-ctc-adapted.*")
    }

    upgraded = profiles.ensure_base()
    for name in ("staff-ctc-2.onnx", "staff-ctc-2.json", "staff-ctc-2.pt"):
        expected = (ctc.MODEL_DIR / name).read_bytes()
        assert (base / name).read_bytes() == expected
        for item in (copied, first, adapted, old_adapted):
            assert (folders[item["id"]] / name).read_bytes() == expected
    assert upgraded["read_only"] is True
    assert upgraded["benchmark"]["reader"] == "staff-ctc"
    assert upgraded["benchmark"]["staff_ctc"]["model"] == VERSION
    assert not list(base.glob("staff-ctc-1*"))
    assert profiles.staff_weights(profiles.BASE_ID) is None
    assert profiles.staff_train_weights(profiles.BASE_ID).read_bytes() == (ctc.MODEL_DIR / "staff-ctc-2.pt").read_bytes()

    assert {p["id"] for p in profiles.list_profiles()} == {profiles.BASE_ID, *folders}
    for pid, folder in folders.items():
        p = folder / "symbols-1.onnx"
        assert (p.read_bytes() if p.is_file() else None) == before_symbols[pid]
        assert not list(folder.glob("staff-ctc-1*"))

    kept = profiles.get_profile(copied["id"])
    assert kept["name"] == "Copied reader"
    assert kept["description"] == "Keep this description"
    assert kept["training_log"] == [{"summary": "Earlier work"}]

    for item in (copied, first, old_adapted):
        profiles.select_profile(project, item["id"])
        path, note = learn.resolved_model(project)
        assert path == folders[item["id"]] / "staff-ctc-2.onnx"
        assert note == ""
        assert Project.open(project.path).data.profile_id == item["id"]

    old = folders[old_adapted["id"]]
    assert (old / "retired-readers" / "staff-ctc-adapted.onnx").read_bytes() == b"old personal corrections"
    assert (f / "retired-readers" / "staff-ctc-1.onnx").read_bytes() == b"first reader"

    mine = folders[adapted["id"]]
    assert {p.name: p.read_bytes() for p in mine.glob("staff-ctc-adapted.*")} == compatible_before
    profiles.select_profile(project, adapted["id"])
    assert learn.resolved_model(project) == (mine / "staff-ctc-adapted.onnx", "")

    empty = folders[blank["id"]]
    assert profiles.get_profile(blank["id"])["source_kind"] == "blank"
    assert not (empty / "staff-ctc-2.onnx").exists()
    assert not (empty / "staff-ctc-adapted.onnx").exists()
    assert (empty / "retired-readers" / "staff-ctc-adapted.onnx").read_bytes() == old_blank

    # Starting again makes no further changes.
    settled = {pid: snapshot(folder) for pid, folder in folders.items()}
    profiles.ensure_base()
    assert {pid: snapshot(folder) for pid, folder in folders.items()} == settled

    # Resetting a compatible personal adaptation also brings in the new reader.
    profiles.reset_profile(adapted["id"])
    assert ctc.read_card(mine / "staff-ctc-2.onnx")["version"] == VERSION
    assert not (mine / "staff-ctc-adapted.onnx").exists()


def test_interrupted_upgrade_finishes_recording_the_new_reader():
    record = profiles.ensure_base()
    base = profiles.profile_dir(profiles.BASE_ID)
    record["benchmark"]["staff_ctc"]["model"] = "staff-ctc-2"
    record["benchmark"]["reader"] = "detector"
    write_json(base / "profile.json", record)
    upgraded = profiles.ensure_base()
    assert upgraded["benchmark"]["reader"] == "staff-ctc"
    assert upgraded["benchmark"]["staff_ctc"]["model"] == VERSION


def test_removed_reader_in_an_old_project_copy_falls_back(project):
    pg = _page_with_staff(project, project.path)
    personal = profiles.create_profile(name="Personal print")
    profiles.select_profile(project, personal["id"])
    folder = profiles.profile_dir(personal["id"])
    # Remove the profile's own copy to reproduce a profile that only had an
    # older reader stored inside the project.
    for suffix in (".onnx", ".pt", ".json"):
        (folder / ("staff-ctc-2" + suffix)).unlink()

    legacy = project.path / "models" / project.data.holdings[0].id
    put_reader(legacy, "staff-ctc-adapted", b"first adapted reader",
               name="staff-ctc-adapted", base="staff-ctc-1")
    path, note = learn.resolved_model(project)
    assert path is None
    assert "current whole-staff reader" in note
    assert learn._initial_weights(project, project.data.holdings[0].id) == (ctc.MODEL_DIR / "staff-ctc-2.pt").read_bytes()
    assert (legacy / "staff-ctc-adapted.onnx").is_file()

    with pytest.raises(ModelError, match="earlier version"):
        ctc.load(legacy / "staff-ctc-adapted.onnx")

    only_one_output = SimpleNamespace(run=lambda *_: [np.zeros((4, 3), np.float32)])
    with pytest.raises(ModelError):
        ctc.read_strip(only_one_output, np.full((100, 128), 255, np.uint8))


def test_default_and_symbol_box_reading_choose_their_own_engines(project, monkeypatch):
    from lodovico import worker
    from lodovico.symbols.run import detect_symbols

    pg = _page_with_staff(project, project.path)
    calls = []

    def fake_worker(entry, payload, **kwargs):
        calls.append(entry)
        return SimpleNamespace(result={"symbols": [], "model": "test"})

    monkeypatch.setattr(worker, "run_isolated", fake_worker)
    assert detect_symbols(project, pg.id)["recogniser"] == "staff-ctc"
    assert detect_symbols(project, pg.id, recogniser="staff-ctc-1")["recogniser"] == "staff-ctc"
    learn.set_reader(project, recogniser="detector")
    assert detect_symbols(project, pg.id)["recogniser"] == "detector"
    assert calls == [
        "lodovico.symbols.ctc:recognise_file",
        "lodovico.symbols.ctc:recognise_file",
        "lodovico.symbols.detector:detect_symbols_file",
    ]

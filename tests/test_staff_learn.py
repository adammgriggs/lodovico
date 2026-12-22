"""Per-project adaptation of the staff reader, and the two kinds of change."""
from __future__ import annotations

import json

import numpy as np
import pytest

from lodovico import errors as E
from lodovico import ops
from lodovico.project import Project
from lodovico.symbols import learn


def _page_with_staff(project, tmp_path):
    """One page and a saved staff, so a symbol can be placed on it."""
    from PIL import Image
    from lodovico.detect import analysis_file
    img = tmp_path / "page.png"
    Image.fromarray(np.full((200, 400), 240, np.uint8)).save(img)
    from lodovico.importer import import_files
    import_files(project, [str(img)])
    pg = project.data.pages[0]
    # a straight staff, 10 px per space, middle line at y 100
    lines = []
    for i in range(5):
        y = 140 - i * 10  # top line i=0 at 140? wait: line 0 is the top in the layout
        lines.append([[20, 60 + i * 10], [380, 60 + i * 10]])
    # lines[0] is the top line. Put the top at y=80 and the bottom at y=120.
    lines = [[[20, 80 + i * 10], [380, 80 + i * 10]] for i in range(5)]
    rec = {"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": 400, "height": 200, "skew_deg": 0, "staff_space": 10,
        "warnings": [], "systems": [[0]],
        "staves": [{"lines": lines, "x0": 20, "x1": 380, "spacing": 10, "confidence": 1}]}}
    f = analysis_file(project, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec), encoding="utf-8")
    return pg


def test_reading_and_emendation_are_kept_apart(project):
    pg = _page_with_staff(project, project.path)
    ops.add_region(project, pg.id, (30, 80, 18, 28), kind="symbol", cls="clef.C",
                   origin="symbols-1", status="confirmed", confidence=0.9)
    s = ops.add_region(project, pg.id, (70, 90, 16, 12), kind="symbol", cls="note.minima",
                       origin="symbols-1", status="suggested", confidence=0.7)
    changed = ops.update_region(project, s.id, cls="note.semibrevis")
    assert changed.intent == "reading" and changed.was == "note.minima" and changed.status == "confirmed"
    source = ops.update_region(project, s.id, intent="emendation", cls="note.brevis")
    assert source.intent == "emendation" and source.cls == "note.brevis" and source.was == "note.minima"
    # A source error alone is not a training staff.
    assert learn.collect_examples(project) == []
    learn.set_staff_checked(project, pg.id, 1, True)
    examples = learn.collect_examples(project)
    assert examples
    joined = " ".join(examples[0]["tokens"])
    assert "note.minima" in joined
    assert "note.brevis" not in joined


def test_unchecked_staff_is_not_training_data(project):
    pg = _page_with_staff(project, project.path)
    ops.add_region(project, pg.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                   origin="symbols-1", status="suggested", confidence=0.7)
    assert learn.collect_examples(project) == []
    learn.set_staff_checked(project, pg.id, 1, True)
    examples = learn.collect_examples(project)
    assert examples and any(t.startswith("note.minima") for t in examples[0]["tokens"])
    learn.set_staff_checked(project, pg.id, 1, False)
    assert learn.collect_examples(project) == []


def test_checked_and_corrected_staves_are_protected(project):
    pg = _page_with_staff(project, project.path)
    from lodovico.detect import read_layout
    staves = read_layout(project, pg.id)["layout"]["staves"]
    ops.add_region(project, pg.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                   origin="user", status="confirmed")
    assert 0 in learn.protected_indexes(project, pg.id, staves)
    # a second page-less case: an untouched suggestion is not protected
    project2 = Project.create(project.path.parent / "other", title="other")
    pg2 = _page_with_staff(project2, project2.path)
    staves2 = read_layout(project2, pg2.id)["layout"]["staves"]
    ops.add_region(project2, pg2.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                   origin="symbols-1", status="suggested", confidence=0.5)
    assert learn.protected_indexes(project2, pg2.id, staves2) == set()


def test_reset_and_corrupt_adapted_model(project, tmp_path):
    from lodovico.symbols import profiles
    assert learn.reader_status(project)["adapted"] is False
    # Base is read-only: reset does not invent an adapted copy to delete.
    assert learn.reset_adapted(project)["removed"] == []
    branched = profiles.create_profile(name="Trial print")
    profiles.select_profile(project, branched["id"])
    d = learn.models_dir(project)
    (d / learn.ADAPTED_ONNX).write_bytes(b"not a model")
    (d / learn.ADAPTED_JSON).write_text("{", encoding="utf-8")
    st = learn.reader_status(project)
    assert st["adapted"] is False and "original" in st["fallback"]
    path, note = learn.resolved_model(project)
    assert path is None and note
    gone = learn.reset_adapted(project)
    assert gone["reset"] is True
    assert not (d / learn.ADAPTED_ONNX).exists()
    # the packaged file, if present, is not the thing we deleted
    base = learn.MODEL_DIR / "staff-ctc-1.onnx"
    if base.is_file():
        assert base.stat().st_size > 1000


def test_reader_choice_defaults_off(project):
    st = learn.set_reader(project, recogniser="staff-ctc", learn=False)
    assert st["recogniser"] == "staff-ctc" and st["learn"] is False
    with pytest.raises(E.UsageError):
        learn.set_reader(project, recogniser="audiveris")
    with pytest.raises(E.UsageError):
        learn.set_staff_checked(project, "p-0001", 0, True)


def test_adapt_with_nothing_to_learn_is_a_message(project):
    out = learn.adapt(project, steps=1)
    assert out["tuned"] is False
    assert "Nothing to adapt" in out["message"]


def test_bad_intent_is_refused(project):
    pg = _page_with_staff(project, project.path)
    s = ops.add_region(project, pg.id, (30, 30, 10, 10), kind="symbol", cls="note.minima", origin="user")
    with pytest.raises(E.BadRegion):
        ops.update_region(project, s.id, intent="guess")

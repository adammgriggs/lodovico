"""GAB-10: the person's corrections of the symbol reading (add, change, delete), their
provenance in project.mei, their survival when the reader runs again, the reading that
honours them, undo (restore), and export as training data."""
import json

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from lodovico import errors as E, mei, ops
from lodovico.detect import analysis_file
from lodovico.importer import import_files
from lodovico.pitch import read_staff_pitches
from lodovico.project import MEI_FILE, Project

from conftest import png_bytes

W, H = 600, 200
TOP, SP = 60, 12          # staff: top line y=60, space 12 -> bottom line y=108


def _lines():
    return [[[0, TOP + i * SP], [W, TOP + i * SP]] for i in range(5)]


def _y(pos):              # image y of staff position pos (0 = bottom line)
    return TOP + 4 * SP - pos * SP / 2


@pytest.fixture
def proj(project, write):
    import_files(project, [write("page.png", png_bytes(W, H, color=255))])
    p = Project.open(project.path)
    pg = p.data.page("p-0001")
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "staves": [{"lines": _lines(), "x0": 0, "x1": W, "spacing": SP, "confidence": 1}]}}))
    return p


def _suggest(p, syms, origin="symbols-1"):
    return ops.replace_suggestions(p, "p-0001", [{"kind": "symbol", "cls": c, "box": b, "confidence": 0.7}
                                                 for c, b in syms], origin=origin)


def _box(x, pos, w=12, h=10):
    return [x, int(_y(pos) - h / 2), w, h]


# ------------------------------------------------------------------ model / MEI
def test_added_symbol_has_provenance_and_round_trips_through_mei(proj):
    r = ops.add_region(proj, "p-0001", _box(100, 3), kind="symbol", cls="note.longa", origin="user-click", pos=3)
    assert r.status == "confirmed" and r.edited.endswith("Z") and r.pos == 3 and r.origin == "user-click"
    a = ops.add_region(proj, "p-0001", _box(80, 3), kind="symbol", cls="accid.flat", heeded=False)
    raw = (proj.path / MEI_FILE).read_bytes()
    assert mei.schema_errors(raw) == []
    assert b"pos:3" in raw and b"heeded:no" in raw and b"origin:user-click" in raw and b"edited:" in raw
    back = {x["id"]: x for x in mei.facsimile_from_mei(raw)["regions"]}
    assert back[r.id]["pos"] == 3 and back[r.id]["edited"] == r.edited and back[a.id]["heeded"] is False


@pytest.mark.parametrize("kw", [{"pos": 3, "cls": "ligature.recta"}, {"pos": 99, "cls": "note.minima"},
                                {"heeded": True, "cls": "note.minima"}, {"pos": True, "cls": "note.minima"},
                                {"was": "note.nonsense", "cls": "note.minima"}, {"edited": "yesterday", "cls": "dot"},
                                {"pos": 2, "cls": "", "kind": "music"}])
def test_bad_corrections_refused(proj, kw):
    kw = {"kind": "symbol", **kw}
    with pytest.raises(E.BadRegion):
        ops.add_region(proj, "p-0001", _box(100, 3), **kw)
    assert Project.open(proj.path).data.regions == []


# ------------------------------------------------------------- change / delete
def test_correcting_a_suggestion_makes_it_the_persons_and_keeps_the_readers_class(proj):
    s = _suggest(proj, [("note.minima", _box(100, 2))])[0]
    assert s.status == "suggested" and not s.edited
    c = ops.update_region(proj, s.id, cls="note.semibrevis")
    assert c.status == "confirmed" and c.was == "note.minima" and c.edited and c.origin == "symbols-1"
    assert c.confidence == 0.7                        # where it came from is kept
    c2 = ops.update_region(proj, s.id, cls="note.brevis")
    assert c2.was == "note.minima"                    # the reader's class, not the person's first change
    c3 = ops.update_region(proj, s.id, cls="note.minima")
    assert c3.was == ""                               # back to what the reader said
    # accepting alone is not a correction
    s2 = _suggest(proj, [("note.minima", _box(300, 2))], origin="symbols-2")[0]
    a = ops.update_region(proj, s2.id, status="confirmed")
    assert a.status == "confirmed" and a.edited == "" and a.was == ""


def test_key_signature_choice_round_trips_and_follows_the_class(proj):
    """The user's key-signature choice is saved in the project, comes back
    on load, and is cleared when the symbol is no longer an accidental."""
    a = ops.add_region(proj, "p-0001", _box(60, 2), kind="symbol", cls="accid.flat", key_signature=False)
    assert a.key_signature is False
    raw = (proj.path / MEI_FILE).read_bytes()
    assert mei.schema_errors(raw) == []
    assert b"key-signature:no" in raw
    back = {x["id"]: x for x in mei.facsimile_from_mei(raw)["regions"]}
    assert back[a.id]["key_signature"] is False
    loaded = Project.open(proj.path)
    kept = next(r for r in loaded.data.regions if r.id == a.id)
    assert kept.key_signature is False
    yes = ops.update_region(proj, a.id, key_signature=True)
    assert yes.key_signature is True
    again = next(r for r in Project.open(proj.path).data.regions if r.id == a.id)
    assert again.key_signature is True
    cleared = ops.update_region(proj, a.id, key_signature=None)
    assert cleared.key_signature is None
    ops.update_region(proj, a.id, key_signature=False)
    assert ops.update_region(proj, a.id, cls="accid.sharp").key_signature is False
    assert ops.update_region(proj, a.id, cls="dot").key_signature is None
    n = ops.add_region(proj, "p-0001", _box(100, 2), kind="symbol", cls="note.minima")
    with pytest.raises(E.BadRegion):
        ops.update_region(proj, n.id, key_signature=True)


def test_stem_up_round_trips_and_follows_the_class(proj):
    """The user's stem direction is saved in the project, comes back on
    load, and is cleared when the symbol is no longer a stemmed note."""
    n = ops.add_region(proj, "p-0001", _box(100, 2), kind="symbol", cls="note.minima", stem_up=False)
    assert n.stem_up is False
    raw = (proj.path / MEI_FILE).read_bytes()
    assert mei.schema_errors(raw) == []
    assert b"stem-up:no" in raw
    back = {x["id"]: x for x in mei.facsimile_from_mei(raw)["regions"]}
    assert back[n.id]["stem_up"] is False
    loaded = Project.open(proj.path)
    kept = next(r for r in loaded.data.regions if r.id == n.id)
    assert kept.stem_up is False
    yes = ops.update_region(proj, n.id, stem_up=True)
    assert yes.stem_up is True
    again = next(r for r in Project.open(proj.path).data.regions if r.id == n.id)
    assert again.stem_up is True
    cleared = ops.update_region(proj, n.id, stem_up=None)
    assert cleared.stem_up is None
    ops.update_region(proj, n.id, stem_up=False)
    assert ops.update_region(proj, n.id, cls="note.fusa").stem_up is False
    assert ops.update_region(proj, n.id, cls="note.minima.colored").stem_up is False
    assert ops.update_region(proj, n.id, cls="note.semibrevis").stem_up is None
    rest = ops.add_region(proj, "p-0001", _box(140, 2), kind="symbol", cls="rest.minima")
    with pytest.raises(E.BadRegion):
        ops.update_region(proj, rest.id, stem_up=True)
    breve = ops.add_region(proj, "p-0001", _box(180, 2), kind="symbol", cls="note.brevis")
    with pytest.raises(E.BadRegion):
        ops.update_region(proj, breve.id, stem_up=False)
    for cls in ("note.longa", "note.maxima", "note.longa.colored"):
        long_note = ops.add_region(proj, "p-0001", _box(220, 2), kind="symbol", cls=cls)
        assert ops.update_region(proj, long_note.id, stem_up=False).stem_up is False


def test_pos_and_heeded_follow_the_class(proj):
    n = ops.add_region(proj, "p-0001", _box(100, 2), kind="symbol", cls="note.minima", pos=2)
    r = ops.update_region(proj, n.id, cls="rest.minima")
    assert r.pos == 2                                 # kept: where the rest is drawn, not a pitch
    assert ops.update_region(proj, n.id, pos=4).pos == 4
    a = ops.add_region(proj, "p-0001", _box(60, 2), kind="symbol", cls="accid.sharp", heeded=False)
    assert ops.update_region(proj, a.id, cls="accid.flat").heeded is False
    assert ops.update_region(proj, a.id, cls="dot").heeded is None
    assert ops.update_region(proj, a.id, pos=5).pos == 5   # a dot may sit on a line or in a space
    with pytest.raises(E.BadRegion):
        ops.update_region(proj, n.id, heeded=True)
    lig = ops.add_region(proj, "p-0001", _box(40, 2), kind="symbol", cls="note.brevis", pos=3)
    assert ops.update_region(proj, lig.id, cls="ligature.recta").pos is None
    with pytest.raises(E.BadRegion):
        ops.update_region(proj, lig.id, pos=2)
    k = ops.update_region(proj, n.id, kind="music")
    assert (k.kind, k.cls, k.pos, k.edited) == ("music", "", None, "")


def test_step_uses_the_measured_position_then_the_persons(proj):
    s = _suggest(proj, [("note.semibrevis", _box(100, 2))])[0]
    with pytest.raises(E.BadRegion, match="not on a staff"):
        ops.update_region(proj, s.id, step=1, measure=lambda r: None)
    up = ops.update_region(proj, s.id, step=1, measure=lambda r: 2)
    assert up.pos == 3 and up.status == "confirmed" and up.edited
    up2 = ops.update_region(proj, s.id, step=-3, measure=lambda r: pytest.fail("not measured again"))
    assert up2.pos == 0
    back = ops.update_region(proj, s.id, pos=None)
    assert back.pos is None
    for bad in (0, 9, True, 1.5):
        with pytest.raises(E.BadRegion):
            ops.update_region(proj, s.id, step=bad, measure=lambda r: 2)
    with pytest.raises(E.BadRegion, match="too far"):
        ops.update_region(proj, s.id, step=8, measure=lambda r: 18)
    rest = _suggest(proj, [("rest.minima", _box(300, 4))], origin="symbols-2")[0]
    with pytest.raises(E.BadRegion, match="Only notes"):
        ops.update_region(proj, rest.id, step=1, measure=lambda r: 2)


def test_restore_puts_provenance_back_exactly(proj):
    s = _suggest(proj, [("note.minima", _box(100, 2))])[0]
    ops.update_region(proj, s.id, cls="note.fusa", pos=5)
    u = ops.update_region(proj, s.id, cls="note.minima", pos=None,
                          restore={"status": "suggested", "edited": "", "was": ""})
    assert u.model_dump() == s.model_dump()
    with pytest.raises(E.BadRegion):
        ops.update_region(proj, s.id, restore={"origin": "x"})
    with pytest.raises(E.BadRegion):
        ops.update_region(proj, s.id, restore={"edited": "2026-12-01 10:00"})


# --------------------------------------------------------- the reader runs again
def test_corrections_survive_finding_symbols_again(proj):
    a, b, c, d = _suggest(proj, [("note.minima", _box(100, 2)), ("note.minima", _box(200, 2)),
                                 ("accid.flat", _box(300, 2)), ("note.brevis", _box(400, 2))])
    ops.update_region(proj, a.id, cls="note.semibrevis")           # changed
    ops.remove_region(proj, b.id)                                  # false detection (a suggestion)
    ops.update_region(proj, c.id, status="confirmed")              # accepted, then deleted
    ops.remove_region(proj, c.id)
    added = ops.add_region(proj, "p-0001", _box(500, 1), kind="symbol", cls="note.longa", origin="user-click", pos=1)
    # the reader runs again and finds the same four, plus the missed long it still cannot see
    _suggest(proj, [("note.minima", _box(100, 2)), ("note.minima", _box(200, 2)),
                    ("accid.flat", _box(300, 2)), ("note.brevis", _box(400, 2))])
    regs = {r.id: r for r in Project.open(proj.path).data.regions}
    assert regs[a.id].cls == "note.semibrevis" and regs[a.id].was == "note.minima"
    assert added.id in regs and regs[added.id].pos == 1
    boxes = sorted((r.x, r.cls, r.status) for r in regs.values())
    assert boxes == [(100, "note.semibrevis", "confirmed"), (400, "note.brevis", "suggested"),
                     (500, "note.longa", "confirmed")]
    # undo of the deletion puts the found symbol back and forgets that it was rejected
    ops.add_region(proj, "p-0001", (c.x, c.y, c.w, c.h), kind="symbol", cls="accid.flat", region_id=c.id,
                   status="confirmed", origin="symbols-1", confidence=0.7, edited="")
    assert not ops._rejected(Project.open(proj.path).data, "p-0001", "symbol", (c.x, c.y, c.w, c.h))


# ------------------------------------------------------------------- the reading
def test_reading_names_the_letter_of_an_accidental(proj):
    """An accidental is tagged with the letter of the staff step it sits on,
    using the clef in force, the same way a note on that step gets its letter.
    The accidental's role and the note's sounding pitch stay as they were."""
    from lodovico.reading import page_reading
    ops.add_region(proj, "p-0001", [20, int(_y(2) - 20), 16, 40], kind="symbol", cls="clef.G", pos=2)
    flat = ops.add_region(proj, "p-0001", _box(50, 4, w=10, h=22), kind="symbol", cls="accid.flat", pos=4)
    note = ops.add_region(proj, "p-0001", _box(80, 4), kind="symbol", cls="note.semibrevis", pos=4)
    rd = page_reading(proj, "p-0001")
    assert rd["symbols"][flat.id]["pname"] == "b" and rd["symbols"][flat.id]["oct"] == 4
    assert rd["symbols"][flat.id]["role"] == "signature"
    assert rd["symbols"][note.id]["pname"] == "b" and rd["symbols"][note.id]["pitch"] == "b4"
    assert rd["symbols"][note.id]["accid_ges"] == "f"
    # A later sharp on E5 (position 7) is a source accidental on that letter.
    sharp = ops.add_region(proj, "p-0001", _box(120, 7, w=8, h=16), kind="symbol", cls="accid.sharp", pos=7)
    e = ops.add_region(proj, "p-0001", _box(140, 7), kind="symbol", cls="note.semibrevis", pos=7)
    rd2 = page_reading(proj, "p-0001")
    assert rd2["symbols"][sharp.id]["pname"] == "e" and rd2["symbols"][sharp.id]["oct"] == 5
    assert rd2["symbols"][sharp.id]["role"] == "source"
    assert rd2["symbols"][e.id]["accid_ges"] == "s"


def test_reading_honours_the_users_key_signature_choice(proj):
    """G2, B-flat signature, then a flat on E before the first note. Marking
    that E-flat not a key signature leaves later E notes natural, except the
    E the flat belongs to. Marking a later accidental as a key signature
    makes it apply along the staff."""
    from lodovico.reading import page_reading
    # G clef on the second line (position 2). Positions: E5 = 7, B4 = 4.
    ops.add_region(proj, "p-0001", [20, int(_y(2) - 20), 16, 40], kind="symbol", cls="clef.G", pos=2)
    ops.add_region(proj, "p-0001", _box(50, 4, w=10, h=22), kind="symbol", cls="accid.flat", pos=4)
    eflat = ops.add_region(proj, "p-0001", _box(70, 7, w=10, h=22), kind="symbol", cls="accid.flat", pos=7)
    e1 = ops.add_region(proj, "p-0001", _box(100, 7), kind="symbol", cls="note.semibrevis", pos=7)
    b = ops.add_region(proj, "p-0001", _box(130, 4), kind="symbol", cls="note.semibrevis", pos=4)
    e2 = ops.add_region(proj, "p-0001", _box(160, 7), kind="symbol", cls="note.semibrevis", pos=7)
    rd = page_reading(proj, "p-0001")
    assert rd["symbols"][e1.id]["pitch"] == "e5" and rd["symbols"][e1.id]["accid_ges"] == "f"
    assert rd["symbols"][e2.id]["accid_ges"] == "f"
    assert rd["symbols"][b.id]["accid_ges"] == "f"
    ops.update_region(proj, eflat.id, key_signature=False)
    rd2 = page_reading(proj, "p-0001")
    assert rd2["symbols"][eflat.id]["role"] == "source"
    assert rd2["symbols"][eflat.id]["user_key_signature"] is False
    assert rd2["symbols"][e1.id]["accid_ges"] == "f"
    assert rd2["symbols"][e2.id]["accid_ges"] is None
    assert rd2["symbols"][b.id]["accid_ges"] == "f"
    # A sharp on C after the first note is a source accidental. Marked as a
    # key signature, later C notes are sharp even after the pitch has changed.
    # On G2, C5 is position 5.
    sharp = ops.add_region(proj, "p-0001", _box(190, 5, w=8, h=16), kind="symbol", cls="accid.sharp", pos=5)
    c1 = ops.add_region(proj, "p-0001", _box(210, 5), kind="symbol", cls="note.semibrevis", pos=5)
    d = ops.add_region(proj, "p-0001", _box(240, 6), kind="symbol", cls="note.semibrevis", pos=6)
    c2 = ops.add_region(proj, "p-0001", _box(270, 5), kind="symbol", cls="note.semibrevis", pos=5)
    rd3 = page_reading(proj, "p-0001")
    assert rd3["symbols"][c1.id]["accid_ges"] == "s"
    assert rd3["symbols"][c2.id]["accid_ges"] is None
    ops.update_region(proj, sharp.id, key_signature=True)
    rd4 = page_reading(proj, "p-0001")
    assert rd4["symbols"][sharp.id]["role"] == "signature"
    assert rd4["symbols"][c1.id]["accid_ges"] == "s"
    assert rd4["symbols"][c2.id]["accid_ges"] == "s"
    assert rd4["symbols"][d.id]["pname"] == "d"


def test_reading_honours_the_persons_position_and_heeded(proj):
    from lodovico.reading import measured_position, page_reading
    clef = ops.add_region(proj, "p-0001", [20, TOP + SP, 14, 2 * SP], kind="symbol", cls="clef.C")
    ops.add_region(proj, "p-0001", _box(50, 0), kind="symbol", cls="note.brevis")   # ends the signature
    acc = ops.add_region(proj, "p-0001", _box(80, 3, w=8, h=16), kind="symbol", cls="accid.flat")
    note = ops.add_region(proj, "p-0001", _box(100, 3), kind="symbol", cls="note.semibrevis")
    rd = page_reading(proj, "p-0001")
    assert rd["staves"] == 1
    o = rd["symbols"][note.id]
    base = o["pos"]
    assert o["staff"] == 1 and o["how"] != "user" and rd["symbols"][clef.id].get("clef")
    assert o["accid"] == "f" and o["accid_ges"] == "f" and rd["symbols"][acc.id]["heeded"] is True
    assert measured_position(proj, Project.open(proj.path).data.regions[3]) == base
    ops.update_region(proj, note.id, pos=base + 2)
    ops.update_region(proj, acc.id, pos=base + 2, heeded=False)
    rd2 = page_reading(proj, "p-0001")
    o2 = rd2["symbols"][note.id]
    assert o2["pos"] == base + 2 and o2["how"] == "user"
    assert o2["accid"] == "f" and o2["accid_ges"] is None and o2["heeded"] is False
    assert rd2["symbols"][acc.id]["user_heeded"] is False and rd2["symbols"][acc.id]["heeded"] is False
    # the person's position does not change what the reader measures
    p = Project.open(proj.path)
    assert measured_position(p, next(r for r in p.data.regions if r.id == note.id)) == base
    # a symbol far from the staff is on no staff
    off = ops.add_region(proj, "p-0001", [100, 180, 10, 10], kind="symbol", cls="note.minima")
    assert page_reading(proj, "p-0001")["symbols"][off.id]["staff"] is None


def test_rest_place_is_not_a_pitch_and_a_clef_line_is(proj):
    """A rest remembers the line it was drawn on, and that does not become a pitch.
    A clef's stored position is its line, even when the box sits somewhere else."""
    from lodovico.reading import page_reading
    clef = ops.add_region(proj, "p-0001", _box(20, 0, w=16, h=40), kind="symbol", cls="clef.C", pos=6)
    note = ops.add_region(proj, "p-0001", _box(100, 0), kind="symbol", cls="note.semibrevis", pos=0)
    rest = ops.add_region(proj, "p-0001", _box(160, 4), kind="symbol", cls="rest.minima", pos=12)
    low = ops.add_region(proj, "p-0001", _box(220, 4), kind="symbol", cls="rest.longa.imperfecta", pos=-4)
    assert rest.cls == "rest.minima" and rest.pos == 12 and low.pos == -4
    rd = page_reading(proj, "p-0001")
    assert rd["symbols"][clef.id]["clef"]["line"] == 4
    assert rd["symbols"][note.id]["pitch"] == "d3"          # C4, bottom line, not c4
    for rid in (rest.id, low.id):
        o = rd["symbols"][rid]
        assert "pitch" not in o and o.get("how") != "user" and o.get("pos") == 4
    raw = (proj.path / MEI_FILE).read_bytes()
    assert b"pos:12" in raw and b"pos:-4" in raw


def test_reading_without_staves_or_image(proj):
    from lodovico.reading import page_reading
    n = ops.add_region(proj, "p-0001", _box(100, 3), kind="symbol", cls="note.minima")
    analysis_file(proj, proj.data.page("p-0001")).unlink()
    rd = page_reading(proj, "p-0001")
    assert rd["staves"] == 0 and rd["symbols"][n.id] == {"staff": None}
    with pytest.raises(E.UsageError):
        page_reading(proj, "p-9999")


def test_read_staff_pitches_user_overrides():
    ys = [TOP + i * SP for i in range(5)]
    syms = [{"cls": "clef.C", "box": [20, TOP + SP, 14, 2 * SP]},
            {"cls": "note.brevis", "box": _box(50, 0)},
            {"cls": "accid.sharp", "box": _box(80, 2, w=8, h=16), "user_heeded": False},
            {"cls": "note.minima", "box": _box(100, 2), "user_pos": 2},
            {"cls": "note.minima", "box": _box(140, 2), "user_pos": 6}]
    p = read_staff_pitches(syms, lambda x: ys, SP, None)
    notes = [it for it in p["items"] if "pname" in it]
    notes = notes[1:]
    assert [it["pos"] for it in notes] == [2, 6] and all(it["how"] == "user" for it in notes)
    assert notes[0]["accid"] == "s" and notes[0]["heeded"] is False and notes[0]["accid_ges"] is None
    syms[2]["user_heeded"] = True
    p = read_staff_pitches(syms, lambda x: ys, SP, None, settings={"heed_accidentals": False})
    assert [it for it in p["items"] if "pname" in it][1]["accid_ges"] == "s"
    # nonsense overrides are ignored, never trusted
    syms[3]["user_pos"] = "7"
    syms[4]["user_pos"] = 999
    p = read_staff_pitches(syms, lambda x: ys, SP, None)
    assert all(it["how"] != "user" for it in p["items"] if "pname" in it)


# --------------------------------------------------------------- training data
def test_corrections_exported_as_training_data(proj, tmp_path):
    from lodovico.dataset import export
    ops.set_rights(proj, None, {"licence": "PDM-1.0"})
    s1, s2, s3 = _suggest(proj, [("note.minima", _box(100, 2)), ("note.minima", _box(200, 2)),
                                 ("dot", _box(300, 2))])
    ops.update_region(proj, s1.id, cls="note.semibrevis")
    ops.remove_region(proj, s2.id)
    ops.add_region(proj, "p-0001", _box(500, 1), kind="symbol", cls="note.longa", origin="user-click", pos=1)
    rep = export([Project.open(proj.path)], tmp_path / "ds")
    assert rep["corrections"] == 3 and rep["negatives"] == 1
    corr = json.loads((tmp_path / "ds" / "corrections.json").read_text())["corrections"]
    kinds = sorted((c.get("change"), c["cls"]) for c in corr)
    assert kinds == [("added", "note.longa"), ("changed", "note.semibrevis"), ("deleted", None)]
    split = json.loads((tmp_path / "ds" / "dataset.json").read_text())["images"][0]["split"]
    coco = json.loads((tmp_path / "ds" / f"annotations-{split}.json").read_text())
    by = {a["region_id"]: a for a in coco["annotations"]}
    assert by[s1.id]["was"] == "note.minima" and by[s1.id]["corrected"] is True
    assert s3.id not in by                            # an unchecked suggestion is not training data
    longa = next(a for a in coco["annotations"] if a.get("approx_box"))
    assert longa["pos"] == 1 and longa["origin"] == "user-click"
    assert coco["lodovico_negatives"][0]["bbox"] == [s2.x, s2.y, s2.w, s2.h]


# ----------------------------------------------------------------------- fuzz
FIELDS = st.fixed_dictionaries({}, optional={
    "cls": st.sampled_from(["note.minima", "note.longa", "rest.brevis", "accid.flat", "accid.natural", "dot",
                            "custos", "clef.C", "ligature.recta", "other", "nonsense", ""]),
    "pos": st.one_of(st.none(), st.integers(-30, 40), st.booleans()),
    "heeded": st.one_of(st.none(), st.booleans(), st.integers(0, 2)),
    "step": st.one_of(st.integers(-10, 10), st.booleans()),
    "kind": st.sampled_from(["symbol", "music", "staff"]),
    "status": st.sampled_from(["confirmed", "suggested", "maybe"]),
    "restore": st.one_of(st.none(), st.fixed_dictionaries({}, optional={
        "status": st.sampled_from(["confirmed", "suggested", "x"]),
        "edited": st.sampled_from(["", "2026-12-01T10:00:00Z", "bad", "2026-12-01T10:00:00+09:00"]),
        "was": st.sampled_from(["", "note.minima", "zzz"])})),
})


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(edits=st.lists(FIELDS, min_size=1, max_size=6))
def test_fuzz_edits_keep_the_project_valid(proj, edits):
    r = ops.add_region(proj, "p-0001", _box(100, 2), kind="symbol", cls="note.minima")
    for e in edits:
        kw = dict(e)
        if "pos" not in kw:
            kw["pos"] = ops.UNSET
        try:
            ops.update_region(proj, r.id, measure=lambda reg: 2, **kw)
        except E.LodovicoError:
            pass
    p = Project.open(proj.path)
    raw = (p.path / MEI_FILE).read_bytes()
    assert mei.schema_errors(raw) == []
    for reg in p.data.regions:
        assert reg.model_validate(reg.model_dump()) == reg
    ops.remove_region(proj, r.id)


# ------------------------------------------------------------------------ API
def test_api_correction_round_trip(proj, tmp_path):
    from fastapi.testclient import TestClient
    from lodovico.service import create_app
    T = "corr-token"
    Hd = {"X-Lodovico-Token": T}
    with TestClient(create_app(T), base_url="http://127.0.0.1") as c:
        h = c.post("/api/session/open", json={"path": str(proj.path)}, headers=Hd).json()["handle"]
        ops.add_region(proj, "p-0001", [20, TOP + SP, 14, 2 * SP], kind="symbol", cls="clef.C")
        s = _suggest(proj, [("note.semibrevis", _box(100, 3))])[0]
        r = c.patch(f"/api/p/{h}/regions/{s.id}", json={"step": 1}, headers=Hd)
        assert r.status_code == 200, r.text
        base = r.json()["pos"] - 1
        assert r.json()["status"] == "confirmed" and r.json()["edited"]
        assert c.get(f"/api/p/{h}/pages/p-0001/reading", headers=Hd).json()["symbols"][s.id]["how"] == "user"
        # a label change leaves the position alone; pos: null goes back to the measurement
        assert c.patch(f"/api/p/{h}/regions/{s.id}", json={"label": "x"}, headers=Hd).json()["pos"] == base + 1
        assert c.patch(f"/api/p/{h}/regions/{s.id}", json={"pos": None}, headers=Hd).json()["pos"] is None
        # undo: everything back as the reader left it
        r = c.patch(f"/api/p/{h}/regions/{s.id}", json={"label": "", "restore": {"status": "suggested", "edited": "", "was": ""}},
                    headers=Hd)
        assert r.json() == s.model_dump()
        assert c.patch(f"/api/p/{h}/regions/{s.id}", json={"step": 0}, headers=Hd).status_code == 400
        assert c.patch(f"/api/p/{h}/regions/{s.id}", json={"heeded": True}, headers=Hd).status_code == 400
        ops.set_rights(proj, None, {"licence": "PDM-1.0"})
        c.patch(f"/api/p/{h}/regions/{s.id}", json={"cls": "note.minima"}, headers=Hd)
        r = c.post(f"/api/p/{h}/export/training", json={"out": str(tmp_path / "train")}, headers=Hd)
        assert r.status_code == 200 and r.json()["corrections"] >= 1, r.text
        assert (tmp_path / "train" / "corrections.json").is_file()
        r = c.post(f"/api/p/{h}/export/training", json={"out": str(proj.path / "derived" / "ds")}, headers=Hd)
        assert r.status_code == 400

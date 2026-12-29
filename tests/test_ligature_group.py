"""Hand-made ligature groups: stored on the notes, read as one ligature, written as MEI."""
from lodovico import mei, ops, voice
from lodovico.importer import import_files
from lodovico.project import MEI_FILE, Project
from lodovico.rhythm.from_symbols import tokens_from_symbols
from lodovico.rhythm.ligature import species

from conftest import png_bytes


def test_ligature_group_round_trips_and_keeps_own_values(project, write):
    import_files(project, [write("page.png", png_bytes(400, 200, color=255))])
    p = Project.open(project.path)
    a = ops.add_region(p, "p-0001", (40, 40, 16, 12), kind="symbol", cls="note.brevis", pos=4, ligature="lig-a")
    b = ops.add_region(p, "p-0001", (70, 36, 16, 12), kind="symbol", cls="note.brevis", pos=5, ligature="lig-a")
    raw = (p.path / MEI_FILE).read_bytes()
    assert b"ligature:lig-a" in raw
    back = {x["id"]: x for x in mei.facsimile_from_mei(raw)["regions"]}
    assert back[a.id]["ligature"] == "lig-a" and back[b.id]["ligature"] == "lig-a"
    toks, src, _ = tokens_from_symbols([
        {"cls": "note.brevis", "box": [40, 40, 16, 12], "ligature": "lig-a", "pos": 4},
        {"cls": "note.brevis", "box": [70, 36, 16, 12], "ligature": "lig-a", "pos": 5},
    ])
    assert toks[0]["t"] == "lig" and len(toks[0]["notes"]) == 2
    sps, review, _ = species(toks[0]["notes"])
    assert sps == ["B", "B"] and review == []
    assembled = voice.assemble([{
        "n": 1,
        "symbols": [
            {"cls": "clef.C", "box": [10, 30, 12, 20], "id": "c1"},
            {"cls": "note.brevis", "box": [40, 40, 16, 12], "id": a.id, "ligature": "lig-a", "user_pos": 4},
            {"cls": "note.brevis", "box": [70, 36, 16, 12], "id": b.id, "ligature": "lig-a", "user_pos": 5},
        ],
        "line_ys_at": lambda x: [40, 52, 64, 76, 88],
        "space": 12,
    }])
    notes = [e for e in assembled["staves"][0]["events"] if e.get("kind") == "note"]
    assert notes[0].get("ligature") == notes[1].get("ligature") == 1
    mei_bytes = voice.to_mei(assembled)
    assert b"<ligature" in mei_bytes

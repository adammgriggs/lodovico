"""Edition import (MuseScore): ties, rests across barlines, the editor's accidental tags,
hostile input, MEI output and the alignment with a reading of the source."""
from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from fractions import Fraction as Fr
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

from lodovico import errors as E, mei, voice
from lodovico.editions import read_edition, read_mscx, read_mscz, to_voice
from lodovico.editions.align import align
from lodovico.editions.mensural import rest_parts, spell

ROOT = Path(__file__).resolve().parents[1]


def _private_file(*parts: str) -> Path:
    root = os.environ.get("LODOVICO_PRIVATE_FIXTURES")
    if not root:
        return Path()
    return Path(root).joinpath(*parts)


EDITION = _private_file("editions", "70f2b296802a2982c21f38db537fb5a2ed21dce103e77ea2d143f5711557ce2a.mscx")

TPC = {("c", 0): 14, ("d", 0): 16, ("e", 0): 18, ("f", 0): 13, ("g", 0): 15, ("a", 0): 17, ("b", 0): 19,
       ("f", 1): 20, ("c", 1): 21, ("b", -1): 12}
MIDI = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}


def note(p, dur, *, octave=4, alter=0, dots=0, tie_next=False, tie_prev=False, text=None, printed=None):
    midi = 12 * (octave + 1) + MIDI[p] + alter
    sp = ""
    if tie_next:
        sp += "<Spanner type=\"Tie\"><Tie/><next><location><measures>1</measures></location></next></Spanner>"
    if tie_prev:
        sp += "<Spanner type=\"Tie\"><prev><location><measures>-1</measures></location></prev></Spanner>"
    acc = f"<Accidental><subtype>{printed}</subtype></Accidental>" if printed else ""
    t = f"<StaffText><text>{text}</text></StaffText>" if text else ""
    d = f"<dots>{dots}</dots>" if dots else ""
    return (f"{t}<Chord>{d}<durationType>{dur}</durationType><Note>{acc}{sp}<pitch>{midi}</pitch>"
            f"<tpc>{TPC[(p, alter)]}</tpc></Note></Chord>")


def rest(dur, length=None):
    if dur == "measure":
        return f"<Rest><durationType>measure</durationType><duration>{length or '2/2'}</duration></Rest>"
    return f"<Rest><durationType>{dur}</durationType></Rest>"


def score(measures, title="T", movement=None, clef="C1", mm=None):
    ms = []
    for k, m in enumerate(measures):
        if mm and k in mm:
            n = mm[k]
            ms.append(f"<Measure len=\"{2 * n}/2\"><multiMeasureRest>{n}</multiMeasureRest><voice>"
                      f"{rest('measure', f'{2 * n}/2')}</voice></Measure>")
        head = (f"<Clef><concertClefType>{clef}</concertClefType></Clef><TimeSig><sigN>2</sigN><sigD>2</sigD></TimeSig>"
                if k == 0 else "")
        ms.append(f"<Measure><voice>{head}{m}</voice></Measure>")
    meta = f'<metaTag name="movementTitle">{movement}</metaTag>' if movement else ""
    return (f"<?xml version=\"1.0\"?><museScore version=\"3.02\"><Score>{meta}<Part><Staff id=\"1\"/>"
            f"<trackName>Cantus</trackName></Part><Staff id=\"1\"><VBox><Text><style>Title</style><text>{title}</text>"
            f"</Text></VBox>{''.join(ms)}</Staff></Score></museScore>").encode()


def events(v):
    return [e for e in v["staves"][0]["events"] if e["kind"] in ("note", "rest")]


def test_ties_merge_into_mensural_values():
    v = to_voice(read_mscx(score([
        note("g", "whole", tie_next=True), note("g", "whole", tie_prev=True),               # B
        note("a", "half") + note("b", "half", tie_next=True), note("b", "half", tie_prev=True) + note("c", "half", octave=5),
        note("d", "whole", tie_next=True), note("d", "half", tie_prev=True) + note("e", "half"),   # S. then M
    ])))
    got = [(e["dur"], e["pname"], str(e["minims"])) for e in events(v)]
    assert got == [("brevis", "g", "4"), ("minima", "a", "1"), ("semibrevis", "b", "2"), ("minima", "c", "1"),
                   ("semibrevis", "d", "3"), ("minima", "e", "1")]
    assert v["stats"]["ties_merged"] == 3
    kinds = [e["kind"] for e in v["staves"][0]["events"]]
    assert kinds.count("dot") == 1                         # the dotted semibreve


def test_tie_sum_without_mensural_value_is_kept_and_flagged():
    v = to_voice(read_mscx(score([note("g", "whole", tie_next=True),
                                  note("g", "half", dots=1, tie_prev=True, tie_next=False) + note("a", "quarter")])))
    # 2 + 1.5 = 3.5 minims: no single value
    assert any(f["code"] == "NO_MENSURAL_VALUE" for f in v["flags"])
    assert [str(e["minims"]) for e in events(v)][:2] == ["2", "3/2"]


def test_rests_rejoined_across_barlines_on_the_grid():
    v = to_voice(read_mscx(score([
        note("g", "whole"), rest("measure"), rest("measure") + "", rest("measure"),       # S, then 6 minims of rest
        note("a", "half") + rest("half"), rest("half") + note("b", "half"),               # M rests across a barline
        rest("half") + rest("half"),                                                     # inside one measure: kept
    ])))
    rs = [(e["dur"], str(e["start"]), e["edition"]["reconstructed"]) for e in events(v) if e["kind"] == "rest"]
    assert rs[:2] == [("semibrevis", "2", True), ("brevis", "4", True)]          # S then B, as printed
    assert rs[2] == ("semibrevis", "9", True) or rs[2][0] == "minima"
    assert rs[-2:] == [("minima", "12", False), ("minima", "13", False)]
    assert v["stats"]["rest_runs_rejoined"] == 2


def test_multimeasure_rest_boxes_are_skipped():
    ed = read_mscx(score([rest("measure"), rest("measure"), rest("measure"), note("g", "whole")], mm={0: 3}))
    assert ed.staves["1"]["measures"] == 4
    v = to_voice(ed)
    assert [(e["dur"]) for e in events(v)] == ["brevis", "semibrevis", "semibrevis"]
    assert v["stats"]["total_minims"] == "8"


def test_rest_parts():
    assert rest_parts(Fr(0), Fr(12)) == [Fr(8), Fr(4)]
    assert rest_parts(Fr(2), Fr(6)) == [Fr(2), Fr(4)]
    assert rest_parts(Fr(1), Fr(3)) == [Fr(1), Fr(2)]


def test_editor_accidental_tags_and_mei():
    v = to_voice(read_mscx(score([
        note("f", "half", alter=1, text="\\sa", printed="accidentalSharp") + note("f", "half", alter=1, text="\\rpt"),
        note("c", "half", octave=5, alter=1, printed="accidentalSharp") + note("b", "half", alter=-1, text="\\sa"),
    ])))
    s = v["stats"]
    assert (s["sa"], s["rpt"], s["untagged_accidentals"]) == (2, 1, 1)
    roles = [e["accid_role"] for e in events(v)]
    assert roles == ["source", "repetition", "untagged", "source"]
    assert any(f["code"] == "ACCIDENTAL_UNTAGGED" for f in v["flags"])
    data = voice.to_mei(v, title="x")
    assert mei.schema_errors(data) == []
    assert data.count(b'<accid accid="s" accid.ges="s"/>') == 1
    assert data.count(b'<accid accid.ges="s" func="edit" type="repetition"/>') == 1
    assert data.count(b'<accid accid.ges="s" func="edit" type="untagged"/>') == 1
    assert data.count(b'<accid accid="f" accid.ges="f"/>') == 1


def test_title_override_and_warning():
    ed = read_mscx(score([note("g", "whole")], title="Iubilemus singuli", movement="Cantate Domino"))
    assert ed.title == "Iubilemus singuli" and any("disagree" in w for w in ed.warnings)
    v = to_voice(ed, title="Jubilemus singuli")
    assert v["title"] == "Jubilemus singuli" and v["title_overridden"] and v["title_in_file"] == "Iubilemus singuli"


def test_spelling():
    assert spell(66, 20) == ("f", 4, 1) and spell(70, 12) == ("b", 4, -1) and spell(60, 14) == ("c", 4, 0)
    assert spell(72, 26) == ("b", 4, 1)          # B sharp keeps its octave


@pytest.mark.parametrize("data", [
    b"", b"not xml at all", b"<html/>", b"<museScore/>",
    b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "boom">]><museScore><Score/></museScore>',
    b'<museScore><Score><Staff id="1"><Measure len="1/0"><voice/></Measure></Staff></Score></museScore>',
    b'<museScore><Score><Staff id="1"><Measure><voice><Rest><durationType>measure</durationType>'
    b'<duration>-3/2</duration></Rest></voice></Measure></Staff></Score></museScore>',
])
def test_hostile_or_broken_input_is_refused_cleanly(data):
    with pytest.raises(E.LodovicoError):
        read_mscx(data)


def test_odd_but_readable_input_gives_warnings():
    data = (b'<museScore><Score><Staff id="1"><Measure><voice><Chord><durationType>weird</durationType></Chord>'
            b'<Chord><durationType>half</durationType></Chord>'
            b'<Chord><durationType>half</durationType><Note><pitch>999</pitch><tpc>14</tpc></Note></Chord>'
            b'<StaffText><text>\\sa</text></StaffText></voice></Measure></Staff></Score></museScore>')
    ed = read_mscx(data)
    assert len(ed.warnings) >= 3 and ed.staves["1"]["events"] == []
    to_voice(ed)


def test_size_limits_and_zip(tmp_path):
    from lodovico.editions import mscx
    with pytest.raises(E.TooLarge):
        read_mscx(b" " * (mscx.MAX_BYTES + 1))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml", "<container/>")
        z.writestr("score.mscx", score([note("g", "whole")]))
    ed = read_mscz(buf.getvalue())
    assert ed.fmt.startswith("mscz/") and len(ed.staves["1"]["events"]) == 1
    big = io.BytesIO()
    with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("score.mscx", b"<" + b"a" * (mscx.MAX_BYTES + 10))       # compresses well, unpacks big
    with pytest.raises(E.TooLarge):
        read_mscz(big.getvalue())
    for bad in (b"PK\x03\x04garbage", b"", b"x" * 100):
        with pytest.raises(E.LodovicoError):
            read_mscz(bad)
    with zipfile.ZipFile(tmp_path / "none.mscz", "w") as z:
        z.writestr("readme.txt", "no score")
    with pytest.raises(E.InputRejected):
        read_edition(tmp_path / "none.mscz")
    (tmp_path / "x.xml").write_text("<a/>")
    with pytest.raises(E.UsageError):
        read_edition(tmp_path / "x.xml")


ELEMS = st.sampled_from([
    note("g", "half"), note("a", "whole", tie_next=True), note("a", "whole", tie_prev=True), rest("half"),
    rest("measure"), note("f", "quarter", alter=1, text="\\sa", printed="accidentalSharp"),
    note("b", "eighth", alter=-1, text="\\rpt"), "<StaffText><text>\\sa</text></StaffText>",
    "<Chord><durationType>half</durationType></Chord>", "<Rest><durationType>breve</durationType></Rest>",
    "<Tuplet><normalNotes>2</normalNotes><actualNotes>3</actualNotes></Tuplet>", "<endTuplet/>", "<Beam/>",
])


@hsettings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(st.lists(ELEMS, max_size=6).map("".join), min_size=1, max_size=12))
def test_fuzz_never_crashes(measures):
    try:
        ed = read_mscx(score(measures))
    except E.LodovicoError:
        return
    v = to_voice(ed)
    data = voice.to_mei(v, title="fuzz")
    assert mei.schema_errors(data) == []
    total = sum((e["minims"] for e in events(v)), Fr(0))
    assert str(total) == v["stats"]["total_minims"]


def test_alignment_classes():
    def ev(kind, m, p=None, o=4, acc=None, dur="minima", role=None):
        e = {"kind": kind, "minims": Fr(m), "dur": dur}
        if p:
            e.update(pname=p, oct=o, accid_ges=acc, accid_role=role)
        return e
    ed = [ev("rest", 2, dur="semibrevis"), ev("note", 1, "g"), ev("note", 1, "f", acc="s", role="repetition"),
          ev("note", 2, "a", dur="semibrevis"), ev("note", 4, "g", dur="brevis")]
    rd = [ev("note", 1, "g"), ev("note", 1, "f"), ev("note", 1, "b"), ev("note", 8, "g", dur="longa")]
    a = align(rd, ed)
    cls = [p["class"] for p in a["pairs"]]
    assert cls == ["agree", "editorial_accidental", "value_and_pitch", "final_long_shortened"]
    assert a["agreement"] == 0.75
    assert align([], ed)["reading_events"] == 0


def test_rests_regrouped_count_with_the_agreements():
    """Iubilemus: the partbook's semibreve + longa + semibreve rest is longa + breve in the
    edition: the same silence written otherwise, not a misreading."""
    def ev(kind, m, p=None, dur="minima"):
        e = {"kind": kind, "minims": Fr(m), "dur": dur}
        if p:
            e.update(pname=p, oct=4, accid_ges=None)
        return e
    ed = [ev("note", 2, "g"), ev("rest", 8, dur="longa"), ev("rest", 4, dur="brevis"), ev("note", 2, "a")]
    rd = [ev("note", 2, "g"), ev("rest", 2), ev("rest", 8), ev("rest", 2), ev("note", 2, "a")]
    a = align(rd, ed)
    cls = [p["class"] for p in a["pairs"]]
    assert cls.count("rests_regrouped") >= 2 and "value" not in cls and a["agreement"] == 1.0
    # a different total is a real difference
    rd2 = [ev("note", 2, "g"), ev("rest", 2), ev("rest", 8), ev("note", 2, "a")]
    a2 = align(rd2, ed)
    assert "rests_regrouped" not in [p["class"] for p in a2["pairs"]] and a2["agreement"] < 1.0


@pytest.mark.skipif(not EDITION.is_file(), reason="the hand-checked edition is not on this machine")
def test_private_edition_iubilemus_against_gabrieli():
    ed = read_edition(EDITION)
    v = to_voice(ed, title="Iubilemus singuli")
    s = v["stats"]
    assert (s["notes_in"], s["rests_in"], s["measures"]) == (240, 51, 157)
    assert (s["sa"], s["rpt"], s["untagged_accidentals"], s["ties_merged"]) == (6, 7, 3, 20)
    assert s["total_minims"] == "314"
    assert mei.schema_errors(voice.to_mei(v, title=v["title"])) == []
    sys.path.insert(0, str(ROOT / "tools"))
    import align_edition
    rep, *_ = align_edition.run(EDITION)
    s1, s9 = rep["staves"]
    assert s1["agreement"] == 1.0 and s1["edition_span"][0] == 1
    assert s9["agreement"] == 1.0 and s9["counts"].get("final_long_shortened") == 1
    json.dumps(rep, default=str)


def test_align_tolerates_notes_without_pitch():
    """A reading with a note whose pitch is unknown (no clef) must not crash the alignment."""
    from lodovico.editions.align import align
    r = [{"kind": "note", "minims": "2", "pname": None, "oct": None}, {"kind": "note", "minims": "2", "pname": "c", "oct": 4}]
    e = [{"kind": "note", "minims": "2", "pname": "d", "oct": 4}, {"kind": "note", "minims": "2", "pname": "c", "oct": 4}]
    a = align(r, e)
    assert a["reading_events"] == 2 and a["counts"].get("agree") == 1


def test_untagged_restatement_of_a_tagged_accidental_is_no_claim():
    # MuseScore restates an accidental in every bar; a bare restatement of the tagged one in the
    # bar before is neither a source nor an editorial accidental
    v = to_voice(read_mscx(score([
        note("b", "half", alter=-1, text="\\sa", printed="accidentalFlat") + note("b", "half", alter=-1, text="\\rpt"),
        note("b", "half", alter=-1, printed="accidentalFlat") + note("g", "half"),          # restated
        note("b", "half", alter=-1, printed="accidentalFlat") + note("g", "half"),          # chain: restated
        note("g", "whole"),
        note("g", "whole"),
        note("b", "half", alter=-1, printed="accidentalFlat") + note("g", "half"),          # 3 bars later: untagged
        note("b", "half") + note("b", "half", alter=-1, printed="accidentalFlat"),          # after a natural: untagged
    ])))
    s = v["stats"]
    assert (s["sa"], s["rpt"], s["restatements"], s["untagged_accidentals"]) == (1, 1, 2, 2)
    assert s["printed_on_sa"] == 1 and s["printed_untagged"] == 2 and s["printed_restatements"] == 2
    roles = [e["accid_role"] for e in events(v) if e.get("alter")]
    assert roles == ["source", "repetition", "restatement", "restatement", "untagged", "untagged"]
    assert sum(f["code"] == "ACCIDENTAL_RESTATED" for f in v["flags"]) == 2
    data = voice.to_mei(v, title="x")
    assert data.count(b'type="restatement"') == 2 and mei.schema_errors(data) == []


def test_printed_accidental_on_rpt_is_a_restatement_not_a_source_one():
    # Iubilemus Bassus: two printed in the source (2x \sa); MuseScore shows a third flat on a
    # \rpt note in the next bar
    v = to_voice(read_mscx(score([
        note("c", "whole", octave=3, alter=1, text="\\sa", printed="accidentalSharp"),
        note("b", "half", octave=2, alter=-1, text="\\sa", printed="accidentalFlat")
        + note("b", "half", octave=2, alter=-1, text="\\rpt"),
        note("b", "half", octave=2, alter=-1, text="\\rpt", printed="accidentalFlat") + note("g", "half", octave=2),
    ], clef="F")))
    s = v["stats"]
    assert (s["sa"], s["rpt"], s["untagged_accidentals"]) == (2, 2, 0)
    assert (s["printed_in_edition"], s["printed_on_sa"], s["printed_on_rpt"], s["printed_restatements"]) == (3, 2, 1, 1)


def test_ligature_brackets_become_mei_ligatures():
    v = to_voice(read_mscx(score([
        note("f", "whole", text="\\ligOn"),
        note("e", "whole", text="\\ligOff"),
        note("d", "whole"),
        note("a", "half", text="\\ligOn") + note("g", "half"),
        note("f", "whole", text="\\ligOff"),
    ])))
    ligs = [e.get("ligature") for e in events(v)]
    assert ligs == [1, 1, None, 2, 2, 2]
    assert v["stats"]["ligatures"] == 2 and v["stats"]["other_texts"] == []
    assert not [f for f in v["flags"] if f["code"].startswith("LIGATURE")]
    data = voice.to_mei(v, title="x")
    assert mei.schema_errors(data) == []
    root = mei.parse_safe(data, "t")
    ns = {"m": "http://www.music-encoding.org/ns/mei"}
    ls = root.findall(".//m:ligature", ns)
    assert [len(x.findall("m:note", ns)) for x in ls] == [2, 3]
    assert [n.get("pname") for n in ls[0].findall("m:note", ns)] == ["f", "e"]


def test_ligature_bracket_problems_are_flagged():
    v = to_voice(read_mscx(score([
        note("f", "whole", text="\\ligOff"),                    # closes nothing
        note("f", "half", text="\\ligOn") + rest("half"),       # a rest inside
        note("e", "whole", text="\\ligOff"),
        note("d", "whole", text="\\ligOn"),                     # one note, never closed
    ])))
    codes = [f["code"] for f in v["flags"] if f["code"].startswith("LIGATURE")]
    assert codes == ["LIGATURE_OFF_ALONE", "LIGATURE_HAS_REST", "LIGATURE_NOT_CLOSED"]
    assert mei.schema_errors(voice.to_mei(v, title="x")) == []


def test_ligature_membership_in_the_alignment():
    def ev(p, lig=None):
        e = {"kind": "note", "minims": Fr(2), "dur": "semibrevis", "pname": p, "oct": 4}
        if lig is not None:
            e["ligature"] = lig
        return e
    ed = [ev("f", 1), ev("e", 1), ev("d"), ev("c", 2), ev("d", 2), ev("g"), ev("a")]
    rd = [ev("f", 7), ev("e", 7), ev("d"), ev("c"), ev("d"), ev("g", 8), ev("a", 8)]
    a = align(rd, ed)
    res = {(x["side"], x["ligature"]): x["result"] for x in a["ligatures"]}
    assert res == {("edition", 1): "agree", ("edition", 2): "missed", ("reading", 8): "extra"}
    assert a["ligature_counts"] == {"agree": 1, "missed": 1, "extra": 1, "differ": 0}
    rd2 = [ev("f", 7), ev("e"), ev("d"), ev("c"), ev("d"), ev("g"), ev("a")]
    assert align(rd2, ed)["ligatures"][0]["result"] == "differ"


IUB = _private_file("editions", "iubilemus", "iubilemus_score.mscz")


@pytest.mark.skipif(not IUB.is_file(), reason="the private Iubilemus score is not on this machine")
def test_private_iubilemus_accidentals_and_ligatures():
    ed = read_edition(IUB)
    names = {s["name"]: sid for sid, s in ed.staves.items()}
    want = {"Cantus": (6, 7, 3, 0), "Altus": (7, 7, 2, 1), "Bassus": (2, 2, 0, 1), "Sextus": (3, 0, 0, 0)}
    for name, (sa, rpt, untagged, ligs) in want.items():
        s = to_voice(ed, staff=names[name])["stats"]
        assert (s["sa"], s["rpt"], s["untagged_accidentals"], s["ligatures"]) == (sa, rpt, untagged, ligs), name
    b = to_voice(ed, staff=names["Bassus"])
    assert b["stats"]["printed_on_sa"] == 2 and b["stats"]["printed_restatements"] == 1
    assert [e["pname"] + str(e["oct"]) for e in events(b) if e.get("ligature")] == ["d3", "a2"]


def test_alignment_prefers_keeping_pitches_together():
    # two pairings scoring the same: one pairs notes of the same pitch and different value,
    # the other notes of the same value and different pitch; ours are mostly wrong in value
    def ev(p, m):
        return {"kind": "note", "minims": Fr(m), "dur": "minima" if m == 1 else "semiminima", "pname": p, "oct": 4}
    ed = [ev("g", 1), ev("g", 1), ev("f", 1), ev("e", 1)]
    rd = [ev("g", "1/2"), ev("g", 1), ev("f", 1), ev("f", 1), ev("e", 1)]
    a = align(rd, ed)
    assert "pitch" not in a["counts"], a["counts"]


# ---------------------------------------------------------------------- MuseScore export

def test_export_writes_dots_before_duration_type():
    """MuseScore reads <dots> only before <durationType>. Written the other way
    round, a dotted note is timed without its dot and the bar ends with a
    phantom rest as long as the dot."""
    from xml.etree import ElementTree as ET
    from lodovico.editions.write_mscz import write_mscx
    v = {"staves": [{"n": 1, "signature": {}, "events": [
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "note", "dur": "minima", "pname": "c", "oct": 4, "minims": Fr(3, 2)},
        {"kind": "rest", "dur": "semiminima", "minims": Fr(3, 4)},
        {"kind": "note", "dur": "semiminima", "pname": "d", "oct": 4, "minims": Fr(1, 2)},
    ]}], "flags": [], "mensuration": {"sign": "C"}, "profile": "late16", "title": "Dots"}
    data, _ = write_mscx(v)
    root = ET.fromstring(data)
    dotted = 0
    for el in root.iter():
        if el.tag not in ("Chord", "Rest"):
            continue
        tags = [c.tag for c in el]
        if "dots" in tags:
            dotted += 1
            assert tags.index("dots") < tags.index("durationType"), (el.tag, tags)
    assert dotted == 2
    text = data.decode("utf-8")
    assert text.index("<dots>1</dots>") < text.index("<durationType>half</durationType>")


def test_export_imperfect_breve_before_semibreve_rest_fills_the_bar():
    """A breve before a semibreve rest in O is imperfect, so the bar fills
    and MuseScore does not invent a leftover rest."""
    from xml.etree import ElementTree as ET
    from lodovico.editions.write_mscz import write_mscx
    from lodovico.rhythm import read_voice
    r = read_voice([{"t": "B"}, {"t": "rest", "dur": "S"}], {"sign": "O"})
    v = {"staves": [{"n": 1, "signature": {}, "events": [
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "mensur", "sign": "O"},
        {"kind": "note", "dur": "brevis", "pname": "c", "oct": 4, "minims": r.minims[0]},
        {"kind": "rest", "dur": "semibrevis", "minims": r.minims[1]},
    ]}], "flags": [], "mensuration": {"sign": "O"}, "profile": "late16", "title": "Imperfect"}
    data, _ = write_mscx(v)
    root = ET.fromstring(data)
    rests = [el for el in root.iter() if el.tag == "Rest"]
    notes = [el for el in root.iter() if el.tag == "Chord"]
    measures = [el for el in root.iter() if el.tag == "Measure"]
    assert len(notes) == 1
    assert len(rests) == 1
    assert measures
    durs = [c.find("durationType").text for c in notes + rests if c.find("durationType") is not None]
    assert "breve" in durs
    assert r.minims[0] == Fr(4)


def test_grouped_notes_write_ligature_brackets():
    from lodovico.editions.write_mscz import write_mscx
    v = {"staves": [{"n": 1, "signature": {}, "events": [
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "note", "id": "a", "dur": "brevis", "pname": "c", "oct": 4, "minims": 4, "ligature": 1, "ligOn": True},
        {"kind": "note", "id": "b", "dur": "brevis", "pname": "d", "oct": 4, "minims": 4, "ligature": 1, "ligOff": True},
    ]}], "flags": [], "mensuration": {"sign": "C"}, "profile": "late16", "title": "Lig"}
    data, _ = write_mscx(v)
    assert b"TextLine" in data
    assert b"\\ligOn" in data and b"\\ligOff" in data


def test_export_leaves_out_suggested_symbols(project):
    """A symbol that is still only a suggestion is not shown in Fair copy, so
    the MuseScore export must leave it out as well."""
    from lodovico import ops
    from lodovico.detect import detect_page
    from lodovico.editions.write_mscz import voice_from_pages
    from lodovico.importer import import_files
    from conftest import FIXTURES

    import_files(project, [FIXTURES / "bsb" / "frottole1-2r.jpg"])
    pid = project.data.pages[-1].id
    detect_page(project, pid)
    # Put a confirmed clef and note, and a suggested rest, on the first staff.
    from lodovico.detect import read_layout
    from lodovico.reading import _staff_lines
    lines = _staff_lines(read_layout(project, pid)["layout"]["staves"])
    L = lines[0]
    mid = int(round(L["at"](300)[2]))     # the middle line of the staff, at x = 300
    sp = L["space"]
    h = int(round(sp))
    ops.add_region(project, pid, (300, mid - 2 * h, int(2 * sp), 4 * h), kind="symbol", cls="clef.C", status="confirmed")
    ops.add_region(project, pid, (380, mid - h // 2, int(sp), h), kind="symbol", cls="note.semibrevis", status="confirmed")
    ops.add_region(project, pid, (440, mid - h, int(sp // 2), 2 * h), kind="symbol", cls="rest.semiminima", status="suggested")
    voice = voice_from_pages(project, [pid])
    kinds = [e.get("kind") for s in voice["staves"] for e in s["events"]]
    classes = [e.get("cls") for s in voice["staves"] for e in s["events"]]
    assert "rest" not in kinds, (kinds, classes)
    assert kinds.count("note") == 1, (kinds, classes)

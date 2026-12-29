"""The duration engine (late16 profile): Apel cases, settings, stubs, flags, symbols, fuzz."""
from __future__ import annotations

import json
import subprocess
import sys
from fractions import Fraction as Fr
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

from lodovico import errors as E
from lodovico.rhythm import PROFILES, Settings, read_voice
from lodovico.rhythm.from_symbols import tokens_from_symbols

ROOT = Path(__file__).resolve().parents[1]
FIX = json.loads((ROOT / "tests" / "fixtures" / "rhythm" / "apel_cases_late16.json").read_text(encoding="utf-8"))
CASES = FIX["cases"]


def vals(r):
    return [None if v is None else str(v) for v in r.minims]


def codes(r):
    return {f.code for f in r.flags}


def read(case, **kw):
    return read_voice(case["input"], case["mensuration"], open_end=not case.get("complete_perfections"), **kw)


def test_fixture_counts():
    assert len(CASES) == 101
    assert FIX["counts"] == {"match": 64, "review": 33, "late16_reading": 4}
    assert all(c.get("apel_ref") for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_apel_case(case):
    want = case["late16"]
    r = read(case)
    if want["expect"] == "match":
        assert vals(r) == case["expected"]["minims"]
        snd = case["expected"].get("sounding_minims_integer_valor")
        if snd is not None:
            assert [None if e["sounding"] is None else str(e["sounding"]) for e in r.entries] == snd
        # an in-profile case may only carry the flags the fixture lists (an honest AMBIGUOUS, a CHOICE)
        assert {f.code for f in r.flags if f.severity != "note"} <= set(want.get("flags", [])), [f.code for f in r.flags]
    elif want["expect"] == "late16_reading":
        assert vals(r) == want["minims"]
        if "with_settings" in want:
            assert vals(read(case, settings=want["with_settings"])) == case["expected"]["minims"]
    else:
        assert codes(r) & {"OUT_OF_PROFILE", "PROFILE_STUB"}
        flagged = {k for f in r.flags if f.severity == "review" for k in f.entries}
        # nothing outside the profile gets a silent value
        for k, e in enumerate(r.entries):
            if e["minims"] is not None and e["kind"] == "note":
                assert k not in flagged
    for f in want.get("flags", []):
        assert f in codes(r)


def test_bssb_choice_flagged():
    r = read_voice([{"t": "B"}, {"t": "S"}, {"t": "S"}, {"t": "B"}], {"sign": "O"})
    assert vals(r) == ["4", "2", "2", "4"]
    ch = [f for f in r.flags if f.code == "CHOICE"]
    assert ch and ch[0].rule == "bssb" and ch[0].alternatives
    r2 = read_voice([{"t": "B"}, {"t": "S"}, {"t": "S"}, {"t": "B"}], {"sign": "O"}, settings={"bssb": "alteration"})
    assert vals(r2) == ["6", "2", "4", "6"]


def test_minor_color_setting():
    toks = [{"t": "S", "colored": True}, {"t": "M", "colored": True}, {"t": "S"}]
    a = read_voice(toks, {"sign": "C"})
    b = read_voice(toks, {"sign": "C"}, settings={"minor_color": "triplet"})
    assert vals(a)[:2] == ["3/2", "1/2"]
    assert vals(b)[:2] == ["4/3", "2/3"]
    assert "CHOICE" in codes(a)


def test_cut_c_scale_is_a_note_not_a_choice():
    r = read_voice([{"t": "S"}, {"t": "M"}, {"t": "M"}, {"t": "B"}], {"sign": "C|"})
    assert vals(r) == ["2", "1", "1", "4"]
    assert "CHOICE_SCALE" in codes(r) and "CHOICE" not in codes(r)


def test_sections_and_proportions():
    toks = [{"t": "B"}, {"t": "proport", "num": 3, "written": "3"}, {"t": "S"}, {"t": "S"}, {"t": "S"}]
    r = read_voice(toks, {"sign": "C"})
    snd = [e["sounding"] for e in r.entries]
    assert snd[0] == 4 and sum(snd[1:]) == 4          # sesquialtera: three S in the time of two
    r3 = read_voice(toks, {"sign": "C"}, settings={"bare_3": "tripla"})
    assert sum(e["sounding"] for e in r3.entries[1:]) == 2


def test_settings_validation():
    with pytest.raises(E.UsageError):
        Settings.make({"bssb": "maybe"})
    with pytest.raises(E.UsageError):
        Settings.make({"nonsense": 1})
    with pytest.raises(E.UsageError):
        read_voice([], profile="baroque")
    with pytest.raises(E.UsageError):
        read_voice("BSSB")
    assert Settings.make(None) == Settings()


@pytest.mark.parametrize("profile", [p for p, v in PROFILES.items() if not v["implemented"]])
def test_stub_profiles_read_nothing(profile):
    r = read_voice([{"t": "B"}, {"t": "S"}, {"t": "S"}], {"sign": "O"}, profile=profile)
    assert all(v is None for v in r.minims)
    assert [f.code for f in r.flags] == ["PROFILE_STUB"]


def test_out_of_profile_never_guessed():
    for m in ({"sign": "C."}, {"sign": "O."}, {"sign": "O|"}, {"sign": "C", "prolatio": 3}, {"sign": "C", "modus": 3}):
        r = read_voice([{"t": "S"}, {"t": "M"}, {"t": "M"}], m)
        assert all(v is None for v in r.minims), m
        assert "OUT_OF_PROFILE" in codes(r)


def test_ambiguous_and_total_flags():
    r = read_voice([{"t": "B"}, {"t": "M"}], {"sign": "O"}, open_end=False)
    assert "TOTAL" in codes(r)
    r = read_voice([{"t": "B"}, {"t": "S"}, {"t": "S"}, {"t": "S"}], {"sign": "C", "proport": "3"}, open_end=True)
    assert "AMBIGUOUS" in codes(r)          # open-ended: B perfect, or B imperfected a.p.p.
    r = read_voice([{"t": "B"}, {"t": "S"}, {"t": "S"}, {"t": "S"}], {"sign": "C", "proport": "3"}, open_end=False)
    assert "AMBIGUOUS" not in codes(r) and vals(r) == ["6", "2", "2", "2"]


def test_to_dict_is_json():
    r = read_voice([{"t": "L"}, {"t": "B"}, {"t": "dot"}, {"t": "S"}], {"sign": "O"})
    json.dumps(r.to_dict())


def test_tokens_from_symbols():
    syms = [{"cls": "clef.C", "box": [0, 0, 10, 10]}, {"cls": "mensur.C.slash", "box": [12, 0, 8, 10]},
            {"cls": "note.minima", "box": [40, 0, 8, 10]}, {"cls": "rest.semibrevis", "box": [25, 0, 5, 5]},
            {"cls": "dot", "box": [50, 0, 2, 2]}, {"cls": "note.semiminima", "box": [55, 0, 8, 10]},
            {"cls": "note.brevis.colored", "box": [70, 0, 8, 10]}, {"cls": "rest.longa.perfecta", "box": [80, 0, 4, 9]},
            {"cls": "accid.sharp", "box": [90, 0, 4, 9]}, {"cls": "ligature.obliqua", "box": [95, 0, 20, 9]},
            {"cls": "custos", "box": [120, 0, 4, 9]}]
    toks, src, mens = tokens_from_symbols(syms)
    assert mens == {"sign": "C|"}
    assert [t["t"] for t in toks] == ["rest", "M", "dot", "Sm", "B", "rest", "?ligature.obliqua"]
    assert toks[4]["colored"] and toks[5]["spaces"] == 3
    assert [syms[k]["cls"] for k in src][:2] == ["rest.semibrevis", "note.minima"]
    r = read_voice(toks, mens)
    assert vals(r)[:4] == ["2", "3/2", "1/2", None] or vals(r)[:3] == ["2", "3/2", "1/2"]
    assert "BAD_TOKEN" in codes(r)


# ----------------------------------------------------------------- fuzz: never crash

SPECIES = ["Mx", "L", "B", "S", "M", "Sm", "F", "Sf"]
tok = st.one_of(
    st.fixed_dictionaries({"t": st.sampled_from(SPECIES)},
                          optional={"colored": st.sampled_from([True, False, "half", 1, None]),
                                    "final": st.booleans()}),
    st.fixed_dictionaries({"t": st.just("rest"), "dur": st.sampled_from(SPECIES + ["X", 3])},
                          optional={"spaces": st.integers(-2, 5)}),
    st.just({"t": "dot"}),
    st.fixed_dictionaries({"t": st.just("mensur"), "sign": st.sampled_from(["C", "C|", "O", "O|", "C.", "O.", "Cr", "Q", 7])}),
    st.fixed_dictionaries({"t": st.just("proport")},
                          optional={"num": st.sampled_from([1, 2, 3, 4, 0, -1, "x", 3.5, True]),
                                    "den": st.sampled_from([1, 2, 3, 0, None, "y"])}),
    st.fixed_dictionaries({"t": st.just("lig")},
                          optional={"notes": st.lists(st.dictionaries(
                              st.sampled_from(["dir", "tail", "stem", "shape", "colored", "x"]),
                              st.sampled_from(["up", "down", "left", "right", "obliqua", "recta", True, 0, None, "?"]),
                              max_size=4), max_size=6)}),
    st.just({"t": "vertical_dash"}),
    st.dictionaries(st.text(max_size=3), st.one_of(st.none(), st.integers(), st.text(max_size=3)), max_size=3),
    st.one_of(st.none(), st.integers(), st.text(max_size=4), st.lists(st.integers(), max_size=2)),
)
mens = st.one_of(st.none(), st.integers(), st.fixed_dictionaries(
    {"sign": st.sampled_from(["C", "C|", "O", "O|", "C.", "O.", "Cr", None, 3, "?"])},
    optional={"proport": st.sampled_from([None, 3, "3/2", {"num": 3, "den": 2}, [3, 2], 0, "x"]),
              "tempus": st.sampled_from([2, 3, 5, None, "x"]), "prolatio": st.sampled_from([2, 3, None]),
              "slash": st.booleans()}))


def _no_crash(tokens, m, profile="late16", **kw):
    try:
        r = read_voice(tokens, m, profile=profile, **kw)
    except E.LodovicoError:
        return None
    json.dumps(r.to_dict())
    assert len(r.entries) <= len(tokens) * 8 + 1
    for e in r.entries:
        assert e["minims"] is None or (isinstance(e["minims"], Fr) and e["minims"] >= 0)
    return r


@hsettings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(tok, max_size=40), mens, st.booleans(),
       st.fixed_dictionaries({}, optional={"bssb": st.sampled_from(["imperfection", "alteration"]),
                                           "minor_color": st.sampled_from(["dotted", "triplet"]),
                                           "bare_3": st.sampled_from(["sesquialtera", "tripla"])}))
def test_fuzz_tokens_never_crash(tokens, m, open_end, sett):
    _no_crash(tokens, m, open_end=open_end, settings=sett)


@hsettings(max_examples=200, deadline=None)
@given(st.lists(st.fixed_dictionaries({"cls": st.sampled_from(__import__("lodovico.vocab", fromlist=["x"]).SYMBOL_CLASSES
                                                               if isinstance(__import__("lodovico.vocab", fromlist=["x"]).SYMBOL_CLASSES, list)
                                                               else list(__import__("lodovico.vocab", fromlist=["x"]).SYMBOL_CLASSES)),
                                       "box": st.tuples(st.floats(0, 2000), st.floats(0, 100), st.floats(1, 60), st.floats(1, 60)).map(list)}),
                max_size=60))
def test_fuzz_symbol_sequences_never_crash(syms):
    toks, src, m = tokens_from_symbols(syms)
    assert len(toks) == len(src)
    _no_crash(toks, m)


def test_long_perfect_passage_is_bounded():
    toks = [{"t": "B"}, {"t": "S"}] * 3000
    r = _no_crash(toks, {"sign": "O"})
    assert r is None or len(r.entries) == 6000


def test_gabrieli_page_tool(tmp_path):
    out = tmp_path / "r.json"
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "rhythm_page.py"), "--no-model", "--json", str(out)],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    rep = json.loads(out.read_text())
    s1, s9 = rep["staves"]
    assert s1["mensuration"] == "C|" and s1["long_values_off_beat"] == 0
    assert s9["grid_from"].startswith("the final long")
    assert all(f["severity"] != "review" for s in rep["staves"] for f in s["flags"])


def test_gabrieli_corrections_regression():
    """Owner reviews t71u/t72u: two fusae on staff 1, two semiminim rests on staff 9."""
    syms = json.loads((ROOT / "tests/fixtures/symbols/symbols.json").read_text(encoding="utf-8"))[
        "pages"]["onb/gabrieli_ss1597_c32.jpg"]["symbols"]
    by_x = {(round(s["box"][0]), s["box"][1] < 300): s["cls"] for s in syms}
    assert by_x[(966, True)] == by_x[(990, True)] == "note.fusa"
    assert by_x[(377, False)] == by_x[(556, False)] == "rest.semiminima"
    sys.path.insert(0, str(ROOT / "tools"))
    import rhythm_page as rp
    rep = rp.evaluate(model=False)
    s1, s9 = rep["staves"]
    assert s1["values_off_minim_grid"] == 0 and s1["long_values_off_beat"] == 0
    assert s1["total_minims"] == "26" and s9["total_minims"] == "40"


def test_gabrieli_owner_verified_reading():
    """Owner t75u: staff 1 = 26 minims, staff 9 = 40 minims; the syncopations are written, not errors."""
    sys.path.insert(0, str(ROOT / "tools"))
    import rhythm_page as rp
    path = ROOT / "tests/fixtures/rhythm/gabrieli_c32_verified.json"
    if not path.is_file():
        pytest.skip("verified Gabrieli reading is not in this tree")
    ver = json.loads(path.read_text(encoding="utf-8"))
    assert [s["total_minims"] for s in ver["staves"]] == ["26", "40"]
    rep = rp.evaluate(model=False)
    for row, v in zip(rep["staves"], ver["staves"]):
        assert row["matches_verified"], row["staff"]
        assert row["total_minims"] == v["total_minims"]
        assert row["unexplained_off_grid"] == []
    s9 = rep["staves"][1]
    assert len(s9["verified_syncopations"]) == 5          # three alleluia figures' minims + one, the closing S
    assert [e["x"] for e in ver["staves"][1]["valid_syncopations"]][-1] == 996


def test_breve_before_semibreve_rest_is_imperfect_in_triple_time():
    r = read_voice([{"t": "B"}, {"t": "rest", "dur": "S"}, {"t": "S"}], {"sign": "O"})
    assert vals(r)[0] == "4"


def test_two_breves_stay_perfect_in_triple_time():
    r = read_voice([{"t": "B"}, {"t": "B"}], {"sign": "O"})
    assert vals(r) == ["6", "6"]


def test_unreadable_then_breve_and_semibreve_rest_still_imperfects():
    r = read_voice([{"t": "rest", "dur": "X"}, {"t": "B"}, {"t": "rest", "dur": "S"}], {"sign": "O"})
    assert vals(r)[-2] == "4"


def test_black_minim_read_as_semiminim_in_late16_but_not_in_minor_colour():
    """Iubilemus partbooks: the model's 'coloured minim' is the semiminim's shape (filled head, no
    flag); every one of the 40 aligned with the owner's edition is a semiminim there."""
    def s(cls, x):
        return {"cls": cls, "box": [x, 0, 8, 30]}
    syms = [s("note.minima.colored", 10), s("note.minima.colored", 20), s("note.minima", 30)]
    toks, _, _ = tokens_from_symbols(syms, black_minim="semiminima")
    assert [t["t"] for t in toks] == ["Sm", "Sm", "M"] and toks[0].get("black_minim")
    toks, _, _ = tokens_from_symbols(syms)
    assert toks[0] == {"t": "M", "colored": True}
    # minor colour: black semibreve + black minim stays a coloured pair
    syms = [s("note.semibrevis.colored", 10), s("note.minima.colored", 20)]
    toks, _, _ = tokens_from_symbols(syms, black_minim="semiminima")
    assert toks[1] == {"t": "M", "colored": True}
    with pytest.raises(ValueError):
        tokens_from_symbols(syms, black_minim="x")

"""LilyPond import (lodovico.editions.lilypond): pitch modes, values, ties, the owner's tags,
staves, printed accidentals, measures, and hostile input (no Scheme evaluated, limits, fuzz)."""
from __future__ import annotations

from fractions import Fraction as Fr
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st

from lodovico import errors as E, mei, voice
from lodovico.editions import lilypond as L, read_edition, read_ly, to_voice
from lodovico.editions.mensural import spell


def evs(ed, sid="1"):
    return ed.staves[sid]["events"]


def names(ed, sid="1"):
    out = []
    for e in evs(ed, sid):
        if e.kind == "rest":
            out.append("r")
        else:
            letter, octave, alter = spell(e.pitch, e.tpc)
            out.append(f"{letter}{ {1: 's', -1: 'f', 0: '', 2: 'x', -2: 'ff'}[alter]}{octave}")
    return out


def durs(ed, sid="1"):
    return [e.dur for e in evs(ed, sid)]


def test_absolute_relative_and_fixed_give_the_same_pitches():
    want = ["c4", "d4", "b3", "fs4", "c5", "g3", "bf3"]
    absolute = read_ly("{ c'4 d' b fis' c'' g bes }")
    relative = read_ly("\\relative c' { c4 d b fis' c' g, bes }")
    no_start = read_ly("\\relative { c'4 d b fis' c' g, bes }")      # first note as absolute
    fixed = read_ly("\\fixed c' { c4 d b, fis c' g, bes, }")
    for ed in (absolute, relative, no_start, fixed):
        assert names(ed) == want, names(ed)
    # chords: the reference after a chord is its first note; within it, each from the one before
    ed = read_ly("\\relative c' { <c e g>2 d }")
    assert names(ed) == ["c4", "d4"] and evs(ed)[0].chord_size == 3
    # an octave check puts a note in the octave it names
    ed = read_ly("\\relative c' { c4 g=' }")
    assert names(ed) == ["c4", "g4"] and any("octave check" in w for w in ed.warnings)
    assert names(read_ly("\\transpose c d { c'4 fis' }")) == ["d4", "gs4"]


def test_note_name_languages():
    assert names(read_ly('\\language "english" { cs\'4 bf ef\' }')) == ["cs4", "bf3", "ef4"]
    assert names(read_ly('\\language "deutsch" { h4 b }')) == ["b3", "bf3"]
    assert names(read_ly('\\language "italiano" { do\'4 sib red\' }')) == ["c4", "bf3", "ds4"]
    with pytest.raises(E.InputRejected):
        read_ly('\\language "klingon" { c4 }')


def test_mensural_values_dots_multipliers_and_tuplets():
    ed = read_ly("{ c'\\breve c'\\longa c'\\maxima c'1. c'2.. c' c'4*2 c'8*3/2 r\\breve. }")
    assert durs(ed) == [Fr(2), Fr(4), Fr(8), Fr(3, 2), Fr(7, 8), Fr(7, 8), Fr(1, 2), Fr(3, 16), Fr(3)]
    ed = read_ly("{ \\tuplet 3/2 { c'4 d' e' } \\times 2/3 { f'4 g' a' } }")
    assert durs(ed) == [Fr(1, 6)] * 6
    with pytest.raises(E.InputRejected):
        read_ly("{ c'3 }")                       # no note value


def test_ties_merge_into_one_value_in_the_voice():
    ed = read_ly("\\relative c'' { \\time 2/2 c1 ~ | c1 d2 ~ d4 e4 }")
    e = evs(ed)
    assert [x.tie_next for x in e] == [True, False, True, False, False] and e[1].tie_prev
    v = to_voice(ed)
    notes = [x for x in v["staves"][0]["events"] if x["kind"] == "note"]
    assert [n["dur"] for n in notes[:2]] == ["brevis", "minima"] and v["stats"]["ties_merged"] == 2


def test_tags_from_their_definitions():
    post = 'sa = -\\markup "sa"\nrpt = -\\tweak color #red -\\markup "r"\n'
    ed = read_ly(post + "{ cis''4\\sa d'' fis'' \\rpt }")
    assert [x.tags for x in evs(ed)] == [["\\sa"], [], ["\\rpt"]]
    assert not any("TAG_PLACEMENT" in w for w in ed.warnings)
    nxt = ("sa = #(define-music-function (m) (ly:music?) m)\n"
           "rpt = \\once \\override Accidental.color = #red\n")
    ed = read_ly(nxt + "{ c''4 \\sa cis''4 \\rpt fis'' g'' }")
    assert [x.tags for x in evs(ed)] == [[], ["\\sa"], ["\\rpt"], []]
    assert ed.meta["tag_placement"] == {"sa": "next", "rpt": "next"}
    # not defined here: read as marks on the note before, and said so
    ed = read_ly("{ cis''4\\sa d'' }")
    assert evs(ed)[0].tags == ["\\sa"]
    assert any(w.startswith("TAG_PLACEMENT_ASSUMED: \\sa") for w in ed.warnings)
    # the owner can say where they go
    ed = read_ly("{ c''4 \\sa cis'' }", tag_position={"\\sa": "before"})
    assert [x.tags for x in evs(ed)] == [[], ["\\sa"]]
    # a tag after a direction mark goes with the note before whatever its definition
    ed = read_ly(nxt + "{ cis''4-\\sa d'' }")
    assert evs(ed)[0].tags == ["\\sa"]
    with pytest.raises(E.UsageError):
        read_ly("{ c4 }", tag_position={"\\foo": "before"})


def test_ligature_brackets_and_owner_ligature_tags_reach_the_voice():
    for src in ("{ \\time 2/2 c''1\\[ d''1 e''1\\] f''1 }",
                "ligOn = \\[\nligOff = \\]\n{ \\time 2/2 c''1\\ligOn d''1 e''1\\ligOff f''1 }"):
        ed = read_ly(src)
        assert [x.tags for x in evs(ed)] == [["\\ligOn"], [], ["\\ligOff"], []]
        v = to_voice(ed)
        assert v["stats"]["ligatures"] == 1
        assert mei.schema_errors(voice.to_mei(v, title="t")) == []


def test_sa_and_rpt_counted_by_the_voice_like_musescore_staff_texts():
    ed = read_ly('sa = -\\markup "sa"\nrpt = -\\markup "rpt"\n'
                 "\\relative c'' { \\clef \"petrucci-c1\" \\time 2/2 cis2\\sa d | cis2\\rpt b | fis1 }")
    v = to_voice(ed)
    s = v["stats"]
    assert (s["sa"], s["rpt"], s["untagged_accidentals"]) == (1, 1, 1)
    clef = v["staves"][0]["events"][0]
    assert clef == {"kind": "clef", "shape": "C", "line": 1}


def test_printed_accidentals_follow_key_and_measure():
    ed = read_ly("{ \\key f \\major \\time 2/2 bes'2 b' | bes' bes' | b'! b' | fis'2 fis'2 | fis'1 }")
    assert [x.accid for x in evs(ed)] == [None, "n", None, None, "n", None, "s", None, "s"]


def test_measures_partial_multimeasure_rests_and_bar_checks():
    ed = read_ly("{ \\time 2/2 \\partial 2 c'2 | d'1 | R1*3 | e'1 | f'2 | g'2 }")
    e = evs(ed)
    assert [x.measure for x in e] == [1, 2, 3, 4, 5, 6, 7, 7]
    assert [x.measure_rest for x in e] == [False, False, True, True, True, False, False, False]
    assert any("Bar check failed" in w for w in ed.warnings)
    ed = read_ly("{ \\time 3/2 c'1. | \\time 2/2 c'1 | c'1 }")
    assert [x.measure for x in evs(ed)] == [1, 2, 3]
    assert [t["n"] + "/" + t["d"] for t in ed.staves["1"]["timesigs"]] == ["3/2", "2/2"]


def test_staves_names_variables_and_voices():
    src = r'''
\version "2.24.0"
\header { title = "Iubilemus singuli" composer = \markup { \bold "G. Gabrieli" } }
cantus = \relative c'' { \clef "petrucci-c1" c1 d }
altus = \relative c' { \clef "mensural-c3" g'1 a }
verse = \lyricmode { Iu -- bi -- le -- mus }
\score {
  \new ChoirStaff <<
    \new Staff \with { instrumentName = "Cantus" } { \cantus }
    \new Lyrics \lyricsto "x" \verse
    \new Staff = "Altus" << \altus \\ { c1 c1 } >>
    \new Staff \altus
  >>
  \layout { } \midi { }
}
'''
    ed = read_ly(src)
    assert ed.title == "Iubilemus singuli" and ed.meta["composer"] == "G. Gabrieli"
    assert [s["name"] for s in ed.staves.values()] == ["Cantus", "Altus", "altus"]
    assert names(ed, "1") == ["c5", "d5"] and names(ed, "2") == ["g4", "a4"]
    assert ed.staves["2"]["clefs"][0]["type"] == "C3"
    assert any("only the first is read" in w for w in ed.warnings)
    assert ed.fmt == "lilypond-2.24.0"


def test_clef_names():
    for name, want in [("treble", "G"), ("alto", "C3"), ("tenor", "C4"), ("bass", "F4"), ("soprano", "C1"),
                       ("petrucci-c4", "C4"), ("mensural-f", None), ("mensural-f4", "F4"), ("neomensural-c2", "C2"),
                       ("vaticana-do3", "C3"), ("treble_8", "G"), ("petrucci-g", "G"), ("weird", None)]:
        assert L.clef_type(name) == want, name


def test_scheme_is_never_evaluated_and_includes_not_followed(tmp_path):
    marker = tmp_path / "evaluated"
    src = (f'#(system "touch {marker}")\n'
           f'$(system "touch {marker}")\n'
           '\\include "owner-macros.ily"\n'
           '#(define (f x) "a ) string with ( parens" ; a comment )\n  #\\( x)\n'
           'm = #{ c\'4 #}\n'
           f'{{ c\'4 \\override NoteHead.color = #(begin (system "touch {marker}") red) d\'4 }}')
    ed = read_ly(src)
    assert not marker.exists()
    assert names(ed) == ["c4", "d4"]
    assert any("was not followed" in w for w in ed.warnings)


def test_unknown_commands_are_reported_not_guessed():
    ed = read_ly("{ \\mysterious c'4 \\mysterious d' \\other e' }")
    assert names(ed) == ["c4", "d4", "e4"]
    assert ed.meta["unknown_commands"] == {"mysterious": 2, "other": 1}
    assert any(w.startswith("UNKNOWN_COMMAND: \\mysterious (2x, first on line 1)") for w in ed.warnings)


@pytest.mark.parametrize("src,err", [
    ("{ c'4 ", E.InputRejected), ('{ c\'4 "open }', E.InputRejected), ("< c e", E.InputRejected),
    ("{ }", E.InputRejected), ("", E.InputRejected), ("a = { \\a }\n{ \\a }", E.LimitExceeded),
    ("{" * 500 + "c'4" + "}" * 500, E.LimitExceeded), ("{ c\x00 }", E.InputRejected),
    ("{ c'''''''''''''''4 }", E.InputRejected), ("{ c'4......... }", E.InputRejected),
    ("{ c'4*0 }", E.InputRejected),
])
def test_broken_or_hostile_input_is_refused_cleanly(src, err):
    with pytest.raises(err):
        read_ly(src)


def test_limits():
    with pytest.raises(E.TooLarge):
        read_ly(b"%" * (L.MAX_BYTES + 1))
    # a billion laughs: each variable uses the one before ten times
    src = "a = { c'4 }\n" + "".join(f"{chr(98 + k)} = {{ {(' \\' + chr(97 + k)) * 10} }}\n" for k in range(8))
    with pytest.raises(E.LimitExceeded):
        read_ly(src + "{ \\i }")
    with pytest.raises(E.UsageError):
        read_ly(12)
    ed = read_ly("{ c'4 }".encode("latin-1") + b" % caf\xe9")
    assert ed.warnings[0].startswith("The file is not UTF-8")


def test_read_edition_takes_ly(tmp_path):
    p = tmp_path / "x.ly"
    p.write_text("\\relative c'' { \\time 2/2 c1 d }")
    ed = read_edition(p)
    assert names(ed) == ["c5", "d5"]
    v = to_voice(ed)
    assert mei.schema_errors(voice.to_mei(v, title="x")) == []


FRAGS = st.sampled_from([
    "c'4", "d", "e8.", "fis''2", "bes,1", "r2", "R1*2", "s4", "\\breve", "~", "|", "{", "}", "<<", ">>", "<", ">",
    "\\relative c'", "\\relative", "\\fixed c'", "\\absolute", "\\transpose c d", "\\time 2/2", "\\time 3/",
    "\\partial 4", "\\key g \\major", "\\clef alto", "\\clef \"petrucci-c3\"", "\\sa", "\\rpt", "\\ligOn",
    "\\ligOff", "\\[", "\\]", "-\\sa", "^\"x\"", "-.", "\\new Staff", "\\new Voice", "\\\\", "\\tuplet 3/2",
    "\\times 2/3", "\\repeat volta 2", "\\alternative", "\\grace", "#(x (y \"z)\"))", "#'sym", "$x", "#{ c #}",
    "%{ c %}", "% c\n", "\"str\"", "sa = -\\markup \"sa\"\n", "v = { c'4 }\n", "\\v", "\\override X.y = #1",
    "\\set Staff.instrumentName = \"C\"", "\\markup { \\bold x }", "\\header { title = \"t\" }", "\\score",
    "\\layout { }", "q", "<c e>4", "c='", "c!", "c?", "*3/2", "=", "\\bar \"|.\"", "\\mysterious", "\\tempo 4 = 60",
    "\\language \"english\"", "\\include \"x\"", "\\cadenzaOn", "\\cadenzaOff", "(", ")", "[", "]", "\\(", "\\)",
])


@hsettings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(FRAGS, max_size=40))
def test_fuzz_never_crashes(frags):
    src = " ".join(frags)
    try:
        ed = read_ly(src)
    except E.LodovicoError:
        return
    for sid in ed.staves:
        v = to_voice(ed, sid)
        assert mei.schema_errors(voice.to_mei(v, title="fuzz")) == []


@hsettings(max_examples=200, deadline=None)
@given(st.binary(max_size=400))
def test_fuzz_bytes_never_crash(data):
    try:
        read_ly(data)
    except E.LodovicoError:
        pass


def test_no_owner_file_needed():
    """The owner's own .ly files are not in git (private fixtures); this suite runs without them."""
    assert not list(Path(__file__).parent.glob("**/*.ly"))


def test_stray_close_inside_second_voice_does_not_hang():
    """Regression: a stray '}' in a second voice of '<< >>' used to loop forever."""
    try:
        read_ly("<< { c'4 } { d'4 } } >>")
    except E.LodovicoError:
        pass

"""Note-name languages. The pitch is already decided; only the spelling changes."""
from lodovico.pitch.names import LANGUAGES, spell


def test_english_is_the_default_and_uses_the_sounding_accidental():
    assert spell("c", 4, None) == "C4"
    assert spell("a", 4, "s") == "A♯4"
    assert spell("b", 3, "f") == "B♭3"
    assert spell("e", 4, "n") == "E4"
    # a sharp that only cancels a signature flat sounds natural: accid_ges is empty
    assert spell("a", 4, None) == "A4"
    assert spell("c", 4, "ss") == "C𝄪4"


def test_lilypond_languages_spell_the_same_pitch():
    # c sharp, b flat, e flat, a, and b natural in the languages LilyPond offers
    expect = {
        "nederlands": ("cis4", "bes3", "es4", "a4", "b4"),
        "suomi": ("cis4", "bes3", "es4", "a4", "b4"),
        "deutsch": ("cis4", "b3", "es4", "a4", "h4"),
        "norsk": ("cis4", "b3", "es4", "a4", "h4"),
        "espanol": ("dos4", "sib3", "mib4", "la4", "si4"),
        "portugues": ("dos4", "sib3", "mib4", "la4", "si4"),
        "catalan": ("dod4", "sib3", "mib4", "la4", "si4"),
        "italiano": ("dod4", "sib3", "mib4", "la4", "si4"),
        "francais": ("dod4", "sib3", "mib4", "la4", "si4"),
        "vlaams": ("dok4", "sib3", "mib4", "la4", "si4"),
        "svenska": ("ciss4", "b3", "ess4", "a4", "h4"),
    }
    pitches = [("c", 4, "s"), ("b", 3, "f"), ("e", 4, "f"), ("a", 4, None), ("b", 4, None)]
    for lang, names in expect.items():
        got = tuple(spell(p, o, a, lang) for p, o, a in pitches)
        assert got == names, lang
    ids = [k for k, _ in LANGUAGES]
    assert ids[0] == "english"
    assert set(expect) <= set(ids)


def test_unknown_language_falls_back_to_english():
    assert spell("d", 5, "f", "klingon") == "D♭5"
    assert spell("c", "nope", "s", "english") == "C♯4"

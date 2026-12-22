"""Triple-section rests: breve rests are perfect, long rests stay imperfect."""
from __future__ import annotations

from lodovico.rhythm import read_voice


def _vals(tokens, mens):
    r = read_voice(tokens, mens, open_end=True)
    return [None if v is None else str(v) for v in r.minims], r.flags


def _review(flags):
    return [f for f in flags if f.severity == "review"]


TRIPLE = [
    {"sign": "O"},
    {"sign": "C", "proport": "3"},
    {"sign": "C|", "proport": "3"},
    {"sign": "C", "proport": "3/2"},
]


def test_breve_rest_is_perfect_in_triple_fields():
    for mens in TRIPLE:
        vals, flags = _vals([{"t": "rest", "dur": "B"}, {"t": "S"}, {"t": "S"}, {"t": "S"}], mens)
        assert vals[0] == "6", mens  # 3 semibreves
        assert not _review(flags), (mens, flags)


def test_long_rest_stays_imperfect_in_triple_fields():
    for mens in TRIPLE:
        vals, flags = _vals([{"t": "rest", "dur": "L", "spaces": 2}, {"t": "B"}, {"t": "B"}], mens)
        assert vals[0] == "12", mens  # 2 perfect breves
        assert not _review(flags), (mens, flags)


def test_bare_3_uses_the_same_rest_rules():
    vals, flags = _vals(
        [{"t": "proport", "num": 3, "written": "3"}, {"t": "rest", "dur": "B"},
         {"t": "S"}, {"t": "S"}, {"t": "S"}],
        {"sign": "C"},
    )
    assert vals[0] == "6"
    assert not _review(flags)


def test_duple_breve_rest_stays_two_semibreves():
    vals, flags = _vals([{"t": "rest", "dur": "B"}], {"sign": "C"})
    assert vals == ["4"]
    assert not _review(flags)


def test_rest_perfection_can_be_overridden():
    vals, _ = _vals([{"t": "rest", "dur": "B", "perfect": False}, {"t": "S"}, {"t": "S"}], {"sign": "O"})
    assert vals[0] == "4"
    vals, flags = _vals([{"t": "rest", "dur": "L", "perfect": True}, {"t": "B"}, {"t": "B"}, {"t": "B"}],
                        {"sign": "O"})
    assert vals[0] == "18"
    assert not _review(flags)

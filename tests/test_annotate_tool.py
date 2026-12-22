"""tools/annotate_parts.py: the labels on the alignment pictures."""
import sys
from fractions import Fraction as Fr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import annotate_parts as A  # noqa: E402


def n(p, o, dur="minima", m=1, acc=None, role=None):
    return {"kind": "note", "pname": p, "oct": o, "dur": dur, "minims": Fr(m), "accid_ges": acc, "accid_role": role}


def test_labels_say_what_each_side_has():
    assert A.label("pitch", n("e", 5), n("d", 5)) == "V: e5 / Ed: d5"
    assert A.label("pitch", n("c", 5, "minima", "3/2"), n("b", 4, acc="f")) == "V: c5 M. / Ed: b\u266d4 M"
    assert A.label("value", n("g", 4, "semibrevis", 2), n("g", 4)) == "V: S / Ed: M"
    assert A.label("accidental", n("b", 4), n("b", 4, acc="f", role="source")) == "V: b4 / Ed: b\u266d4 \\sa"
    assert A.label("edition_only", None, n("d", 3, "semibrevis", 2)) == "Ed: d3 S / V: \u2014"
    rest = {"kind": "rest", "dur": "brevis", "minims": Fr(4)}
    assert A.label("rest_value", rest, {"kind": "rest", "dur": "minima", "minims": Fr(1)}) == "V: rest B / Ed: rest M"
    assert A.label("kind", rest, n("c", 4)) == "V: rest B / Ed: c4 M"
    assert A.val(n("a", 3, "semibrevis", "4/3")) == "S(4/3)"


def test_every_alignment_class_has_a_style():
    for c in ("agree", "editorial_accidental", "final_long_shortened", "value", "pitch", "value_and_pitch", "kind",
              "accidental", "reading_only", "edition_only"):
        assert A.style_of(c, n("c", 4), n("c", 4)) in A.STYLE

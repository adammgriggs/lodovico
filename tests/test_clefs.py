"""Opening clefs of one voice follow each other, unless one is a real change."""
from types import SimpleNamespace

from lodovico.clefs import opening_targets, voice_of


def C(id, x, y, cls="clef.C", pos=0, page="p-0001", change=False, w=30, h=60):
    return SimpleNamespace(id=id, page_id=page, x=x, y=y, w=w, h=h, cls=cls, pos=pos,
                           kind="symbol", clef_change=change, label="")


def test_changing_the_first_clef_updates_the_other_staves():
    clefs = [C("a", 40, 100, pos=0), C("b", 40, 300, pos=2, cls="clef.G"), C("c", 40, 500, pos=4, cls="clef.F")]
    # three staves, keyed by their height
    def staff(r):
        return r.y // 100
    assert opening_targets(clefs, staff, "a") == ["b", "c"]


def test_a_marked_change_is_not_overwritten_and_does_not_spread():
    clefs = [C("a", 40, 100), C("b", 40, 300, change=True, cls="clef.G", pos=2), C("c", 40, 500, cls="clef.F", pos=6)]
    def staff(r):
        return r.y // 100
    assert opening_targets(clefs, staff, "a") == ["c"]
    # the marked clef is a deliberate change: editing it stays on that staff
    assert opening_targets(clefs, staff, "b") == []


def test_a_clef_later_on_the_staff_is_not_copied():
    clefs = [C("open", 40, 100), C("mid", 400, 100, cls="clef.G", pos=2), C("other", 40, 300, cls="clef.F", pos=6)]
    def staff(r):
        return 0 if r.y < 200 else 1
    assert opening_targets(clefs, staff, "mid") == []
    assert opening_targets(clefs, staff, "open") == ["other"]


def test_two_voice_regions_do_not_share_clefs():
    music = [
        SimpleNamespace(id="v1", kind="voice", page_id="p-0001", x=0, y=0, w=500, h=200, label="Canto"),
        SimpleNamespace(id="v2", kind="voice", page_id="p-0001", x=0, y=250, w=500, h=200, label="Alto"),
    ]
    clefs = [C("c1", 40, 80), C("c2", 40, 140, cls="clef.G", pos=2), C("a1", 40, 320, cls="clef.F", pos=6)]
    regions = music + clefs
    def staff(r):
        return 0 if r.y < 120 else 1 if r.y < 220 else 2
    # c2 is a second staff of Canto only if its centre is inside the Canto region.
    # y=140 is inside Canto (0..200). y=320 is Alto.
    assert voice_of(regions, "p-0001", 50, 110) == ("voice", "Canto")
    assert opening_targets(regions, staff, "c1") == ["c2"]
    assert "a1" not in opening_targets(regions, staff, "c1")

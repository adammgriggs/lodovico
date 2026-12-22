import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from lodovico import errors as E, mei, ops
from lodovico.importer import import_files
from lodovico.project import MEI_FILE, Project

from conftest import png_bytes


@pytest.fixture
def proj(project, write):
    import_files(project, [write("page.png", png_bytes(400, 300))])
    return Project.open(project.path)


def test_add_list_update_remove(proj):
    r = ops.add_region(proj, "p-0001", (10, 20, 100, 50), rotate=90, label="Cantus", kind="voice")
    assert (r.x, r.y, r.w, r.h, r.rotate, r.kind) == (10, 20, 100, 50, 90.0, "voice")
    r2 = ops.update_region(proj, r.id, rotate=-90, label="Altus")
    assert r2.rotate == 270.0 and r2.label == "Altus"
    raw = (proj.path / MEI_FILE).read_bytes()
    assert b'rotate="270"' in raw and b'label="Altus"' in raw and mei.schema_errors(raw) == []
    ops.remove_region(proj, r.id)
    assert Project.open(proj.path).data.regions == []


@pytest.mark.parametrize("box", [(0, 0, 401, 10), (-1, 0, 10, 10), (0, 0, 0, 10), (390, 290, 20, 20)])
def test_out_of_bounds_refused(proj, box):
    with pytest.raises(E.BadRegion):
        ops.add_region(proj, "p-0001", box)


def test_clip(proj):
    r = ops.add_region(proj, "p-0001", (350, 250, 100, 100), clip=True)
    assert (r.x, r.y, r.w, r.h) == (350, 250, 50, 50)
    with pytest.raises(E.BadRegion, match="completely outside"):
        ops.add_region(proj, "p-0001", (500, 500, 10, 10), clip=True)


@pytest.mark.parametrize("text", ["1,2,3", "a,b,c,d", "1,2,3,4,5", "nan,1,1,1", "1e99,1,1,1", "", "x" * 500])
def test_parse_box_bad(text):
    with pytest.raises(E.BadRegion):
        ops.parse_box(text)


@pytest.mark.parametrize("rot,want", [(0, 0), (90, 90), (-90, 270), (450, 90), ("1.5", 1.5), (359.99999, 0.0)])
def test_rotation_normalised(rot, want):
    assert ops.parse_rotation(rot) == want


@pytest.mark.parametrize("rot", ["nan", "inf", "ninety", 1e9, True])
def test_rotation_bad(rot):
    with pytest.raises(E.BadRegion):
        ops.parse_rotation(rot)


def test_unknown_page_and_kind(proj):
    with pytest.raises(E.BadRegion, match="no page"):
        ops.add_region(proj, "p-9999", (0, 0, 5, 5))
    with pytest.raises(E.BadRegion, match="kind"):
        ops.add_region(proj, "p-0001", (0, 0, 5, 5), kind="banana")


def test_label_cleaned(proj):
    r = ops.add_region(proj, "p-0001", (0, 0, 5, 5), label="Contra\x07tenor <&> \u202e" + "y" * 500)
    assert "\x07" not in r.label and len(r.label) <= 200
    assert mei.schema_errors((proj.path / MEI_FILE).read_bytes()) == []


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(x=st.integers(-50, 450), y=st.integers(-50, 350), w=st.integers(-5, 500), h=st.integers(-5, 400),
       rot=st.floats(allow_nan=True, allow_infinity=True), label=st.text(max_size=50),
       clip=st.booleans())
def test_region_property(proj, x, y, w, h, rot, label, clip):
    """Any input either becomes a valid in-bounds region or is refused with a plain error."""
    try:
        r = ops.add_region(proj, "p-0001", (x, y, w, h), rotate=rot, label=label, clip=clip)
    except E.LodovicoError:
        return
    assert 0 <= r.x and 0 <= r.y and r.x + r.w <= 400 and r.y + r.h <= 300 and r.w >= 1 and r.h >= 1
    assert 0 <= r.rotate < 360
    ops.remove_region(proj, r.id)


def test_openings(project, write):
    import_files(project, [write("a.png", png_bytes()), write("b.png", png_bytes(color=10))])
    proj = Project.open(project.path)
    op = ops.add_opening(proj, "p-0001", "p-0002")
    assert Project.open(proj.path).data.openings[0].id == op.id
    with pytest.raises(E.UsageError):
        ops.add_opening(proj, "p-0001", "p-0001")
    ops.remove_page(proj, "p-0002")
    assert Project.open(proj.path).data.openings == []

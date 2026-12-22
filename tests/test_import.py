import hashlib

import pytest

from lodovico import errors as E
from lodovico.importer import import_files
from lodovico.project import Project

from conftest import (blank_pdf_bytes, encrypted_pdf_bytes, jpeg_bytes, pdf_bytes, png_bytes,
                      png_claiming_size, tiff_bytes)


def test_originals_stored_unmodified_with_checksums(project, write):
    files = [write("a.png", png_bytes()), write("b.jpg", jpeg_bytes(orientation=6)),
             write("c.tif", tiff_bytes(2)), write("d.pdf", pdf_bytes(2))]
    rep = import_files(project, files, dpi=72)
    assert rep.exit_code == 0 and rep.pages_added == 6
    p = Project.open(project.path)
    for src, f in zip(p.data.sources, files):
        stored = (p.path / src.stored).read_bytes()
        assert stored == f.read_bytes()
        assert src.sha256 == hashlib.sha256(stored).hexdigest()
    # The EXIF-rotated JPEG got an upright working image; the original is untouched.
    jpg_page = next(pg for pg in p.data.pages if pg.source_id == "src-0002")
    assert jpg_page.derived and (jpg_page.width, jpg_page.height) == (48, 64)
    png_page = next(pg for pg in p.data.pages if pg.source_id == "src-0001")
    assert not png_page.derived and png_page.image == p.data.sources[0].stored


def test_pdf_page_selection_and_duplicates(project, write):
    f = write("d.pdf", pdf_bytes(6))
    rep = import_files(project, [f], pages="2-3", dpi=72)
    assert rep.pages_added == 2
    rep = import_files(project, [f], pages="3-5", dpi=72)  # 3 is already there
    assert rep.pages_added == 2 and "already in the project" in rep.files[0].notes[0]
    rep = import_files(project, [f], pages="2", dpi=72)
    assert rep.files[0].status == "duplicate" and rep.exit_code == 0
    p = Project.open(project.path)
    assert len(p.data.sources) == 1
    assert sorted(pg.index_in_source for pg in p.data.pages) == [1, 2, 3, 4]


def test_bad_selection_reported(project, write):
    rep = import_files(project, [write("d.pdf", pdf_bytes(3))], pages="5-9", dpi=72)
    assert rep.files[0].status == "failed" and "does not exist" in rep.files[0].message
    assert rep.exit_code == E.ExitCode.USAGE


def test_one_bad_file_does_not_stop_others(project, write):
    rep = import_files(project, [write("bad.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50),
                                 write("ok.png", png_bytes()), write("enc.pdf", encrypted_pdf_bytes())])
    st = [f.status for f in rep.files]
    assert st == ["failed", "ok", "failed"]
    assert "password" in rep.files[2].message
    assert rep.exit_code == E.ExitCode.PARTIAL
    assert len(Project.open(project.path).data.pages) == 1


def test_bomb_refused(project, write):
    rep = import_files(project, [write("bomb.png", png_claiming_size(200_000, 200_000))])
    assert rep.files[0].status == "failed" and rep.exit_code == E.ExitCode.BAD_INPUT
    assert not list((project.path / "sources").iterdir())


def test_staging_cleaned(project, write):
    import_files(project, [write("a.png", png_bytes()), write("b.png", b"junk")])
    assert not (project.path / ".staging").exists()


def test_damaged_pdf_page_partial(project, write):
    """A PDF whose second page has a broken content stream: other pages still import."""
    import io
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, StreamObject
    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(100, 100)
    bad = StreamObject()
    bad._data = b"q 1 0 0 1 0 0 cm BI /W 99999 /H 99999 /BPC 8 /CS /G ID \x00\x01 EI Q" * 3
    w.pages[1][NameObject("/Contents")] = w._add_object(bad)
    buf = io.BytesIO()
    w.write(buf)
    rep = import_files(project, [write("half.pdf", buf.getvalue())], dpi=72)
    assert rep.pages_added >= 2  # pdfium may draw the broken page as blank, which is acceptable


def test_too_many_pages_at_once(project, write, monkeypatch):
    monkeypatch.setenv("LODOVICO_MAX_IMPORT_PAGES", "5")
    proj = Project.open(project.path)
    rep = import_files(proj, [write("many.pdf", blank_pdf_bytes(8))], dpi=20)
    assert rep.files[0].status == "failed" and "limit for one import" in rep.files[0].message
    rep = import_files(proj, [write("many.pdf", blank_pdf_bytes(8))], pages="1-5", dpi=20)
    assert rep.pages_added == 5


def test_page_count_limit(project, write, monkeypatch):
    monkeypatch.setenv("LODOVICO_MAX_PAGES", "10")
    proj = Project.open(project.path)
    rep = import_files(proj, [write("many.pdf", blank_pdf_bytes(11))], dpi=20)
    assert "limit is 10" in rep.files[0].message


def test_dpi_validation(project, write):
    with pytest.raises(E.UsageError):
        import_files(project, [write("a.png", png_bytes())], dpi=5)


def test_gabrieli_fixture(project, gabrieli):
    rep = import_files(project, [gabrieli])
    assert rep.exit_code == 0
    p = Project.open(project.path)
    pg = p.data.pages[0]
    assert (pg.width, pg.height) == (1452, 2026) and not pg.derived and pg.original_mode == "RGB"


def test_palette_png_gets_a_derived_working_image(project, gabrieli, tmp_path):
    from PIL import Image
    pal = tmp_path / "pal.png"
    Image.open(gabrieli).convert("P").save(pal)
    import_files(project, [pal])
    pg = Project.open(project.path).data.pages[0]
    assert pg.derived and pg.original_mode == "P"      # palette PNG -> RGB working image


@pytest.mark.parametrize("hook,word", [("crash_page:2", "stopped unexpectedly"), ("hang_page:2", "time limit")])
def test_crash_or_hang_on_one_page_keeps_the_rest(project, write, monkeypatch, hook, word):
    monkeypatch.setenv("LODOVICO_FAULT_INJECT", hook)
    monkeypatch.setenv("LODOVICO_PAGE_TIMEOUT", "2")
    proj = Project.open(project.path)
    rep = import_files(proj, [write("d.pdf", pdf_bytes(5))], dpi=36)
    f = rep.files[0]
    assert f.status == "partial" and rep.exit_code == E.ExitCode.PARTIAL
    assert [x["page"] for x in f.pages_failed] == [3]
    assert word in f.pages_failed[0]["message"]
    assert len(Project.open(project.path).data.pages) == 4


def test_crash_on_single_image(project, write, monkeypatch):
    monkeypatch.setenv("LODOVICO_FAULT_INJECT", "crash_page:0")
    rep = import_files(project, [write("a.png", png_bytes())])
    assert rep.files[0].status == "failed" and "stopped unexpectedly" in rep.files[0].message
    assert rep.files[0].message.startswith("'a.png'")

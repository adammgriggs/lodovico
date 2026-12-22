import pytest
from hypothesis import given, settings, strategies as st

from lodovico import errors as E
from lodovico.limits import Limits
from lodovico.pagesel import format_pages, parse_pages
from lodovico.sniff import check_file, detect_bytes

from conftest import jpeg_bytes, pdf_bytes, png_bytes, tiff_bytes


@pytest.mark.parametrize("maker,fmt", [(png_bytes, "png"), (jpeg_bytes, "jpeg"),
                                       (tiff_bytes, "tiff"), (pdf_bytes, "pdf")])
def test_detect_by_content_not_extension(write, maker, fmt):
    for ext in ("png", "jpg", "pdf", "txt", ""):
        p = write(f"x.{ext}" if ext else "noext", maker())
        assert check_file(p, Limits())[0] == fmt


@pytest.mark.parametrize("data,word", [(b"GIF89a....", "GIF"), (b"PK\x03\x04abc", "ZIP"),
                                       (b"<html></html>", "text"), (b"hello world", "recognise"),
                                       (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "WebP"), (b"BM\x00\x00", "BMP")])
def test_unsupported_named(write, data, word):
    p = write("fake.png", data)
    with pytest.raises(E.UnsupportedFile) as ei:
        check_file(p, Limits())
    assert word in ei.value.message


def test_zero_byte_missing_folder(write, tmp_path):
    with pytest.raises(E.DamagedFile, match="empty"):
        check_file(write("z.png", b""), Limits())
    with pytest.raises(E.InputRejected, match="could not be found"):
        check_file(tmp_path / "nope.png", Limits())
    with pytest.raises(E.InputRejected, match="folder"):
        check_file(tmp_path, Limits())


def test_size_limit(write):
    p = write("big.png", png_bytes())
    with pytest.raises(E.TooLarge):
        check_file(p, Limits(max_file_bytes=10))


def test_pdf_header_offset():
    assert detect_bytes(b"\x00" * 500 + b"%PDF-1.4") == "pdf"
    assert detect_bytes(b"\x00" * 1100 + b"%PDF-1.4") is None


@pytest.mark.parametrize("text,total,want", [
    (None, 3, [0, 1, 2]), ("all", 3, [0, 1, 2]), ("", 2, [0, 1]), ("2", 5, [1]),
    ("3-7, 12", 12, [2, 3, 4, 5, 6, 11]), ("3 - 4", 5, [2, 3]), ("10-", 12, [9, 10, 11]),
    ("-2", 5, [0, 1]), ("1,1,1", 3, [0]), ("2\u20134", 5, [1, 2, 3]), ("5;1", 5, [0, 4]),
])
def test_parse_pages_ok(text, total, want):
    assert parse_pages(text, total) == want


@pytest.mark.parametrize("text,total,msg", [
    ("0", 5, "start at 1"), ("7-3", 9, "backwards"), ("6", 5, "does not exist"), ("1-99", 5, "does not exist"),
    ("abc", 5, "not a page"), ("1--3", 5, "not a page"), ("-", 5, "not a page"), ("1.5", 5, "not a page"),
    ("x" * 20000, 5, "too long"),
])
def test_parse_pages_bad(text, total, msg):
    with pytest.raises(E.BadPageSelection, match=msg):
        parse_pages(text, total)


@settings(max_examples=400, deadline=None)
@given(st.text(max_size=60), st.integers(min_value=1, max_value=500))
def test_parse_pages_never_crashes(text, total):
    try:
        out = parse_pages(text, total)
    except E.BadPageSelection:
        return
    assert out == sorted(set(out)) and all(0 <= i < total for i in out) and out


@settings(max_examples=300, deadline=None)
@given(st.sets(st.integers(min_value=0, max_value=300), min_size=1))
def test_format_parse_roundtrip(s):
    idx = sorted(s)
    assert parse_pages(format_pages(idx), 301) == idx

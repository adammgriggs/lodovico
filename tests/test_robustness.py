"""Robustness: malformed, truncated, huge, zero-byte, wrong-extension and malicious files.

Every file goes through the real import path (content check, helper process,
limits). The rule: never an unexpected exception, never a hang, a plain
message, and the project stays valid.
"""
import io
import struct
import zlib

import pytest

from lodovico import ops
from lodovico.importer import import_files
from lodovico.project import Project

from conftest import (encrypted_pdf_bytes, jpeg_bytes, pdf_bytes, png_bomb_real, png_bytes, png_claiming_size,
                      tiff_bytes)


def _tiff_bomb() -> bytes:
    """Minimal little-endian TIFF header claiming 1,000,000 x 1,000,000 pixels."""
    entries = [(256, 4, 1, 1_000_000), (257, 4, 1, 1_000_000), (258, 3, 1, 8), (259, 3, 1, 1),
               (262, 3, 1, 1), (273, 4, 1, 8), (277, 3, 1, 1), (278, 4, 1, 1_000_000), (279, 4, 1, 10)]
    ifd = struct.pack("<H", len(entries))
    for tag, typ, cnt, val in entries:
        ifd += struct.pack("<HHII", tag, typ, cnt, val)
    ifd += struct.pack("<I", 0)
    return b"II*\x00" + struct.pack("<I", 8 + 10) + b"\x00" * 10 + ifd


def _tiff_ifd_loop() -> bytes:
    data = bytearray(tiff_bytes(2))
    # Point the last IFD's "next" offset back at the first IFD.
    first = struct.unpack("<I", data[4:8])[0]
    n = struct.unpack("<H", data[first:first + 2])[0]
    nxt_pos = first + 2 + n * 12
    nxt = struct.unpack("<I", data[nxt_pos:nxt_pos + 4])[0]
    n2 = struct.unpack("<H", data[nxt:nxt + 2])[0]
    data[nxt + 2 + n2 * 12: nxt + 6 + n2 * 12] = struct.pack("<I", first)
    return bytes(data)


def _pdf_billion_pages() -> bytes:
    return (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Count 1000000000/Kids[2 0 R]>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF")


def _pdf_recursive_kids() -> bytes:
    return (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Count 2/Kids[3 0 R]>>endobj\n"
            b"3 0 obj<</Type/Pages/Count 2/Kids[2 0 R]>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF")


def _pdf_huge_mediabox() -> bytes:
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=14400, height=14400)  # 200 x 200 inches, the PDF maximum
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _png_bad_crc() -> bytes:
    b = bytearray(png_bytes())
    b[29] ^= 0xFF  # inside IHDR CRC
    return bytes(b)


def _jpeg_no_eoi() -> bytes:
    return jpeg_bytes(200, 200)[:-200]


CASES = {
    "zero_byte.png": b"",
    "one_byte.jpg": b"\xff",
    "magic_only.png": b"\x89PNG\r\n\x1a\n",
    "magic_only.pdf": b"%PDF-1.7",
    "magic_only.tif": b"II*\x00",
    "truncated_png.png": png_bytes(300, 300)[:120],
    "truncated_jpeg.jpg": _jpeg_no_eoi(),
    "truncated_tiff.tif": tiff_bytes(3)[:200],
    "truncated_pdf.pdf": pdf_bytes(3)[:300],
    "png_bad_crc.png": _png_bad_crc(),
    "header_bomb.png": png_claiming_size(1_000_000, 1_000_000),
    "real_bomb_20k.png": png_bomb_real(20000),
    "tiff_bomb.tif": _tiff_bomb(),
    "tiff_ifd_loop.tif": _tiff_ifd_loop(),
    "pdf_billion_pages.pdf": _pdf_billion_pages(),
    "pdf_recursive_kids.pdf": _pdf_recursive_kids(),
    "pdf_huge_mediabox.pdf": _pdf_huge_mediabox(),
    "encrypted.pdf": encrypted_pdf_bytes(),
    "png_named.pdf": png_bytes(),
    "pdf_named.jpg": pdf_bytes(1),
    "text_named.png": b"This is not a picture.\n" * 10,
    "html_named.tif": b"<html><script>alert(1)</script></html>",
    "zip_named.png": b"PK\x03\x04" + b"\x00" * 100,
    "elf_named.jpg": b"\x7fELF" + b"\x00" * 100,
    "random.png": bytes((i * 7919 + 13) % 256 for i in range(4096)),
    "jpeg_header_then_png.jpg": b"\xff\xd8\xff" + png_bytes(),
    "zero_dimension.png": png_claiming_size(0, 10),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_malformed_file_never_breaks_anything(project, write, name):
    f = write(name, CASES[name])
    rep = import_files(project, [f], dpi=72)
    fr = rep.files[0]
    assert fr.status in ("failed", "ok", "partial"), fr
    assert fr.message and "Traceback" not in fr.message and "Error(" not in fr.message
    if fr.status == "failed":
        assert rep.exit_code in (2, 3, 8), (name, rep.exit_code, fr.message)
    res = ops.validate(Project.open(project.path))
    assert res["ok"], res


EXPECTED_OK = {"png_named.pdf", "pdf_named.jpg", "pdf_huge_mediabox.pdf"}


@pytest.mark.parametrize("name", sorted(EXPECTED_OK))
def test_mislabelled_but_valid_files_import(project, write, name):
    rep = import_files(project, [write(name, CASES[name])], dpi=72)
    assert rep.files[0].status == "ok", rep.files[0]


def test_huge_mediabox_is_capped(project, write):
    rep = import_files(project, [write("big.pdf", CASES["pdf_huge_mediabox.pdf"])], dpi=600)
    pg = Project.open(project.path).data.pages[0]
    assert pg.width * pg.height <= project.limits.max_pixels
    assert any("very large" in n for n in pg.notes)


def test_bomb_refused_fast(project, write):
    import time
    t = time.monotonic()
    rep = import_files(project, [write("bomb.png", CASES["real_bomb_20k.png"])])
    assert rep.files[0].status == "failed" and time.monotonic() - t < 10


def test_unreadable_input_file(project, write):
    import os
    f = write("secret.png", png_bytes())
    os.chmod(f, 0)
    try:
        if os.access(f, os.R_OK):
            pytest.skip("This system still lets the owner read a file after its permission bits are cleared.")
        rep = import_files(project, [f])
        assert "not allowed to read" in rep.files[0].message
    finally:
        os.chmod(f, 0o644)


def test_fifo_and_device_refused(project, tmp_path):
    import os
    import stat
    from pathlib import Path
    paths = []
    fifo = tmp_path / "pipe.png"
    if hasattr(os, "mkfifo"):
        try:
            os.mkfifo(fifo)
        except (AttributeError, NotImplementedError, OSError):
            fifo = None
        else:
            if not stat.S_ISREG(fifo.stat().st_mode):
                paths.append(fifo)
    dev = Path("/dev/zero")
    try:
        if dev.exists() and not stat.S_ISREG(dev.stat().st_mode):
            paths.append(dev)
    except OSError:
        pass
    if not paths:
        pytest.skip("This system has no pipe or device file to refuse.")
    rep = import_files(project, paths)
    assert all(f.status == "failed" and "not an ordinary file" in f.message for f in rep.files)


@pytest.mark.parametrize("payload", [
    b'<?xml version="1.0"?><!DOCTYPE mei [<!ENTITY x SYSTEM "file:///etc/passwd">]><mei>&x;</mei>',
    b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
    b'<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]><mei>&c;</mei>',
])
def test_hostile_mei_refused(project, payload):
    """XXE and billion-laughs in project.mei: refused, project still opens (MEI rewritten)."""
    from lodovico import mei as M
    from lodovico.errors import InputRejected
    with pytest.raises(InputRejected):
        M.parse_safe(payload)
    (project.path / "project.mei").write_bytes(payload)
    p = Project.open(project.path)
    assert p.report.mei_stale
    assert ops.validate(p, repair=True)["ok"]

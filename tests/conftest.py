from __future__ import annotations

import io
import os
import struct
import zlib
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _env(tmp_path_factory, monkeypatch):
    logs = tmp_path_factory.mktemp("logs")
    monkeypatch.setenv("LODOVICO_LOG_DIR", str(logs))
    monkeypatch.setenv("LODOVICO_STRICT_MEI", "1")
    monkeypatch.setenv("LODOVICO_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
    monkeypatch.setenv("LODOVICO_CONFIG_DIR", str(tmp_path_factory.mktemp("config")))
    yield


@pytest.fixture
def project(tmp_path):
    from lodovico.project import Project
    return Project.create(tmp_path / "proj", title="Test project")


# ------------------------------------------------------------- file makers

def png_bytes(w=64, h=48, mode="L", color=200, **save) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new(mode, (w, h), color).save(buf, format="PNG", **save)
    return buf.getvalue()


def jpeg_bytes(w=64, h=48, mode="RGB", orientation=None, color=(200, 100, 50)) -> bytes:
    from PIL import Image
    im = Image.new(mode, (w, h), color if mode != "L" else 120)
    buf = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        im.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        im.save(buf, format="JPEG")
    return buf.getvalue()


def tiff_bytes(frames=3, w=40, h=30, mode="L", compression=None) -> bytes:
    from PIL import Image
    ims = [Image.new(mode, (w, h), (i * 50) % 256 if mode in ("L", "P") else None) for i in range(frames)]
    buf = io.BytesIO()
    kw = {"compression": compression} if compression else {}
    ims[0].save(buf, format="TIFF", save_all=True, append_images=ims[1:], **kw)
    return buf.getvalue()


def pdf_bytes(pages=3, size=(200, 300)) -> bytes:
    from PIL import Image
    ims = [Image.new("RGB", size, (255, 255 - i * 20 % 255, 255)) for i in range(pages)]
    buf = io.BytesIO()
    ims[0].save(buf, format="PDF", save_all=True, append_images=ims[1:], resolution=72)
    return buf.getvalue()


def blank_pdf_bytes(pages: int, w=200, h=300) -> bytes:
    from pypdf import PdfWriter
    wr = PdfWriter()
    for _ in range(pages):
        wr.add_blank_page(width=w, height=h)
    buf = io.BytesIO()
    wr.write(buf)
    return buf.getvalue()


def encrypted_pdf_bytes(user_pw="secret") -> bytes:
    from pypdf import PdfReader, PdfWriter
    r = PdfReader(io.BytesIO(pdf_bytes(1)))
    w = PdfWriter()
    for p in r.pages:
        w.add_page(p)
    w.encrypt(user_password=user_pw, owner_password="owner")
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def png_claiming_size(w: int, h: int) -> bytes:
    """A tiny PNG whose header claims an enormous size (decompression bomb shape)."""
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    idat = zlib.compress(b"\x00" * 1024)
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def png_bomb_real(side=20000) -> bytes:
    """A real, valid PNG that inflates to side*side bytes (compresses ~1000:1)."""
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0)
    co = zlib.compressobj(9)
    row = b"\x00" + b"\x00" * side
    parts = [co.compress(row) for _ in range(side)]
    parts.append(co.flush())
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", b"".join(parts)) + chunk(b"IEND", b"")


@pytest.fixture
def write(tmp_path):
    d = tmp_path / "in"
    d.mkdir()

    def _w(name: str, data: bytes) -> Path:
        p = d / name
        p.write_bytes(data)
        return p
    return _w


@pytest.fixture
def gabrieli() -> Path:
    p = FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg"
    if not p.exists():
        pytest.skip("Gabrieli fixture not available")
    return p

"""Decoding: colour modes, bit depths, alpha, EXIF orientation, multi-page, limits."""
import io

import numpy as np
import pytest
from PIL import Image

from lodovico import errors as E
from lodovico.imaging import decode_image_file, render_pdf
from lodovico.limits import Limits

from conftest import jpeg_bytes, pdf_bytes, png_claiming_size, tiff_bytes

L = Limits().to_dict()


def dec(path, fmt, tmp_path, **kw):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return decode_image_file(emit=lambda *a: None, path=str(path), fmt=fmt, out_dir=str(out),
                             limits=kw.pop("limits", L), **kw)


def save(img, tmp_path, name, fmt, **kw):
    p = tmp_path / name
    img.save(p, format=fmt, **kw)
    return p


@pytest.mark.parametrize("mode", ["1", "L", "P", "RGB", "RGBA", "LA", "I", "I;16", "F", "CMYK"])
def test_tiff_modes_become_8bit(tmp_path, mode):
    img = Image.new(mode, (30, 20))
    p = save(img, tmp_path, f"m.tif", "TIFF")
    r = dec(p, "tiff", tmp_path)
    page = r["pages"][0]
    assert page["status"] == "ok"
    out = Image.open(tmp_path / "out" / page["derived"])
    assert out.mode in ("L", "RGB") and out.size == (30, 20)


def test_16bit_png_scaled(tmp_path):
    arr = (np.arange(64 * 10, dtype=np.uint16).reshape(10, 64) * 100)
    p = save(Image.fromarray(arr), tmp_path, "d.png", "PNG")
    r = dec(p, "png", tmp_path)
    out = np.asarray(Image.open(tmp_path / "out" / r["pages"][0]["derived"]))
    assert out.dtype == np.uint8 and out.max() == (arr.max() >> 8)
    assert any("16-bit" in n for n in r["pages"][0]["notes"])


def test_alpha_on_white(tmp_path):
    img = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    p = save(img, tmp_path, "a.png", "PNG")
    r = dec(p, "png", tmp_path)
    out = Image.open(tmp_path / "out" / r["pages"][0]["derived"])
    assert out.getpixel((5, 5)) == (255, 255, 255)


def test_palette_with_transparency(tmp_path):
    img = Image.new("P", (10, 10), 0)
    img.info["transparency"] = 0
    p = save(img, tmp_path, "p.png", "PNG", transparency=0)
    r = dec(p, "png", tmp_path)
    assert r["pages"][0]["status"] == "ok"


@pytest.mark.parametrize("orientation,size", [(1, (60, 40)), (3, (60, 40)), (6, (40, 60)), (8, (40, 60)),
                                              (5, (40, 60)), (2, (60, 40))])
def test_exif_orientation(tmp_path, orientation, size):
    p = tmp_path / "o.jpg"
    p.write_bytes(jpeg_bytes(60, 40, orientation=orientation))
    r = dec(p, "jpeg", tmp_path)
    pg = r["pages"][0]
    assert (pg["width"], pg["height"]) == size
    assert (pg["derived"] is None) == (orientation == 1)


def test_plain_jpeg_no_derivative(tmp_path):
    p = tmp_path / "x.jpg"
    p.write_bytes(jpeg_bytes())
    assert dec(p, "jpeg", tmp_path)["pages"][0]["derived"] is None


def test_cmyk_jpeg(tmp_path):
    p = save(Image.new("CMYK", (20, 20), (0, 50, 100, 0)), tmp_path, "c.jpg", "JPEG")
    pg = dec(p, "jpeg", tmp_path)["pages"][0]
    assert pg["status"] == "ok" and pg["derived"]


def test_multipage_tiff_selection(tmp_path):
    p = tmp_path / "m.tif"
    p.write_bytes(tiff_bytes(5))
    r = dec(p, "tiff", tmp_path, selection="2,4-5")
    assert [x["index"] for x in r["pages"]] == [1, 3, 4]


def test_header_bomb_refused_before_decoding(tmp_path):
    p = tmp_path / "b.png"
    p.write_bytes(png_claiming_size(100_000, 100_000))
    with pytest.raises(E.TooLarge):
        dec(p, "png", tmp_path)


def test_pixel_limit(tmp_path):
    p = save(Image.new("L", (300, 300)), tmp_path, "s.png", "PNG")
    with pytest.raises(E.TooLarge, match="too large"):
        dec(p, "png", tmp_path, limits=Limits(max_pixels=50_000).to_dict())
    with pytest.raises(E.TooLarge):
        dec(p, "png", tmp_path, limits=Limits(max_side=200).to_dict())


def test_wrong_format_hint_is_enforced(tmp_path):
    # PNG data, but we tell the decoder it is a JPEG: Pillow must not guess.
    p = save(Image.new("L", (10, 10)), tmp_path, "x.jpg", "PNG")
    with pytest.raises(E.DamagedFile):
        dec(p, "jpeg", tmp_path)


def test_pdf_render_and_large_page_shrink(tmp_path):
    p = tmp_path / "d.pdf"
    p.write_bytes(pdf_bytes(2, size=(2000, 2000)))  # 2000pt square -> 8333 px at 300 dpi
    out = tmp_path / "out"
    out.mkdir()
    lim = Limits(max_pixels=4_000_000).to_dict()
    r = render_pdf(emit=lambda *a: None, path=str(p), out_dir=str(out), limits=lim, dpi=300)
    for pg in r["pages"]:
        assert pg["status"] == "ok" and pg["width"] * pg["height"] <= 4_000_000
        assert pg["notes"]

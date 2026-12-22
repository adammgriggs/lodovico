import io
import zipfile

import pytest

from lodovico import errors as E
from lodovico.archive import pack, unpack
from lodovico.importer import import_files
from lodovico.project import Project

from conftest import png_bytes


def _zip(entries: dict, **kw) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", **kw) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_roundtrip(project, write, tmp_path):
    import_files(project, [write("a.png", png_bytes())])
    out = pack(Project.open(project.path), tmp_path / "p.zip")
    p2 = unpack(out, tmp_path / "copy")
    assert p2.data.pages[0].image_sha256 == Project.open(project.path).data.pages[0].image_sha256


@pytest.mark.parametrize("entries,word", [
    ({"manifest.json": "{}", "../evil.txt": "x"}, "unexpected entry"),
    ({"manifest.json": "{}", "/etc/passwd": "x"}, "unexpected entry"),
    ({"manifest.json": "{}", "sources/a/../../b": "x"}, "unexpected entry"),
    ({"project.mei": "x"}, "no manifest"),
    ({"manifest.json": "{}", "derived/big.png": b"\x00" * 50_000_000}, "zip bomb"),
])
def test_malicious_archives(tmp_path, entries, word):
    a = tmp_path / "a.zip"
    a.write_bytes(_zip(entries, compression=zipfile.ZIP_DEFLATED))
    with pytest.raises(E.LodovicoError, match=word):
        unpack(a, tmp_path / "dest")
    assert not (tmp_path / "dest").exists()


def test_symlink_member(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", "{}")
        info = zipfile.ZipInfo("sources/link")
        info.external_attr = (0o120777 << 16)
        z.writestr(info, "/etc/passwd")
    a = tmp_path / "a.zip"
    a.write_bytes(buf.getvalue())
    with pytest.raises(E.InputRejected, match="link"):
        unpack(a, tmp_path / "d")


def test_not_zip_and_truncated(tmp_path, project, write):
    a = tmp_path / "x.zip"
    a.write_bytes(b"not a zip")
    with pytest.raises(E.UnsupportedFile):
        unpack(a, tmp_path / "d")
    import_files(project, [write("a.png", png_bytes())])
    out = pack(Project.open(project.path), tmp_path / "p.zip")
    data = out.read_bytes()
    (tmp_path / "t.zip").write_bytes(data[: len(data) // 2])
    with pytest.raises(E.LodovicoError):
        unpack(tmp_path / "t.zip", tmp_path / "d2")
    assert not (tmp_path / "d2").exists()


def test_corrupted_member_data(tmp_path, project, write):
    import_files(project, [write("a.png", png_bytes())])
    out = pack(Project.open(project.path), tmp_path / "p.zip")
    b = bytearray(out.read_bytes())
    i = b.find(b"\x89PNG")
    b[i + 20] ^= 0xFF
    (tmp_path / "c.zip").write_bytes(bytes(b))
    with pytest.raises(E.DamagedFile):
        unpack(tmp_path / "c.zip", tmp_path / "d")

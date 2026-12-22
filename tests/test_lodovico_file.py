"""The .lodovico project file: format, round trip, and hostile or damaged files."""
import io
import json
import os
import random
import struct
import threading
import zipfile
from pathlib import Path

import pytest

from lodovico import errors as E
from lodovico import ops
from lodovico.archive import (AUTOSAVE_FILE, FORMAT_VERSION, INFO_NAME, MIMETYPE, MIMETYPE_NAME,
                             default_archive_name, free_name, inspect, open_archive, pack, unpack)
from lodovico.importer import import_files
from lodovico.project import Project

from conftest import png_bytes


@pytest.fixture
def rich(project, write):
    """A project with two pages, regions, a correction, rights, a rejected detection and autosave."""
    import_files(project, [write("a.png", png_bytes(200, 150)), write("b.png", png_bytes(120, 90, color=90))])
    pages = Project.open(project.path).data.pages
    r1 = ops.add_region(project, pages[0].id, (10, 10, 80, 40), label="Triplex")
    r2 = ops.add_region(project, pages[0].id, (20, 70, 30, 30), kind="symbol", cls="note.semibrevis", origin="symbols-1",
                        status="suggested", confidence=0.7)
    ops.remove_regions(project, [r2.id])                                  # -> a rejected detection
    ops.add_correction(project, pages[0].id, type="other", targets=[r1.id], sic="a", corr="b", note="why")
    src = Project.open(project.path).data.sources[0]
    ops.set_rights(project, [src.id], {"licence": "CC-BY-4.0", "attribution": "Someone"})
    p = Project.open(project.path)
    p.write_autosave(p.data.model_copy(update={"title": "Unsaved title"}))
    return Project.open(project.path)


def _zip(entries: dict, stored_first=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            # Put the name back after ZipInfo is built. On Windows the zip
            # library would otherwise turn a backslash into a slash before
            # the name is stored, so a hostile name would never be tested.
            info = zipfile.ZipInfo(name)
            info.filename = name
            info.orig_filename = name
            if name == MIMETYPE_NAME:
                z.writestr(info, data, compress_type=zipfile.ZIP_STORED)
            else:
                z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and "backups" not in p.parts and p.name != ".lodovico.lock"}


# ------------------------------------------------------------------------- the format

def test_format_marker_first_and_stored(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    with zipfile.ZipFile(out) as z:
        first, second = z.infolist()[:2]
        assert first.filename == MIMETYPE_NAME and first.compress_type == zipfile.ZIP_STORED
        assert z.read(MIMETYPE_NAME) == MIMETYPE
        assert second.filename == INFO_NAME
        info = json.loads(z.read(INFO_NAME))
        assert info["format_version"] == FORMAT_VERSION and info["pages"] == 2 and info["has_autosave"] is True
        assert AUTOSAVE_FILE in z.namelist()
    raw = out.read_bytes()
    assert raw[:4] == b"PK\x03\x04" and MIMETYPE in raw[:200]            # recognisable by contents


def test_recognised_by_contents_not_name(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    odd = tmp_path / "photo.jpg"
    odd.write_bytes(out.read_bytes())
    assert inspect(odd).kind == "lodovico"
    assert open_archive(odd, tmp_path / "new").project.data.title == "Test project"


def test_default_name_and_never_overwrites_archive(rich, tmp_path):
    assert default_archive_name("My: book/1") .endswith(".lodovico")
    out = pack(rich, tmp_path / "x.lodovico")
    with pytest.raises(E.UsageError, match="already exists"):
        pack(rich, out)


def test_pack_leaves_no_temp_files(rich, tmp_path):
    pack(rich, tmp_path / "x.lodovico")
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


def test_inspect(rich, tmp_path):
    i = inspect(pack(rich, tmp_path / "x.lodovico"))
    assert (i.kind, i.pages, i.sources, i.has_autosave, i.title) == ("lodovico", 2, 2, True, "Test project")


# ------------------------------------------------------------------------- round trip

def test_round_trip_identical(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    res = open_archive(out, tmp_path / "copy")
    assert res.mismatches == [] and res.checked == 2
    a, b = Project.open(rich.path).data, res.project.data
    assert a.model_dump() == b.model_dump()                       # everything, incl. rights/provenance
    assert a.corrections and a.rejections and a.sources[0].rights.licence == "CC-BY-4.0"
    assert (rich.path / "project.mei").read_bytes() == (tmp_path / "copy" / "project.mei").read_bytes()
    for rel, data in _tree(rich.path).items():
        assert (tmp_path / "copy" / rel).read_bytes() == data, rel   # originals, images, autosave
    auto = res.project.autosave_data()
    assert auto is not None and auto.title == "Unsaved title"
    assert Project.open(tmp_path / "copy").report.problems == []


def test_legacy_zip_pack_still_opens(rich, tmp_path):
    legacy = tmp_path / "old.zip"
    with zipfile.ZipFile(legacy, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in ["manifest.json", "project.mei"] + sorted({s.stored for s in rich.data.sources} | {p.image for p in rich.data.pages}):
            z.write(rich.path / rel, rel)
    assert inspect(legacy).kind == "legacy"
    p = unpack(legacy, tmp_path / "copy")
    assert p.data.model_dump() == Project.open(rich.path).data.model_dump()


def test_pack_cancel_leaves_nothing(rich, tmp_path):
    ev = threading.Event()
    ev.set()
    from lodovico.worker import Cancelled
    with pytest.raises(Cancelled):
        pack(rich, tmp_path / "x.lodovico", cancel=ev)
    assert list(tmp_path.glob("*x.lodovico*")) == []


def test_open_cancel_leaves_nothing(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    ev = threading.Event()
    seen = []

    def prog(done, total, name):
        seen.append(name)
        ev.set()
    from lodovico.worker import Cancelled
    with pytest.raises(Cancelled):
        open_archive(out, tmp_path / "copy", progress=prog, cancel=ev)
    assert seen and not (tmp_path / "copy").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in", "proj", "x.lodovico"]


# ------------------------------------------------------------------------- never overwrite

def test_existing_destination_refused_with_suggestion(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    (tmp_path / "copy").mkdir()
    (tmp_path / "copy" / "keep.txt").write_text("mine")
    with pytest.raises(E.ProjectExists) as ei:
        open_archive(out, tmp_path / "copy")
    assert ei.value.suggestion == str(tmp_path / "copy 2")
    assert (tmp_path / "copy" / "keep.txt").read_text() == "mine"
    assert ei.value.to_dict()["suggestion"].endswith("copy 2")
    assert free_name(tmp_path, "copy").name == "copy 2"


def test_open_twice_into_new_names(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    open_archive(out, tmp_path / "c1")
    open_archive(out, tmp_path / "c2")
    with pytest.raises(E.ProjectExists):
        open_archive(out, tmp_path / "c1")


def test_missing_parent_folder_is_plain_error(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    missing = tmp_path / "nope" / "copy"
    with pytest.raises(E.UsageError, match="does not exist"):
        open_archive(out, missing)
    assert not missing.parent.exists()


def test_own_projects_folder_is_created(rich, tmp_path, monkeypatch):
    """A first open into Lodovico's own folder must create that folder."""
    folder = tmp_path / "Lodovico"
    monkeypatch.setenv("LODOVICO_PROJECTS_DIR", str(folder))
    out = pack(rich, tmp_path / "x.lodovico")
    dest = folder / "Book one"
    res = open_archive(out, dest)
    assert res.project.path == dest and dest.is_dir()
    assert (dest / "manifest.json").is_file()


# ------------------------------------------------------------------------- versions and types

def _rewrite(src: Path, dst: Path, repl: dict):
    """Copy a .lodovico, replacing entries (bytes) or dropping them (None)."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for i in zin.infolist():
            data = repl[i.filename] if i.filename in repl else zin.read(i)
            if data is None:
                continue
            zi = zipfile.ZipInfo(i.filename, date_time=i.date_time)
            zi.compress_type = i.compress_type
            zi.external_attr = i.external_attr
            zout.writestr(zi, data)


def test_newer_format_refused_plainly(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    info = json.loads(zipfile.ZipFile(out).read(INFO_NAME))
    info["format_version"] = FORMAT_VERSION + 1
    bad = tmp_path / "new.lodovico"
    _rewrite(out, bad, {INFO_NAME: json.dumps(info).encode()})
    with pytest.raises(E.NewerFormat, match="newer version of Lodovico"):
        open_archive(bad, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()
    with pytest.raises(E.NewerFormat):
        inspect(bad)


def test_newer_project_schema_refused(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    m = json.loads(zipfile.ZipFile(out).read("manifest.json"))
    m["schema_version"] = 999
    bad = tmp_path / "n.lodovico"
    _rewrite(out, bad, {"manifest.json": json.dumps(m).encode()})
    with pytest.raises(E.LodovicoError, match="newer"):
        open_archive(bad, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()


@pytest.mark.parametrize("mime", [b"application/epub+zip", b"", b"x" * 5000])
def test_wrong_type_marker(tmp_path, mime):
    bad = tmp_path / "e.lodovico"
    bad.write_bytes(_zip({MIMETYPE_NAME: mime, "META-INF/container.xml": "<x/>"}))
    with pytest.raises(E.LodovicoError):
        open_archive(bad, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()


def test_marker_not_first_or_compressed_refused(tmp_path):
    bad = tmp_path / "e.lodovico"
    bad.write_bytes(_zip({"manifest.json": "{}", MIMETYPE_NAME: MIMETYPE}))
    with pytest.raises(E.UnsupportedFile, match="not first"):
        open_archive(bad, tmp_path / "copy")


@pytest.mark.parametrize("data,word", [
    (b"", "not a Lodovico"), (b"hello world, not a zip", "not a Lodovico"),
    (b"%PDF-1.7\n" + b"x" * 100, "not a Lodovico"), (b"\x89PNG\r\n\x1a\n" + b"0" * 100, "not a Lodovico"),
])
def test_wrong_type_files(tmp_path, data, word):
    f = tmp_path / "a.lodovico"
    f.write_bytes(data)
    with pytest.raises(E.UnsupportedFile, match=word):
        open_archive(f, tmp_path / "copy")


def test_zip_without_project_refused(tmp_path):
    f = tmp_path / "a.zip"
    f.write_bytes(_zip({"photo.jpg": b"x"}))
    with pytest.raises(E.LodovicoError):
        open_archive(f, tmp_path / "copy")


def test_directory_missing(tmp_path):
    with pytest.raises(E.LodovicoError):
        open_archive(tmp_path / "missing.lodovico", tmp_path / "copy")
    with pytest.raises(E.LodovicoError):
        open_archive(tmp_path, tmp_path / "copy")


# ------------------------------------------------------------------------- damage

def test_truncated_at_many_points(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    raw = out.read_bytes()
    for frac in (0.0, 0.01, 0.1, 0.3, 0.5, 0.9, 0.999):
        f = tmp_path / "t.lodovico"
        f.write_bytes(raw[:int(len(raw) * frac)])
        with pytest.raises(E.LodovicoError):
            open_archive(f, tmp_path / "copy")
        assert not (tmp_path / "copy").exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


def test_corrupt_data_bytes_refused_or_reported(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    raw = bytearray(out.read_bytes())
    with zipfile.ZipFile(out) as z:
        zi = z.getinfo(rich.data.sources[0].stored)
    raw[zi.header_offset + 30 + len(zi.filename) + 20] ^= 0xFF               # flip a byte inside the original
    f = tmp_path / "c.lodovico"
    f.write_bytes(bytes(raw))
    with pytest.raises(E.DamagedFile, match="damaged"):
        open_archive(f, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()


def _tamper_checksum(rich, tmp_path):
    """A well-formed file whose original differs from the checksum recorded in the project."""
    out = pack(rich, tmp_path / "x.lodovico")
    stored = rich.data.sources[0].stored
    bad = tmp_path / "m.lodovico"
    _rewrite(out, bad, {stored: png_bytes(200, 150, color=1)})
    return bad, stored


def test_checksum_mismatch_refused_with_names(rich, tmp_path):
    bad, stored = _tamper_checksum(rich, tmp_path)
    with pytest.raises(E.ChecksumMismatch) as ei:
        open_archive(bad, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()
    assert ei.value.mismatches[0]["file"] == stored and ei.value.mismatches[0]["kind"] == "changed"
    assert "checksums" in ei.value.message and ei.value.to_dict()["mismatches"]


def test_checksum_mismatch_accept_damaged(rich, tmp_path):
    bad, stored = _tamper_checksum(rich, tmp_path)
    res = open_archive(bad, tmp_path / "copy", accept_damaged=True)
    assert res.mismatches and res.mismatches[0]["file"] == stored and res.notes


def test_missing_original_reported(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    stored = rich.data.sources[1].stored
    bad = tmp_path / "m.lodovico"
    _rewrite(out, bad, {stored: None})
    with pytest.raises(E.ChecksumMismatch) as ei:
        open_archive(bad, tmp_path / "copy")
    assert ei.value.mismatches[0]["kind"] == "missing"


def test_damaged_autosave_left_out(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    bad = tmp_path / "m.lodovico"
    _rewrite(out, bad, {AUTOSAVE_FILE: b"{not json"})
    res = open_archive(bad, tmp_path / "copy")
    assert any("autosave" in n for n in res.notes) and res.project.autosave_data() is None


# ------------------------------------------------------------------------- hostile

def test_backslash_still_refused_after_separator_rewrite(tmp_path, monkeypatch):
    """Windows' zip library rewrites ``\\`` to ``/`` on the visible name. The stored name must still be refused."""
    import zipfile as zf
    f = tmp_path / "h.lodovico"
    f.write_bytes(_zip({MIMETYPE_NAME: MIMETYPE, INFO_NAME: json.dumps({"format": "lodovico-project-file", "format_version": 1}),
                        "manifest.json": "{}", "sources\\x.png": "x"}))
    original = zf.ZipFile.infolist

    def rewritten(self):
        infos = original(self)
        for info in infos:
            stored = info.orig_filename or info.filename
            if "\\" in stored:
                info.orig_filename = stored
                info.filename = stored.replace("\\", "/")
        return infos

    monkeypatch.setattr(zf.ZipFile, "infolist", rewritten)
    with pytest.raises(E.LodovicoError, match="unexpected entry"):
        open_archive(f, tmp_path / "copy")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["h.lodovico"]


@pytest.mark.parametrize("name", [
    "../evil.txt", "/etc/passwd", "sources/../../b", "sources/..", "sources/.", "sources/a/b.png", "C:\\x\\y",
    "sources\\x.png", "sources/a\nb.png", "autosave/other.json", "backups/x", ".git/config",
    "sources/" + "a" * 300, "manifest.json/../x",
])
def test_hostile_names(tmp_path, name):
    f = tmp_path / "h.lodovico"
    f.write_bytes(_zip({MIMETYPE_NAME: MIMETYPE, INFO_NAME: json.dumps({"format": "lodovico-project-file", "format_version": 1}),
                        "manifest.json": "{}", name: "x"}))
    with pytest.raises(E.LodovicoError, match="unexpected entry"):
        open_archive(f, tmp_path / "copy")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["h.lodovico"]


def test_case_duplicate_names_refused(tmp_path):
    f = tmp_path / "h.zip"
    f.write_bytes(_zip({"manifest.json": "{}", "sources/A.png": "x", "sources/a.png": "y"}))
    with pytest.raises(E.InputRejected, match="unexpected entry"):
        open_archive(f, tmp_path / "copy")


def test_symlink_member_refused(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", "{}")
        zi = zipfile.ZipInfo("sources/link.png")
        zi.external_attr = (0o120777 << 16)
        z.writestr(zi, "/etc/passwd")
    f = tmp_path / "l.zip"
    f.write_bytes(buf.getvalue())
    with pytest.raises(E.InputRejected, match="link"):
        open_archive(f, tmp_path / "copy")


def test_encrypted_member_refused(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", "{}")
        zi = z.infolist()[0]
        zi.flag_bits |= 0x1
    f = tmp_path / "e.zip"
    f.write_bytes(buf.getvalue())
    with pytest.raises(E.LodovicoError):
        open_archive(f, tmp_path / "copy")


def test_zip_bomb_by_ratio(tmp_path):
    f = tmp_path / "b.lodovico"
    f.write_bytes(_zip({MIMETYPE_NAME: MIMETYPE, INFO_NAME: json.dumps({"format": "lodovico-project-file", "format_version": 1}),
                        "manifest.json": "{}", "derived/big.png": b"\x00" * 50_000_000}))
    with pytest.raises(E.TooLarge, match="zip bomb"):
        open_archive(f, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()


def test_declared_size_lie_stops_early(tmp_path, monkeypatch, rich):
    """An archive that unpacks to more than its headers declare is stopped by counting bytes."""
    out = pack(rich, tmp_path / "x.lodovico")
    stored = rich.data.sources[0].stored
    # patch the size recorded in the central directory and local header to a smaller number
    raw = bytearray(out.read_bytes())
    name = stored.encode()
    pos = raw.index(b"PK\x01\x02" + b"")  # first central header
    while True:
        end = pos + 46
        n = struct.unpack("<H", raw[pos + 28:pos + 30])[0]
        if bytes(raw[end:end + n]) == name:
            raw[pos + 24:pos + 28] = struct.pack("<I", 10)
            break
        pos = raw.index(b"PK\x01\x02", pos + 4)
    f = tmp_path / "lie.lodovico"
    f.write_bytes(bytes(raw))
    with pytest.raises(E.LodovicoError):
        open_archive(f, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()


def test_too_many_members(tmp_path, monkeypatch):
    from lodovico.limits import Limits
    lim = Limits.from_env()
    object.__setattr__(lim, "max_archive_members", 3) if hasattr(lim, "__dataclass_fields__") else None
    f = tmp_path / "m.zip"
    f.write_bytes(_zip({"manifest.json": "{}", **{f"sources/{i}.png": "x" for i in range(10)}}))
    with pytest.raises(E.LodovicoError):
        open_archive(f, tmp_path / "copy", lim)


def test_huge_manifest_refused(tmp_path):
    f = tmp_path / "m.zip"
    f.write_bytes(_zip({"manifest.json": b" " * 80_000_000}))
    with pytest.raises(E.LodovicoError):
        open_archive(f, tmp_path / "copy")


def test_info_json_garbage(tmp_path):
    for info in (b"[1]", b"{", b'{"format":"lodovico-project-file","format_version":"2"}',
                 b'{"format":"lodovico-project-file","format_version":true}', b"\xff\xfe", b"[" * 100_000):
        f = tmp_path / "g.lodovico"
        f.write_bytes(_zip({MIMETYPE_NAME: MIMETYPE, INFO_NAME: info, "manifest.json": "{}"}))
        with pytest.raises(E.LodovicoError):
            open_archive(f, tmp_path / "copy")
        assert not (tmp_path / "copy").exists()


# ------------------------------------------------------------------------- a small fuzz

def test_fuzz_random_damage_never_crashes(rich, tmp_path):
    out = pack(rich, tmp_path / "x.lodovico")
    raw = out.read_bytes()
    rnd = random.Random(1234)
    opened = 0
    for n in range(120):
        b = bytearray(raw)
        mode = n % 4
        if mode == 0:
            for _ in range(rnd.randint(1, 20)):
                b[rnd.randrange(len(b))] = rnd.randrange(256)
        elif mode == 1:
            b = b[:rnd.randrange(len(b))]
        elif mode == 2:
            i = rnd.randrange(len(b))
            b[i:i + rnd.randint(1, 200)] = b""
        else:
            i = rnd.randrange(len(b))
            b[i:i] = os.urandom(rnd.randint(1, 100))
        f = tmp_path / "f.lodovico"
        f.write_bytes(bytes(b))
        dest = tmp_path / f"o{n}"
        try:
            open_archive(f, dest)
            opened += 1
            assert Project.open(dest).report.problems == []
        except E.LodovicoError:
            assert not dest.exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


def test_cli_pack_open_inspect(rich, tmp_path):
    import subprocess
    import sys
    env = {**os.environ}

    def run(*a, cwd=tmp_path):
        return subprocess.run([sys.executable, "-m", "lodovico", *map(str, a)], capture_output=True, text=True, cwd=cwd, env=env)
    r = run("pack", rich.path)
    assert r.returncode == 0, r.stderr
    f = tmp_path / "Test project.lodovico"
    assert f.is_file()
    assert "Lodovico project file" in run("inspect", f).stdout
    r = run("unpack", f)
    assert r.returncode == 0 and (tmp_path / "Test project").is_dir(), r.stderr
    r = run("open", f)
    assert r.returncode == 0 and (tmp_path / "Test project 2").is_dir()
    r = run("unpack", f, tmp_path / "Test project")
    assert r.returncode != 0 and "already exists" in r.stderr + r.stdout
    r = run("unpack", tmp_path / "nonexistent.lodovico", tmp_path / "zz")
    assert r.returncode != 0

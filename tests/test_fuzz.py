"""Property-based fuzzing (Hypothesis) of the image, PDF, manifest, MEI and archive readers.

Mutations are applied to real files (including the owner's Gabrieli page).
The decoders are called in-process here for speed, which is the stricter test:
any crash would take down the test run itself. The only acceptable outcomes
are success or a LodovicoError with a plain message.
"""
import io
import json
import zipfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from lodovico import errors as E, mei
from lodovico.imaging import decode_image_file, render_pdf
from lodovico.limits import Limits
from lodovico.sniff import detect_bytes

from conftest import FIXTURES, jpeg_bytes, pdf_bytes, png_bytes, tiff_bytes

LIM = Limits(max_pixels=20_000_000, max_side=20_000, max_pages=200).to_dict()


def _gabrieli_crop() -> bytes:
    from PIL import Image
    p = FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg"
    if not p.exists():
        return png_bytes(120, 80)
    im = Image.open(p).crop((0, 0, 240, 160))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


SEEDS = {
    "png": png_bytes(48, 32, mode="RGB", color=(10, 200, 30)),
    "png16": None,
    "jpeg": jpeg_bytes(48, 32, orientation=6),
    "tiff": tiff_bytes(3, 24, 16),
    "tiff_lzw": tiff_bytes(2, 24, 16, mode="RGB", compression="tiff_lzw"),
    "pdf": pdf_bytes(2, size=(60, 80)),
    "gabrieli": _gabrieli_crop(),
}


def _png16():
    import numpy as np
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray((np.arange(600, dtype=np.uint16).reshape(20, 30) * 99)).save(buf, format="PNG")
    return buf.getvalue()


SEEDS["png16"] = _png16()


@st.composite
def mutated(draw, seed_bytes: bytes):
    data = bytearray(seed_bytes)
    n_ops = draw(st.integers(1, 6))
    for _ in range(n_ops):
        op = draw(st.sampled_from(["flip", "set", "insert", "delete", "truncate", "dup", "zero"]))
        if not data:
            break
        pos = draw(st.integers(0, len(data) - 1))
        if op == "flip":
            data[pos] ^= 1 << draw(st.integers(0, 7))
        elif op == "set":
            data[pos] = draw(st.sampled_from([0, 0xFF, 0x7F, 0x80, draw(st.integers(0, 255))]))
        elif op == "insert":
            data[pos:pos] = draw(st.binary(min_size=1, max_size=64))
        elif op == "delete":
            del data[pos:pos + draw(st.integers(1, 64))]
        elif op == "truncate":
            del data[max(8, pos):]
        elif op == "dup":
            ln = draw(st.integers(1, 256))
            data[pos:pos] = data[pos:pos + ln]
        elif op == "zero":
            ln = draw(st.integers(1, 128))
            data[pos:pos + ln] = b"\x00" * len(data[pos:pos + ln])
    return bytes(data)


def _decode(tmp_path: Path, data: bytes):
    fmt = detect_bytes(data[:1024])
    if fmt is None:
        return "unrecognised"
    f = tmp_path / "f.bin"
    f.write_bytes(data)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    try:
        if fmt == "pdf":
            render_pdf(emit=lambda *a: None, path=str(f), out_dir=str(out), limits=LIM, dpi=36)
        else:
            decode_image_file(emit=lambda *a: None, path=str(f), fmt=fmt, out_dir=str(out), limits=LIM)
        return "ok"
    except E.LodovicoError as e:
        assert e.message and "Traceback" not in e.message
        return type(e).__name__


@pytest.mark.parametrize("seed", sorted(SEEDS))
def test_mutated_real_files(tmp_path_factory, seed):
    base = SEEDS[seed]

    @settings(max_examples=150, deadline=None, suppress_health_check=list(HealthCheck), database=None)
    @given(mutated(base))
    def inner(data):
        _decode(tmp_path_factory.mktemp("fz"), data)

    inner()


@settings(max_examples=200, deadline=None, database=None)
@given(st.binary(max_size=2048), st.sampled_from([b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"II*\x00", b"MM\x00*",
                                                   b"%PDF-1.4\n"]))
def test_random_bytes_behind_magic(tmp_path_factory, body, magic):
    _decode(tmp_path_factory.mktemp("rb"), magic + body)


# ---------------------------------------------------------------- manifest

@pytest.fixture(scope="module")
def manifest_seed(tmp_path_factory):
    from lodovico import ops
    from lodovico.importer import import_files
    from lodovico.project import Project
    root = tmp_path_factory.mktemp("seed")
    p = Project.create(root / "p")
    f = root / "a.png"
    f.write_bytes(png_bytes(100, 100))
    import_files(p, [f])
    ops.add_region(Project.open(p.path), "p-0001", (1, 1, 50, 50), rotate=90, label="Cantus")
    return Project.open(p.path)


def _json_mutations():
    leaf = st.one_of(st.none(), st.booleans(), st.integers(-2**70, 2**70), st.floats(allow_nan=False),
                     st.text(max_size=30), st.just(["x"]), st.just({}))
    return leaf


@settings(max_examples=250, deadline=None, suppress_health_check=list(HealthCheck), database=None)
@given(data=st.data())
def test_manifest_field_fuzz(manifest_seed, tmp_path_factory, data):
    """Replace random fields of a real manifest with junk: opening never fails unexpectedly."""
    import shutil
    from lodovico.project import Project
    d = json.loads((manifest_seed.path / "manifest.json").read_text())
    paths = []

    def walk(o, pre):
        if isinstance(o, dict):
            for k, v in o.items():
                paths.append(pre + [k])
                walk(v, pre + [k])
        elif isinstance(o, list):
            for i, v in enumerate(o):
                paths.append(pre + [i])
                walk(v, pre + [i])
    walk(d, [])
    for _ in range(data.draw(st.integers(1, 4))):
        path = data.draw(st.sampled_from(paths))
        tgt = d
        try:
            for k in path[:-1]:
                tgt = tgt[k]
            tgt[path[-1]] = data.draw(_json_mutations())
        except (KeyError, IndexError, TypeError):
            pass
    dest = tmp_path_factory.mktemp("mf") / "p"
    shutil.copytree(manifest_seed.path, dest)
    (dest / "manifest.json").write_text(json.dumps(d))
    try:
        p = Project.open(dest)
        p.summary()
    except E.LodovicoError:
        pass


@settings(max_examples=200, deadline=None, suppress_health_check=list(HealthCheck), database=None)
@given(data=st.data())
def test_mei_bytes_fuzz(manifest_seed, data):
    raw = (manifest_seed.path / "project.mei").read_bytes()
    m = data.draw(mutated(raw))
    for fn in (mei.generation_of, mei.schema_errors):
        fn(m)
    try:
        mei.facsimile_from_mei(m)
    except E.LodovicoError:
        pass


@pytest.fixture(scope="module")
def archive_seed(manifest_seed, tmp_path_factory):
    """One packed .lodovico file, made once, so the mutations are drawn from stable bytes."""
    from lodovico.archive import pack
    out = pack(manifest_seed, tmp_path_factory.mktemp("zseed") / "seed.lodovico")
    return out.read_bytes()


@settings(max_examples=150, deadline=None, suppress_health_check=list(HealthCheck), database=None)
@given(data=st.data())
def test_archive_fuzz(archive_seed, tmp_path_factory, data):
    from lodovico.archive import unpack
    root = tmp_path_factory.mktemp("zf")
    m = data.draw(mutated(archive_seed))
    bad = root / "m.lodovico"
    bad.write_bytes(m)
    try:
        unpack(bad, root / "out")
    except E.LodovicoError:
        assert not (root / "out").exists()

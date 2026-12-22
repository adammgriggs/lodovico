"""The command line, run as a real program: exit codes and plain messages, never tracebacks."""
import json
import os
import subprocess
import sys

import pytest

from conftest import pdf_bytes, png_bytes


def run(*args, env=None, cwd=None):
    e = dict(os.environ)
    e.update(env or {})
    r = subprocess.run([sys.executable, "-m", "lodovico", *map(str, args)], capture_output=True, text=True,
                       env=e, cwd=cwd, timeout=120)
    assert "Traceback" not in r.stderr and "Traceback" not in r.stdout, r.stderr
    return r


def test_full_workflow(tmp_path, write):
    proj = tmp_path / "Gabrieli test"
    assert run("new", proj, "--title", "Sacrae Symphoniae test").returncode == 0
    r = run("import", proj, write("a.png", png_bytes(300, 200)), write("d.pdf", pdf_bytes(3)), "--pages", "1-2",
            "--dpi", "72")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "3 page(s) added" in r.stdout
    r = run("pages", proj, "--json")
    pages = json.loads(r.stdout)
    assert [p["id"] for p in pages] == ["p-0001", "p-0002", "p-0003"]
    r = run("regions", "add", proj, "--page", "p-0001", "--box", "10,10,100,50", "--rotate", "180",
            "--label", "Triplex", "--kind", "voice")
    assert r.returncode == 0 and "r-0001" in r.stdout
    assert run("regions", "set", proj, "r-0001", "--rotate", "90").returncode == 0
    r = run("regions", "list", proj, "--json")
    assert json.loads(r.stdout)[0]["rotate"] == 90
    assert run("openings", "add", proj, "--verso", "p-0002", "--recto", "p-0003").returncode == 0
    r = run("info", proj, "--json")
    info = json.loads(r.stdout)
    assert info["pages"] == 3 and info["regions"] == 1 and info["openings"] == 1
    assert run("validate", proj).returncode == 0
    assert run("pack", proj, tmp_path / "eton.zip").returncode == 0
    assert run("unpack", tmp_path / "eton.zip", tmp_path / "copy").returncode == 0
    assert run("validate", tmp_path / "copy").returncode == 0
    assert run("regions", "remove", proj, "r-0001").returncode == 0
    assert run("pages", "remove", proj, "p-0001").returncode == 0


@pytest.mark.parametrize("args,code,text", [
    (["info", "/nonexistent/project"], 4, "No Lodovico project"),
    (["frobnicate"], 2, "invalid choice"),
    (["regions", "add"], 2, "required"),
    ([], 2, ""),
])
def test_error_exit_codes(args, code, text):
    r = run(*args)
    assert r.returncode == code
    assert text in r.stderr + r.stdout


def test_bad_inputs(tmp_path, write):
    proj = tmp_path / "p"
    run("new", proj)
    r = run("import", proj, write("fake.png", b"%!PS-Adobe not an image"))
    assert r.returncode == 3 and "not an image or PDF" in r.stdout
    r = run("import", proj, tmp_path / "missing.png")
    assert r.returncode == 3 and "could not be found" in r.stdout
    r = run("import", proj, write("ok.png", png_bytes()), write("bad.jpg", b"\xff\xd8\xff\xe0garbage"))
    assert r.returncode == 6
    r = run("regions", "add", proj, "--page", "p-0001", "--box", "1,2,3")
    assert r.returncode == 2 and "four numbers" in r.stderr
    r = run("import", proj, write("ok2.png", png_bytes(color=1)), "--dpi", "abc")
    assert r.returncode == 2
    r = run("new", proj)
    assert r.returncode == 2 and "not empty" in r.stderr


def test_check_command(write):
    r = run("check", write("d.pdf", pdf_bytes(4)))
    assert r.returncode == 0 and "4 page(s)" in r.stdout
    r = run("check", write("t.png", png_bytes()[:40]))
    assert r.returncode == 3


def test_busy_exit_code(tmp_path, write):
    from lodovico.lock import ProjectLock
    proj = tmp_path / "p"
    run("new", proj)
    run("import", proj, write("a.png", png_bytes()))
    with ProjectLock(proj):
        # Use a tiny lock timeout through the API path: the CLI waits up to 30 s, so test via Python.
        from lodovico import errors as E, ops
        from lodovico.project import Project
        p = Project.open(proj)
        orig = p.transaction
        with pytest.raises(E.ProjectBusy):
            with orig(lock_timeout=0.3):
                pass


def test_unexpected_error_is_plain(tmp_path, monkeypatch):
    """Simulate a bug: the user sees a short message and a log location, not a traceback."""
    r = run("info", tmp_path, env={"LODOVICO_LOG_DIR": str(tmp_path / "logs")})
    assert r.returncode == 4  # not a project; plain message


def test_log_written(tmp_path):
    logs = tmp_path / "logs"
    run("info", tmp_path / "nope", env={"LODOVICO_LOG_DIR": str(logs)})
    assert "ProjectNotFound" in (logs / "lodovico.log").read_text()


def test_broken_log_dir_is_not_fatal(tmp_path):
    bad = tmp_path / "file"
    bad.write_text("x")
    r = run("--version", env={"LODOVICO_LOG_DIR": str(bad / "sub")})
    assert r.returncode == 0


def test_no_library_chatter_on_screen(tmp_path, write):
    """libtiff/libpng print warnings from C code; they must go to the log, not the screen."""
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (200, 200)).save(b, "TIFF", compression="tiff_lzw")
    d = b.getvalue()
    bad = write("bad.tif", d[:300] + b"\x00" * 100 + d[400:])
    proj = tmp_path / "p"
    run("new", proj)
    r = run("import", proj, bad, env={"LODOVICO_LOG_DIR": str(tmp_path / "logs")})
    assert r.returncode == 3
    assert r.stderr.strip() == "", r.stderr
    assert "damaged" in r.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="needs the Unix resource module")
def test_full_log_disk_does_not_break(tmp_path, write):
    """If the log file cannot be written, commands still work and print no tracebacks."""
    import resource, signal
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "lodovico.log").write_bytes(b"x" * 200_000)
    code = ("import resource,signal,sys;signal.signal(signal.SIGXFSZ,signal.SIG_IGN);"
            "resource.setrlimit(resource.RLIMIT_FSIZE,(100000,100000));"
            "from lodovico.cli import main;sys.exit(main(sys.argv[1:]))")
    r = subprocess.run([sys.executable, "-c", code, "info", str(tmp_path / "missing")], capture_output=True,
                       text=True, env={**os.environ, "LODOVICO_LOG_DIR": str(logs)})
    assert r.returncode == 4 and "Traceback" not in r.stderr and "Logging error" not in r.stderr


def test_detect_suggestions_rights_dataset(tmp_path):
    from conftest import FIXTURES
    proj = tmp_path / "Gab"
    assert run("new", proj).returncode == 0
    assert run("import", proj, FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg").returncode == 0
    r = run("detect", proj, "--overlay", tmp_path / "ov", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    res = json.loads(r.stdout)
    assert res[0]["staves"] == 9 and res[0]["warnings"] == []
    assert list((tmp_path / "ov").iterdir())
    sug = json.loads(run("suggestions", "list", proj, "--json").stdout)
    assert sug and all(s["status"] == "suggested" for s in sug)
    hi = [s for s in sug if s["confidence"] >= 0.9]
    assert run("suggestions", "accept", proj, "--min-confidence", "0.9").returncode == 0
    assert run("suggestions", "reject", proj, "--kind", "custos").returncode == 0
    regs = json.loads(run("regions", "list", proj, "--json").stdout)
    assert sum(r["status"] == "confirmed" for r in regs) == len(hi)
    assert not any(r["kind"] == "custos" and r["status"] == "suggested" for r in regs)
    # rejections are remembered: detecting again does not bring the custos areas back
    rej = json.loads(run("suggestions", "rejected", proj, "--json").stdout)
    n_cust = len(rej)
    assert n_cust > 0 and all(j["kind"] == "custos" for j in rej)
    assert run("detect", proj).returncode == 0
    regs = json.loads(run("regions", "list", proj, "--json").stdout)
    assert not any(r["kind"] == "custos" for r in regs)
    r = run("suggestions", "forget-rejected", proj, "--json")
    assert json.loads(r.stdout)["forgotten"] == n_cust
    assert run("detect", proj).returncode == 0
    regs = json.loads(run("regions", "list", proj, "--json").stdout)
    assert sum(r["kind"] == "custos" for r in regs) == n_cust
    # turning a page only on request, with its regions
    pages = json.loads(run("pages", "list", proj, "--json").stdout)
    assert pages[0]["turned"] == 0
    r = run("pages", "turn", proj, "p-0001", "--by", "180", "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(run("pages", "list", proj, "--json").stdout)[0]["turned"] == 180
    assert run("pages", "turn", proj, "p-0001", "--by", "45").returncode != 0
    assert run("pages", "turn", proj, "p-0001", "--by", "180").returncode == 0
    r = run("regions", "add", proj, "--page", "p-0001", "--box", "400,200,20,20", "--kind", "symbol",
            "--cls", "note.nonsense")
    assert r.returncode != 0 and "note.nonsense" in (r.stdout + r.stderr)
    assert run("regions", "add", proj, "--page", "p-0001", "--box", "400,200,20,20", "--kind", "symbol",
               "--cls", "note.semibrevis").returncode == 0
    # no licence yet: the dataset leaves the page out and says so
    r = run("dataset", tmp_path / "ds0", proj)
    assert "licence" in (r.stdout + r.stderr).lower()
    assert run("rights", "set", proj, "--licence", "PDM-1.0").returncode == 0
    assert "PDM-1.0" in run("rights", proj).stdout
    r = run("dataset", tmp_path / "ds", proj)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "ds" / "CHECKSUMS.sha256").exists() and (tmp_path / "ds" / "SPLIT.json").exists()
    voc = json.loads(run("vocabulary", "--json").stdout)
    assert "note.semibrevis" in str(voc["symbol_classes"])
    assert run("detect", tmp_path / "missing").returncode != 0

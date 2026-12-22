"""Stress scenarios shared by tests/test_stress.py (moderate sizes) and
tools/stress_report.py (large sizes, prints numbers).

Each scenario returns a dict of measurements and raises AssertionError if the
stability rules are broken.
"""
from __future__ import annotations

import io
import json
import os
import random
import resource
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

PY = sys.executable
ROOT = Path(__file__).resolve().parent.parent


def _env(**extra):
    e = dict(os.environ)
    e.setdefault("LODOVICO_LOG_DIR", "/tmp/lodovico-stress-logs")
    e.update({k: str(v) for k, v in extra.items()})
    return e


def cli(*args, env=None, timeout=600):
    r = subprocess.run([PY, "-m", "lodovico", *map(str, args)], capture_output=True, text=True,
                       env=_env(**(env or {})), timeout=timeout)
    assert "Traceback" not in r.stderr + r.stdout, r.stderr[-2000:]
    return r


def _peak_child_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024


# ------------------------------------------------------------ 1. mutation fuzz

def _mutate(data: bytes, rng: random.Random) -> bytes:
    b = bytearray(data)
    for _ in range(rng.randint(1, 8)):
        if not b:
            break
        pos = rng.randrange(len(b))
        op = rng.choice(["flip", "byte", "insert", "delete", "truncate", "dup", "zero", "splice"])
        if op == "flip":
            b[pos] ^= 1 << rng.randrange(8)
        elif op == "byte":
            b[pos] = rng.choice([0, 255, 127, 128, rng.randrange(256)])
        elif op == "insert":
            b[pos:pos] = os.urandom(rng.randint(1, 128))
        elif op == "delete":
            del b[pos:pos + rng.randint(1, 512)]
        elif op == "truncate":
            del b[max(16, pos):]
        elif op == "dup":
            ln = rng.randint(1, 2048)
            b[pos:pos] = b[pos:pos + ln]
        elif op == "zero":
            ln = rng.randint(1, 512)
            b[pos:pos + ln] = bytes(len(b[pos:pos + ln]))
        elif op == "splice":
            v = rng.choice([b"\xff\xff\xff\xff", b"\x7f\xff\xff\xff", b"\x00\x00\x00\x00", b"\x80\x00\x00\x00"])
            b[pos:pos + 4] = v
    return bytes(b)


def _fuzz_one(args):
    """Runs in a pool process: full production decode path (content check + isolated helper)."""
    path, = args
    from lodovico import errors as E
    from lodovico.limits import Limits
    from lodovico.sniff import check_file
    from lodovico.worker import run_isolated
    import tempfile
    lim = Limits(worker_timeout_s=60, worker_page_timeout_s=20, worker_memory_bytes=2 * 1024**3,
                 max_pixels=60_000_000)
    t = time.monotonic()
    try:
        fmt, _ = check_file(path, lim)
        with tempfile.TemporaryDirectory() as td:
            if fmt == "pdf":
                run_isolated("lodovico.imaging:render_pdf",
                             {"path": path, "out_dir": td, "limits": lim.to_dict(), "dpi": 50, "name": "f"},
                             total_timeout=60, idle_timeout=20, memory_bytes=lim.worker_memory_bytes)
            else:
                run_isolated("lodovico.imaging:decode_image_file",
                             {"path": path, "fmt": fmt, "out_dir": td, "limits": lim.to_dict(), "name": "f"},
                             total_timeout=60, idle_timeout=20, memory_bytes=lim.worker_memory_bytes)
        outcome = "accepted"
    except E.WorkerCrashed as e:
        outcome = "crash-contained" if "crashed" in e.message or "stopped" in e.message else "rejected:" + type(e).__name__
    except E.LimitExceeded as e:
        outcome = "limit:" + type(e).__name__
    except E.LodovicoError as e:
        outcome = "rejected:" + type(e).__name__
    except BaseException as e:  # noqa: BLE001
        outcome = "UNEXPECTED:" + repr(e)[:200]
    return outcome, time.monotonic() - t


def seed_files(workdir: Path) -> dict[str, bytes]:
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import FIXTURES, jpeg_bytes, pdf_bytes, png_bytes, tiff_bytes
    from PIL import Image
    seeds = {"png_rgb": png_bytes(400, 300, mode="RGB", color=(30, 60, 90)),
             "jpeg_exif": jpeg_bytes(400, 300, orientation=8),
             "tiff_multi": tiff_bytes(4, 200, 150),
             "tiff_lzw_rgb": tiff_bytes(2, 200, 150, mode="RGB", compression="tiff_lzw"),
             "tiff_g4": None, "pdf": pdf_bytes(3, size=(200, 280))}
    buf = io.BytesIO()
    Image.new("1", (400, 300), 1).save(buf, format="TIFF", compression="group4")
    seeds["tiff_g4"] = buf.getvalue()
    g = FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg"
    if g.exists():
        seeds["gabrieli_png"] = g.read_bytes()
        buf = io.BytesIO()
        Image.open(g).convert("RGB").save(buf, format="JPEG", quality=85)
        seeds["gabrieli_jpeg"] = buf.getvalue()
    return seeds


def mutation_fuzz(workdir: Path, per_seed: int = 50, workers: int = 6, seed: int = 1615) -> dict:
    rng = random.Random(seed)
    workdir.mkdir(parents=True, exist_ok=True)
    jobs = []
    seeds = seed_files(workdir)
    for name, data in seeds.items():
        for i in range(per_seed):
            p = workdir / f"{name}-{i:05d}.bin"
            p.write_bytes(_mutate(data, rng))
            jobs.append((name, str(p)))
    t = time.monotonic()
    with ProcessPoolExecutor(workers) as ex:
        results = list(ex.map(_fuzz_one, [(p,) for _, p in jobs], chunksize=4))
    elapsed = time.monotonic() - t
    by_seed: dict[str, Counter] = {}
    total = Counter()
    for (name, _), (outcome, _dt) in zip(jobs, results):
        key = outcome.split(":")[0] if not outcome.startswith("UNEXPECTED") else outcome
        by_seed.setdefault(name, Counter())[key] += 1
        total[outcome] += 1
    unexpected = [o for o in total if o.startswith("UNEXPECTED")]
    max_dt = max(dt for _, dt in results)
    shutil.rmtree(workdir, ignore_errors=True)
    assert not unexpected, unexpected
    return {"files": len(jobs), "seeds": len(seeds), "elapsed_s": round(elapsed, 1),
            "slowest_file_s": round(max_dt, 2), "outcomes": dict(total.most_common()),
            "by_seed": {k: dict(v) for k, v in by_seed.items()}, "unexpected": len(unexpected)}


# --------------------------------------------------------- 2. large inputs

def large_inputs(workdir: Path, big_side=(16000, 12000)) -> dict:
    from PIL import Image
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import png_bomb_real, png_claiming_size
    workdir.mkdir(parents=True, exist_ok=True)
    out = {}
    proj = workdir / "large"
    cli("new", proj)
    big = workdir / "big.png"
    w, h = big_side
    Image.new("L", (w, h), 230).save(big, compress_level=1)
    out["big_image_px"] = f"{w}x{h} ({w * h / 1e6:.0f} MP, {big.stat().st_size / 1e6:.1f} MB file)"
    t = time.monotonic()
    r = cli("import", proj, big, "-q")
    out["big_image_import_s"] = round(time.monotonic() - t, 1)
    out["big_image_exit"] = r.returncode
    assert r.returncode == 0, r.stdout + r.stderr
    out["peak_helper_rss_mb"] = round(_peak_child_rss_mb())
    # A realistic scan: an incompressible full-colour JPEG.
    jw, jh = (w * 5 // 8, h * 5 // 8)
    noise = [Image.effect_noise((jw, jh), 40 + 10 * k) for k in range(3)]
    scan = workdir / "scan.jpg"
    Image.merge("RGB", noise).save(scan, quality=92)
    del noise
    out["realistic_jpeg"] = f"{jw}x{jh} ({jw * jh / 1e6:.0f} MP, {scan.stat().st_size / 1e6:.1f} MB file)"
    t = time.monotonic()
    r = cli("import", proj, scan, "-q")
    out["realistic_jpeg_import_s"] = round(time.monotonic() - t, 1)
    assert r.returncode == 0, r.stdout + r.stderr
    out["peak_helper_rss_mb_after_jpeg"] = round(_peak_child_rss_mb())
    too_big = workdir / "too_big.png"
    too_big.write_bytes(png_claiming_size(20000, 20000))
    t = time.monotonic()
    r = cli("import", proj, too_big)
    out["400MP_header_refused_s"] = round(time.monotonic() - t, 2)
    assert r.returncode == 3
    bomb = workdir / "bomb.png"
    bomb.write_bytes(png_bomb_real(30000))
    out["real_bomb"] = f"{bomb.stat().st_size / 1e6:.2f} MB file inflating to 900 MB"
    t = time.monotonic()
    r = cli("import", proj, bomb)
    out["real_bomb_refused_s"] = round(time.monotonic() - t, 2)
    assert r.returncode == 3
    assert cli("validate", proj).returncode == 0
    shutil.rmtree(workdir, ignore_errors=True)
    return out


# --------------------------------------------------------- 3. many pages

def many_pages(workdir: Path, pdf_pages=1000, tiff_frames=300, over_limit=5001) -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import blank_pdf_bytes, tiff_bytes
    workdir.mkdir(parents=True, exist_ok=True)
    out = {}
    proj = workdir / "many"
    cli("new", proj)
    pdf = workdir / "many.pdf"
    pdf.write_bytes(blank_pdf_bytes(pdf_pages, 300, 420))
    t = time.monotonic()
    r = cli("import", proj, pdf, "--dpi", "50", "-q", "--json")
    out[f"pdf_{pdf_pages}_pages_import_s"] = round(time.monotonic() - t, 1)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["pages_added"] == pdf_pages
    tif = workdir / "many.tif"
    tif.write_bytes(tiff_bytes(tiff_frames, 120, 90))
    t = time.monotonic()
    r = cli("import", proj, tif, "-q")
    out[f"tiff_{tiff_frames}_frames_import_s"] = round(time.monotonic() - t, 1)
    assert r.returncode == 0
    t = time.monotonic()
    r = cli("info", proj, "--json")
    out["info_s"] = round(time.monotonic() - t, 2)
    out["total_pages"] = json.loads(r.stdout)["pages"]
    t = time.monotonic()
    r = cli("regions", "add", proj, "--page", "p-0500", "--box", "1,1,10,10")
    out["region_add_with_1300_pages_s"] = round(time.monotonic() - t, 2)
    t = time.monotonic()
    assert cli("validate", proj).returncode == 0
    out["validate_with_checksums_s"] = round(time.monotonic() - t, 1)
    huge = workdir / "huge.pdf"
    huge.write_bytes(blank_pdf_bytes(over_limit, 100, 100))
    t = time.monotonic()
    r = cli("import", proj, huge)
    out[f"pdf_{over_limit}_pages_refused_s"] = round(time.monotonic() - t, 2)
    assert r.returncode == 3 and "limit" in r.stdout
    shutil.rmtree(workdir, ignore_errors=True)
    return out


# ---------------------------------------------------------- 4. concurrency

def _add_regions(args):
    proj, worker, n = args
    from lodovico import ops
    from lodovico.project import Project
    ok = 0
    for i in range(n):
        p = Project.open(proj)
        ops.add_region(p, "p-0001", (worker, i, 5, 5), label=f"w{worker}-{i}")
        ok += 1
    return ok


def _import_one(args):
    proj, f = args
    from lodovico.importer import import_files
    from lodovico.project import Project
    return import_files(Project.open(proj), [f]).pages_added


def concurrency(workdir: Path, procs=8, per_proc=25, import_procs=4) -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import png_bytes
    workdir.mkdir(parents=True, exist_ok=True)
    proj = workdir / "conc"
    cli("new", proj)
    f = workdir / "page.png"
    f.write_bytes(png_bytes(500, 500))
    cli("import", proj, f)
    files = []
    for i in range(import_procs * 3):
        p = workdir / f"imp{i}.png"
        p.write_bytes(png_bytes(50, 50, color=i))
        files.append(str(p))
    t = time.monotonic()
    with ProcessPoolExecutor(procs + import_procs) as ex:
        reg = ex.map(_add_regions, [(str(proj), w, per_proc) for w in range(procs)])
        imp = ex.map(_import_one, [(str(proj), fp) for fp in files])
        regions_added, pages_added = sum(reg), sum(imp)
    elapsed = time.monotonic() - t
    from lodovico import ops
    from lodovico.project import Project
    p = Project.open(proj)
    labels = {r.label for r in p.data.regions}
    assert regions_added == procs * per_proc == len(p.data.regions) == len(labels)
    assert pages_added == len(files) and len(p.data.pages) == len(files) + 1
    res = ops.validate(p)
    assert res["ok"], res
    # Threads in one process (as the local service would run them).
    t2 = time.monotonic()
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(lambda i: ops.add_region(Project.open(proj), "p-0001", (400, i, 5, 5), label=f"t{i}"),
                    range(64)))
    thread_elapsed = time.monotonic() - t2
    p = Project.open(proj)
    assert len(p.data.regions) == procs * per_proc + 64
    shutil.rmtree(workdir, ignore_errors=True)
    return {"processes": procs + import_procs, "region_writes": regions_added, "imports": pages_added,
            "lost_updates": 0, "elapsed_s": round(elapsed, 1), "thread_writes": 64,
            "thread_elapsed_s": round(thread_elapsed, 1), "final_generation": p.data.generation}


# ------------------------------------------------- 5. kills and crashes mid-save

_SAVER = r"""
import sys
from lodovico import ops
from lodovico.project import Project
p = sys.argv[1]
i = 0
while True:
    proj = Project.open(p)
    ops.add_region(proj, "p-0001", (i % 400, 0, 5, 5), label=f"k{i}")
    print(i, flush=True)
    i += 1
"""


def kill_mid_save(workdir: Path, kills=60, seed=7) -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import png_bytes
    from lodovico import ops
    from lodovico.project import Project
    rng = random.Random(seed)
    workdir.mkdir(parents=True, exist_ok=True)
    proj = workdir / "kill"
    cli("new", proj)
    f = workdir / "page.png"
    f.write_bytes(png_bytes(500, 500))
    cli("import", proj, f)
    recovered = rerun_mei = 0
    max_lost = 0
    committed_before = 0
    for k in range(kills):
        pr = subprocess.Popen([PY, "-c", _SAVER, str(proj)], stdout=subprocess.PIPE, text=True, env=_env())
        time.sleep(rng.uniform(0.3, 1.2))
        pr.send_signal(signal.SIGKILL)
        out, _ = pr.communicate()
        confirmed = len(out.split())  # saves the child reported as finished
        p = Project.open(proj)
        if p.report.recovered_from:
            recovered += 1
        if p.report.mei_stale:
            rerun_mei += 1
        n = len(p.data.regions)
        # Every save the child confirmed must be there; at most one unconfirmed extra.
        assert committed_before + confirmed <= n <= committed_before + confirmed + 1, (k, n, committed_before, confirmed)
        res = ops.validate(p, repair=bool(p.report.problems), deep=False)
        assert res["ok"], res
        committed_before = len(Project.open(proj).data.regions)
    # Kills in the middle of imports (copying, decoding, moving files, saving).
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import pdf_bytes
    pdf = workdir / "imp.pdf"
    pdf.write_bytes(pdf_bytes(30, size=(300, 400)))
    import_kills = 0
    for k in range(max(5, kills // 5)):
        pr = subprocess.Popen([PY, "-m", "lodovico", "import", str(proj), str(pdf), "--dpi", "72", "-q"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_env())
        time.sleep(rng.uniform(0.05, 1.0))
        pr.send_signal(signal.SIGKILL)
        pr.wait()
        import_kills += 1
        p = Project.open(proj)
        assert not p.report.recovered_from
        res = ops.validate(p, repair=True, deep=False)
        assert res["ok"], res
        # Remove the PDF's pages again so the next import has work to do.
        for pg in [x for x in p.data.pages if x.source_id != "src-0001"]:
            ops.remove_page(Project.open(proj), pg.id)
    # Deterministic crash points inside a save.
    points = ["before_replace:project.mei", "after_mei", "before_replace:manifest.json", "after_manifest"]
    point_results = {}
    for pt in points:
        before = len(Project.open(proj).data.regions)
        code = subprocess.run([PY, "-m", "lodovico", "regions", "add", str(proj), "--page", "p-0001",
                               "--box", "1,1,5,5", "--label", pt], env=_env(LODOVICO_FAULT_INJECT=pt),
                              capture_output=True).returncode
        p = Project.open(proj)
        after = len(p.data.regions)
        assert code == 99 and after in (before, before + 1)
        assert not p.report.recovered_from
        ops.validate(p, repair=True)
        assert ops.validate(Project.open(proj))["ok"]
        point_results[pt] = "kept new save" if after == before + 1 else "kept previous save"
    final = Project.open(proj)
    shutil.rmtree(workdir, ignore_errors=True)
    return {"random_kills_during_saves": kills, "random_kills_during_imports": import_kills,
            "regions_committed": len(final.data.regions),
            "manifest_recoveries_needed": recovered, "mei_rewrites_needed": rerun_mei,
            "corrupted_projects": 0, "lost_confirmed_saves": 0, "fault_points": point_results}


# ------------------------------------------- 6. disk full and read-only folders

_FSIZE = r"""
import resource, signal, sys
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (int(sys.argv[1]), int(sys.argv[1])))
from lodovico.cli import main
sys.exit(main(sys.argv[2:]))
"""


def storage_failures(workdir: Path) -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import png_bytes
    from PIL import Image
    from lodovico.project import Project
    workdir.mkdir(parents=True, exist_ok=True)
    out = {}
    proj = workdir / "disk"
    cli("new", proj)
    small = workdir / "s.png"
    small.write_bytes(png_bytes(300, 300))
    cli("import", proj, small)
    big = workdir / "big.png"
    Image.effect_noise((1500, 1500), 64).save(big)  # ~2 MB of incompressible data
    manifest_before = (proj / "manifest.json").read_bytes()
    r = subprocess.run([PY, "-c", _FSIZE, str(1024 * 1024), "import", str(proj), str(big)],
                       capture_output=True, text=True, env=_env())
    out["import_with_1MB_file_limit_exit"] = r.returncode
    out["import_message"] = r.stdout.strip().splitlines()[0] if r.stdout.strip() else r.stderr.strip()[:200]
    assert r.returncode == 7 and "disk space" in r.stdout and "Traceback" not in r.stderr + r.stdout
    assert (proj / "manifest.json").read_bytes() == manifest_before
    # Region save when the manifest cannot grow.
    size = (proj / "manifest.json").stat().st_size
    r = subprocess.run([PY, "-c", _FSIZE, str(size), "regions", "add", str(proj), "--page", "p-0001",
                        "--box", "1,1,5,5", "--label", "x" * 150], capture_output=True, text=True, env=_env())
    out["save_when_disk_full_exit"] = r.returncode
    assert r.returncode == 7 and "Traceback" not in r.stderr
    assert (proj / "manifest.json").read_bytes() == manifest_before
    assert not list(proj.rglob("*.tmp")), "temporary files left behind"
    assert cli("validate", proj).returncode == 0
    # Read-only project folder.
    for d in [proj, *[p for p in proj.rglob("*") if p.is_dir()]]:
        os.chmod(d, 0o555)
    try:
        r = cli("info", proj)
        out["readonly_info_exit"] = r.returncode
        assert r.returncode == 0
        r = cli("validate", proj)
        out["readonly_validate_exit"] = r.returncode
        assert r.returncode == 0
        r = cli("regions", "add", proj, "--page", "p-0001", "--box", "1,1,5,5")
        out["readonly_region_add_exit"] = r.returncode
        out["readonly_message"] = r.stderr.strip().splitlines()[0]
        assert r.returncode == 7
        r = cli("import", proj, small)
        out["readonly_import_exit"] = r.returncode
        assert r.returncode == 7
        r = cli("new", proj / "sub")
        assert r.returncode == 7
    finally:
        for d in [proj, *[p for p in proj.rglob("*") if p.is_dir()]]:
            os.chmod(d, 0o755)
    _probs = Project.open(proj).report.problems
    assert _probs == [], _probs
    shutil.rmtree(workdir, ignore_errors=True)
    return out


# ------------------------------------------------- 7. unicode and odd paths

ODD_NAMES = ["Missa ☃ 𝄞 ñ", "מיסה", "名前の付いた", "e\u0301te\u0301", "  spaces  ", "-dash-first",
             "semi;colon & amp", "quote'and\"dq", "x" * 200, "new\nline", "tab\there", "CON", "dots...",
             "%s%n%x", "$(echo hi)", "back\\slash"]


def odd_paths(workdir: Path) -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import pdf_bytes, png_bytes
    from lodovico import ops
    from lodovico.importer import import_files
    from lodovico.project import Project
    workdir.mkdir(parents=True, exist_ok=True)
    ok = 0
    stored_names = []
    for i, name in enumerate(ODD_NAMES):
        pdir = workdir / f"{i:02d}" / name
        pdir.parent.mkdir(parents=True)
        p = Project.create(pdir, title=name)
        fname = (name if "\\" not in name else name.replace("\\", "_"))[:200] + ".png"
        f = workdir / f"{i:02d}" / fname
        f.write_bytes(png_bytes())
        g = workdir / f"{i:02d}" / ("CON.pdf" if i % 2 else "a:b?.pdf")
        g.write_bytes(pdf_bytes(1))
        rep = import_files(Project.open(pdir), [f, g], dpi=36)
        assert rep.exit_code == 0, (name, rep.to_dict())
        ops.add_region(Project.open(pdir), "p-0001", (0, 0, 5, 5), label=name)
        r = cli("info", pdir, "--json")
        assert r.returncode == 0, r.stderr
        res = ops.validate(Project.open(pdir))
        assert res["ok"], (name, res)
        stored_names += [s.stored for s in Project.open(pdir).data.sources]
        ok += 1
    # A very deep / long path.
    deep = workdir / "/".join(["deep" * 10] * 20)
    try:
        Project.create(deep)
        deep_result = "created"
    except Exception as e:  # noqa: BLE001
        from lodovico.errors import LodovicoError
        assert isinstance(e, LodovicoError), repr(e)
        deep_result = f"refused plainly: {e.message}"
    shutil.rmtree(workdir, ignore_errors=True)
    return {"odd_project_names": len(ODD_NAMES), "passed": ok, "deep_path": deep_result,
            "example_stored_names": stored_names[:6]}


# ------------------------------------------------------ 8. time and memory limits

def limits(workdir: Path) -> dict:
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import pdf_bytes
    from PIL import Image
    workdir.mkdir(parents=True, exist_ok=True)
    out = {}
    proj = workdir / "lim"
    cli("new", proj)
    pdf = workdir / "d.pdf"
    pdf.write_bytes(pdf_bytes(4))
    t = time.monotonic()
    r = cli("import", proj, pdf, "--dpi", "36", env={"LODOVICO_FAULT_INJECT": "hang_page:1", "LODOVICO_PAGE_TIMEOUT": "3"})
    out["hung_page_detected_s"] = round(time.monotonic() - t, 1)
    out["hung_page_exit"] = r.returncode
    assert r.returncode == 6 and "time limit" in r.stdout
    big = workdir / "mem.png"
    Image.new("RGB", (9000, 9000), (1, 2, 3)).save(big, compress_level=1)  # needs ~243 MB to decode
    t = time.monotonic()
    r = cli("import", proj, big, env={"LODOVICO_WORKER_MEMORY": str(200 * 1024**2)})
    out["memory_cap_200MB_on_81MP_exit"] = r.returncode
    out["memory_cap_message"] = r.stdout.strip().splitlines()[0]
    out["memory_cap_s"] = round(time.monotonic() - t, 1)
    assert r.returncode in (3, 8)
    r = cli("import", proj, big)
    out["same_image_default_cap_exit"] = r.returncode
    assert r.returncode == 0
    t = time.monotonic()
    r = cli("import", proj, pdf, "--dpi", "36", env={"LODOVICO_FAULT_INJECT": "crash_page:2"})
    out["crash_on_page_3_exit"] = r.returncode
    out["crash_on_page_3_s"] = round(time.monotonic() - t, 1)
    assert r.returncode in (0, 6)
    assert cli("validate", proj).returncode == 0
    shutil.rmtree(workdir, ignore_errors=True)
    return out


# ------------------------------------------------------- 9. web service

def _free_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def web_service(workdir: Path, big_side=(16000, 12000), threads=12, seconds=20, ws_clients=5) -> dict:
    """A real `lodovico serve`: zoom pyramid of a huge page, then many clients hammering the API at once."""
    import threading

    import httpx
    from PIL import Image
    workdir.mkdir(parents=True, exist_ok=True)
    out: dict = {}
    token = "stress-token"
    port = _free_port()
    env = _env(LODOVICO_TOKEN=token, LODOVICO_CONFIG_DIR=workdir / "cfg")
    srv = subprocess.Popen([PY, "-m", "lodovico", "serve", "--port", str(port)], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    base = f"http://127.0.0.1:{port}"
    H = {"X-Lodovico-Token": token}
    try:
        for _ in range(200):
            try:
                if httpx.get(base + "/health", headers=H, timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.05)
        c = httpx.Client(base_url=base, headers=H, timeout=60)

        def wait(jid, limit=900):
            end = time.monotonic() + limit
            while time.monotonic() < end:
                j = c.get(f"/api/jobs/{jid}").json()
                if j["status"] in ("done", "failed", "cancelled"):
                    return j
                time.sleep(0.1)
            raise AssertionError("job hung")

        h = c.post("/api/session/create", json={"path": str(workdir / "p"), "title": "S"}).json()["handle"]
        w, hh = big_side
        big = workdir / "big.png"
        Image.radial_gradient("L").resize((w, hh)).save(big, compress_level=1)
        out["page"] = f"{w}x{hh} ({w * hh / 1e6:.0f} MP)"
        t = time.monotonic()
        jid = c.post(f"/api/p/{h}/import/paths", json={"files": [str(big)]}).json()["id"]
        assert wait(jid)["status"] == "done"
        out["import_s"] = round(time.monotonic() - t, 1)
        pid = c.get(f"/api/p/{h}").json()["pages"][0]["id"]
        t = time.monotonic()
        latency = []
        r = c.get(f"/api/p/{h}/pages/{pid}/tiles").json()
        if r["status"] == "building":
            # while the pyramid is being built, the service keeps answering quickly
            while c.get(f"/api/jobs/{r['job']['id']}").json()["status"] in ("queued", "running"):
                t0 = time.monotonic()
                assert c.get("/health").status_code == 200
                latency.append(time.monotonic() - t0)
                time.sleep(0.1)
            r = c.get(f"/api/p/{h}/pages/{pid}/tiles").json()
        assert r["status"] == "ready", r
        out["pyramid_s"] = round(time.monotonic() - t, 1)
        out["health_latency_during_pyramid_ms_max"] = round(max(latency or [0]) * 1000)
        tile_dir = workdir / "p" / "tiles" / r["key"]
        files = list(tile_dir.rglob("*.jpg"))
        out["tiles"] = len(files)
        out["tiles_mb"] = round(sum(f.stat().st_size for f in files) / 1e6, 1)
        out["largest_tile_kb"] = round(max(f.stat().st_size for f in files) / 1024)
        out["peak_helper_rss_mb"] = round(_peak_child_rss_mb())
        # timing for a viewer opening the page: fetch the 20 tiles of a middle level
        lvl = r["maxLevel"] - 3
        t = time.monotonic()
        for x in range(5):
            for y in range(4):
                c.get(f"/api/p/{h}/tiles/{r['key']}/{lvl}/{x}_{y}.jpg")
        out["20_tiles_ms"] = round((time.monotonic() - t) * 1000)

        # many clients at once: add / move / delete regions, plus readers and live-update listeners
        stop = time.monotonic() + seconds
        stats = Counter()
        lock = threading.Lock()

        def editor(n):
            cl = httpx.Client(base_url=base, headers=H, timeout=60)
            rng = random.Random(n)
            mine = []
            while time.monotonic() < stop:
                op = rng.random()
                try:
                    if op < 0.5 or not mine:
                        x, y = rng.randrange(0, w - 500), rng.randrange(0, hh - 500)
                        resp = cl.post(f"/api/p/{h}/regions", json={"page": pid, "box": [x, y, 300, 200],
                                                                  "label": f"t{n}"})
                        if resp.status_code == 200:
                            mine.append(resp.json()["id"])
                    elif op < 0.8:
                        resp = cl.patch(f"/api/p/{h}/regions/{rng.choice(mine)}", json={"rotate": rng.choice([0, 90, 180])})
                    elif op < 0.9:
                        resp = cl.delete(f"/api/p/{h}/regions/{mine.pop()}")
                    else:
                        resp = cl.post(f"/api/p/{h}/regions", content=b'{"page": broken', headers={"Content-Type": "application/json"})
                    with lock:
                        stats[resp.status_code] += 1
                except httpx.HTTPError as e:
                    with lock:
                        stats[type(e).__name__] += 1
            return mine

        def reader():
            cl = httpx.Client(base_url=base, headers=H, timeout=60)
            while time.monotonic() < stop:
                resp = cl.get(f"/api/p/{h}")
                with lock:
                    stats[f"read {resp.status_code}"] += 1

        events = Counter()

        def listener():
            from websockets.sync.client import connect
            try:
                with connect(f"ws://127.0.0.1:{port}/api/ws?token={token}", open_timeout=10) as ws:
                    while time.monotonic() < stop + 1:
                        try:
                            msg = json.loads(ws.recv(timeout=2))
                            with lock:
                                events[msg.get("type")] += 1
                        except TimeoutError:
                            pass
            except Exception as e:  # noqa: BLE001
                with lock:
                    events["error " + type(e).__name__] += 1

        with ThreadPoolExecutor(threads + 2 + ws_clients) as ex:
            ls = [ex.submit(listener) for _ in range(ws_clients)]
            eds = [ex.submit(editor, i) for i in range(threads)]
            rds = [ex.submit(reader) for _ in range(2)]
            kept = sum((f.result() for f in eds), [])
            [f.result() for f in rds + ls]
        out["requests"] = dict(stats)
        out["live_events"] = dict(events)
        assert not any(isinstance(k, int) and k >= 500 for k in stats), stats
        assert not any(isinstance(k, str) and k.startswith("read 5") for k in stats), stats
        assert not any(k.startswith("error") for k in events), events
        st = c.get(f"/api/p/{h}").json()
        ids = sorted(r["id"] for r in st["regions"])
        assert ids == sorted(kept), "lost or phantom regions"
        out["regions_kept"] = len(ids)
        v = wait(c.post(f"/api/p/{h}/validate", json={}).json()["id"])
        assert v["status"] == "done" and v["result"]["ok"], v
        assert srv.poll() is None, "service died"
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
        log = srv.stdout.read() if srv.stdout else ""
        assert "Traceback" not in log, log[-2000:]
    shutil.rmtree(workdir, ignore_errors=True)
    return out


# ------------------------------------------------------- 10. layout detection

def layout_detection(workdir: Path, big_side=(9000, 12000), procs=3, kills=5) -> dict:
    """`lodovico detect` on real, huge, odd and damaged pages; several detectors at once; killed mid-run."""
    import json as _json
    import signal

    import numpy as np
    from PIL import Image
    workdir.mkdir(parents=True, exist_ok=True)
    fx = ROOT / "tests" / "fixtures"
    out: dict = {}
    g = Image.open(fx / "onb" / "gabrieli_ss1597_c32.jpg").convert("L")
    files = [fx / "onb" / "gabrieli_ss1597_c32.jpg", *sorted((fx / "bsb").glob("*.jpg"))]
    big = workdir / "huge.png"
    g.resize(big_side, Image.BILINEAR).save(big, compress_level=1)
    rng = np.random.default_rng(5)
    Image.fromarray(rng.integers(0, 256, (2400, 1800), dtype=np.uint8)).save(workdir / "noise.png")
    Image.new("L", (2000, 2600), 255).save(workdir / "blank.png")
    Image.new("L", (60, 60), 0).save(workdir / "tiny.png")
    g.rotate(90, expand=True).save(workdir / "turned.png")
    g.rotate(9, expand=True, fillcolor=255).save(workdir / "tilted.png")
    Image.fromarray(255 - np.asarray(g)).save(workdir / "negative.png")
    extra = [big, *(workdir / n for n in ("noise.png", "blank.png", "tiny.png", "turned.png", "tilted.png",
                                            "negative.png"))]
    proj = workdir / "p"
    cli("new", proj)
    r = cli("import", proj, *files, *extra, timeout=1200)
    assert r.returncode == 0, r.stderr[-1500:]
    t = time.monotonic()
    r = cli("detect", proj, "--json", timeout=1800)
    out["detect_all_s"] = round(time.monotonic() - t, 1)
    assert r.returncode == 0, (r.returncode, r.stderr[-1500:])
    rows = _json.loads(r.stdout)
    out["pages"] = len(rows)
    out["per_page"] = {row.get("label", row["page"])[-40:]: {k: row.get(k) for k in ("staves", "suggested", "seconds")}
                       for row in rows}
    out["max_page_s"] = max(row["seconds"] for row in rows)
    by = {row["label"]: row for row in rows}
    assert by["onb/gabrieli_ss1597_c32.jpg"]["staves"] == 9
    assert by["huge.png"]["staves"] == 9, by["huge.png"]
    assert by["tilted.png"]["staves"] == 9 and by["negative.png"]["staves"] == 9
    for n in ("noise.png", "blank.png", "tiny.png", "turned.png"):
        assert by[n]["staves"] == 0 and by[n]["warnings"], n
    assert out["max_page_s"] < 30
    out["peak_child_rss_mb"] = round(_peak_child_rss_mb())
    # several detectors on the same project at once: saves are serialised, nothing lost
    t = time.monotonic()
    ps = [subprocess.Popen([PY, "-m", "lodovico", "detect", str(proj), "--pages", f"{i + 1}-{i + 4}"], env=_env(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(procs)]
    codes = []
    for p in ps:
        so, se = p.communicate(timeout=1200)
        assert "Traceback" not in so + se, se[-1500:]
        codes.append(p.returncode)
    out["parallel_detect_s"] = round(time.monotonic() - t, 1)
    assert all(c in (0, 5) for c in codes), codes     # 5 = busy (waited too long for the lock) is acceptable
    # killed mid-run, repeatedly: the project always opens and validates
    for k in range(kills):
        p = subprocess.Popen([PY, "-m", "lodovico", "detect", str(proj)], env=_env(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.4 + 0.5 * k)
        p.send_signal(signal.SIGKILL)
        p.wait()
    r = cli("validate", proj, "--repair")
    assert r.returncode == 0, r.stdout + r.stderr
    r = cli("regions", "list", proj, "--json")
    regs = _json.loads(r.stdout)
    out["regions_after"] = len(regs)
    assert regs
    # a damaged page image: plain message, no crash
    pages = _json.loads(cli("pages", proj, "--json").stdout)
    page_img = proj / next(pg["image"] for pg in pages if "gabrieli" in pg["label"])
    data = page_img.read_bytes()
    page_img.write_bytes(data[: len(data) // 3])
    r = cli("detect", proj, "--pages", "1")
    assert r.returncode != 0 and "could not be analysed" in r.stderr, r.stderr
    out["damaged_message"] = r.stderr.strip().splitlines()[0][:160]
    page_img.write_bytes(data)
    return out

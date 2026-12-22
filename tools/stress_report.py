"""Run the full-size stress scenarios and write a report.

    python tools/stress_report.py            # full size (several minutes)
    python tools/stress_report.py --quick    # smaller sizes

Writes stress-reports/<date>.json and prints a summary.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import stress_lib as S  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    q = a.quick
    plan = [
        ("mutation_fuzz", lambda d: S.mutation_fuzz(d, per_seed=40 if q else 300)),
        ("large_inputs", lambda d: S.large_inputs(d, big_side=(8000, 6000) if q else (16000, 12000))),
        ("many_pages", lambda d: S.many_pages(d, pdf_pages=200 if q else 1000, tiff_frames=100 if q else 300)),
        ("concurrency", lambda d: S.concurrency(d, procs=6 if q else 8, per_proc=10 if q else 25,
                                                import_procs=2 if q else 4)),
        ("kill_mid_save", lambda d: S.kill_mid_save(d, kills=15 if q else 100)),
        ("storage_failures", S.storage_failures),
        ("odd_paths", S.odd_paths),
        ("limits", S.limits),
        ("web_service", lambda d: S.web_service(d, big_side=(8000, 6000) if q else (16000, 12000),
                                                threads=8 if q else 16, seconds=8 if q else 30)),
        ("layout_detection", lambda d: S.layout_detection(d, big_side=(4500, 6000) if q else (9000, 12000),
                                                          kills=3 if q else 8)),
    ]
    report = {"started": datetime.now().astimezone().isoformat(timespec="seconds"),
              "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
              "scenarios": {}}
    failures = 0
    for name, fn in plan:
        t = time.monotonic()
        with tempfile.TemporaryDirectory(prefix=f"lodovico-{name}-") as td:
            try:
                res = fn(Path(td) / "w")
                status = "PASS"
            except BaseException as e:  # noqa: BLE001
                res = {"error": repr(e)[:2000], "trace": traceback.format_exc()[-4000:]}
                status = "FAIL"
                failures += 1
        res["status"] = status
        res["scenario_s"] = round(time.monotonic() - t, 1)
        report["scenarios"][name] = res
        print(f"{status}  {name}  ({res['scenario_s']} s)", flush=True)
        print("      " + json.dumps({k: v for k, v in res.items() if k not in ("trace",)}, ensure_ascii=False)[:1500],
              flush=True)
    report["finished"] = datetime.now().astimezone().isoformat(timespec="seconds")
    out_dir = ROOT / "stress-reports"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"stress-{datetime.now():%Y%m%d-%H%M}{'-quick' if q else ''}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"Report: {out}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

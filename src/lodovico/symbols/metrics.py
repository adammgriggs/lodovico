"""Recognition quality over time, kept per profile and per project.

The tracker counts what the person did with the reader's suggestions:

* accepted — a suggestion confirmed as it stood;
* corrected — Lodovico misread the printed sign (a reading correction);
* rejected — a suggestion thrown away;
* missed — a symbol the person drew because the reader never proposed it;
* emendation — the source itself is wrong. These are counted on their own
  so an editorial change does not look like a recognition mistake.

From the reading corrections it also builds per-class accuracy and the
pairs the reader most often confuses (for example a breve read as a sharp).
A timestamped snapshot is stored after a staff is marked checked and after
an adaptation run, so a later progress panel can draw the history. Week 3
only stores the numbers; it does not draw a chart.

Editorial emendations never train the reader, and they never lower the
accuracy figure.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .. import errors as E
from ..fsio import atomic_write_bytes
from ..model import found_by_reader, now_iso
from .profiles import BASE_ID, get_profile, profile_dir, resolve_profile_id

METRICS_NAME = "metrics.json"
MAX_SNAPSHOTS = 200


def _empty_counts() -> dict:
    return {
        "accepted": 0,
        "corrected": 0,
        "rejected": 0,
        "missed": 0,
        "emendations": 0,
        "suggested_open": 0,
    }


def _rates(counts: dict) -> dict:
    judged = counts["accepted"] + counts["corrected"] + counts["rejected"] + counts["missed"]
    if judged <= 0:
        return {"accepted": 0.0, "corrected": 0.0, "rejected": 0.0, "missed": 0.0, "accuracy": 0.0}
    accuracy = counts["accepted"] / judged
    return {
        "accepted": round(counts["accepted"] / judged, 4),
        "corrected": round(counts["corrected"] / judged, 4),
        "rejected": round(counts["rejected"] / judged, 4),
        "missed": round(counts["missed"] / judged, 4),
        "accuracy": round(accuracy, 4),
    }


def _is_owner_drawn(region) -> bool:
    origin = region.origin or ""
    return origin == "user" or origin.startswith("user-") or origin == ""


def tally_project(project) -> dict:
    """Count the current project. Does not write a snapshot."""
    d = project.data
    counts = _empty_counts()
    class_ok: Counter = Counter()
    class_seen: Counter = Counter()
    confused: Counter = Counter()

    for r in d.regions:
        if r.kind != "symbol":
            continue
        if r.intent == "emendation":
            counts["emendations"] += 1
            continue
        if r.status == "suggested":
            counts["suggested_open"] += 1
            continue
        if r.intent == "reading" or (r.was and r.cls and r.was != r.cls):
            counts["corrected"] += 1
            truth = r.cls or ""
            guess = r.was or ""
            if truth:
                class_seen[truth] += 1
            if guess and truth and guess != truth:
                confused[(guess, truth)] += 1
            continue
        if found_by_reader(r.origin) and r.status == "confirmed":
            counts["accepted"] += 1
            if r.cls:
                class_ok[r.cls] += 1
                class_seen[r.cls] += 1
            continue
        if _is_owner_drawn(r) and r.status == "confirmed":
            counts["missed"] += 1
            if r.cls:
                class_seen[r.cls] += 1

    for j in d.rejections:
        if j.kind == "symbol":
            counts["rejected"] += 1

    per_class = []
    for cls, seen in sorted(class_seen.items()):
        right = int(class_ok.get(cls, 0))
        per_class.append({
            "cls": cls,
            "seen": int(seen),
            "right": right,
            "accuracy": round(right / seen, 4) if seen else 0.0,
        })
    pairs = [{"from": a, "to": b, "count": int(n)}
             for (a, b), n in confused.most_common(20)]
    return {
        "counts": counts,
        "rates": _rates(counts),
        "per_class": per_class,
        "confused": pairs,
        "checked_staves": sum(1 for c in d.staff_checks if c.checked),
    }


def _read_store(path: Path) -> dict:
    if not path.is_file():
        return {"snapshots": []}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {"snapshots": []}
    if not isinstance(obj, dict):
        return {"snapshots": []}
    snaps = obj.get("snapshots")
    if not isinstance(snaps, list):
        snaps = []
    obj["snapshots"] = snaps
    return obj


def _write_store(path: Path, store: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, json.dumps(store, indent=1, ensure_ascii=False).encode(),
                       "save the recognition metrics")


def project_metrics_path(project) -> Path:
    return Path(project.path) / METRICS_NAME


def profile_metrics_path(profile_id: str) -> Path:
    return profile_dir(profile_id) / METRICS_NAME


def snapshot_record(project, *, reason: str, profile_id: str | None = None) -> dict:
    """One timestamped picture of the current counts."""
    tallied = tally_project(project)
    pid = profile_id or resolve_profile_id(project)
    return {
        "at": now_iso(),
        "reason": reason,
        "profile_id": pid,
        "project_id": project.data.project_id,
        "counts": tallied["counts"],
        "rates": tallied["rates"],
        "per_class": tallied["per_class"],
        "confused": tallied["confused"],
        "checked_staves": tallied["checked_staves"],
    }


def record_snapshot(project, *, reason: str, source_id: str | None = None) -> dict:
    """Write the current counts into the project file and the active profile file."""
    pid = resolve_profile_id(project, source_id)
    snap = snapshot_record(project, reason=reason, profile_id=pid)
    # Project history
    pstore = _read_store(project_metrics_path(project))
    pstore["profile_id"] = pid
    pstore["project_id"] = project.data.project_id
    pstore["current"] = {k: snap[k] for k in ("counts", "rates", "per_class", "confused", "checked_staves")}
    pstore["updated_at"] = snap["at"]
    pstore["snapshots"] = (list(pstore.get("snapshots") or []) + [snap])[-MAX_SNAPSHOTS:]
    _write_store(project_metrics_path(project), pstore)
    # Profile history (base-mensural is allowed to record measurements; it is not trained)
    try:
        mstore = _read_store(profile_metrics_path(pid))
        mstore["profile_id"] = pid
        mstore["current"] = pstore["current"]
        mstore["updated_at"] = snap["at"]
        mstore["snapshots"] = (list(mstore.get("snapshots") or []) + [snap])[-MAX_SNAPSHOTS:]
        _write_store(profile_metrics_path(pid), mstore)
    except E.LodovicoError:
        pass
    return snap


def project_metrics(project) -> dict:
    """Current project metrics, plus any snapshots already stored."""
    tallied = tally_project(project)
    store = _read_store(project_metrics_path(project))
    pid = resolve_profile_id(project)
    return {
        "project_id": project.data.project_id,
        "profile_id": pid,
        "counts": tallied["counts"],
        "rates": tallied["rates"],
        "per_class": tallied["per_class"],
        "confused": tallied["confused"],
        "checked_staves": tallied["checked_staves"],
        "snapshots": store.get("snapshots") or [],
        "updated_at": store.get("updated_at") or "",
    }


def profile_metrics(profile_id: str) -> dict:
    """Stored snapshots for one profile, plus the profile's own accuracy card."""
    rec = get_profile(profile_id)
    store = _read_store(profile_metrics_path(profile_id))
    return {
        "profile_id": rec["id"],
        "name": rec["name"],
        "read_only": bool(rec.get("read_only")),
        "benchmark": rec.get("benchmark") or {},
        "training_log": rec.get("training_log") or [],
        "current": store.get("current") or {},
        "snapshots": store.get("snapshots") or [],
        "updated_at": store.get("updated_at") or "",
    }


def overview() -> dict:
    """A short metrics card for every profile, for GET /api/metrics with no project."""
    from .profiles import list_profiles
    rows = []
    for rec in list_profiles():
        store = _read_store(profile_metrics_path(rec["id"]))
        rows.append({
            "profile_id": rec["id"],
            "name": rec["name"],
            "read_only": bool(rec.get("read_only")),
            "snapshots": len(store.get("snapshots") or []),
            "current": store.get("current") or {},
            "benchmark": rec.get("benchmark") or {},
        })
    return {"profiles": rows, "default_profile": BASE_ID}

"""Continuous learning for the whole-staff reader, stored on the active profile.

The packaged model and the read-only ``base-mensural`` profile are never modified.
Adaptation is off unless the project asks for it. When it is on, a correction
of a misreading (not an editorial change to a wrong source) starts a short
fine-tune on that staff plus a few earlier examples and a handful of the
original synthetic staves, so the copy does not forget everything else.
Staves the person has checked or corrected are not read again afterwards.

Each adaptation step uses the same two-part loss as the original training:
one part teaches the sequence of shapes, and the other teaches their staff
positions at the places found by matching those shapes to the picture. The
saved result contains both output layers.

If the project is still pointed at ``base-mensural``, adaptation refuses unless the
caller asked to branch a new profile first. Weights are read from and written
to the selected mutable profile folder.

A damaged adapted file is ignored and the original model is used, with a plain
message. Reset puts a mutable profile back to the base-mensural weights.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

import numpy as np

from .. import errors as E
from .ctc import BASE_NAME, MODEL_DIR, prepare_strip
from .strips import staff_geometry

ADAPTED_ONNX = "staff-ctc-adapted.onnx"
ADAPTED_PT = "staff-ctc-adapted.pt"
ADAPTED_JSON = "staff-ctc-adapted.json"
REPLAY_NPZ = "staff-ctc-replay.npz"
REPLAY_JSON = "staff-ctc-replay.json"
_LOCK = threading.Lock()
MAX_EXAMPLES = 8
# Checked staves and reading corrections from earlier pieces stay in the replay
# after those pages leave the working set, but a long source must not crowd out
# the piece in hand.
EARLIER_EXAMPLES = 24
MAX_STEPS = 30


def _source_id(project, source_id: str | None) -> str:
    holdings = project.data.holdings
    if source_id:
        if not any(h.id == source_id for h in holdings):
            raise E.UsageError(f"There is no source '{str(source_id)[:40]}' in this project.")
        return source_id
    if not holdings:
        raise E.UsageError("This project has no source yet.")
    return holdings[0].id


def models_dir(project, source_id: str | None = None) -> Path:
    """Folder that holds the active profile's weights.

    Older projects kept an adapted copy under ``models/<source id>/``. New
    adaptations write to the named profile instead, so two projects can share
    one Italian-print reader without sharing a manuscript reader.
    """
    from .profiles import profile_dir, resolve_profile_id
    if project.data.holdings:
        sid = _source_id(project, source_id)
        if "/" in sid or "\\" in sid or sid.startswith("."):
            raise E.UsageError("That source id is not valid.")
    pid = resolve_profile_id(project, source_id)
    d = profile_dir(pid)
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise E.storage_error_from_oserror(e, "keep the adapted reader") from None
    return d


def _legacy_reader_file(project, source_id: str) -> Path:
    """Week 2 stored an adapted copy inside the project. Still read if present."""
    return project.path / "models" / source_id / ADAPTED_ONNX


def _reader_file(project, source_id: str) -> Path:
    """The adapted reader file for this source's profile, or the older project copy."""
    from .profiles import resolve_profile_id, staff_weights
    pid = resolve_profile_id(project, source_id)
    found = staff_weights(pid)
    if found is not None:
        return found
    return models_dir(project, source_id) / ADAPTED_ONNX


def _check_adapted(path: Path) -> tuple[bool, str]:
    if not path.is_file():
        return False, ""
    card_path = path.with_suffix(".json")
    damaged = ("The adapted staff reader for this profile is damaged, so Lodovico is using "
               "the original. You can reset it.")
    try:
        card = json.loads(card_path.read_text(encoding="utf-8"))
        from .ctc import is_retired_model
        if is_retired_model(path):
            return False, ("This project has a saved copy of an earlier whole-staff reader, which Lodovico "
                           "no longer uses. It now uses the current whole-staff reader.")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if not isinstance(card, dict) or card.get("sha256") != digest:
            return False, damaged
        base = card.get("base")
        # Adapted copies name staff-ctc-2. Blank profiles name "blank".
        if base not in ("staff-ctc-2", "blank", None) and card.get("name") not in (
                "staff-ctc-adapted", "staff-ctc-blank", "staff-ctc-2"):
            return False, damaged
        if base == "staff-ctc-2" or card.get("name") == "staff-ctc-adapted" or base == "blank":
            return True, ""
        # A copied shipped file is not an "adapted" copy.
        if card.get("name") == "staff-ctc-2" or card.get("version") == "staff-ctc-2":
            return False, ""
        return True, ""
    except (OSError, ValueError, TypeError):
        return False, damaged


def reader_status(project, source_id: str | None = None) -> dict:
    """What this project is using, without loading the network.

    ``adapted`` is about one source (the first, unless another is named). Each
    source is also listed, so a print and a manuscript can be told apart.
    """
    from .profiles import BASE_ID, get_profile, resolve_profile_id
    d = project.data
    sid = _source_id(project, source_id) if d.holdings else ""
    ok, fallback = (False, "")
    if sid:
        path = _reader_file(project, sid)
        ok, fallback = _check_adapted(path)
        if not ok:
            legacy = _legacy_reader_file(project, sid)
            if legacy.is_file():
                ok, fallback = _check_adapted(legacy)
    per = []
    for h in d.holdings:
        path = _reader_file(project, h.id)
        good, note = _check_adapted(path)
        pid = resolve_profile_id(project, h.id)
        try:
            pname = get_profile(pid)["name"]
        except E.LodovicoError:
            pname = pid
        per.append({"id": h.id, "name": h.name, "kind": h.kind, "adapted": good, "fallback": note,
                    "profile_id": pid, "profile_name": pname})
    pid = resolve_profile_id(project, sid or None)
    try:
        profile = get_profile(pid)
    except E.LodovicoError:
        profile = {"id": pid, "name": pid, "read_only": pid == BASE_ID}
    return {"recogniser": d.recogniser, "learn": bool(d.learn_recogniser), "adapted": ok,
            "fallback": fallback, "source": sid, "sources": per,
            "profile_id": profile.get("id"), "profile_name": profile.get("name"),
            "profile_read_only": bool(profile.get("read_only"))}


def resolved_model(project, source_id: str | None = None) -> tuple[Path | None, str]:
    """The adapted file for this source's profile, or None for the packaged model.

    A bad copy is not returned. The read-only base-mensural profile always uses the
    packaged files.
    """
    from .profiles import BASE_ID, resolve_profile_id
    if not project.data.holdings:
        return None, ""
    sid = _source_id(project, source_id)
    pid = resolve_profile_id(project, sid)
    if pid == BASE_ID:
        return None, ""
    path = _reader_file(project, sid)
    ok, fallback = _check_adapted(path)
    if ok:
        return path, ""
    # A freshly branched profile still holds a copy of the parent weights.
    if path.is_file() and not fallback:
        card = path.with_suffix(".json")
        if card.is_file():
            return path, ""
    legacy = _legacy_reader_file(project, sid)
    ok_legacy, legacy_note = _check_adapted(legacy)
    if ok_legacy:
        return legacy, ""
    return None, fallback or legacy_note


def reset_adapted(project, source_id: str | None = None) -> dict:
    """Put the active mutable profile back to the base-mensural weights. base-mensural itself is not touched."""
    from .profiles import BASE_ID, get_profile, reset_profile, resolve_profile_id
    sid = _source_id(project, source_id) if project.data.holdings else None
    pid = resolve_profile_id(project, sid)
    rec = get_profile(pid)
    if rec.get("read_only") or pid == BASE_ID:
        # Also clear any leftover Week 2 copy in the project folder.
        removed = _clear_legacy(project, sid)
        if removed:
            return {"reset": True, "removed": removed, "source": sid or "",
                    "message": "The old project copy was removed. The base-mensural profile is unchanged."}
        return {"reset": True, "removed": [], "source": sid or "",
                "message": "This project is using the read-only base-mensural profile. There is nothing to reset."}
    reset_profile(pid)
    removed = [ADAPTED_ONNX, ADAPTED_PT, ADAPTED_JSON]
    _clear_legacy(project, sid)
    return {"reset": True, "removed": removed, "source": sid or "", "profile_id": pid,
            "message": "The profile was reset to the base-mensural readers. The shipped files are unchanged."}


def _clear_legacy(project, source_id: str | None) -> list[str]:
    removed = []
    ids = [source_id] if source_id else [h.id for h in project.data.holdings]
    for sid in ids:
        if not sid:
            continue
        base = project.path / "models" / sid
        for name in (ADAPTED_ONNX, ADAPTED_PT, ADAPTED_JSON):
            f = base / name
            try:
                if f.is_file():
                    f.unlink()
                    removed.append(name)
            except OSError as e:
                raise E.storage_error_from_oserror(e, "reset the adapted reader") from None
    return removed


def set_reader(project, *, recogniser: str | None = None, learn: bool | None = None) -> dict:
    # Saved scripts may still name an earlier whole-staff reader. Use the
    # current whole-staff reader for those requests.
    from .profiles import canonical_recogniser
    recogniser = canonical_recogniser(recogniser)
    if recogniser is not None and recogniser not in ("detector", "staff-ctc"):
        raise E.UsageError("The reader must be 'detector' (symbol boxes) or 'staff-ctc' (the whole staff).")
    if learn is not None and not isinstance(learn, bool):
        raise E.UsageError("Adapt must be on or off.")
    with project.transaction() as d:
        if recogniser is not None:
            d.recogniser = recogniser
        if learn is not None:
            d.learn_recogniser = learn
    return reader_status(project)


def set_staff_checked(project, page_id: str, staff_1based: int, checked: bool) -> dict:
    """Mark staff ``staff_1based`` (1 is the first staff on the page) as checked, or clear it."""
    from ..model import StaffCheck
    from ..ops import edit_time
    if isinstance(staff_1based, bool) or not isinstance(staff_1based, int) or not 1 <= staff_1based <= 400:
        raise E.UsageError("The staff number must be a whole number from 1 up (1 is the first staff on the page).")
    if not isinstance(checked, bool):
        raise E.UsageError("Checked must be yes or no.")
    index = staff_1based - 1
    with project.transaction() as d:
        if d.page(page_id) is None:
            raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
        if checked and page_id not in d.working:
            raise E.UsageError(
                "This page is not in the working set, so it was not used to teach the reader.",
                "Add the page to the working set first. A staff you already marked stays marked.")
        d.staff_checks = [c for c in d.staff_checks if not (c.page_id == page_id and c.staff == index)]
        if checked:
            d.staff_checks.append(StaffCheck(page_id=page_id, staff=index, checked=edit_time()))
    if checked:
        try:
            from .metrics import record_snapshot
            from ..collation import holding_of_page
            record_snapshot(project, reason="page-check", source_id=holding_of_page(project.data, page_id))
        except E.LodovicoError:
            pass
    return {"page": page_id, "staff": staff_1based, "checked": checked}


def _zones(staves) -> list[dict]:
    out = []
    for i, st in enumerate(staves or []):
        try:
            x0, x1, space, _mx, my = staff_geometry(st)
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if not (space > 1 and np.isfinite(space)):
            continue
        out.append({"index": i, "x0": float(x0), "x1": float(x1), "space": float(space),
                     "ym": float(np.median(my))})
    return out


def _staff_of_box(box, zones) -> int | None:
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    cx, cy = x + w / 2, y + h / 2
    best, bd = None, None
    for z in zones:
        s = z["space"]
        if not z["x0"] - 3 * s <= cx <= z["x1"] + 3 * s:
            continue
        d = abs(cy - z["ym"])
        if d <= 8 * s and (bd is None or d < bd):
            best, bd = z["index"], d
    return best


def _protected(region) -> bool:
    if region.intent in ("reading", "emendation"):
        return True
    if region.edited:
        return True
    origin = region.origin or ""
    return origin == "user" or origin.startswith("user-")


def _is_example(regions, checked: bool) -> bool:
    """A checked staff is a positive example. So is a staff with a reading correction.

    An emendation alone is not: the source being wrong is not a misreading.
    A staff nobody has checked or corrected is not an example either.
    """
    if checked:
        return True
    for r in regions:
        if r.intent == "reading":
            return True
        if r.intent != "emendation" and r.edited and (r.was or (r.origin or "").startswith("user") or r.origin == "user"):
            return True
    return False


def _label(region, zone, gray) -> str | None:
    """The agnostic token to learn. An emendation keeps the sign the page shows (``was``)."""
    from ..pitch.staffpos import head_y, staff_position
    from .agnostic import token_for
    from .strips import _line
    cls = region.cls
    pos = region.pos
    if region.intent == "emendation":
        if region.was:
            cls = region.was
        pos = None  # the position the person set is the editorial one, not the ink
    if pos is None and gray is not None:
        try:
            x, y, w, h = region.x, region.y, region.w, region.h
            # zone is a layout staff, not our small dict: the caller passes the layout staff
            staff = zone
            cx = x + w / 2.0
            lys = [float(np.interp(cx, *_line(staff, i))) for i in range(5)]
            _x0, _x1, space, _mx, _my = staff_geometry(staff)
            yy, _how = head_y(gray, cls, (x, y, w, h), space, lys)
            pos, _dist = staff_position(yy, lys)
        except (KeyError, IndexError, TypeError, ValueError, E.LodovicoError):
            pos = None
    return token_for(cls, pos if pos is not None else None)


def protected_indexes(project, page_id: str, staves: list) -> set[int]:
    """Staves that must not be rewritten: checked, or already corrected."""
    zones = _zones(staves)
    checked = {c.staff for c in project.data.staff_checks if c.page_id == page_id and c.checked}
    by: dict[int, list] = {z["index"]: [] for z in zones}
    for r in project.data.regions:
        if r.page_id != page_id or r.kind != "symbol":
            continue
        si = _staff_of_box((r.x, r.y, r.w, r.h), zones)
        if si is not None:
            by.setdefault(si, []).append(r)
    out = set()
    for si, regs in by.items():
        if si in checked or any(_protected(r) for r in regs):
            out.add(si)
    return out


def _replay_pages(project) -> set[str]:
    """Pages that may teach the reader.

    The working set, plus earlier pages that already have a checked staff or a
    reading correction. An emendation alone does not qualify. Pages that are
    only images are not opened.
    """
    ids = set(project.data.working)
    for c in project.data.staff_checks:
        if c.checked:
            ids.add(c.page_id)
    for r in project.data.regions:
        if r.kind != "symbol":
            continue
        if r.intent == "reading":
            ids.add(r.page_id)
        elif r.intent != "emendation" and r.edited and (
                r.was or (r.origin or "").startswith("user") or r.origin == "user"):
            ids.add(r.page_id)
    return ids


def collect_examples(project, *, source_id: str | None = None, limit: int = MAX_EXAMPLES) -> list[dict]:
    """Strips and agnostic tokens one source is allowed to learn from.

    Only that source's pages are opened. The piece in hand (its pages in the
    working set) comes first, up to ``limit`` staves. Checked staves and reading
    corrections from earlier pieces of the same source are added after that, up
    to ``EARLIER_EXAMPLES``. Another source's pages are never included, and an
    emendation is never an example.
    """
    from ..collation import pages_of_holding
    from ..detect import read_layout
    from ..fsio import sha256_file
    from PIL import Image
    if project.data.holdings:
        source_id = _source_id(project, source_id)
        owned = pages_of_holding(project.data, source_id)
    else:
        owned = {p.id for p in project.data.pages}
    replay = _replay_pages(project) & owned
    found = []
    for pg in project.data.pages:
        if pg.id not in replay:
            continue
        rec = read_layout(project, pg.id)
        staves = ((rec or {}).get("layout") or {}).get("staves") or []
        if not staves:
            continue
        zones = _zones(staves)
        checked = {c.staff for c in project.data.staff_checks if c.page_id == pg.id and c.checked}
        by: dict[int, list] = {}
        for r in project.data.regions:
            if r.page_id != pg.id or r.kind != "symbol" or not r.cls:
                continue
            si = _staff_of_box((r.x, r.y, r.w, r.h), zones)
            if si is None:
                continue
            by.setdefault(si, []).append(r)
        try:
            src = project.file(pg.image)
            if sha256_file(src) != pg.image_sha256:
                continue
            with Image.open(src) as im:
                if pg.width * pg.height > project.limits.max_pixels:
                    continue
                gray = np.asarray(im.convert("L"))
        except (OSError, ValueError, E.LodovicoError):
            continue
        from .strips import extract
        for si, regs in by.items():
            if not _is_example(regs, si in checked):
                continue
            try:
                strip = extract(gray, staves[si]).image
            except (ValueError, TypeError, IndexError):
                continue
            tokens = []
            order = sorted(regs, key=lambda r: r.x + r.w / 2)
            for r in order:
                if r.intent == "emendation" and not r.was and r.pos is not None:
                    continue  # an editorial position with no record of the printed sign
                tok = _label(r, staves[si], gray)
                if tok:
                    tokens.append(tok)
            if not tokens or strip.size == 0:
                continue
            if strip.shape[1] > 1536:
                strip = strip[:, :1536]
            edited = max((r.edited for r in regs if r.edited), default="")
            found.append({"page": pg.id, "edited": edited, "h": int(strip.shape[0]), "w": int(strip.shape[1]),
                          "pixels": strip.astype(np.uint8).tobytes(), "tokens": tokens[:80]})
    working = set(project.data.working) & owned
    current = [e for e in found if e["page"] in working]
    earlier = [e for e in found if e["page"] not in working]
    current.sort(key=lambda e: e["edited"], reverse=True)
    earlier.sort(key=lambda e: e["edited"], reverse=True)
    return current[:limit] + earlier[:EARLIER_EXAMPLES]


def _write_adapted(project, source_id: str, onnx_bytes: bytes, pt_bytes: bytes, steps: int, examples: int) -> None:
    from ..fsio import atomic_write_bytes
    from .profiles import BASE_ID, get_profile, resolve_profile_id
    pid = resolve_profile_id(project, source_id)
    rec = get_profile(pid)
    if rec.get("read_only") or pid == BASE_ID:
        raise E.UsageError("The base-mensural profile cannot be overwritten.",
                           "Branch a new profile from base-mensural, then adapt that copy.")
    d = models_dir(project, source_id)
    digest = hashlib.sha256(onnx_bytes).hexdigest()
    blank = rec.get("source_kind") == "blank"
    card = {"name": "staff-ctc-adapted", "version": "staff-ctc-adapted",
            "base": "blank" if blank else "staff-ctc-2",
            "profile_id": pid, "sha256": digest, "steps": int(steps), "examples": int(examples),
            "note": "A copy for this profile only. The packaged staff-ctc-2 model and the base-mensural profile "
                    "are unchanged. Trained from reading corrections and staves marked checked, never "
                    "from editorial emendations."}
    atomic_write_bytes(d / ADAPTED_PT, pt_bytes, "save the adapted reader")
    atomic_write_bytes(d / ADAPTED_ONNX, onnx_bytes, "save the adapted reader")
    atomic_write_bytes(d / ADAPTED_JSON, json.dumps(card, indent=1).encode(), "save the adapted reader")


def tune_worker(*, emit, examples: list, init_pt: bytes, steps: int, seed: int,
                replay_npz: bytes, replay_tokens: list) -> dict:
    """Fine-tune in the helper process. Returns new ONNX and PyTorch bytes. Does not touch disk."""
    import random
    torch = __import__("torch")
    from .agnostic import encode_tokens, parse_token
    from .crnn_torch import export_onnx, load_bytes, save_bytes, training_loss
    emit("step", 0)
    net = load_bytes(init_pt)
    net.train()
    opt = torch.optim.AdamW(net.parameters(), lr=2e-4, weight_decay=1e-4)
    rng = random.Random(int(seed) & 0xFFFFFFFF)
    user = []
    for ex in examples or []:
        try:
            img = np.frombuffer(ex["pixels"], dtype=np.uint8).reshape(int(ex["h"]), int(ex["w"]))
            ids = list(ex["tokens"])
            if img.size and ids and all(parse_token(t) is not None for t in ids):
                user.append((img.copy(), encode_tokens(ids)))
        except (ValueError, KeyError, TypeError):
            continue
    synth = []
    if replay_npz and replay_tokens:
        try:
            import io
            z = np.load(io.BytesIO(replay_npz))
            images = z["images"]
            for i, toks in enumerate(replay_tokens):
                if i >= len(images):
                    break
                ids = [t for t in str(toks).split() if t]
                if ids and all(parse_token(t) is not None for t in ids):
                    synth.append((images[i], encode_tokens(ids)))
        except (ValueError, KeyError, OSError):
            synth = []
    if not user and not synth:
        raise E.UsageError("There is nothing to adapt from yet.",
                           "Mark a staff as checked, or correct a misreading (not a source error).")
    steps = max(1, min(int(steps), MAX_STEPS))
    last = None
    for step in range(steps):
        emit("step", step + 1)
        batch = []
        for _ in range(4):
            pool = user if (user and (not synth or rng.random() < 0.7)) else synth or user
            batch.append(pool[rng.randrange(len(pool))])
        loss = training_loss(net, [prepare_strip(im) for im, _ids in batch],
                             [ids for _im, ids in batch])
        if loss is None:
            continue
        if not torch.isfinite(loss):
            raise E.UsageError("The adaptation did not settle, so the reader was left as it was.")
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        last = float(loss.detach())
    net.eval()
    try:
        onnx_bytes = export_onnx(net)
        pt_bytes = save_bytes(net)
    except E.LodovicoError:
        raise
    except Exception as e:  # noqa: BLE001
        raise E.UsageError("The adapted reader could not be written, so the original is unchanged.",
                           detail=repr(e)[:200]) from None
    # a probe: the new file must produce finite numbers before we keep it
    from .numpy_onnx import NumpySession, OnnxError
    try:
        sess = NumpySession(onnx_bytes)
        probe = np.zeros((1, 1, 64, 32), np.float32)
        outputs = sess.run(None, {"strip": probe})
        if len(outputs) != 2 or not all(np.isfinite(np.asarray(o)).all() for o in outputs):
            raise OnnxError("not finite")
    except (OnnxError, Exception) as e:  # noqa: BLE001
        raise E.UsageError("The adapted reader did not pass a check, so it was not kept.",
                           "The original reader is unchanged.", detail=str(e)[:200]) from None
    return {"onnx": onnx_bytes, "pt": pt_bytes, "steps": steps, "loss": last, "examples": len(user)}


def _initial_weights(project, source_id: str) -> bytes:
    """This profile's weights, or the packaged ones. Another profile is never used.

    A blank profile starts from its own untrained weights when they exist, so
    printed-music training does not leak in.
    """
    from .profiles import get_profile, resolve_profile_id, staff_train_weights
    pid = resolve_profile_id(project, source_id)
    rec = get_profile(pid)
    profile_pt = staff_train_weights(pid)
    if profile_pt is not None:
        try:
            return profile_pt.read_bytes()
        except OSError:
            pass
    from .ctc import is_retired_model
    adapted = project.path / "models" / source_id / ADAPTED_PT
    if adapted.is_file() and not is_retired_model(adapted):
        try:
            return adapted.read_bytes()
        except OSError:
            pass
    if rec.get("source_kind") == "blank":
        try:
            from .crnn_torch import build, save_bytes
            return save_bytes(build())
        except E.UsageError:
            raise
        except Exception as e:  # noqa: BLE001
            raise E.UsageError("The blank profile has no starting weights yet.",
                               'Install the training libraries with: pip install -e ".[train]"',
                               detail=repr(e)[:200]) from None
    base = MODEL_DIR / "staff-ctc-2.pt"
    if not base.is_file():
        raise E.UsageError("The staff reader's training weights are not installed.",
                           "Reinstall Lodovico. The symbol-box reader is unaffected.")
    try:
        return base.read_bytes()
    except OSError as e:
        raise E.UsageError("The staff reader's training weights could not be read.",
                           detail=repr(e)[:200]) from None


def _replay(project=None, source_id: str | None = None) -> tuple[bytes, list]:
    """Reminder strips so a short adaptation does not forget the alphabet.

    A profile may keep its own replay buffer. Otherwise the packaged one is used.
    A blank profile starts with no printed-music replay.
    """
    npz = MODEL_DIR / REPLAY_NPZ
    js = MODEL_DIR / REPLAY_JSON
    if project is not None:
        try:
            from .profiles import get_profile, resolve_profile_id
            pid = resolve_profile_id(project, source_id)
            rec = get_profile(pid)
            folder = models_dir(project, source_id)
            local_npz, local_js = folder / REPLAY_NPZ, folder / REPLAY_JSON
            if rec.get("source_kind") == "blank" and not local_npz.is_file():
                return b"", []
            if local_npz.is_file() and local_js.is_file():
                npz, js = local_npz, local_js
        except E.LodovicoError:
            pass
    if not npz.is_file() or not js.is_file():
        return b"", []
    try:
        tokens = json.loads(js.read_text(encoding="utf-8")).get("tokens") or []
        if not isinstance(tokens, list):
            return b"", []
        return npz.read_bytes(), [str(t) for t in tokens[:32]]
    except (OSError, ValueError, TypeError):
        return b"", []


def adapt(project, *, source_id: str | None = None, steps: int = 6, cancel=None, on_message=None,
          auto_branch: bool = False) -> dict:
    """Fine-tune the active mutable profile, then re-read its open staves.

    Runs the training in a helper process with a time limit. Safe to call when
    there is nothing to learn from: that is a plain message, not a new file.
    The read-only base-mensural profile is never written.
    """
    from ..worker import run_isolated
    if not _LOCK.acquire(timeout=0.01):
        # another adaptation is in this process; wait our turn, but stay cancellable
        while not _LOCK.acquire(timeout=0.5):
            if cancel is not None and cancel.is_set():
                from ..worker import Cancelled
                raise Cancelled("Cancelled.")
    try:
        return _adapt_locked(project, source_id=source_id, steps=steps, cancel=cancel,
                             on_message=on_message, run_isolated=run_isolated,
                             auto_branch=auto_branch)
    finally:
        _LOCK.release()


def _adapt_locked(project, *, source_id, steps, cancel, on_message, run_isolated,
                  auto_branch=False) -> dict:
    from .profiles import require_mutable, resolve_profile_id
    if project.data.holdings:
        source_id = _source_id(project, source_id)
    examples = collect_examples(project, source_id=source_id)
    if not examples:
        return {"tuned": False, "message":
                "Nothing to adapt from yet. Mark a staff as checked, or correct a misreading. "
                "A change you mark as 'the source is wrong' is not used."}
    # Only refuse base once there is something to learn, so an empty project
    # still gets the familiar "nothing to adapt" message.
    profile = require_mutable(project, source_id, auto_branch=auto_branch)
    pid = profile["id"]
    base_before = hashlib.sha256((MODEL_DIR / BASE_NAME).read_bytes()).hexdigest()
    replay_npz, replay_tokens = _replay(project, source_id)
    init = _initial_weights(project, source_id) if source_id else _initial_weights(project, project.data.holdings[0].id)
    # If the adapted weights are damaged or come from the previous network,
    # start again. A blank profile must start from untrained weights, so that
    # knowledge learned from printed music does not enter it.
    try:
        from .crnn_torch import load_bytes
        load_bytes(init)
    except E.UsageError:
        if profile.get("source_kind") == "blank":
            from .crnn_torch import build, save_bytes
            init = save_bytes(build())
        else:
            init = (MODEL_DIR / "staff-ctc-2.pt").read_bytes()
    budget = 180.0
    try:
        outcome = run_isolated(
            "lodovico.symbols.learn:tune_worker",
            {"examples": examples, "init_pt": init, "steps": int(steps), "seed": 1,
             "replay_npz": replay_npz, "replay_tokens": replay_tokens},
            total_timeout=budget, idle_timeout=90.0, memory_bytes=project.limits.worker_memory_bytes,
            on_message=on_message, cancel=cancel).result
    except E.LodovicoError:
        raise
    if not isinstance(outcome, dict) or not isinstance(outcome.get("onnx"), (bytes, bytearray)):
        raise E.WorkerCrashed("The adaptation returned something unexpected.")
    _write_adapted(project, source_id, bytes(outcome["onnx"]), bytes(outcome["pt"]),
                   int(outcome.get("steps") or steps), len(examples))
    base_after = hashlib.sha256((MODEL_DIR / BASE_NAME).read_bytes()).hexdigest()
    if base_after != base_before:
        raise E.LodovicoError("The original staff reader was changed, which should not happen.",
                             "Reinstall Lodovico.")
    from ..model import now_iso
    from .profiles import append_training_log, resolve_profile_id
    pid = resolve_profile_id(project, source_id)
    append_training_log(pid, {
        "at": now_iso(),
        "steps": int(outcome.get("steps") or steps),
        "examples": len(examples),
        "summary": f"Fine-tuned on {len(examples)} checked or corrected staff"
                   f"{'' if len(examples) == 1 else 's'}. Editorial emendations were not used.",
    })
    reread = _reread_open(project, source_id=source_id, cancel=cancel)
    try:
        from .metrics import record_snapshot
        record_snapshot(project, reason="adapt", source_id=source_id)
    except E.LodovicoError:
        pass
    loss = outcome.get("loss")
    return {"tuned": True, "examples": len(examples), "steps": int(outcome.get("steps") or steps),
            "loss": None if loss is None else round(float(loss), 4), "reread": reread,
            "profile_id": pid,
            "message": f"Adapted this profile's staff reader on {len(examples)} staff"
                       f"{'' if len(examples) == 1 else 's'}, then read the staves you have not checked."}


def _reread_open(project, *, source_id=None, cancel=None) -> list[dict]:
    """Run this source's staff reader again on its working-set staves that are still open."""
    from ..collation import pages_of_holding
    from ..detect import read_layout
    from .run import detect_symbols
    rows = []
    owned = pages_of_holding(project.data, source_id) if source_id else {p.id for p in project.data.pages}
    working = set(project.data.working) & owned
    for pg in list(project.data.pages):
        if pg.id not in working:
            continue
        if cancel is not None and cancel.is_set():
            break
        rec = read_layout(project, pg.id)
        staves = ((rec or {}).get("layout") or {}).get("staves") or []
        if not staves:
            continue
        try:
            # The whole-staff reader is what just learned. Checked and corrected
            # staves are skipped inside detect_symbols.
            rows.append(detect_symbols(project, pg.id, recogniser="staff-ctc", cancel=cancel))
        except E.LodovicoError as e:
            rows.append({"page": pg.id, "error": e.message})
    return rows


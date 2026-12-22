"""Export tagged regions and symbols as a training dataset.

Layout of an exported dataset folder:

    dataset.json        every image: checksum, size, where it came from, its licence, its split
    annotations-train.json, annotations-eval.json   COCO-style boxes (one file per split)
    classes.json        the categories, each with its MEI mapping
    SPLIT.json          the frozen split (groups -> train/eval); kept when re-exporting
    corrections.json    every correction by the person (added, changed, deleted symbols)
    LICENCES.md         licences and attributions, grouped (read this before using the data)
    CHECKSUMS.sha256    SHA-256 of every file (sha256sum -c CHECKSUMS.sha256)
    images/<sha256>.<ext>

Rules:
  * Only regions the person drew or accepted are exported (suggestions are not, unless asked).
  * The person's corrections carry their provenance in each annotation (origin, edited, was,
    pos, heeded) and are listed together in corrections.json; suggestions they rejected and
    found symbols they deleted are "not this" boxes (``lodovico_negatives`` in the annotation
    files), useful as hard negatives.
  * Every image carries its licence. Images whose licence does not allow commercial use are
    left out unless --allow-non-commercial is given; images with no recorded licence are left
    out unless --include-unknown is given. Each image says whether it is commercial-safe.
  * The evaluation split is held out by group (a whole IIIF manifest or source file goes to one
    side), chosen by a stable hash, and frozen in SPLIT.json: re-exporting keeps every group
    where it was, so evaluation pages never leak into training.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import uuid
from pathlib import Path

from . import __version__
from . import errors as E
from .fsio import atomic_write_bytes, sha256_file
from .model import found_by_reader
from .vocab import LICENCES, REGION_KINDS, SYMBOL_CLASSES

FORMAT = "lodovico-dataset"
FORMAT_VERSION = 1


def categories() -> list[dict]:
    """Stable category list: region kinds (except 'symbol'), then symbol classes."""
    out = []
    for k in REGION_KINDS:
        if k in ("symbol",):
            continue
        out.append({"id": len(out) + 1, "name": k, "supercategory": "region", "mei": _KIND_MEI.get(k, "")})
    for cid, v in SYMBOL_CLASSES.items():
        out.append({"id": len(out) + 1, "name": cid, "supercategory": "symbol", "mei": v.get("mei", ""),
                    "label": v.get("label", "")})
    return out


_KIND_MEI = {"music": "zone[@type='music']", "staff": "staff", "lyrics": "verse/syl", "text": "zone[@type='text']",
             "initial": "zone[@type='initial']", "ornament": "zone[@type='ornament']",
             "furniture": "zone[@type='furniture']", "custos": "custos", "voice": "zone[@type='voice']",
             "piece": "zone[@type='piece']", "ignore": "zone[@type='ignore']"}


def _group_of(project, page) -> str:
    if page.iiif and page.iiif.manifest:
        return "iiif:" + page.iiif.manifest
    src = project.data.source(page.source_id)
    return "file:" + (src.sha256 if src else page.image_sha256)


def _split_for(group: str, seed: str, eval_fraction: float) -> str:
    h = int(hashlib.sha256(f"{seed}|{group}".encode()).hexdigest()[:12], 16) / float(16 ** 12)
    return "eval" if h < eval_fraction else "train"


def export(projects, out: str | Path, *, allow_non_commercial: bool = False, include_unknown: bool = False,
           include_suggested: bool = False, eval_fraction: float = 0.2, seed: str = "lodovico-1",
           progress=None) -> dict:
    out = Path(out)
    if not 0.0 <= eval_fraction < 1.0:
        raise E.UsageError("The evaluation share must be between 0 and 1 (for example 0.2).")
    old_split: dict = {}
    if out.exists():
        try:
            meta = json.loads((out / "dataset.json").read_text("utf-8"))
            if meta.get("format") != FORMAT:
                raise ValueError
            sp = json.loads((out / "SPLIT.json").read_text("utf-8"))
            old_split = {str(k): v for k, v in sp.get("groups", {}).items() if v in ("train", "eval")}
            seed = sp.get("seed", seed)
        except (OSError, ValueError, AttributeError):
            raise E.UsageError(f"'{out}' already exists and is not a Lodovico dataset.",
                               "Choose a new folder (or an earlier Lodovico dataset to update).") from None
    cats = categories()
    cat_id = {c["name"]: c["id"] for c in cats}
    tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex[:8]}.tmp")
    images, anns = [], {"train": [], "eval": []}
    negatives: dict[str, list] = {"train": [], "eval": []}     # rejected suggestions: "not this" boxes
    corrections: list[dict] = []                               # every correction by the person
    skipped: dict[str, int] = {}
    groups = dict(old_split)
    seen_sha: dict[str, dict] = {}
    try:
        (tmp / "images").mkdir(parents=True)
        for proj in projects:
            d = proj.data
            regs_by_page: dict[str, list] = {}
            for r in d.regions:
                if r.status == "confirmed" or include_suggested:
                    regs_by_page.setdefault(r.page_id, []).append(r)
            working = set(d.working)
            for pg in d.pages:
                regs = regs_by_page.get(pg.id, [])
                if not regs:
                    continue
                if pg.id not in working:
                    skipped["not in the working set"] = skipped.get("not in the working set", 0) + 1
                    continue
                src = d.source(pg.source_id)
                rights = src.rights if src else None
                if rights is None or rights.licence == "unknown":
                    if not include_unknown:
                        skipped["no licence recorded"] = skipped.get("no licence recorded", 0) + 1
                        continue
                    commercial = None
                else:
                    commercial = rights.allows_commercial()
                    if not commercial and not allow_non_commercial:
                        skipped["non-commercial licence"] = skipped.get("non-commercial licence", 0) + 1
                        continue
                group = _group_of(proj, pg)
                if group not in groups:
                    groups[group] = _split_for(group, seed, eval_fraction)
                split = groups[group]
                f = proj.file(pg.image)
                sha = sha256_file(f)
                if sha != pg.image_sha256:
                    skipped["image changed on disk"] = skipped.get("image changed on disk", 0) + 1
                    continue
                if sha in seen_sha:   # the same image in two projects: export once
                    skipped["duplicate image"] = skipped.get("duplicate image", 0) + 1
                    continue
                ext = f.suffix.lower() if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff") else ".img"
                name = f"images/{sha}{ext}"
                shutil.copyfile(f, tmp / name)
                img_id = len(images) + 1
                rec = {"id": img_id, "file_name": name, "sha256": sha, "width": pg.width, "height": pg.height,
                       "split": split, "group": group, "project_id": d.project_id, "page_id": pg.id,
                       "page_label": pg.label, "source_name": src.original_name if src else "",
                       "source_sha256": src.sha256 if src else "",
                       "iiif_manifest": pg.iiif.manifest if pg.iiif else None,
                       "iiif_canvas": pg.iiif.canvas if pg.iiif else None,
                       "licence": rights.licence if rights else "unknown",
                       "licence_url": rights.licence_url if rights else "",
                       "attribution": rights.attribution if rights else "",
                       "source_url": rights.source_url if rights else "",
                       "commercial_use": commercial}
                seen_sha[sha] = rec
                images.append(rec)
                for r in regs:
                    name_c = r.cls if r.kind == "symbol" else r.kind
                    if name_c not in cat_id:
                        continue
                    anns[split].append({"id": sum(len(v) for v in anns.values()) + 1, "image_id": img_id,
                                        "category_id": cat_id[name_c], "bbox": [r.x, r.y, r.w, r.h],
                                        "area": r.w * r.h, "iscrowd": 0, "rotate": r.rotate,
                                        "label": r.label, "region_id": r.id, "status": r.status,
                                        **_provenance(r)})
                    if r.kind == "symbol" and r.edited:
                        corrections.append({"split": split, "image_id": img_id, "page_id": pg.id,
                                            "region_id": r.id, "bbox": [r.x, r.y, r.w, r.h], "cls": r.cls,
                                            **_provenance(r)})
                for j in d.rejections:
                    if j.page_id != pg.id or (j.kind != "symbol" and j.kind not in cat_id):
                        continue
                    negatives[split].append({"image_id": img_id, "bbox": [j.x, j.y, j.w, j.h], "kind": j.kind,
                                             "origin": j.origin, "rejected": j.rejected})
                    corrections.append({"split": split, "image_id": img_id, "page_id": pg.id, "region_id": None,
                                        "bbox": [j.x, j.y, j.w, j.h], "cls": None, "change": "deleted",
                                        "kind": j.kind, "origin": j.origin, "edited": j.rejected})
                if progress:
                    progress(len(images))
        if not images:
            raise E.UsageError("Nothing to export: no page has drawn or accepted regions"
                               + (" with a usable licence" if skipped else "") + ".",
                               "; ".join(f"{v} page(s) skipped: {k}" for k, v in skipped.items()) or None)
        now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        for split in ("train", "eval"):
            ids = {a["image_id"] for a in anns[split]} | {i["id"] for i in images if i["split"] == split}
            coco = {"info": {"description": "Lodovico training data", "version": FORMAT_VERSION,
                             "date_created": now, "tool": f"lodovico {__version__}"},
                    "licenses": [{"id": i + 1, "name": k, "url": v.get("url", "")}
                                 for i, (k, v) in enumerate(LICENCES.items())],
                    "images": [{k: i[k] for k in ("id", "file_name", "width", "height", "sha256", "licence")}
                               for i in images if i["id"] in ids],
                    "annotations": anns[split], "categories": cats,
                    # not COCO: boxes the person rejected or deleted (false detections)
                    "lodovico_negatives": negatives[split]}
            (tmp / f"annotations-{split}.json").write_text(json.dumps(coco, ensure_ascii=False), "utf-8")
        (tmp / "corrections.json").write_text(json.dumps({"format": "lodovico-corrections", "version": 1,
                                                          "corrections": corrections}, indent=1,
                                                         ensure_ascii=False), "utf-8")
        (tmp / "classes.json").write_text(json.dumps(cats, indent=1, ensure_ascii=False), "utf-8")
        (tmp / "SPLIT.json").write_text(json.dumps({"seed": seed, "eval_fraction": eval_fraction,
                                                    "groups": dict(sorted(groups.items()))}, indent=1,
                                                   ensure_ascii=False), "utf-8")
        meta = {"format": FORMAT, "format_version": FORMAT_VERSION, "created": now, "tool": f"lodovico {__version__}",
                "allow_non_commercial": allow_non_commercial, "include_unknown": include_unknown,
                "include_suggested": include_suggested,
                "commercial_safe": all(i["commercial_use"] is True for i in images),
                "counts": {"images": len(images), "train_images": sum(i["split"] == "train" for i in images),
                           "eval_images": sum(i["split"] == "eval" for i in images),
                           "train_boxes": len(anns["train"]), "eval_boxes": len(anns["eval"]),
                           "corrections": len(corrections),
                           "negatives": len(negatives["train"]) + len(negatives["eval"])},
                "skipped": skipped, "images": images}
        (tmp / "dataset.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), "utf-8")
        (tmp / "LICENCES.md").write_text(_licences_md(images), "utf-8")
        lines = []
        for f in sorted(tmp.rglob("*")):
            if f.is_file():
                lines.append(f"{sha256_file(f)}  {f.relative_to(tmp).as_posix()}")
        atomic_write_bytes(tmp / "CHECKSUMS.sha256", ("\n".join(lines) + "\n").encode(), "write the checksums")
        if out.exists():
            old = out.with_name(f".{out.name}.{uuid.uuid4().hex[:8]}.old")
            out.rename(old)
            tmp.rename(out)
            shutil.rmtree(old, ignore_errors=True)
        else:
            tmp.rename(out)
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise E.storage_error_from_oserror(e, "write the dataset") from None
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {"out": str(out), **meta["counts"], "skipped": skipped, "commercial_safe": meta["commercial_safe"]}


def _provenance(r) -> dict:
    """Where a box came from: found by a model (origin, confidence), added or corrected by the
    person (edited, and the class the model had given in 'was'). Boxes placed by a single
    click are only roughly the symbol's extent ('approx_box')."""
    out = {"origin": r.origin or ("user" if r.status == "confirmed" else "")}
    if r.kind != "symbol":
        return out
    if r.confidence is not None:
        out["confidence"] = r.confidence
    if r.edited:
        out["edited"] = r.edited
        out["corrected"] = found_by_reader(r.origin)
        if not out["corrected"]:
            out["change"] = "added"
        else:
            out["change"] = "changed"
    if r.was:
        out["was"] = r.was
    if r.pos is not None:
        out["pos"] = r.pos
    if r.heeded is not None:
        out["heeded"] = r.heeded
    if r.key_signature is not None:
        out["key_signature"] = r.key_signature
    if r.origin == "user-click":
        out["approx_box"] = True
    intent = getattr(r, "intent", "") or ""
    if intent:
        out["intent"] = intent
        # An emendation is the editor saying the source is wrong. It is not a
        # misreading, and it must not be used to train a reader.
        if intent == "emendation":
            out["change"] = "emendation"
            out["trains"] = False
        elif intent == "reading":
            out["trains"] = True
    return out


def _licences_md(images: list[dict]) -> str:
    by: dict[str, list[dict]] = {}
    for i in images:
        by.setdefault(i["licence"], []).append(i)
    out = ["# Licences of the images in this dataset", "",
           "Each image keeps the licence of its source. Check `commercial_use` in dataset.json "
           "before any commercial use: images marked false (or null: unknown) must not be used commercially.", ""]
    for lic, items in sorted(by.items()):
        info = LICENCES.get(lic, {})
        out.append(f"## {info.get('name', lic)} ({lic})")
        if info.get("url"):
            out.append(f"Licence: {info['url']}")
        out.append(f"Commercial use: {'allowed' if info.get('commercial') else 'NOT allowed' if info.get('commercial') is False else 'unknown'}")
        out.append("")
        attrs = sorted({(i["attribution"], i["source_url"] or i["iiif_manifest"] or "") for i in items})
        for a, u in attrs:
            n = sum(1 for i in items if (i["attribution"], i["source_url"] or i["iiif_manifest"] or "") == (a, u))
            out.append(f"- {n} image(s): {a or 'no attribution recorded'}" + (f" <{u}>" if u else ""))
        out.append("")
    out += ["## Data-source policy of this project", "",
            "- IMSLP: link only; Lodovico never downloads from IMSLP.",
            "- Josquin Research Project and SEILS (non-commercial): not used for now.",
            "- Marenzio Online Digital Edition: deferred.", ""]
    return "\n".join(out)

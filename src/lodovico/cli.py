"""The `lodovico` command line.

Every command catches every error: people see a short message (and a hint),
the log gets the details, and the exit code says what kind of problem it was.

``lodovico profiles`` manages named recognition models. ``lodovico metrics``
prints how often the reader was accepted, corrected, or missed.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from . import __version__
from . import errors as E
from .logsetup import configure

log = logging.getLogger("lodovico.cli")

EXIT_HELP = """exit codes:
  0  success                 5  project busy (in use elsewhere)
  1  unexpected problem      6  partly done (some pages or files failed)
  2  wrong command usage     7  disk full / no permission / read-only
  3  file or value refused   8  time or memory limit reached
  4  project missing/damaged 130 interrupted
"""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # plain message, exit code 2, no traceback
        raise E.UsageError(message[:1].upper() + message[1:] + ".", f"Run '{self.prog} --help' to see how to use it.")


def _out(args, obj, text: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    else:
        print(text)


def _open(path):
    from .project import Project
    proj = Project.open(path)
    if proj.report.recovered_from:
        print(f"Warning: this project was damaged. Showing what was recovered "
              f"({proj.report.recovered_from}). Run 'lodovico validate --repair \"{path}\"' to save the repair.",
              file=sys.stderr)
    return proj


# ------------------------------------------------------------------ commands

def cmd_new(args) -> int:
    from .project import Project
    proj = Project.create(args.project, title=args.title or "")
    _out(args, proj.summary(), f"Created project '{proj.data.title}' in {proj.path}")
    return 0


def cmd_import(args) -> int:
    from .importer import import_files
    proj = _open(args.project)

    def progress(name, rec, done, total):
        if not args.json and not args.quiet:
            state = "ok" if rec.get("status") == "ok" else "FAILED"
            print(f"  {name}: page {rec['index'] + 1} {state} ({done}/{total})", file=sys.stderr)

    rep = import_files(proj, args.files, pages=args.pages, dpi=args.dpi, progress=progress)
    if args.json:
        print(json.dumps(rep.to_dict(), indent=2, ensure_ascii=False))
    else:
        for f in rep.files:
            mark = {"ok": "OK", "partial": "PARTLY", "duplicate": "SKIPPED", "failed": "FAILED"}.get(f.status, f.status)
            print(f"[{mark}] {f.message}")
            if f.hint and f.status in ("failed", "partial"):
                print(f"         {f.hint}")
            for pf in f.pages_failed:
                print(f"         page {pf['page']}: {pf['message']}")
            if args.verbose:
                for n in f.notes:
                    print(f"         note: {n}")
        print(f"{rep.pages_added} page(s) added.")
    return rep.exit_code


def _print_import(args, rep) -> int:
    if args.json:
        print(json.dumps(rep.to_dict(), indent=2, ensure_ascii=False))
    else:
        for f in rep.files:
            mark = {"ok": "OK", "partial": "PARTLY", "duplicate": "SKIPPED", "failed": "FAILED"}.get(f.status, f.status)
            print(f"[{mark}] {f.message}")
            if f.hint and f.status in ("failed", "partial"):
                print(f"         {f.hint}")
        print(f"{rep.pages_added} page(s) added.")
    return rep.exit_code


def cmd_import_iiif(args) -> int:
    from .importer import import_iiif
    proj = _open(args.project)

    def progress(label, rec, done, total):
        if not args.json and not args.quiet:
            print(f"  downloading page {done}/{total} ({rec['status']})", file=sys.stderr)

    rep = import_iiif(proj, args.url, pages=args.pages, max_width=args.max_width, refresh=args.refresh,
                      progress=progress)
    return _print_import(args, rep)


def cmd_library(args) -> int:
    from . import library
    if args.action == "list":
        es = library.entries()
        text = "\n\n".join(f"{e.id}\n  {e.title}\n  {e.holder}, {e.shelfmark}\n  {e.manifest}\n"
                           f"  Licence: {e.rights.get('note') or e.rights.get('licence')}; "
                           f"at most {e.max_pages} pages per import (default {e.default_pages})" for e in es)
        _out(args, [e.to_dict() for e in es], text)
        return 0
    if not args.project or not args.entry:
        raise E.UsageError("Say the project and the library entry, e.g. "
                           "'lodovico library import PROJECT gabrieli-1597-cantus-onb --pages 32'.")
    e = library.get(args.entry)
    if e is None:
        raise E.UsageError(f"There is no library entry '{args.entry}'.", "See 'lodovico library list'.")
    args.url, args.refresh = e.manifest, getattr(args, "refresh", False)
    return cmd_import_iiif(args)


def cmd_iiif_info(args) -> int:
    from .iiif import load_manifest
    from .net import Fetcher
    with Fetcher() as f:
        info = load_manifest(args.url, f, refresh=args.refresh)
    lines = [f"{info.label} (IIIF {'image' if info.version == 0 else f'Presentation {info.version}'}), "
             f"{len(info.canvases)} page(s)"]
    lines += [f"  {c.index + 1:4d}  {c.label}  {c.width or '?'}x{c.height or '?'}" for c in info.canvases[:2000]]
    if info.needs_auth:
        lines.append("Note: this manifest says some images need a sign-in, which Lodovico does not support yet.")
    if info.rights:
        lines.append(f"Rights: {info.rights}")
    _out(args, info.to_dict(), "\n".join(lines))
    return 0


def cmd_cache(args) -> int:
    from .iiif import cache_dir, prune_cache
    freed = prune_cache(0)
    _out(args, {"freed_bytes": freed, "cache": str(cache_dir())},
         f"Cleared {freed / 1e6:.1f} MB of downloaded IIIF images from {cache_dir()}.")
    return 0


def cmd_pages(args) -> int:
    proj = _open(args.project)
    if args.action == "remove":
        if not args.page:
            raise E.UsageError("Say which page to remove, e.g. 'lodovico pages remove PROJECT p-0003'.")
        from .ops import remove_page
        n = remove_page(proj, args.page)
        _out(args, {"removed": args.page, "regions_removed": n},
             f"Removed page {args.page} and its {n} region(s). The original file is kept.")
        return 0
    if args.action == "turn":
        if not args.page or args.by is None:
            raise E.UsageError("Say which page and by how much, e.g. 'lodovico pages turn PROJECT p-0003 --by 180'.")
        from .ops import turn_page
        res = turn_page(proj, args.page, args.by)
        _out(args, res, f"Turned page {args.page} by {args.by} degrees clockwise; its regions were turned with it. "
                        "Find the staves again to update them.")
        return 0
    d = proj.data
    rows = []
    counts = {}
    books = {b.id: b.name for b in d.books}
    working = set(d.working)
    for r in d.regions:
        counts[r.page_id] = counts.get(r.page_id, 0) + 1
    for p in d.pages:
        rows.append({"id": p.id, "label": p.label, "kind": p.kind, "book": books.get(p.book_id, ""),
                     "working": p.id in working, "width": p.width, "height": p.height,
                     "image": p.image, "source": p.source_id, "regions": counts.get(p.id, 0),
                     "dpi": p.dpi, "notes": p.notes, "turned": p.turned})
    text = "\n".join(
        f"{'*' if r['working'] else ' '} {r['id']}  {r['book']}  {r['kind']}  {r['label']}  "
        f"{r['width']}x{r['height']}  {r['regions']} region(s)"
        for r in rows) or "No pages yet. Add some with 'lodovico import'."
    if rows:
        text += f"\n{len(d.working)} page(s) in the working set (marked *). {len(d.books)} book(s), {len(d.pieces)} piece(s)."
    _out(args, rows, text)
    return 0


def cmd_regions(args) -> int:
    from . import ops
    proj = _open(args.project)
    a = args.action
    if a == "list":
        regs = [r.model_dump() for r in proj.data.regions if not args.page or r.page_id == args.page]
        text = "\n".join(f"{r['id']}  page {r['page_id']}  box {r['x']},{r['y']},{r['w']},{r['h']}  "
                         f"rotate {r['rotate']:g}  {r['kind']}{(' ' + r['cls']) if r.get('cls') else ''}"
                         f"{'  (suggested %.2f)' % r['confidence'] if r.get('status') == 'suggested' else ''}"
                         f"  {r['label']}" for r in regs) or "No regions."
        _out(args, regs, text)
        return 0
    if a == "add":
        if not args.page or not args.box:
            raise E.UsageError("Adding a region needs --page and --box x,y,width,height.")
        r = ops.add_region(proj, args.page, ops.parse_box(args.box), rotate=args.rotate or 0,
                           label=args.label or "", kind=args.kind or "music", clip=args.clip, cls=args.cls or "")
        _out(args, r.model_dump(), f"Added region {r.id} on page {r.page_id}: box {r.x},{r.y},{r.w},{r.h}, "
                                   f"rotation {r.rotate:g} degrees, {r.kind} '{r.label}'.")
        return 0
    if a in ("set", "remove"):
        if not args.region:
            raise E.UsageError(f"Say which region to {a}, e.g. 'lodovico regions {a} PROJECT r-0001'.")
        if a == "remove":
            ops.remove_region(proj, args.region)
            _out(args, {"removed": args.region}, f"Removed region {args.region}.")
            return 0
        r = ops.update_region(proj, args.region, box=ops.parse_box(args.box) if args.box else None,
                              rotate=args.rotate, label=args.label, kind=args.kind, clip=args.clip, cls=args.cls,
                              intent=args.intent if args.intent else ops.UNSET)
        _out(args, r.model_dump(), f"Updated region {r.id}: box {r.x},{r.y},{r.w},{r.h}, "
                                   f"rotation {r.rotate:g}, {r.kind} '{r.label}'.")
        return 0
    raise E.UsageError(f"Unknown regions action '{a}'.")


def _chosen_for_reading(proj, text: str | None):
    """Pages to read: the working set, unless the person named pages."""
    from .pagesel import parse_pages
    pages = proj.data.pages
    if not pages:
        raise E.UsageError("This project has no pages yet.", "Add some with 'lodovico import'.")
    if text:
        ids = {p.id for p in pages}
        if all(t.strip() in ids for t in text.split(",")):
            return [p for p in pages if p.id in {t.strip() for t in text.split(",")}]
        return [pages[i] for i in parse_pages(text, len(pages))]
    by_id = {p.id: p for p in pages}
    chosen = [by_id[i] for i in proj.data.working if i in by_id]
    if not chosen:
        raise E.UsageError(
            "The working set is empty, so nothing was read.",
            "Choose the pages of the piece you are editing, then try again.")
    return chosen


def cmd_symbols(args) -> int:
    from .symbols.run import detect_symbols
    proj = _open(args.project)
    chosen = _chosen_for_reading(proj, args.pages)
    rows, failed = [], 0
    for pg in chosen:
        try:
            if args.remember:
                from .symbols.learn import set_reader
                set_reader(proj, recogniser=args.recogniser or proj.data.recogniser)
            r = detect_symbols(proj, pg.id, replace=not args.no_suggestions, threshold=args.threshold,
                               recogniser=args.recogniser)
        except E.LodovicoError as e:
            log.info("symbols failed on %s: %s | %s", pg.id, e.message, e.detail)
            rows.append({"page": pg.id, "label": pg.label, "error": e.message})
            failed += 1
            if not args.json:
                print(f"{pg.id}  no symbols found: {e.user_text()}", file=sys.stderr)
            continue
        rows.append(r)
        if not args.json:
            print(f"{pg.id}  {r['found']} symbols on {r['staves']} staves, {r['suggested']} suggested, {r['seconds']} s"
                  + (f"  ({r['recogniser']})" if r.get("recogniser") else ""))
            if r.get("note"):
                print(r["note"], file=sys.stderr)
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    elif not args.no_suggestions and len(rows) > failed:
        print("Symbol suggestions are a first, rough model: check each one. Accept or reject them in the screens, "
              "or with 'lodovico suggestions accept|reject --kind symbol'.")
    if failed and failed == len(chosen):
        return E.ExitCode.BAD_INPUT
    return E.ExitCode.PARTIAL if failed else 0


def cmd_profiles(args) -> int:
    """Named recognition profiles: list, create, rename, reset, delete, or choose one."""
    from .symbols import profiles as P
    action = args.action
    if action == "list":
        rows = P.list_profiles()
        if args.json:
            _out(args, {"profiles": rows}, "")
        else:
            for rec in rows:
                flag = " (read-only)" if rec.get("read_only") else ""
                print(f"{rec['id']}  {rec['name']}{flag}  [{rec.get('source_kind')}]")
        return 0
    if action == "show":
        if not args.profile:
            raise E.UsageError("Say which profile, for example: lodovico profiles show base-mensural")
        rec = P.get_profile(args.profile)
        _out(args, rec, f"{rec['id']}: {rec['name']}\n{rec.get('description') or ''}")
        return 0
    if action == "create":
        if not args.name:
            raise E.UsageError("Give the new profile a name, for example: "
                               "lodovico profiles create --name \"Italian prints\"")
        rec = P.create_profile(name=args.name, description=args.description or "",
                               parent_id=args.parent or P.BASE_ID, blank=bool(args.blank))
        _out(args, rec, f"Created profile {rec['id']} ({rec['name']}).")
        return 0
    if action == "rename":
        if not args.profile or not args.name:
            raise E.UsageError("Say the profile id and the new name.")
        rec = P.rename_profile(args.profile, args.name, args.description)
        _out(args, rec, f"Profile {rec['id']} is now called '{rec['name']}'. Links to this id are unchanged.")
        return 0
    if action == "reset":
        if not args.profile:
            raise E.UsageError("Say which profile to reset.")
        rec = P.reset_profile(args.profile)
        _out(args, rec, f"Profile {rec['id']} was reset to the base-mensural readers.")
        return 0
    if action == "delete":
        if not args.profile:
            raise E.UsageError("Say which profile to delete.")
        rec = P.delete_profile(args.profile)
        _out(args, rec, rec["message"])
        return 0
    if action == "use":
        # Accept "use PROJECT pr-0001" (project first, like the other commands)
        # and "use pr-0001 PROJECT".
        first, second = args.profile, args.project
        if first and Path(first).exists():
            project_path, profile_id = first, second
        else:
            profile_id, project_path = first, second
        if not project_path or not profile_id:
            raise E.UsageError("Say the project and the profile, for example: "
                               "lodovico profiles use PROJECT pr-0001")
        proj = _open(project_path)
        rec = P.select_profile(proj, profile_id, source_id=args.holding)
        where = f"source {args.holding}" if args.holding else "this project"
        _out(args, rec, f"{where} now uses profile {rec['profile_id']} ({rec['name']}).")
        return 0
    raise E.UsageError(f"Unknown profiles action '{action}'.")


def cmd_metrics(args) -> int:
    """Show recognition counts for a project or a profile."""
    from .symbols import metrics as M
    if args.profile:
        rec = M.profile_metrics(args.profile)
        counts = (rec.get("current") or {}).get("counts") or {}
        text = (f"Profile {rec['profile_id']} ({rec['name']}): "
                f"{counts.get('accepted', 0)} accepted, {counts.get('corrected', 0)} corrected, "
                f"{counts.get('rejected', 0)} rejected, {counts.get('missed', 0)} missed, "
                f"{counts.get('emendations', 0)} emendations. "
                f"{len(rec.get('snapshots') or [])} snapshot(s).")
        _out(args, rec, text)
        return 0
    if args.project:
        proj = _open(args.project)
        rec = M.project_metrics(proj)
        c = rec["counts"]
        text = (f"Accepted {c['accepted']}, corrected {c['corrected']}, rejected {c['rejected']}, "
                f"missed {c['missed']}, emendations {c['emendations']} "
                f"(accuracy {rec['rates']['accuracy']}).")
        _out(args, rec, text)
        return 0
    rec = M.overview()
    if args.json:
        _out(args, rec, "")
    else:
        for row in rec["profiles"]:
            print(f"{row['profile_id']}  {row['name']}  {row['snapshots']} snapshot(s)")
    return 0


def cmd_staff_ctc(args) -> int:
    """The whole-staff reader: choose it, turn adaptation on or off, reset, or mark a staff checked."""
    from .symbols import learn
    from .symbols import profiles as P
    proj = _open(args.project)
    action = args.action
    if action == "status":
        st = learn.reader_status(proj)
        profile = st.get("profile_name") or st.get("profile_id") or P.BASE_ID
        _out(args, st, f"Reader: {st['recogniser']}. Adaptation: {'on' if st['learn'] else 'off'}. "
                       f"Profile: {profile}. Adapted copy: {'yes' if st['adapted'] else 'no'}. {st['fallback']}")
        return 0
    if action == "use":
        st = learn.set_reader(proj, recogniser=args.value)
        _out(args, st, f"This project will use the {st['recogniser']} reader.")
        return 0
    if action == "learn":
        if args.value not in ("on", "off"):
            raise E.UsageError("Say 'on' or 'off', for example: lodovico staff-ctc learn PROJECT on")
        st = learn.set_reader(proj, learn=args.value == "on")
        _out(args, st, "Adaptation is on. After you correct a misreading, Lodovico adapts a private copy "
                       "of the staff reader. The original is never changed." if st["learn"] else
             "Adaptation is off. The staff reader will not change itself.")
        return 0
    if action == "reset":
        st = learn.reset_adapted(proj)
        _out(args, st, st["message"])
        return 0
    if action == "tune":
        st = learn.adapt(proj, steps=args.steps or 6, auto_branch=bool(getattr(args, "auto_branch", False)))
        _out(args, {k: v for k, v in st.items() if k != "reread"}, st["message"])
        return 0
    if action in ("check", "uncheck"):
        if not args.page or args.staff is None:
            raise E.UsageError("Say the page and the staff, for example: "
                               "lodovico staff-ctc check PROJECT --page p-0001 --staff 1")
        st = learn.set_staff_checked(proj, args.page, int(args.staff), action == "check")
        word = "checked" if action == "check" else "no longer marked checked"
        _out(args, st, f"Staff {st['staff']} on {st['page']} is {word}.")
        if action == "check" and proj.data.learn_recogniser:
            tuned = learn.adapt(proj, steps=args.steps or 6,
                                auto_branch=bool(getattr(args, "auto_branch", False)))
            if not args.json:
                print(tuned["message"])
        return 0
    raise E.UsageError(f"Unknown staff-ctc action '{action}'.")


def cmd_detect(args) -> int:
    from .detect import detect_page, read_layout
    proj = _open(args.project)
    chosen = _chosen_for_reading(proj, args.pages)
    rows, failed = [], 0
    for pg in chosen:
        try:
            r = detect_page(proj, pg.id, replace=not args.no_suggestions)
        except E.LodovicoError as e:
            log.info("detect failed on %s: %s | %s", pg.id, e.message, e.detail)
            rows.append({"page": pg.id, "label": pg.label, "error": e.message})
            failed += 1
            if not args.json:
                print(f"{pg.id}  could not be analysed: {e.message}", file=sys.stderr)
            continue
        rows.append(r)
        if not args.json:
            warn = ("  (" + "; ".join(r["warnings"]) + ")") if r["warnings"] else ""
            print(f"{pg.id}  {r['staves']} staves, {r['systems']} systems, {r['suggested']} suggested regions, "
                  f"staff space {r['staff_space']} px, tilt {r['skew_deg']}\u00b0, {r['seconds']} s{warn}")
        if args.overlay:
            from PIL import Image

            from .layout import render_overlay
            out = Path(args.overlay)
            out.mkdir(parents=True, exist_ok=True)
            lay = read_layout(proj, pg.id)
            with Image.open(proj.file(pg.image)) as im:
                render_overlay(im, lay["layout"]).save(out / f"{pg.id}-layout.png")
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    elif not args.no_suggestions:
        print("Suggested regions are marked 'suggested'. Accept or reject them in the screens, or with "
              "'lodovico suggestions accept|reject'.")
    if failed and failed == len(chosen):
        return E.ExitCode.BAD_INPUT
    return E.ExitCode.PARTIAL if failed else 0


def cmd_suggestions(args) -> int:
    from . import ops
    proj = _open(args.project)
    if args.action == "rejected":
        rej = [j for j in proj.data.rejections if (not args.page or j.page_id == args.page)
               and (not args.kind or j.kind == args.kind)]
        text = "\n".join(f"page {j.page_id}  {j.kind:9s} box {j.x},{j.y},{j.w},{j.h}  {j.origin}  {j.rejected}"
                         for j in rej) or "No rejected suggestions."
        _out(args, [j.model_dump() for j in rej], text)
        return 0
    if args.action == "forget-rejected":
        if args.page and proj.data.page(args.page) is None:
            raise E.UsageError(f"There is no page '{args.page[:40]}' in this project.")
        n = ops.forget_rejections(proj, args.page or None)
        _out(args, {"forgotten": n}, f"Forgot {n} rejected suggestion(s); the next detection may suggest them again.")
        return 0
    regs = [r for r in proj.data.regions if r.status == "suggested"
            and (not args.page or r.page_id == args.page)
            and (args.min_confidence is None or r.confidence >= args.min_confidence)
            and (not args.kind or r.kind == args.kind)
            and (not args.region or r.id in args.region)]
    if args.action == "list":
        text = "\n".join(f"{r.id}  page {r.page_id}  {r.kind:9s} {r.confidence:.2f}  box {r.x},{r.y},{r.w},{r.h}"
                         f"  {r.label}" for r in regs) or "No suggested regions."
        _out(args, [r.model_dump() for r in regs], text)
        return 0
    ids = [r.id for r in regs]
    if args.action == "accept":
        n = ops.set_status(proj, ids, "confirmed")
        _out(args, {"accepted": n}, f"Accepted {n} suggested region(s).")
    else:
        n = ops.remove_regions(proj, ids)
        _out(args, {"rejected": n}, f"Rejected (removed) {n} suggested region(s); "
                                    "they will not be suggested again.")
    return 0


def cmd_vocabulary(args) -> int:
    from .vocab import LICENCES, REGION_KINDS, SYMBOL_CLASSES
    obj = {"region_kinds": list(REGION_KINDS), "symbol_classes": SYMBOL_CLASSES, "licences": LICENCES}
    lines = ["Region kinds: " + ", ".join(REGION_KINDS), "", "Symbol classes (kind 'symbol'):"]
    for k, v in SYMBOL_CLASSES.items():
        lines.append(f"  {k:24s} {v.get('mei', '')}")
    lines += ["", "Licences:"]
    for k, v in LICENCES.items():
        lines.append(f"  {k:12s} {'commercial use OK' if v.get('commercial') else 'NOT for commercial use' if v.get('commercial') is False else 'unknown'}  {v.get('name', '')}")
    _out(args, obj, "\n".join(lines))
    return 0


def cmd_rights(args) -> int:
    from . import ops
    proj = _open(args.project)
    if args.action == "set":
        if not args.licence:
            raise E.UsageError("Say which licence, e.g. --licence PDM-1.0 (see 'lodovico vocabulary').")
        rights = {"licence": args.licence, "licence_url": args.licence_url or "", "attribution": args.attribution or "",
                  "source_url": args.source_url or "", "note": args.note or ""}
        from .vocab import LICENCES
        if args.licence in LICENCES:
            rights["commercial"] = LICENCES[args.licence].get("commercial")
            if not rights["licence_url"]:
                rights["licence_url"] = LICENCES[args.licence].get("url", "")
        n = ops.set_rights(proj, args.source or None, rights)
        _out(args, {"updated": n}, f"Recorded the licence for {n} source(s).")
        return 0
    rows = []
    for s in proj.data.sources:
        r = s.rights.model_dump() if s.rights else None
        rows.append({"source": s.id, "name": s.original_name, "rights": r})
    text = "\n".join(f"{r['source']}  {(r['rights'] or {}).get('licence', 'not recorded'):12s}  "
                     f"{(r['rights'] or {}).get('attribution', '')}  {r['name']}" for r in rows) or "No sources."
    _out(args, rows, text)
    return 0


def cmd_dataset(args) -> int:
    from .dataset import export
    projs = [_open(p) for p in args.projects]
    rep = export(projs, args.out, allow_non_commercial=args.allow_non_commercial,
                 include_unknown=args.include_unknown, include_suggested=args.include_suggested,
                 eval_fraction=args.eval_share)
    skipped = "; ".join(f"{v} page(s) skipped ({k})" for k, v in rep["skipped"].items())
    _out(args, rep, f"Exported {rep['images']} image(s) to {rep['out']}: {rep['train_images']} for training "
                    f"({rep['train_boxes']} boxes), {rep['eval_images']} held out for evaluation "
                    f"({rep['eval_boxes']} boxes)." + (f" {skipped}." if skipped else "")
                    + ("" if rep["commercial_safe"] else " Some images are NOT cleared for commercial use; "
                       "see LICENCES.md."))
    return 0


def cmd_openings(args) -> int:
    from . import ops
    proj = _open(args.project)
    if args.action == "add":
        if not args.verso or not args.recto:
            raise E.UsageError("An opening needs --verso PAGE and --recto PAGE.")
        op = ops.add_opening(proj, args.verso, args.recto)
        _out(args, op.model_dump(), f"Added opening {op.id}: {op.verso} (verso) + {op.recto} (recto).")
    elif args.action == "remove":
        if not args.opening:
            raise E.UsageError("Say which opening to remove.")
        ops.remove_opening(proj, args.opening)
        _out(args, {"removed": args.opening}, f"Removed opening {args.opening}.")
    else:
        ops_ = [o.model_dump() for o in proj.data.openings]
        _out(args, ops_, "\n".join(f"{o['id']}  {o['verso']} | {o['recto']}" for o in ops_) or "No openings.")
    return 0


def _local(ts: str) -> str:
    from datetime import datetime
    try:
        dt = datetime.fromisoformat(ts).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M %Z")
    except (ValueError, TypeError):
        return str(ts)


def cmd_info(args) -> int:
    proj = _open(args.project)
    s = proj.summary()
    lines = [f"Project:   {s['title']}", f"Folder:    {s['path']}", f"Pages:     {s['pages']}",
             f"Sources:   {s['sources']}", f"Regions:   {s['regions']}", f"Openings:  {s['openings']}",
             f"Saved:     {_local(s['modified'])} (version {s['generation']})", f"Rights:    {s['rights']}"]
    if s["problems"]:
        lines.append("Problems:")
        lines += [f"  - {p}" for p in s["problems"]]
    _out(args, s, "\n".join(lines))
    return 0


def cmd_validate(args) -> int:
    from .ops import validate
    proj = _open(args.project)
    res = validate(proj, deep=not args.quick, repair=args.repair)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        for r in res.get("repaired", []):
            print(f"Repaired: {r}")
        for e in res["errors"]:
            print(f"Problem:  {e}")
        for w in res["warnings"]:
            print(f"Note:     {w}")
        if res["ok"]:
            print("The project is in good order." if not res["warnings"] else "No serious problems found.")
        elif not args.repair:
            print("Run again with --repair to fix what can be fixed. Nothing is deleted; "
                  "anything removed is kept in the project's 'recovered' folder.")
    return 0 if res["ok"] else E.ExitCode.PROJECT_PROBLEM


def cmd_check(args) -> int:
    """Check a file without importing it."""
    from .limits import Limits
    from .sniff import PDF, check_file
    from .worker import run_isolated
    lim = Limits.from_env()
    fmt, size = check_file(args.file, lim)
    name = Path(args.file).name
    if fmt == PDF:
        res = run_isolated("lodovico.imaging:inspect_pdf", {"path": str(args.file), "limits": lim.to_dict(),
                                                            "name": name},
                           total_timeout=lim.worker_timeout_s, idle_timeout=lim.worker_page_timeout_s,
                           memory_bytes=lim.worker_memory_bytes).result
        info = {"file": name, "format": fmt, "size": size, "pages": res["total"]}
    else:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            res = run_isolated("lodovico.imaging:decode_image_file",
                               {"path": str(args.file), "fmt": fmt, "out_dir": td, "limits": lim.to_dict(),
                                "name": name},
                               total_timeout=lim.worker_timeout_s, idle_timeout=lim.worker_page_timeout_s,
                               memory_bytes=lim.worker_memory_bytes).result
        bad = [p for p in res["pages"] if p["status"] != "ok"]
        info = {"file": name, "format": fmt, "size": size, "pages": res["total"],
                "damaged_pages": [p["index"] + 1 for p in bad],
                "sizes": [[p["width"], p["height"]] for p in res["pages"] if p["status"] == "ok"][:20]}
    _out(args, info, f"'{name}': {fmt.upper()}, {size:,} bytes, {info['pages']} page(s)"
         + (f"; damaged page(s): {info['damaged_pages']}" if info.get("damaged_pages") else "; looks fine."))
    return E.ExitCode.PARTIAL if info.get("damaged_pages") else 0


def cmd_pack(args) -> int:
    from pathlib import Path
    from .archive import default_archive_name, pack
    proj = _open(args.project)
    out = args.archive or default_archive_name(proj.data.title or Path(args.project).name)
    out = pack(proj, out)
    _out(args, {"archive": str(out)}, f"Packed the project into {out}")
    return 0


def _plain_info(i) -> str:
    kind = "a Lodovico project file" if i.kind == "lodovico" else "an older Lodovico .zip pack"
    return (f"{kind}: '{i.title or 'untitled'}', {i.pages} page(s), {i.sources} original(s)"
            + (", with unsaved work" if i.has_autosave else "")
            + (f", file format {i.format_version}" if i.kind == "lodovico" else ""))


def cmd_unpack(args) -> int:
    from pathlib import Path
    from .archive import free_name, inspect, open_archive
    dest = args.dest
    if not dest:
        info = inspect(args.archive)
        dest = str(free_name(".", info.title or Path(args.archive).stem))
    res = open_archive(args.archive, dest, accept_damaged=args.accept_damaged)
    proj = res.project
    msg = f"Opened as {proj.path} ({len(proj.data.pages)} pages; {res.checked} file(s) checked against their checksums)."
    for m in res.mismatches:
        msg += f"\n  WARNING: {m['what']} is {m['kind']} ({m['file']})"
    for n in res.notes:
        msg += f"\n  Note: {n}"
    _out(args, {**proj.summary(), **res.to_dict()}, msg)
    return E.ExitCode.PARTIAL if res.mismatches else 0


def cmd_inspect(args) -> int:
    from .archive import inspect
    i = inspect(args.archive)
    _out(args, i.to_dict(), _plain_info(i))
    return 0


def cmd_install_check(args) -> int:
    from .installcheck import format_report, ok, report_dict, run_checks
    try:
        items = run_checks()
    except Exception as exc:  # noqa: BLE001 - the check itself must not crash
        raise E.LodovicoError(
            "The install check could not finish.",
            "Run it again. If it keeps failing, the technical note is in the log.",
            detail=f"{type(exc).__name__}: {exc}",
        ) from None
    if getattr(args, "json", False):
        print(json.dumps(report_dict(items), indent=2, ensure_ascii=False))
    else:
        print(format_report(items))
    return 0 if ok(items) else E.ExitCode.UNEXPECTED

def cmd_export_mscz(args) -> int:
    from .collation import pages_for_export
    from .editions.write_mscz import voice_from_pages, write_mscz
    proj = _open(args.project)
    pages = pages_for_export(proj, page=args.page, piece=getattr(args, "piece", None),
                             working=bool(getattr(args, "working", False)))
    voice = voice_from_pages(proj, pages)
    title = args.title or proj.data.title or "Untitled"
    label = args.label or "Voice"
    rep = write_mscz(voice, args.out, title=title, label=label)
    msg = (f"Wrote {rep.path} ({rep.notes} note(s), {rep.rests} rest(s), {rep.measures} bar(s)"
           f"; MuseScore 3.02, breves and longs kept as themselves).")
    for w in rep.warnings:
        msg += f"\n  Note: {w}"
    _out(args, rep.to_dict(), msg)
    return E.ExitCode.PARTIAL if rep.warnings else 0


def cmd_export_staves(args) -> int:
    from .staves import summary_text, write_bundle
    proj = _open(args.project)
    out = Path(args.out)
    summary = write_bundle(proj, out)
    _out(args, summary, summary_text(summary) + f"\nWrote {out}")
    return 0


def cmd_export_ly(args) -> int:
    from .collation import pages_for_export
    from .editions.write_ly import write_ly
    from .editions.write_mscz import voice_from_pages
    from .meaning import metadata_from_project
    from .editions.ly_store import active_template, resolve_template
    proj = _open(args.project)
    pages = pages_for_export(proj, page=args.page, piece=getattr(args, "piece", None),
                             working=bool(getattr(args, "working", False)))
    voice = voice_from_pages(proj, pages, diplomatic=True, staff=getattr(args, "staff", None))
    meta = metadata_from_project(proj)
    piece = proj.data.piece
    title = args.title or proj.data.title or (piece.imprint if piece else "") or "Untitled"
    label = args.label or meta.part_name or "Voice"
    chosen = getattr(args, "template", None)
    tmpl = resolve_template(chosen) if chosen else active_template()
    if getattr(args, "no_breaks", False):
        tmpl.breaks = False
    rep = write_ly(voice, args.out, title=title, label=label, metadata=meta, template=tmpl)
    msg = f"Wrote {rep.path} ({rep.notes} note(s), {rep.rests} rest(s); LilyPond)."
    for w in rep.warnings:
        msg += f"\n  Note: {w}"
    _out(args, rep.to_dict(), msg)
    return E.ExitCode.PARTIAL if rep.warnings else 0



def cmd_ly_templates(args) -> int:
    """List saved LilyPond export templates."""
    from .editions.ly_store import list_templates
    data = list_templates()
    if args.json:
        _out(args, data, "")
        return 0
    if getattr(args, "action", "list") != "list":
        raise E.UsageError("The only ly-templates action is list.")
    for item in data["templates"]:
        flags = []
        if item["id"] == data["active"]:
            flags.append("in use")
        if item.get("read_only"):
            flags.append("built-in")
        extra = f"  ({', '.join(flags)})" if flags else ""
        print(f"{item['id']}  {item['name']}{extra}")
    return 0


def cmd_update(args) -> int:
    from .dev_updater import install_latest, update_available
    info = update_available()
    if info.get("quiet"):
        print("Lodovico could not check for an update (offline or GitHub limit).")
        return 0
    if args.check:
        if info.get("available"):
            print(f"A new version is available ({info.get('latest')}).")
        else:
            print("Lodovico is up to date.")
        return 0
    if not info.get("available"):
        print("Lodovico is up to date.")
        return 0
    print("Downloading and installing the new version…")
    result = install_latest(info.get("latest"))
    if not result.get("ok"):
        print(f"Error: {result.get('error') or 'The update did not finish.'}", file=sys.stderr)
        if result.get("detail"):
            print(result["detail"], file=sys.stderr)
        return 1
    print("Update installed. Start Lodovico again with: lodovico serve --open")
    return 0


def cmd_serve(args) -> int:
    try:
        from .service import serve
    except ImportError:
        raise E.UsageError("The local service needs extra components.",
                           "Install them with: pip install \"lodovico[service]\"") from None
    serve(host=args.host, port=args.port, open_browser=args.open)
    return 0


# ------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog="lodovico", description="Lodovico: optical music recognition for early music (phase 1: "
                "projects, import and regions).", epilog=EXIT_HELP,
                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"lodovico {__version__}")
    p.add_argument("--debug", action="store_true", help="show technical details of errors (for developers)")
    sub = p.add_subparsers(dest="command", metavar="COMMAND", parser_class=_Parser)

    def common(sp):
        sp.add_argument("--json", action="store_true", help="print results as JSON")
        return sp

    sp = common(sub.add_parser("new", help="create a new project folder"))
    sp.add_argument("project")
    sp.add_argument("--title")
    sp.set_defaults(func=cmd_new)

    sp = common(sub.add_parser("import", help="import images (PNG, JPEG, TIFF) or PDF pages"))
    sp.add_argument("project")
    sp.add_argument("files", nargs="+")
    sp.add_argument("--pages", help="pages to import from PDFs and multi-page TIFFs, e.g. '3-7, 12' (default: all)")
    sp.add_argument("--dpi", type=int, help="resolution for PDF pages (default 300)")
    sp.add_argument("-q", "--quiet", action="store_true")
    sp.add_argument("-v", "--verbose", action="store_true")
    sp.set_defaults(func=cmd_import)

    sp = common(sub.add_parser("import-iiif", help="import pages from a IIIF manifest link (libraries' viewers)"))
    sp.add_argument("project")
    sp.add_argument("url", help="IIIF manifest link, or an image's info.json link")
    sp.add_argument("--pages", help="pages to import, e.g. '3-7, 12' (default: all)")
    sp.add_argument("--max-width", type=int, help="download at most this many pixels wide (default: full size)")
    sp.add_argument("--refresh", action="store_true", help="download again instead of using the cache")
    sp.add_argument("-q", "--quiet", action="store_true")
    sp.set_defaults(func=cmd_import_iiif)

    sp = common(sub.add_parser("library", help="list the demo library, or import a few pages from it"))
    sp.add_argument("action", nargs="?", choices=["list", "import"], default="list")
    sp.add_argument("project", nargs="?")
    sp.add_argument("entry", nargs="?", help="library entry id (see 'lodovico library list')")
    sp.add_argument("--pages", help="pages (canvases) to import, e.g. '32,36' (default: the entry's suggestion)")
    sp.add_argument("--max-width", type=int, help="download at most this many pixels wide (default: full size)")
    sp.add_argument("-q", "--quiet", action="store_true")
    sp.set_defaults(func=cmd_library)

    sp = common(sub.add_parser("iiif-info", help="list the pages of a IIIF manifest without importing"))
    sp.add_argument("url")
    sp.add_argument("--refresh", action="store_true")
    sp.set_defaults(func=cmd_iiif_info)

    sp = common(sub.add_parser("clear-cache", help="delete downloaded IIIF images kept for re-use"))
    sp.set_defaults(func=cmd_cache)

    sp = common(sub.add_parser("pages", help="list, remove or turn pages"))
    sp.add_argument("action", nargs="?", choices=["list", "remove", "turn"], default="list")
    sp.add_argument("project")
    sp.add_argument("page", nargs="?")
    sp.add_argument("--by", type=int, choices=[90, 180, 270], default=None,
                    help="for 'turn': degrees clockwise (the original file is not changed)")
    sp.set_defaults(func=cmd_pages)

    sp = common(sub.add_parser("regions", help="list, add, change or remove rectangles (regions)"))
    sp.add_argument("action", choices=["list", "add", "set", "remove"])
    sp.add_argument("project")
    sp.add_argument("region", nargs="?", help="region id (for set and remove)")
    sp.add_argument("--page", help="page id, e.g. p-0001")
    sp.add_argument("--box", help="x,y,width,height in pixels")
    sp.add_argument("--rotate", help="rotation in degrees clockwise: 0, 90, 180, 270, or a small tilt")
    sp.add_argument("--label", help="label, e.g. Cantus")
    sp.add_argument("--kind", help="music, voice, piece, text, lyrics, initial, ornament, furniture, custos, "
                    "staff, symbol or ignore")
    sp.add_argument("--cls", help="symbol class for kind 'symbol', e.g. note.semibrevis (see 'lodovico vocabulary')")
    sp.add_argument("--intent", choices=["reading", "emendation"],
                    help="for a symbol: 'reading' means Lodovico misread the page (the staff reader may learn it); "
                         "'emendation' means the source is wrong (it is never used to train)")
    sp.add_argument("--clip", action="store_true", help="trim the box to the page instead of refusing it")
    sp.set_defaults(func=cmd_regions)

    sp = common(sub.add_parser("detect", help="find staves and suggest regions on pages (music, text, initials...)"))
    sp.add_argument("project")
    sp.add_argument("--pages", help="page numbers (e.g. 1-3,7) or ids (p-0001,p-0002); default all")
    sp.add_argument("--overlay", metavar="FOLDER", help="also save pictures of what was found into FOLDER")
    sp.add_argument("--no-suggestions", action="store_true", help="only analyse; do not add suggested regions")
    sp.set_defaults(func=cmd_detect)

    sp = common(sub.add_parser("symbols", help="suggest notation symbols along the staves found (first, rough model)"))
    sp.add_argument("project")
    sp.add_argument("--pages", help="page numbers (e.g. 1-3,7) or ids (p-0001,p-0002); default all")
    sp.add_argument("--threshold", type=float, default=0.3, help="lowest confidence to suggest (0.05-0.95, default 0.3)")
    sp.add_argument("--recogniser", choices=["detector", "staff-ctc"], default=None,
                    help="staff-ctc: read each staff as one line of symbols (default for new projects). detector: the symbol-box model")
    sp.add_argument("--remember", action="store_true", help="save --recogniser as this project's choice")
    sp.add_argument("--no-suggestions", action="store_true", help="only find; do not add suggested regions")
    sp.set_defaults(func=cmd_symbols)

    sp = common(sub.add_parser(
        "staff-ctc",
        help="the whole-staff reader: choose it, adapt a private copy, reset, or mark a staff checked"))
    sp.add_argument("action", choices=["status", "use", "learn", "reset", "tune", "check", "uncheck"])
    sp.add_argument("project")
    sp.add_argument("value", nargs="?", help="for 'use': detector or staff-ctc; for 'learn': on or off")
    sp.add_argument("--page", help="for check/uncheck: page id, e.g. p-0001")
    sp.add_argument("--staff", type=int, help="for check/uncheck: staff number, 1 is the first on the page")
    sp.add_argument("--steps", type=int, default=6, help="for tune/check: adaptation steps (1-30, default 6)")
    sp.add_argument("--auto-branch", action="store_true",
                    help="if the project is still on the read-only base-mensural profile, branch a new profile first")
    sp.set_defaults(func=cmd_staff_ctc)

    sp = common(sub.add_parser("profiles", help="named recognition profiles: list, create, rename, reset, delete, use"))
    sp.add_argument("action", choices=["list", "show", "create", "rename", "reset", "delete", "use"])
    # The default profile name is a fixed word. Importing the profiles module
    # here used to slow every command, including --help.
    base_id = "base-mensural"
    sp.add_argument("profile", nargs="?", help=f"profile id, e.g. {base_id} or pr-0001")
    sp.add_argument("project", nargs="?", help="for 'use': the project folder")
    sp.add_argument("--name", help="display name (create or rename)")
    sp.add_argument("--description", help="short note about the profile")
    sp.add_argument("--from", dest="parent", default=base_id, help=f"for create: profile to branch from (default {base_id})")
    sp.add_argument("--blank", action="store_true", help="for create: start from untrained weights")
    sp.add_argument("--holding", help="for use: point one source (so-0001) at the profile")
    sp.set_defaults(func=cmd_profiles)

    sp = common(sub.add_parser("metrics", help="recognition quality for a project or a profile"))
    sp.add_argument("project", nargs="?", help="project folder (omit to list every profile)")
    sp.add_argument("--profile", help="show stored metrics for this profile id")
    sp.set_defaults(func=cmd_metrics)

    sp = common(sub.add_parser("suggestions", help="list, accept or reject suggested regions"))
    sp.add_argument("action", choices=["list", "accept", "reject", "rejected", "forget-rejected"],
                    help="'rejected' lists what was rejected (not suggested again); "
                         "'forget-rejected' lets detection suggest those again")
    sp.add_argument("project")
    sp.add_argument("region", nargs="*", help="region ids (default: all that match the filters)")
    sp.add_argument("--page")
    sp.add_argument("--kind")
    sp.add_argument("--min-confidence", type=float)
    sp.set_defaults(func=cmd_suggestions)

    sp = common(sub.add_parser("dataset", help="export drawn/accepted regions as a training dataset (COCO boxes)"))
    sp.add_argument("out", help="folder to create (or an earlier dataset folder to update; its split is kept)")
    sp.add_argument("projects", nargs="+", help="one or more project folders")
    sp.add_argument("--allow-non-commercial", action="store_true",
                    help="also include images whose licence forbids commercial use (they are marked)")
    sp.add_argument("--include-unknown", action="store_true", help="also include images with no recorded licence")
    sp.add_argument("--include-suggested", action="store_true", help="also export suggestions not yet accepted")
    sp.add_argument("--eval-share", type=float, default=0.2, help="share of groups held out for evaluation (0.2)")
    sp.set_defaults(func=cmd_dataset)

    sp = common(sub.add_parser("vocabulary", help="list region kinds, symbol classes and licences"))
    sp.set_defaults(func=cmd_vocabulary)

    sp = common(sub.add_parser("rights", help="show or record the licence of each source"))
    sp.add_argument("action", nargs="?", choices=["show", "set"], default="show")
    sp.add_argument("project")
    sp.add_argument("--source", action="append", help="source id (repeatable); default all sources")
    sp.add_argument("--licence", help="licence id, e.g. PDM-1.0, CC-BY-NC-4.0 (see 'lodovico vocabulary')")
    sp.add_argument("--licence-url")
    sp.add_argument("--attribution")
    sp.add_argument("--source-url")
    sp.add_argument("--note")
    sp.set_defaults(func=cmd_rights)

    sp = common(sub.add_parser("openings", help="pair two pages as an opening (verso + recto)"))
    sp.add_argument("action", nargs="?", choices=["list", "add", "remove"], default="list")
    sp.add_argument("project")
    sp.add_argument("opening", nargs="?")
    sp.add_argument("--verso")
    sp.add_argument("--recto")
    sp.set_defaults(func=cmd_openings)

    sp = common(sub.add_parser("info", help="show a summary of a project"))
    sp.add_argument("project")
    sp.set_defaults(func=cmd_info)

    sp = common(sub.add_parser("validate", help="check a project thoroughly (and repair it)"))
    sp.add_argument("project")
    sp.add_argument("--repair", action="store_true", help="fix what can be fixed safely")
    sp.add_argument("--quick", action="store_true", help="skip checksums of large files")
    sp.set_defaults(func=cmd_validate)

    sp = common(sub.add_parser("check", help="check an image or PDF without importing it"))
    sp.add_argument("file")
    sp.set_defaults(func=cmd_check)

    sp = common(sub.add_parser("pack", help="save a project as one .lodovico file"))
    sp.add_argument("project")
    sp.add_argument("archive", nargs="?", help="the file to write (default: the project's title + .lodovico)")
    sp.set_defaults(func=cmd_pack)

    sp = common(sub.add_parser("unpack", aliases=["open"],
                               help="open a .lodovico file (or an older .zip pack) as a new project folder"))
    sp.add_argument("archive")
    sp.add_argument("dest", nargs="?", help="the new project folder (default: named after the project; never overwritten)")
    sp.add_argument("--accept-damaged", action="store_true",
                    help="open even if the originals do not match their checksums (they are listed)")
    sp.set_defaults(func=cmd_unpack)

    sp = common(sub.add_parser("inspect", help="say what a .lodovico file holds, without opening it"))
    sp.add_argument("archive")
    sp.set_defaults(func=cmd_inspect)

    sp = common(sub.add_parser(
        "install-check",
        help="check that this copy of Lodovico installed properly (libraries and bundled files)"))
    sp.set_defaults(func=cmd_install_check)

    sp = common(sub.add_parser("export-mscz",
                               help="export a page reading as a MuseScore 3 file (.mscz)",
                               description="Write a MuseScore 3.02 score (.mscz, as 3.6.2 saves it) from the "
                                           "current reading of one page or of the whole project: one staff, "
                                           "with clef, time and key signatures, notes and rests."))
    sp.add_argument("project")
    sp.add_argument("out", help="the .mscz file to write (never overwritten)")
    sp.add_argument("--page", help="one page (e.g. p-0001); default: every page, in order, as one staff")
    sp.add_argument("--piece", help="only this piece (its name, or an id such as pc-0001)")
    sp.add_argument("--working", action="store_true", help="only the working set")
    sp.add_argument("--title", default="", help="title on the score (default: the project's title)")
    sp.add_argument("--label", default="Voice", help="the staff name (default: Voice)")
    sp.set_defaults(func=cmd_export_mscz)

    sp = common(sub.add_parser("export-ly",
                               help="export a page reading as a LilyPond file (.ly)",
                               description="Write a LilyPond 2.26 file from the current reading of one page "
                                           "or of the whole project: one mensural staff, with the original "
                                           "note values, relative pitches and the printed signs."))
    sp.add_argument("project")
    sp.add_argument("out", help="the .ly file to write (never overwritten)")
    sp.add_argument("--page", help="one page (e.g. p-0001); default: every page, in order, as one staff")
    sp.add_argument("--piece", help="only this piece (its name, or an id such as pc-0001)")
    sp.add_argument("--working", action="store_true", help="only the working set")
    sp.add_argument("--staff", type=int, help="one staff of the chosen page (1 = the top staff)")
    sp.add_argument("--title", default="", help="title in the file comment (default: the project's title)")
    sp.add_argument("--label", default="", help="voice name in the file comment (default: the project's part name)")
    sp.add_argument("--no-breaks", action="store_true", help="leave out the separate line-break variable")
    sp.add_argument("--template", help="saved template name or id (default: the active preset)")
    sp.set_defaults(func=cmd_export_ly)

    sp = common(sub.add_parser("export-staves",
                               help="export verified public-domain staves as a training zip",
                               description="Write the checked staves of one project as strip pictures "
                                           "and labels the whole-staff reader can train on. Only pages "
                                           "whose source licence is PDM-1.0 or CC0-1.0 are included."))
    sp.add_argument("project")
    sp.add_argument("--out", required=True, help="the zip file to write (never overwritten)")
    sp.set_defaults(func=cmd_export_staves)

    sp = common(sub.add_parser("ly-templates", help="list saved LilyPond export templates"))
    sp.add_argument("action", nargs="?", default="list", choices=["list"], help="list the saved templates")
    sp.set_defaults(func=cmd_ly_templates)

    sp = sub.add_parser("update", help="TEMPORARY: check for or install a newer Lodovico from GitHub")
    sp.add_argument("--check", action="store_true", help="only say whether a newer version is available")
    sp.set_defaults(func=cmd_update)

    sp = sub.add_parser("serve", help="start the Lodovico screens in your web browser (this computer only)")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--open", action="store_true", help="open the web browser automatically")
    sp.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    logfile = configure()
    debug = "--debug" in (argv if argv is not None else sys.argv[1:])
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        if not getattr(args, "command", None):
            parser.print_help()
            return E.ExitCode.USAGE
        log.info("command: %s", args.command)
        return int(args.func(args))
    except SystemExit as e:  # --help / --version
        return int(e.code or 0) if isinstance(e.code, int) else 0
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return E.ExitCode.INTERRUPTED
    except E.LodovicoError as e:
        log.info("error %s: %s | %s", type(e).__name__, e.message, e.detail)
        print(f"Error: {e.message}", file=sys.stderr)
        if e.hint:
            print(f"       {e.hint}", file=sys.stderr)
        if debug and e.detail:
            print(f"[debug] {e.detail}", file=sys.stderr)
        return e.exit_code
    except Exception as e:  # noqa: BLE001
        log.exception("unexpected error")
        print("Error: something unexpected went wrong. Saves are all-or-nothing, so your project is safe.",
              file=sys.stderr)
        print(f"       Technical details were saved to the log: {logfile or 'unavailable'}", file=sys.stderr)
        if debug:
            import traceback
            traceback.print_exc()
        return E.ExitCode.UNEXPECTED


def entry() -> None:  # console_scripts entry point
    try:
        code = main()
    except BaseException:  # pragma: no cover - absolute last resort
        code = E.ExitCode.UNEXPECTED
    try:
        sys.stdout.flush()
    except Exception:  # noqa: BLE001 - e.g. broken pipe when piped to `head`
        pass
    os._exit(code) if os.environ.get("LODOVICO_FAST_EXIT") else sys.exit(code)


if __name__ == "__main__":
    entry()

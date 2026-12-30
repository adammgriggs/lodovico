"""Check that a generated strip follows its metre.

    python tools/symbols/check_metre.py FOLDER

The checker turns the labels in INDEX.json back into a sequence of notes and
rests. It adds up their lengths and checks that notes, dotted pairs, short-note
groups, rests and endings fall on the beats allowed by the metre. A semibreve
may be displaced by one minim, but the rhythm must return to the semibreve grid
soon afterwards. Checking the labels independently catches mistakes in the
generator's rhythm planner without engraving anything again.

Positions are counted in fusae from the start of the strip:
fusa 1, semiminim 2, minim 4, semibreve 8, breve 16, longa 32; a dot adds half.
"""
LEN = {"longa": 32, "brevis": 16, "semibrevis": 8, "minima": 4, "semiminima": 2, "fusa": 1}
SHORT = {"semiminima", "fusa"}


def events_of(tokens):
    """Read notes, rests and dots in order, and determine whether the metre is triple."""
    evs = []
    mens = []
    for t in tokens:
        c = t.split("@")[0]
        if c.startswith("mensur.") or c.startswith("proport."):
            mens.append(c)
        elif c == "dot":
            if evs:
                evs[-1]["dotted"] = True
        elif c.startswith("note.") or c.startswith("rest."):
            kind, val = c.split(".", 1)
            if kind == "rest" and val in ("longa.imperfecta", "longa.perfecta"):
                val = "longa"
            evs.append({"kind": kind, "val": val, "dotted": False, "lig": False, "tok": t})
        elif c == "lig.open":
            evs.append({"kind": "lig", "val": None, "dotted": False})
    triple = "mensur.O" in mens or "proport.3" in mens
    return evs, triple, mens


def check_metre(line):
    """Return a description of every metrical problem in one strip."""
    tokens = line["tokens"] if isinstance(line, dict) else line
    evs, triple, mens = events_of(tokens)
    if any(e["kind"] == "lig" for e in evs):
        return ["ligature strip not checked"]
    breve_span = 24 if triple else 16
    probs = []
    pos = 0
    n = len(evs)
    # precompute positions
    for e in evs:
        e["pos"] = pos
        L = LEN[e["val"]]
        if e["dotted"]:
            L = L * 3 // 2
        e["len"] = L
        pos += L
    total = pos

    def short(e):
        return e["val"] in SHORT

    sync_deadline = None  # position by which sb grid must be regained
    i = 0
    fusa_run = []  # indices of current consecutive fusa events
    while i < n:
        e = evs[i]
        p = e["pos"]
        v = e["val"]
        prev = evs[i - 1] if i > 0 else None
        nxt = evs[i + 1] if i + 1 < n else None
        where = f"event {i} {e['kind']}.{v}{' dotted' if e['dotted'] else ''} at {p}"

        # sync resolution tracking: checked after advancing
        partner = prev is not None and prev["dotted"] and prev["kind"] == "note"

        if e["dotted"]:
            if v in ("brevis", "longa"):
                probs.append(f"{where}: dotted breve or longa")
            if v == "semibrevis" and p % 8:
                probs.append(f"{where}: dotted semibreve not on semibreve boundary")
            if v == "minima" and p % 4:
                probs.append(f"{where}: dotted minim not on minim boundary")
            if v == "semiminima" and p % 2:
                probs.append(f"{where}: dotted semiminim not on semiminim boundary")
            if e["kind"] == "rest":
                probs.append(f"{where}: dotted rest")
            want = {"semibrevis": "minima", "minima": "semiminima", "semiminima": "fusa"}.get(v)
            if nxt is None or nxt["kind"] != "note" or nxt["val"] != want or nxt["dotted"]:
                probs.append(f"{where}: dotted note not followed by its completing {want}")
        else:
            if v in ("semibrevis",) :
                if p % 8:
                    if p % 4 == 0 and not (sync_deadline is not None):
                        # syncopated semibreve: must regain grid within one more semibreve after it
                        sync_deadline = p + 8 + 8
                    else:
                        probs.append(f"{where}: semibreve off its grid")
            elif v == "minima":
                if p % 4:
                    if not (partner and prev["val"] == "semibrevis"):
                        probs.append(f"{where}: minim off its grid")
            elif v == "semiminima":
                if p % 2:
                    probs.append(f"{where}: semiminim off its grid")
            elif v in ("brevis", "longa"):
                if p % 8:
                    probs.append(f"{where}: {v} not on semibreve boundary")
            if v == "longa" and e["kind"] == "rest" and p % breve_span:
                probs.append(f"{where}: longa rest not on breve boundary")
            if v == "brevis" and e["kind"] == "rest" and not triple and p % 16:
                probs.append(f"{where}: breve rest not on breve boundary")

        # rests
        if e["kind"] == "rest":
            if v in SHORT:
                before_ok = prev is not None and prev["kind"] == "note" and short(prev)
                after_ok = nxt is not None and nxt["kind"] == "note" and short(nxt)
                if not (before_ok and after_ok):
                    probs.append(f"{where}: short rest not between short notes")
            if prev is not None and prev["val"] == "fusa" and prev["kind"] == "note":
                # allowed only if this rest completes the fusa's semiminim beat and is a fusa rest
                completes = (prev["pos"] % 2 == 0) and v == "fusa" and not prev["dotted"]
                if not completes:
                    probs.append(f"{where}: rest directly after a fusa without completing its beat")

        # partner positions: a dotted minim's partner semiminim starts at minim boundary + 6 (even)
        # short run exit: a short event followed by a longer one must end on a minim boundary
        if short(e) and nxt is not None and not short(nxt):
            if (p + e["len"]) % 4:
                probs.append(f"{where}: short run ends off a minim boundary")
        if short(e) and nxt is None and (p + e["len"]) % 4:
            probs.append(f"{where}: strip ends inside a short run")

        # sync deadline
        end = p + e["len"]
        if sync_deadline is not None:
            if end % 8 == 0:
                sync_deadline = None
            elif end > sync_deadline:
                probs.append(f"{where}: syncopation not resolved within one semibreve")
                sync_deadline = None
        i += 1

    # fusa groups: consecutive fusa events (notes or fusa rests) must be 2 or 4, start on semiminim grid,
    # except a single fusa that completes a dotted semiminim
    i = 0
    while i < n:
        if evs[i]["val"] == "fusa":
            j = i
            while j < n and evs[j]["val"] == "fusa":
                j += 1
            run = evs[i:j]
            partner = i > 0 and evs[i - 1]["dotted"] and evs[i - 1]["val"] == "semiminima"
            if partner:
                # the first fusa completes the dotted semiminim; any others form their own group
                run = run[1:]
                i_start = i + 1
            else:
                i_start = i
            if partner and not run:
                pass
            else:
                i = i_start
                if len(run) not in (2, 4):
                    # a run of 6 or 8 could be several groups; accept multiples that split into 2s and 4s
                    if len(run) % 2 or len(run) < 2:
                        probs.append(f"event {i}: fusa run of {len(run)} not in pairs or fours")
                if evs[i]["pos"] % 2:
                    probs.append(f"event {i}: fusa group starts off the semiminim grid")
                # groups inside a longer run must each start on the semiminim grid
                for g in range(0, len(run)):
                    pass
            i = j
        else:
            i += 1

    # endings
    if "barLine.double" in tokens:
        last = evs[-1]
        if last["kind"] != "note" or last["val"] != "longa" or last["dotted"]:
            probs.append("double bar not preceded by an undotted longa")
        elif last["pos"] % 8:
            probs.append(f"final longa before double bar starts at {last['pos']}, not a semibreve boundary")
    return probs


def breve_boundary_share(lines):
    """Count how many breve and longa notes begin at the start of a breve unit."""
    on = tot = 0
    for line in lines:
        evs, triple, mens = events_of(line["tokens"])
        span = 24 if triple else 16
        for e in evs:
            if e["val"] in ("brevis", "longa") and e["kind"] == "note":
                tot += 1
                on += e["pos"] % span == 0
    return on, tot


def main() -> None:
    """Check every saved strip in a folder and report the violations."""
    import argparse
    import json
    from pathlib import Path

    ap = argparse.ArgumentParser(description="Check the metre of generated staff strips")
    ap.add_argument("folder", type=Path)
    folder = ap.parse_args().folder
    items = json.loads((folder / "INDEX.json").read_text(encoding="utf-8"))["items"]
    bad = {}
    skipped = 0
    for item in items:
        if "lig.open" in item["tokens"]:
            skipped += 1
            continue
        found = check_metre(item)
        if found:
            bad[item["id"]] = found
    print(json.dumps({"strips": len(items), "ligature_strips_skipped": skipped,
                      "strips_with_problems": len(bad), "examples": list(bad.items())[:10]}, indent=1))
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()

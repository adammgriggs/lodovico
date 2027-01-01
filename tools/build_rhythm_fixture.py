"""Build tests/fixtures/rhythm/apel_cases_late16.json from the private schematic cases.

Pass the cases file as the first argument, or set LODOVICO_PRIVATE_FIXTURES and keep
test_cases.json under apel-rules/ in that folder. Nothing from apel-rules/src/ is used.
"""
import json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from lodovico.rhythm import read_voice
# the project author's own test cases (never anything from apel-rules/src/)
if len(sys.argv) > 1:
    SRC = sys.argv[1]
else:
    private = os.environ.get("LODOVICO_PRIVATE_FIXTURES")
    SRC = str(Path(private) / "apel-rules" / "test_cases.json") if private else ""
if not SRC or not Path(SRC).is_file():
    sys.exit("Set LODOVICO_PRIVATE_FIXTURES or pass the private cases file. Nothing was written.")
src = json.load(open(SRC))
DEV = {
 "ALT-01": ("late16_reading", ["4", "2", "2", "4"], {"bssb": "alteration"},
            "late16 reads B S S B as imperfection (late practice, Apel pp. 113-115, 136) and flags the choice; with bssb=alteration it gives Apel's reading."),
 "ALT-07": ("late16_reading", ["4", "2", "2", "4"], {"bssb": "alteration"},
            "As ALT-01: B S S B read as imperfection under late16, flagged; bssb=alteration gives Apel's reading."),
 "ALT-09": ("late16_reading", ["6", "2", "2", "2", "2", "2", "2", "6"], None,
            "Apel prefers 1|3|2 with alteration 'but not to the entire exclusion' of 3+3 (p. 115). Without alteration (late practice) 3+3 is the reading."),
 "SRC-02": ("late16_reading", ["4", "2", "2", "4"], None,
            "Identical symbols to COL-09. Whether the blackening is a misprint (De radice Jesse, p. 172) cannot be decided from one voice's symbols; late16 reads it as coloration."),
}
cases = []
counts = {}
for c in src['cases']:
    r = read_voice(c['input'], c['mensuration'], open_end=not c.get('complete_perfections'))
    got = [None if v is None else str(v) for v in r.minims]
    codes = sorted({f.code for f in r.flags})
    exp = c['expected']['minims']
    snd = c['expected'].get('sounding_minims_integer_valor')
    gs = [None if e['sounding'] is None else str(e['sounding']) for e in r.entries]
    if c['id'] in DEV:
        kind, vals, sett, why = DEV[c['id']]
        assert got == vals, (c['id'], got)
        late = {"expect": kind, "minims": vals, "why": why}
        if sett:
            late["with_settings"] = sett
            r2 = read_voice(c['input'], c['mensuration'], settings=sett, open_end=not c.get('complete_perfections'))
            assert [None if v is None else str(v) for v in r2.minims] == exp, (c['id'], 'settings')
        if "CHOICE" in codes:
            late["flags"] = ["CHOICE"]
    elif got == exp and (snd is None or gs == snd):
        late = {"expect": "match"}
        fl = sorted({f.code for f in r.flags if f.severity != "note"})
        if fl:
            late["flags"] = fl
    elif "OUT_OF_PROFILE" in codes or "PROFILE_STUB" in codes:
        late = {"expect": "review", "why": "outside the late16 profile: flagged for review, not read"}
    else:
        raise SystemExit(f"unexpected: {c['id']} {got} {exp} {gs} {snd} {codes}")
    counts[late['expect']] = counts.get(late['expect'], 0) + 1
    cases.append({**c, "late16": late})
out = {"about": "Duration test cases after Willi Apel, The Notation of Polyphonic Music 900-1600 (Part II, white "
       "mensural notation). Lodovico's own schematic encodings with printed-page references; no figures or text "
       "are reproduced. 'late16' says what the late16 profile must do with each case: 'match' Apel's expected "
       "values, give a documented 'late16_reading' (with the setting that restores Apel's reading, if any), "
       "or flag it for 'review' without reading it.",
       "schema": src['schema'], "counts": counts, "cases": cases}
json.dump(out, open(ROOT / 'tests/fixtures/rhythm/apel_cases_late16.json', 'w'), indent=1, ensure_ascii=False)
print(counts)

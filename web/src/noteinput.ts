// Keyboard note entry. Letters choose a pitch, number keys a mensural value.
// Every change is a reading correction (the page was misread), and undo puts it back.
import type { Region } from "./api";
import { noteHead } from "./noteplace";
import { boxAround, hasPosition, isTimeSign, TIME_SIGNS } from "./palette";
import { alterName, chooseSpelling, midiOf, nextSpelling, type Spelling } from "./midi";
import { addSymbol, correctSymbol, deleteRegion, pageRegions, stepPitch, toggleDot } from "./project";
import { nearestLine, placeAt, staffAt, yForPos, type StaffHit } from "./snap";
import { getState, setState, showError, toast } from "./store";
import { grouped } from "./undo";

const LETTERS = "cdefgab";
const POS_MIN = -12;
const POS_MAX = 20;
const CLEF_PITCH: Record<string, { letter: string; oct: number }> = {
  C: { letter: "c", oct: 4 }, F: { letter: "f", oct: 3 }, G: { letter: "g", oct: 4 },
};
const ACC_CLASS: Record<string, string> = { s: "accid.sharp", f: "accid.flat", n: "accid.natural", ss: "accid.dblsharp", ff: "accid.dblflat" };
const ACC_ALTER: Record<string, number> = { "accid.sharp": 1, "accid.flat": -1, "accid.natural": 0, "accid.dblsharp": 2, "accid.dblflat": -2 };

export const DURATIONS: { id: string; label: string }[] = [
  { id: "semifusa", label: "semifusa" },
  { id: "fusa", label: "fusa" },
  { id: "semiminima", label: "semiminim" },
  { id: "minima", label: "minim" },
  { id: "semibrevis", label: "semibreve" },
  { id: "brevis", label: "breve" },
  { id: "longa", label: "longa" },
  { id: "maxima", label: "maxima" },
];

export function durationLabel(id: string): string {
  return DURATIONS.find((d) => d.id === id)?.label || "semiminim";
}

let layoutNow: { staves?: unknown } | null = null;
export function setNoteLayout(layout: { staves?: unknown } | null) {
  layoutNow = layout;
}

let chain: Promise<void> = Promise.resolve();
function enqueue(fn: () => Promise<void>) {
  chain = chain.then(fn, fn).then(() => undefined, (e) => {
    showError(e);
  });
}

type Pitch = { letter: string; oct: number };
type Clef = { shape: string; pos: number };

function fromD(d: number): Pitch {
  return { letter: LETTERS[((d % 7) + 7) % 7], oct: Math.floor(d / 7) };
}

function diatonic(p: Pitch): number {
  return p.oct * 7 + LETTERS.indexOf(p.letter);
}

export function nearestPitch(letter: string, ref: Pitch): Pitch {
  const li = LETTERS.indexOf(letter);
  const base = diatonic(ref);
  let best = { oct: ref.oct, dist: 99, delta: 0 };
  for (let oct = ref.oct - 1; oct <= ref.oct + 1; oct++) {
    const delta = oct * 7 + li - base;
    const dist = Math.abs(delta);
    if (dist < best.dist || (dist === best.dist && delta > best.delta)) best = { oct, dist, delta };
  }
  return { letter, oct: best.oct };
}

function pitchFromPos(pos: number, clef: Clef): Pitch | null {
  const ref = CLEF_PITCH[clef.shape];
  if (!ref) return null;
  return fromD(diatonic(ref) + (pos - clef.pos));
}

function posForPitch(p: Pitch, clef: Clef): number | null {
  const ref = CLEF_PITCH[clef.shape];
  if (!ref || LETTERS.indexOf(p.letter) < 0) return null;
  return diatonic(p) - diatonic(ref) + clef.pos;
}

function regions(): Region[] {
  return pageRegions(getState().pageId).filter((r) => r.kind === "symbol");
}

function selected(): Region | null {
  const id = getState().regionId;
  return id ? regions().find((r) => r.id === id) || null : null;
}

function centre(r: Region) {
  return { x: r.x + r.w / 2, y: r.y + r.h / 2 };
}

function onStaff(r: Region): number | null {
  try {
    const c = centre(r);
    return staffAt(layoutNow, c.x, c.y)?.index ?? null;
  } catch {
    return null;
  }
}

function clefOf(r: Region): Clef | null {
  const cls = r.cls || "";
  if (!cls.startsWith("clef.")) return null;
  const shape = cls.slice(5);
  if (!CLEF_PITCH[shape]) return null;
  if (typeof r.pos === "number") return { shape, pos: nearestLine(r.pos) };
  try {
    const c = centre(r);
    const st = staffAt(layoutNow, c.x, c.y);
    if (!st) return null;
    return { shape, pos: nearestLine(st.pos) };
  } catch {
    return null;
  }
}

function activeClef(staffIndex: number | null, x: number): Clef | null {
  const found: { clef: Clef; staff: number; x: number }[] = [];
  for (const r of regions()) {
    const clef = clefOf(r);
    if (!clef) continue;
    const staff = onStaff(r);
    if (staff == null) continue;
    found.push({ clef, staff, x: centre(r).x });
  }
  if (!found.length) return null;
  if (staffIndex != null) {
    const before = found.filter((f) => f.staff === staffIndex && f.x <= x + 1).sort((a, b) => a.x - b.x);
    if (before.length) return before[before.length - 1].clef;
    const earlier = found.filter((f) => f.staff < staffIndex).sort((a, b) => a.staff - b.staff || a.x - b.x);
    if (earlier.length) return earlier[earlier.length - 1].clef;
  }
  found.sort((a, b) => a.staff - b.staff || a.x - b.x);
  return found[0].clef;
}

function previousNote(staffIndex: number | null, x: number, exclude: string | null): Region | null {
  const notes = regions().filter((r) => r.id !== exclude && ((r.cls || "").startsWith("note.") || r.cls === "custos"));
  const located = notes.map((r) => ({ r, staff: onStaff(r), x: centre(r).x })).filter((o) => o.staff != null);
  if (staffIndex != null) {
    const same = located.filter((o) => o.staff === staffIndex && o.x < x - 0.5).sort((a, b) => b.x - a.x);
    if (same.length) return same[0].r;
    const earlier = located.filter((o) => (o.staff as number) < staffIndex).sort((a, b) => (b.staff as number) - (a.staff as number) || b.x - a.x);
    if (earlier.length) return earlier[0].r;
  }
  const any = located.filter((o) => o.x < x - 0.5).sort((a, b) => b.x - a.x);
  return any[0]?.r || null;
}

function pitchOf(r: Region, clef: Clef | null): Pitch | null {
  if (clef && typeof r.pos === "number") return pitchFromPos(r.pos, clef);
  const rd = getState().reading?.symbols[r.id];
  if (rd?.pname && typeof rd.oct === "number") return { letter: rd.pname, oct: rd.oct };
  return null;
}

function referencePitch(staffIndex: number | null, x: number, exclude: string | null, clef: Clef | null): Pitch | null {
  const prev = previousNote(staffIndex, x, exclude);
  const fromPrev = prev ? pitchOf(prev, clef) : null;
  if (fromPrev) return fromPrev;
  const sel = exclude ? regions().find((r) => r.id === exclude) : null;
  const own = sel ? pitchOf(sel, clef) : null;
  if (own) return own;
  if (getState().noteRef) return getState().noteRef;
  return clef ? { ...CLEF_PITCH[clef.shape] } : null;
}

function restClass(dur: string): string | null {
  if (dur === "semifusa") return null;
  if (dur === "longa") return "rest.longa.imperfecta";
  return `rest.${dur}`;
}

function pageBox(): { width: number; height: number } | null {
  const s = getState();
  const p = s.project?.pages.find((x) => x.id === s.pageId);
  return p ? { width: p.width, height: p.height } : null;
}

function clampBox(box: [number, number, number, number]): [number, number, number, number] {
  const page = pageBox();
  let [x, y, w, h] = box;
  w = Math.max(2, Math.round(w));
  h = Math.max(2, Math.round(h));
  if (!page) return [Math.max(0, Math.round(x)), Math.max(0, Math.round(y)), w, h];
  w = Math.min(w, page.width);
  h = Math.min(h, page.height);
  x = Math.max(0, Math.min(page.width - w, Math.round(x)));
  y = Math.max(0, Math.min(page.height - h, Math.round(y)));
  return [x, y, w, h];
}

type Spot = { x: number; y: number; pos: number; space: number; st: StaffHit };

function staffNear(x: number, y: number): StaffHit | null {
  try {
    return staffAt(layoutNow, x, y);
  } catch {
    return null;
  }
}

/** Where the next inserted sign goes: just after the cursor, on that staff. */
export function cursorSpot(): { x: number; top: number; bottom: number } | null {
  const spot = anchorSpot();
  if (!spot) return null;
  const top = yForPos(spot.st, 8);
  const bottom = yForPos(spot.st, 0);
  return { x: spot.x, top: Math.min(top, bottom), bottom: Math.max(top, bottom) };
}

function anchorRegion(): Region | null {
  const regs = regions();
  const after = getState().noteAfter;
  if (after) {
    const r = regs.find((x) => x.id === after);
    if (r) return r;
  }
  const sel = selected();
  if (sel) return sel;
  const sorted = regs.map((r) => ({ r, x: centre(r).x })).sort((a, b) => a.x - b.x);
  return sorted.length ? sorted[sorted.length - 1].r : null;
}

function anchorSpot(): Spot | null {
  const prev = anchorRegion();
  if (prev) {
    const c = centre(prev);
    const st = staffNear(c.x, c.y);
    if (!st) return null;
    const raw = prev.x + prev.w + 0.8 * st.space;
    let x = raw;
    try {
      const placed = placeAt("note.minima", raw, c.y, layoutNow, regions(), {});
      if (placed.st) x = placed.x;
    } catch { /* the raw spot is still usable */ }
    return { x, y: c.y, pos: st.pos, space: st.space, st };
  }
  const st = staffNear(layoutStaffX(), layoutStaffY());
  if (!st) return null;
  return { x: st.x0 + 2 * st.space, y: yForPos(st, 4), pos: 4, space: st.space, st };
}

function layoutStaffX(): number {
  const staves = (layoutNow && Array.isArray(layoutNow.staves)) ? layoutNow.staves as { x0?: number }[] : [];
  const x0 = staves.find((s) => typeof s?.x0 === "number")?.x0;
  return typeof x0 === "number" ? x0 + 40 : 80;
}

function layoutStaffY(): number {
  return 100;
}

function nextEvent(current: Region): Region | null {
  const staff = onStaff(current);
  const x = centre(current).x;
  const later = regions()
    .filter((r) => r.id !== current.id && ((r.cls || "").startsWith("note.") || (r.cls || "").startsWith("rest.")))
    .map((r) => ({ r, staff: onStaff(r), x: centre(r).x }))
    .filter((o) => (staff == null || o.staff === staff) && o.x > x + 0.5)
    .sort((a, b) => a.x - b.x);
  return later[0]?.r || null;
}

function advance(current: Region) {
  const next = nextEvent(current);
  if (next) setState({ regionId: next.id, noteAfter: current.id, followSymbol: true });
  else setState({ regionId: null, noteAfter: current.id, followSymbol: true });
}

function remember(p: Pitch | null) {
  if (p) setState({ noteRef: p });
}

export function toggleNoteInput() {
  const next = !getState().noteInput;
  setState({ noteInput: next, noteAcc: next ? getState().noteAcc : "", tool: next ? "select" : getState().tool });
}

export function leaveNoteInput(): boolean {
  if (!getState().noteInput) return false;
  setState({ noteInput: false, noteAcc: "" });
  return true;
}

export function setDuration(id: string) {
  if (!DURATIONS.some((d) => d.id === id)) return;
  setState({ noteDur: id });
  const sel = selected();
  if (!sel) return;
  const cls = sel.cls || "";
  if (cls.startsWith("note.")) {
    const coloured = cls.endsWith(".colored") || getState().noteColored;
    const next = coloured && !id.endsWith("semiminima") && !id.endsWith("fusa") && !id.endsWith("semifusa")
      ? `note.${id}.colored` : `note.${id}`;
    if (cls !== next) correctSymbol(sel, { cls: next }, "duration");
  } else if (cls.startsWith("rest.")) {
    const rest = restClass(id);
    if (!rest) {
      toast("There is no semifusa rest.", "The shortest rest is a fusa.", "info");
      return;
    }
    if (cls !== rest) correctSymbol(sel, { cls: rest }, "duration");
  }
}

export function toggleDotKey() {
  enqueue(() => toggleDotNow());
}

async function toggleDotNow() {
  const sel = selected();
  const afterId = getState().noteAfter;
  const after = afterId ? regions().find((x) => x.id === afterId) : null;
  const target = sel && (sel.cls || "").startsWith("note.") ? sel
    : after && (after.cls || "").startsWith("note.") ? after : null;
  if (!target) {
    setState({ noteDot: !getState().noteDot });
    return;
  }
  const keep = sel?.id === target.id;
  const st = staffNear(centre(target).x, centre(target).y);
  const space = st?.space ?? Math.max(6, Math.min(target.w, target.h));
  const had = regions().some((r) => r.cls === "dot" && r.x >= target.x + target.w - 0.3 * space && r.x <= target.x + target.w + 1.6 * space);
  await toggleDot(target, space, centre(target).y);
  // "." must not drop the note. A dot added while a note is selected leaves that note selected.
  if (keep) setState({ noteDot: !had, regionId: target.id });
  else setState({ noteDot: !had, regionId: null, noteAfter: target.id });
}

export function toggleAccidental(which: "s" | "f" | "n") {
  enqueue(() => toggleAccidentalNow(which));
}

function headFor(note: Region, st: StaffHit | null) {
  const rd = getState().reading?.symbols[note.id];
  return noteHead(note, rd, st ? st.pos : null, (pos) => (st ? yForPos(st, pos) : centre(note).y));
}

async function toggleAccidentalNow(which: "s" | "f" | "n") {
  const sel = selected();
  if (!sel || !(sel.cls || "").startsWith("note.")) {
    setState({ noteAcc: getState().noteAcc === which ? "" : which });
    return;
  }
  const cls = ACC_CLASS[which];
  const st = staffNear(centre(sel).x, centre(sel).y);
  const space = st?.space ?? 20;
  const head = headFor(sel, st);
  const existing = leadingAccidental(sel, space, head.y);
  if (existing && existing.cls === cls) {
    await deleteRegion(existing, "remove accidental");
    return;
  }
  const pos = head.pos;
  if (existing) {
    correctSymbol(existing, { cls, pos }, "accidental");
    return;
  }
  const pageId = getState().pageId;
  if (!pageId) return;
  const box = clampBox(boxAround(cls, sel.x - 0.55 * space, head.y, space));
  await addSymbol(pageId, box, cls, pos, "user-click", false);
}

function leadingAccidental(note: Region, space: number, headY?: number): Region | undefined {
  const cy = headY ?? centre(note).y;
  let best: Region | undefined;
  let bestRight = -Infinity;
  for (const r of regions()) {
    if (!(r.cls || "").startsWith("accid.")) continue;
    const right = r.x + r.w;
    if (right > note.x + 0.35 * space || note.x - right > 4 * space) continue;
    if (Math.abs(centre(r).y - cy) > 2.4 * space) continue;
    if (right > bestRight) {
      best = r;
      bestRight = right;
    }
  }
  return best;
}

export function enterRest() {
  enqueue(() => enterRestNow());
}

async function enterRestNow() {
  const dur = getState().noteDur;
  let cls = restClass(dur);
  if (!cls) {
    toast("There is no semifusa rest. A fusa rest was entered instead.", "", "info");
    cls = "rest.fusa";
  }
  const sel = selected();
  if (sel && ((sel.cls || "").startsWith("note.") || (sel.cls || "").startsWith("rest."))) {
    if (sel.cls !== cls) correctSymbol(sel, { cls }, "rest");
    advance(sel);
    return;
  }
  await insertAt(cls, 4, null);
}

export function enterLetter(letter: string) {
  const L = letter.toLowerCase();
  if (!LETTERS.includes(L)) return;
  enqueue(() => enterLetterNow(L));
}

async function enterLetterNow(letter: string) {
  const sel = selected();
  const pitched = sel && ((sel.cls || "").startsWith("note.") || sel.cls === "custos");
  if (pitched && sel) {
    const staff = onStaff(sel);
    const clef = activeClef(staff, centre(sel).x);
    if (!clef) {
      toast("Add a clef on this staff first, so a letter has a pitch.", "", "info");
      return;
    }
    const ref = referencePitch(staff, centre(sel).x, sel.id, clef);
    if (!ref) return;
    const target = nearestPitch(letter, ref);
    const pos = posForPitch(target, clef);
    if (pos == null || pos < POS_MIN || pos > POS_MAX) {
      toast("That pitch is too far above or below the staff.", "", "info");
      return;
    }
    const st = staffNear(centre(sel).x, centre(sel).y);
    const patch: { pos: number; box?: [number, number, number, number] } = { pos };
    if (st) {
      const top = Math.round(yForPos(st, pos) - sel.h / 2);
      patch.box = clampBox([sel.x, top, sel.w, sel.h]);
    }
    const acc = getState().noteAcc;
    correctSymbol(sel, patch, "re-pitch");
    if (acc) {
      setState({ noteAcc: "" });
      await applyAccidental(sel, acc, pos, st);
    }
    remember(target);
    advance(sel);
    return;
  }
  const spot = anchorSpot();
  if (!spot) {
    toast("Find the staves first, then enter the note.", "", "info");
    return;
  }
  const clef = activeClef(spot.st.index, spot.x);
  if (!clef) {
    toast("Add a clef on this staff first, so a letter has a pitch.", "", "info");
    return;
  }
  const anchor = anchorRegion();
  const ref = referencePitch(spot.st.index, spot.x, null, clef) || (anchor ? pitchOf(anchor, clef) : null) || { ...CLEF_PITCH[clef.shape] };
  const target = nearestPitch(letter, ref);
  const pos = posForPitch(target, clef);
  if (pos == null || pos < POS_MIN || pos > POS_MAX) {
    toast("That pitch is too far above or below the staff.", "", "info");
    return;
  }
  remember(target);
  const dur = getState().noteDur;
  const coloured = getState().noteColored && !["semiminima", "fusa", "semifusa"].includes(dur);
  await insertAt(coloured ? `note.${dur}.colored` : `note.${dur}`, pos, getState().noteAcc || null);
}

export function toggleColourKey() {
  const next = !getState().noteColored;
  setState({ noteColored: next });
  const sel = selected();
  if (sel && (sel.cls || "").startsWith("note.")) {
    const cls = sel.cls || "";
    const base = cls.endsWith(".colored") ? cls.slice(0, -8) : cls;
    if (["note.semiminima", "note.fusa", "note.semifusa"].includes(base)) return;
    const want = next ? `${base}.colored` : base;
    if (want !== cls) correctSymbol(sel, { cls: want }, "colouration");
  }
}

async function applyAccidental(note: Region, which: "s" | "f" | "n", pos: number, st: StaffHit | null) {
  const space = st?.space ?? 20;
  const y = st ? yForPos(st, pos) : centre(note).y;
  const existing = leadingAccidental(note, space, y);
  const cls = ACC_CLASS[which];
  if (existing && existing.cls === cls) return;
  if (existing) {
    correctSymbol(existing, { cls, pos }, "accidental");
    return;
  }
  const pageId = getState().pageId;
  if (!pageId) return;
  const box = clampBox(boxAround(cls, note.x - 0.55 * space, y, space));
  await addSymbol(pageId, box, cls, pos, "user-click", false);
}

export function cycleMensuration() {
  const cur = getState().noteMens;
  const i = TIME_SIGNS.indexOf(cur);
  const next = TIME_SIGNS[(i + 1) % TIME_SIGNS.length] || "mensur.C.slash";
  setState({ noteMens: next });
}

export function enterMensuration() {
  enqueue(() => enterMensurationNow());
}

async function enterMensurationNow() {
  const palette = getState().paletteCls;
  const cls = isTimeSign(palette) ? palette : (getState().noteMens || "mensur.C.slash");
  setState({ noteMens: cls });
  await insertAt(cls, 4, null);
}

async function insertAt(cls: string, pos: number, acc: "s" | "f" | "n" | null) {
  const pageId = getState().pageId;
  const spot = anchorSpot();
  if (!pageId || !spot) {
    toast("Find the staves first, then enter the note.", "", "info");
    return;
  }
  // The note, a leading accidental and a dot are one action: one undo removes all of them.
  await grouped("add note", async () => {
    const y = yForPos(spot.st, pos);
    if (acc && cls.startsWith("note.")) {
      const ab = clampBox(boxAround(ACC_CLASS[acc], spot.x - 0.7 * spot.space, y, spot.space));
      await addSymbol(pageId, ab, ACC_CLASS[acc], pos, "user-click", false);
      setState({ noteAcc: "" });
    }
    const box = clampBox(boxAround(cls, spot.x, y, spot.space));
    const keepsPos = cls.startsWith("note.") || cls === "custos" || cls.startsWith("accid.") || cls.startsWith("rest.") || isTimeSign(cls);
    const made = await addSymbol(pageId, box, cls, keepsPos ? pos : null, "user-click", false);
    if (!made) return;
    setState({ regionId: null, noteAfter: made.id });
    if (getState().noteDot && cls.startsWith("note.")) {
      await toggleDot(made, spot.space, y);
      setState({ regionId: null, noteAfter: made.id });
    }
  });
}

export function stepSelected(dir: number): boolean {
  const sel = selected();
  if (sel && hasPosition(sel.cls || "")) {
    stepPitch(sel, dir);
    return true;
  }
  if (!getState().noteInput) return false;
  const ref = getState().noteRef;
  if (!ref) return false;
  setState({ noteRef: fromD(diatonic(ref) + dir) });
  return true;
}

export function octaveSelected(dir: number): boolean {
  return stepSelected(dir * 7);
}

function signatureOnStaff(staff: number | null, x: number): Record<string, number> {
  const out: Record<string, number> = {};
  const reading = getState().reading?.symbols || {};
  for (const r of regions()) {
    const rd = reading[r.id];
    if (!rd || rd.role !== "signature" || !rd.pitch) continue;
    if (staff != null && rd.staff !== staff + 1) continue;
    const letter = rd.pitch[0]?.toLowerCase();
    if (!letter) continue;
    out[letter] = ACC_ALTER[r.cls || ""] ?? 0;
  }
  return out;
}

function spellingOf(r: Region): Spelling | null {
  const rd = getState().reading?.symbols[r.id];
  if (rd?.pname && typeof rd.oct === "number") {
    const acc = rd.accid_ges || "";
    const alter = acc === "s" ? 1 : acc === "f" ? -1 : acc === "ss" || acc === "x" ? 2 : acc === "ff" ? -2 : 0;
    return { letter: rd.pname, oct: rd.oct, alter };
  }
  return null;
}

async function writeEditorialAccidental(note: Region, needed: number, signature: number, pos: number, st: StaffHit | null) {
  const space = st?.space ?? 20;
  const y = st ? yForPos(st, pos) : centre(note).y;
  const existing = leadingAccidental(note, space, y);
  const delta = needed - signature;
  const want = delta === 0 ? "" : delta === 1 ? "s" : delta === -1 ? "f" : delta >= 2 ? "ss" : "ff";
  // A printed accidental that would change this correction is left in place but not heeded.
  if (existing && existing.intent !== "emendation") {
    if (want === "" && (ACC_ALTER[existing.cls || ""] ?? 0) === needed) return;
    if (existing.heeded !== false) correctSymbol(existing, { heeded: false }, "MIDI pitch");
  } else if (existing && existing.intent === "emendation") {
    if (!want) {
      await deleteRegion(existing, "remove editorial accidental");
      return;
    }
    const cls = ACC_CLASS[want];
    if (existing.cls !== cls || existing.pos !== pos) correctSymbol(existing, { cls, pos, intent: "emendation" }, "MIDI pitch");
    return;
  }
  if (!want) return;
  const pageId = getState().pageId;
  if (!pageId) return;
  const box = clampBox(boxAround(ACC_CLASS[want], note.x - 0.55 * space, y, space));
  await addSymbol(pageId, box, ACC_CLASS[want], pos, "user-click", false, false, "emendation");
}

async function placeSpelling(note: Region, spelling: Spelling) {
  const staff = onStaff(note);
  const clef = activeClef(staff, centre(note).x);
  if (!clef) {
    toast("Add a clef on this staff first, so a played key has a pitch.", "", "info");
    return;
  }
  const pos = posForPitch({ letter: spelling.letter, oct: spelling.oct }, clef);
  if (pos == null || pos < POS_MIN || pos > POS_MAX) {
    toast("That pitch is too far above or below the staff.", "", "info");
    return;
  }
  const st = staffNear(centre(note).x, centre(note).y);
  const patch: { pos: number; box?: [number, number, number, number] } = { pos };
  if (st) patch.box = clampBox([note.x, Math.round(yForPos(st, pos) - note.h / 2), note.w, note.h]);
  correctSymbol(note, patch, "MIDI pitch");
  const signature = signatureOnStaff(staff, centre(note).x)[spelling.letter] ?? 0;
  await writeEditorialAccidental(note, spelling.alter, signature, pos, st);
  remember({ letter: spelling.letter, oct: spelling.oct });
}

/** A MIDI key sets the selected note, or enters the next note while note input is on. */
export function enterMidi(midi: number) {
  enqueue(() => enterMidiNow(midi));
}

async function enterMidiNow(midi: number) {
  const sel = selected();
  const note = sel && (sel.cls || "").startsWith("note.") ? sel : null;
  if (note) {
    const staff = onStaff(note);
    const prev = previousNote(staff, centre(note).x, note.id);
    const spelling = chooseSpelling(midi, signatureOnStaff(staff, centre(note).x), prev ? spellingOf(prev) : null);
    if (!spelling) return;
    await placeSpelling(note, spelling);
    if (getState().noteInput) advance(note);
    else setState({ regionId: note.id, followSymbol: true });
    return;
  }
  if (!getState().noteInput) {
    toast("Select a note, or turn on note input, before playing a MIDI key.", "", "info");
    return;
  }
  const spot = anchorSpot();
  if (!spot) {
    toast("Find the staves first, then enter the note.", "", "info");
    return;
  }
  const prev = previousNote(spot.st.index, spot.x, null);
  const spelling = chooseSpelling(midi, signatureOnStaff(spot.st.index, spot.x), prev ? spellingOf(prev) : getState().noteRef ? { letter: getState().noteRef!.letter, oct: getState().noteRef!.oct, alter: 0 } : null);
  if (!spelling) return;
  const clef = activeClef(spot.st.index, spot.x);
  if (!clef) {
    toast("Add a clef on this staff first, so a played key has a pitch.", "", "info");
    return;
  }
  const pos = posForPitch({ letter: spelling.letter, oct: spelling.oct }, clef);
  if (pos == null) return;
  const dur = getState().noteDur;
  const coloured = getState().noteColored && !["semiminima", "fusa", "semifusa"].includes(dur);
  await insertAt(coloured ? `note.${dur}.colored` : `note.${dur}`, pos, null);
  const madeId = getState().noteAfter;
  const made = madeId ? regions().find((r) => r.id === madeId) : null;
  if (made) {
    const signature = signatureOnStaff(spot.st.index, spot.x)[spelling.letter] ?? 0;
    await writeEditorialAccidental(made, spelling.alter, signature, pos, spot.st);
  }
  remember({ letter: spelling.letter, oct: spelling.oct });
  setState({ followSymbol: true });
}

/** J: the next spelling of the same sounding pitch. */
export function cycleEnharmonic(): boolean {
  const sel = selected();
  const after = getState().noteAfter ? regions().find((r) => r.id === getState().noteAfter) : null;
  const note = sel && (sel.cls || "").startsWith("note.") ? sel : after && (after.cls || "").startsWith("note.") ? after : null;
  if (!note) return false;
  const cur = spellingOf(note);
  if (!cur) return false;
  const next = nextSpelling(cur);
  if (!next) return false;
  enqueue(() => placeSpelling(note, next).then(() => setState({ regionId: note.id, followSymbol: true })));
  return true;
}

export { midiOf };

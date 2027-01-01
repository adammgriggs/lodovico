// Project actions shared by the panels.
//
// Opening, refreshing, drawing, accepting, correcting, and adding a missed
// symbol all go through here, so every pane uses the same undo steps.
// The right-click menu adds a rest or a clef change with the same addSymbol
// path as a click on the page.
import { api, createProfileCopy, fetchProfiles, selectProjectProfile, type Layout, type Page, type PageReading, type ProfileRecord, type ProjectState, type Region, type Rights } from "./api";
import { hasPosition, stepValue, storesPlace } from "./palette";
import { getState, setState, showError, toast } from "./store";
import { clearHistory, grouped, perform } from "./undo";
import { updateSettings } from "./settings";
import { clampBox } from "./viewer/interaction";
import { moveRestBox, nearestRestPos, staffAt, stepRestPos, validRestPositions } from "./snap";

export const KINDS = ["music", "voice", "piece", "text", "initial", "ignore", "lyrics", "symbol", "ornament", "furniture", "custos", "staff"] as const;
export const KIND_COLOURS: Record<string, string> = {
  music: "#1f77b4", voice: "#2ca02c", piece: "#9467bd", text: "#ff7f0e", initial: "#d62728", ignore: "#7f7f7f",
  lyrics: "#17becf", symbol: "#bcbd22", ornament: "#8c564b", furniture: "#e377c2", custos: "#c71585", staff: "#3949ab",
};

// Vocabulary (symbol classes, licences) from the service, loaded once.
export type Vocabulary = { region_kinds: string[]; symbol_classes: Record<string, { label: string; mei: string }>; licences: Record<string, { name: string; url: string; commercial: boolean | null }> };
let vocab: Vocabulary | null = null;
let vocabWait: Promise<Vocabulary> | null = null;
export function loadVocabulary(): Promise<Vocabulary> {
  if (vocab) return Promise.resolve(vocab);
  vocabWait ??= api<Vocabulary>("GET", "/api/vocabulary").then((v) => (vocab = v)).catch((e) => {
    vocabWait = null;
    throw e;
  });
  return vocabWait;
}
export function vocabulary(): Vocabulary | null {
  return vocab;
}

function firstWorkingPage(p: ProjectState): string | null {
  const working = new Set(p.working || []);
  const hit = working.size ? p.pages.find((x) => working.has(x.id)) : undefined;
  return (hit || p.pages[0])?.id ?? null;
}

function adopt(p: ProjectState, keepSelection = true) {
  const s = getState();
  const kept = keepSelection && s.pageId && p.pages.some((x) => x.id === s.pageId) ? s.pageId : null;
  const pageId = kept || firstWorkingPage(p);
  const regionId = keepSelection && s.regionId && p.regions.some((r) => r.id === s.regionId) ? s.regionId : null;
  setState({ project: p, pageId, regionId });
}

export async function openProject(path: string, create = false, title = ""): Promise<boolean> {
  try {
    const p = await api<ProjectState>("POST", create ? "/api/session/create" : "/api/session/open", create ? { path, title } : { path });
    clearHistory();
    adopt(p, false);
    updateSettings((s) => void (s.lastProject = path));
    document.title = `${p.summary?.title || "Project"} – Lodovico`;
    return true;
  } catch (e) {
    showError(e);
    return false;
  }
}

let refreshing: Promise<void> | null = null;
let again = false;
export function refresh(): Promise<void> {
  const h = getState().project?.handle;
  if (!h) return Promise.resolve();
  if (refreshing) {
    again = true;
    return refreshing;
  }
  refreshing = (async () => {
    try {
      do {
        again = false;
        adopt(await api<ProjectState>("GET", `/api/p/${h}`));
      } while (again);
    } catch (e) {
      showError(e);
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

function handle(): string {
  const h = getState().project?.handle;
  if (!h) throw new Error("No project is open.");
  return h;
}

function replaceRegion(r: Region | null, removeId?: string) {
  setState((s) => {
    if (!s.project) return {};
    let regions = s.project.regions.filter((x) => x.id !== (removeId ?? r?.id));
    if (r) regions = [...regions, r].sort((a, b) => (a.id < b.id ? -1 : 1));
    return { project: { ...s.project, regions } };
  });
}

type Fields = { box: [number, number, number, number]; rotate: number; label: string; kind: string; cls: string; status: string };
const fieldsOf = (r: Region): Fields => ({ box: [r.x, r.y, r.w, r.h], rotate: r.rotate, label: r.label, kind: r.kind, cls: r.cls || "", status: r.status || "confirmed" });
// Everything needed to bring a deleted region back exactly as it was (undo).
const restoreBody = (r: Region) => ({ page: r.page_id, box: [r.x, r.y, r.w, r.h], rotate: r.rotate, label: r.label, kind: r.kind,
  cls: r.cls || "", status: r.status || "confirmed", confidence: r.confidence ?? null, origin: r.origin || "", clip: true, id: r.id,
  pos: r.pos ?? null, heeded: r.heeded ?? null, key_signature: r.key_signature ?? null, stem_up: r.stem_up ?? null, ligature: r.ligature ?? null, edited: r.edited || "", was: r.was || "", intent: r.intent || "",
  clef_change: !!r.clef_change });

export async function createRegion(pageId: string, box: [number, number, number, number], kind: string, rotate = 0, label = "", cls = "") {
  const h = handle();
  let id: string | undefined;
  const cmd = {
    label: "draw region",
    redo: async () => {
      const r = await api<Region>("POST", `/api/p/${h}/regions`, { page: pageId, box, rotate, label, kind, cls: kind === "symbol" ? cls || "other" : "", clip: true, id,
        ...(kind === "symbol" && validRestPositions(cls).length ? { pos: await newRestPos(pageId, box, cls, null) } : {}) });
      id = r.id;
      box = [r.x, r.y, r.w, r.h];
      replaceRegion(r);
      setState({ regionId: r.id });
    },
    undo: async () => {
      if (!id) return;
      await api("DELETE", `/api/p/${h}/regions/${id}`);
      replaceRegion(null, id);
      if (getState().regionId === id) setState({ regionId: null });
    },
  };
  return perform(cmd).catch(showError);
}

export async function changeRegion(before: Region, patch: Partial<Fields>, label = "change region") {
  const h = handle();
  // Only the changed fields are sent, and compared with the region as it is when the
  // change runs (not when it was asked for), so quick successive edits never undo each other.
  const current = () => getState().project?.regions.find((r) => r.id === before.id) || before;
  const keys = Object.keys(patch) as (keyof Fields)[];
  const now = fieldsOf(current());
  if (keys.every((k) => JSON.stringify(now[k]) === JSON.stringify(patch[k]))) return;
  let prev: Partial<Fields> = {};
  const send = async (f: Partial<Fields>) => replaceRegion(await api<Region>("PATCH", `/api/p/${h}/regions/${before.id}`, { ...f, clip: true }));
  return perform({
    label,
    redo: async () => {
      const cur = fieldsOf(current());
      prev = Object.fromEntries(keys.map((k) => [k, cur[k]]));
      await send(patch);
      if ((before.kind === "staff" || before.kind === "music") && patch.box) {
        forgetLayout(before.page_id);
        setState((s) => ({ layoutVersion: s.layoutVersion + 1 }));
      }
    },
    undo: () => send(prev),
  }).catch((e) => {
    showError(e);
    refresh();
  });
}

export async function deleteRegion(r: Region, label = "delete region") {
  const h = handle();
  return perform({
    label,
    redo: async () => {
      await api("DELETE", `/api/p/${h}/regions/${r.id}`);
      replaceRegion(null, r.id);
      if (getState().regionId === r.id) setState({ regionId: null });
    },
    undo: async () => {
      const back = await api<Region>("POST", `/api/p/${h}/regions`, restoreBody(r));
      replaceRegion(back);
    },
  }).catch(showError);
}

// ------------------------------------------------------------ corrections
// Correcting the symbol reading (GAB-10). Every edit is one undo step; undo puts the
// symbol back exactly as it was, provenance included (status, edit time, reader's class).
export type SymbolPatch = { restNudge?: { dx: number; dy: number }; restStep?: number; cls?: string; pos?: number | null; heeded?: boolean | null; key_signature?: boolean | null; stem_up?: boolean | null; ligature?: string | null; step?: number; box?: [number, number, number, number]; intent?: "" | "reading" | "emendation"; clef_change?: boolean };

const symbolState = (r: Region) => ({ kind: r.kind, cls: r.cls || "other", box: [r.x, r.y, r.w, r.h] as [number, number, number, number], pos: r.pos ?? null, heeded: r.heeded ?? null,
  key_signature: r.key_signature ?? null, stem_up: r.stem_up ?? null, ligature: r.ligature ?? null, clef_change: !!r.clef_change,
  restore: { status: r.status || "confirmed", edited: r.edited || "", was: r.was || "", intent: r.intent || "" } });

export async function correctSymbol(r: Region, patch: SymbolPatch, label = "correct symbol") {
  const nextCls = patch.cls ?? r.cls ?? "";
  // Link when this edit leaves an opening clef, including a change of type
  // onto a clef, a move, a free Alt move, a resize, or a step of the line.
  const links = nextCls.startsWith("clef.") && !r.clef_change && patch.clef_change !== true
    && (patch.cls !== undefined || patch.pos !== undefined || patch.box !== undefined || patch.step !== undefined);
  const locks = nextCls === "custos" || nextCls.startsWith("note.") || (r.cls || "") === "custos" || (r.cls || "").startsWith("note.");
  if (!links && !locks) return correctSymbolOne(r, patch, label);
  return grouped(label, async () => {
    await correctSymbolOne(r, patch, label);
    if (links) await linkClefs(r.id);
    if (locks) await lockCustos(r.id);
  });
}

/**
 * The height at which an existing rest is currently drawn. The person's own
 * position wins, then the page reading, then the middle line as a fallback.
 * Reading this value never saves anything.
 */
export function drawnRestPos(r: Region, layout: Layout | null = null): number {
  return restPosition(r, layout) ?? 4;
}

/** Staff lines for an edit the person requested. Returns null if no staves were found. */
async function restLayout(pageId: string): Promise<Layout | null> {
  const page = getState().project?.pages.find((p) => p.id === pageId);
  if (!page) return null;
  try {
    return await loadLayout(page);
  } catch {
    return null;
  }
}

/** Find the displayed rest position, using the box itself when the page reading is unavailable. */
function restPosition(r: Region, layout: Layout | null): number | null {
  if (typeof r.pos === "number" && Number.isFinite(r.pos)) return r.pos;
  const reading = getState().reading;
  const rd = reading?.page === r.page_id ? reading.symbols[r.id] : undefined;
  if (typeof rd?.pos === "number" && Number.isFinite(rd.pos)) return rd.pos;
  const st = staffAt(layout, r.x + r.w / 2, r.y + r.h / 2);
  return st ? st.raw : null;
}

/** Every new rest is recorded on an allowed line. A drawn box without a position is measured from its middle. */
async function newRestPos(pageId: string, box: [number, number, number, number], cls: string, pos: number | null): Promise<number | null> {
  if (!validRestPositions(cls).length) return pos;
  if (pos != null) return nearestRestPos(cls, pos);
  const layout = await restLayout(pageId);
  const st = staffAt(layout, box[0] + box[2] / 2, box[1] + box[3] / 2);
  return st ? nearestRestPos(cls, st.raw) : null;
}

async function correctSymbolOne(r: Region, patch: SymbolPatch, label = "correct symbol") {
  const h = handle();
  const current = () => getState().project?.regions.find((x) => x.id === r.id) || r;
  let before: Region | null = null;
  let after: Region | null = null;
  return perform({
    label,
    redo: async () => {
      before = current();
      // Apply rest placement rules only when the person edits a symbol.
      // Opening a project leaves older saved positions untouched, and undo
      // restores the exact earlier position. Nudge instructions are handled
      // here and are not sent to the server.
      const { restNudge, restStep, ...requested } = patch;
      if (!after && before.kind === "symbol") {
        const targetCls = patch.cls ?? before.cls ?? "";
        const changedClass = patch.cls !== undefined && patch.cls !== before.cls;
        if (validRestPositions(targetCls).length &&
            (restNudge || restStep !== undefined || patch.pos !== undefined || patch.box !== undefined || changedClass)) {
          const layout = await restLayout(before.page_id);
          const now = restPosition(before, layout);
          const original = { x: before.x, y: before.y, w: before.w, h: before.h };
          const page = getState().project?.pages.find((p) => p.id === before!.page_id);
          const follow = (from: number, to: number, dx = 0) => {
            const moved = moveRestBox(targetCls, original, from, dx, 0, layout, to);
            if (moved) {
              const b = page ? clampBox(moved.box, page) : moved.box;
              requested.box = [b.x, b.y, b.w, b.h];
            }
          };
          if (restNudge || restStep !== undefined) {
            const base = now ?? 4;
            const direction = restStep ?? (restNudge && restNudge.dy ? -Math.sign(restNudge.dy) : 0);
            const next = (direction ? stepRestPos(targetCls, base, direction) : nearestRestPos(targetCls, base))!;
            requested.pos = next;
            follow(base, next, restNudge?.dx || 0);
            if (!requested.box && restNudge?.dx) {
              const shifted = { ...original, x: original.x + restNudge.dx };
              const b = page ? clampBox(shifted, page) : shifted;
              requested.box = [b.x, b.y, b.w, b.h];
            }
          } else {
            let base = now;
            if (patch.pos !== undefined && patch.pos !== null) {
              base = patch.pos;
            } else if (patch.box && patch.pos === undefined) {
              // A box edited by resizing or typing its measurements keeps the
              // distance between the box and the drawn rest, then snaps it.
              const b = patch.box;
              const old = staffAt(layout, before.x + before.w / 2, before.y + before.h / 2);
              const st = staffAt(layout, b[0] + b[2] / 2, b[1] + b[3] / 2);
              if (st) base = old && now != null ? now + st.raw - old.raw : st.raw;
            } else if (patch.pos === null) {
              const b = patch.box || [before.x, before.y, before.w, before.h];
              const st = staffAt(layout, b[0] + b[2] / 2, b[1] + b[3] / 2);
              base = st ? st.raw : null;
            }
            if (base != null) {
              const next = nearestRestPos(targetCls, base)!;
              requested.pos = next;
              if (!patch.box && now != null && next !== now) follow(now, next);
            }
          }
        }
      }
      // the first time as asked (a step is relative); a redo puts back the very result
      const body = after ? { cls: after.cls, pos: after.pos ?? null, heeded: after.heeded ?? null, key_signature: after.key_signature ?? null, stem_up: after.stem_up ?? null, ligature: after.ligature ?? null, box: [after.x, after.y, after.w, after.h], intent: after.intent || "", clef_change: !!after.clef_change } : requested;
      const res = await api<Region>("PATCH", `/api/p/${h}/regions/${r.id}`, { ...body, clip: true });
      after ??= res;
      replaceRegion(res);
    },
    undo: async () => {
      if (!before) return;
      replaceRegion(await api<Region>("PATCH", `/api/p/${h}/regions/${r.id}`, { ...symbolState(before), clip: true }));
    },
  }).catch((e) => {
    showError(e);
    refresh();
  });
}

/** Add a symbol the reader missed. origin "user-click": placed by a click (box only roughly the symbol).
 *  clefChange marks a newly inserted clef as a real change of clef, so linking will not copy it. */
export async function addSymbol(pageId: string, box: [number, number, number, number], cls: string, pos: number | null, origin: "user" | "user-click", select = true, clefChange = false, intent: "reading" | "emendation" = "reading", stemUp?: boolean): Promise<Region | void> {
  const h = handle();
  let id: string | undefined;
  let made: Region | null = null;
  const label = `add ${cls.replace(/^(note|rest|accid)\./, "")}`;
  const addOne = () => perform({
    label,
    redo: async () => {
      const initialPos = made ? pos : await newRestPos(pageId, box, cls, pos);
      const body = made ? { ...restoreBody(made) } : { page: pageId, box, kind: "symbol", cls, origin, clip: true, pos: storesPlace(cls) ? initialPos : null, intent, id, clef_change: !!clefChange && cls.startsWith("clef."), ...(typeof stemUp === "boolean" ? { stem_up: stemUp } : {}) };
      const r = await api<Region>("POST", `/api/p/${h}/regions`, body);
      id = r.id;
      made = r;
      replaceRegion(r);
      if (select) setState({ regionId: r.id });
    },
    undo: async () => {
      if (!id) return;
      await api("DELETE", `/api/p/${h}/regions/${id}`);
      replaceRegion(null, id);
      if (getState().regionId === id) setState({ regionId: null, noteAfter: getState().noteAfter === id ? null : getState().noteAfter });
    },
  });
  const linked = cls.startsWith("clef.") && !clefChange;
  const locked = cls === "custos" || cls.startsWith("note.");
  const run = linked || locked
    ? grouped(label, async () => {
      await addOne();
      if (made && linked) await linkClefs(made.id);
      if (made && locked) await lockCustos(made.id);
    })
    : addOne();
  return run.then(() => made || undefined).catch((e) => {
    showError(e);
  });
}

export function stepPitch(r: Region, delta: number) {
  // A rest moves between the lines allowed for its shape. This only changes
  // the drawing; the rest still has no pitch.
  if (r.kind === "symbol" && validRestPositions(r.cls || "").length) {
    correctSymbol(r, { restStep: delta }, delta > 0 ? "move rest up" : "move rest down");
    return true;
  }
  if (r.kind !== "symbol" || !hasPosition(r.cls || "")) return false;
  correctSymbol(r, { step: delta }, delta > 0 ? "pitch up" : "pitch down");
  return true;
}

export function stepSymbolValue(r: Region, delta: number) {
  const next = r.kind === "symbol" ? stepValue(r.cls || "", delta) : null;
  if (!next) {
    toast(delta < 0 ? "There is no longer value." : "There is no shorter value.", "", "info");
    return;
  }
  correctSymbol(r, { cls: next }, delta < 0 ? "longer value" : "shorter value");
}

/** F: heeded / unheeded on a source accidental (heeded is the default). */
export function toggleHeeded(r: Region) {
  if (r.kind !== "symbol" || !(r.cls || "").startsWith("accid.")) {
    toast("Select an accidental to mark it heeded or unheeded.", "", "info");
    return;
  }
  const rd = getState().reading?.symbols[r.id];
  if (rd?.role === "signature") toast("This accidental is read as part of the key signature; heeded/unheeded applies to source accidentals.", "", "info");
  const now = r.heeded ?? rd?.heeded ?? true;
  correctSymbol(r, { heeded: !now }, now ? "mark unheeded" : "mark heeded");
}

/** D: a dot after the selected note: removed if there is one, else added just right of the head. */
export async function toggleDot(note: Region, space: number, headY?: number) {
  const regs = pageRegions(note.page_id);
  const right = note.x + note.w;
  const cy = headY ?? note.y + note.h / 2;
  const dot = regs.find((r) => r.kind === "symbol" && r.cls === "dot" && r.x >= right - 0.3 * space && r.x <= right + 1.6 * space
    && Math.abs(r.y + r.h / 2 - cy) <= 1.2 * space);
  if (dot) return deleteRegion(dot, "remove dot");
  const s = Math.max(3, Math.round(0.5 * space));
  // The note stays selected. The dot is not a new selection.
  return addSymbol(note.page_id, [Math.round(right + 0.3 * space), Math.round(cy - s / 2), s, s], "dot", null, "user-click", false);
}

/** One undoable batch: call an endpoint that may change several regions, then put every changed region back on undo. */
async function undoableRegionBatch(id: string, path: string, label: string) {
  const h = handle();
  const before = (getState().project?.regions || []).map((r) => ({ ...r }));
  return perform({
    label,
    redo: async () => {
      const res = await api<{ regions: Region[] }>("POST", `/api/p/${h}/regions/${id}/${path}`);
      for (const r of res.regions || []) replaceRegion(r);
    },
    undo: async () => {
      for (const r of before) {
        const now = getState().project?.regions.find((x) => x.id === r.id);
        if (!now || (now.cls === r.cls && now.pos === r.pos && now.y === r.y && now.x === r.x)) continue;
        const back = await api<Region>("PATCH", `/api/p/${h}/regions/${r.id}`, {
          cls: r.cls, pos: r.pos ?? null, box: [r.x, r.y, r.w, r.h], clef_change: !!r.clef_change, clip: true,
          restore: { status: r.status || "confirmed", edited: r.edited || "", was: r.was || "", intent: r.intent || "" },
        });
        replaceRegion(back);
      }
    },
  });
}

/** Copy an opening clef onto the other staves of the same voice. One undo step. */
export async function linkClefs(id: string) {
  return undoableRegionBatch(id, "link-clefs", "link clefs");
}

/** Keep a custos and the next staff's first note on the same pitch. One undo step. */
export async function lockCustos(id: string) {
  return undoableRegionBatch(id, "lock-custos", "lock custos");
}

export async function savePiece(fields: Record<string, string | number | null>) {
  try {
    const saved = await api<any>("PUT", `/api/p/${handle()}/piece`, fields);
    setState((s) => {
      if (!s.project) return {};
      const summary = { ...(s.project.summary || {}), title: saved.title, piece: { ...saved } };
      delete summary.piece.title;
      summary.piece = { composer: saved.composer || "", parts: saved.parts ?? null, part: saved.part || "",
        imprint: saved.imprint || "", year: saved.year || "", place: saved.place || "", library: saved.library || "",
        shelfmark: saved.shelfmark || "", notes: saved.notes || "", language: saved.language || "Latin" };
      return { project: { ...s.project, summary: { ...summary, title: saved.title } } };
    });
    toast("Piece details saved.", "", "info");
  } catch (e) {
    showError(e);
  }
}

let readingTimer: number | undefined;
let readingSeq = 0;
export function loadReading(pageId: string | null, delay = 200) {
  clearTimeout(readingTimer);
  if (!pageId) {
    setState({ reading: null });
    return;
  }
  readingTimer = window.setTimeout(async () => {
    const seq = ++readingSeq;
    try {
      const r = await api<PageReading>("GET", `/api/p/${handle()}/pages/${pageId}/reading`);
      if (seq === readingSeq && getState().pageId === pageId) setState({ reading: r });
    } catch {
      /* the reading is a help, not essential */
    }
  }, delay);
}

export async function exportTraining(out: string, allowNonCommercial = false) {
  try {
    const r = await api<any>("POST", `/api/p/${handle()}/export/training`, { out, allow_non_commercial: allowNonCommercial }, { timeout: 10 * 60_000 });
    toast(`Training data written: ${r.images} image(s), ${r.corrections} correction(s), ${r.negatives} rejected box(es).`, r.out, "info");
  } catch (e) {
    showError(e);
  }
}

/** Start a browser download of a file the service has prepared. */
export function saveDownload(href: string, name: string) {
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

async function downloadExport(path: string, body: Record<string, unknown>, kind: string) {
  const r = await api<any>("POST", `/api/p/${handle()}${path}`, body, { timeout: 120_000 });
  saveDownload(`/api/exports/${r.download}`, r.name);
  const notes = (r.warnings || []).slice(0, 3).join(" ");
  toast(`Saved '${r.name}' (${r.notes} note(s), ${r.rests} rest(s); ${kind}).`, notes, "info");
}

function exportScopeBody(scope: { page?: string | null; piece?: string | null; working?: boolean } | null) {
  const body: Record<string, unknown> = {};
  if (scope?.page) body.page = scope.page;
  if (scope?.piece) body.piece = scope.piece;
  if (scope?.working) body.working = true;
  return body;
}

/** Download verified public-domain staves of the open project as a training zip. */
export async function exportStaves() {
  try {
    const r = await api<any>("POST", `/api/p/${handle()}/export/staves`, {}, { timeout: 10 * 60_000 });
    saveDownload(`/api/exports/${r.download}`, r.name);
    const skipped = r.skipped ? Object.entries(r.skipped).map(([k, v]) => `${v} ${k}`).join("; ") : "";
    const excluded = (r.excluded || []).length;
    const bits = [`Saved '${r.name}' (${r.exported} staff(ves)).`];
    if (skipped) bits.push(`Skipped: ${skipped}.`);
    if (excluded) bits.push(`${excluded} page(s) left out because the licence is not public domain.`);
    if (r.duplicates) bits.push(`${r.duplicates} duplicate(s) dropped.`);
    toast(bits[0], bits.slice(1).join(" "), "info");
  } catch (e) {
    showError(e);
  }
}

/** Download the current reading as a MuseScore 3 .mscz file (one staff). */
export async function exportMscz(scope: { page?: string | null; piece?: string | null; working?: boolean } | null, label = "Voice") {
  try {
    await downloadExport("/export/mscz", { ...exportScopeBody(scope), label }, "MuseScore 3");
  } catch (e) {
    showError(e);
  }
}

/** Download the current reading as a LilyPond .ly file (one staff).
 * Ordinary export uses the active saved template. The template window can
 * pass the working copy so an unsaved edit is what gets written. */
export async function exportLy(
  scope: { page?: string | null; piece?: string | null; working?: boolean } | null,
  template?: { text: string; options: Record<string, unknown> } | null,
) {
  try {
    const body = exportScopeBody(scope);
    if (template) body.template = template;
    await downloadExport("/export/ly", body, "LilyPond");
  } catch (e) {
    showError(e);
  }
}

// ------------------------------------------------------------ suggestions
export const acceptRegion = (r: Region) => changeRegion(r, { status: "confirmed" }, "accept suggestion");
export const rejectRegion = (r: Region) => deleteRegion(r, "reject suggestion");

export function pageSuggestions(pageId: string | null, minConf = 0): Region[] {
  return pageRegions(pageId).filter((r) => r.status === "suggested" && (r.confidence ?? 0) >= minConf);
}

// Accept or reject many suggestions in one step (one undo step too).
export async function bulkSuggestions(action: "accept" | "reject", pageId: string, minConf = 0) {
  const h = handle();
  const targets = pageSuggestions(pageId, minConf);
  if (!targets.length) {
    toast("There are no suggestions to " + action + (minConf ? ` at ${Math.round(minConf * 100)}% or more` : "") + ".", "", "info");
    return;
  }
  const ids = targets.map((r) => r.id);
  return perform({
    label: `${action} ${ids.length} suggestion(s)`,
    redo: async () => {
      await api("POST", `/api/p/${h}/suggestions`, { action, ids });
      await refresh();
    },
    undo: async () => {
      if (action === "accept") {
        for (const r of targets) await api("PATCH", `/api/p/${h}/regions/${r.id}`, { status: "suggested" });
      } else {
        for (const r of targets) await api("POST", `/api/p/${h}/regions`, restoreBody(r));
      }
      await refresh();
    },
  }).catch((e) => {
    showError(e);
    refresh();
  });
}

// -------------------------------------------------------------- detection
export async function detectLayout(pageIds?: string[]) {
  const h = handle();
  try {
    await api("POST", `/api/p/${h}/detect`, { pages: pageIds ?? null, suggest: true });
    toast(pageIds && pageIds.length === 1 ? "Finding staves on this page…" : "Finding staves…", "Suggested regions appear dashed; accept (A) or reject (X) them.", "info");
  } catch (e) {
    showError(e);
  }
}

// Symbol suggestions from the first (rough) symbol model; the page needs its staves first.
export async function detectSymbols(pageIds?: string[]) {
  const h = handle();
  const whole = (getState().project?.reader?.recogniser || "staff-ctc") === "staff-ctc";
  try {
    await api("POST", `/api/p/${h}/symbols`, { pages: pageIds ?? null });
    toast(pageIds && pageIds.length === 1 ? "Finding symbols on this page…" : "Finding symbols…",
      whole
        ? "Reading each staff as a line of symbols. Suggestions appear dashed; accept (A) or reject (X) each one. Staves you have checked or corrected are left as they are."
        : "A first, rough model: symbol suggestions appear dashed; accept (A) or reject (X) each one.", "info");
  } catch (e) {
    showError(e);
  }
}

export async function setReader(patch: { recogniser?: "detector" | "staff-ctc"; learn?: boolean }) {
  const h = handle();
  try {
    await api("PUT", `/api/p/${h}/recogniser`, patch);
    await refresh();
  } catch (e) {
    showError(e);
  }
}

// The shipped readers for early printed mensural music. The name distinguishes
// them from a planned second notation family, an orchestral-part reader.
export const BASE_PROFILE_ID = "base-mensural";

/** Translate the shipped profile's former name, so older selections still work. */
export function normaliseProfileId(id: string): string {
  return id === "base" ? BASE_PROFILE_ID : id;
}

/** The profile this project is pointed at. Missing means the shipped base-mensural profile. */
export function currentProfileId(): string {
  const p = getState().project;
  return normaliseProfileId(p?.profile_id || p?.reader?.profile_id || BASE_PROFILE_ID);
}

function unusedProfileName(wanted: string, taken: ProfileRecord[]): string {
  const names = new Set(taken.map((p) => p.name.toLocaleLowerCase()));
  const base = wanted.trim() || "This project's reader";
  if (!names.has(base.toLocaleLowerCase())) return base;
  let n = 2;
  while (names.has(`${base} (${n})`.toLocaleLowerCase())) n += 1;
  return `${base} (${n})`;
}

/** Point this project at another recognition profile. The profile itself is not copied. */
export async function useProfile(profileId: string) {
  const h = handle();
  try {
    await selectProjectProfile(h, profileId);
    await refresh();
  } catch (e) {
    showError(e);
  }
}

/**
 * Copy the profile this project uses, under the name the user typed, and
 * point the project at the copy. Later adaptation writes only to that copy.
 */
export async function copyAndUseProfile(name: string): Promise<boolean> {
  const h = handle();
  const wanted = name.trim();
  if (!wanted) {
    toast("Type a name for the new profile.", "", "info");
    return false;
  }
  try {
    const parent = currentProfileId();
    const made = await createProfileCopy(wanted, parent);
    await selectProjectProfile(h, made.id);
    await refresh();
    toast(`This project now uses ${made.name}.`, "The shipped base-mensural profile was not changed.", "info");
    return true;
  } catch (e) {
    showError(e);
    return false;
  }
}

/**
 * Turn adaptation on or off. If the project is still on the read-only base-mensural
 * profile, first make a copy and switch to it, so later corrections can be learned.
 */
export async function setAdapt(learn: boolean) {
  if (learn) {
    const p = getState().project;
    const pid = currentProfileId();
    const readOnly = pid === BASE_PROFILE_ID || !!p?.reader?.profile_read_only;
    if (readOnly) {
      try {
        const list = await fetchProfiles();
        const title = (p?.summary?.title || "This project").trim() || "This project";
        const name = unusedProfileName(`${title} reader`, list);
        const made = await createProfileCopy(name, pid === BASE_PROFILE_ID ? BASE_PROFILE_ID : pid);
        await selectProjectProfile(handle(), made.id);
      } catch (e) {
        showError(e);
        return;
      }
    }
  }
  await setReader({ learn });
}

export async function resetReader() {
  const h = handle();
  try {
    const r = await api<{ message?: string }>("POST", `/api/p/${h}/recogniser/reset`);
    toast(r.message || "This project is using the original staff reader.", "", "info");
    await refresh();
  } catch (e) {
    showError(e);
  }
}

export async function checkStaff(pageId: string, staff: number, checked: boolean) {
  const h = handle();
  try {
    await api("POST", `/api/p/${h}/staves/check`, { page: pageId, staff, checked });
    toast(checked ? `Staff ${staff} is marked checked.` : `Staff ${staff} is no longer marked checked.`,
      checked ? "A checked staff counts as a correct reading. It is not rewritten, and it can teach the staff reader if adaptation is on." : "", "info");
    await refresh();
  } catch (e) {
    showError(e);
  }
}

// Rejected suggestions are remembered so detection does not suggest them again; this forgets them.
export async function forgetRejections(pageId: string) {
  try {
    const r = await api<{ forgotten: number }>("DELETE", `/api/p/${handle()}/pages/${pageId}/rejections`);
    await refresh();
    toast(`Forgot ${r.forgotten} rejected suggestion(s).`, "Find staves again to see them suggested.", "info");
  } catch (e) {
    showError(e);
  }
}

// Wipe everything on the page: symbols, staves, layout, underlay, rejections
// and checked-staff marks. Ctrl+Z puts the snapshot back.
export async function clearPageSymbols(pageId: string) {
  const h = handle();
  let snapshot: unknown = null;
  return perform({
    label: "clear page",
    redo: async () => {
      const res = await api<{ snapshot?: unknown }>("DELETE", `/api/p/${h}/pages/${pageId}/symbols?scope=all`);
      snapshot = res.snapshot ?? snapshot;
      forgetLayout(pageId);
      setState((s) => ({ layoutVersion: s.layoutVersion + 1, regionId: null }));
      await refresh();
    },
    undo: async () => {
      if (!snapshot) return;
      await api("POST", `/api/p/${h}/pages/${pageId}/restore`, { snapshot });
      forgetLayout(pageId);
      setState((s) => ({ layoutVersion: s.layoutVersion + 1 }));
      await refresh();
    },
  }).catch((e) => {
    showError(e);
    refresh();
  });
}

// Turn a page only when the person asks (Lodovico never turns pages by itself).
export async function turnPage(pageId: string, degrees: 90 | 180 | 270) {
  try {
    await api("POST", `/api/p/${handle()}/pages/${pageId}/turn`, { degrees });
    forgetLayout(pageId);
    toast(`Turning the page by ${degrees}°…`, "The original file is kept. Find staves again when it is done.", "info");
  } catch (e) {
    showError(e);
  }
}

const layoutCache = new Map<string, Layout | null>();
export async function loadLayout(page: Page): Promise<Layout | null> {
  const key = `${page.id}:${page.image_sha256}`;
  if (layoutCache.has(key)) return layoutCache.get(key)!;
  const res = await api<{ layout: Layout | null }>("GET", `/api/p/${handle()}/pages/${page.id}/layout`);
  if (res.layout) layoutCache.set(key, res.layout);
  return res.layout;
}
export function forgetLayout(pageId: string) {
  for (const k of [...layoutCache.keys()]) if (k.startsWith(pageId + ":")) layoutCache.delete(k);
}

// ----------------------------------------------------------------- rights
export async function saveRights(sourceIds: string[] | null, rights: Partial<Rights> & { licence: string }) {
  try {
    await api("PUT", `/api/p/${handle()}/rights`, { ...rights, sources: sourceIds });
    await refresh();
    toast("Licence recorded.", "", "info");
  } catch (e) {
    showError(e);
  }
}

export async function deletePage(pageId: string) {
  const h = handle();
  try {
    const res = await api<any>("DELETE", `/api/p/${h}/pages/${pageId}`);
    clearHistory(); // regions of the removed page can no longer be restored by undo
    toast(`Page removed${res.regions_removed ? ` with ${res.regions_removed} region(s)` : ""}.`, "", "info");
    await refresh();
  } catch (e) {
    showError(e);
  }
}

export function pageRegions(pageId: string | null): Region[] {
  const p = getState().project;
  return p && pageId ? p.regions.filter((r) => r.page_id === pageId) : [];
}

export function stepPage(delta: number) {
  const s = getState();
  const pages = s.project?.pages || [];
  if (!pages.length) return;
  const working = (s.project?.working || []).filter((id) => pages.some((p) => p.id === id));
  const order = working.length ? working : pages.map((p) => p.id);
  const i = order.indexOf(s.pageId || "");
  const j = i < 0 ? (delta < 0 ? order.length - 1 : 0) : Math.min(order.length - 1, Math.max(0, i + delta));
  if (order[j] && order[j] !== s.pageId) setState({ pageId: order[j], regionId: null });
}

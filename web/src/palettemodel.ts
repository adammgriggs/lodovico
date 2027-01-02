// The person's palette layout: named groups of symbols, stored in settings.
//
// PALETTE in palette.ts stays the only list of classes, labels and short
// names. This module only decides which of those symbols sit in which
// named palette, in which order, and how each palette looks.
//
// When the saved layout is missing or damaged, the default set is used:
// Notes and rests, Signs, Time, Clefs and ligatures, and a hidden empty
// Favourites palette.
import { PALETTE, VALUE_COLUMNS } from "./palette";
import { getSettings, updateSettings } from "./settings";

export type PaletteCellSize = "small" | "medium" | "large";

export type PaletteProps = {
  cell: PaletteCellSize;
  scale: number;
  grid: boolean;
};

export type PaletteGroup = {
  id: string;
  name: string;
  preset?: boolean;
  hidden: boolean;
  collapsed: boolean;
  editing: boolean;
  cells: string[];
  props: PaletteProps;
};

export type PaletteOptions = {
  singleClick: boolean;
  onlyOne: boolean;
};

export type PaletteLayout = {
  version: 1;
  palettes: PaletteGroup[];
  options: PaletteOptions;
};

const KNOWN = new Set(PALETTE.map((p) => p.cls));

const DEFAULT_PROPS: PaletteProps = { cell: "medium", scale: 100, grid: true };

function notesAndRests(): string[] {
  return VALUE_COLUMNS.flatMap((col) => [col.note, ...col.rests]);
}

function groupCells(group: string): string[] {
  return PALETTE.filter((p) => p.group === group).map((p) => p.cls);
}

function preset(id: string, name: string, cells: string[], hidden = false): PaletteGroup {
  return {
    id, name, preset: true, hidden, collapsed: false, editing: false,
    cells: cells.filter((c) => KNOWN.has(c)),
    props: { ...DEFAULT_PROPS },
  };
}

/** The palettes a new install shows. Favourites starts empty and hidden. */
export function defaultPaletteLayout(): PaletteLayout {
  return {
    version: 1,
    palettes: [
      preset("notes", "Notes and rests", notesAndRests()),
      preset("signs", "Signs", groupCells("Signs")),
      preset("time", "Time", groupCells("Time")),
      preset("clefs", "Clefs and ligatures", groupCells("Clefs")),
      preset("favourites", "Favourites", [], true),
    ],
    options: { singleClick: true, onlyOne: false },
  };
}

function saneProps(raw: unknown): PaletteProps {
  const p = raw && typeof raw === "object" ? raw as Record<string, unknown> : {};
  const cell = p.cell === "small" || p.cell === "large" ? p.cell : "medium";
  const scale = typeof p.scale === "number" && Number.isFinite(p.scale) ? Math.min(150, Math.max(80, p.scale)) : 100;
  return { cell, scale, grid: p.grid !== false };
}

function saneGroup(raw: unknown): PaletteGroup | null {
  if (!raw || typeof raw !== "object") return null;
  const g = raw as Record<string, unknown>;
  if (typeof g.id !== "string" || !g.id || typeof g.name !== "string") return null;
  const cells = Array.isArray(g.cells) ? g.cells.filter((c): c is string => typeof c === "string" && KNOWN.has(c)) : [];
  return {
    id: g.id.slice(0, 40),
    name: g.name.slice(0, 80) || "Palette",
    preset: g.preset === true,
    hidden: g.hidden === true,
    collapsed: g.collapsed === true,
    editing: g.editing === true,
    cells,
    props: saneProps(g.props),
  };
}

/** Read a saved layout. Unknown classes are dropped. Invalid data becomes the default set. */
export function readPaletteLayout(raw: unknown): PaletteLayout {
  if (!raw || typeof raw !== "object") return defaultPaletteLayout();
  const obj = raw as Record<string, unknown>;
  if (obj.version !== 1 || !Array.isArray(obj.palettes)) return defaultPaletteLayout();
  const palettes = obj.palettes.map(saneGroup).filter((g): g is PaletteGroup => !!g);
  if (!palettes.length) return defaultPaletteLayout();
  const opt = obj.options && typeof obj.options === "object" ? obj.options as Record<string, unknown> : {};
  return {
    version: 1,
    palettes,
    options: { singleClick: opt.singleClick !== false, onlyOne: opt.onlyOne === true },
  };
}

export function currentPaletteLayout(): PaletteLayout {
  return readPaletteLayout(getSettings().palette);
}

export function savePaletteLayout(layout: PaletteLayout) {
  updateSettings((s) => { s.palette = layout; }, true);
}

function clone(layout: PaletteLayout): PaletteLayout {
  return JSON.parse(JSON.stringify(layout)) as PaletteLayout;
}

function find(layout: PaletteLayout, id: string): PaletteGroup | undefined {
  return layout.palettes.find((p) => p.id === id);
}

/** Put every palette back to the default set. */
export function resetAllPalettes(layout = currentPaletteLayout()): PaletteLayout {
  void layout;
  return defaultPaletteLayout();
}

/** Put one palette's symbols and look back to the default for that preset, or empty a custom one. */
export function resetPalette(layout: PaletteLayout, id: string): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (!cur) return next;
  const fresh = defaultPaletteLayout().palettes.find((p) => p.id === id);
  if (fresh) {
    cur.cells = [...fresh.cells];
    cur.props = { ...fresh.props };
    cur.name = fresh.name;
  } else {
    cur.cells = [];
    cur.props = { ...DEFAULT_PROPS };
  }
  return next;
}

export function movePalette(layout: PaletteLayout, id: string, dir: -1 | 1): PaletteLayout {
  const next = clone(layout);
  const i = next.palettes.findIndex((p) => p.id === id);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= next.palettes.length) return next;
  const [row] = next.palettes.splice(i, 1);
  next.palettes.splice(j, 0, row);
  return next;
}

export function hidePalette(layout: PaletteLayout, id: string): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (cur?.preset) cur.hidden = true;
  return next;
}

export function deletePalette(layout: PaletteLayout, id: string): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (!cur || cur.preset) return next;
  next.palettes = next.palettes.filter((p) => p.id !== id);
  return next;
}

export function showPalette(layout: PaletteLayout, id: string): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (cur) cur.hidden = false;
  return next;
}

export function addCustomPalette(layout: PaletteLayout, name: string): PaletteLayout {
  const next = clone(layout);
  const id = `custom-${Date.now().toString(36)}`;
  next.palettes.push({
    id, name: (name || "Custom").slice(0, 80), hidden: false, collapsed: false, editing: true,
    cells: [], props: { ...DEFAULT_PROPS },
  });
  return next;
}

/** Symbols Lodovico knows that are not already in this palette. */
export function moreSymbols(group: PaletteGroup): string[] {
  const have = new Set(group.cells);
  return PALETTE.map((p) => p.cls).filter((c) => !have.has(c));
}

export function addFromMore(layout: PaletteLayout, id: string, cls: string): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (!cur || !KNOWN.has(cls) || cur.cells.includes(cls)) return next;
  cur.cells.push(cls);
  return next;
}

export function removeFromPalette(layout: PaletteLayout, id: string, cls: string): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (!cur) return next;
  cur.cells = cur.cells.filter((c) => c !== cls);
  return next;
}

export function addToFavourites(layout: PaletteLayout, cls: string): PaletteLayout {
  const next = clone(layout);
  let fav = find(next, "favourites");
  if (!fav) {
    fav = preset("favourites", "Favourites", [], false);
    next.palettes.push(fav);
  }
  fav.hidden = false;
  if (KNOWN.has(cls) && !fav.cells.includes(cls)) fav.cells.push(cls);
  return next;
}

export function moveSymbolTo(layout: PaletteLayout, fromId: string, cls: string, toId: string): PaletteLayout {
  let next = removeFromPalette(layout, fromId, cls);
  next = addFromMore(next, toId, cls);
  return next;
}

/**
 * Put a picked-up symbol down before another cell, or last when `before` is null.
 * The picked symbol is removed from its old place first.
 */
export function putDown(layout: PaletteLayout, id: string, cls: string, before: string | null): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (!cur || !KNOWN.has(cls)) return next;
  cur.cells = cur.cells.filter((c) => c !== cls);
  if (before == null) cur.cells.push(cls);
  else {
    const i = cur.cells.indexOf(before);
    if (i < 0) cur.cells.push(cls);
    else cur.cells.splice(i, 0, cls);
  }
  return next;
}

/** Symbols whose label or short name contains the query, across every palette. */
export function searchSymbols(query: string): string[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  return PALETTE.filter((p) => p.label.toLowerCase().includes(q) || p.short.toLowerCase().includes(q) || p.cls.toLowerCase().includes(q)).map((p) => p.cls);
}

export function setPaletteOptions(layout: PaletteLayout, patch: Partial<PaletteOptions>): PaletteLayout {
  const next = clone(layout);
  next.options = { ...next.options, ...patch };
  return next;
}

export function setPaletteProps(layout: PaletteLayout, id: string, patch: Partial<PaletteProps> & { name?: string }): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (!cur) return next;
  if (typeof patch.name === "string" && patch.name.trim()) cur.name = patch.name.trim().slice(0, 80);
  cur.props = saneProps({ ...cur.props, ...patch });
  return next;
}

export function setCollapsed(layout: PaletteLayout, id: string, collapsed: boolean, onlyOne: boolean): PaletteLayout {
  const next = clone(layout);
  for (const p of next.palettes) {
    if (p.id === id) p.collapsed = collapsed;
    else if (onlyOne && !collapsed) p.collapsed = true;
  }
  return next;
}

export function setEditing(layout: PaletteLayout, id: string, editing: boolean): PaletteLayout {
  const next = clone(layout);
  const cur = find(next, id);
  if (cur) cur.editing = editing;
  return next;
}

export function expandAll(layout: PaletteLayout, collapsed: boolean): PaletteLayout {
  const next = clone(layout);
  for (const p of next.palettes) if (!p.hidden) p.collapsed = collapsed;
  return next;
}

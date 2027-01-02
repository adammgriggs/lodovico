// Remappable keyboard shortcuts. Combos are written like "Ctrl+Shift+Z";
// on a Mac, Cmd counts as Ctrl.
import { PALETTE } from "./palette";
import { getSettings, updateSettings } from "./settings";
import { getState } from "./store";
import { lilypondTemplateOpen } from "./panels/lilypond-template";
import { unsavedDialogOpen } from "./unsaved";
import { menuDialogOpen } from "./dialogs";

export type Action = { id: string; label: string; keys: string[]; mode?: "note" };

export const ACTIONS: Action[] = [
  { id: "tool.select", label: "Select / move tool", keys: ["V"] },
  { id: "tool.draw", label: "Draw region tool", keys: ["R"] },
  { id: "region.delete", label: "Delete selected region", keys: ["Delete", "Backspace"] },
  { id: "region.rotateLeft", label: "Turn reading direction left (90°)", keys: ["["] },
  { id: "region.rotateRight", label: "Turn reading direction right (90°)", keys: ["]"] },
  { id: "region.next", label: "Select next region", keys: ["Tab"] },
  { id: "region.deselect", label: "Clear selection / cancel", keys: ["Escape"] },
  { id: "file.save", label: "Save", keys: ["Ctrl+S"] },
  { id: "file.open", label: "Open Project", keys: ["Ctrl+O"] },
  { id: "file.new", label: "New Project", keys: ["Ctrl+N"] },
  { id: "edit.undo", label: "Undo", keys: ["Ctrl+Z"] },
  { id: "edit.redo", label: "Redo", keys: ["Ctrl+Shift+Z", "Ctrl+Y"] },
  { id: "view.zoomIn", label: "Zoom in", keys: ["+", "="] },
  { id: "view.zoomOut", label: "Zoom out", keys: ["-"] },
  { id: "view.fit", label: "Fit page", keys: ["0"] },
  { id: "page.prev", label: "Previous page", keys: ["PageUp"] },
  { id: "page.next", label: "Next page", keys: ["PageDown"] },
  { id: "kind.music", label: "New regions: music", keys: ["1"] },
  { id: "kind.voice", label: "New regions: voice", keys: ["2"] },
  { id: "kind.piece", label: "New regions: piece", keys: ["3"] },
  { id: "kind.text", label: "New regions: text", keys: ["4"] },
  { id: "kind.initial", label: "New regions: initial", keys: ["5"] },
  { id: "kind.ignore", label: "New regions: ignore", keys: ["6"] },
  { id: "kind.lyrics", label: "New regions: lyrics", keys: ["7"] },
  { id: "kind.symbol", label: "New regions: symbol (choose its class)", keys: ["8"] },
  { id: "kind.ornament", label: "New regions: ornament / woodcut", keys: [] },
  { id: "kind.furniture", label: "New regions: page furniture (heads, signatures)", keys: [] },
  { id: "kind.custos", label: "New regions: custos", keys: [] },
  { id: "kind.staff", label: "New regions: staff", keys: [] },
  { id: "suggestion.accept", label: "Accept the selected suggestion", keys: ["A"] },
  { id: "suggestion.reject", label: "Reject the selected suggestion", keys: ["Z"] },
  { id: "suggestion.next", label: "Select the next suggestion", keys: ["S"] },
  { id: "layout.detect", label: "Find staves and suggest regions on this page", keys: ["Shift+D"] },
  { id: "view.staves", label: "Show or hide found staff lines", keys: ["L"] },
  { id: "view.overlay", label: "Show or hide every box and label on the page", keys: ["H"] },
  { id: "view.scoreOverlay", label: "Show or hide the semi-transparent score overlay", keys: ["O"] },
  { id: "view.underlay", label: "Show or hide lyric underlay and syllable links", keys: [] },
  // correcting the symbol reading
  { id: "tool.add", label: "Add symbol tool (click a spot or drag a box, then the palette type)", keys: ["E"] },
  { id: "symbol.pitchUp", label: "Selected note / accidental / custos: one staff step up", keys: ["I"] },
  { id: "symbol.pitchDown", label: "Selected note / accidental / custos: one staff step down", keys: ["K"] },
  { id: "symbol.pitchOctaveUp", label: "Selected note / accidental / custos: one octave up", keys: ["Shift+I"] },
  { id: "symbol.pitchOctaveDown", label: "Selected note / accidental / custos: one octave down", keys: ["Shift+K"] },
  { id: "symbol.enharmonic", label: "Cycle the spelling of the selected or just-played note", keys: ["J"] },
  { id: "region.nudgeLeft", label: "Nudge the selected box left", keys: ["ArrowLeft"] },
  { id: "region.nudgeRight", label: "Nudge the selected box right", keys: ["ArrowRight"] },
  { id: "region.nudgeUp", label: "Nudge the selected box up", keys: ["ArrowUp"] },
  { id: "region.nudgeDown", label: "Nudge the selected box down", keys: ["ArrowDown"] },
  { id: "region.nudgeLeftFar", label: "Nudge the selected box further left", keys: ["Shift+ArrowLeft"] },
  { id: "region.nudgeRightFar", label: "Nudge the selected box further right", keys: ["Shift+ArrowRight"] },
  { id: "region.nudgeUpFar", label: "Nudge the selected box further up", keys: ["Shift+ArrowUp"] },
  { id: "region.nudgeDownFar", label: "Nudge the selected box further down", keys: ["Shift+ArrowDown"] },
  { id: "symbol.measured", label: "Selected symbol: back to the measured pitch", keys: ["M"] },
  { id: "symbol.longer", label: "Selected note or rest: next longer value", keys: ["Alt+ArrowUp"] },
  { id: "symbol.shorter", label: "Selected note or rest: next shorter value", keys: ["Alt+ArrowDown"] },
  { id: "symbol.dot", label: "Selected note: add or remove a dot after it", keys: ["D"] },
  { id: "note.flipStem", label: "Flip the stem of the selected note", keys: ["X"] },
  { id: "accidental.heeded", label: "Selected accidental: heeded / unheeded", keys: ["F"] },
  ...PALETTE.map((p) => ({ id: `palette.${p.cls}`, label: `Palette: ${p.label}`, keys: p.keys || [] })),
  // Note input (N). These keys apply only while note input is on, except N itself
  // and the octave keys. Outside note input the older shortcuts keep their keys.
  { id: "note.input", label: "Note input on / off", keys: ["N"] },
  { id: "note.exit", label: "Leave note input", keys: ["Escape"], mode: "note" },
  { id: "note.pitch.a", label: "Note input: pitch A", keys: ["A"], mode: "note" },
  { id: "note.pitch.b", label: "Note input: pitch B", keys: ["B"], mode: "note" },
  { id: "note.pitch.c", label: "Note input: pitch C", keys: ["C"], mode: "note" },
  { id: "note.pitch.d", label: "Note input: pitch D", keys: ["D"], mode: "note" },
  { id: "note.pitch.e", label: "Note input: pitch E", keys: ["E"], mode: "note" },
  { id: "note.pitch.f", label: "Note input: pitch F", keys: ["F"], mode: "note" },
  { id: "note.pitch.g", label: "Note input: pitch G", keys: ["G"], mode: "note" },
  { id: "note.dur.semifusa", label: "Note input: semifusa", keys: ["3"], mode: "note" },
  { id: "note.dur.fusa", label: "Note input: fusa", keys: ["4"], mode: "note" },
  { id: "note.dur.semiminima", label: "Note input: semiminim", keys: ["5"], mode: "note" },
  { id: "note.dur.minima", label: "Note input: minim", keys: ["6"], mode: "note" },
  { id: "note.dur.semibrevis", label: "Note input: semibreve", keys: ["7"], mode: "note" },
  { id: "note.dur.brevis", label: "Note input: breve", keys: ["8"], mode: "note" },
  { id: "note.dur.longa", label: "Note input: longa", keys: ["9"], mode: "note" },
  { id: "note.dur.maxima", label: "Note input: maxima", keys: ["`"], mode: "note" },
  { id: "note.rest", label: "Note input: rest of the current value", keys: ["0"], mode: "note" },
  { id: "note.dot", label: "Note input: dot on / off", keys: ["."], mode: "note" },
  { id: "note.colour", label: "Note input: colouration on / off", keys: [","], mode: "note" },
  { id: "note.flat", label: "Note input: flat on / off", keys: ["-"], mode: "note" },
  { id: "note.sharp", label: "Note input: sharp on / off", keys: ["=", "+"], mode: "note" },
  { id: "note.natural", label: "Note input: natural on / off", keys: ["'"], mode: "note" },
  { id: "note.mensur", label: "Note input: enter the time sign", keys: ["T"], mode: "note" },
  { id: "note.mensurNext", label: "Note input: next time sign", keys: ["Shift+T"], mode: "note" },
  { id: "note.stepUp", label: "Note input: one staff step up", keys: ["ArrowUp"], mode: "note" },
  { id: "note.stepDown", label: "Note input: one staff step down", keys: ["ArrowDown"], mode: "note" },
  { id: "note.octaveUp", label: "Note input: one octave up", keys: ["Ctrl+ArrowUp"] },
  { id: "note.octaveDown", label: "Note input: one octave down", keys: ["Ctrl+ArrowDown"] },
  { id: "pane.shortcuts", label: "Show or hide the Shortcuts pane", keys: ["F2"] },
  { id: "pane.regions", label: "Show or hide the Regions pane", keys: ["F8"] },
  { id: "pane.palette", label: "Show or hide the Palette pane", keys: ["F9"] },
];

export const PANE_ACTIONS = ["pane.shortcuts", "pane.regions", "pane.palette"] as const;
export const BROWSER_KEYS = new Set(["F1", "F3", "F5", "F6", "F7", "F10", "F11", "F12"]);

const DEFAULTS: Record<string, string[]> = Object.fromEntries(ACTIONS.map((a) => [a.id, a.keys]));

export function comboFromEvent(e: KeyboardEvent): string | null {
  const k = e.key;
  if (!k || ["Control", "Shift", "Alt", "Meta", "AltGraph", "Dead", "Unidentified"].includes(k)) return null;
  const parts: string[] = [];
  if (e.ctrlKey || e.metaKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  let key = k === " " ? "Space" : k.length === 1 ? k.toUpperCase() : k;
  // Shift is part of the combo for letters and named keys; for symbols it is already in the character.
  if (e.shiftKey && (k.length > 1 || /[a-z]/i.test(k))) parts.push("Shift");
  parts.push(key);
  return parts.join("+");
}

export function bindings(): Record<string, string[]> {
  const user = getSettings().keymap || {};
  const pane = getSettings().paneKeys || {};
  const out: Record<string, string[]> = {};
  for (const a of ACTIONS) {
    const u = user[a.id];
    out[a.id] = Array.isArray(u) && u.every((x) => typeof x === "string") ? u : DEFAULTS[a.id];
    if (PANE_ACTIONS.includes(a.id as typeof PANE_ACTIONS[number]) && typeof pane[a.id] === "string") {
      out[a.id] = pane[a.id] ? [pane[a.id]] : [];
    }
  }
  return out;
}

export function commandWithKey(combo: string, except?: string): Action | null {
  const b = bindings();
  for (const a of ACTIONS) {
    if (except && a.id === except) continue;
    if (b[a.id]?.includes(combo)) return a;
  }
  return null;
}

export function actionFor(combo: string): string | null {
  const b = bindings();
  // N turns note input on and off even if an older saved keymap still has N on "next region".
  if (b["note.input"]?.includes(combo)) return "note.input";
  const note = !!getState().noteInput;
  if (note) {
    for (const a of ACTIONS) if (a.mode === "note" && b[a.id]?.includes(combo)) return a.id;
  }
  for (const a of ACTIONS) {
    if (a.mode === "note" || a.id === "note.input") continue;
    if (b[a.id]?.includes(combo)) return a.id;
  }
  return null;
}

/** Assign `combo` to `id`, removing it from any other action. Returns the action it was taken from. */
export function assign(id: string, combo: string): string | null {
  const b = bindings();
  let taken: string | null = null;
  for (const other in b) {
    if (other !== id && b[other].includes(combo)) {
      taken = other;
      b[other] = b[other].filter((c) => c !== combo);
    }
  }
  b[id] = [combo];
  updateSettings((s) => void (s.keymap = b), true);
  return taken;
}

export function clearBinding(id: string) {
  const b = bindings();
  b[id] = [];
  updateSettings((s) => {
    s.keymap = b;
    if ((PANE_ACTIONS as readonly string[]).includes(id)) {
      s.paneKeys = { ...(s.paneKeys || {}), [id]: "" };
    }
  }, true);
}

export function resetKeymap() {
  updateSettings((s) => {
    delete s.keymap;
    delete s.paneKeys;
  }, true);
}

export function restorePaneKey(id: string) {
  updateSettings((s) => {
    if (s.paneKeys) delete s.paneKeys[id];
  }, true);
}

export function setPaneKey(id: string, combo: string) {
  updateSettings((s) => {
    s.paneKeys = { ...(s.paneKeys || {}), [id]: combo };
  }, true);
}

// A handler may return false: "not for me now" (the key then keeps its usual meaning).
const handlers = new Map<string, () => void | boolean>();
export function onAction(id: string, fn: () => void | boolean): () => void {
  handlers.set(id, fn);
  return () => {
    if (handlers.get(id) === fn) handlers.delete(id);
  };
}

export let capturing: ((e: KeyboardEvent) => void) | null = null;
export function setCapturing(fn: ((e: KeyboardEvent) => void) | null) {
  capturing = fn;
}

export function installKeyboard() {
  window.addEventListener(
    "keydown",
    (e) => {
      if (capturing) {
        e.preventDefault();
        e.stopPropagation();
        capturing(e);
        return;
      }
      // The template window and the unsaved-changes dialog keep keys for themselves.
      if (lilypondTemplateOpen() || unsavedDialogOpen() || menuDialogOpen()) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) {
        if (e.key !== "Escape") return;
      }
      const combo = comboFromEvent(e);
      if (!combo) return;
      const id = actionFor(combo);
      if (e.repeat && id && id.startsWith("note.")) {
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      const fn = id ? handlers.get(id) : undefined;
      if (fn) {
        let used: void | boolean = true;
        try {
          used = fn();
        } catch (err) {
          console.error(err);
        }
        if (used !== false) {
          e.preventDefault();
          e.stopPropagation();
        }
      }
    },
    true,
  );
}

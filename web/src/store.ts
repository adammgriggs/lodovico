// A tiny shared store: panels subscribe and re-render when it changes.
//
// Everything the panes need to agree on lives here: the open project, the
// current page and selection, overlay flags, and whether the tucked-away
// learning-progress drawer is open.
import { useEffect, useState } from "preact/hooks";
import type { Job, PageReading, ProjectState } from "./api";

export type Tool = "select" | "draw" | "add";
export type Toast = { id: number; kind: "error" | "info"; message: string; hint?: string };

export type State = {
  project: ProjectState | null;
  pageId: string | null;
  regionId: string | null;
  regionIds: string[];
  tool: Tool;
  jobs: Record<string, Job>;
  toasts: Toast[];
  connected: boolean;
  newKind: string;
  undoLabel: string | null;
  redoLabel: string | null;
  newCls: string;
  showStaves: boolean;
  layoutVersion: number;
  paletteCls: string;          // the symbol the Add tool puts down
  reading: PageReading | null; // what the reader reads on the current page now
  noteInput: boolean;          // keyboard note entry (N)
  noteDur: string;             // semifusa … maxima, without the note. prefix
  noteDot: boolean;
  noteColored: boolean;        // comma toggles colouration while entering notes
  noteAcc: "" | "s" | "f" | "n";
  noteAfter: string | null;    // insert after this symbol; null = after the last one
  noteRef: { letter: string; oct: number } | null;
  noteMens: string;            // mensuration sign entered by T
  showOverlay: boolean;        // boxes and labels on the page (H)
  showScoreOverlay: boolean;   // semi-transparent notation glyphs on the facsimile
  showUnderlay: boolean;       // lyric syllables and their dashed links to notes
  syllableId: string | null;   // the underlay syllable now selected
  followSymbol: boolean;       // pan the page to the symbol chosen from the keyboard
  centerOnSymbol: boolean;     // pan the page to a symbol clicked in Fair copy
  reviewShow: "all" | "unreviewed" | "suggested" | "class";
  reviewClass: string;
  noteLanguage: string;
  thumbTick: number;
  showProgress: boolean;       // the learning-progress drawer; closed while transcribing
};

let state: State = {
  project: null,
  pageId: null,
  regionId: null,
  regionIds: [],
  tool: "select",
  jobs: {},
  toasts: [],
  connected: false,
  newKind: "music",
  undoLabel: null,
  redoLabel: null,
  newCls: "other",
  showStaves: true,
  layoutVersion: 0,
  paletteCls: "note.semibrevis",
  reading: null,
  noteInput: false,
  noteDur: "semiminima",
  noteDot: false,
  noteColored: false,
  noteAcc: "",
  noteAfter: null,
  noteRef: null,
  noteMens: "mensur.C.slash",
  showOverlay: true,
  showScoreOverlay: true,
  showUnderlay: true,
  syllableId: null,
  followSymbol: false,
  centerOnSymbol: false,
  reviewShow: "all",
  reviewClass: "",
  noteLanguage: "english",
  thumbTick: 0,
  showProgress: false,
};
const listeners = new Set<() => void>();

export function getState(): State {
  return state;
}

export function setState(patch: Partial<State> | ((s: State) => Partial<State>)): void {
  const p = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...p };
  listeners.forEach((l) => {
    try {
      l();
    } catch (e) {
      console.error(e);
    }
  });
}

export function useStore<T>(select: (s: State) => T): T {
  const [, force] = useState(0);
  useEffect(() => {
    let last = select(state);
    const l = () => {
      const next = select(state);
      if (next !== last) {
        last = next;
        force((n) => n + 1);
      }
    };
    listeners.add(l);
    return () => void listeners.delete(l);
  }, []);
  return select(state);
}

let toastId = 1;
export function toast(message: string, hint = "", kind: "error" | "info" = "error"): void {
  const t: Toast = { id: toastId++, kind, message, hint };
  setState((s) => ({ toasts: [...s.toasts.slice(-4), t] }));
  setTimeout(() => setState((s) => ({ toasts: s.toasts.filter((x) => x.id !== t.id) })), kind === "error" ? 9000 : 4000);
}

export function showError(e: unknown): void {
  const anyE = e as any;
  if (anyE && typeof anyE.message === "string") toast(anyE.message, anyE.hint || "");
  else toast("Something went wrong.", "Details may be in the Lodovico log.");
}

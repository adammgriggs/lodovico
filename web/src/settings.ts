// Screen settings (shortcuts, workspaces): kept by the service in the user's
// settings folder, with a copy in the browser in case the service is unreachable.
import { api } from "./api";

export type Settings = {
  keymap?: Record<string, string[]>;
  workspaces?: {
    auto?: Record<string, unknown>;
    named?: Record<string, unknown>;
    places?: Record<string, Record<string, { referencePanel: string; direction: "within" | "left" | "right" | "above" | "below" }>>;
  };
  lastProject?: string;
  noteLanguage?: string;
  showScoreOverlay?: boolean;
  showUnderlay?: boolean;
  /** Fair copy drawing size. 1 is the ordinary size; 2 is twice as large. */
  fairCopyScale?: number;
  /** Fair copy gaps between symbols. 1 keeps the ordinary gaps. */
  fairCopySpacing?: number;
  /** Reopen the last project when the screens start. Default is yes. */
  reopenLast?: boolean;
  /** Pane shortcut overrides. Missing keys keep the defaults (F2, F8, F9). */
  paneKeys?: Record<string, string>;
  /** Named palettes, their order, and how each one looks. */
  palette?: unknown;
};

let settings: Settings = {};
let timer: number | undefined;
const LS = "lodovico.settings";

function sane(x: unknown): Settings {
  return x && typeof x === "object" && !Array.isArray(x) ? (x as Settings) : {};
}

export async function loadSettings(): Promise<Settings> {
  let local: Settings = {};
  try {
    local = sane(JSON.parse(localStorage.getItem(LS) || "{}"));
  } catch {
    local = {};
  }
  try {
    const remote = sane(await api("GET", "/api/settings"));
    settings = Object.keys(remote).length ? remote : local;
  } catch {
    settings = local;
  }
  return settings;
}

export function getSettings(): Settings {
  return settings;
}

export function updateSettings(fn: (s: Settings) => void, immediate = false): void {
  fn(settings);
  try {
    localStorage.setItem(LS, JSON.stringify(settings));
  } catch {
    /* storage full or blocked: the service copy still works */
  }
  clearTimeout(timer);
  const save = () => api("PUT", "/api/settings", settings).catch(() => undefined);
  if (immediate) save();
  else timer = window.setTimeout(save, 800);
}

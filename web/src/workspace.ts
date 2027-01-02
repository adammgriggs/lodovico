// Pane layout: dockview (drag, resize, stack as tabs, split). Layouts are
// remembered per screen setup (phone, tablet, laptop, desktop, several screens).
//
// The left-hand group holds Pages and Palette as tabs. The staff pane sits
// under the facsimile. Its title lives in staff.ts so it can be renamed in
// one place.
//
// A closed pane stays closed when the screens start again. Only Facsimile
// and Fair copy are put back if they are missing. When a closed pane is
// opened later, it returns to the place it last had, or to its usual place
// in the standard layout.
import { createDockview, themeLight, type DockviewApi, type IContentRenderer } from "dockview-core";
import { h, render, type ComponentType } from "preact";
import { currentPaletteLayout, savePaletteLayout, readPaletteLayout } from "./palettemodel";
import { getSettings, updateSettings } from "./settings";
import { STAFF_PANE_TITLE } from "./staff";
import { toast } from "./store";

export const PANES: Record<string, { title: string; renderer?: "always" }> = {
  pages: { title: "Pages" },
  facsimile: { title: "Facsimile", renderer: "always" },
  staff: { title: STAFF_PANE_TITLE, renderer: "always" },
  regions: { title: "Regions" },
  jobs: { title: "Jobs" },
  palette: { title: "Palette" },
  shortcuts: { title: "Shortcuts" },
};

export const ALWAYS_ON = new Set(["facsimile", "staff"]);

export type PanePlace = { referencePanel: string; direction: "within" | "left" | "right" | "above" | "below" };
export { defaultPlace, pickPlace } from "./workspaceplace";
import { defaultPlace, pickPlace } from "./workspaceplace";

const lastPlace: Record<string, PanePlace> = {};

class PreactPane implements IContentRenderer {
  readonly element = document.createElement("div");
  constructor(private comp: ComponentType) {
    this.element.className = "pane";
  }
  init() {
    render(h(this.comp, {}), this.element);
  }
  dispose() {
    render(null, this.element);
  }
}

let dock: DockviewApi | null = null;
let restoring = false;

function setup(): string {
  const w = window.innerWidth;
  const multi = (window.screen as any).isExtended ? "multi-" : "";
  return multi + (w < 700 ? "phone" : w < 1100 ? "tablet" : w < 1700 ? "laptop" : "desktop");
}

function savedPlaces(): Record<string, PanePlace> {
  const all = getSettings().workspaces?.places || {};
  const here = all[setup()];
  return here && typeof here === "object" ? here as Record<string, PanePlace> : {};
}

function rememberPlace(id: string, place: PanePlace) {
  lastPlace[id] = place;
  updateSettings((s) => {
    s.workspaces = s.workspaces || {};
    s.workspaces.places = { ...(s.workspaces.places || {}), [setup()]: { ...savedPlaces(), [id]: place } };
  });
}

function defaultLayout(api: DockviewApi) {
  api.clear();
  const s = setup();
  const narrow = s.endsWith("phone");
  api.addPanel({ id: "facsimile", component: "facsimile", title: "Facsimile", renderer: "always" });
  if (narrow) {
    for (const id of ["staff", "palette", "pages", "regions", "jobs", "shortcuts"])
      api.addPanel({ id, component: id, title: PANES[id].title, position: { referencePanel: "facsimile", direction: "within" }, inactive: true });
    return;
  }
  api.addPanel({ id: "staff", component: "staff", title: PANES.staff.title, renderer: "always", position: { referencePanel: "facsimile", direction: "below" }, initialHeight: 148 });
  api.addPanel({ id: "pages", component: "pages", title: "Pages", position: { referencePanel: "facsimile", direction: "left" }, initialWidth: 300 });
  api.addPanel({ id: "palette", component: "palette", title: "Palette", position: { referencePanel: "pages", direction: "within" }, inactive: true });
  api.addPanel({ id: "regions", component: "regions", title: "Regions", position: { referencePanel: "facsimile", direction: "right" }, initialWidth: 300 });
  api.addPanel({ id: "jobs", component: "jobs", title: "Jobs", position: { referencePanel: "regions", direction: "below" }, initialHeight: 200 });
  api.addPanel({ id: "shortcuts", component: "shortcuts", title: "Shortcuts", position: { referencePanel: "jobs", direction: "within" }, inactive: true });
}

function ensureAlwaysOn(api: DockviewApi, only?: string) {
  for (const id of ALWAYS_ON) {
    if ((only && id !== only) || api.getPanel(id)) continue;
    const place = defaultPlace(id, setup().endsWith("phone"));
    api.addPanel({
      id, component: id, title: PANES[id].title, renderer: PANES[id].renderer,
      position: place && api.getPanel(place.referencePanel) ? place : undefined,
      initialHeight: id === "staff" ? 148 : undefined,
    });
  }
}

function addClosedPane(api: DockviewApi, id: string) {
  if (api.getPanel(id) || !PANES[id]) return;
  const openIds = new Set(api.panels.map((p) => p.id));
  const place = pickPlace(id, lastPlace[id] || savedPlaces()[id], openIds, setup().endsWith("phone"));
  api.addPanel({
    id, component: id, title: PANES[id].title, renderer: PANES[id].renderer,
    position: place,
    initialHeight: id === "staff" ? 148 : id === "jobs" ? 200 : undefined,
    initialWidth: id === "pages" || id === "regions" ? 300 : undefined,
  });
}

function markAlwaysOnTabs() {
  for (const tab of document.querySelectorAll(".dv-tab")) {
    const title = (tab.textContent || "").trim();
    const always = title.startsWith("Facsimile") || title.startsWith(STAFF_PANE_TITLE);
    tab.classList.toggle("always-on", always);
  }
}

function applyStaffTitle(api: DockviewApi) {
  const panel = api.getPanel("staff");
  if (panel && panel.title !== STAFF_PANE_TITLE) panel.api.setTitle(STAFF_PANE_TITLE);
}

function layoutOf(saved: unknown): unknown {
  if (saved && typeof saved === "object" && saved !== null && "layout" in (saved as object)) {
    return (saved as { layout: unknown }).layout;
  }
  return saved;
}

function tryLoad(api: DockviewApi, layout: unknown): boolean {
  const json = layoutOf(layout);
  if (!json || typeof json !== "object") return false;
  restoring = true;
  try {
    api.fromJSON(json as any);
    ensureAlwaysOn(api);
    applyStaffTitle(api);
    if (layout && typeof layout === "object" && layout !== null && "palette" in (layout as object)) {
      savePaletteLayout(readPaletteLayout((layout as { palette: unknown }).palette));
    }
    return true;
  } catch (e) {
    console.warn("layout restore failed", e);
    return false;
  } finally {
    restoring = false;
  }
}

export function createWorkspace(el: HTMLElement, comps: Record<string, ComponentType>) {
  dock = createDockview(el, {
    theme: themeLight,
    createComponent: (o: { id: string; name: string }) => new PreactPane(comps[o.name] || (() => h("p", {}, "Unknown pane"))),
  } as any);
  const saved = (getSettings().workspaces?.auto || {})[setup()];
  if (saved && !tryLoad(dock, saved)) {
    toast("Your saved layout for this screen could not be restored, so the standard layout is shown.", "", "info");
    defaultLayout(dock);
  } else if (!saved) defaultLayout(dock);
  let current = setup();
  dock.onDidRemovePanel((panel) => {
    if (ALWAYS_ON.has(panel.id) && dock && !restoring) {
      ensureAlwaysOn(dock, panel.id);
      return;
    }
    const group = panel.group;
    const neighbour = group?.panels.find((p) => p.id !== panel.id);
    if (neighbour) rememberPlace(panel.id, { referencePanel: neighbour.id, direction: "within" });
  });
  markAlwaysOnTabs();
  dock.onDidLayoutChange(() => {
    markAlwaysOnTabs();
    if (restoring || !dock) return;
    const json = dock.toJSON();
    const key = setup();
    updateSettings((s) => {
      s.workspaces = s.workspaces || {};
      s.workspaces.auto = { ...(s.workspaces.auto || {}), [key]: json };
    });
  });
  let t: number | undefined;
  window.addEventListener("resize", () => {
    clearTimeout(t);
    t = window.setTimeout(() => {
      const s = setup();
      if (s === current || !dock) return;
      current = s;
      const layout = (getSettings().workspaces?.auto || {})[s];
      if (!layout || !tryLoad(dock, layout)) {
        restoring = true;
        try {
          defaultLayout(dock);
        } finally {
          restoring = false;
        }
      }
    }, 400);
  });
  return dock;
}

export const Workspaces = {
  setup,
  showPalette() {
    if (!dock) return;
    if (!dock.getPanel("palette")) addClosedPane(dock, "palette");
    const panel = dock.getPanel("palette");
    if (!panel) return;
    if (dock.hasMaximizedGroup() && !panel.api.isMaximized()) dock.exitMaximizedGroup();
    const group = panel.api.group.api;
    if (group.isCollapsed()) group.expand();
    const location = panel.api.location;
    if (location.type === "edge") dock.setEdgeGroupVisible(location.position, true);
    if (location.type === "popout") location.getWindow().focus();
    if (location.type === "floating" && panel.api.isGroupActive) {
      const other = dock.groups.find((g) => g.id !== panel.api.group.id && g.panels.length > 0);
      if (other) (other.activePanel || other.panels[0]).api.setActive();
    }
    panel.api.setActive();
  },
  paneOpen(id: string) {
    return !!dock?.getPanel(id);
  },
  hidePane(id: string) {
    if (!dock || ALWAYS_ON.has(id)) return;
    const panel = dock.getPanel(id);
    if (!panel) return;
    const neighbour = panel.group.panels.find((p) => p.id !== id);
    if (neighbour) rememberPlace(id, { referencePanel: neighbour.id, direction: "within" });
    panel.api.close();
  },
  togglePane(id: string) {
    if (ALWAYS_ON.has(id)) {
      this.showPane(id);
      return;
    }
    if (this.paneOpen(id)) this.hidePane(id);
    else this.showPane(id);
  },
  showPane(id: string) {
    if (!dock) return;
    if (!dock.getPanel(id)) addClosedPane(dock, id);
    dock.getPanel(id)?.api.setActive();
  },
  reset() {
    if (!dock) return;
    defaultLayout(dock);
  },
  saveNamed(name: string) {
    if (!dock) return;
    const packed = { layout: dock.toJSON(), palette: currentPaletteLayout(), places: savedPlaces() };
    updateSettings((s) => {
      s.workspaces = s.workspaces || {};
      s.workspaces.named = { ...(s.workspaces.named || {}), [name.slice(0, 80)]: packed };
    }, true);
    toast(`Layout “${name}” saved.`, "", "info");
  },
  loadNamed(name: string) {
    const l = getSettings().workspaces?.named?.[name];
    if (dock && !tryLoad(dock, l)) {
      toast("That layout could not be loaded; the standard layout is shown.");
      defaultLayout(dock);
    } else if (dock) {
      const json = dock.toJSON();
      updateSettings((s) => {
        s.workspaces = s.workspaces || {};
        s.workspaces.auto = { ...(s.workspaces.auto || {}), [setup()]: json };
      });
    }
  },
  deleteNamed(name: string) {
    updateSettings((s) => {
      if (s.workspaces?.named) delete s.workspaces.named[name];
    }, true);
  },
};

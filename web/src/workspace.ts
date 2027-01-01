// Pane layout: dockview (drag, resize, stack as tabs, split). Layouts are
// remembered per screen setup (phone, tablet, laptop, desktop, several screens).
//
// The left-hand group holds Pages, Project and Palette as tabs. A layout saved
// before the Palette tab existed still gains that tab, next to Pages.
// The staff pane sits under the facsimile. Its title lives in staff.ts so it
// can be renamed in one place. A layout saved before that pane existed still
// gains it, below the facsimile.
import { createDockview, themeLight, type DockviewApi, type IContentRenderer } from "dockview-core";
import { h, render, type ComponentType } from "preact";
import { getSettings, updateSettings } from "./settings";
import { STAFF_PANE_TITLE } from "./staff";
import { toast } from "./store";

export const PANES: Record<string, { title: string; renderer?: "always" }> = {
  pages: { title: "Pages" },
  facsimile: { title: "Facsimile", renderer: "always" },
  staff: { title: STAFF_PANE_TITLE, renderer: "always" },
  regions: { title: "Regions" },
  jobs: { title: "Jobs" },
  project: { title: "Project" },
  palette: { title: "Palette" },
  shortcuts: { title: "Shortcuts" },
};

export const ALWAYS_ON = new Set(["facsimile", "staff"]);
const lastPlace: Record<string, { referencePanel: string; direction: "within" | "left" | "right" | "above" | "below" }> = {};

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

function defaultLayout(api: DockviewApi) {
  api.clear();
  const s = setup();
  const narrow = s.endsWith("phone");
  api.addPanel({ id: "facsimile", component: "facsimile", title: "Facsimile", renderer: "always" });
  if (narrow) {
    for (const id of ["staff", "palette", "regions", "project", "jobs", "shortcuts"])
      api.addPanel({ id, component: id, title: PANES[id].title, position: { referencePanel: "facsimile", direction: "within" }, inactive: true });
    return;
  }
  api.addPanel({ id: "staff", component: "staff", title: PANES.staff.title, renderer: "always", position: { referencePanel: "facsimile", direction: "below" }, initialHeight: 148 });
  api.addPanel({ id: "project", component: "project", title: "Project", position: { referencePanel: "facsimile", direction: "left" }, initialWidth: 300 });
  api.addPanel({ id: "palette", component: "palette", title: "Palette", position: { referencePanel: "project", direction: "within" }, inactive: true });
  api.addPanel({ id: "regions", component: "regions", title: "Regions", position: { referencePanel: "facsimile", direction: "right" }, initialWidth: 300 });
  api.addPanel({ id: "jobs", component: "jobs", title: "Jobs", position: { referencePanel: "regions", direction: "below" }, initialHeight: 200 });
  api.addPanel({ id: "shortcuts", component: "shortcuts", title: "Shortcuts", position: { referencePanel: "jobs", direction: "within" }, inactive: true });
}

function ensureAllPanes(api: DockviewApi, only?: string) {
  for (const id of Object.keys(PANES)) {
    if ((only && id !== only) || api.getPanel(id)) continue;
    // An older saved layout has no Palette tab. Put the new tab in the same
    // group as Pages, so it appears where the user already looks for tools.
    if (id === "palette") {
      const pages = api.getPanel("pages");
      const facsimile = api.getPanel("facsimile");
      const ref = pages || facsimile;
      api.addPanel({
        id, component: id, title: PANES[id].title,
        position: ref ? { referencePanel: ref.id, direction: "within" } : undefined,
        inactive: true,
      });
      continue;
    }
    // An older saved layout has no staff pane. Put it under the facsimile.
    if (id === "staff") {
      const facsimile = api.getPanel("facsimile");
      api.addPanel({
        id, component: id, title: PANES[id].title, renderer: "always",
        position: facsimile ? { referencePanel: facsimile.id, direction: "below" } : undefined,
        initialHeight: 148,
      });
      continue;
    }
    api.addPanel({ id, component: id, title: PANES[id].title, renderer: PANES[id].renderer });
  }
}

function markAlwaysOnTabs() {
  for (const tab of document.querySelectorAll(".dv-tab")) {
    const title = (tab.textContent || "").trim();
    const always = title.startsWith("Facsimile") || title.startsWith(STAFF_PANE_TITLE);
    tab.classList.toggle("always-on", always);
  }
}

function applyStaffTitle(api: DockviewApi) {
  // A layout saved while the pane was titled "Staff" still holds that old
  // tab name. Put the current title back without moving any other pane.
  const panel = api.getPanel("staff");
  if (panel && panel.title !== STAFF_PANE_TITLE) panel.api.setTitle(STAFF_PANE_TITLE);
}

function tryLoad(api: DockviewApi, layout: unknown): boolean {
  if (!layout || typeof layout !== "object") return false;
  restoring = true;
  try {
    api.fromJSON(layout as any);
    ensureAllPanes(api);
    applyStaffTitle(api);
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
      ensureAllPanes(dock, panel.id);
      return;
    }
    const group = panel.group;
    const neighbour = group?.panels.find((p) => p.id !== panel.id);
    if (neighbour) lastPlace[panel.id] = { referencePanel: neighbour.id, direction: "within" };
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
  // Switching screen setup (e.g. window moved to a small screen): use that setup's layout.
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
  /** Show the Palette when the person asks to add a symbol. */
  showPalette() {
    if (!dock) return;
    // The person may have closed the Palette. Reopen it beside Pages without
    // reopening any other closed panes.
    if (!dock.getPanel("palette")) ensureAllPanes(dock, "palette");
    const panel = dock.getPanel("palette");
    if (!panel) return;
    // A different pane enlarged to fill the workspace would hide the Palette.
    if (dock.hasMaximizedGroup() && !panel.api.isMaximized()) dock.exitMaximizedGroup();
    const group = panel.api.group.api;
    if (group.isCollapsed()) group.expand();
    const location = panel.api.location;
    if (location.type === "edge") dock.setEdgeGroupVisible(location.position, true);
    if (location.type === "popout") location.getWindow().focus();
    // Selecting the tab brings the Palette in front of the other tabs in its
    // group. Activating a floating group also brings that window forward.
    if (location.type === "floating" && panel.api.isGroupActive) {
      const other = dock.groups.find((g) => g.id !== panel.api.group.id && g.panels.length > 0);
      // Dockview raises floating windows when their active state changes.
      // Briefly changing the active group therefore raises a Palette that
      // was already active but is covered by another floating window.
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
    if (neighbour) lastPlace[id] = { referencePanel: neighbour.id, direction: "within" };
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
    if (!dock.getPanel(id)) {
      const place = lastPlace[id];
      if (place && dock.getPanel(place.referencePanel)) {
        dock.addPanel({
          id, component: id, title: PANES[id].title, renderer: PANES[id].renderer,
          position: { referencePanel: place.referencePanel, direction: place.direction },
        });
      } else {
        ensureAllPanes(dock, id);
      }
    }
    dock.getPanel(id)?.api.setActive();
  },
  reset() {
    if (!dock) return;
    defaultLayout(dock);
  },
  saveNamed(name: string) {
    if (!dock) return;
    const json = dock.toJSON();
    updateSettings((s) => {
      s.workspaces = s.workspaces || {};
      s.workspaces.named = { ...(s.workspaces.named || {}), [name.slice(0, 80)]: json };
    }, true);
    toast(`Layout “${name}” saved.`, "", "info");
  },
  loadNamed(name: string) {
    const l = getSettings().workspaces?.named?.[name];
    if (dock && !tryLoad(dock, l)) {
      toast("That layout could not be loaded; the standard layout is shown.");
      defaultLayout(dock);
    } else if (dock) {
      // Remember it as this setup's layout too.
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

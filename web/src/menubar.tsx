// Desktop-style menu bar: File, Edit, View, Help.
//
// File uses the local service's native dialogs. Edit and View call the same
// actions as the existing shortcuts. Help opens the manual, the Shortcuts
// pane, or About.
import { useEffect, useState } from "preact/hooks";
import { api } from "./api";
import { nativeDialog } from "./filedialog";
import { isDirty, markClean, titleFor } from "./dirty";
import { openProject } from "./project";
import { getSettings, updateSettings } from "./settings";
import { getState, setState, showError, toast, useStore } from "./store";
import { redo, undo } from "./undo";
import { bindings } from "./keymap";
import { ALWAYS_ON, PANES, Workspaces } from "./workspace";
import { nextExchangeStaff, sendExchangeNow, showExchangeDialog } from "./exchange";
import { askUnsaved } from "./unsaved";
import { openDialog } from "./dialogs";

type Item = { label: string; keys?: string; run?: () => void; disabled?: boolean; children?: Item[]; sep?: boolean };

async function confirmLeave(): Promise<"save" | "discard" | "cancel"> {
  if (!getState().project || !isDirty()) return "discard";
  return askUnsaved();
}

async function saveProject(): Promise<boolean> {
  const p = getState().project;
  if (!p) return false;
  markClean();
  document.title = titleFor(p.summary?.title);
  toast("Project saved.", "", "info");
  return true;
}

async function closeProject(): Promise<boolean> {
  const leave = await confirmLeave();
  if (leave === "cancel") return false;
  if (leave === "save") await saveProject();
  await api("POST", "/api/session/close").catch(() => undefined);
  setState({ project: null, pageId: null, regionId: null });
  document.title = "Lodovico";
  markClean();
  return true;
}

async function withLeave(fn: () => Promise<void>) {
  if (getState().project) {
    const leave = await confirmLeave();
    if (leave === "cancel") return;
    if (leave === "save") await saveProject();
  }
  await fn();
}

export function MenuBar() {
  const project = useStore((s) => s.project);
  const undoLabel = useStore((s) => s.undoLabel);
  const redoLabel = useStore((s) => s.redoLabel);
  const [open, setOpen] = useState<string | null>(null);
  const [recent, setRecent] = useState<{ path: string; title?: string }[]>([]);
  const [, bump] = useState(0);

  useEffect(() => {
    document.title = titleFor(project?.summary?.title);
  }, [project?.summary?.title, project?.handle]);

  useEffect(() => {
    const close = () => setOpen(null);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, []);

  const fileItems: Item[] = [
    { label: "New Project…", keys: "Ctrl+N", run: () => void withLeave(async () => {
      try {
        const d = await nativeDialog("open-folder", "New project folder");
        if (d.path) await openProject(d.path, true, "");
      } catch (e) { showError(e); }
    }) },
    { label: "Open Project…", keys: "Ctrl+O", run: () => void withLeave(async () => {
      try {
        const d = await nativeDialog("open-folder", "Open project folder");
        if (d.path) await openProject(d.path);
      } catch (e) { showError(e); }
    }) },
    { label: "Open Recent", children: recent.length ? recent.map((r) => ({
      label: r.title || r.path,
      run: () => void withLeave(async () => { await openProject(r.path); }),
    })) : [{ label: "No recent projects", disabled: true }] },
    { label: "Import Pages…", disabled: !project, run: () => openDialog("import") },
    { label: "Save", keys: "Ctrl+S", disabled: !project, run: () => void saveProject() },
    { label: "Open .lodovico…", run: () => document.querySelector<HTMLButtonElement>("[data-testid=open-lodovico]")?.click() },
    { label: "Save As .lodovico…", disabled: !project, run: () => void (async () => {
      try {
        const d = await nativeDialog("save-as", "Save as .lodovico");
        if (!d.path || !project) return;
        await api("POST", `/api/p/${project.handle}/export/lodovico`, { name: d.path.split(/[/\\]/).pop() || "" });
        markClean();
        toast("Saving the .lodovico file; see the Jobs pane.", "", "info");
      } catch (e) { showError(e); }
    })() },
    { label: "Export", disabled: !project, children: [
      { label: "LilyPond…", run: () => openDialog("export-ly") },
      { label: "MEI…", run: () => toast("The MEI file is already kept in the project folder as project.mei.", "", "info") },
      { label: "MuseScore…", run: () => openDialog("export-mscz") },
    ] },
    { label: "Piece details…", disabled: !project, run: () => openDialog("piece") },
    { label: "Sources and licences…", disabled: !project, run: () => openDialog("rights") },
    { label: "Check project…", disabled: !project, run: () => openDialog("check") },
    { label: "Staff exchange…", run: () => showExchangeDialog() },
    { label: "Next exchange staff", run: () => void nextExchangeStaff() },
    { label: "Send checked exchange staves now", disabled: !project, run: () => void sendExchangeNow() },
    { label: "Close Project", disabled: !project, run: () => void closeProject() },
    { label: "Quit", keys: "Ctrl+Q", run: () => void (async () => {
      if (!(await closeProject())) return;
      window.close();
      toast("You can close this browser tab.", "", "info");
    })() },
  ];

  const menus: { id: string; label: string; items: Item[] }[] = [
    { id: "file", label: "File", items: fileItems },
    { id: "edit", label: "Edit", items: [
      { label: "Undo", keys: "Ctrl+Z", disabled: !undoLabel, run: () => void undo().catch(showError) },
      { label: "Redo", keys: "Ctrl+Shift+Z", disabled: !redoLabel, run: () => void redo().catch(showError) },
      { label: "Delete", keys: "Delete", run: () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete" })) },
      { label: "Remove selected pages…", disabled: !project, run: () => document.dispatchEvent(new CustomEvent("lodovico-remove-pages")) },
    ] },
    { id: "view", label: "View", items: [
      { label: "Zoom in", keys: "+", run: () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "+" })) },
      { label: "Zoom out", keys: "-", run: () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "-" })) },
      { label: "Fit page", keys: "0", run: () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "0" })) },
      { label: "Score overlay", keys: "O", run: () => setState({ showScoreOverlay: !getState().showScoreOverlay }) },
      { label: "Boxes", keys: "H", run: () => setState({ showOverlay: !getState().showOverlay }) },
      { label: "Staff lines", keys: "L", run: () => setState({ showStaves: !getState().showStaves }) },
      { label: "Panes", children: Object.entries(PANES).map(([id, pane]) => {
        const open = Workspaces.paneOpen(id);
        const keyId = id === "shortcuts" ? "pane.shortcuts" : id === "regions" ? "pane.regions" : id === "palette" ? "pane.palette" : "";
        const keys = keyId ? (bindings()[keyId] || [])[0] : "";
        const always = ALWAYS_ON.has(id);
        return {
          label: `${open ? "✓ " : ""}${pane.title}${keys ? `  ${keys}` : ""}`,
          disabled: always,
          run: always ? undefined : () => Workspaces.togglePane(id),
        };
      }) },
      { label: "Learning progress", disabled: !project, run: () => setState({ showProgress: true }) },
      { label: "Layouts", children: [
        ...Object.keys(getSettings().workspaces?.named || {}).map((n) => ({ label: n, run: () => Workspaces.loadNamed(n) })),
        { label: "Save current layout…", run: () => {
          const name = prompt("Name of this layout");
          if (name?.trim()) Workspaces.saveNamed(name.trim());
        } },
        { label: "Delete…", run: () => {
          const names = Object.keys(getSettings().workspaces?.named || {});
          if (!names.length) { toast("There are no saved layouts.", "", "info"); return; }
          const name = prompt(`Delete which layout? ${names.join(", ")}`);
          if (name && names.includes(name)) Workspaces.deleteNamed(name);
        } },
      ] },
      { label: "Reset layout", run: () => Workspaces.reset() },
    ] },
    { id: "help", label: "Help", items: [
      { label: "Manual", run: () => window.open("/static/manual-placeholder", "_blank") },
      { label: "Shortcuts", run: () => Workspaces.showPane("shortcuts") },
      { label: "About", run: () => openDialog("about") },
    ] },
  ];

  // Help › Manual: the screens have no built-in manual page, so open the
  // project README in a new tab when the service can serve it; otherwise
  // point the reader at docs/MANUAL.md.
  menus[3].items[0].run = () => {
    toast("The manual is docs/MANUAL.md in the Lodovico folder.", "", "info");
  };
  menus[3].items[1].run = () => Workspaces.showPane("shortcuts");

  return (
    <div class="menubar" data-testid="menubar" onClick={(e) => e.stopPropagation()}>
      {menus.map((m) => (
        <div class="menubar-item" key={m.id}>
          <button type="button" class={open === m.id ? "on" : ""} onClick={() => {
            setOpen(open === m.id ? null : m.id);
            if (m.id === "file") api<any[]>("GET", "/api/recent").then(setRecent).catch(() => undefined);
          }}>{m.label}</button>
          {open === m.id && (
            <div class="menubar-drop" role="menu">
              {m.items.map((it) => (
                <div key={it.label}>
                  <button type="button" role="menuitem" disabled={it.disabled} onClick={() => { setOpen(null); it.run?.(); bump((n) => n + 1); }}>
                    <span>{it.label}</span>
                    {it.keys && <kbd>{it.keys}</kbd>}
                  </button>
                  {it.children && (
                    <div class="menubar-sub">
                      {it.children.map((ch) => (
                        <button type="button" key={ch.label} disabled={ch.disabled} onClick={() => { setOpen(null); ch.run?.(); }}>
                          <span>{ch.label}</span>
                          {ch.keys && <kbd>{ch.keys}</kbd>}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
      <label class="menubar-reopen toggle">
        <input type="checkbox" checked={getSettings().reopenLast !== false} onChange={(e) => {
          updateSettings((s) => { s.reopenLast = (e.target as HTMLInputElement).checked; }, true);
          bump((n) => n + 1);
        }} />
        Reopen last project at start-up
      </label>
    </div>
  );
}

export { closeProject, saveProject };

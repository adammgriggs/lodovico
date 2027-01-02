// Lodovico screens: entry point.
//
// This file starts the panes, the keyboard, and the live connection to the
// local service. The learning-progress drawer is mounted here, outside the
// dock, so it can cover the window when asked and then disappear again.
import { render } from "preact";
import { MenuBar } from "./menubar";
import { PagesDialog } from "./pagedialog";
import { UpdateBanner } from "./updatebanner";
import { UnsavedDialog } from "./unsaved";
import { connectEvents, type Job } from "./api";
import { FacsimilePanel } from "./facsimile";
import { installKeyboard, onAction } from "./keymap";
import { Workspaces } from "./workspace";
import { installMidi } from "./midi";
import { enterMidi } from "./noteinput";
import { JobsPanel, PagesPanel, RegionsPanel, ShortcutsPanel } from "./panels";
import { PalettePanel } from "./paletteui";
import { StaffPanel } from "./staffpane";
import { ProgressDrawer } from "./progress";
import { LilypondTemplateWindow } from "./panels/lilypond-template";
import { ExchangeDialog, nextExchangeStaff, sendExchangeNow } from "./exchange";
import { MenuDialogs } from "./dialogs";
import { LodovicoFileSection } from "./lodovicofile";
import { forgetLayout, loadVocabulary, openProject, refresh } from "./project";
import { getSettings, loadSettings } from "./settings";
import { getState, setState, toast, useStore } from "./store";
import { createWorkspace } from "./workspace";

function Toasts() {
  const toasts = useStore((s) => s.toasts);
  const connected = useStore((s) => s.connected);
  return (
    <div class="toasts" aria-live="polite" data-testid="toasts">
      {toasts.map((t) => (
        <div class={`toast ${t.kind}`} onClick={() => setState((s) => ({ toasts: s.toasts.filter((x) => x.id !== t.id) }))}>
          <b>{t.message}</b>
          {t.hint && <div>{t.hint}</div>}
        </div>
      ))}
      {!connected && <div class="toast offline">Connecting to Lodovico…</div>}
    </div>
  );
}

window.addEventListener("error", (e) => {
  console.error(e.error || e.message);
  toast("Something went wrong on this screen.", "Reloading the page usually helps; your work is saved on every change.");
});
window.addEventListener("unhandledrejection", (e) => {
  console.error(e.reason);
  const m = (e.reason && e.reason.message) || "";
  toast(m || "Something went wrong on this screen.", (e.reason && e.reason.hint) || "");
});

let refreshTimer: number | undefined;
function onEvent(ev: any) {
  if (!ev || typeof ev !== "object") return;
  if (ev.type === "hello" && Array.isArray(ev.jobs)) {
    const jobs: Record<string, Job> = {};
    for (const j of ev.jobs) jobs[j.id] = j;
    setState({ jobs });
  } else if (ev.type === "job" && ev.job?.id) {
    const before = getState().jobs[ev.job.id];
    setState((s) => ({ jobs: { ...s.jobs, [ev.job.id]: ev.job } }));
    if (ev.job.status === "failed" && before?.status !== "failed" && ev.job.kind !== "tiles" && ev.job.kind !== "save-lodovico" && ev.job.kind !== "open-lodovico")
      toast(ev.job.error?.message || "A task failed.", ev.job.error?.hint || "");
    if (ev.job.status === "done" && ev.job.kind === "exchange-send" && ev.job.result?.sent)
      toast(`Sent ${ev.job.result.sent} staves.`, "", "info");
    if (ev.job.status === "failed" && ev.job.kind === "exchange-send")
      toast(ev.job.error?.message || "The staves could not be sent.", ev.job.error?.hint || "");
  } else if (ev.type === "layout" && ev.handle === getState().project?.handle) {
    forgetLayout(String(ev.page || ""));
    setState((s) => ({ layoutVersion: s.layoutVersion + 1 }));
    refresh();
  } else if (ev.type === "thumbs" && ev.handle === getState().project?.handle) {
    setState({ thumbTick: Number(ev.done) || 0 });
  } else if ((ev.type === "project" || ev.type === "tiles") && ev.handle === getState().project?.handle) {
    clearTimeout(refreshTimer);
    refreshTimer = window.setTimeout(() => refresh(), 150);
  }
}

async function start() {
  await loadSettings();
  if (getSettings().noteLanguage) setState({ noteLanguage: getSettings().noteLanguage });
  if (typeof getSettings().showScoreOverlay === "boolean") setState({ showScoreOverlay: !!getSettings().showScoreOverlay });
  if (typeof getSettings().showUnderlay === "boolean") setState({ showUnderlay: !!getSettings().showUnderlay });
  installKeyboard();
  onAction("pane.shortcuts", () => Workspaces.togglePane("shortcuts"));
  onAction("pane.regions", () => Workspaces.togglePane("regions"));
  onAction("pane.palette", () => Workspaces.togglePane("palette"));
  installMidi((midi) => {
    const t = document.activeElement as HTMLElement | null;
    if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return;
    enterMidi(midi);
  });
  const toastHost = document.getElementById("toasts")!;
  render(<Toasts />, toastHost);
  let progressHost = document.getElementById("progress");
  if (!progressHost) {
    progressHost = document.createElement("div");
    progressHost.id = "progress";
    document.body.appendChild(progressHost);
  }
  render(<ProgressDrawer />, progressHost);
  let lyHost = document.getElementById("ly-template");
  if (!lyHost) {
    lyHost = document.createElement("div");
    lyHost.id = "ly-template";
    document.body.appendChild(lyHost);
  }
  render(<LilypondTemplateWindow />, lyHost);
  let menuHost = document.getElementById("menubar");
  if (!menuHost) {
    menuHost = document.createElement("div");
    menuHost.id = "menubar";
    document.body.insertBefore(menuHost, document.body.firstChild);
  }
  render(<MenuBar />, menuHost);
  let pagesHost = document.getElementById("pages-dialog");
  if (!pagesHost) {
    pagesHost = document.createElement("div");
    pagesHost.id = "pages-dialog";
    document.body.appendChild(pagesHost);
  }
  render(<PagesDialog />, pagesHost);
  let updateHost = document.getElementById("update-banner");
  if (!updateHost) {
    updateHost = document.createElement("div");
    updateHost.id = "update-banner";
    document.body.appendChild(updateHost);
  }
  render(<UpdateBanner />, updateHost);
  let unsavedHost = document.getElementById("unsaved-dialog");
  if (!unsavedHost) {
    unsavedHost = document.createElement("div");
    unsavedHost.id = "unsaved-dialog";
    document.body.appendChild(unsavedHost);
  }
  render(<UnsavedDialog />, unsavedHost);
  let exchangeHost = document.getElementById("exchange-dialog");
  if (!exchangeHost) {
    exchangeHost = document.createElement("div");
    exchangeHost.id = "exchange-dialog";
    document.body.appendChild(exchangeHost);
  }
  render(<ExchangeDialog />, exchangeHost);
  let menuDialogHost = document.getElementById("menu-dialog");
  if (!menuDialogHost) {
    menuDialogHost = document.createElement("div");
    menuDialogHost.id = "menu-dialog";
    document.body.appendChild(menuDialogHost);
  }
  render(<MenuDialogs />, menuDialogHost);
  let lodoHost = document.getElementById("lodovico-file-host");
  if (!lodoHost) {
    lodoHost = document.createElement("div");
    lodoHost.id = "lodovico-file-host";
    document.body.appendChild(lodoHost);
  }
  render(<LodovicoFileSection />, lodoHost);
  loadVocabulary().catch(() => undefined); // symbol classes and licences, for the pickers
  createWorkspace(document.getElementById("dock")!, {
    pages: PagesPanel,
    facsimile: FacsimilePanel,
    staff: StaffPanel,
    regions: RegionsPanel,
    jobs: JobsPanel,
    palette: PalettePanel,
    shortcuts: ShortcutsPanel,
  });
  connectEvents(onEvent, (c) => {
    setState({ connected: c });
    if (c) refresh();
  });
  const last = getSettings().lastProject;
  if (last && getSettings().reopenLast !== false) await openProject(last).catch(() => undefined);
}

start().catch((e) => {
  console.error(e);
  document.body.innerHTML = "<p style='padding:2em;font-family:sans-serif'>Lodovico could not start this screen. Please reload the page.</p>";
});

// Read-only hooks for the automated browser tests.
import { actionFor, bindings } from "./keymap";
(window as any).__lodovicoTest = { bindings, actionFor, settings: getSettings };

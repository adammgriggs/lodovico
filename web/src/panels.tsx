// The smaller panes: pages, regions/inspector, jobs, project, shortcuts.
//
// Each pane now lives in its own file under panels/. This file still
// re-exports the same names, so the rest of the screens can keep importing
// from "./panels".
//
// The learning-progress drawer is not one of these panes. View › Learning
// progress opens it, so the numbers stay one click away without taking
// space from transcription.
export { PagesPanel } from "./panels/pages";
export { LicenceBadge } from "./panels/rights";
export { RegionsPanel } from "./panels/regions";
export { JobsPanel } from "./panels/jobs";
export { ShortcutsPanel } from "./panels/shortcuts";

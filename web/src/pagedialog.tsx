// Page picker: a compact control and a pop-up grid of thumbnails.
//
// Previous / next, a page-number box, and Pages… open the dialog. Inside
// the dialog the old Pages pane actions stay: filters, working set, pieces
// and sources. A click or arrow keys plus Enter chooses a page. Escape closes.
import { useEffect, useRef, useState } from "preact/hooks";
import { PagesPanel } from "./browser";
import { stepPage } from "./project";
import { getState, setState, useStore } from "./store";

let openFlag = false;
const listeners: Array<() => void> = [];
function notify() { for (const fn of listeners) fn(); }

export function pagesDialogOpen() { return openFlag; }
export function openPagesDialog() { openFlag = true; notify(); }
export function closePagesDialog() { openFlag = false; notify(); }

export function PageControl() {
  const project = useStore((s) => s.project);
  const pageId = useStore((s) => s.pageId);
  const pages = project?.pages || [];
  const index = Math.max(0, pages.findIndex((p) => p.id === pageId));
  const [text, setText] = useState(String(index + 1));
  useEffect(() => { setText(String(index + 1)); }, [index, pages.length]);
  if (!project) return null;
  const go = (n: number) => {
    const i = Math.max(0, Math.min(pages.length - 1, n - 1));
    if (pages[i]) setState({ pageId: pages[i].id, regionId: null });
  };
  return (
    <span class="page-control" data-testid="page-control">
      <button type="button" data-testid="page-prev" disabled={index <= 0} onClick={() => stepPage(-1)} title="Previous page (PageUp)">‹</button>
      <input
        class="page-number"
        data-testid="page-number"
        value={text}
        inputMode="numeric"
        aria-label="Page number"
        onInput={(e) => setText((e.target as HTMLInputElement).value)}
        onKeyDown={(e) => { if (e.key === "Enter") go(Number(text) || 1); }}
        onBlur={() => go(Number(text) || 1)}
      />
      <span class="pagelabel">/ {pages.length || 0}</span>
      <button type="button" data-testid="page-next" disabled={index >= pages.length - 1} onClick={() => stepPage(1)} title="Next page (PageDown)">›</button>
      <button type="button" data-testid="pages-open" onClick={() => openPagesDialog()}>Pages…</button>
    </span>
  );
}

export function PagesDialog() {
  const [, bump] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const fn = () => bump((n) => n + 1);
    listeners.push(fn);
    return () => { listeners.splice(listeners.indexOf(fn), 1); };
  }, []);
  useEffect(() => {
    if (!openFlag) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { closePagesDialog(); e.preventDefault(); }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [openFlag]);
  if (!openFlag) return null;
  return (
    <div class="pages-layer" data-testid="pages-dialog">
      <button type="button" class="pages-backdrop" aria-label="Close pages" onClick={() => closePagesDialog()} />
      <div class="pages-dialog" ref={box} role="dialog" aria-label="Pages">
        <div class="pages-dialog-head">
          <h2>Pages</h2>
          <button type="button" onClick={() => closePagesDialog()}>Close</button>
        </div>
        <PagesPanel />
        <p class="hint">Click a page to open it. Arrow keys move, Enter opens, Escape closes.</p>
      </div>
    </div>
  );
}

export function openPageByOffset(delta: number) {
  const s = getState();
  const pages = s.project?.pages || [];
  const i = pages.findIndex((p) => p.id === s.pageId);
  const n = Math.max(0, Math.min(pages.length - 1, (i < 0 ? 0 : i) + delta));
  if (pages[n]) setState({ pageId: pages[n].id, regionId: null });
}

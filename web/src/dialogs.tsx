// Small modal dialogs opened from the menu bar.
//
// Each dialog uses the same overlay style as the unsaved-changes window.
// File › Import Pages, Export, Piece details, Sources and licences, Check
// project, and Help › About all live here so the Project pane can go away.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Source } from "./api";
import { nativeDialog } from "./filedialog";
import { exportLy, exportMscz, refresh, savePiece } from "./project";
import { onLilypondTemplatesChanged, openLilypondTemplate, type LyPreset } from "./panels/lilypond-template";
import { getState, showError, toast, useStore } from "./store";
import { RightsSection } from "./panels/rights";
import { makePopup } from "./popup";

type DialogId = "import" | "export-ly" | "export-mscz" | "piece" | "rights" | "check" | "about" | "layout-save" | "layout-delete" | null;

const popup = makePopup();
let current: DialogId = null;
const listeners: Array<() => void> = [];

function notify() {
  for (const fn of listeners) fn();
}

export function openDialog(id: DialogId) {
  current = id;
  popup.open();
  notify();
}

export function closeDialog() {
  current = null;
  popup.close();
  notify();
}

export function menuDialogOpen() {
  return popup.isOpen();
}

async function uploadFiles(files: FileList | File[], pages: string, holding: string) {
  const h = getState().project?.handle;
  if (!h) return;
  const ids: string[] = [];
  for (const f of Array.from(files)) {
    try {
      const r = await api<any>("PUT", `/api/p/${h}/upload?name=${encodeURIComponent(f.name)}`, undefined, { raw: f, timeout: 30 * 60_000 });
      ids.push(r.upload);
    } catch (e) {
      showError(e);
    }
  }
  if (ids.length) {
    await api("POST", `/api/p/${h}/import/uploads`, { uploads: ids, pages: pages || null, holding: holding || null }).catch(showError);
    toast(`Importing ${ids.length} file(s); progress is in the Jobs pane.`, "", "info");
  }
}

function ImportDialog() {
  const project = useStore((s) => s.project);
  const [pages, setPages] = useState("");
  const [iiif, setIiif] = useState("");
  const [holding, setHolding] = useState(project?.holdings?.[0]?.id || "");
  const [lib, setLib] = useState<any[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => { api<any[]>("GET", "/api/library").then(setLib).catch(() => undefined); }, []);
  const h = project?.handle;
  if (!h) return <p>Open a project first.</p>;
  return (
    <>
      <p class="hint">Each file becomes a book, named after the file. Pages are numbered in order and added to the working set.</p>
      <label>Into source
        <select value={holding} onChange={(e) => setHolding((e.target as HTMLSelectElement).value)}>
          {(project?.holdings || []).map((s) => <option value={s.id}>{s.name}</option>)}
        </select>
      </label>
      <label>Pages to take (optional) <input value={pages} onInput={(e) => setPages((e.target as HTMLInputElement).value)} placeholder="e.g. 1-5,8" /></label>
      <div class="row">
        <input type="file" multiple ref={fileRef} accept=".png,.jpg,.jpeg,.tif,.tiff,.pdf,image/*,application/pdf" style={{ display: "none" }}
          onChange={(e) => { const f = (e.target as HTMLInputElement).files; if (f?.length) uploadFiles(f, pages, holding); (e.target as HTMLInputElement).value = ""; }} />
        <button type="button" onClick={() => fileRef.current?.click()}>Choose files…</button>
        <button type="button" onClick={async () => {
          try {
            const d = await nativeDialog("open-files", "Import pages");
            if (!d.paths.length) return;
            await api("POST", `/api/p/${h}/import/paths`, { files: d.paths, pages: pages || null, holding: holding || null });
            toast("Import started; see the Jobs pane.", "", "info");
          } catch (e) { showError(e); }
        }}>Import files from this computer…</button>
      </div>
      <label>IIIF manifest or image link <input value={iiif} onInput={(e) => setIiif((e.target as HTMLInputElement).value)} placeholder="https://…/manifest.json" /></label>
      <button type="button" disabled={!iiif.trim()} onClick={() => api("POST", `/api/p/${h}/import/iiif`, { url: iiif.trim(), pages: pages || null, holding: holding || null }).then(() => toast("IIIF import started; see the Jobs pane.", "", "info")).catch(showError)}>Import from IIIF</button>
      {!!lib.length && (
        <details>
          <summary>Demo library</summary>
          <ul class="recent">{lib.map((e) => {
            const take = pages || e.default_pages;
            return (
              <li key={e.id}><b>{e.title}</b><br /><small>{e.holder}, {e.shelfmark}</small><br />
                <button type="button" onClick={() => api("POST", `/api/p/${h}/import/iiif`, { url: e.manifest, pages: pages || null, holding: holding || null }).then(() => toast(`Importing ${take} from the library; see the Jobs pane.`, "", "info")).catch(showError)}>Import pages {take}</button>
              </li>
            );
          })}</ul>
        </details>
      )}
    </>
  );
}

function ExportDialog({ kind }: { kind: "ly" | "mscz" }) {
  const pageId = useStore((s) => s.pageId);
  const pieces = useStore((s) => s.project?.pieces || []);
  const pieceHere = pieces.find((p) => pageId && p.pages.includes(pageId));
  const [scope, setScope] = useState<"page" | "piece" | "all">("page");
  const [presets, setPresets] = useState<LyPreset[]>([]);
  const [active, setActive] = useState("default");
  useEffect(() => {
    if (kind !== "ly") return;
    const load = () => {
      api<{ active: string; templates: LyPreset[] }>("GET", "/api/lilypond-templates")
        .then((r) => { setPresets(r.templates || []); setActive(r.active || "default"); })
        .catch(() => undefined);
    };
    load();
    return onLilypondTemplatesChanged(load);
  }, [kind]);
  const body = scope === "page" ? { page: pageId } : scope === "piece" ? { piece: pieceHere?.id || "" } : null;
  return (
    <>
      <div class="row">
        <label class="toggle"><input type="radio" checked={scope === "page"} onChange={() => setScope("page")} /> This page</label>
        <label class="toggle"><input type="radio" checked={scope === "piece"} onChange={() => setScope("piece")} /> This piece</label>
        <label class="toggle"><input type="radio" checked={scope === "all"} onChange={() => setScope("all")} /> Whole project</label>
      </div>
      {kind === "ly" && (
        <label>Template
          <select value={active} onChange={async (e) => {
            const id = (e.target as HTMLSelectElement).value;
            try {
              await api("POST", "/api/lilypond-templates/active", { id });
              setActive(id);
            } catch (err) { showError(err); }
          }}>
            {presets.map((p) => <option value={p.id}>{p.name}</option>)}
          </select>
        </label>
      )}
      <div class="row">
        <button type="button" disabled={(scope === "page" && !pageId) || (scope === "piece" && !pieceHere)} onClick={async () => {
          if (kind === "ly") await exportLy(body);
          else await exportMscz(body);
          closeDialog();
        }}>Export</button>
        {kind === "ly" && <button type="button" onClick={() => openLilypondTemplate(body)}>LilyPond export template…</button>}
        <button type="button" class="ghost" onClick={closeDialog}>Cancel</button>
      </div>
    </>
  );
}

function PieceDialog() {
  const project = useStore((s) => s.project);
  const piece = project?.summary?.piece || {};
  const [form, setForm] = useState<any>({});
  useEffect(() => {
    const p = project?.summary?.piece || {};
    setForm({
      title: project?.summary?.title || "", composer: p.composer || "", parts: p.parts ?? "", part: p.part || "",
      imprint: p.imprint || "", year: p.year || "", place: p.place || "", library: p.library || "",
      shelfmark: p.shelfmark || "", notes: p.notes || "", language: p.language || "Latin",
    });
  }, [project?.handle]);
  if (!project) return null;
  const set = (key: string) => (e: Event) => setForm((f: any) => ({ ...f, [key]: (e.target as HTMLInputElement).value }));
  return (
    <>
      <label>Title <input value={form.title || ""} onInput={set("title")} /></label>
      <label>Composer <input value={form.composer || ""} onInput={set("composer")} /></label>
      <label>Number of parts <input inputMode="numeric" value={form.parts ?? ""} onInput={set("parts")} /></label>
      <label>Voice or part name <input value={form.part || ""} onInput={set("part")} /></label>
      <label>Print <input value={form.imprint || ""} onInput={set("imprint")} /></label>
      <label>Year <input value={form.year || ""} onInput={set("year")} /></label>
      <label>Place <input value={form.place || ""} onInput={set("place")} /></label>
      <label>Library <input value={form.library || ""} onInput={set("library")} /></label>
      <label>Shelfmark <input value={form.shelfmark || ""} onInput={set("shelfmark")} /></label>
      <label>Notes <textarea rows={3} value={form.notes || ""} onInput={set("notes")} /></label>
      <label>Language of the underlay <input value={form.language || "Latin"} onInput={set("language")} /></label>
      <button type="button" onClick={() => {
        const parts = String(form.parts || "").trim();
        savePiece({
          title: form.title || "", composer: form.composer || "", part: form.part || "",
          imprint: form.imprint || "", year: form.year || "", place: form.place || "",
          library: form.library || "", shelfmark: form.shelfmark || "", notes: form.notes || "",
          language: form.language || "Latin", parts: parts ? Number(parts) : null,
        });
        closeDialog();
      }}>Save piece details</button>
    </>
  );
}

function CheckDialog() {
  const h = useStore((s) => s.project?.handle);
  if (!h) return null;
  return (
    <div class="row">
      <button type="button" onClick={() => api("POST", `/api/p/${h}/validate`, { repair: false }).then(() => toast("Check finished.", "", "info")).catch(showError)}>Check project</button>
      <button type="button" onClick={() => { if (confirm("Repair the project? Anything removed is kept in the 'recovered' folder.")) api("POST", `/api/p/${h}/validate`, { repair: true }).catch(showError); }}>Check and repair</button>
    </div>
  );
}

function AboutDialog() {
  return (
    <div class="about">
      <p>Lodovico reads printed white mensural partbooks and choirbooks. Handwritten manuscripts are out of scope for now. Private project; all rights reserved by the project author.</p>
      <h3>Acknowledgements</h3>
      <p>Warm thanks to <a href="https://lilypond.org" target="_blank" rel="noopener noreferrer">LilyPond</a> and <a href="https://musescore.org" target="_blank" rel="noopener noreferrer">MuseScore Studio</a>, indispensable tools for engraving and editing music. Lodovico can export a MuseScore 3 file and a LilyPond file, and can import both kinds of edition.</p>
      <p><small>Built with OpenSeadragon, dockview and Preact. Parmesan outlines come from LilyPond's Emmentaler font. The figures 2 and 3 are drawn from Josefin Sans (SIL OFL 1.1).</small></p>
    </div>
  );
}

export function MenuDialogs() {
  const [, bump] = useState(0);
  const sources = useStore((s) => (s.project?.sources || []) as Source[]);
  useEffect(() => popup.subscribe(() => bump((n) => n + 1)), []);
  if (!popup.isOpen() || !current) return null;
  const title = current === "import" ? "Import pages" : current === "export-ly" ? "Export LilyPond" : current === "export-mscz" ? "Export MuseScore" : current === "piece" ? "Piece details" : current === "rights" ? "Sources and licences" : current === "check" ? "Check project" : "About Lodovico";
  return (
    <div class="pages-layer unsaved-layer" data-testid="menu-dialog">
      <button type="button" class="pages-backdrop" aria-label="Close" onClick={closeDialog} />
      <div class="pages-dialog unsaved-dialog menu-dialog" role="dialog" aria-modal="true">
        <h2>{title}</h2>
        {current === "import" && <ImportDialog />}
        {current === "export-ly" && <ExportDialog kind="ly" />}
        {current === "export-mscz" && <ExportDialog kind="mscz" />}
        {current === "piece" && <PieceDialog />}
        {current === "rights" && <RightsSection sources={sources} />}
        {current === "check" && <CheckDialog />}
        {current === "about" && <AboutDialog />}
        {current !== "export-ly" && current !== "export-mscz" && <div class="row unsaved-actions"><button type="button" class="ghost" onClick={closeDialog}>Close</button></div>}
      </div>
    </div>
  );
}

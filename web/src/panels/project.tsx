// The Project pane: open or create a project, add pages, piece details,
// licences, export, training data, workspaces, and About.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Source } from "../api";
import { exportLy, exportMscz, exportTraining, openProject, refresh, savePiece } from "../project";
import { onLilypondTemplatesChanged, openLilypondTemplate, type LyPreset } from "./lilypond-template";
import { getSettings } from "../settings";
import { getState, showError, toast, useStore } from "../store";
import { Workspaces } from "../workspace";
import { openLodovicoFile, LodovicoFileSection } from "../lodovicofile";
import { ProgressButton } from "../progress";
import { RightsSection } from "./rights";
import { nativeDialog } from "../filedialog";

// Export drawn, accepted and corrected symbols (with their provenance) as training data.
function ExportSection() {
  const pageId = useStore((s) => s.pageId);
  const pieces = useStore((s) => s.project?.pieces || []);
  const [scope, setScope] = useState<"page" | "working" | "piece" | "all">("working");
  const [piece, setPiece] = useState("");
  const [busy, setBusy] = useState(false);
  const [presets, setPresets] = useState<LyPreset[]>([]);
  const [activeTemplate, setActiveTemplate] = useState("default");
  const scopeBody = scope === "page" ? { page: pageId } : scope === "working" ? { working: true } : scope === "piece" ? { piece } : null;
  useEffect(() => {
    const load = () => {
      api<{ active: string; templates: LyPreset[] }>("GET", "/api/lilypond-templates")
        .then((r) => { setPresets(r.templates || []); setActiveTemplate(r.active || "default"); })
        .catch(() => undefined);
    };
    load();
    return onLilypondTemplatesChanged(load);
  }, []);
  return (
    <section data-testid="export-mscz">
      <h4>Export</h4>
      <p class="hint">A MuseScore 3 file (.mscz) or a LilyPond file (.ly) of the current reading: one staff, with the clef, time and key signatures, notes and rests, including your corrections. Open a MuseScore file in MuseScore 3.6 (not MuseScore 4). Breves and longs are written as themselves, not as tied whole notes. The LilyPond file keeps the original note values and writes the music as a variable above the score.</p>
      <div class="row">
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "page"} onChange={() => setScope("page")} />This page</label>
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "working"} onChange={() => setScope("working")} />Working set</label>
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "piece"} onChange={() => setScope("piece")} />One piece</label>
        <label class="toggle"><input type="radio" name="mscz-scope" checked={scope === "all"} onChange={() => setScope("all")} />Every page</label>
      </div>
      {scope === "piece" && (
        <label>Piece
          <select data-testid="export-piece" value={piece} onChange={(e) => setPiece((e.target as HTMLSelectElement).value)}>
            <option value="">Choose a piece</option>
            {pieces.map((p) => <option value={p.id}>{p.name}</option>)}
          </select>
        </label>
      )}
      <button disabled={busy || (scope === "page" && !pageId) || (scope === "piece" && !piece)} data-testid="export-mscz-btn"
        onClick={async () => {
          setBusy(true);
          try {
            await exportMscz(scope === "page" ? { page: pageId } : scope === "working" ? { working: true } : scope === "piece" ? { piece } : null);
          } finally { setBusy(false); }
        }}>
        {busy ? "Exporting…" : "Export MuseScore 3 (.mscz)…"}
      </button>
      <button disabled={busy || (scope === "page" && !pageId) || (scope === "piece" && !piece)} data-testid="export-ly-btn"
        onClick={async () => {
          setBusy(true);
          try {
            await exportLy(scopeBody);
          } finally { setBusy(false); }
        }}>
        {busy ? "Exporting…" : "Export LilyPond (.ly)…"}
      </button>
      <label>Template
        <select data-testid="ly-template-select" value={activeTemplate}
          onChange={async (e) => {
            const id = (e.target as HTMLSelectElement).value;
            try {
              await api("POST", "/api/lilypond-templates/active", { id });
              setActiveTemplate(id);
            } catch (err) { showError(err); }
          }}>
          {presets.map((p) => <option value={p.id}>{p.name}</option>)}
        </select>
      </label>
      <button type="button" data-testid="ly-template-btn" onClick={() => openLilypondTemplate(scopeBody)}>
        LilyPond export template…
      </button>
    </section>
  );
}

function TrainingSection() {
  const [out, setOut] = useState("");
  const [nc, setNc] = useState(false);
  return (
    <section data-testid="training">
      <h4>Training data</h4>
      <p class="hint">Exports what you drew, accepted and corrected on the working set (and what you rejected, as “not this” boxes), with each image's licence, to a folder outside the project. Pages left out of the working set are not included.</p>
      <div class="row">
        <button type="button" onClick={async () => {
          try {
            const d = await nativeDialog("open-folder", "Training output folder");
            if (d.path) setOut(d.path);
          } catch (e) { showError(e); }
        }}>Choose folder…</button>
      </div>
      <details class="path-fallback"><summary>Type a path instead</summary>
        <label>Folder <input value={out} placeholder="/full/path/to/dataset" onInput={(e) => setOut((e.target as HTMLInputElement).value)} data-testid="training-out" /></label>
      </details>
      <label class="toggle"><input type="checkbox" checked={nc} onChange={() => setNc(!nc)} />Include non-commercial images</label>
      <button disabled={!out.trim()} onClick={() => exportTraining(out.trim(), nc)} data-testid="training-export">Export training data</button>
    </section>
  );
}

// ---------------------------------------------------------------- project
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

function PieceFields() {
  const project = useStore((s) => s.project);
  const piece = project?.summary?.piece || {};
  const [form, setForm] = useState<any>({});
  const loaded = JSON.stringify(piece) + "\n" + (project?.summary?.title || "");
  useEffect(() => {
    const p = project?.summary?.piece || {};
    setForm({
      title: project?.summary?.title || "",
      composer: p.composer || "",
      parts: p.parts ?? "",
      part: p.part || "",
      imprint: p.imprint || "",
      year: p.year || "",
      place: p.place || "",
      library: p.library || "",
      shelfmark: p.shelfmark || "",
      notes: p.notes || "",
      language: p.language || "Latin",
    });
  }, [project?.handle, loaded]);
  if (!project) return null;
  const set = (key: string) => (e: Event) => setForm((f: any) => ({ ...f, [key]: (e.target as HTMLInputElement).value }));
  return (
    <section data-testid="piece-fields">
      <h4>This piece</h4>
      <p class="hint">Saved with the project, written into the MEI header, and (title, composer and part) into a MuseScore file.</p>
      <label>Title <input data-testid="piece-title" value={form.title || ""} onInput={set("title")} /></label>
      <label>Composer <input data-testid="piece-composer" value={form.composer || ""} onInput={set("composer")} /></label>
      <label>Number of parts <input data-testid="piece-parts" inputMode="numeric" value={form.parts ?? ""} onInput={set("parts")} /></label>
      <label>Voice or part name <input data-testid="piece-part" value={form.part || ""} onInput={set("part")} placeholder="Canto" /></label>
      <label>Print <input data-testid="piece-imprint" value={form.imprint || ""} onInput={set("imprint")} /></label>
      <label>Year <input data-testid="piece-year" value={form.year || ""} onInput={set("year")} /></label>
      <label>Place <input data-testid="piece-place" value={form.place || ""} onInput={set("place")} /></label>
      <label>Library <input data-testid="piece-library" value={form.library || ""} onInput={set("library")} /></label>
      <label>Shelfmark <input data-testid="piece-shelfmark" value={form.shelfmark || ""} onInput={set("shelfmark")} /></label>
      <label>Notes <textarea data-testid="piece-notes" rows={3} value={form.notes || ""} onInput={set("notes")} /></label>
      <label>Language of the underlay <input data-testid="piece-language" value={form.language || "Latin"} onInput={set("language")} placeholder="Latin" /></label>
      <button data-testid="piece-save" onClick={() => {
        const parts = String(form.parts || "").trim();
        savePiece({
          title: form.title || "", composer: form.composer || "", part: form.part || "",
          imprint: form.imprint || "", year: form.year || "", place: form.place || "",
          library: form.library || "", shelfmark: form.shelfmark || "", notes: form.notes || "",
          language: form.language || "Latin",
          parts: parts ? Number(parts) : null,
        });
      }}>Save piece details</button>
    </section>
  );
}

export function ProjectPanel() {
  const project = useStore((s) => s.project);
  const [path, setPath] = useState(getSettings().lastProject || "");
  const [title, setTitle] = useState("");
  const [recent, setRecent] = useState<any[]>([]);
  const [lib, setLib] = useState<any[]>([]);
  const [iiif, setIiif] = useState("");
  const [pages, setPages] = useState("");
  const [paths, setPaths] = useState("");
  const [importSource, setImportSource] = useState("");
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    api<any[]>("GET", "/api/recent").then(setRecent).catch(() => undefined);
    api<any[]>("GET", "/api/library").then(setLib).catch(() => undefined);
  }, [project?.handle]);
  const h = project?.handle;
  return (
    <div class="projectpane" data-testid="projectpane"
      onDragOver={(e) => { if (e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); setDrag(true); } }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => { setDrag(false); const f = e.dataTransfer?.files?.[0]; if (f) { e.preventDefault(); openLodovicoFile(f); } }}>
      {drag && <div class="dropnote" data-testid="drop-note">Drop a .lodovico file to open it as a new project</div>}
      <section>
        <h4>Project</h4>
        {project ? (
          <p data-testid="project-title"><b>{project.summary?.title || "(untitled)"}</b><br /><small>{project.summary?.path}</small><br />
            <small>{project.pages.length} page(s), {(project.holdings || []).length} source(s), {(project.books || []).length} book(s), {(project.working || []).length} in the working set</small></p>
        ) : <p class="hint">Type the folder of a project to open, or a new folder name to create one.</p>}
        <div class="row">
          <button type="button" data-testid="project-browse" onClick={async () => {
            try {
              const d = await nativeDialog("open-folder", "Project folder");
              if (d.path) setPath(d.path);
            } catch (e) { showError(e); }
          }}>Choose folder…</button>
        </div>
        <details class="path-fallback"><summary>Type a path instead</summary>
          <label>Folder <input value={path} onInput={(e) => setPath((e.target as HTMLInputElement).value)} placeholder="C:\Lodovico\Petrucci" data-testid="project-path" /></label>
        </details>
        <label>Title (new projects) <input value={title} onInput={(e) => setTitle((e.target as HTMLInputElement).value)} data-testid="project-title-input" /></label>
        <div class="row">
          <button disabled={!path.trim()} onClick={() => openProject(path.trim())} data-testid="open-project">Open</button>
          <button disabled={!path.trim()} onClick={() => openProject(path.trim(), true, title)} data-testid="create-project">Create</button>
        </div>
        {!!recent.length && (
          <details>
            <summary>Recent projects</summary>
            <ul class="recent">{recent.map((r) => <li><a href="#" onClick={(e) => { e.preventDefault(); setPath(r.path); openProject(r.path); }}>{r.title || r.path}</a><br /><small>{r.path}</small></li>)}</ul>
          </details>
        )}
      </section>
      <LodovicoFileSection />
      {h && (
        <section>
          <h4>Add pages</h4>
          <p class="hint">Each file becomes a book, named after the file. Pages are numbered in order and added to the working set. Choose a piece in the Pages pane when you only want to read a few.</p>
          <label>Into source
            <select data-testid="import-source" value={importSource || project?.holdings?.[0]?.id || ""} onChange={(e) => setImportSource((e.target as HTMLSelectElement).value)}>
              {(project?.holdings || []).map((s) => <option value={s.id}>{s.name} ({s.kind === "manuscript" ? "manuscript" : "print"})</option>)}
            </select>
          </label>
          <label>Pages to take (optional) <input value={pages} onInput={(e) => setPages((e.target as HTMLInputElement).value)} placeholder="e.g. 1-5,8" data-testid="import-pages" /></label>
          <div class="row">
            <input type="file" multiple ref={fileRef} accept=".png,.jpg,.jpeg,.tif,.tiff,.pdf,image/*,application/pdf" style={{ display: "none" }}
              onChange={(e) => { const f = (e.target as HTMLInputElement).files; if (f?.length) uploadFiles(f, pages, importSource || project?.holdings?.[0]?.id || ""); (e.target as HTMLInputElement).value = ""; }} data-testid="file-input" />
            <button onClick={() => fileRef.current?.click()}>Choose files…</button>
          </div>
          <div class="row">
            <button type="button" onClick={async () => {
              try {
                const d = await nativeDialog("open-files", "Import pages");
                if (!d.paths.length) return;
                await api("POST", `/api/p/${h}/import/paths`, { files: d.paths, pages: pages || null, holding: importSource || project?.holdings?.[0]?.id || null });
                toast("Import started; see the Jobs pane.", "", "info");
              } catch (e) { showError(e); }
            }}>Import files from this computer…</button>
          </div>
          <details class="path-fallback"><summary>Type a path instead</summary>
            <label>Or files on this computer (one path per line)
              <textarea rows={2} value={paths} onInput={(e) => setPaths((e.target as HTMLTextAreaElement).value)} /></label>
            <button disabled={!paths.trim()} onClick={() => api("POST", `/api/p/${h}/import/paths`, { files: paths.split(/\r?\n/).map((x) => x.trim()).filter(Boolean), pages: pages || null, holding: importSource || project?.holdings?.[0]?.id || null }).then(() => toast("Import started; see the Jobs pane.", "", "info")).catch(showError)}>Import these</button>
          </details>
          <label>Or a IIIF manifest / image link <input value={iiif} onInput={(e) => setIiif((e.target as HTMLInputElement).value)} placeholder="https://…/manifest.json" data-testid="iiif-url" /></label>
          <button disabled={!iiif.trim()} onClick={() => api("POST", `/api/p/${h}/import/iiif`, { url: iiif.trim(), pages: pages || null, holding: importSource || project?.holdings?.[0]?.id || null }).then(() => toast("IIIF import started; see the Jobs pane.", "", "info")).catch(showError)} data-testid="iiif-import">Import from IIIF</button>
          {!!lib.length && (
            <details data-testid="demo-library">
              <summary>Demo library</summary>
              <ul class="recent">{lib.map((e) => (
                <li><b>{e.title}</b><br /><small>{e.holder}, {e.shelfmark}</small><br />
                  <small>Licence: {e.rights?.note || e.rights?.licence}. At most {e.max_pages} pages at a time.</small><br />
                  <button onClick={() => api("POST", `/api/p/${h}/import/iiif`, { url: e.manifest, pages: pages || null, holding: importSource || project?.holdings?.[0]?.id || null }).then(() => toast(`Importing ${pages || e.default_pages} from the library; see the Jobs pane.`, "", "info")).catch(showError)}
                    data-testid={`library-${e.id}`}>Import pages {pages || e.default_pages}</button></li>))}</ul>
            </details>
          )}
        </section>
      )}
      {h && <PieceFields />}
      {h && <RightsSection sources={project!.sources || []} />}
      {h && (
        <section>
          <h4>Check</h4>
          <div class="row">
            <button onClick={() => api("POST", `/api/p/${h}/validate`, { repair: false }).catch(showError)}>Check project</button>
            <button onClick={() => { if (confirm("Repair the project? Anything removed is kept in the 'recovered' folder.")) api("POST", `/api/p/${h}/validate`, { repair: true }).catch(showError); }}>Check and repair</button>
            <button onClick={() => refresh()}>Reload</button>
          </div>
        </section>
      )}
      {h && <ExportSection />}
      {h && <TrainingSection />}
      {h && (
        <section data-testid="progress-entry">
          <h4>Learning progress</h4>
          <p class="hint">Opens a drawer of recognition counts, accuracy over time, and the symbols the reader still confuses. It stays closed while you transcribe.</p>
          <ProgressButton />
        </section>
      )}
      <WorkspaceSection />
      <AboutSection />
    </div>
  );
}

function AboutSection() {
  return (
    <section class="about" data-testid="about">
      <details>
        <summary>About Lodovico</summary>
        <p>Lodovico reads printed white mensural partbooks and choirbooks. Handwritten manuscripts are out of scope for now. Private project; all rights reserved by the project author.</p>
        <h5>Acknowledgements</h5>
        <p>
          Heartfelt thanks to <a href="https://imslp.org" target="_blank" rel="noopener noreferrer">IMSLP, the Petrucci Music Library</a>,
          whose freely shared scans make this work possible. So many of the prints studied with Lodovico are there
          because of its volunteers and contributors.
        </p>
        <p>None of IMSLP's material is part of Lodovico: no IMSLP scan is included or used to train it.</p>
        <p>
          Warm thanks also to <a href="https://lilypond.org" target="_blank" rel="noopener noreferrer">LilyPond</a> and{" "}
          <a href="https://musescore.org" target="_blank" rel="noopener noreferrer">MuseScore Studio</a>, indispensable
          tools for engraving and editing music. Lodovico can export a MuseScore 3 file (.mscz) of a voice reading from the Project pane, and can import both MuseScore and LilyPond editions. It can also export LilyPond (.ly) from the Project pane.
        </p>
        <p><small>Built with OpenSeadragon, dockview and Preact (see the README for their licences).</small></p>
      </details>
    </section>
  );
}

function WorkspaceSection() {
  const [name, setName] = useState("");
  const [, force] = useState(0);
  const named = Object.keys(getSettings().workspaces?.named || {});
  return (
    <section>
      <h4>Workspaces</h4>
      <p class="hint">Drag pane tabs to rearrange, stack or split them. The layout is remembered for this screen setup ({Workspaces.setup()}).</p>
      <div class="row">
        <input value={name} placeholder="Name" onInput={(e) => setName((e.target as HTMLInputElement).value)} data-testid="ws-name" />
        <button disabled={!name.trim()} onClick={() => { Workspaces.saveNamed(name.trim()); setName(""); force((n) => n + 1); }}>Save layout</button>
        <button onClick={() => Workspaces.reset()} data-testid="ws-reset">Reset layout</button>
      </div>
      {!!named.length && (
        <ul class="recent">{named.map((n) => (
          <li><a href="#" onClick={(e) => { e.preventDefault(); Workspaces.loadNamed(n); }}>{n}</a>{" "}
            <button class="ghost" onClick={() => { Workspaces.deleteNamed(n); force((x) => x + 1); }}>✕</button></li>
        ))}</ul>
      )}
    </section>
  );
}

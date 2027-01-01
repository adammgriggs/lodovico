// LilyPond export template window: edit the house style, keep named presets,
// and preview the current staff. All controls are clicks, typing, keyboard
// and native scrolling. Nothing here is dragged.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Layout, type PageReading } from "../api";
import { exportLy, loadLayout } from "../project";
import { makePopup } from "../popup";
import { getState, showError, toast, useStore } from "../store";

export type LyOptions = {
  pitches: "relative" | "absolute";
  opening_clef: "parallel" | "inside";
  key_time: "inside" | "global";
  breaks: boolean;
  tempo: boolean;
};

export type LyPreset = {
  id: string;
  name: string;
  text: string;
  options: LyOptions;
  read_only?: boolean;
};

type Scope = { page?: string | null; piece?: string | null; working?: boolean } | null;

const DEFAULT_OPTIONS: LyOptions = {
  pitches: "relative",
  opening_clef: "parallel",
  key_time: "inside",
  breaks: true,
  tempo: true,
};

const lyPopup = makePopup();
let listeners: Array<() => void> = [];
let exportScope: Scope = null;

export function lilypondTemplateOpen() {
  return lyPopup.isOpen();
}

export function openLilypondTemplate(scope: Scope = null) {
  exportScope = scope;
  lyPopup.open();
}

export function closeLilypondTemplate() {
  lyPopup.close();
}

export function currentLyExportScope() {
  return exportScope;
}

function notify() {
  for (const fn of listeners) fn();
}

export function onLilypondTemplatesChanged(fn: () => void) {
  listeners.push(fn);
  return () => { listeners = listeners.filter((x) => x !== fn); };
}

function sameOptions(a: LyOptions, b: LyOptions) {
  return a.pitches === b.pitches && a.opening_clef === b.opening_clef && a.key_time === b.key_time
    && a.breaks === b.breaks && a.tempo === b.tempo;
}

function RadioPair(props: {
  name: string; label: string;
  left: { value: string; label: string }; right: { value: string; label: string };
  value: string; onChange: (v: string) => void; disabled?: boolean;
}) {
  return (
    <fieldset class="ly-radios" disabled={props.disabled}>
      <legend>{props.label}</legend>
      <label class="toggle">
        <input type="radio" name={props.name} checked={props.value === props.left.value}
          onChange={() => props.onChange(props.left.value)} />
        {props.left.label}
      </label>
      <label class="toggle">
        <input type="radio" name={props.name} checked={props.value === props.right.value}
          onChange={() => props.onChange(props.right.value)} />
        {props.right.label}
      </label>
    </fieldset>
  );
}

export function LilypondTemplateWindow() {
  const [, bump] = useState(0);
  useEffect(() => {
    const off = lyPopup.subscribe(() => bump((n) => n + 1));
    const fn = () => bump((n) => n + 1);
    listeners.push(fn);
    return () => {
      off();
      listeners = listeners.filter((x) => x !== fn);
    };
  }, []);
  if (!lyPopup.isOpen()) return null;
  return <LilypondTemplateDialog />;
}

function LilypondTemplateDialog() {
  const pageId = useStore((s) => s.pageId);
  const regionId = useStore((s) => s.regionId);
  const project = useStore((s) => s.project);
  const dialogRef = useRef<HTMLDivElement>(null);
  const previewRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const restoreFocus = useRef<HTMLElement | null>(null);
  const previewSeq = useRef(0);

  const [presets, setPresets] = useState<LyPreset[]>([]);
  const [activeId, setActiveId] = useState("default");
  const [selectedId, setSelectedId] = useState("default");
  const [text, setText] = useState("");
  const [options, setOptions] = useState<LyOptions>(DEFAULT_OPTIONS);
  const [savedText, setSavedText] = useState("");
  const [savedOptions, setSavedOptions] = useState<LyOptions>(DEFAULT_OPTIONS);
  const [preview, setPreview] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [previewError, setPreviewError] = useState("");
  const [staff, setStaff] = useState<number | "">("");
  const [staves, setStaves] = useState<number[]>([]);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState("");

  const [pendingSelect, setPendingSelect] = useState<string | null>(null);
  const [closing, setClosing] = useState(false);
  const [nameMode, setNameMode] = useState<"new" | "duplicate" | "rename" | "save-as" | null>(null);
  const [nameValue, setNameValue] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const selected = presets.find((p) => p.id === selectedId) || presets[0];
  const dirty = text !== savedText || !sameOptions(options, savedOptions);
  const readOnly = !!selected?.read_only;

  async function reloadList(keepId?: string) {
    const data = await api<{ active: string; templates: LyPreset[] }>("GET", "/api/lilypond-templates");
    setPresets(data.templates || []);
    setActiveId(data.active || "default");
    const want = keepId || selectedId;
    const hit = (data.templates || []).find((t) => t.id === want) || data.templates[0];
    return { data, hit };
  }

  function applyPreset(p: LyPreset) {
    setSelectedId(p.id);
    setText(p.text);
    setOptions({ ...DEFAULT_OPTIONS, ...p.options });
    setSavedText(p.text);
    setSavedOptions({ ...DEFAULT_OPTIONS, ...p.options });
    setPendingSelect(null);
    setNameMode(null);
    setConfirmDelete(false);
  }

  useEffect(() => {
    restoreFocus.current = document.activeElement as HTMLElement | null;
    reloadList("default").then(({ hit }) => {
      if (hit) applyPreset(hit);
    }).catch((e) => { setLoadError(e?.message || "Could not load templates."); showError(e); });
    const first = dialogRef.current?.querySelector<HTMLElement>("button, [href], input, select, textarea");
    first?.focus();
    return () => { restoreFocus.current?.focus?.(); };
  }, []);

  useEffect(() => {
    const page = project?.pages.find((p) => p.id === pageId);
    if (!page) { setStaves([]); return; }
    Promise.all([
      loadLayout(page),
      api<PageReading>("GET", `/api/p/${project!.handle}/pages/${page.id}/reading`).catch(() => null),
    ]).then(([layout, reading]) => {
      const n = (layout as Layout | null)?.staves?.length || reading?.staves || 0;
      const list = Array.from({ length: n }, (_, i) => i + 1);
      setStaves(list);
      let chosen = list[0] || 1;
      if (regionId && reading?.symbols?.[regionId]?.staff) chosen = Number(reading.symbols[regionId].staff) || chosen;
      else if (reading?.symbols) {
        const withStaff = Object.values(reading.symbols).map((s) => s.staff).filter((s): s is number => !!s);
        if (withStaff.length) chosen = Math.min(...withStaff);
      }
      setStaff(chosen);
    }).catch(() => undefined);
  }, [pageId, regionId, project?.handle]);

  useEffect(() => {
    if (!project?.handle || !pageId || !text) return;
    const seq = ++previewSeq.current;
    const timer = window.setTimeout(() => {
      const body: Record<string, unknown> = {
        page: pageId,
        template: { text, options },
      };
      if (staff) body.staff = staff;
      else if (regionId) body.symbol = regionId;
      api<{ text: string; warnings: string[]; staff: number }>(
        "POST", `/api/p/${project.handle}/export/ly/preview`, body, { timeout: 60_000 },
      ).then((r) => {
        if (seq !== previewSeq.current) return;
        setPreview(r.text || "");
        setWarnings(r.warnings || []);
        setPreviewError("");
        if (r.staff) setStaff(r.staff);
      }).catch((e) => {
        if (seq !== previewSeq.current) return;
        setPreviewError(e?.message || "Preview failed.");
        setPreview("");
      });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [text, options, staff, pageId, project?.handle, regionId]);

  function requestSelect(id: string) {
    if (id === selectedId) return;
    if (dirty) { setPendingSelect(id); return; }
    const hit = presets.find((p) => p.id === id);
    if (hit) applyPreset(hit);
  }

  function requestClose() {
    if (dirty) { setClosing(true); return; }
    closeLilypondTemplate();
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!lyPopup.isOpen()) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        if (pendingSelect || closing || nameMode || confirmDelete) {
          setPendingSelect(null); setClosing(false); setNameMode(null); setConfirmDelete(false);
          return;
        }
        requestClose();
        return;
      }
      if (e.key !== "Tab" || !dialogRef.current) return;
      const nodes = [...dialogRef.current.querySelectorAll<HTMLElement>(
        "button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled)",
      )].filter((el) => el.offsetParent !== null || el === document.activeElement);
      if (!nodes.length) return;
      const first = nodes[0], last = nodes[nodes.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [dirty, pendingSelect, closing, nameMode, confirmDelete]);

  async function saveCurrent() {
    if (readOnly) return;
    setBusy(true);
    try {
      await api("PUT", `/api/lilypond-templates/${selectedId}`, { text, options });
      await api("POST", "/api/lilypond-templates/active", { id: activeId });
      setSavedText(text);
      setSavedOptions(options);
      await reloadList(selectedId);
      notify();
      toast("Saved the LilyPond template.", "", "info");
    } catch (e) { showError(e); }
    finally { setBusy(false); }
  }

  async function createNamed(mode: "new" | "duplicate" | "save-as") {
    const name = nameValue.trim();
    if (!name) return;
    setBusy(true);
    try {
      const created = await api<LyPreset>("POST", "/api/lilypond-templates", { name, text, options });
      const { hit } = await reloadList(created.id);
      if (hit) applyPreset(hit);
      notify();
      toast(`Saved '${created.name}'.`, "", "info");
    } catch (e) { showError(e); }
    finally { setBusy(false); setNameMode(null); }
  }

  async function renameNamed() {
    const name = nameValue.trim();
    if (!name || readOnly) return;
    setBusy(true);
    try {
      await api("PUT", `/api/lilypond-templates/${selectedId}`, { name });
      await reloadList(selectedId);
      notify();
    } catch (e) { showError(e); }
    finally { setBusy(false); setNameMode(null); }
  }

  async function deleteSelected() {
    if (readOnly) return;
    setBusy(true);
    try {
      const r = await api<{ active: string }>("DELETE", `/api/lilypond-templates/${selectedId}`);
      const { data, hit } = await reloadList(r.active || "default");
      const next = (data.templates || []).find((t) => t.id === (r.active || "default")) || hit;
      if (next) applyPreset(next);
      notify();
    } catch (e) { showError(e); }
    finally { setBusy(false); setConfirmDelete(false); }
  }

  async function useForExport() {
    setBusy(true);
    try {
      await api("POST", "/api/lilypond-templates/active", { id: selectedId });
      setActiveId(selectedId);
      notify();
      toast(`'${selected?.name || "Template"}' is now used for export.`, "", "info");
    } catch (e) { showError(e); }
    finally { setBusy(false); }
  }

  function resetDefault() {
    const built = presets.find((p) => p.id === "default");
    if (!built) return;
    setText(built.text);
    setOptions({ ...DEFAULT_OPTIONS, ...built.options });
  }

  async function copyPreview() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(preview);
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
        return;
      }
    } catch { /* fall through to selecting the text */ }
    previewRef.current?.focus();
    previewRef.current?.select();
    toast("Press Ctrl+C to copy the preview.", "", "info");
  }

  function exportPreset() {
    if (!selected) return;
    const payload = { version: 1, name: selected.name, text, options };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${selected.name.replace(/[^\w.-]+/g, "_") || "template"}.lodovico-lytemplate.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  async function importPreset(file: File) {
    try {
      const raw = JSON.parse(await file.text());
      const created = await api<LyPreset>("POST", "/api/lilypond-templates/import", raw);
      const { hit } = await reloadList(created.id);
      if (hit) applyPreset(hit);
      notify();
      toast(`Imported '${created.name}'.`, "", "info");
    } catch (e) { showError(e); }
  }

  async function exportNow() {
    setBusy(true);
    try {
      await exportLy(exportScope, { text, options });
    } finally { setBusy(false); }
  }

  const setOpt = (patch: Partial<LyOptions>) => setOptions((o) => ({ ...o, ...patch }));

  return (
    <div class="ly-layer" data-testid="ly-template-layer">
      <button type="button" class="ly-backdrop" aria-label="Close LilyPond export template" onClick={requestClose} />
      <div class="ly-dialog" role="dialog" aria-modal="true" aria-labelledby="ly-template-title"
        data-testid="ly-template-dialog" ref={dialogRef}>
        <header class="ly-head">
          <h2 id="ly-template-title">LilyPond export template</h2>
          <button type="button" class="ghost" data-testid="ly-template-close" onClick={requestClose}>Close</button>
        </header>
        {loadError && <p class="err">{loadError}</p>}
        {(pendingSelect || closing) && (
          <div class="check-prompt" data-testid="ly-discard-prompt">
            <span>Discard changes?</span>
            <button type="button" onClick={() => {
              if (closing) { setClosing(false); closeLilypondTemplate(); return; }
              const hit = presets.find((p) => p.id === pendingSelect);
              if (hit) applyPreset(hit);
            }}>Discard changes</button>
            <button type="button" onClick={() => { setPendingSelect(null); setClosing(false); }}>Keep editing</button>
          </div>
        )}
        <div class="ly-body">
          <aside class="ly-list" aria-label="Saved templates">
            <ul>
              {presets.map((p) => (
                <li key={p.id}>
                  <button type="button" class={p.id === selectedId ? "on" : ""}
                    data-testid={`ly-preset-${p.id}`}
                    onClick={() => requestSelect(p.id)}>
                    {p.name}
                    {p.id === activeId && <span class="badge" data-testid="ly-in-use">In use</span>}
                  </button>
                </li>
              ))}
            </ul>
            <div class="ly-list-actions">
              <button type="button" onClick={() => { setNameMode("new"); setNameValue(""); }}>New</button>
              <button type="button" onClick={() => { setNameMode("duplicate"); setNameValue((selected?.name || "Template") + " copy"); }}>Duplicate</button>
              <button type="button" disabled={readOnly} onClick={() => { setNameMode("rename"); setNameValue(selected?.name || ""); }}>Rename</button>
              <button type="button" class="danger" disabled={readOnly} onClick={() => setConfirmDelete(true)}>Delete</button>
              <button type="button" disabled={readOnly || busy} onClick={saveCurrent} data-testid="ly-save">Save</button>
              <button type="button" onClick={() => { setNameMode("save-as"); setNameValue(""); }}>Save as new…</button>
              <button type="button" disabled={busy} onClick={useForExport} data-testid="ly-use">Use for export</button>
              <button type="button" onClick={() => fileRef.current?.click()}>Import…</button>
              <button type="button" onClick={exportPreset}>Export…</button>
            </div>
            <input type="file" ref={fileRef} accept=".json,.lodovico-lytemplate.json,application/json" style={{ display: "none" }}
              onChange={(e) => { const f = (e.target as HTMLInputElement).files?.[0]; if (f) importPreset(f); (e.target as HTMLInputElement).value = ""; }} />
            {nameMode && (
              <div class="check-prompt">
                <label>Name <input value={nameValue} data-testid="ly-name" maxLength={80}
                  onInput={(e) => setNameValue((e.target as HTMLInputElement).value)} /></label>
                <button type="button" disabled={!nameValue.trim() || busy} onClick={() => {
                  if (nameMode === "rename") renameNamed();
                  else createNamed(nameMode);
                }}>OK</button>
                <button type="button" onClick={() => setNameMode(null)}>Cancel</button>
              </div>
            )}
            {confirmDelete && (
              <div class="check-prompt">
                <span>Delete '{selected?.name}'?</span>
                <button type="button" class="danger" onClick={deleteSelected}>Delete</button>
                <button type="button" onClick={() => setConfirmDelete(false)}>Keep</button>
              </div>
            )}
          </aside>
          <div class="ly-main">
            <div class="ly-options">
              <RadioPair name="ly-pitches" label="Pitches"
                left={{ value: "relative", label: "Relative" }} right={{ value: "absolute", label: "Absolute" }}
                value={options.pitches} onChange={(v) => setOpt({ pitches: v as LyOptions["pitches"] })} />
              <RadioPair name="ly-clef" label="Opening clef"
                left={{ value: "parallel", label: "Alongside the music (parallel)" }}
                right={{ value: "inside", label: "Inside the music" }}
                value={options.opening_clef} onChange={(v) => setOpt({ opening_clef: v as LyOptions["opening_clef"] })} />
              <RadioPair name="ly-key" label="Key and mensuration"
                left={{ value: "inside", label: "Inside the music" }}
                right={{ value: "global", label: "Separate global variable" }}
                value={options.key_time} onChange={(v) => setOpt({ key_time: v as LyOptions["key_time"] })} />
              <RadioPair name="ly-breaks" label="Original line breaks"
                left={{ value: "yes", label: "Write separately" }} right={{ value: "no", label: "Leave out" }}
                value={options.breaks ? "yes" : "no"} onChange={(v) => setOpt({ breaks: v === "yes" })} />
              <RadioPair name="ly-tempo" label="Tempo for MIDI"
                left={{ value: "yes", label: "Include, hidden" }} right={{ value: "no", label: "Leave out" }}
                value={options.tempo ? "yes" : "no"} onChange={(v) => setOpt({ tempo: v === "yes" })} />
            </div>
            <label>Template
              <textarea class="ly-editor" data-testid="ly-template-text" rows={16} value={text} spellcheck={false}
                onInput={(e) => setText((e.target as HTMLTextAreaElement).value)} />
            </label>
            <div class="row">
              <button type="button" onClick={resetDefault}>Reset to default</button>
              <button type="button" onClick={copyPreview}>{copied ? "Copied" : "Copy"}</button>
              <label class="ly-staff">Staff
                <select data-testid="ly-staff" value={staff === "" ? "" : String(staff)}
                  onChange={(e) => setStaff(Number((e.target as HTMLSelectElement).value) || "")}>
                  {staves.map((n) => <option value={String(n)}>Staff {n}</option>)}
                </select>
              </label>
              <button type="button" disabled={busy || !project} onClick={exportNow} data-testid="ly-window-export">Export LilyPond (.ly)…</button>
            </div>
            {previewError && <p class="err" data-testid="ly-preview-error">{previewError}</p>}
            {!!warnings.length && <p class="warn" data-testid="ly-preview-warnings">{warnings.join(" ")}</p>}
            <label>Preview
              <textarea class="ly-preview" data-testid="ly-preview" rows={12} readOnly ref={previewRef} value={preview} />
            </label>
            <p class="hint">Preview uses the current staff and does not write a file. Lodovico does not run LilyPond; compile the exported file yourself. Export from this window uses the working copy, even if it is not saved.</p>
          </div>
        </div>
      </div>
    </div>
  );
}

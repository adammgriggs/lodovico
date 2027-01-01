// "Save as .lodovico…" and "Open .lodovico…": a whole project in one file, from the Project pane.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, ApiError, uploadWithProgress, type Job, type Upload } from "./api";
import { openProject } from "./project";
import { getState, showError, toast, useStore } from "./store";
import { flushPending } from "./undo";
import { nativeDialog } from "./filedialog";

type Info = { kind: string; format_version: number; title: string; pages: number; sources: number; size: number; has_autosave: boolean };
type Step =
  | { s: "idle" }
  | { s: "saving"; job: Job | null; text: string }
  | { s: "uploading"; name: string; sent: number; total: number }
  | { s: "checking"; name: string }
  | { s: "confirm"; upload: string; name: string; info: Info; folder: string; path: string; note: string }
  | { s: "opening"; job: Job | null; name: string }
  | { s: "mismatch"; upload: string; path: string; name: string; files: { file: string; kind: string; what: string }[]; message: string }
  | { s: "error"; message: string; hint: string };

const POLL_MS = 300;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const mb = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(0.1, n / 1e6).toFixed(1)} MB`);

export function isDroppedProject(files: FileList | null | undefined): File | null {
  return files && files.length ? files[0] : null;
}

// Hold the component's controls in one place so the Project pane stays small.
let startOpenHook: ((f: File) => void) | null = null;
export function openLodovicoFile(f: File): void {
  startOpenHook?.(f);
}

export function LodovicoFileSection() {
  const project = useStore((s) => s.project);
  const [step, setStep] = useState<Step>({ s: "idle" });
  const [limit, setLimit] = useState(0);
  const up = useRef<Upload<any> | null>(null);
  const cancelled = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const busy = step.s === "saving" || step.s === "uploading" || step.s === "checking" || step.s === "opening";

  useEffect(() => {
    api<any>("GET", "/api/archive/info").then((r) => setLimit(r.max_upload_bytes || 0)).catch(() => undefined);
    startOpenHook = (f) => void startOpen(f);
    return () => { startOpenHook = null; };
  });

  const fail = (e: unknown) => {
    const a = e as ApiError;
    if (cancelled.current || a?.status === -1) { setStep({ s: "idle" }); return; }
    setStep({ s: "error", message: a?.message || "Something went wrong.", hint: a?.hint || "" });
  };

  // Wait for a job, showing its progress; resolves with the finished job.
  async function follow(id: string, show: (j: Job) => void): Promise<Job> {
    for (;;) {
      const j = await api<Job>("GET", `/api/jobs/${id}`);
      show(j);
      if (j.status === "done" || j.status === "failed" || j.status === "cancelled") return j;
      await sleep(POLL_MS);
    }
  }

  async function save() {
    const h = getState().project?.handle;
    if (!h || busy) return;
    cancelled.current = false;
    let jobId = "";
    try {
      setStep({ s: "saving", job: null, text: "Finishing your latest edits…" });
      await flushPending();                       // every edit already started reaches the project first
      const started = await api<Job>("POST", `/api/p/${h}/export/lodovico`, {});
      jobId = started.id;
      const job = await follow(jobId, (j) => setStep({ s: "saving", job: j, text: j.message || "Packing the project…" }));
      if (job.status === "cancelled") { setStep({ s: "idle" }); return; }
      if (job.status === "failed") throw new ApiError(job.error?.message || "The file could not be made.", job.error?.hint || "");
      const a = document.createElement("a");
      a.href = `/api/exports/${job.result.download}`;
      a.download = job.result.name;
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setStep({ s: "idle" });
      toast(`Saved '${job.result.name}' (${mb(job.result.size)}) to your downloads.`, "It holds the originals, your corrections and any unsaved work.", "info");
    } catch (e) {
      fail(e);
    }
  }

  async function startOpen(f: File) {
    if (busy) return;
    cancelled.current = false;
    if (f.size === 0) return setStep({ s: "error", message: `The file '${f.name}' is empty (0 bytes).`, hint: "Choose the .lodovico file again." });
    if (limit && f.size > limit)
      return setStep({ s: "error", message: `'${f.name}' (${mb(f.size)}) is larger than the limit for opening in the browser (${mb(limit)}).`, hint: "Open it from a terminal instead: lodovico unpack FILE.lodovico" });
    let uploadId = "";
    try {
      setStep({ s: "uploading", name: f.name, sent: 0, total: f.size });
      up.current = uploadWithProgress(`/api/archive/upload?name=${encodeURIComponent(f.name)}`, f, (sent, total) => setStep({ s: "uploading", name: f.name, sent, total }));
      const r = await up.current.promise;
      uploadId = r.upload;
      up.current = null;
      setStep({ s: "checking", name: f.name });
      const ins = await api<any>("POST", "/api/archive/inspect", { upload: uploadId });
      setStep({ s: "confirm", upload: uploadId, name: f.name, info: ins.info, folder: ins.folder, path: ins.suggestion, note: "" });
    } catch (e) {
      up.current = null;
      fail(e);
    }
  }

  async function doOpen(upload: string, name: string, path: string, acceptDamaged: boolean, info?: Info, folder = "") {
    cancelled.current = false;
    try {
      const started = await api<Job>("POST", "/api/archive/open", { upload, path, accept_damaged: acceptDamaged });
      setStep({ s: "opening", job: started, name });
      const job = await follow(started.id, (j) => setStep({ s: "opening", job: j, name }));
      if (job.status === "cancelled") { setStep({ s: "idle" }); return; }
      if (job.status === "failed") {
        const er: any = job.error || {};
        if (er.error === "ChecksumMismatch")
          return setStep({ s: "mismatch", upload, path, name, files: er.mismatches || [], message: er.message || "" });
        if (er.error === "ProjectExists" && info)
          return setStep({ s: "confirm", upload, name, info, folder, path: er.suggestion || path, note: "That name was just taken; another is suggested." });
        throw new ApiError(er.message || "The file could not be opened.", er.hint || "");
      }
      const ok = await openProject(job.result.path);
      setStep({ s: "idle" });
      if (ok) {
        const notes: string[] = job.result.notes || [];
        toast(`Opened '${job.result.info?.title || name}' as a new project.`, [`Checked ${job.result.checked} file(s) against their checksums.`, ...notes].join(" "), "info");
      }
    } catch (e) {
      const a = e as ApiError;
      if (a?.status === 400 && a.data?.suggestion && info)
        return setStep({ s: "confirm", upload, name, info, folder, path: a.data.suggestion, note: `${a.message} Another name is suggested.` });
      fail(e);
    }
  }

  function cancel() {
    cancelled.current = true;
    if (step.s === "uploading") up.current?.abort();
    if ((step.s === "saving" || step.s === "opening") && step.job) api("POST", `/api/jobs/${step.job.id}/cancel`, {}).catch(() => undefined);
    if (step.s === "confirm" || step.s === "mismatch") api("DELETE", `/api/archive/incoming/${step.upload}`).catch(() => undefined);
    if (step.s === "confirm" || step.s === "mismatch" || step.s === "error" || step.s === "checking") setStep({ s: "idle" });
  }

  const pct = (j: Job | null) => (j && j.total > 0 ? Math.min(100, Math.round((100 * j.done) / j.total)) : 0);
  return (
    <section data-testid="lodovico-file">
      <h4>Project file</h4>
      <p class="hint">A <b>.lodovico</b> file holds a whole project (originals, corrections, notes and any unsaved work) in one file you can keep, copy or send.</p>
      <div class="row">
        <button disabled={!project || busy} onClick={save} data-testid="save-lodovico" title="Download this project as one .lodovico file">Save as .lodovico…</button>
        <input type="file" ref={input} accept=".lodovico,.zip,application/zip,application/x-lodovico-project" style={{ display: "none" }} data-testid="open-lodovico-input"
          onChange={(e) => { const f = (e.target as HTMLInputElement).files?.[0]; (e.target as HTMLInputElement).value = ""; if (f) startOpen(f); }} />
        <button disabled={busy} onClick={() => input.current?.click()} data-testid="open-lodovico">Open .lodovico…</button>
      </div>
      <div class="lodovico-status" data-testid="lodovico-status" aria-live="polite">
        {step.s === "saving" && (<>
          <p>{step.text}</p><progress max={100} value={pct(step.job)} />
          <div class="row"><button class="ghost" onClick={cancel} data-testid="lodovico-cancel">Cancel</button></div></>)}
        {step.s === "uploading" && (<>
          <p>Sending '{step.name}' to Lodovico… {mb(step.sent)} of {mb(step.total)}</p>
          <progress max={Math.max(1, step.total)} value={step.sent} />
          <div class="row"><button class="ghost" onClick={cancel} data-testid="lodovico-cancel">Cancel</button></div></>)}
        {step.s === "checking" && <p>Checking '{step.name}'…</p>}
        {step.s === "confirm" && (<form data-testid="lodovico-confirm" onSubmit={(e) => { e.preventDefault(); doOpen(step.upload, step.name, step.path.trim(), false, step.info, step.folder); }}>
          <p><b>{step.info.title || "(untitled)"}</b><br />
            <small>{step.info.pages} page(s), {step.info.sources} original(s){step.info.has_autosave ? ", with unsaved work" : ""}
              {step.info.kind === "legacy" ? " · an older .zip pack" : ` · file format ${step.info.format_version}`}</small></p>
          {step.note && <p class="err">{step.note}</p>}
          <div class="row">
            <button type="button" onClick={async () => {
              try {
                const d = await nativeDialog("open-folder", "Open as a new project in this folder");
                if (d.path) setStep({ ...step, path: d.path });
              } catch (e) { showError(e); }
            }}>Choose folder…</button>
          </div>
          <details class="path-fallback"><summary>Type a path instead</summary>
            <label>Open as a new project in this folder
              <input value={step.path} data-testid="lodovico-dest" onInput={(e) => setStep({ ...step, path: (e.target as HTMLInputElement).value })} /></label>
          </details>
          <p class="hint">An existing project is never overwritten. Lodovico checks every original against its checksum.</p>
          <div class="row">
            <button type="submit" disabled={!step.path.trim()} data-testid="lodovico-open-confirm">Open as new project</button>
            <button type="button" class="ghost" onClick={cancel} data-testid="lodovico-cancel">Cancel</button>
          </div></form>)}
        {step.s === "opening" && (<>
          <p>Opening '{step.name}'… {step.job?.message ? <small>{step.job.message}</small> : null}</p><progress max={100} value={pct(step.job)} />
          <div class="row"><button class="ghost" onClick={cancel} data-testid="lodovico-cancel">Cancel</button></div></>)}
        {step.s === "mismatch" && (<div data-testid="lodovico-mismatch">
          <p class="err">{step.message}</p>
          <ul class="recent">{step.files.slice(0, 8).map((f) => <li>{f.what} <small>({f.kind})</small></li>)}</ul>
          <p class="hint">Nothing has been opened. If the file was damaged in transit, get it again. If you know it was changed on purpose, you can open it anyway; the affected pages may not display.</p>
          <div class="row">
            <button onClick={() => doOpen(step.upload, step.name, step.path, true)} data-testid="lodovico-open-anyway">Open anyway</button>
            <button class="ghost" onClick={cancel} data-testid="lodovico-cancel">Cancel</button></div></div>)}
        {step.s === "error" && (<div class="err" data-testid="lodovico-error" role="alert"><p>{step.message}</p>{step.hint && <p><small>{step.hint}</small></p>}
          <div class="row"><button class="ghost" onClick={() => setStep({ s: "idle" })}>OK</button></div></div>)}
      </div>
    </section>
  );
}

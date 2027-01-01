// Staff-exchange dialog and the actions that fetch or send staves.
//
// The access key is typed here and sent once to the local service. The
// screens only learn whether a key is already saved. The key is never kept
// in the browser.
import { useEffect, useState } from "preact/hooks";
import { api, type Job } from "./api";
import { openProject, refresh } from "./project";
import { getState, setState, showError, toast } from "./store";

let openDialog = false;
const listeners = new Set<() => void>();

export function showExchangeDialog() {
  openDialog = true;
  listeners.forEach((fn) => fn());
}

function hideExchangeDialog() {
  openDialog = false;
  listeners.forEach((fn) => fn());
}

async function waitJob(job: Job, timeoutMs = 120000): Promise<Job> {
  const start = Date.now();
  let cur = job;
  while (cur.status === "queued" || cur.status === "running") {
    if (Date.now() - start > timeoutMs) throw new Error("The staff-exchange task took too long.");
    await new Promise((r) => setTimeout(r, 400));
    cur = await api<Job>("GET", `/api/jobs/${job.id}`);
  }
  return cur;
}

export async function nextExchangeStaff() {
  try {
    const job = await api<Job>("POST", "/api/exchange/next", {});
    toast("Fetching the next exchange staff…", "", "info");
    const done = await waitJob(job);
    if (done.status !== "done") {
      throw new Error(done.error?.message || "The next staff could not be fetched.");
    }
    const path = done.result?.path;
    const page = done.result?.page;
    if (path) await openProject(path);
    if (page) setState({ pageId: page });
    await refresh();
  } catch (e) {
    showError(e);
  }
}

export async function sendExchangeNow() {
  const project = getState().project;
  if (!project) return;
  try {
    const job = await api<Job>("POST", `/api/p/${project.handle}/exchange/send`, {});
    toast("Sending checked exchange staves…", "", "info");
    const done = await waitJob(job, 180000);
    if (done.status !== "done") {
      toast(done.error?.message || "The staves could not be sent.", done.error?.hint || "", "error");
      return;
    }
    const n = done.result?.sent || 0;
    toast(`Sent ${n} staves.`, "", "info");
    await refresh();
  } catch (e: any) {
    toast(e?.message || "The staves could not be sent.", e?.hint || "", "error");
  }
}

export function ExchangeDialog() {
  const [, bump] = useState(0);
  const [repo, setRepo] = useState("adammgriggs/lodovico-exchange");
  const [key, setKey] = useState("");
  const [keySet, setKeySet] = useState(false);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    const fn = () => bump((n) => n + 1);
    listeners.add(fn);
    return () => { listeners.delete(fn); };
  }, []);

  useEffect(() => {
    if (!openDialog) return;
    api<{ repo: string; key_set: boolean }>("GET", "/api/exchange/settings").then((s) => {
      setRepo(s.repo || "adammgriggs/lodovico-exchange");
      setKeySet(!!s.key_set);
      setKey("");
      setNote("");
    }).catch(showError);
  }, [openDialog, bump]);

  if (!openDialog) return null;

  const save = async () => {
    setBusy("Saving…");
    try {
      const body: { repo: string; key?: string } = { repo };
      if (key.trim()) body.key = key.trim();
      const s = await api<{ repo: string; key_set: boolean }>("PUT", "/api/exchange/settings", body);
      setKeySet(!!s.key_set);
      setKey("");
      setNote("Saved. The key stays on this computer only.");
    } catch (e) {
      showError(e);
    } finally {
      setBusy("");
    }
  };

  const test = async () => {
    setBusy("Testing…");
    setNote("");
    try {
      await save();
      const job = await api<Job>("POST", "/api/exchange/test", {});
      const done = await waitJob(job);
      if (done.status !== "done") {
        setNote(done.error?.message || "The connection test failed.");
      } else {
        setNote("The connection works.");
      }
    } catch (e: any) {
      setNote(e?.message || "The connection test failed.");
    } finally {
      setBusy("");
    }
  };

  return (
    <div class="pages-layer unsaved-layer" data-testid="exchange-dialog">
      <button type="button" class="pages-backdrop" aria-label="Close" onClick={hideExchangeDialog} />
      <div class="pages-dialog unsaved-dialog exchange-dialog">
        <h2>Staff exchange</h2>
        <p class="hint">
          Fetch published staves one at a time, correct them, and tick each staff.
          After ten ticked staves Lodovico sends them back. The access key stays on this computer only.
        </p>
        <label>
          Repository
          <input value={repo} onInput={(e) => setRepo((e.target as HTMLInputElement).value)} data-testid="exchange-repo" />
        </label>
        <label>
          Access key
          <input type="password" value={key} placeholder={keySet ? "A key is already saved" : "Paste the GitHub key"}
            onInput={(e) => setKey((e.target as HTMLInputElement).value)} data-testid="exchange-key" autocomplete="off" />
        </label>
        <p class="hint">
          On GitHub, open Settings › Developer settings › Personal access tokens › Fine-grained tokens.
          Make a token that can read and write Contents on the one exchange repository. Do not paste it anywhere else.
        </p>
        {note && <p>{note}</p>}
        <div class="unsaved-actions">
          <button type="button" onClick={() => void test()} disabled={!!busy} data-testid="exchange-test">Test connection</button>
          <button type="button" onClick={() => void save()} disabled={!!busy} data-testid="exchange-save">Save</button>
          <button type="button" class="ghost" onClick={hideExchangeDialog}>Close</button>
        </div>
      </div>
    </div>
  );
}

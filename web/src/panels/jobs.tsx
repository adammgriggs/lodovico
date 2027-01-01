// The Jobs pane: progress of imports and other long tasks.
import { api } from "../api";
import { showError, useStore } from "../store";

export function JobsPanel() {
  const jobs = useStore((s) => s.jobs);
  const connected = useStore((s) => s.connected);
  const list = Object.values(jobs).sort((a, b) => b.created - a.created).slice(0, 50);
  return (
    <div class="jobs" data-testid="jobs">
      {!connected && <p class="warn">Live updates are reconnecting…</p>}
      {!list.length && <p class="hint">Imports and other long tasks show their progress here.</p>}
      {list.map((j) => (
        <div class={`job ${j.status}`} data-job={j.id}>
          <div><b>{j.title}</b> <small>{j.status}</small></div>
          {j.status === "running" && j.total > 0 && <progress max={j.total} value={j.done} />}
          {j.message && j.status === "running" && <small>{j.message}</small>}
          {j.error && <p class="err">{j.error.message}{j.error.hint ? ` ${j.error.hint}` : ""}</p>}
          {Array.isArray(j.result?.pages) && j.result.pages.filter((p: { error?: string }) => p && p.error).map((p: { page?: string; error?: string }) => (
            <p class="err" key={p.page || p.error}>{p.page ? `${p.page}: ` : ""}{p.error}</p>
          ))}
          {j.status === "done" && j.result?.summary && <small>{j.result.summary}</small>}
          {(j.status === "running" || j.status === "queued") && (
            <button onClick={() => api("POST", `/api/jobs/${j.id}/cancel`).catch(showError)}>Cancel</button>
          )}
        </div>
      ))}
    </div>
  );
}

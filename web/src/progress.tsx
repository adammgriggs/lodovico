// Learning-progress panel: how well the reader is doing, tucked away until asked.
//
// Transcription needs the facsimile, so this panel is not a permanent pane.
// A button opens a drawer; closing it gives the screen back. The numbers
// come from Week 3's metrics and profile endpoints. Charts are plain SVG
// drawn here, with no charting library.
//
// Editorial emendations (the source itself is wrong) stay in their own
// card so they are never mixed with recognition mistakes.

import { useEffect, useState } from "preact/hooks";
import {
  fetchMetricsOverview,
  fetchProfileMetrics,
  fetchProfiles,
  type MetricsCounts,
  type MetricsOverview,
  type ProfileMetrics,
  type ProfileRecord,
} from "./api";
import { setState, showError, useStore } from "./store";
import { BASE_PROFILE_ID, normaliseProfileId } from "./project";

function pct(n: number | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return `${Math.round(n * 1000) / 10}%`;
}

function countsOf(m: ProfileMetrics | null): MetricsCounts {
  const c = m?.current?.counts;
  return {
    accepted: c?.accepted ?? 0,
    corrected: c?.corrected ?? 0,
    rejected: c?.rejected ?? 0,
    missed: c?.missed ?? 0,
    emendations: c?.emendations ?? 0,
    suggested_open: c?.suggested_open ?? 0,
  };
}

/** Accuracy and correction rate over the stored snapshots, as two polylines. */
function TrendChart({ snapshots }: { snapshots: ProfileMetrics["snapshots"] }) {
  const w = 420, h = 140, padL = 36, padR = 10, padT = 12, padB = 24;
  const innerW = w - padL - padR, innerH = h - padT - padB;
  const n = snapshots.length;
  const xAt = (i: number) => padL + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
  const yAt = (v: number) => padT + (1 - Math.max(0, Math.min(1, v))) * innerH;
  const acc = snapshots.map((s, i) => `${xAt(i)},${yAt(s.rates?.accuracy ?? 0)}`).join(" ");
  const corr = snapshots.map((s, i) => `${xAt(i)},${yAt(s.rates?.corrected ?? 0)}`).join(" ");
  const first = snapshots[0]?.at ? new Date(snapshots[0].at).toLocaleDateString() : "";
  const last = snapshots[n - 1]?.at ? new Date(snapshots[n - 1].at).toLocaleDateString() : "";
  return (
    <svg class="progress-chart" viewBox={`0 0 ${w} ${h}`} width="100%" height={h} role="img" aria-label="Accuracy and correction rate over time" data-testid="progress-trend">
      {[0, 0.5, 1].map((t) => (
        <g key={t}>
          <line x1={padL} x2={w - padR} y1={yAt(t)} y2={yAt(t)} class="progress-grid" />
          <text x={padL - 6} y={yAt(t) + 3} class="progress-axis" text-anchor="end">{Math.round(t * 100)}%</text>
        </g>
      ))}
      {n > 0 && <polyline class="progress-line accuracy" fill="none" points={acc} />}
      {n > 0 && <polyline class="progress-line corrected" fill="none" points={corr} />}
      {snapshots.map((s, i) => (
        <g key={`${s.at}-${i}`}>
          <circle class="progress-dot accuracy" cx={xAt(i)} cy={yAt(s.rates?.accuracy ?? 0)} r="3" />
          <circle class="progress-dot corrected" cx={xAt(i)} cy={yAt(s.rates?.corrected ?? 0)} r="2.5" />
        </g>
      ))}
      <text x={padL} y={h - 6} class="progress-axis">{first}</text>
      <text x={w - padR} y={h - 6} class="progress-axis" text-anchor="end">{last}</text>
    </svg>
  );
}

function ClassBars({ rows }: { rows: { cls: string; seen: number; right: number; accuracy: number }[] }) {
  if (!rows.length) return <p class="hint">No per-class figures in the latest snapshot.</p>;
  const sorted = [...rows].sort((a, b) => a.accuracy - b.accuracy || b.seen - a.seen);
  return (
    <ul class="progress-bars" data-testid="progress-classes">
      {sorted.map((r) => (
        <li key={r.cls}>
          <span class="progress-cls" title={r.cls}>{r.cls}</span>
          <span class="progress-bar" aria-hidden="true">
            <svg viewBox="0 0 100 8" width="100%" height="8" preserveAspectRatio="none">
              <rect class="progress-bar-bg" x="0" y="0" width="100" height="8" rx="2" />
              <rect class="progress-bar-fg" x="0" y="0" width={Math.max(0, Math.min(100, r.accuracy * 100))} height="8" rx="2" />
            </svg>
          </span>
          <span class="progress-acc">{pct(r.accuracy)}</span>
          <small>{r.right}/{r.seen}</small>
        </li>
      ))}
    </ul>
  );
}

function ConfusedList({ pairs }: { pairs: { from: string; to: string; count: number }[] }) {
  if (!pairs.length) return <p class="hint">No confused pairs recorded yet.</p>;
  return (
    <ol class="progress-confused" data-testid="progress-confused">
      {pairs.slice(0, 12).map((p) => (
        <li key={`${p.from}->${p.to}`}>
          <code>{p.from}</code>
          <span aria-hidden="true"> → </span>
          <code>{p.to}</code>
          <small>{p.count}</small>
        </li>
      ))}
    </ol>
  );
}

function hideProgress() {
  setState({ showProgress: false });
}

/** The drawer itself. Hidden until the store flag is set. */
export function ProgressDrawer() {
  const open = useStore((s) => s.showProgress);
  const projectProfile = useStore((s) => s.project?.profile_id || "");
  const [profiles, setProfiles] = useState<ProfileRecord[]>([]);
  const [overview, setOverview] = useState<MetricsOverview | null>(null);
  const [picked, setPicked] = useState("");
  const [metrics, setMetrics] = useState<ProfileMetrics | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        hideProgress();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open]);

  // Load the profile list and the short overview whenever the drawer opens.
  useEffect(() => {
    if (!open) return;
    let alive = true;
    setBusy(true);
    setError("");
    Promise.all([fetchProfiles(), fetchMetricsOverview()])
      .then(([list, over]) => {
        if (!alive) return;
        setProfiles(list);
        setOverview(over);
        const start = projectProfile || over.default_profile || list[0]?.id || BASE_PROFILE_ID;
        setPicked((cur) => cur || normaliseProfileId(start));
      })
      .catch((e) => {
        if (!alive) return;
        setError((e as Error).message || "The metrics could not be loaded.");
        showError(e);
      })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [open, projectProfile]);

  // Then load the chosen profile's snapshots, counts, and training log.
  useEffect(() => {
    if (!open || !picked) return;
    let alive = true;
    setBusy(true);
    fetchProfileMetrics(picked)
      .then((m) => { if (alive) { setMetrics(m); setError(""); } })
      .catch((e) => {
        if (!alive) return;
        setMetrics(null);
        setError((e as Error).message || "That profile's metrics could not be loaded.");
        showError(e);
      })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [open, picked]);

  if (!open) return null;

  const rec = profiles.find((p) => p.id === picked) || null;
  const snaps = metrics?.snapshots || [];
  const empty = !snaps.length;
  const counts = countsOf(metrics);
  const latest = snaps.length ? snaps[snaps.length - 1] : null;
  const perClass = metrics?.current?.per_class || latest?.per_class || [];
  const confused = metrics?.current?.confused || latest?.confused || [];
  const runs = metrics?.training_log?.length ?? rec?.training_log?.length ?? 0;
  const readOnly = !!(metrics?.read_only ?? rec?.read_only);
  const name = metrics?.name || rec?.name || picked || "Profile";
  const overviewRow = overview?.profiles.find((p) => p.profile_id === picked);

  return (
    <div class="progress-layer" data-testid="progress-layer">
      <button type="button" class="progress-backdrop" aria-label="Close learning progress" onClick={hideProgress} />
      <div class="progress-drawer" role="dialog" aria-labelledby="progress-title" data-testid="progress-drawer">
        <header class="progress-head">
          <h2 id="progress-title">Learning progress</h2>
          <button type="button" class="ghost" data-testid="progress-close" onClick={hideProgress}>Close</button>
        </header>
        <p class="hint">How the active reader has done over time. Editorial changes stay separate from recognition mistakes. This drawer stays closed while you transcribe.</p>

        <label class="progress-pick">Profile
          <select data-testid="progress-profile" value={picked} onChange={(e) => setPicked((e.target as HTMLSelectElement).value)}>
            {(profiles.length ? profiles : [{ id: BASE_PROFILE_ID, name: BASE_PROFILE_ID + " (shipped readers)", read_only: true }]).map((p) => (
              <option value={p.id}>{p.name}{p.id === projectProfile ? " (this project)" : ""}</option>
            ))}
          </select>
        </label>
        <p class="progress-meta" data-testid="progress-meta">
          <b>{name}</b>
          {readOnly && <span class="badge" data-testid="progress-readonly">read only</span>}
          <span>{runs} training run{runs === 1 ? "" : "s"}</span>
          {overviewRow && <span>{overviewRow.snapshots} snapshot{overviewRow.snapshots === 1 ? "" : "s"}</span>}
        </p>

        {error && <p class="err" data-testid="progress-error">{error}</p>}
        {busy && <p class="hint">Loading…</p>}

        {empty ? (
          <div class="progress-empty" data-testid="progress-empty">
            <p>This profile has no snapshots yet.</p>
            <p class="hint">A snapshot is stored after a staff is marked checked and after an adaptation run. Keep correcting; the chart will fill in.</p>
          </div>
        ) : (
          <>
            <div class="progress-cards" data-testid="progress-cards">
              <div class="progress-card"><b>{counts.accepted}</b><span>Accepted suggestions</span></div>
              <div class="progress-card"><b>{counts.corrected}</b><span>Reading corrections</span></div>
              <div class="progress-card"><b>{counts.rejected}</b><span>Rejections</span></div>
              <div class="progress-card"><b>{counts.missed}</b><span>Missed symbols</span></div>
              <div class="progress-card emend"><b>{counts.emendations}</b><span>Editorial emendations</span></div>
            </div>
            <p class="hint">Accuracy is accepted symbols divided by accepted, corrected, rejected and missed. Emendations are left out of that figure.</p>

            <h3>Accuracy and correction rate</h3>
            <div class="progress-legend">
              <span class="accuracy">Accuracy</span>
              <span class="corrected">Correction rate</span>
            </div>
            <TrendChart snapshots={snaps} />

            <h3>Per-class accuracy</h3>
            <ClassBars rows={perClass} />

            <h3>Often confused</h3>
            <ConfusedList pairs={confused} />
          </>
        )}
      </div>
    </div>
  );
}

/** Opens the tucked-away drawer. Used by the facsimile toolbar and View › Learning progress. */
export function ProgressButton({ className }: { className?: string }) {
  return (
    <button type="button" class={className} data-testid="open-progress" title="Show how the reader is learning, without covering the page while you work"
      onClick={() => setState({ showProgress: true })}>
      Learning progress
    </button>
  );
}

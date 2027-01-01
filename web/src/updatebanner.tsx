// TEMPORARY banner: a newer Lodovico is on GitHub. Easy to remove later.
import { useEffect, useState } from "preact/hooks";
import { api } from "./api";

type Status = { available?: boolean; quiet?: boolean; latest?: string | null };

export function UpdateBanner() {
  const [status, setStatus] = useState<Status | null>(null);
  const [later, setLater] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [detail, setDetail] = useState("");
  const [showDetail, setShowDetail] = useState(false);

  useEffect(() => {
    api<Status>("GET", "/api/update").then(setStatus).catch(() => setStatus({ quiet: true }));
  }, []);

  if (later || !status || status.quiet || !status.available) return null;

  const install = async () => {
    setBusy("Downloading and installing the new version…");
    setError("");
    setDetail("");
    try {
      const r = await api<{ ok: boolean; error?: string; detail?: string; restart?: boolean }>("POST", "/api/update", {}, { timeout: 300000 });
      if (!r.ok) {
        setError(r.error || "The update did not finish.");
        setDetail(r.detail || "");
        setBusy("");
        return;
      }
      setBusy("Restarting Lodovico…");
      await api("POST", "/api/update/restart").catch(() => undefined);
      window.setTimeout(() => window.location.reload(), 1500);
    } catch (e: any) {
      setError(e?.message || "The update did not finish.");
      setDetail(e?.hint || "");
      setBusy("");
    }
  };

  return (
    <div class="update-banner" data-testid="update-banner" role="status">
      <span>A new version of Lodovico is available</span>
      {busy ? <span>{busy}</span> : (
        <>
          <button type="button" onClick={() => void install()} data-testid="update-now">Update now</button>
          <button type="button" class="ghost" onClick={() => setLater(true)} data-testid="update-later">Later</button>
        </>
      )}
      {error && <span class="err">{error}</span>}
      {detail && (
        <button type="button" class="ghost" onClick={() => setShowDetail((v) => !v)} data-testid="update-details">
          {showDetail ? "Hide details" : "Details"}
        </button>
      )}
      {showDetail && detail && (
        <pre class="update-detail" data-testid="update-detail">{detail}</pre>
      )}
    </div>
  );
}

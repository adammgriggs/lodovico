// Talking to the local Lodovico service. Every failure becomes a plain message.
//
// The screens never open project files themselves. They ask this local
// service, which is the only process that reads and writes the project.
// Helpers at the bottom of this file wrap the Week 3 metrics and profile
// endpoints used by the tucked-away learning-progress drawer.

export class ApiError extends Error {
  hint: string;
  status: number;
  data: any = null;      // the service's whole answer (e.g. a suggested folder name)
  constructor(message: string, hint = "", status = 0) {
    super(message);
    this.hint = hint;
    this.status = status;
  }
}

const TIMEOUT_MS = 30_000;

export async function api<T = any>(method: string, path: string, body?: unknown, opts: { raw?: BodyInit; timeout?: number; signal?: AbortSignal } = {}): Promise<T> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeout ?? TIMEOUT_MS);
  opts.signal?.addEventListener("abort", () => ctrl.abort());
  const headers: Record<string, string> = { "X-Lodovico-CSRF": "1" };
  let payload: BodyInit | undefined = opts.raw;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(path, { method, headers, body: payload, signal: ctrl.signal, credentials: "same-origin" });
  } catch (e) {
    throw new ApiError(
      ctrl.signal.aborted ? "Lodovico took too long to answer." : "Lodovico is not reachable.",
      "Check that the Lodovico window is still open (it may have been stopped).",
    );
  } finally {
    clearTimeout(timer);
  }
  let data: any = null;
  const text = await res.text().catch(() => "");
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok && res.status !== 207) {
    if (res.status === 401) throw new ApiError("Your session has ended.", "Open Lodovico again with the link printed when it started.", 401);
    const msg = (data && typeof data.message === "string" && data.message) || `The request failed (${res.status}).`;
    const hint = (data && typeof data.hint === "string" && data.hint) || "";
    const err = new ApiError(msg, hint, res.status);
    err.data = data;
    throw err;
  }
  return data as T;
}

export type Region = {
  id: string; page_id: string; x: number; y: number; w: number; h: number; rotate: number; label: string; kind: string;
  cls?: string; status?: "confirmed" | "suggested"; confidence?: number | null; origin?: string;
  // corrections by the person (symbols): staff position, heeded, key signature, when, and the reader's class
  pos?: number | null; heeded?: boolean | null; key_signature?: boolean | null; stem_up?: boolean | null; edited?: string; was?: string;
  intent?: "" | "reading" | "emendation";
  clef_change?: boolean;
  ligature?: string | null;
  lyrics?: { id?: string; text?: string; word_end?: boolean; extends_word?: boolean; hyphen_after?: boolean; editorial?: boolean }[];
};
export type UnderlaySyllable = {
  id: string; page_id: string; staff: number; x: number; y: number; w: number; h: number;
  text: string; printed?: string; note_id?: string; extends_word?: boolean; hyphen_after?: boolean;
  word_end?: boolean; editorial?: boolean; status?: "confirmed" | "suggested";
  confidence?: number | null; origin?: string; language?: string; edited?: string;
};
export type ReaderState = {
  recogniser: "detector" | "staff-ctc"; learn: boolean; adapted: boolean; fallback: string;
  profile_id?: string; profile_name?: string; profile_read_only?: boolean;
};
// What the reader reads now for one symbol region (with the person's corrections applied).
export type SymbolReading = {
  staff: number | null; pos?: number; how?: string; y?: number; unsure?: boolean; pitch?: string; pname?: string; oct?: number;
  accid?: string | null; accid_ges?: string | null; heeded?: boolean | null; user_heeded?: boolean | null;
  user_key_signature?: boolean | null; role?: string; note?: string | null; editorial?: boolean;
  clef?: { shape?: string; line?: number; pos?: number };
};
export type PageReading = { page: string; staves: number; symbols: Record<string, SymbolReading>; flags: { staff: number; code: string; message: string; region?: string | null }[] };
export type Page = {
  id: string; label: string; width: number; height: number; image: string; image_sha256: string;
  tileKey: string; tilesReady: boolean; hasLayout?: boolean; rejected?: number; source_id?: string; iiif?: any;
  book_id?: string; kind?: string; thumbReady?: boolean;
};
export type Book = { id: string; name: string; holding_id: string };
export type Holding = { id: string; name: string; siglum: string; kind: "print" | "manuscript" };
export type ScorePiece = { id: string; name: string; pages: string[] };
export type Rights = { licence: string; licence_url: string; attribution: string; source_url: string; commercial: boolean | null; note: string };
export type Source = { id: string; name: string; rights: Rights | null };
export type ProjectState = {
  handle: string; summary: any; pages: Page[]; regions: Region[]; openings: any[]; sources?: Source[];
  books?: Book[]; holdings?: Holding[]; pieces?: ScorePiece[]; working?: string[];
  reader?: ReaderState; staff_checks?: { page_id: string; staff: number; checked: string }[];
  underlay?: UnderlaySyllable[];
  profile_id?: string;           // the recognition profile this project is using
  exchange?: boolean;
  exchange_sent?: string[];
};
export type Staff = { lines: [number, number][][]; x0: number; x1: number; spacing: number; confidence: number };
export type Layout = { version: string; width: number; height: number; skew_deg: number; staff_space: number | null; staves: Staff[]; systems: number[][]; warnings: string[]; orientation?: { suggest?: number | null } };
export type Job = { id: string; kind: string; title: string; handle: string | null; status: string; done: number; total: number; message: string; result: any; error: { message: string; hint?: string } | null; created: number; finished: number | null };

// Live updates over a WebSocket, reconnecting with back-off.
export function connectEvents(onEvent: (ev: any) => void, onStatus: (connected: boolean) => void): () => void {
  let ws: WebSocket | null = null;
  let stopped = false;
  let delay = 500;
  let timer: number | undefined;
  const open = () => {
    if (stopped) return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    try {
      ws = new WebSocket(`${proto}//${location.host}/api/ws`);
    } catch {
      schedule();
      return;
    }
    ws.onopen = () => {
      delay = 500;
      onStatus(true);
    };
    ws.onmessage = (m) => {
      try {
        onEvent(JSON.parse(m.data));
      } catch {
        /* ignore malformed event */
      }
    };
    ws.onclose = () => {
      onStatus(false);
      schedule();
    };
    ws.onerror = () => ws?.close();
  };
  const schedule = () => {
    if (stopped) return;
    timer = window.setTimeout(open, delay);
    delay = Math.min(delay * 2, 10_000);
  };
  open();
  return () => {
    stopped = true;
    clearTimeout(timer);
    ws?.close();
  };
}

// Upload one file with progress and a way to cancel (fetch cannot report upload progress).
export type Upload<T> = { promise: Promise<T>; abort: () => void };
export function uploadWithProgress<T = any>(path: string, file: File | Blob, onProgress: (sent: number, total: number) => void): Upload<T> {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<T>((resolve, reject) => {
    xhr.open("PUT", path);
    xhr.setRequestHeader("X-Lodovico-CSRF", "1");
    xhr.withCredentials = true;
    xhr.upload.onprogress = (e) => onProgress(e.loaded, e.lengthComputable ? e.total : file.size);
    xhr.onerror = () => reject(new ApiError("The file could not be sent to Lodovico.", "Check that the Lodovico window is still open, then try again."));
    xhr.ontimeout = xhr.onerror;
    xhr.onabort = () => reject(new ApiError("Cancelled.", "", -1));
    xhr.onload = () => {
      let data: any = null;
      try { data = xhr.responseText ? JSON.parse(xhr.responseText) : null; } catch { data = null; }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(data as T);
      if (xhr.status === 401) return reject(new ApiError("Your session has ended.", "Open Lodovico again with the link printed when it started.", 401));
      const msg = (data && typeof data.message === "string" && data.message) || (xhr.status === 413 ? "The file is too large to open here." : `The file was not accepted (${xhr.status}).`);
      const err = new ApiError(msg, (data && typeof data.hint === "string" && data.hint) || "", xhr.status);
      err.data = data;
      reject(err);
    };
    xhr.send(file);
  });
  return { promise, abort: () => xhr.abort() };
}

// ---------------------------------------------------------- learning metrics
// Week 3 stores recognition counts per profile. The progress drawer reads
// them through these three helpers and never talks to the endpoints itself.

export type MetricsCounts = {
  accepted: number; corrected: number; rejected: number; missed: number;
  emendations: number; suggested_open: number;
};
export type MetricsRates = {
  accepted: number; corrected: number; rejected: number; missed: number; accuracy: number;
};
export type ClassAccuracy = { cls: string; seen: number; right: number; accuracy: number };
export type ConfusedPair = { from: string; to: string; count: number };
export type MetricsSnapshot = {
  at: string; reason?: string; profile_id?: string; project_id?: string;
  counts?: MetricsCounts; rates?: MetricsRates;
  per_class?: ClassAccuracy[]; confused?: ConfusedPair[]; checked_staves?: number;
};
export type MetricsCurrent = {
  counts?: MetricsCounts; rates?: MetricsRates;
  per_class?: ClassAccuracy[]; confused?: ConfusedPair[]; checked_staves?: number;
};
export type ProfileRecord = {
  id: string; name: string; description?: string; read_only?: boolean;
  training_log?: unknown[]; parent_id?: string | null;
};
export type MetricsOverview = {
  default_profile: string;
  profiles: {
    profile_id: string; name: string; read_only: boolean; snapshots: number;
    current?: MetricsCurrent; benchmark?: unknown;
  }[];
};
export type ProfileMetrics = {
  profile_id: string; name: string; read_only: boolean;
  benchmark?: unknown; training_log: unknown[];
  current: MetricsCurrent; snapshots: MetricsSnapshot[]; updated_at: string;
};

/** GET /api/metrics — a short card for every profile. */
export function fetchMetricsOverview(): Promise<MetricsOverview> {
  return api<MetricsOverview>("GET", "/api/metrics");
}

/** GET /api/profiles — named recognition profiles, base-mensural first. */
export async function fetchProfiles(): Promise<ProfileRecord[]> {
  const data = await api<{ profiles: ProfileRecord[] }>("GET", "/api/profiles");
  return Array.isArray(data?.profiles) ? data.profiles : [];
}

/** POST /api/profiles — a new profile copied from parent_id (the current one, unless named). */
export function createProfileCopy(name: string, parentId: string): Promise<ProfileRecord> {
  return api<ProfileRecord>("POST", "/api/profiles", { name, parent_id: parentId, blank: false });
}

/** POST /api/p/{h}/profile — point this project at an existing profile. */
export function selectProjectProfile(handle: string, profileId: string): Promise<{ profile_id: string; name: string }> {
  return api("POST", `/api/p/${handle}/profile`, { profile_id: profileId });
}

/** GET /api/profiles/{id}/metrics — snapshots and the training log for one profile. */
export function fetchProfileMetrics(profileId: string): Promise<ProfileMetrics> {
  return api<ProfileMetrics>("GET", `/api/profiles/${encodeURIComponent(profileId)}/metrics`);
}

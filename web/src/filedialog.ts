// Ask the local service to open a real operating-system file dialog.
// A browser cannot return a folder path. When the dialog is missing, the
// caller shows the typed-path fallback.
import { api, ApiError } from "./api";

export type DialogKind = "open-file" | "open-files" | "open-folder" | "save-as";

export async function nativeDialog(kind: DialogKind, title: string): Promise<{ path: string | null; paths: string[] }> {
  try {
    const r = await api<{ ok: boolean; path: string | null; paths: string[] }>("POST", "/api/dialog", { kind, title });
    return { path: r.path || null, paths: r.paths || [] };
  } catch (e) {
    const err = e as ApiError;
    if (err && /file dialog/i.test(err.message || "")) throw err;
    throw e;
  }
}

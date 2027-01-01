// Unsaved-changes marker. Folder projects save as you go, but Save and
// Save As still mark a clean point for the window title and the close prompt.
let dirty = false;
const listeners = new Set<() => void>();

export function isDirty(): boolean {
  return dirty;
}

export function markDirty(): void {
  if (dirty) return;
  dirty = true;
  listeners.forEach((fn) => fn());
}

export function markClean(): void {
  if (!dirty) return;
  dirty = false;
  listeners.forEach((fn) => fn());
}

export function onDirty(fn: () => void): () => void {
  listeners.add(fn);
  return () => void listeners.delete(fn);
}

export function titleFor(name: string | null | undefined): string {
  const base = name ? `${name} – Lodovico` : "Lodovico";
  return dirty && name ? `• ${base}` : base;
}

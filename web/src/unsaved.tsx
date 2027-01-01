// Unsaved-changes dialog: Save, Don't save, or Cancel.
//
// Close, quit, open and new all ask here. The reader clicks a button;
// nothing is typed. Enter chooses Save, Escape chooses Cancel.
import { useEffect, useRef, useState } from "preact/hooks";

export type LeaveChoice = "save" | "discard" | "cancel";

let openFlag = false;
let pending: ((choice: LeaveChoice) => void) | null = null;
const listeners: Array<() => void> = [];

function notify() {
  for (const fn of listeners) fn();
}

export function unsavedDialogOpen() {
  return openFlag;
}

/** Enter is Save, Escape is Cancel. Other keys are left alone. */
export function leaveFromKey(key: string): LeaveChoice | null {
  if (key === "Enter") return "save";
  if (key === "Escape") return "cancel";
  return null;
}

/** Show the dialog and wait for one of the three buttons. */
export function askUnsaved(): Promise<LeaveChoice> {
  if (pending) pending("cancel");
  openFlag = true;
  notify();
  return new Promise((resolve) => {
    pending = (choice) => {
      pending = null;
      openFlag = false;
      notify();
      resolve(choice);
    };
  });
}

function finish(choice: LeaveChoice) {
  pending?.(choice);
}

export function UnsavedDialog() {
  const [, bump] = useState(0);
  const saveBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const fn = () => bump((n) => n + 1);
    listeners.push(fn);
    return () => { listeners.splice(listeners.indexOf(fn), 1); };
  }, []);
  useEffect(() => {
    if (!openFlag) return;
    saveBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      const choice = leaveFromKey(e.key);
      if (!choice) return;
      e.preventDefault();
      e.stopPropagation();
      finish(choice);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [openFlag]);
  if (!openFlag) return null;
  return (
    <div class="pages-layer unsaved-layer" data-testid="unsaved-dialog">
      <button type="button" class="pages-backdrop" aria-label="Cancel" onClick={() => finish("cancel")} />
      <div class="pages-dialog unsaved-dialog" role="dialog" aria-modal="true" aria-labelledby="unsaved-title">
        <h2 id="unsaved-title">Unsaved changes</h2>
        <p>This project has unsaved changes. Save them before continuing?</p>
        <div class="row unsaved-actions">
          <button type="button" ref={saveBtn} data-testid="unsaved-save" onClick={() => finish("save")}>Save</button>
          <button type="button" data-testid="unsaved-discard" onClick={() => finish("discard")}>Don't save</button>
          <button type="button" class="ghost" data-testid="unsaved-cancel" onClick={() => finish("cancel")}>Cancel</button>
        </div>
      </div>
    </div>
  );
}

// Undo / redo of edits. Each command knows how to do and undo itself through the API.
import { markDirty } from "./dirty";
import { setState } from "./store";

export type Command = { label: string; redo: () => Promise<void>; undo: () => Promise<void> };

let done: Command[] = [];
let undone: Command[] = [];
let busy: Promise<void> = Promise.resolve();
let depth = 0;
let group: Command[] | null = null;
const LIMIT = 500;

function publish() {
  setState({ undoLabel: done.at(-1)?.label ?? null, redoLabel: undone.at(-1)?.label ?? null });
}

function push(cmd: Command) {
  done.push(cmd);
  if (done.length > LIMIT) done.shift();
  undone = [];
  publish();
}

// Commands run one after another so quick edits never overtake each other.
// A command started from inside one that is already running (a grouped edit)
// runs at once, so the two cannot wait on each other.
function queue(fn: () => Promise<void>): Promise<void> {
  if (depth > 0) return fn();
  const run = busy.then(async () => {
    depth++;
    try {
      await fn();
    } finally {
      depth--;
    }
  }, async () => {
    depth++;
    try {
      await fn();
    } finally {
      depth--;
    }
  });
  busy = run.then(() => undefined, () => undefined);
  return run;
}

export function perform(cmd: Command, alreadyDone = false): Promise<void> {
  return queue(async () => {
    if (!alreadyDone) await cmd.redo();
    if (group) {
      group.push(cmd);
      return;
    }
    push(cmd);
    markDirty();
  });
}

/** Several edits the person made as one gesture: one undo puts them all back. */
export function grouped(label: string, fn: () => Promise<void>): Promise<void> {
  return queue(async () => {
    const cmds: Command[] = [];
    const prev = group;
    group = cmds;
    try {
      await fn();
    } finally {
      group = prev;
    }
    if (!cmds.length) return;
    if (cmds.length === 1) {
      push(cmds[0]);
      markDirty();
      return;
    }
    push({
      label,
      redo: async () => {
        for (const c of cmds) await c.redo();
      },
      undo: async () => {
        for (const c of [...cmds].reverse()) await c.undo();
      },
    });
    markDirty();
  });
}

export function undo(): Promise<void> {
  return queue(async () => {
    const c = done.pop();
    if (!c) return;
    try {
      await c.undo();
      undone.push(c);
    } catch (e) {
      done.push(c);
      throw e;
    } finally {
      publish();
    }
  });
}

export function redo(): Promise<void> {
  return queue(async () => {
    const c = undone.pop();
    if (!c) return;
    try {
      await c.redo();
      done.push(c);
    } catch (e) {
      undone.push(c);
      throw e;
    } finally {
      publish();
    }
  });
}

export function clearHistory(): void {
  done = [];
  undone = [];
  publish();
}

// Wait until every edit already started has been sent to the service (used before Save as).
export function flushPending(): Promise<void> {
  return busy.then(() => undefined, () => undefined);
}

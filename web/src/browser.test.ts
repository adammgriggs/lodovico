// Page-list selection helpers used by the Pages pane.
import assert from "node:assert/strict";

export function selectPages(visible: string[], selected: string[], id: string, shift: boolean, ctrl: boolean, anchor: string | null): { selected: string[]; anchor: string | null } {
  if (shift && anchor && visible.includes(anchor)) {
    const a = visible.indexOf(anchor);
    const b = visible.indexOf(id);
    const [lo, hi] = a < b ? [a, b] : [b, a];
    return { selected: visible.slice(lo, hi + 1), anchor };
  }
  if (ctrl) {
    const next = selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id];
    return { selected: next, anchor: id };
  }
  return { selected: [id], anchor: id };
}

const tests: Record<string, () => void> = {
  click_selects_one_shift_range_ctrl_toggles() {
    const vis = ["a", "b", "c", "d"];
    let s = selectPages(vis, [], "b", false, false, null);
    assert.deepEqual(s.selected, ["b"]);
    s = selectPages(vis, s.selected, "d", true, false, s.anchor);
    assert.deepEqual(s.selected, ["b", "c", "d"]);
    s = selectPages(vis, ["b"], "c", false, true, "b");
    assert.deepEqual(s.selected, ["b", "c"]);
    s = selectPages(vis, ["b", "c"], "b", false, true, "c");
    assert.deepEqual(s.selected, ["c"]);
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown browser test: " + name);
  process.exit(2);
}
fn();

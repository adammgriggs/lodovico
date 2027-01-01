// Unsaved-dialog keys. Run through web/run-unsaved-test.mjs.
import assert from "node:assert/strict";
import { leaveFromKey } from "./unsaved";

const tests: Record<string, () => void> = {
  enter_is_save_escape_is_cancel() {
    assert.equal(leaveFromKey("Enter"), "save");
    assert.equal(leaveFromKey("Escape"), "cancel");
    assert.equal(leaveFromKey("s"), null);
    assert.equal(leaveFromKey(" "), null);
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown unsaved test: " + name);
  process.exit(2);
}
fn();

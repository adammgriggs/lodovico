// Where a reopened pane goes: saved place if its neighbour is still open,
// otherwise the standard place. Never no position.
import assert from "node:assert/strict";
import { defaultPlace, pickPlace } from "./workspaceplace";

const tests: Record<string, () => void> = {
  saved_place_wins_when_the_neighbour_is_open() {
    const open = new Set(["facsimile", "staff", "pages"]);
    const place = pickPlace("regions", { referencePanel: "pages", direction: "within" }, open);
    assert.deepEqual(place, { referencePanel: "pages", direction: "within" });
  },
  missing_neighbour_falls_back_to_the_default_place() {
    const open = new Set(["facsimile", "staff", "pages", "regions"]);
    const place = pickPlace("jobs", { referencePanel: "gone", direction: "below" }, open);
    assert.deepEqual(place, defaultPlace("jobs"));
    assert.equal(place?.referencePanel, "regions");
    assert.equal(place?.direction, "below");
  },
  palette_and_pages_share_the_left_group() {
    assert.deepEqual(defaultPlace("pages"), { referencePanel: "facsimile", direction: "left" });
    assert.deepEqual(defaultPlace("palette"), { referencePanel: "pages", direction: "within" });
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown workspace test: " + name);
  process.exit(2);
}
fn();

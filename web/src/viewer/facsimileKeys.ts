// Keyboard shortcuts for the facsimile pane.
//
// The pane itself stays in charge of the page image and pointer tools.
// This helper only binds the named actions (select, accept, note input,
// and the rest) and returns a function that unbinds them again.
import type { Layout } from "../api";
import { onAction } from "../keymap";
import { nextSymbol, readingOrder } from "../review";
import { acceptRegion, changeRegion, correctSymbol, deleteRegion, detectLayout, flipStem, pageRegions, rejectRegion, stepPage, stepPitch, stepSymbolValue, toggleDot, toggleHeeded } from "../project";
import { cycleEnharmonic, cycleMensuration, enterLetter, enterMensuration, enterRest, leaveNoteInput, octaveSelected, setDuration, stepSelected, toggleAccidental, toggleColourKey, toggleDotKey, toggleNoteInput } from "../noteinput";
import { hasFlippableStem, hasPosition, PALETTE } from "../palette";
import { pickPalette } from "../paletteui";
import { staffAt, validRestPositions } from "../snap";
import { Workspaces } from "../workspace";
import { getState, setState, showError } from "../store";
import { redo, undo } from "../undo";
import { updateSettings } from "../settings";
import { machineRead, norm, nudgeBox, NUDGE, NUDGE_FAR, type Carry, type Drag, type UnderlayLink } from "./interaction";
import { KINDS } from "../project";
import type { ContextMenuState } from "./contextmenu";

export type FacsimileKeyRefs = {
  viewerRef: { current: any };
  layoutRef: { current: Layout | null };
  menuRef: { current: ContextMenuState | null };
  underlayLinkRef: { current: UnderlayLink | null };
  carryRef: { current: Carry | null };
  dragRef: { current: Drag | null };
  setMenu: (value: ContextMenuState | null) => void;
  setUnderlayLink: (value: UnderlayLink | null) => void;
  setCarry: (value: Carry | null) => void;
  setDrag: (value: Drag | null) => void;
};

/** Bind the facsimile keyboard actions. Call the returned function to unbind them. */
export function registerFacsimileKeys(refs: FacsimileKeyRefs): () => void {
  const { viewerRef, layoutRef, menuRef, underlayLinkRef, carryRef, dragRef, setMenu, setUnderlayLink, setCarry, setDrag } = refs;
const sel = () => getState().project?.regions.find((r) => r.id === getState().regionId);
const offs = [
  onAction("tool.select", () => setState({ tool: "select" })),
  onAction("tool.draw", () => setState({ tool: "draw" })),
  onAction("region.delete", () => {
    const r = sel();
    if (!r) return;
    // Delete on a machine-read symbol is a Reject (negative training signal), like X.
    // True delete is only for boxes the person drew and for layout regions.
    if (machineRead(r)) rejectRegion(r);
    else deleteRegion(r);
  }),
  onAction("region.rotateLeft", () => {
    const r = sel();
    if (r) changeRegion(r, { rotate: norm(r.rotate - 90) }, "turn region");
  }),
  onAction("region.rotateRight", () => {
    const r = sel();
    if (r) changeRegion(r, { rotate: norm(r.rotate + 90) }, "turn region");
  }),
  onAction("region.next", () => {
    const rs = pageRegions(getState().pageId);
    if (!rs.length) return;
    const i = rs.findIndex((r) => r.id === getState().regionId);
    setState({ regionId: rs[(i + 1) % rs.length].id, follow: "step" });
  }),
  onAction("region.deselect", () => {
    if (menuRef.current) { setMenu(null); return; }
    if (underlayLinkRef.current) { setUnderlayLink(null); return; }
    if (carryRef.current) { setCarry(null); return; }
    if (dragRef.current) setDrag(null);
    else if (getState().tool === "add") setState({ tool: "select" });
    else setState({ regionId: null, regionIds: [], syllableId: null });
  }),
  onAction("edit.undo", () => void undo().catch(showError)),
  onAction("edit.redo", () => void redo().catch(showError)),
  onAction("view.zoomIn", () => viewerRef.current?.viewport.zoomBy(1.5)),
  onAction("view.zoomOut", () => viewerRef.current?.viewport.zoomBy(1 / 1.5)),
  onAction("view.fit", () => viewerRef.current?.viewport.goHome()),
  onAction("page.prev", () => stepPage(-1)),
  onAction("page.next", () => stepPage(1)),
  ...KINDS.map((k) => onAction(`kind.${k}`, () => setState({ newKind: k }))),
  onAction("suggestion.accept", () => {
    const pageId = getState().pageId;
    const cur = sel();
    // A region that is not a symbol (a music area, a custos box from the
    // staff finder) is accepted on its own, as before.
    if (cur && cur.kind !== "symbol") {
      if (cur.status === "suggested") acceptRegion(cur);
      return;
    }
    // Symbols are walked in reading order. A accepts a suggestion, then moves on.
    const rs = readingOrder(pageRegions(pageId), layoutRef.current);
    const r = cur && cur.kind === "symbol" ? cur : rs[0];
    if (!r) return;
    const next = nextSymbol(pageRegions(pageId), layoutRef.current, r.id);
    const go = () => setState({ regionId: next ? next.id : null, follow: "step" });
    if (r.status === "suggested") acceptRegion(r).then(go, showError);
    else go();
  }),
  onAction("suggestion.reject", () => {
    const cur = sel();
    if (cur && cur.kind !== "symbol") {
      if (cur.status === "suggested") rejectRegion(cur);
      return;
    }
    // Z rejects a symbol and records the rejection, then moves on.
    const pageId = getState().pageId;
    const rs = readingOrder(pageRegions(pageId), layoutRef.current);
    const r = cur && cur.kind === "symbol" ? cur : rs[0];
    if (!r) return;
    const next = nextSymbol(pageRegions(pageId), layoutRef.current, r.id);
    rejectRegion(r).then(() => setState({ regionId: next ? next.id : null, follow: "step" }));
  }),
  onAction("suggestion.next", () => {
    const pageId = getState().pageId;
    const rs = readingOrder(pageRegions(pageId), layoutRef.current);
    if (!rs.length) return;
    const i = rs.findIndex((r) => r.id === getState().regionId);
    const next = i < 0 ? rs[0] : rs[(i + 1) % rs.length];
    setState({ regionId: next.id, follow: "step" });
  }),
  onAction("layout.detect", () => {
    const pid = getState().pageId;
    if (pid) detectLayout([pid]);
  }),
  onAction("view.staves", () => setState((s) => ({ showStaves: !s.showStaves }))),
  onAction("view.overlay", () => setState((s) => ({ showOverlay: !s.showOverlay }))),
  onAction("view.scoreOverlay", () => setState((s) => {
    const next = !s.showScoreOverlay;
    updateSettings((st) => { st.showScoreOverlay = next; });
    return { showScoreOverlay: next };
  })),
  onAction("view.underlay", () => setState((s) => {
    const next = !s.showUnderlay;
    updateSettings((st) => { st.showUnderlay = next; });
    return { showUnderlay: next };
  })),
  onAction("tool.add", () => { setState({ tool: "add" }); Workspaces.showPalette(); }),
  onAction("symbol.pitchUp", () => {
    const r = sel();
    return r ? stepPitch(r, 1) : false;
  }),
  onAction("symbol.pitchDown", () => {
    const r = sel();
    return r ? stepPitch(r, -1) : false;
  }),
  onAction("symbol.pitchOctaveUp", () => {
    const r = sel();
    return r ? stepPitch(r, 7) : false;
  }),
  onAction("symbol.pitchOctaveDown", () => {
    const r = sel();
    return r ? stepPitch(r, -7) : false;
  }),
  onAction("symbol.enharmonic", () => cycleEnharmonic()),
  ...([
    ["region.nudgeLeft", -NUDGE, 0],
    ["region.nudgeRight", NUDGE, 0],
    ["region.nudgeUp", 0, -NUDGE],
    ["region.nudgeDown", 0, NUDGE],
    ["region.nudgeLeftFar", -NUDGE_FAR, 0],
    ["region.nudgeRightFar", NUDGE_FAR, 0],
    ["region.nudgeUpFar", 0, -NUDGE_FAR],
    ["region.nudgeDownFar", 0, NUDGE_FAR],
  ] as [string, number, number][]).map(([id, dx, dy]) => onAction(id, () => {
    if (getState().noteInput) return false;
    const r = sel();
    const pg = getState().project?.pages.find((p) => p.id === getState().pageId);
    if (!r || !pg) return false;
    if (r.kind === "symbol" && validRestPositions(r.cls || "").length) {
      // Up and down move a rest to its next allowed line. Sideways movement
      // keeps that line, correcting an older off-line position if necessary.
      correctSymbol(r, { restNudge: { dx, dy } }, "nudge rest");
      return;
    }
    const box = nudgeBox({ x: r.x, y: r.y, w: r.w, h: r.h }, dx, dy, pg);
    if (r.kind === "symbol" && ((r.cls || "").startsWith("clef.") || (r.cls || "") === "custos" || (r.cls || "").startsWith("note."))) {
      correctSymbol(r, { box: [box.x, box.y, box.w, box.h] }, "nudge region");
      return;
    }
    changeRegion(r, { box: [box.x, box.y, box.w, box.h] }, "nudge region");
  })),
  onAction("symbol.measured", () => {
    const r = sel();
    const cls = r?.cls || "";
    // M clears a pitch, or a clef line the person set. A rest's place is only graphical.
    if (r && r.kind === "symbol" && r.pos != null && (hasPosition(cls) || cls.startsWith("clef."))) correctSymbol(r, { pos: null }, "measured pitch");
  }),
  onAction("symbol.longer", () => {
    const r = sel();
    if (r) stepSymbolValue(r, -1);
  }),
  onAction("symbol.shorter", () => {
    const r = sel();
    if (r) stepSymbolValue(r, 1);
  }),
  onAction("symbol.dot", () => {
    const r = sel();
    if (!r || r.kind !== "symbol" || !(r.cls || "").startsWith("note.")) return;
    const st = staffAt(layoutRef.current, r.x + r.w / 2, r.y + r.h / 2);
    toggleDot(r, st?.space ?? Math.max(6, Math.min(r.w, r.h)), getState().reading?.symbols[r.id]?.y);
  }),
  onAction("accidental.heeded", () => {
    const r = sel();
    if (r) toggleHeeded(r);
  }),
  onAction("note.flipStem", () => {
    const r = sel();
    if (!r || r.kind !== "symbol" || !hasFlippableStem(r.cls || "")) return false;
    const rd = getState().reading?.page === r.page_id ? getState().reading?.symbols[r.id] : undefined;
    flipStem(r, rd?.y, rd?.pos);
  }),
  ...PALETTE.map((p) => onAction(`palette.${p.cls}`, () => pickPalette(p.cls))),
  onAction("note.input", () => {
    if (dragRef.current) setDrag(null);
    toggleNoteInput();
  }),
  onAction("note.exit", () => {
    if (dragRef.current) setDrag(null);
    return leaveNoteInput();
  }),
  onAction("note.pitch.a", () => enterLetter("a")),
  onAction("note.pitch.b", () => enterLetter("b")),
  onAction("note.pitch.c", () => enterLetter("c")),
  onAction("note.pitch.d", () => enterLetter("d")),
  onAction("note.pitch.e", () => enterLetter("e")),
  onAction("note.pitch.f", () => enterLetter("f")),
  onAction("note.pitch.g", () => enterLetter("g")),
  onAction("note.dur.semifusa", () => setDuration("semifusa")),
  onAction("note.dur.fusa", () => setDuration("fusa")),
  onAction("note.dur.semiminima", () => setDuration("semiminima")),
  onAction("note.dur.minima", () => setDuration("minima")),
  onAction("note.dur.semibrevis", () => setDuration("semibrevis")),
  onAction("note.dur.brevis", () => setDuration("brevis")),
  onAction("note.dur.longa", () => setDuration("longa")),
  onAction("note.dur.maxima", () => setDuration("maxima")),
  onAction("note.rest", () => enterRest()),
  onAction("note.dot", () => toggleDotKey()),
  onAction("note.colour", () => toggleColourKey()),
  onAction("note.flat", () => toggleAccidental("f")),
  onAction("note.sharp", () => toggleAccidental("s")),
  onAction("note.natural", () => toggleAccidental("n")),
  onAction("note.mensur", () => enterMensuration()),
  onAction("note.mensurNext", () => cycleMensuration()),
  onAction("note.stepUp", () => stepSelected(1)),
  onAction("note.stepDown", () => stepSelected(-1)),
  onAction("note.octaveUp", () => octaveSelected(1)),
  onAction("note.octaveDown", () => octaveSelected(-1)),
];
return () => offs.forEach((f) => f());
}

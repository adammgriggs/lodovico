// Lodovico's own right-click menu for the facsimile.
//
// The browser's default menu is replaced on the page image and on symbol
// boxes. The menu opens at the click, stays inside the window, and closes
// when the person clicks elsewhere, presses Escape, or picks an action.
//
// One older rule still comes first: if a box is being carried (the Xfig
// click-to-move gesture) or a lyric syllable is being reattached, a
// right-click cancels that gesture and does not open this menu. The
// facsimile coordinator checks that before it asks this module to draw.

import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { Region } from "../api";
import { PALETTE } from "../palette";
import { machineRead } from "./interaction";

/** One row in the menu: a command, a divider, or a nested list of commands. */
export type MenuEntry =
  | { kind: "item"; id: string; label: string; disabled?: boolean; run: () => void }
  | { kind: "sep"; id: string }
  | { kind: "sub"; id: string; label: string; children: MenuEntry[] };

export type ContextMenuState = {
  x: number;
  y: number;
  entries: MenuEntry[];
};

/** Rest values offered when the person right-clicks empty staff. */
export const REST_PICKS: { cls: string; label: string }[] = [
  { cls: "rest.brevis", label: "Breve rest" },
  { cls: "rest.semibrevis", label: "Semibreve rest" },
  { cls: "rest.minima", label: "Minim rest" },
  { cls: "rest.semiminima", label: "Semiminim rest" },
  { cls: "rest.fusa", label: "Fusa rest" },
];

/**
 * Clef-and-line pairs used in early printed partbooks.
 * Staff position 0 is the bottom line, 2 the next line up, and so on.
 */
export const CLEF_PICKS: { id: string; label: string; cls: string; pos: number }[] = [
  { id: "C1", label: "C1 (bottom line)", cls: "clef.C", pos: 0 },
  { id: "C2", label: "C2", cls: "clef.C", pos: 2 },
  { id: "C3", label: "C3", cls: "clef.C", pos: 4 },
  { id: "C4", label: "C4", cls: "clef.C", pos: 6 },
  { id: "F3", label: "F3", cls: "clef.F", pos: 4 },
  { id: "F4", label: "F4 (top line)", cls: "clef.F", pos: 6 },
  { id: "G2", label: "G2", cls: "clef.G", pos: 2 },
];

const MENU_PAD = 8;

/** Keep a rectangle of the given size fully inside the window. */
export function clampMenu(x: number, y: number, w: number, h: number, vw = window.innerWidth, vh = window.innerHeight): { x: number; y: number } {
  const maxX = Math.max(MENU_PAD, vw - w - MENU_PAD);
  const maxY = Math.max(MENU_PAD, vh - h - MENU_PAD);
  return {
    x: Math.min(Math.max(MENU_PAD, x), maxX),
    y: Math.min(Math.max(MENU_PAD, y), maxY),
  };
}

function overlayToggles(opts: {
  showScore: boolean;
  showBoxes: boolean;
  showUnderlay: boolean;
  onScore: () => void;
  onBoxes: () => void;
  onUnderlay: () => void;
}): MenuEntry[] {
  return [
    { kind: "sep", id: "sep-overlays" },
    { kind: "item", id: "toggle-score", label: opts.showScore ? "Hide score overlay" : "Show score overlay", run: opts.onScore },
    { kind: "item", id: "toggle-boxes", label: opts.showBoxes ? "Hide box overlay" : "Show box overlay", run: opts.onBoxes },
    { kind: "item", id: "toggle-underlay", label: opts.showUnderlay ? "Hide underlay overlay" : "Show underlay overlay", run: opts.onUnderlay },
  ];
}

/** Commands for a right-click that landed on a box. */
export function symbolMenuEntries(region: Region, opts: {
  showScore: boolean;
  showBoxes: boolean;
  showUnderlay: boolean;
  onAccept: () => void;
  onReject: () => void;
  onDelete: () => void;
  onChangeClass: (cls: string) => void;
  onToggleClefChange: () => void;
  onIntentReading: () => void;
  onIntentEmendation: () => void;
  onScore: () => void;
  onBoxes: () => void;
  onUnderlay: () => void;
}): MenuEntry[] {
  const entries: MenuEntry[] = [];
  const symbol = region.kind === "symbol";
  const machine = machineRead(region);

  // Machine-read symbols keep the Accept / Reject pair used by A and X.
  // Boxes the person drew, and layout regions, are simply deleted.
  if (machine) {
    if (region.status === "suggested") {
      entries.push({ kind: "item", id: "accept", label: "Accept suggestion", run: opts.onAccept });
    }
    entries.push({ kind: "item", id: "reject", label: "Reject symbol", run: opts.onReject });
  } else {
    entries.push({ kind: "item", id: "delete", label: region.kind === "symbol" ? "Delete" : "Delete region", run: opts.onDelete });
  }

  if (symbol) {
    const groups = [...new Set(PALETTE.map((p) => p.group))];
    entries.push({
      kind: "sub",
      id: "change-class",
      label: "Change symbol class",
      children: groups.map((g) => ({
        kind: "sub" as const,
        id: `class-${g}`,
        label: g,
        children: PALETTE.filter((p) => p.group === g).map((p) => ({
          kind: "item" as const,
          id: `cls-${p.cls}`,
          label: p.cls === region.cls ? `${p.label} (current)` : p.label,
          disabled: p.cls === region.cls,
          run: () => opts.onChangeClass(p.cls),
        })),
      })),
    });

    // A clef can be marked as a real change of clef. Other symbols record
    // whether the person is correcting a misreading or emending the source.
    if ((region.cls || "").startsWith("clef.")) {
      entries.push({
        kind: "item",
        id: "clef-change",
        label: region.clef_change ? "Unmark clef change" : "Mark as clef change",
        run: opts.onToggleClefChange,
      });
    } else {
      entries.push({
        kind: "sub",
        id: "provenance",
        label: "Correction provenance",
        children: [
          {
            kind: "item",
            id: "intent-reading",
            label: region.intent === "reading" && region.edited ? "Lodovico misread this (current)" : "Lodovico misread this",
            run: opts.onIntentReading,
          },
          {
            kind: "item",
            id: "intent-emendation",
            label: region.intent === "emendation" ? "The source is wrong (current)" : "The source is wrong",
            run: opts.onIntentEmendation,
          },
        ],
      });
    }
  }

  entries.push(...overlayToggles(opts));
  return entries;
}

/** Commands for a right-click on empty page or staff. */
export function emptyMenuEntries(opts: {
  canInsert: boolean;
  showScore: boolean;
  showBoxes: boolean;
  showUnderlay: boolean;
  onInsertRest: (cls: string) => void;
  onInsertClef: (cls: string, pos: number) => void;
  onScore: () => void;
  onBoxes: () => void;
  onUnderlay: () => void;
}): MenuEntry[] {
  const entries: MenuEntry[] = [
    {
      kind: "sub",
      id: "insert-rest",
      label: "Insert rest",
      children: REST_PICKS.map((r) => ({
        kind: "item" as const,
        id: `rest-${r.cls}`,
        label: r.label,
        disabled: !opts.canInsert,
        run: () => opts.onInsertRest(r.cls),
      })),
    },
    {
      kind: "sub",
      id: "insert-clef",
      label: "Insert clef change",
      children: CLEF_PICKS.map((c) => ({
        kind: "item" as const,
        id: `clef-${c.id}`,
        label: c.label,
        disabled: !opts.canInsert,
        run: () => opts.onInsertClef(c.cls, c.pos),
      })),
    },
  ];
  entries.push(...overlayToggles(opts));
  return entries;
}

function MenuList({ entries, onPick, side }: { entries: MenuEntry[]; onPick: () => void; side: "root" | "sub" }) {
  const [openSub, setOpenSub] = useState<string | null>(null);
  return (
    <ul class={`ctx-list ctx-${side}`} role="menu">
      {entries.map((entry) => {
        if (entry.kind === "sep") return <li key={entry.id} class="ctx-sep" role="separator" />;
        if (entry.kind === "sub") {
          const open = openSub === entry.id;
          return (
            <li key={entry.id} class={`ctx-sub${open ? " open" : ""}`} role="none"
              onMouseEnter={() => setOpenSub(entry.id)}
              onMouseLeave={() => setOpenSub((cur) => (cur === entry.id ? null : cur))}>
              <button type="button" class="ctx-item ctx-more" role="menuitem" aria-haspopup="true" aria-expanded={open}
                data-testid={`ctx-${entry.id}`}
                onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpenSub(open ? null : entry.id); }}>
                <span>{entry.label}</span>
                <span class="ctx-caret" aria-hidden="true">▸</span>
              </button>
              {open && <MenuList entries={entry.children} onPick={onPick} side="sub" />}
            </li>
          );
        }
        return (
          <li key={entry.id} role="none">
            <button type="button" class="ctx-item" role="menuitem" disabled={!!entry.disabled} data-testid={`ctx-${entry.id}`}
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                if (entry.disabled) return;
                entry.run();
                onPick();
              }}>
              {entry.label}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * The floating menu. It is drawn in a fixed layer so zoom and pan of the
 * page do not move it. After the first paint the position is clamped so
 * the whole menu stays on screen.
 */
export function ContextMenu({ menu, onClose }: { menu: ContextMenuState; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ x: menu.x, y: menu.y });

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    setPos(clampMenu(menu.x, menu.y, r.width, r.height));
  }, [menu.x, menu.y, menu.entries]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      onClose();
    };
    const onDown = (e: PointerEvent) => {
      if (box.current && e.target instanceof Node && box.current.contains(e.target)) return;
      onClose();
    };
    // Capture so Escape closes the menu before the facsimile's own Escape
    // handler clears the selection.
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("pointerdown", onDown, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("pointerdown", onDown, true);
    };
  }, [onClose]);

  return (
    <div ref={box} class="ctx-menu" role="menu" data-testid="context-menu" style={{ left: `${pos.x}px`, top: `${pos.y}px` }}
      onContextMenu={(e) => { e.preventDefault(); e.stopPropagation(); }}>
      <MenuList entries={menu.entries} onPick={onClose} side="root" />
    </div>
  );
}

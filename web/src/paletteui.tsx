// The Palette tab: pick a symbol to add, or change the selected symbol's type.
//
// Pages and Project already share the left-hand group. This pane is the third
// tab in that group, so the facsimile can use the width that the old vertical
// strip used to take. The buttons still show notation drawings, highlight the
// current choice, and keep their tooltips. Keyboard shortcuts stay registered
// on the facsimile, which is always mounted.
import { PALETTE, VALUE_COLUMNS } from "./palette";
import { correctSymbol } from "./project";
import { getState, setState, useStore } from "./store";
import { ShadowMark } from "./viewer/overlays";

/** Palette click: change the selected symbol's type, or choose what the Add tool puts down. */
export function pickPalette(cls: string) {
  const s = getState();
  const r = s.project?.regions.find((x) => x.id === s.regionId);
  if (cls.startsWith("mensur.") || cls.startsWith("proport.")) setState({ noteMens: cls });
  if (r && r.kind === "symbol" && s.tool !== "add") {
    if (r.cls !== cls) correctSymbol(r, { cls }, "change symbol type");
    return;
  }
  setState({ paletteCls: cls, tool: "add" });
}

/** A small notation drawing for one palette button, so the eye can match the print. */
function PaletteGlyph({ cls }: { cls: string }) {
  const sp = 8;
  return (
    <svg class="pglyph" viewBox="-18 -28 36 56" width="28" height="36" aria-hidden="true">
      <ShadowMark cls={cls} pos={4} sp={sp} sx={0} sy={0} free={true} ix={0} iy={0} />
    </svg>
  );
}

function itemOf(cls: string) {
  return PALETTE.find((p) => p.cls === cls);
}

function PaletteButton({ cls, on }: { cls: string; on: boolean }) {
  const p = itemOf(cls);
  if (!p) return null;
  return (
    <button class={on ? "on" : ""} title={`${p.label} (${p.short})`} data-testid={`palette-${p.cls}`} onClick={() => pickPalette(p.cls)}>
      <PaletteGlyph cls={p.cls} />
      <span class="tag">{p.short}</span>
    </button>
  );
}

export function Palette() {
  const paletteCls = useStore((s) => s.paletteCls);
  const tool = useStore((s) => s.tool);
  const sel = useStore((s) => s.project?.regions.find((x) => x.id === s.regionId) || null);
  const editing = sel && sel.kind === "symbol" && tool !== "add";
  const chosen = (cls: string) => editing ? sel!.cls === cls : tool === "add" && paletteCls === cls;
  const groups = [...new Set(PALETTE.map((p) => p.group))].filter((g) => g !== "Notes" && g !== "Rests");
  return (
    <div class="palette" role="toolbar" aria-label="Symbol palette" data-testid="palette">
      <span class="ptitle">{editing ? "Change to:" : tool === "add" ? "Add:" : "Palette:"}</span>
      <span class="pgroup pvalues" title="Notes and rests">
        <small>Notes and rests</small>
        <span class="pvalue-grid">
          {VALUE_COLUMNS.map((col) => (
            <span class="pvalue-col" key={col.note}>
              <PaletteButton cls={col.note} on={chosen(col.note)} />
              {col.rests.map((cls) => <PaletteButton key={cls} cls={cls} on={chosen(cls)} />)}
            </span>
          ))}
        </span>
      </span>
      {groups.map((g) => (
        <span class="pgroup" title={g}>
          <small>{g}</small>
          {PALETTE.filter((p) => p.group === g).map((p) => (
            <PaletteButton key={p.cls} cls={p.cls} on={chosen(p.cls)} />
          ))}
        </span>
      ))}
    </div>
  );
}

export function PalettePanel() {
  return <Palette />;
}

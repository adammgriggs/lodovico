// The Palette tab: named palettes the person can search, fold, and edit.
//
// PALETTE in palette.ts is still the list of symbols. This pane only shows
// those symbols in the groups stored in settings. Clicking a symbol outside
// editing does what pickPalette did before. Reordering never uses drag and
// drop: with editing on, click a symbol to pick it up, then click another
// cell to put it down before that cell.
import { useEffect, useState } from "preact/hooks";
import { PALETTE, VALUE_COLUMNS } from "./palette";
import { correctSymbol } from "./project";
import { getState, setState, useStore } from "./store";
import { PARMESAN } from "./glyphs/parmesan";
import { ShadowMark } from "./glyphs/draw";
import {
  addCustomPalette,
  addFromMore,
  addToFavourites,
  currentPaletteLayout,
  deletePalette,
  expandAll,
  hidePalette,
  moreSymbols,
  movePalette,
  moveSymbolTo,
  putDown,
  resetAllPalettes,
  removeFromPalette,
  resetPalette,
  savePaletteLayout,
  searchSymbols,
  setCollapsed,
  setEditing,
  setPaletteOptions,
  setPaletteProps,
  showPalette,
  type PaletteGroup,
  type PaletteLayout,
} from "./palettemodel";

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

export const PALETTE_SP = 8;

function clefGlyphName(cls: string): string {
  return cls === "clef.G" ? "clefs.petrucci.g" : cls === "clef.F" ? "clefs.petrucci.f" : "";
}

export function paletteClefNudge(cls: string): number {
  const g = PARMESAN[clefGlyphName(cls)];
  if (!g) return 0;
  const box = paletteGlyphViewBox(cls).split(" ").map(Number);
  const boxCentre = box[1] + box[3] / 2;
  const glyphCentre = (g.y + g.h / 2) * PALETTE_SP;
  return Math.round((boxCentre - glyphCentre) * 1000) / 1000;
}

function paletteGlyphIsTall(cls: string): boolean {
  return cls.startsWith("clef.") || cls.startsWith("barLine") || cls === "repeat.sign" || cls.startsWith("ligature") || cls === "accid.natural";
}

export function paletteGlyphViewBox(cls: string): string {
  if (cls === "clef.F") return "-18 -30 36 60";
  if (!paletteGlyphIsTall(cls)) return "-18 -32 36 44";
  return "-18 -28 36 56";
}

export function paletteGlyphSvgHeight(cls: string): number {
  const boxH = Number(paletteGlyphViewBox(cls).split(" ")[3]);
  return Math.round((boxH / 56) * 36 * (40 / 28));
}

export function paletteClefGaps(cls: string): { above: number; below: number } | null {
  const g = PARMESAN[clefGlyphName(cls)];
  if (!g) return null;
  const top = g.y * PALETTE_SP + paletteClefNudge(cls);
  const bottom = (g.y + g.h) * PALETTE_SP + paletteClefNudge(cls);
  const box = paletteGlyphViewBox(cls).split(" ").map(Number);
  return { above: top - box[1], below: box[1] + box[3] - bottom };
}

export function paletteClefFits(cls: string, margin = 1.5): boolean {
  const gaps = paletteClefGaps(cls);
  return !!gaps && gaps.above >= margin && gaps.below >= margin;
}

export function paletteClefCentred(cls: string): boolean {
  const gaps = paletteClefGaps(cls);
  return !!gaps && Math.abs(gaps.above - gaps.below) < 0.01;
}

function PaletteGlyph({ cls, scale }: { cls: string; scale: number }) {
  const dy = paletteClefNudge(cls);
  const w = Math.round(40 * scale / 100);
  const h = Math.round(paletteGlyphSvgHeight(cls) * scale / 100);
  return (
    <svg class="pglyph" viewBox={paletteGlyphViewBox(cls)} width={w} height={h} aria-hidden="true">
      <g transform={dy ? `translate(0,${dy})` : undefined}>
        <ShadowMark cls={cls} pos={4} sp={PALETTE_SP} sx={0} sy={0} free={true} ix={0} iy={0} stemCentered={true} />
      </g>
    </svg>
  );
}

function itemOf(cls: string) {
  return PALETTE.find((p) => p.cls === cls);
}

function PaletteButton({ cls, on, scale, picked, onPick }: { cls: string; on: boolean; scale: number; picked?: boolean; onPick: () => void }) {
  const p = itemOf(cls);
  if (!p) return null;
  return (
    <button class={`${on ? "on" : ""}${picked ? " picked" : ""}`} title={`${p.label} (${p.short})`} data-testid={`palette-${p.cls}`} onClick={onPick}>
      <PaletteGlyph cls={p.cls} scale={scale} />
      <span class="tag">{p.short}</span>
    </button>
  );
}

export function Palette() {
  const paletteCls = useStore((s) => s.paletteCls);
  const tool = useStore((s) => s.tool);
  const sel = useStore((s) => s.project?.regions.find((x) => x.id === s.regionId) || null);
  const editingSel = sel && sel.kind === "symbol" && tool !== "add";
  const chosen = (cls: string) => editingSel ? sel!.cls === cls : tool === "add" && paletteCls === cls;
  const [layout, setLayout] = useState<PaletteLayout>(() => currentPaletteLayout());
  const [query, setQuery] = useState("");
  const [menu, setMenu] = useState<string | null>(null);
  const [moreMenu, setMoreMenu] = useState(false);
  const [symMenu, setSymMenu] = useState<{ palette: string; cls: string } | null>(null);
  const [picked, setPicked] = useState<{ palette: string; cls: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const [propsFor, setPropsFor] = useState<string | null>(null);

  const commit = (next: PaletteLayout) => {
    savePaletteLayout(next);
    setLayout(next);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && picked) {
        e.preventDefault();
        setPicked(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [picked]);

  const hits = searchSymbols(query);
  const visible = layout.palettes.filter((p) => !p.hidden);

  const clickSymbol = (group: PaletteGroup, cls: string) => {
    if (group.editing) {
      if (picked && picked.palette === group.id) {
        commit(putDown(layout, group.id, picked.cls, cls === picked.cls ? null : cls));
        setPicked(null);
        return;
      }
      setPicked({ palette: group.id, cls });
      return;
    }
    pickPalette(cls);
  };

  return (
    <div class="palette" role="toolbar" aria-label="Symbol palette" data-testid="palette">
      <div class="palette-top">
        <input data-testid="palette-search" value={query} placeholder="Search symbols" onInput={(e) => setQuery((e.target as HTMLInputElement).value)} />
        <button type="button" class="ghost" data-testid="palette-more" onClick={() => setMoreMenu(!moreMenu)}>⋯</button>
        {moreMenu && (
          <div class="palette-menu">
            <label class="toggle"><input type="checkbox" checked={layout.options.singleClick} onChange={() => commit(setPaletteOptions(layout, { singleClick: !layout.options.singleClick }))} /> Single click opens a palette</label>
            <label class="toggle"><input type="checkbox" checked={layout.options.onlyOne} onChange={() => commit(setPaletteOptions(layout, { onlyOne: !layout.options.onlyOne }))} /> Open only one palette at a time</label>
            <button type="button" onClick={() => { commit(expandAll(layout, false)); setMoreMenu(false); }}>Expand all</button>
            <button type="button" onClick={() => { commit(expandAll(layout, true)); setMoreMenu(false); }}>Collapse all</button>
            <button type="button" onClick={() => { commit(resetAllPalettes()); setMoreMenu(false); }}>Reset all palettes</button>
          </div>
        )}
      </div>
      {query.trim() ? (
        <span class="pgroup">
          {hits.map((cls) => <PaletteButton key={cls} cls={cls} on={chosen(cls)} scale={100} onPick={() => pickPalette(cls)} />)}
        </span>
      ) : visible.map((group) => (
        <section key={group.id} class="palette-group" data-testid={`palette-group-${group.id}`}>
          <div class="palette-title" onContextMenu={(e) => { e.preventDefault(); setMenu(group.id); }}
            onClick={() => {
              if (!layout.options.singleClick) return;
              commit(setCollapsed(layout, group.id, !group.collapsed, layout.options.onlyOne));
            }}>
            <span>{group.collapsed ? "▸" : "▾"} {group.name}</span>
            <button type="button" class="ghost" onClick={(e) => { e.stopPropagation(); setMenu(menu === group.id ? null : group.id); }}>⋯</button>
          </div>
          {menu === group.id && (
            <div class="palette-menu">
              <label class="toggle"><input type="checkbox" checked={group.editing} onChange={() => commit(setEditing(layout, group.id, !group.editing))} /> Enable editing</label>
              <button type="button" onClick={() => { commit(movePalette(layout, group.id, -1)); setMenu(null); }}>Move up</button>
              <button type="button" onClick={() => { commit(movePalette(layout, group.id, 1)); setMenu(null); }}>Move down</button>
              {group.preset
                ? <button type="button" onClick={() => { commit(hidePalette(layout, group.id)); setMenu(null); }}>Hide palette</button>
                : <button type="button" onClick={() => { if (confirm(`Delete palette “${group.name}”?`)) commit(deletePalette(layout, group.id)); setMenu(null); }}>Delete palette</button>}
              <button type="button" onClick={() => { commit(resetPalette(layout, group.id)); setMenu(null); }}>Reset palette</button>
              <button type="button" onClick={() => { setPropsFor(group.id); setMenu(null); }}>Palette properties…</button>
            </div>
          )}
          {!group.collapsed && (
            <div class={group.props.grid ? "pgroup" : "pgroup nogrid"} onContextMenu={(e) => e.preventDefault()}>
              {group.id === "notes" ? (
                <span class="pvalue-grid">
                  {VALUE_COLUMNS.map((col) => (
                    <span class="pvalue-col" key={col.note}>
                      {[col.note, ...col.rests].filter((cls) => group.cells.includes(cls)).map((cls) => (
                        <span key={cls} onContextMenu={(e) => { e.preventDefault(); setSymMenu({ palette: group.id, cls }); }}>
                          <PaletteButton cls={cls} on={chosen(cls)} scale={group.props.scale} picked={picked?.cls === cls && picked.palette === group.id} onPick={() => clickSymbol(group, cls)} />
                        </span>
                      ))}
                    </span>
                  ))}
                </span>
              ) : group.cells.map((cls) => (
                <span key={cls} onContextMenu={(e) => { e.preventDefault(); setSymMenu({ palette: group.id, cls }); }}>
                  <PaletteButton cls={cls} on={chosen(cls)} scale={group.props.scale} picked={picked?.cls === cls && picked.palette === group.id} onPick={() => clickSymbol(group, cls)} />
                </span>
              ))}
              {group.editing && (
                <button type="button" class="palette-end" onClick={() => { if (picked?.palette === group.id) { commit(putDown(layout, group.id, picked.cls, null)); setPicked(null); } }}>End</button>
              )}
              {group.editing && (
                <div class="palette-more">
                  <small>More</small>
                  {moreSymbols(group).map((cls) => (
                    <span key={cls} class="palette-more-row">
                      {itemOf(cls)?.label}
                      <button type="button" onClick={() => commit(addFromMore(layout, group.id, cls))}>Add</button>
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>
      ))}
      {symMenu && (
        <div class="palette-menu">
          <button type="button" onClick={() => { commit(removeFromPalette(layout, symMenu.palette, symMenu.cls)); setSymMenu(null); }}>Remove from palette</button>
          <button type="button" onClick={() => { commit(addToFavourites(layout, symMenu.cls)); setSymMenu(null); }}>Add to Favourites</button>
          <div>Move to palette</div>
          {layout.palettes.filter((p) => p.id !== symMenu.palette).map((p) => (
            <button type="button" key={p.id} onClick={() => { commit(moveSymbolTo(layout, symMenu.palette, symMenu.cls, p.id)); setSymMenu(null); }}>{p.name}</button>
          ))}
        </div>
      )}
      {propsFor && (() => {
        const g = layout.palettes.find((p) => p.id === propsFor);
        if (!g) return null;
        return (
          <div class="palette-menu">
            <label>Name <input value={g.name} onInput={(e) => commit(setPaletteProps(layout, g.id, { name: (e.target as HTMLInputElement).value }))} /></label>
            <label>Cell size
              <select value={g.props.cell} onChange={(e) => commit(setPaletteProps(layout, g.id, { cell: (e.target as HTMLSelectElement).value as any }))}>
                <option value="small">Small</option>
                <option value="medium">Medium</option>
                <option value="large">Large</option>
              </select>
            </label>
            <label>Symbol scale <input type="range" min={80} max={150} value={g.props.scale} onInput={(e) => commit(setPaletteProps(layout, g.id, { scale: Number((e.target as HTMLInputElement).value) }))} /></label>
            <label class="toggle"><input type="checkbox" checked={g.props.grid} onChange={() => commit(setPaletteProps(layout, g.id, { grid: !g.props.grid }))} /> Show grid</label>
            <button type="button" onClick={() => setPropsFor(null)}>Close</button>
          </div>
        );
      })()}
      <div class="palette-bottom">
        <button type="button" data-testid="palette-add" onClick={() => setAdding(!adding)}>Add palette…</button>
        {adding && (
          <div class="palette-menu">
            {layout.palettes.filter((p) => p.hidden).map((p) => (
              <button type="button" key={p.id} onClick={() => { commit(showPalette(layout, p.id)); setAdding(false); }}>{p.name}</button>
            ))}
            <button type="button" onClick={() => {
              const name = prompt("Name of the new palette", "Custom");
              if (name) commit(addCustomPalette(layout, name));
              setAdding(false);
            }}>New custom palette</button>
          </div>
        )}
      </div>
    </div>
  );
}

export function PalettePanel() {
  return <Palette />;
}

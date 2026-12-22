// The order a person walks the symbols: staff by staff, then left to right.
import type { Region } from "./api";
import { staffAt } from "./snap";

export type ReviewShow = "all" | "unreviewed" | "suggested" | "class";

type BoxRegion = Region & { x: number; y: number; w: number; h: number };

export function readingOrder(regions: BoxRegion[] | null | undefined, layout: { staves?: unknown } | null): BoxRegion[] {
  const symbols = (regions || []).filter((r) => r && r.kind === "symbol");
  const key = (r: BoxRegion): [number, number, number, string] => {
    let staff = Math.round((r.y + r.h / 2) / 180);
    try {
      const st = staffAt(layout, r.x + r.w / 2, r.y + r.h / 2);
      if (st) staff = st.index;
    } catch {
      /* a missing layout still has an up-to-down order */
    }
    return [staff, r.x, r.y, r.id];
  };
  return [...symbols].sort((a, b) => {
    const ka = key(a);
    const kb = key(b);
    for (let i = 0; i < ka.length; i++) {
      if (ka[i] < kb[i]) return -1;
      if (ka[i] > kb[i]) return 1;
    }
    return 0;
  });
}

/** The symbol after `id`, or the first symbol when nothing is selected. */
export function nextSymbol(regions: BoxRegion[] | null | undefined, layout: { staves?: unknown } | null, id: string | null): BoxRegion | null {
  const rs = readingOrder(regions, layout);
  if (!rs.length) return null;
  if (!id) return rs[0];
  const i = rs.findIndex((r) => r.id === id);
  if (i < 0) return rs[0];
  return rs[i + 1] || null;
}

export function showSymbol(r: { kind?: string; status?: string; cls?: string; origin?: string }, show: ReviewShow, cls: string): boolean {
  if (r.kind !== "symbol") return true;
  if (show === "unreviewed") return r.status === "suggested";
  if (show === "suggested") {
    const origin = r.origin || "";
    return r.status === "suggested" || (!!origin && origin !== "user" && !origin.startsWith("user-"));
  }
  if (show === "class") return !cls || r.cls === cls;
  return true;
}

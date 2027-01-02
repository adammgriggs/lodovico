// Where a pane sits when it is opened again.
//
// A closed pane remembers the neighbour it last sat beside. If that neighbour
// is gone, the pane returns to its usual place in the standard layout.

export type PanePlace = { referencePanel: string; direction: "within" | "left" | "right" | "above" | "below" };

/** Usual place of a pane in the standard layout. */
export function defaultPlace(id: string, narrow = false): PanePlace | undefined {
  if (id === "facsimile") return undefined;
  if (narrow) return { referencePanel: "facsimile", direction: "within" };
  if (id === "staff") return { referencePanel: "facsimile", direction: "below" };
  if (id === "pages") return { referencePanel: "facsimile", direction: "left" };
  if (id === "palette") return { referencePanel: "pages", direction: "within" };
  if (id === "regions") return { referencePanel: "facsimile", direction: "right" };
  if (id === "jobs") return { referencePanel: "regions", direction: "below" };
  if (id === "shortcuts") return { referencePanel: "jobs", direction: "within" };
  return { referencePanel: "facsimile", direction: "within" };
}

/**
 * Where to put a pane that is being opened. Prefer the saved place when its
 * reference pane is still open; otherwise use the standard place.
 */
export function pickPlace(
  id: string,
  saved: PanePlace | undefined,
  openIds: Set<string>,
  narrow = false,
): PanePlace | undefined {
  if (saved && openIds.has(saved.referencePanel)) return saved;
  const fallback = defaultPlace(id, narrow);
  if (fallback && openIds.has(fallback.referencePanel)) return fallback;
  if (openIds.has("facsimile")) return { referencePanel: "facsimile", direction: "within" };
  const first = [...openIds][0];
  return first ? { referencePanel: first, direction: "within" } : undefined;
}

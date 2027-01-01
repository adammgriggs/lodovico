// Period natural sign, redrawn as a clean engraved outline.
//
// The model is the owner's reference naturals from a period print: two thin
// upright stems, a compact box of two thick flat horizontal bars, the left
// stem rising above the box, and the right stem running noticeably longer
// below it. The traced paths were only a secondary check of those
// proportions. The box is centred on the note's staff position. Units are
// staff spaces; y grows downwards as SVG expects.
//
// Credit: drawn from a period print.

export const NATURAL_PATH =
  // Left stem, hairline weight, rising above the box.
  "M-0.22 -1.38 H-0.145 V-0.32 H-0.22 Z " +
  // Right stem, longer below the box (about 1.8 times the left rise).
  "M0.145 0.32 H0.22 V1.92 H0.145 Z " +
  // Upper and lower crossbars: thick, flat, slightly wider than the stem gap.
  "M-0.25 -0.50 H0.25 V-0.32 H-0.25 Z " +
  "M-0.25 0.32 H0.25 V0.50 H-0.25 Z";

export const NATURAL_BOX = { x: -0.25, y: -1.38, w: 0.50, h: 3.30 };

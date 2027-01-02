// Period natural sign, redrawn as a clean engraved outline.
//
// The model is the reference naturals from a period print: two upright
// stems, a compact box of two thick bars that rise slightly to the right,
// the left stem rising above the box, and the right stem running longer
// below it. The stems join both bars, so the box has sides. Units are
// staff spaces; y grows downwards as SVG expects.
//
// Credit: drawn from a period print.

export const NATURAL_PATH =
  // Left stem, 0.11 wide, from -1.38 down to 0.50.
  "M-0.25 -1.38 H-0.14 V0.50 H-0.25 Z " +
  // Right stem, 0.11 wide, from -0.50 down to 1.92.
  "M0.14 -0.50 H0.25 V1.92 H0.14 Z " +
  // Upper bar, 0.18 thick, rising 0.08 to the right, joined to both stems.
  "M-0.25 -0.50 L0.25 -0.58 L0.25 -0.40 L-0.25 -0.32 Z " +
  // Lower bar, 0.18 thick, rising 0.08 to the right, joined to both stems.
  "M-0.25 0.32 L0.25 0.24 L0.25 0.42 L-0.25 0.50 Z";

export const NATURAL_BOX = { x: -0.25, y: -1.38, w: 0.50, h: 3.30 };

// Where an accidental goes when a note is selected.
//
// A stemmed note's box is tall: its middle is the stem, not the note head.
// The sign belongs at the head's staff position, just to the left of the note,
// so the pitch reader applies it to that note.

export type NoteBox = { x: number; y: number; w: number; h: number; pos?: number | null };
export type HeadReading = { pos?: number; y?: number };

export function noteHead(
  note: NoteBox,
  reading: HeadReading | null | undefined,
  staffPos: number | null,
  yAt: (pos: number) => number,
): { pos: number | null; y: number } {
  if (typeof note.pos === "number") return { pos: note.pos, y: yAt(note.pos) };
  if (reading && typeof reading.pos === "number") {
    const y = typeof reading.y === "number" ? reading.y : yAt(reading.pos);
    return { pos: reading.pos, y };
  }
  return { pos: staffPos, y: note.y + note.h / 2 };
}

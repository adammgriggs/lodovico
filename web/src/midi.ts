// MIDI keyboard input through the browser's own Web MIDI support.
//
// A played key names a sounding pitch, including the octave. Lodovico chooses
// how to spell that pitch from the key signature and the note before it.
// J then walks the other spellings of the same sounding pitch.
//
// If the browser has no MIDI, or refuses access, the rest of Lodovico keeps
// working and a short message says so.

import { toast } from "./store";

const LETTERS = "cdefgab";
const STEP: Record<string, number> = { c: 0, d: 2, e: 4, f: 5, g: 7, a: 9, b: 11 };

export type Spelling = { letter: string; oct: number; alter: number };

/** Sounding MIDI note number of a spelled pitch. Middle C is 60. */
export function midiOf(letter: string, oct: number, alter: number): number {
  const L = letter.toLowerCase().slice(0, 1);
  return (oct + 1) * 12 + (STEP[L] ?? 0) + alter;
}

/** Every spelling of one sounding pitch that uses at most a double sharp or double flat. */
export function spellingsOf(midi: number): Spelling[] {
  const out: Spelling[] = [];
  const oct0 = Math.floor(midi / 12) - 1;
  for (let oct = oct0 - 1; oct <= oct0 + 1; oct++) {
    for (const letter of LETTERS) {
      const alter = midi - midiOf(letter, oct, 0);
      if (alter >= -2 && alter <= 2) out.push({ letter, oct, alter });
    }
  }
  // Stable order: letter, then octave, then alteration. J walks this list.
  out.sort((a, b) => a.oct - b.oct || LETTERS.indexOf(a.letter) - LETTERS.indexOf(b.letter) || a.alter - b.alter);
  return out;
}

/**
 * Choose a spelling from the key signature and the previous note.
 * A signature with flats prefers flats; one with sharps prefers sharps.
 * Otherwise the spelling nearest the previous note wins, then the smaller alteration.
 */
export function chooseSpelling(midi: number, signature: Record<string, number>, previous: Spelling | null): Spelling | null {
  const all = spellingsOf(midi);
  if (!all.length) return null;
  const flats = Object.values(signature).some((v) => v < 0);
  const sharps = Object.values(signature).some((v) => v > 0);
  const score = (s: Spelling) => {
    const sig = signature[s.letter] ?? 0;
    let n = 0;
    if (s.alter === sig) n -= 20;
    if (flats && !sharps && s.alter > 0) n += 8;
    if (sharps && !flats && s.alter < 0) n += 8;
    n += Math.abs(s.alter) * 2;
    if (previous) {
      const prev = midiOf(previous.letter, previous.oct, previous.alter);
      n += Math.abs(midiOf(s.letter, s.oct, s.alter) - prev) * 0.01;
      const leap = Math.abs((s.oct * 7 + LETTERS.indexOf(s.letter)) - (previous.oct * 7 + LETTERS.indexOf(previous.letter)));
      n += leap * 0.1;
    }
    return n;
  };
  return all.slice().sort((a, b) => score(a) - score(b))[0];
}

/** The next spelling of the same sounding pitch, wrapping around. */
export function nextSpelling(current: Spelling): Spelling | null {
  const midi = midiOf(current.letter, current.oct, current.alter);
  const all = spellingsOf(midi);
  if (!all.length) return null;
  const i = all.findIndex((s) => s.letter === current.letter && s.oct === current.oct && s.alter === current.alter);
  return all[(i + 1) % all.length];
}

export function alterName(alter: number): "" | "s" | "f" | "ss" | "ff" {
  if (alter === 1) return "s";
  if (alter === -1) return "f";
  if (alter === 2) return "ss";
  if (alter === -2) return "ff";
  return "";
}

/** Listen for note-on messages. Returns a function that stops listening. */
export function installMidi(onNote: (midi: number) => void): () => void {
  const nav = navigator as Navigator & { requestMIDIAccess?: (opts?: { sysex: boolean }) => Promise<MIDIAccess> };
  if (typeof nav.requestMIDIAccess !== "function") {
    toast("This browser cannot use a MIDI keyboard. Lodovico still works without one.", "", "info");
    return () => undefined;
  }
  let stopped = false;
  let access: MIDIAccess | null = null;
  const heard = new Set<number>();
  const bind = () => {
    if (!access || stopped) return;
    let n = 0;
    access.inputs.forEach((input) => {
      n++;
      input.onmidimessage = (ev) => {
        const data = ev.data;
        if (!data || data.length < 3) return;
        const status = data[0] & 0xf0;
        const note = data[1];
        const vel = data[2];
        if (status !== 0x90 || vel === 0) {
          heard.delete(note);
          return;
        }
        if (heard.has(note)) return;
        heard.add(note);
        onNote(note);
      };
    });
    if (!n) toast("No MIDI keyboard was found. Lodovico still works without one.", "", "info");
  };
  nav.requestMIDIAccess({ sysex: false }).then((acc) => {
    if (stopped) return;
    access = acc;
    acc.onstatechange = () => bind();
    bind();
  }).catch(() => {
    if (!stopped) toast("Lodovico could not open a MIDI keyboard. The rest of the screens still work.", "", "info");
  });
  return () => {
    stopped = true;
    if (access) {
      access.inputs.forEach((input) => { input.onmidimessage = null; });
      access.onstatechange = null;
    }
  };
}

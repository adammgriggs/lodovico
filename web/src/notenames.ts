// Spelling of a pitch the reader has already decided (letter, octave, sounding
// accidental). English is the default. The other names are LilyPond's.
// https://lilypond.org/doc/v2.27/Documentation/notation/note-names-in-other-languages.html

export const NOTE_LANGUAGES: { id: string; label: string }[] = [
  { id: "english", label: "English" },
  { id: "nederlands", label: "Nederlands" },
  { id: "catalan", label: "Català" },
  { id: "deutsch", label: "Deutsch" },
  { id: "espanol", label: "Español" },
  { id: "francais", label: "Français" },
  { id: "italiano", label: "Italiano" },
  { id: "norsk", label: "Norsk" },
  { id: "portugues", label: "Português" },
  { id: "suomi", label: "Suomi" },
  { id: "svenska", label: "Svenska" },
  { id: "vlaams", label: "Vlaams" },
];

const LETTERS = "cdefgab";
const STEPS: Record<string, number> = { n: 0, s: 1, f: -1, ss: 2, x: 2, ff: -2 };

/** The letter alone, with no octave: B, or the same letter in the chosen language. */
export function spellLetter(pname: string | null | undefined, language?: string): string {
  return spell(pname, 4, null, language).replace(/\d+$/, "");
}

export function spell(pname: string | null | undefined, oct: number | null | undefined, accid: string | null | undefined, language?: string): string {
  const letter = (pname || "c").toLowerCase().slice(0, 1);
  const L = LETTERS.includes(letter) ? letter : "c";
  const o = typeof oct === "number" && Number.isFinite(oct) ? Math.trunc(oct) : 4;
  const step = STEPS[accid || ""] || 0;
  const lang = NOTE_LANGUAGES.some((x) => x.id === language) ? language! : "english";
  if (lang === "english") {
    const mark = step === 1 ? "♯" : step === 2 ? "𝄪" : step === -1 ? "♭" : step === -2 ? "𝄫" : "";
    return `${L.toUpperCase()}${mark}${o}`;
  }
  return lily(lang, L, step) + String(o);
}

function lily(lang: string, letter: string, step: number): string {
  const syllables: Record<string, string[]> = {
    espanol: ["do", "re", "mi", "fa", "sol", "la", "si"],
    catalan: ["do", "re", "mi", "fa", "sol", "la", "si"],
    francais: ["do", "ré", "mi", "fa", "sol", "la", "si"],
    italiano: ["do", "re", "mi", "fa", "sol", "la", "si"],
    portugues: ["do", "re", "mi", "fa", "sol", "la", "si"],
    vlaams: ["do", "re", "mi", "fa", "sol", "la", "si"],
  };
  if (syllables[lang]) {
    const base = syllables[lang][LETTERS.indexOf(letter)];
    const suf = lang === "espanol" || lang === "portugues"
      ? ["bb", "b", "", "s", "ss"]
      : lang === "vlaams"
        ? ["bb", "b", "", "k", "kk"]
        : ["bb", "b", "", "d", "dd"];
    return base + suf[step + 2];
  }
  if (lang === "svenska") return swedish(letter, step);
  const sharp = step === 1 ? "is" : step === 2 ? "isis" : "";
  const flat = step === -1 ? "es" : step === -2 ? "eses" : "";
  if (lang === "deutsch" || lang === "norsk") return deutsch(letter, step, sharp, flat);
  if (step === 0) return letter;
  if (step > 0) return letter + sharp;
  if (letter === "e") return step === -1 ? "es" : "eses";
  if (letter === "a") return step === -1 ? "as" : "ases";
  if (letter === "b") return step === -1 ? "bes" : "beses";
  return letter + flat;
}

function deutsch(letter: string, step: number, sharp: string, flat: string): string {
  if (letter === "b") return ({ 0: "h", 1: "his", 2: "hisis", [-1]: "b", [-2]: "heses" } as Record<number, string>)[step];
  if (step === 0) return letter;
  if (step > 0) return letter + sharp;
  if (letter === "e") return step === -1 ? "es" : "eses";
  if (letter === "a") return step === -1 ? "as" : "ases";
  return letter + flat;
}

function swedish(letter: string, step: number): string {
  if (letter === "b") return ({ 0: "h", 1: "hiss", 2: "hississ", [-1]: "b", [-2]: "hessess" } as Record<number, string>)[step];
  if (step === 0) return letter;
  if (step === 1) return letter + "iss";
  if (step === 2) return letter + "ississ";
  if (letter === "e") return step === -1 ? "ess" : "essess";
  if (letter === "a") return step === -1 ? "ass" : "assess";
  return letter + (step === -1 ? "ess" : "essess");
}

# Importing editions (owner transcriptions)

`lodovico.editions` reads a modern edition and turns it back into a mensural voice. It is used
as training data and as a check on our readings. An edition is evidence, never ground truth:
it can contain editorial choices and slips, and the alignment keeps the two apart.

## Formats

MuseScore `.mscx` (uncompressed) and `.mscz` (zipped), in the MuseScore 3 and 4 formats, and
LilyPond `.ly` (the owner's authoritative editions; MuseScore is only data entry). MusicXML will
follow.

The input is untrusted:
* size limits: 20 MB for a score, 50 MB for a `.mscz`, 500 parts in a zip;
* the unpacked size of a zip member is checked, so a small file that unpacks huge is refused;
* no DTDs, no entities, no network;
* limits on the number of measures and notes.

Unreadable parts are reported as warnings, never guessed.

### LilyPond (`lodovico.editions.lilypond.read_ly`)

Read into the same events as a MuseScore file, so the mensural voice and the alignment are the
same. Per staff (`\new Staff`, named from `instrumentName`, the context id or the variable),
first voice only:

* pitch: absolute, `\relative` (with a start pitch, or without one: the first note as
  absolute), `\fixed`, `\absolute`, `\transpose`; octave checks (`c='`); chords (the first note,
  with the chord's size); note names in nederlands (default), english, deutsch, italiano,
  francais, espanol;
* values: `\maxima`, `\longa`, `\breve`, 1 ... 128, dots, `*n/m`, `\tuplet` / `\times`;
  the default value carries on; a repeated pitch may be written as just its
  duration (`a2 4 4`); `R1*n` gives one measure rest per measure; `s` is read as a rest
  (and said so);
* rest height: `\once \override Rest.staff-position`, a plain `\override`
  that holds until `\revert Rest.staff-position`, and a rest with no
  override (LilyPond's own default);
* ties (`~`), `\clef` (modern names and the mensural styles `petrucci-c3`, `mensural-f4`,
  `vaticana-do3` ...), `\time`, `\partial`, bar checks (a failed one is reported), `\key` (with the
  measure's earlier accidentals, which accidentals the edition prints, LilyPond's default style;
  `!` and `?` force one);
* `\header` title and composer (strings and markups).

**The owner's tags.** `\sa`, `\rpt`, `\ligOn`, `\ligOff` are the owner's own definitions, so
where each belongs is read from its definition when the file has one:

| definition | the tag goes with |
|---|---|
| `#(define-music-function ...)`, `\once \override ...`, `\set ...` | the note after it |
| `-\markup ...`, `-\tweak ...`, `#(define-event-function ...)`, `\[`, `\]` | the note before it |
| written after `-`, `^` or `_` (`c4-\sa`) | the note before it, whatever the definition |
| not defined in the file (e.g. in an `\include`) | the note before it, and the guess is reported (TAG_PLACEMENT_ASSUMED) |

`read_ly(data, tag_position={"\\sa": "before"})` says it outright. LilyPond's own ligature
brackets `\[ ... \]` are read as `\ligOn` / `\ligOff`. Text scripts on notes (`^"x"`) are kept
with the note's tags (so they show in the voice's other texts).

**Unknown commands** are ignored and listed with their counts and first line
(UNKNOWN_COMMAND, and `meta["unknown_commands"]`); nothing is guessed from them.

**Safe parse.** Scheme (`#...`, `$...`, `#{ ... #}`) is skipped by bracket matching (strings,
comments and character literals respected) and never evaluated; `\include` is never followed;
limits: 5 MB, 1 000 000 tokens, nesting 100 deep (also stops a variable that uses itself),
3 000 000 tokens read counting each use of a variable (stops "billion laughs"), 50 000 events,
20 000 measures, 12 octave marks, 6 dots. Anything wrong is an `InputRejected` / `TooLarge` /
`LimitExceeded`, never another exception; the reader is fuzzed with LilyPond fragments and with
random bytes (`tests/test_lilypond.py`).

Check on real music: the owner's 8-voice Iubilemus edition written out as LilyPond (relative
mode, tags as post-events) and read back gives all 2363 events exactly (measure, onset, value,
pitch spelling, ties, tags), and the same alignment with the 1597 partbooks as the `.mscz`.
The file stays with the owner's material, not in git.

## From modern to mensural values

* By default the edition's half note is the minim (setting `minim_is`), as usual for this
  repertory in 2/2. A 2/2 edition gets cut C, flagged `MENSUR_ASSUMED`.
* **Ties** are merged into one value: two tied wholes are a breve, and a whole tied to a half
  is a dotted semibreve. A tie sum with no single mensural value is kept as tied notes and
  flagged.
* **Rests split by barlines** are rejoined. A run of rests that crosses a barline is added up
  and rewritten on the mensural grid, the largest rest that starts on its own grid first.
  So a rest that starts mid-breve becomes S then B, as the prints write it.
  * These rests are marked `reconstructed` (in MEI, `rest type="reconstructed"`).
  * Rests inside one measure are kept as they are.
  * MuseScore's `measure` rests are read at their written length. Its multi-measure rest
    boxes are skipped, because they only display measures that are also in the file.
* **The owner's accidental tags** (staff text on the note):
  * `\sa` means printed in the source. MEI: `<accid accid="s" accid.ges="s"/>`, the
    diplomatic accidental.
  * `\rpt` means implied by repetition. MEI: `<accid accid.ges="s" func="edit" type="repetition"/>`,
    editorial and sounding only.
  * No tag means editorial or uncertain. MEI: `<accid accid.ges="…" func="edit" type="untagged"/>`,
    and the note is flagged `ACCIDENTAL_UNTAGGED`.
  * **Restatements.** MuseScore is the owner's data entry only (their LilyPond files are the
    real editions), and it writes an accidental again in every bar. So an untagged accidental
    whose note restates a `\sa` or `\rpt` one is no claim about the source: it is neither a
    source nor an editorial accidental. MEI: `type="restatement"`, flagged
    `ACCIDENTAL_RESTATED` (info). "Restates" means the previous note of the same letter and
    octave had the same accidental, came from a tag or a restatement, and lies in the same or
    the previous measure (`RESTATE_BARS = 1`).
  * Printed accidentals are counted by tag: `printed_on_sa`, `printed_on_rpt`,
    `printed_untagged`. An accidental MuseScore prints on a `\rpt` note counts in
    `printed_restatements`, not as a source accidental. Iubilemus Bassus: 3 flats are printed in
    MuseScore and 2 in the source; the third is on the `\rpt` note in the next bar.
* **Ligatures**: `\ligOn` on the first note and `\ligOff` on the last mark a ligature bracket.
  * The notes between them, both ends included, get `ligature` = the ligature's number, and the
    MEI has `<ligature>` around them.
  * The bracket is flagged when it has no `\ligOff` (`LIGATURE_NOT_CLOSED`), when a `\ligOff`
    has no `\ligOn` (`LIGATURE_OFF_ALONE`), when it has one note (`LIGATURE_ONE_NOTE`), when it
    holds a rest (`LIGATURE_HAS_REST`), and when a tag is on a rest (`LIGATURE_TAG_ON_REST`).
* **Titles:** if the title on the page and the metadata title disagree, the page title is used,
  with a warning. A corrected title can be given (`to_voice(..., title=...)`) and is recorded
  next to the file's own.

## Alignment with a reading of the source

`lodovico.editions.align.align(reading_events, edition_events)` aligns note by note. It is
global on the reading and free at the ends of the edition, so a single staff finds its place
in the whole piece. Each pair is classed:

| class | meaning |
|---|---|
| `agree` | the same kind, value and pitch |
| `editorial_accidental` | the edition's accidental is editorial (`\rpt`, untagged or a restatement) and the source prints none |
| `final_long_shortened` | the final long is shorter in the edition (an editorial convention) |
| `value` / `pitch` / `value_and_pitch` / `kind` | a disagreement, for review: a slip in the edition, an editorial choice, or our misreading |
| `reading_only` / `edition_only` | a gap on one side |

Pairs that score the same are broken in favour of the same pitch: our values are wrong far more
often than our pitches.

Ligatures are compared on their own (`ligatures`, `ligature_counts`). For each ligature of
the edition, and each one of the reading, the notes paired with it either form the same
ligature on the other side (`agree`) or are in no ligature there (`missed` / `extra`). Any
other grouping is `differ`. The symbol model has no ligature class yet, so every ligature of
the edition is `missed` for now.

`tools/align_parts.py EDITION PARTS.json --out DIR` reads every part page (one partbook voice
over one or more pages) and aligns each voice. `tools/annotate_parts.py`, with the same
arguments plus `--marks`, draws full-page, colour-coded pictures:
* every symbol is boxed by its class;
* every disagreement is labelled with both readings ("V: e5 / Ed: d5");
* every note the reading lacks gets a caret;
* staves that belong to no voice are greyed out;
* chosen spots are numbered, and a sheet shows them enlarged.

`tools/align_edition.py EDITION [--model] [--png OUT] [--json OUT]` aligns an edition with
our reading of the page: the tagged staves by default, or every staff with the symbol model
(`--model`).

## Export to MuseScore 3 (`lodovico.editions.write_mscz`)

`lodovico export-mscz PROJECT out.mscz [--page p-0001]` (and **Project › Export** in the
screens) writes the current reading of a page, or of every page in order as one staff, as
a MuseScore 3 file. The person's corrections (a staff position they set, an accidental
they marked heeded or unheeded, a symbol they added or deleted) are already in that
reading, so they appear in the file.

The file is the format MuseScore 3.6.2 saves: a `.mscz` zip containing `META-INF/container.xml`
and `score.mscx`, with `<museScore version="3.02">`. It is one staff, with:

* the first clef (and later clef changes);
* a time signature taken from the mensuration (C and cut-C become 2/1, one breve to a bar;
  O becomes 3/1);
* a key signature taken from the reading's signature flats or sharps;
* the notes and rests. A minim is a half note (the usual 1:2 reduction for late-16th-century
  music). **Breves, longs and maximas are written as MuseScore's own `breve`, `long` and
  `maxima` values**, not as tied whole notes, so a breve stays one note. MuseScore 3.6.2
  opens these and displays them. A note longer than a bar is given a longer bar rather than
  being split.

Custodes, dots (already counted in the note's length), ligature marks and review flags are
left out of the score; anything that cannot be written is listed. The file is checked by
reading it back with `read_mscz` (our importer) and, when MuseScore 3.6.2 is available, by
opening it headless (`mscore -o out.pdf`). It is not tested against MuseScore 4.

## Export to LilyPond (`lodovico.editions.write_ly`)

`lodovico export-ly PROJECT out.ly [--page p-0001] [--template NAME_OR_ID]` (and **Project › Export ›
Export LilyPond (.ly)…**) writes the current reading as a LilyPond 2.26 file.
Saved presets are listed with `lodovico ly-templates list`.
The music is defined above `\score` as `music = \relative … { ... }`; the staff
inside the score only calls `\music`. Original note values, printed accidentals,
and rest heights are kept. A stem command, written as `\once \stemDown`, appears only
before a note on the middle staff line whose printed stem points down. The default
template draws middle-line stems upward, so an upward stem there needs no command.
Notes elsewhere get no stem command, whichever way their printed stems point, and
LilyPond chooses their direction automatically.
`editions/lilypond.py` is the reader used to check the file by reading it back.
It also reads `\stemDown … \stemNeutral` runs, which files written elsewhere may contain.


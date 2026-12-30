# Default style: melodic rules

These are the melodic rules of `tools/symbols/make_default_strips.py`, which makes the default-style strips. It describes what Zarlino says about how one voice may move from note to note. Rules about how voices relate to each other (parallel fifths, consonance between parts, and so on) are left out, because these strips are single lines.

## Sources

- Gioseffo Zarlino, *Le istitutioni harmoniche*, Venice 1558. The quoted passages were checked against the Italian edition.
- English translation of Part III: G. Zarlino, *The Art of Counterpoint*, translated by Guy A. Marco and Claude V. Palisca, Yale University Press, 1968. The chapter numbers are the same as in the Italian edition.
- English translation of Part IV: *On the Modes*, translated by Marco and Palisca, 1968.
- Later "Palestrina style" summary, used only for the later conventions: Ars Nova Software, Counterpointer manual, melodic rules (https://www.ars-nova.com/cpmanual/melodic.htm), which cites Jeppesen, *The Style of Palestrina and the Dissonance*; and a class summary adapted from Jeppesen (https://drfeezell.com/smu/modalctp.pdf).

## What Zarlino himself says

**Allowed and forbidden melodic intervals (Part III, chapter 46).** A part should move "by true, legitimate intervals contained among the harmonic numbers, whether consonant or dissonant". He lists as consonant the octave, fifth, fourth, third "and other similar ones", and names the tenth (an octave plus a third) and even the twelfth, which Josquin used. As dissonant but legitimate he lists the semitone and the tone (the two kinds of step). He adds: "It is true that sometimes the seventh and the ninth are used, although rarely, as some good composers have used and still use." But the tritone, the diminished fifth (semidiapente) "and other similar ones" must not be used; they are hard to sing and offend the ear.

So, in plain terms, a single line may use:

| Interval | Zarlino |
|---|---|
| Step (semitone or tone) | yes, preferred |
| Third, fourth, fifth | yes |
| Sixth | yes (a consonance, "other similar ones") |
| Octave | yes |
| Tenth, twelfth | yes, mentioned as used |
| Seventh, ninth | sometimes, rarely |
| Tritone, diminished fifth, other augmented or diminished intervals | no |

Zarlino does not, in this chapter, separate the major sixth from the minor sixth, or say that a sixth may go only upward. Those restrictions belong to the later teaching.

**Tritone and diminished fifth (Part III, chapter 30).** These intervals "are not admitted in melodic motion"; he is astonished at composers who let a part sing one of them. He also warns against them arising between two voices, which is outside our single-line concern.

**Prefer stepwise motion (Part III, chapters 37 and 46).** Parts should proceed "by step, as much as possible", because steps are more natural than leaps: moving from one note to another through the notes between is the natural way. Chapter 46 repeats this, pointing back to chapter 37.

**Stay in a comfortable range (Part III, chapter 47).** A part should not stay long in its lowest or highest notes, because the singer tires.

**Beginnings and note values (Part III, chapter 45).** A part should not begin, on the beat, with a note shorter than a semiminim, because that starts with a very quick motion. Natural movements begin slowly, so beginnings should be slower than the middle. After a rest, start again with a semibreve or longer note, or with a minim followed by a semiminim. It is not praiseworthy to follow a plain semibreve with two or more semiminims, because that jumps suddenly from slow to fast; after a dotted semibreve, two semiminims are fine. Two or more semiminims may follow a minim.

**Endings (Part III, chapter 38).** A piece ends on a perfect consonance, the octave or unison, and the final note of the lowest part shows the mode. For one line, this means the line ends on the mode's final.

**Cadences (Part III, chapter 53).** A cadence closes a phrase. In the cadence one part moves by a tone and the other by a semitone, in contrary motion, and the semitone may be made by a chromatic sign (a sharp, or a natural cancelling a flat) on the part that rises. Cadences are placed on the regular notes of the mode.

**Modes, ranges and cadence notes (Part IV).** Zarlino numbers twelve modes. The odd ones are authentic: the octave runs from the final upward. The even ones are plagal: the same notes, but the octave runs from a fourth below the final to a fifth above it.

| Modes | Final | Authentic range | Plagal range |
|---|---|---|---|
| 1 / 2 | C | C to C | G to G |
| 3 / 4 | D | D to D | A to A |
| 5 / 6 | E | E to E | B to B |
| 7 / 8 | F | F to F | C to C |
| 9 / 10 | G | G to G | D to D |
| 11 / 12 | A | A to A | E to E |

The regular places to begin and to cadence are the ends of the fifth and fourth that make up the octave, and the note that divides the fifth into a third plus a third. For modes 1 and 2 he names C, E and G (Part IV, chapter 18). Chapter 31 says the tenor should move through the notes of its mode, and that a part should ideally stay within its eight notes, although going one or two notes beyond is a small licence.

## Later conventions ("Palestrina style", after Jeppesen), not Zarlino

These are useful habits of the later sixteenth century, but they are codified by later writers:

- After a leap, especially a large one or an upward one, the line usually turns back by step.
- The ascending minor sixth is allowed and is usually followed by a downward step; descending sixths are rare.
- No leap larger than an octave.
- No chromatic semitone (the same letter altered), and no augmented or diminished leaps.
- Leaps in the same direction one after another are uncommon, and when they happen they usually outline a triad.
- Immediate repeated notes are limited.
- A tritone should not be outlined across several notes.

## What the generator enforces

From Zarlino:

- Only legitimate intervals: unison, semitone, tone, thirds, fourth, fifth, sixths, octave. Sevenths are not used (Zarlino allows them only rarely, and the later style avoids them).
- No tritone, no diminished fifth, no other augmented or diminished interval, judged from the actual sounding pitches, including the key signature and any printed accidentals.
- Steps are preferred: about three quarters of moves are steps or repeated notes.
- Each line belongs to a mode: a final, an authentic or plagal range, and a key signature of none, one flat, or (occasionally) two flats. Notes stay inside that range, give or take one note of licence, and mostly on the staff.
- Lines usually begin on a longer note (semibreve, brevis or longa), often on the final or the fifth.
- Most lines end with a cadence onto the final or another regular cadence note, approached by step, with a longer note at the end. A leading note a tone below the cadence note is sharpened. Some lines are cut mid-phrase, since real strips are pieces of longer lines.
- Fusas (quavers) come in stepwise pairs after a minim or longer note.

From later convention, labelled as such:

- After a leap of a fourth or more, the next move goes back the other way, usually by step.
- Sixths are used only upward, mostly the minor sixth, and are followed by a downward step.
- No leap larger than an octave, no chromatic semitone.
- No two leaps in a row in the same direction.
- A repeated note at most once in a row.

Not enforced: outlining of a tritone across several notes, and anything that depends on other voices.

## Metre

The generator also plans the rhythm of every line. The independent checker is
`tools/symbols/check_metre.py`.

- A semibreve, minim or semiminim starts on a boundary of its own length.
  A semibreve may be syncopated by starting halfway, but the line must return
  to the semibreve grid soon afterwards.
- Breves and longas start on a semibreve boundary, usually at the start of a breve.
- Short notes (semiminims and fusae) form runs that end on a minim boundary.
  Fusae normally come in pairs or fours.
- A dotted note is followed by the shorter note that completes its beat.
- Short rests occur only between short notes. Other rests are minim, semibreve,
  breve or longa rests.
- A final longa before a single or double bar starts on a semibreve boundary.

The separate melody checker is `tools/symbols/check_melodies.py`.

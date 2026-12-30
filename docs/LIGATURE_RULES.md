# White mensural ligatures

This document describes, in plain language, how white mensural ligatures are
drawn. It is a specification of observed behaviour for Lodovico's own ligature
code. The description was recorded from LilyPond 2.26 documentation and trial
engravings. A ligature is a group of neighbouring notes joined into one figure.

The default-style generator leaves ligatures out unless `--ligatures` is given.
With that option, each ligature's labels are enclosed by `lig.open` and `lig.close`.
The metre checker does not currently check strips containing ligatures.

## 0. The basic idea

LilyPond has no separate input for the shape of a white mensural ligature. The writer encloses a run of notes in ligature brackets, giving each note its pitch and its written value, and LilyPond works out the shape of every note from three things: its own value, its place in the ligature (first, middle or last), and whether the next or previous note is higher or lower. The documentation presents this as a deliberate choice, because the musical meaning stays known to the program (for MIDI and for transcription).

The notes of a ligature are drawn touching, joined edge to edge, with a vertical joining line on the right edge of a note wherever the next note is at a different height. There is no gap between them.

## 1. Values allowed, and the shapes available

Only four values may appear in a ligature: maxima, longa, brevis and semibrevis. A minima or anything shorter is refused (see section 3).

The shapes LilyPond can draw for one note are:

| Shape | Look |
|---|---|
| Square | the ordinary brevis head (a square or diamond outline) |
| Longa shape | a square with a downward stem (tail) attached on its right side |
| Maxima shape | a wide rectangular head, about twice the width of a square, no stem |
| Left stem down | a downward stem on the left side of the note |
| Left stem up | an upward stem on the left side of the note |
| Right stem up | an upward stem on the right side (optional, see below) |
| Oblique half | one half of a slanted parallelogram (flexa) shared by two neighbouring notes |

Traditional names, for reference: a downward stem on the left of the first note is "cum proprietate"; no stem there is "sine proprietate"; an upward stem on the left is "cum opposita proprietate"; a last note that is a longa (by stem or by shape) is "cum perfectione", and a last note that is a brevis is "sine perfectione".

### 1.1 How each note's shape is chosen

Work through the notes from left to right. The first rule below that applies decides the shape.

| Case | Condition | Shape drawn |
|---|---|---|
| First note, descending to the next | first note is a brevis, next note lower | square with a downward stem on its left |
| First note, descending to the next | first note is a longa, next note lower | square with no stem |
| First note, ascending (or with the optional stem asked for) | first note is a brevis, next note higher | square with no stem; a downward left stem may be added on request |
| First note, ascending | first note is a longa, next note higher | longa shape (square with downward stem on its right) |
| First note | first note is a maxima | maxima shape |
| Any semibrevis, except the second of a pair | a semibrevis at the start, or a semibrevis that does not directly follow another semibrevis | square with an upward stem on its left |
| Second of two semibreves | a semibrevis directly after a semibrevis | plain square, no stem |
| After a semibrevis | a longa or maxima directly after a semibrevis | its normal shape (longa shape or maxima shape); allowed, though rare in sources |
| After a semibrevis | a brevis directly after a semibrevis | refused (section 3) |
| Last note, descending from the one before | last note is a brevis, and the note before it is drawn as a square (a brevis, a semibrevis, or a first longa that descends) | the last two notes become one descending oblique |
| Last note, descending from the one before | last note is a longa, and the note before it is not a semibrevis | square with no stem; a right stem may be added on request |
| Last note, descending | last note is a longa after a semibrevis, or a maxima | longa shape (right downward stem) or maxima shape |
| Anything else (middle notes, ascending last notes) | brevis | plain square |
| | longa | longa shape (square with downward stem on the right) |
| | maxima | maxima shape |

Notes on the table:

- A middle longa always gets the longa shape, with its downward stem on the right, whatever the direction.
- A middle brevis is a plain square.
- A maxima anywhere is the wide rectangle. On request it may be given a downward stem on its right; if it is the last note, an upward right stem may be requested instead.
- Semibreves are read in pairs. In a run of semibreves, the first of each pair carries the upward left stem and the second is a plain square; a leftover odd semibrevis carries its own upward stem. So three semibreves are drawn as (stemmed, plain, stemmed).
- An upward left stem in the middle of a ligature marks a semibrevis. LilyPond allows this even though the older theorists put such semibreves only at the start; its source notes that middle examples exist, though rarely.
- The joining line on the right of a note is lengthened when it would otherwise hide a stem, so a stem and a joining line on the same edge appear as one continuous stroke.

### 1.2 Two-note ligatures, both directions

Checked by rendering with LilyPond 2.26.0:

| Notes | Descending | Ascending |
|---|---|---|
| brevis brevis | descending oblique with a downward stem on the left | two plain squares |
| longa brevis | descending oblique with no stem | longa shape followed by a square |
| brevis longa | downward left stem, two squares, no right stem | square followed by longa shape |
| longa longa | descending oblique with no stem | longa shape followed by longa shape |
| semibrevis semibrevis | descending oblique with an upward stem on the left | upward left stem, two squares |
| semibrevis longa | upward left stem, two squares, downward stem on the right of the last | upward left stem, square, longa shape |
| brevis semibrevis | square, then square with upward stem on its left (allowed by LilyPond, not classical) | same |
| maxima ... | maxima shape, then the second note by the rules above | same |

## 2. Obliques (flexa)

By default LilyPond draws an oblique in only one situation: the ligature ends with a brevis that is lower than the note before it, and that previous note is drawn as a square. Then the last two notes are drawn as one descending oblique. This covers the descending endings brevis-brevis, the two-note longa-brevis, and semibrevis-semibrevis-brevis (where the oblique is the second semibrevis plus the final brevis). If the note before the final descending brevis is not square-shaped (for example a middle longa, or a maxima), the ligature is refused.

An oblique can also be asked for explicitly, by a setting placed on the second note of the pair. LilyPond grants it only when all of these hold:

- there is a previous note in the ligature;
- the previous note is drawn as a square (not a longa shape, not a maxima, not already half of an oblique);
- this note is a brevis or a semibrevis by written value;
- this note has no stem of its own;
- this pair is not immediately followed by a final descending brevis, which must itself form an oblique.

So an explicit oblique may go up or down, and may sit at the start or in the middle. A request that breaks one of these conditions is silently ignored and the notes are drawn as squares. There is no setting to forbid the default final descending oblique.

An oblique keeps any left stem belonging to its first note, so a descending oblique at the start shows the same stem distinction as squares: downward left stem means the first note is a brevis, no stem means a longa, upward left stem means a pair of semibreves.

The width of an oblique can be adjusted, but that changes only appearance.

## 3. What LilyPond refuses, and what it draws instead

| Problem | Message | Result seen in renders |
|---|---|---|
| A ligature with one note | "ligature with less than 2 heads" | nothing drawn for that note |
| A note that is a minima or shorter, or longer than a maxima | duration not one of the four values | that note is not drawn; the following notes are treated as a fresh start |
| Two neighbouring notes on the same pitch | "prime interval within ligature" | the second of the two is not drawn; the following notes start afresh |
| A brevis directly after a semibrevis | "semibrevis must not be followed by a brevis" | the brevis is not drawn; the following notes start afresh |
| Last note a descending brevis, and the note before it not square-shaped | "invalid ligature ending" | in the case tested (brevis longa brevis, last note descending) nothing of the ligature was drawn |
| A rest inside a ligature | "ligature may not contain rest" | the rest is ignored |
| Something with no pitch inside a ligature | "cannot determine pitch" | skipped, and the following notes start afresh |
| Ligature never closed, or closing bracket without opening | corresponding message | the unclosed ligature is dropped at the end |

"Start afresh" means the next note is treated as if it began a new ligature, so its shape follows the rules for a first note. If only one note is left after a skip, it is reported as a single-note ligature. A leftover single note that is a semibrevis was drawn as a square with an upward stem; a leftover single brevis was not drawn.

In every refused case LilyPond still finishes and produces output, but the picture no longer shows all the notes that were written, and the notes that remain may be drawn with the shape of a different position. Invalid ligatures also produce internal "programming error" messages.

Other limits: accidentals written inside a ligature are printed beside their own note rather than collected in front of the ligature, and can collide with the previous note. Horizontal spacing around ligatures can be poor.

## 4. Reading rules: from drawn shape back to values

For a recogniser, the useful direction is shape to values. These rules assume a valid ligature drawn with LilyPond's defaults (no optional stems added).

| What is seen | Reading |
|---|---|
| Upward stem on the left of a note (first or middle) | that note is a semibrevis; if the next note is a plain square and the note after that does not continue as an oblique ending, the next note is also a semibrevis |
| First note: square with downward stem on the left | first note is a brevis |
| First note: square with no stem, and the ligature descends from it (square or oblique) | first note is a longa |
| First note: square with no stem, and the second note is higher | first note is a brevis |
| First note: longa shape (downward stem on the right) | first note is a longa |
| Any note in longa shape (downward stem on its right) | that note is a longa |
| Wide rectangular head | maxima |
| Middle plain square, no stem | brevis (or the second of a semibrevis pair, if the note before has an upward left stem) |
| Last note: plain square, reached by an ascending step, no right stem | brevis |
| Last note: plain square, reached by a descending step, no right stem | longa |
| Last note: longa shape | longa, unless it follows a semibrevis and descends, where it is still a longa |
| Descending oblique at the end of the ligature | the two notes are brevis-brevis, longa-brevis (if no left stem and the oblique is the whole ligature), or semibrevis-semibrevis-brevis (if upward left stem) — the first note's left stem decides as in the first-note rows |
| Ascending oblique, or an oblique in the middle | the same values as the equivalent squares; an oblique only changes the look, except that the default final descending oblique always stands for two brevis-type notes as above |

Ambiguities to keep in mind:

- Without optional stems, a descending first longa and an ascending first brevis are both plain squares with no stem; the direction to the next note tells them apart.
- A descending final longa and a descending final brevis differ because the brevis ending is drawn as an oblique, while the longa ending is a separate square.
- An oblique in the middle or going upward can only come from an explicit request, so it does not change the values compared with squares.

## 5. Where LilyPond differs from period practice

Only points stated in LilyPond's own documentation or source notes are listed.

- The documentation says support for white mensural ligatures is "limited".
- Optional stems that sources sometimes use and sometimes omit are off by default, and can be turned on: a downward left stem on an ascending first brevis; a downward right stem on a maxima; a right stem on a descending final longa (downward, or upward). So a print that uses one of these optional stems cannot be reproduced unless that option is set. Whether a given print uses them is a matter for the source, not decided here.
- Semibreves in the middle of a ligature, marked by an upward left stem, are allowed. The source notes that theorists require such semibreves at the beginning, but that middle examples occur rarely.
- A longa or maxima after a semibrevis is allowed. The source notes that theorists require a semibrevis there, but that longa and maxima can be shown unambiguously and occur, very rarely.
- A brevis after a semibrevis is refused.
- Accidentals inside a ligature are not moved in front of it, although the documentation says accidentals must be collected and printed before the ligature.
- Black (coloured) ligature notes can be drawn by choosing a black note-head style; this note does not cover the meaning of coloration.
- Ligatures of more than one voice, and notes that differ only by accidentals, are mentioned in the source as not handled. Not tested.

Uncertain: the exact appearance when an invalid ligature ending occurs in longer ligatures was tested only for brevis-longa-brevis; other invalid endings may leave partial drawings. The behaviour of rests and unpitched events inside ligatures was read from the source but not rendered.

# Printing conventions imitated by the default style

The default-style generator, `tools/symbols/make_default_strips.py`, imitates
printed white mensural music of the sixteenth and early seventeenth centuries.
This document summarises the prints examined and says how the generator uses
those observations. No pictures of the prints are included.

## Stems

Sixteen staves from printed sources were read note by note.

| Print | Observed stems |
| --- | --- |
| Arcadelt 1539 | Mixed. Most stems point up, including notes on the middle line. Three stems point down: the b' minim, the dotted g' minim on the middle line, and the f' minim just after the second rest. The second half of the line is all stems up. |
| Hassler 1599 | Almost always down, including the middle line. The one exception is the first stemmed note, a c'' minim, whose stem points up. |
| Gombert 1541 | Always down, including low notes and the middle line. |
| Phalese 1583 | Always down, including high notes and the middle line. |
| Regnart 1590 | Always down, including the fusas and the middle line. |
| Susato 1544 | Always up, including high notes and the middle line. |
| Praetorius 1616 | Mostly down. The first stemmed note, a c'' minim, and the last stemmed note, a gis' minim, both point up. The notes between them, including those on and below the middle line, point down. |
| Lechner 1576 | Stems up, including the middle line, except the low b minim below the staff, whose stem points down. |
| Raverii 1608 | Always down, including the middle line. |
| Bendusi 1553 | Always up, including the middle line. |
| Buus 1547 | Always down, including the middle line. |
| Divina 1583 | Always down, including the middle line. |
| Divina 1583 | Always down, including the middle line. |
| Haussmann 1602 | Mixed, and not decided by staff position. Notes on the middle line (g') go both ways: some up, some down. Higher notes also go both ways. |
| Haussmann 1602 | Mixed, and not decided by staff position. Of the three g' minims on the middle line, the stems point up. The high c'' points down, and so do the f' and the later a'. |
| Lasso 1570 | Stems up, including the middle line, except the low b minim below the staff, whose stem points down. |

Many of these prints point all or nearly all stems down. Susato and Bendusi
point them all up. Phalèse 1583 does so even for high notes, and Gombert 1541
even for low notes. The two Haussmann staves mix directions without following
the middle line. Printers shared no single convention for the middle line.

The current generator points stems of notes below the middle line up and stems
of notes above it down. Only middle-line notes vary: 55% of strips point all
of them down, 30% point all of them up, and 15% choose note by note. This is
therefore narrower than the full variety seen in the prints. Ligatures keep
their own stem directions, because a stem in a ligature can change the note's
value. Changing stem directions does not change the labels.

## Spacing and signs

- Every note and rest receives about the same horizontal room, as in the
  printed part books. The generator writes each sign with a multiplier that
  makes its written length equal to a quarter note, then uses LilyPond's
  proportional notation. Each strip varies this spacing slightly. If signs still
  overlap, the strip is engraved again with wider spacing, up to four times.
- The generator uses all ten common mensural clefs evenly: C clefs on lines
  1 to 5, F clefs on lines 3 to 5, and G clefs on lines 1 and 2. Four in five
  F clefs use the Petrucci form for the correct staff line.
- A triple-metre sign is an O, a 3, or a C followed by a 3. The 3 has a flat
  top, an angular middle and tapered ends, based on the digit in Phalèse 1583.
  LilyPond's modern digit is not used there.
- A double bar consists of two thin lines of equal weight. A repeat consists
  of two thin lines with dots on both sides. Some strips end with a single
  barline, which closes a section, and others simply stop in the middle of the music.
- Natural signs in some prints look like an X: two diagonal strokes with
  slightly heavier ends, sitting in one staff space. The generator still draws
  LilyPond's modern natural sign, which is a known difference from those prints.

## Rests

- A semibreve rest hangs down from a staff line.
- A minim or shorter rest sits on top of a staff line.
- A breve rest fills one space, between two staff lines.
- A longa rest spans two spaces and is centred on a staff line. A perfect
  longa rest and an imperfect longa rest look the same.

Rests are placed near the notes around them, because printed rests are not
always at the middle of the staff.

In the prints examined, longa rests were centred on the middle line or on the
line immediately above or below it. A run of longa rests was written in pairs:
both rests of a pair had the same height, and the next pair moved one line up
or down. This makes waves and staircases that return toward the middle. For
example, eight rests may go: high, high, middle, middle, low, low, middle, middle.
A single longa rest may be at any of the three heights. Breve rests often follow
a run of longa rests, but none was seen inside such a run. Breve rests appeared
in all four spaces of the staff.

The generator follows these positions for longa rests. Whatever height is drawn,
every rest is labelled at the same nominal position, because the reader only
needs to recognise the kind of rest.

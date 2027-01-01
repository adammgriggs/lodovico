# Durations: the `late16` profile

Lodovico turns a voice's recognised symbols into durations with **period profiles**. One
profile is built. Its id is `late16`, and it is written from late-16th-century practice
(the Apel rules below). Lodovico uses it for every print, including mid-century prints:
they use the same signs and note values. Where practice differs (B S S B, minor colour,
a bare 3, cut C), the choice is a setting for each source.

Signs and practices this profile does not cover are never guessed. They get no value and
a flag for review (see **Flagged for review, never guessed**). The other profiles
(`mid16`, `late15`, `early15`) are placeholders. They read nothing: every symbol gets no
value and the voice gets one `PROFILE_STUB` flag for review.

The rules are Lodovico's own wording. Page references are to Willi Apel, *The Notation of
Polyphonic Music 900-1600* (5th ed., 1961), Part II. Rule ids such as LG5 and IM1 are the ids in
the project author's rule notes (`apel-rules/MENSURAL_RULES.md`, not in this repository). No text, figures
or examples from the book are included here.

Code: `src/lodovico/rhythm/` (`read_voice`, `PROFILES`, `Settings`, `from_symbols.tokens_from_symbols`).

## Units and output

* Values are exact fractions **in minims**: Mx 16, L 8, B 4, S 2, M 1, Sm 1/2, F 1/4, Sf 1/8
  under imperfect tempus and prolation.
* `minims` is the written value: what the notation means inside its own sign. `sounding` is the
  value against integer valor, after proportions and the cut-C reading.
* `start` is the position in written minims from the start of the passage.
* `read_voice` returns the entries (one per note, rest, dot or dash) and flags. A value is
  `None` when the symbol is not read, and a flag always says why.

## What late16 reads

| Point | late16 reading | Apel |
|---|---|---|
| Signs | C = imperfect tempus and prolation. C| = the same values; for sounding values, a dupla or just a time signature (setting `cut_c`). O = perfect tempus. | pp. 96-99, 147, 191-192 |
| Dots | After a note in imperfect mensuration: dot of addition, the value plus half of it. | pp. 108-109 |
| Rests | Their value from their size; a long rest covering 3 spaces is perfect. | pp. 94-95 |
| Rests in a triple section | Inside `O`, a bare `3`, `C3`, `C|3` or `3/2`, a breve rest is perfect (`= 3` semibreves) and a long rest stays imperfect (`= 2` perfect breves). Neither reading is flagged. Each rest can still be overridden (`perfect`: true or false). | pp. 94-95, 107 |
| Simple ligatures | Binaria and ternaria by the propriety and perfection rules (c.s.p., s.p., c.o.p.). | pp. 87-95 (LG1-LG7) |
| Coloration (duple) | A black note loses a third (hemiola), in groups of three. Black S + black M (minor colour) is a dotted pair (setting `minor_color`). | pp. 126-131 (CO1-CO7) |
| Coloration (triple) | Black B = 4, L = 8, S = 2, M = 2/3: imperfect values in a perfect context. | pp. 127-129 (CO8) |
| Perfect tempus (O) | Perfection, imperfection a.p.p. and a.p.a., and the dot of division. In late practice B S S B is two imperfect B (setting `bssb`). | pp. 107-115 (IM1-IM9) |
| Proportions | 2 (dupla), 3 (tripla), 3/2 (sesquialtera). Successive figures multiply. C3 and C|3 are tripla; C|3/2 is tripla. | pp. 145-162 |
| A bare 3 | When other voices stay in duple: sesquialtera, three S in the time of two (setting `bare_3`). | pp. 157-159, 193-194 |

Under O, a small dynamic programme runs over the grid (position in the perfection, the base
of the dot). It costs each reading by Apel's preferences and returns the cheapest one. Where
another reading is within half a point it adds `AMBIGUOUS`. Where the passage does not add up
to whole perfections it adds `TOTAL`. An open-ended passage, a fragment or a staff, need not
close.

### Rests inside a triple section

When the voice is in a triple field — the sign `O`, a bare figure `3`, `C3`, `C|3`, or
`3/2` — Lodovico reads rests as follows, and does not raise a review flag for the default:

* A **breve rest** is perfect: three semibreves (6 minims).
* A **long rest** stays imperfect: two perfect breves (12 minims). A long rest drawn across
  three spaces is perfect modus and is still sent for review, unless that rest is overridden.

Each rest may carry its own `perfect` true or false. That override wins over the section
default, so a breve rest can be read as two semibreves, or a long rest as three perfect
breves, when the print or the editor asks for it. In duple time (`C`, `C|`) a breve rest
stays two semibreves.

## Flagged for review, never guessed

`OUT_OF_PROFILE` (severity `review`) means the values are left empty. It covers:

* prolatio perfecta (C., O.); cut O; a reversed C; O3, O 3/2;
* perfect modus or maximodus;
* proportions other than 2, 3 and 3/2 (4/3 and the like);
* alteration outside the B S S B choice;
* ad partem imperfection of a long by small values;
* complex ligatures: an ascending oblique binaria, a double length, a dash, a colored ligature,
  a left tail on a later note, an unknown tail, unisons;
* minor colour in a triple section;
* coloured notes next to anything under review;
* a vertical dash (a rest, a repeat or a section mark).

Other flags:

* `BAD_TOKEN`: a symbol was unreadable and skipped.
* `STRAY_DOT`: a dot fits no reading.
* `COLOR_GROUP`: a black run is not a multiple of three.
* `SYNCOPATION`: a note, as `note`.
* `LONE_FUSA`: a single fusa, as `note`.
* `NO_SIGN`: C was assumed, as `note`.

## Contested points: per-source settings

| Setting | Default (late16) | Other | Apel |
|---|---|---|---|
| `bssb` | `imperfection` | `alteration` | pp. 113-115, 136 |
| `minor_color` | `dotted` | `triplet` | pp. 128-130 |
| `bare_3` | `sesquialtera` | `tripla` | pp. 157-159, 193-194 |
| `cut_c` | `dupla` | `signature` | pp. 147, 191-192 |

`read_voice` rereads the voice with each other choice. At every entry whose value would
change, it adds a `CHOICE` flag (severity `choice`) giving the other values.

If the other choice only rescales the whole voice by one factor, as cut C does in a voice
entirely in C|, the flag is `CHOICE_SCALE` (a `note`). That choice matters only against
other voices.

## Validation

* `tests/fixtures/rhythm/apel_cases_late16.json` holds 101 cases, built by
  `tools/build_rhythm_fixture.py` from the project author's own schematic cases with page references.
  * 64 match Apel's values exactly, sometimes with an honest `AMBIGUOUS` or `CHOICE` flag.
  * 33 are flagged out of profile, as they should be.
  * 4 have a documented late16 reading:
    * ALT-01 and ALT-07 read B S S B as imperfection (`bssb=alteration` gives Apel's reading);
    * ALT-09 gives the 3+3 reading that Apel also allows;
    * SRC-02 has the same symbols as COL-09 and is read as coloration. Whether its
      blackening is a misprint cannot be told from the symbols.
* `tools/rhythm_page.py` reads the Gabrieli 1597 eval page (staves 1 and 9) from the tagged
  symbols and from the symbol model. A single part-book gives only weak evidence, and the tool
  checks what there is:
  * the semibreve beat in C|;
  * a count back from the final long;
  * every other reading of the unsure rests.
* `tests/test_rhythm.py` runs the cases, checks settings and stubs, and fuzzes random token
  and symbol sequences: they never crash, and any error is a LodovicoError.

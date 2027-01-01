# Using Lodovico

This is the plain walkthrough: how to sit down and work on a source.
The README is the full list of commands, limits and safety rules. If
this page and the README ever disagree, follow the README.

How to install is in the README, under **Installing**. When that
finishes, run `lodovico install-check`. The usual Windows and Mac
problems are in [INSTALL.md](INSTALL.md).

## What a project is

A project is a folder for one source, or for the pages of it you are
working on. Your scan or PDF is copied in and left as it was. Lodovico
does not edit that original.

On top of the pages it keeps a reading: where the staves are, which
symbols it thinks it sees, and any corrections you make. That reading
is not your edition. Your LilyPond files stay the edition. Lodovico can
read a MuseScore or LilyPond file in, so the edition can be compared
with the source. It can also write the current reading out as LilyPond.
Writing MusicXML is not done yet.

Changes are saved in the project folder as you go. When you want one
file you can copy or back up, save the project as a `.lodovico` file.

## Keeping Lodovico up to date while it is in development

Lodovico is still changing quickly. A temporary updater can fetch a newer
copy from GitHub. You only need one last manual install.

These are the folders the install steps create. If you put the environment
somewhere else, use your own folder.

On Windows, in PowerShell:

```powershell
& "$HOME\Documents\lodovico-env\Scripts\Activate.ps1"
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
```

On a Mac, in Terminal:

```bash
source ~/Documents/lodovico-env/bin/activate
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
```

On Linux, in Terminal:

```bash
source ~/lodovico-env/bin/activate
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
```

After that, start the screens as usual. If a newer version is on GitHub,
a banner says **A new version of Lodovico is available**, with **Update now**
and **Later**. **Update now** downloads the new copy, installs it, and
restarts. You can also run `lodovico update`, or `lodovico update --check`
to look without installing.

If an update fails, the banner shows a plain error. Your project is not
changed. To try again by hand:

```powershell
& "$HOME\Documents\lodovico-env\Scripts\Activate.ps1"
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
lodovico serve --open
```

On a Mac:

```bash
source ~/Documents/lodovico-env/bin/activate
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
lodovico serve --open
```

On Linux:

```bash
source ~/lodovico-env/bin/activate
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
lodovico serve --open
```

If GitHub cannot be reached, Lodovico stays quiet and shows no banner.

## Start the screens

The screens run in your usual web browser. Nothing is sent off this
computer. A small program stays running in a window, and only this
computer can talk to it.

These are the folders the install steps create. If you put the environment
somewhere else, use your own folder.

On Windows, in PowerShell:

```powershell
& "$HOME\Documents\lodovico-env\Scripts\Activate.ps1"
lodovico serve --open
```

On a Mac, in Terminal:

```bash
source ~/Documents/lodovico-env/bin/activate
lodovico serve --open
```

On Linux, in Terminal:

```bash
source ~/lodovico-env/bin/activate
lodovico serve --open
```

Leave the window open while you work. To stop, click the
window and press Ctrl+C.

If the browser does not open, copy the link that was printed. It looks
like `http://127.0.0.1:8765/?token=…`. Use the new link each time you
start. An old bookmark will not get you in.

## A working session

The menu bar at the top has **File**, **Edit**, **View** and **Help**.
**View › Panes** lists every pane. A tick means it is open. Click a pane to
open it where it was last, or to close it. Facsimile and Fair copy stay open.
F2 opens or closes Shortcuts, F4 Project, F8 Regions, F9 Palette.
**File › Open Project…** and **File › New Project…** open a real folder
dialog. If the project has unsaved changes, a small window asks **Save**,
**Don't save**, or **Cancel**. Enter chooses Save; Escape chooses Cancel.
The same window appears before **Close Project** and **Quit**.
**Pages…** on the facsimile toolbar opens a grid of page pictures.
PageUp and PageDown turn pages.

1. In the **Project** pane, create a project or open one you already
   have. Recent projects are listed. **Choose folder…** opens a folder
   dialog; **Type a path instead** is there if the dialog cannot open.
2. Add pages. **Choose files…** for scans (PNG, JPEG, TIFF or PDF). Or
   paste a IIIF link from a library viewer and say which pages, for
   example `1-4`. A few public sources are under **Demo library**.
   Arcadelt's *Il primo libro di madrigali* (1539, Cantus) is one of
   them. Each demo import takes at most 10 pages at a time.
3. Open a page in the **Facsimile** pane. Drag to move around. The
   wheel pans up and down; hold Shift and the wheel pans sideways.
   Hold Ctrl and roll the wheel, or pinch the trackpad, to zoom the
   image under the pointer. That zooms only the page image, not the
   rest of the window. Click the page image first, then Ctrl and +
   zooms in, Ctrl and − zooms out, and Ctrl and 0 fits the whole page.
   The + and − buttons on the toolbar do the same. A very large scan
   is prepared the first time you open it. That work shows in the
   **Jobs** pane, and you can cancel it.
4. **Find staves** (Shift+D). L shows or hides the staff lines.
   Suggested regions appear dashed, with a confidence number. Press
   **A** to accept the selected one, **X** to reject it. What you
   accept is kept. What you reject is not suggested again. Finding
   staves again does not change a region you drew or accepted.
5. **Find symbols**. This is a first, rough model. Notes come out
   better than dots, bar lines and custodes. It also looks for
   mensuration signs, and for sharps and flats in their older shapes
   (a lattice or an X for a sharp, a round or a square flat). A sign
   can still be missed, so check each suggestion.
   Accept or reject them the same way,
   with A and X. Two boxes are not left on one sign. Ink that has
   soaked through from the other side of the leaf is left out when it
   is much fainter than the page's own ink, and so are faint marks on
   a staff after the music has ended. A real note is kept even if that
   means a few false ones remain. The Regions pane can switch the reader to **Whole
   staff**, which reads each staff as one line. That choice, and the
   optional adaptation, are described in
   [STAFF_CTC.md](STAFF_CTC.md). This reader can also be trained on strips in the
   default style, which Lodovico engraves with LilyPond 2.26; see
   [REBUILD_TRAINING.md](REBUILD_TRAINING.md).
6. Correct what is wrong. The Palette tab, beside Pages and Project,
   has note and rest values, accidentals, the dot, custos, the fermata,
   the signum, clefs, ligatures, and the time signs (C, cut C, O, cut O,
   the dotted and reversed signs, and the figures 3, 3/2 and 2, including
   C3 and cut C 3). Notes sit above the rests of the same value.
   * **E** adds a symbol and brings the Palette to the front, reopening it if it was closed. Pick a sign in the palette. A light-blue
     shadow follows the pointer over a staff and sits on the nearest
     line or space, at the place the sign will land. A G clef sits
     with its curl on the G line. A rest sits with its hanging or
     standing line under the click's visual centre. Above or below the staff it draws ledger lines.
     Rests stay within the five staff lines. A semibreve rest hangs
     from a line, and a minim or shorter rest stands on a line. A breve
     rest fills one space between two lines, and a longa rest fills two
     spaces, from one line to the line two spaces above. You can choose
     another allowed position under **Rest position** in the Regions
     pane, or with the ↑ / ↓ keys. Where a rest
     sits does not change how long it lasts. Perfect and imperfect longa
     rests are drawn alike but have separate palette buttons. A clef sits on a line,
     and that line is the clef: C on the bottom line is C1, on the
     fourth line C4; F on the middle line is F3, on the fourth F4;
     G on the second line is G2.      A custos takes its pitch from the
     clef, the same way a note does. Accidentals and dots may sit on
     a line or in a space. A time sign sits on the middle line of the
     staff. Click to put the sign down.
     Sideways, the click keeps the pointer, or slides onto the nearby
     ink of the sign. Hold **Alt** to keep the raw sideways place of
     the pointer. Up and down, the sign still sits on the nearest line
     or space. Escape, or moving off the staff, hides the shadow.
     You can still drag a box around a sign instead of clicking.
     Ligatures are not snapped. A ligature is several notes at once,
     and it needs its own way of being placed. That is still to do.
   * Putting a sign down, or moving one, is a correction of the reading.
     It is not a claim that the print itself is wrong.
   * Click a box once to select it. Click that same box again to pick it
     up. Move the pointer, then click to put it down. Clicking a different
     box selects that one instead. No dragging is required. While the box
     moves, the score overlay stays on that symbol and moves with it.
     Moving uses the same ink fit as putting a sign down, then the staff
     snap. Hold Alt to keep the move free. Resizing never snaps.
   * **N** turns note input on and off. A blue bar appears while it is
     on, and it lists the keys. Escape leaves note input. Tab moves to
     the next region (that used to be N).
   * In note input, A to G enter a pitch. The letter is the nearest one
     of that name to the note before it, read with the clef that is in
     force (the clef's line is the one you set). If a note is selected,
     the letter changes that note and moves on to the next one. If
     nothing is selected, the note is inserted after the cursor, on the
     staff, just to the right of the previous sign.
   * The number keys choose the value, in the same order as MuseScore:
     3 semifusa, 4 fusa, 5 semiminim, 6 minim, 7 semibreve, 8 breve,
     9 longa. The maxima is the grave key, just to the left of 1. 0 enters
     a rest of that value. The full stop (.) adds or removes a dot.
   * Up and down move the selected note by one step of the staff (a line
     to a space, or a space to a line), not by a semitone. Ctrl+up and
     Ctrl+down move it by an octave. A sharp, flat or natural is entered
     on its own: minus (−) is flat, equals (=) is sharp, and the
     apostrophe (') is natural. Press the same key again to remove it.
     The sign is put on the note's own line or space, just to the left
     of the note head, whether the stem goes up or down. Up and down
     never add an accidental by themselves.
     T enters the time sign (cut C, unless you have chosen another one
     in the palette). Shift+T moves to the next time sign. The blue bar
     names the one T will enter.
   * A MIDI keyboard can be used with no extra driver. With a note
     selected, a played key sets that note’s pitch, including the octave.
     In note input, played keys enter pitches one after another, and the
     number keys still choose the note values. A black key is spelled
     from the key signature and the note before it. **J** cycles the
     other spellings of the same sounding pitch, including double sharps
     and double flats. Those accidentals are your correction, not a
     printed sign. If no keyboard is found, or the browser refuses it,
     Lodovico says so and keeps working.
   * Outside note input, the older keys are unchanged. Up and down still
     move a note, accidental or custos by one staff step. **M** puts it
     back to the measured position. Alt+up and Alt+down make a note or
     rest longer or shorter. **D** adds or removes a dot. **F** marks an
     accidental as heeded (it applies) or unheeded (it is in the source,
     but it does not apply). 1 to 8 still choose what kind of region you
     draw, and 0 still fits the page. A still accepts a suggestion.
     Delete removes a false reading.
   * Every change you make from the keyboard is a correction of the
     reading. Undo is Ctrl+Z. Redo is Ctrl+Shift+Z, or Ctrl+Y.
     A dotted note you enter in one go (the dot already switched on,
     then the note) is one undo. Pressing the full stop on its own,
     after the note is already there, is its own undo.
   * **H** hides every box and label on the page, so you can see the
     scan. Press H again to put them back. The button **Hide boxes**
     does the same thing. H is not used for entering notes.
   * **O** shows or hides the semi-transparent score overlay, the same
     as the **Show score** / **Hide score** button and the right-click
     menu. The setting is remembered. O does nothing while you are
     typing in a text field.
   * **A** and **X** walk the symbols in reading order: staff by staff,
     and left to right along each staff. Click a symbol in the list to
     start there, or press A with nothing chosen and Lodovico starts at
     the first symbol. A accepts the symbol (a suggestion becomes
     kept) and moves to the next one. X rejects it and moves to the
     next one. A rejection is remembered, the same way the Reject
     button remembers one, so finding symbols again will not put that
     box back. It is not a silent deletion.
   * The page follows the symbol you are on, scrolling smoothly when
     that symbol is off the screen. Sideways, walking with the keys keeps
     the symbol in a middle band; a click in Fair copy centres on the
     symbol. Up and down, the view follows the staff, not the pitch of
     one note. A click on the same staff that is already fully in view
     does not pan up or down.
   * The selected box is drawn much heavier than the others, and its
     name is larger. Names move up if they would sit on top of each
     other. A note's name is the pitch Lodovico has already worked out
     from the clef, the key signature and the accidentals, not a second
     guess. English names (C, D, E, with sharps and flats) are the
     usual ones. The Regions pane can switch to the other names
     LilyPond uses (Nederlands, Deutsch, Español, and the rest).
   * The Regions pane can show all symbols, only the ones you have not
     accepted yet, only the ones the reader suggested (including ones
     you have since accepted), or a single kind of symbol.
   * Changing the clef at the start of a staff changes the matching
     clef at the start of the other staves of that voice. That happens
     when you change the type in the Regions pane or the Palette, when
     you pick the clef up and put it down, when you move it with Alt,
     when you resize its box, and when you change it from the keyboard.
     A move that does not store a line still copies the line the box
     now sits on. A clef you tick as **Deliberate clef change** is left
     alone, and changing that one does not alter the others. A clef
     part-way along a staff is already a change of its own and is not
     copied. After a page is read, an opening clef the reader found on
     a later staff of the same voice takes the voice's established
     opening clef. A clef you entered that differs, and is not marked
     deliberate, is shown as a problem rather than overwritten.
   * A custos at the end of a staff names the first pitch of the next
     staff of the same voice. On the last staff of a page, that is the
     first staff of the voice on the next page. Rests at the start of
     the next staff are skipped. The custos is counted under the clef
     at the start of that next staff, including a deliberate clef
     change, so it still names the real pitch. If you change the next
     note, the custos moves. If you move or re-pitch the custos, that
     note is re-pitched. Both changes are one undo. A custos may be
     missing when the next staff opens with rests. Otherwise a missing
     custos is shown as a problem only when the other staves of the
     voice have custodes. If a printed or reader custos disagrees with
     the next note, and you have not just edited either one, the
     mismatch is shown as a problem. Neither sign is changed for you.
   * A clef sits on a line. The G clef's curl sits on that line, so
     putting it on the second line gives G2. You should not need to
     hold Alt to land it there. C and F clefs sit on a line in the
     same way.
   * A sharp, flat or natural applies to that note and to the same pitch
     repeated straight afterwards. It stops when the pitch changes, and
     a rest stops it too. It does not stop at the end of a line: the next
     staff keeps it. A natural cancels it. The sharp or flat moves the
     pitch by one semitone from the key signature, so in three flats a
     sharp on A sounds A, not A sharp. If the note after a rest is marked
     “the source is wrong”, the accidental can continue through the rest.
     An accidental you add and mark the same way supplies one the print
     does not have.
   * When an accidental is selected, the Regions pane lets you say whether
     it is part of the key signature. The default is to follow Lodovico’s
     reading. **Key signature** puts it in the signature for that letter,
     even if the automatic reading would not. **Not key signature** keeps
     it off the signature: it then applies to the note that follows, even
     when it stands before the first note of the staff. The pane says when
     you set this. The choice is saved with the project and can be undone.
     Changing the symbol to something other than an accidental clears it.
   The Regions pane says what Lodovico reads now, and whether you
   changed it. Your correction is kept if symbols are found again.
   A text, lyrics, furniture, initial or voice region has a **Text**
   field in the upper part of the Regions pane. Each edit is one undo
   step. The facsimile itself is not edited in place.
   The fuller account is in [CORRECTIONS.md](CORRECTIONS.md).
7. When you want the portable copy, use **Save as .lodovico…** in the
   Project pane. To open that file later, **Open .lodovico…**, or drop
   it on the Project pane. Opening makes a new project folder. It never
   overwrites an existing one. If the file is larger than 4 GB, use
   `lodovico unpack` instead (see below).

## If a page is the wrong way up

Lodovico will say so, in a yellow bar above the page. It will not turn
the page by itself. Use **Turn this page by 180°**, or, from the
command line:

```text
lodovico pages turn "Arcadelt" p-0002 --by 180
```

The original file is not changed. The regions turn with the page.
After a turn, find the staves again.

## What a dashed box means

A dashed box is a suggestion, not a decision. Accept it, change it, or
reject it. A rejected suggestion stays rejected until you say otherwise.
The Regions pane can forget the rejections for that page. On the
command line that is `lodovico suggestions forget-rejected`.

## Keys

These are the keys you will use most. The Shortcuts pane lists every
one, and you can change them there. Pane keys can be changed there too.
If a chosen key is already used, Lodovico names that command and asks
whether to move it or cancel. A key the browser often takes shows a
warning and can still be used after you confirm.

| Key | What it does |
|---|---|
| A | Accept the symbol and go to the next one |
| X | Reject the symbol (this is remembered) and go to the next one |
| S | Go to the next symbol without accepting or rejecting |
| H | Hide or show every box and label |
| O | Hide or show the score overlay |
| L | Hide or show the staff lines |
| N | Note input on or off |
| Escape | Leave note input, or clear the selection |
| . | In note input: dot on or off. The note stays selected |
| D | Outside note input: add or remove the dot on the selected note |
| E | Add a symbol (then click it on the page) |
| J | Cycle the spelling of the selected note |
| V | Select and move |
| R | Draw a region |
| Tab | Next region |
| Ctrl+Z | Undo |
| Ctrl+Shift+Z or Ctrl+Y | Redo |
| + and − | Zoom the page |
| 0 | Fit the whole page |
| F2 | Open or close the Shortcuts pane |
| F4 | Open or close the Project pane |
| F8 | Open or close the Regions pane |
| F9 | Open or close the Palette pane |

## The piece

In the Project pane, **This piece** holds the title, the composer, how
many parts the work has, the name of this voice, the print, the year,
the place, the library, the shelf mark, and a note for yourself.
**Save piece details** keeps them with the project. They are written
into the header of the project's MEI file. A MuseScore file takes the
title, the composer and the part name.

## The reading and the edition

What the source shows is kept. A correction does not wipe it. The
correction is stored beside the source reading. Details are in
[CORRECTIONS.md](CORRECTIONS.md).

You can write the current reading of one staff out as a MuseScore 3
file, to look at it or to hear it:

* In the screens: **Project › Export › Export MuseScore 3 (.mscz)…**
* Or:

```text
lodovico export-mscz "Arcadelt" cantus.mscz --page p-0001
```

Open that file in MuseScore 3.6.2, not MuseScore 4. It is one staff:
clef, time signature, key signature, notes and rests, including the
corrections you have made. It is a way to look at the reading. It is
not a finished edition.

## Export to LilyPond

You can write the current reading as a LilyPond file (`.ly`) in the
same house style as a mensural edition: original note values, relative
pitches, and the printed signs.

* In the screens: **Project › Export › Export LilyPond (.ly)…**
* The same scope choices as MuseScore: This page, Working set, One
  piece, or Every page.
* **Template:** chooses which saved house style ordinary export uses.
* **LilyPond export template…** opens a window where you can edit that
  house style, keep several named presets, and preview the current staff.
* Or:

```text
lodovico export-ly "Arcadelt" canto.ly --page p-0001
lodovico export-ly "Arcadelt" canto.ly --template "My house style"
lodovico export-staves "Arcadelt" --out "Arcadelt-staves.zip"
lodovico ly-templates list
```

The notes sit in a variable above the `\score` block, for example
`music = \relative c'' { ... }`. The staff inside the score only calls
`\music`, so the music is easy to find. The first sounding note’s
letter and octave set the relative anchor. The music is laid out in
short lines, the way a person would write it. A rest that already sits
where LilyPond would put it needs no staff-position command. A run of
rests that share a different height gets one `\override` and a later
`\revert`. A repeated pitch on the same line is written as just its
duration. A note on the middle
staff line gets `\once \stemDown` only when its printed stem points
down, because the default template draws middle-line stems upward.
No other note gets a stem command: LilyPond chooses those directions
automatically. A hidden tempo is
written for MIDI, and there is no `\midi` block. Original staff and
page endings go in a separate `breaks` variable, not inside the music.
`--no-breaks` leaves that variable out.

The built-in preset is **Mensural diplomatic (default)**. It is
read-only. You can copy it, change the copy, and keep as many as 50
named presets. Saved presets belong to you, not to one project, and
live in `lilypond-templates.json` in the Lodovico settings folder.
**Use for export**, or the Template list in the Project pane, chooses
the preset ordinary export writes. Export from the template window
uses the working copy even if you have not saved it yet.

In the template you can place `{{music}}`, `{{clef}}`, `{{title}}` and
the other holes. Lodovico fills them once. The generated music is
always written just above `\score`. Preview does not run LilyPond and
does not write a file.

The file is a way to take the reading into LilyPond. Check it against
the source.

## The command line, briefly

You do not have to use it. The same jobs, if you prefer a terminal:

```text
lodovico new "Arcadelt" --title "Arcadelt, test pages"
lodovico import "Arcadelt" scans/f001v.tif
lodovico detect "Arcadelt" --pages 1-4
lodovico symbols "Arcadelt" --pages 1-4
lodovico suggestions list "Arcadelt"
lodovico pack "Arcadelt"
lodovico unpack "Arcadelt.lodovico" "Arcadelt copy"
```

`lodovico --help`, or `lodovico detect --help`, lists the options. The
README has the rest, including how to choose PDF pages such as
`3-7, 12`, and how to record a source's licence.

## When something looks wrong

The message on screen is the short version. The technical note goes to
a log:

* Windows: `%LOCALAPPDATA%\Lodovico\logs\lodovico.log`
* Mac: `~/Library/Logs/Lodovico/lodovico.log`
* Linux: `~/.local/state/lodovico/logs/lodovico.log`

A save is all or nothing. If the program stops in the middle, you still
have the previous save or the new one, not a mixture of the two.
Removing a page from the project does not delete your original file.

```text
lodovico validate "Arcadelt"
```

checks the project. Add `--repair` only when you want it to fix what it
safely can. Anything it sets aside goes in the project's `recovered`
folder. It is not deleted.

## Convert an older MuseScore file to LilyPond

Direct LilyPond export from the Project pane is preferred. This older
tool remains for a MuseScore file you already have.

First export the page from Lodovico as a MuseScore file (a `.mscz` file).
Then, in a terminal, in the Lodovico folder:

```text
python tools/mscz2ly.py score.mscz -o score.ly
python tools/mscz2ly.py score.mscz --staves 1-2 -o staves1-2.ly
```

The first command converts the whole file. The second keeps only staff
lines 1 and 2. A staff line is counted each time a clef starts a new
line in the file.

What it writes:

* absolute pitches, spelled as MuseScore stored them (for example `fis'`);
* the note values as printed (longa, breve, semibreve = 1, minim = 2, and so on);
* no barlines, and a line break (`\bar "" \break`) where a new staff line starts.

What it loses: custodes, the height of rests on the staff, and your
`\sa` / `\rpt` tags. It writes the time signature as MuseScore stored
it, which may not be the mensuration sign printed on the page. Always
check the result against the source. If the input is not a readable
MuseScore file, it says so in one sentence and stops.

## The included whole-staff reader

New projects read each staff from left to right as a line, using the whole-staff
reader `staff-ctc-2-real05-chunk17`. This reader is also the default in the
shipped `base-mensural` profile. Earlier whole-staff readers have been removed.
To use the second reader, choose **Symbol boxes** in the **Reader** menu of the
Regions pane; choose **Whole staff** there to switch back.

| Test set | New reader: shape and position | New reader: shape only | Previous candidate: shape and position | Previous candidate: shape only |
| --- | ---: | ---: | ---: | ---: |
| Four real printed staff strips used for checking | 88.7% | 89.6% | 81.1% | 86.8% |
| Three real strips from prints not used for training | 73.3% | 76.7% | 41.7% | 50.0% |
| Forty synthetic strips in the default style | 75.5% | 77.3% | 97.6% | 97.8% |

The new reader scores higher on both sets of real prints than the previous
candidate, but its score on the default-style synthetic test fell. It first
learned from synthetic strips engraved with LilyPond, then continued with those
strips mixed with 12 real printed strips, which are held privately.
Check its suggestions against the page, especially because the real-print test
sets are small.

Existing projects and personal profiles are carried over automatically.
See [STAFF_CTC.md](STAFF_CTC.md#upgrading-from-an-earlier-reader) for what happens
to saved readers.

## Export verified staves

After you have checked the symbols on a staff, you can export those staves
from the project that is open, as training pictures for the whole-staff
reader. The zip holds the straightened staff pictures and their labels, in
the same form the reader already trains on. Nothing from a recognition
profile, and nothing from earlier learning, is included.

**File › Export verified staves…** writes `<project-title>-staves.zip`.
The same job on the command line is:

```text
lodovico export-staves "Arcadelt" --out "Arcadelt-staves.zip"
```

A page is included only when its source licence is **PDM-1.0** or
**CC0-1.0** (public domain). Any other value, including unknown, custom,
or a Creative Commons BY licence, is left out. The summary names those
pages and suggests setting the source's licence if the page really is
public domain.

A staff is included when it has at least one confirmed symbol, no leftover
reader suggestions, and every labelled sign has a known class and a staff
position. Other staves are skipped and counted by reason. Copies of the
same staff are dropped.

The zip is for adding to the reader's training pool. It is not an edition,
and it is not uploaded anywhere from Lodovico.

## Training the whole-staff reader

You can create your own practice strips for the whole-staff reader. The
default style writes single melodic lines and engraves them with LilyPond 2.26
to resemble printed part books. A separate tool makes some of the pictures look
like aged paper, and checking tools report errors before training.

For a real printed staff, write a LilyPond transcription of that one staff and
convert it with `tools/symbols/convert_transcription.py`. The converter records
the printed signs and leaves out editorial suggestions. Automatic guessing of
labels across several printed staves is disabled because it produced incorrect
labels.

You can also transcribe the staff in Lodovico itself, save the project as
`NNNN_<basename>.lodovico` (for example `0042_susato1544-scan07-s03.lodovico`),
and convert those files with `tools/symbols/convert_lodovico.py`. That tool
uses only symbols you entered or accepted, writes the same kind of label, and
lists skipped suggestions and warnings.

When the staves have been checked in Lodovico, **File › Export verified
staves…** writes the strips and labels directly. That route does not need a
LilyPond transcription. The LilyPond route above stays available.

The complete procedure is in [REBUILD_TRAINING.md](REBUILD_TRAINING.md).
Training does not replace the installed reader unless you pass `--install`.

## Other pages

| Page | What it is for |
|---|---|
| The README | Install, every command, the screens in full, safety |
| [INSTALL.md](INSTALL.md) | Windows and Mac install problems |
| [CORRECTIONS.md](CORRECTIONS.md) | Correcting a symbol, and what is stored |
| [PROJECT_FILE.md](PROJECT_FILE.md) | What is inside a `.lodovico` file |
| [EDITIONS.md](EDITIONS.md) | Bringing in a MuseScore or LilyPond edition |
| [RHYTHM_LATE16.md](RHYTHM_LATE16.md) | How note values are read with the `late16` profile |
| [SYMBOL_MODEL.md](SYMBOL_MODEL.md) | How the symbol model is doing, in figures |
| [STAFF_CTC.md](STAFF_CTC.md) | The whole-staff reader, and adapting a project |
| [REBUILD_TRAINING.md](REBUILD_TRAINING.md) | Make default-style training strips, train the reader, and score it |
| [DEFAULT_STYLE_MELODY.md](DEFAULT_STYLE_MELODY.md) | Melodic and metrical rules of the default style |
| [PRINTING_CONVENTIONS.md](PRINTING_CONVENTIONS.md) | Printed conventions imitated by the default style |
| [LIGATURE_RULES.md](LIGATURE_RULES.md) | How white mensural ligatures are drawn and read |

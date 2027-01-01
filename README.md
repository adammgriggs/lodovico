# Lodovico

> **Work in progress.** Lodovico is not ready for everyday use. A usable first
> release is estimated around **February 2027**.

Lodovico reads early printed white mensural music from page images and helps a
musician check and correct that reading, then export it for MuseScore.

The present scope is printed partbooks and choirbooks in white mensural
notation. Handwritten manuscripts are out of scope for now.

The whole-staff reader was trained and checked on real printed staves from
1539 to 1616: Arcadelt 1539, Gombert 1541, Susato 1544, Buus 1547, Bendusi
1553, Lasso 1570, Lechner 1576, Phalèse's *Chorearum molliorum collectanea*
1583, Phalèse's *Musica divina* 1583, Regnart 1590, Hassler 1599, Haussmann
1602, Raverii 1608 and Praetorius 1616. Three further test strips come from
Morales 1546, Marenzio 1584 and Mussi 1620. The symbol-box reader was trained
on synthetic staves and tested on the Gabrieli 1597 page and Petrucci 1504
pages. Staff finding is measured on Gabrieli 1597 and Petrucci 1504 pages.
The books, with printers and libraries, are listed in [docs/SOURCES.md](docs/SOURCES.md).

**Rights:** private and unpublished. All rights reserved by the project author.
No licence has been chosen yet, so none is granted. See [NOTICE-RIGHTS.md](NOTICE-RIGHTS.md).

A plain-language map of the code is in [CODEBASE_MAP.md](CODEBASE_MAP.md). A
guided reading order for a musician is in [docs/CODE_TOUR.md](docs/CODE_TOUR.md).

---

## What it does so far

* **Projects**: a folder holding your original files untouched, working
  images, a `manifest.json`, and an MEI file (`project.mei`) with one
  *surface* per page and one *zone* per region.
* **Import**: PNG, JPEG and TIFF images (including multi-page TIFF), and PDF
  files with page selection such as `3-7, 12`. Files are recognised by their
  contents, not their name endings. Every original is copied byte for byte and
  given a SHA-256 checksum, so you can later prove it hasn't changed.
* **Regions**: rectangles on a page, each with a label (for example *Cantus*),
  a kind (`music`, `voice`, `piece`, `text`, `lyrics`, `initial`, `ornament`,
  `furniture`, `custos`, `staff`, `symbol`, `ignore`) and a rotation (0, 90,
  180, 270 degrees, or a small tilt). They are stored as MEI zones with MEI's
  own `rotate` attribute. A `symbol` region also has a **symbol class** from a
  mensural vocabulary that follows the MEI mensural module (for example
  `note.semibrevis`, `rest.longa.perfecta`, `ligature.obliqua`, `mensur.C.slash`,
  `clef.C`, `accid.flat`, `custos`); `lodovico vocabulary` lists them all with
  their MEI mapping.
* **Finding staves** (`lodovico detect`, or **Find staves** in the screens):
  straightens the page, finds every five-line staff (broken, faded and gently
  curved lines included) with its line height and spacing, groups staves into
  systems, and *suggests* regions: music, lyrics, text, initials, woodcuts,
  page furniture (running heads, folio numbers, signatures, catchwords),
  custos areas and voice labels in the margin. Suggestions
  have a confidence and are shown dashed; you accept, edit or reject them.
  What you drew or accepted is never changed by a later detection, and a
  suggestion you rejected is remembered (matched by overlap) and not suggested
  again until you choose to forget the rejections. Staves that start under a
  woodcut initial are carried through it when the lines on both sides agree.
  Sideways voice labels are suggested as one region each, reading downwards.
  Blank, noisy, tilted, turned, negative, tiny and huge pages are handled with a
  plain note, within a time limit. A page that looks **upside down** is flagged;
  Lodovico never turns a page by itself, but turns it (90, 180 or 270 degrees,
  regions included, original file untouched) when you ask.
* **Editorial corrections**: errors in the source (an accidental set a step too
  high or low or on the wrong side of its note, a passage under a wrong clef,
  shifted by a constant interval) are recorded as corrections in the *sic/corr*
  manner, with who is responsible and why. The diplomatic reading, what the
  source actually shows, is always kept; nothing recognised is changed silently.
  (Detection of such errors comes later; the data model is ready.)
* **Licences**: every source records its licence and attribution (taken
  automatically from a IIIF manifest when it says), shown as a badge on each page.
* **Training data**: `lodovico dataset` exports the regions and symbols you drew
  or accepted as a dataset (COCO-style boxes) with a checksum and licence for every
  image and a frozen, held-out evaluation split. See [Training data](#training-data).
* **IIIF**: paste a manifest link (IIIF Presentation 2 or 3) or an image's
  `info.json` link, choose pages, and Lodovico downloads each page at full size
  (or as large as the pixel limit allows). Downloads are cached for re-use
  (`lodovico clear-cache` empties the cache). The manifest link, each page's canvas id
  and the image link are written into the MEI. Sources that need a sign-in
  (such as DIAMM) are explained plainly; sign-in support comes later.
* **Demo library**: a few public sources to try Lodovico on (`lodovico library list`,
  or *Demo library* under *Add pages*). Each records its licence and how many pages
  one import may take. For example, the Bayerische Staatsbibliothek's copy of
  Arcadelt's *Il primo libro di madrigali* (1539, Cantus) is Public Domain Mark
  and takes at most 10 pages at a time. The same cap and licence apply when you
  paste that manifest link yourself. Other demo prints include Petrucci 1504,
  Susato 1544, Scotto 1571, Lechner 1576, Raverii 1608 and Praetorius 1616.
* **Openings**: two pages (verso and recto) can be paired as an opening.
* **Screens in your web browser** (`lodovico serve`): open or create a
  project, import files or IIIF links, browse pages, zoom and pan smoothly
  around even very large scans, and draw, move, resize and turn regions,
  with undo. See [The Lodovico screens](#the-lodovico-screens).
* **Safety**: Lodovico never hangs or crashes on a bad file. See
  [How Lodovico protects your work](#how-lodovico-protects-your-work).

## Installing

You need **Python 3.11 or newer**. Python 3.11, 3.12, 3.13, 3.14 and 3.15
are supported. The automatic checks on GitHub test 3.11 and 3.12 on all three
systems; 3.13 to 3.15 have been checked by hand on Linux. (On the very newest Python the
symbol model runs on Lodovico's own built-in reader instead of ONNX Runtime,
which is a little slower and gives the same results; `lodovico install-check`
shows a NOTE about it.) You install Lodovico into its own
"virtual environment", a private folder of Python libraries, so it can't
interfere with anything else on your computer.

In the steps below, `lodovico` is the folder you received (or unpacked) that
contains `pyproject.toml`.

### Windows

1. Install Python from <https://www.python.org/downloads/windows/>. In the
   installer, tick **"Add python.exe to PATH"**.
2. Open **PowerShell** and go to the folder above `lodovico`, for example:
   ```powershell
   cd $HOME\Documents
   py -3 -m venv lodovico-env
   .\lodovico-env\Scripts\Activate.ps1
   pip install .\lodovico
   lodovico --version
   ```
   If PowerShell refuses to run `Activate.ps1`, run
   `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.
3. Next time, just run `.\lodovico-env\Scripts\Activate.ps1` before using `lodovico`.

### macOS

1. Install Python from <https://www.python.org/downloads/macos/> (or with
   Homebrew: `brew install python`).
2. In **Terminal**:
   ```bash
   cd ~/Documents
   python3 -m venv lodovico-env
   source lodovico-env/bin/activate
   pip install ./lodovico
   lodovico --version
   ```

### Linux

```bash
sudo apt install python3 python3-venv    # Debian/Ubuntu; use your distro's package manager otherwise
python3 -m venv ~/lodovico-env
source ~/lodovico-env/bin/activate
pip install ./lodovico
lodovico --version
```

### Optional extras

* Everything for running the tests: `pip install -e "./lodovico[dev]"`
  (browser tests also need `pip install -e "./lodovico[e2e]"` and Google Chrome)
* Exact tested library versions: `pip install -r lodovico/requirements-lock.txt` before installing Lodovico

All the libraries Lodovico uses have ready-made packages for Windows, macOS
and Linux, so you don't need a compiler.

After installing, run `lodovico install-check` to confirm the libraries and
bundled files are in place. [Checking a Windows or Mac install](docs/INSTALL.md)
explains the report and the usual snags.

For a plain walkthrough of a working session, see
[Using Lodovico](docs/MANUAL.md).

## Using the command line

```bash
# 1. Create a project (a new folder)
lodovico new "Arcadelt" --title "Arcadelt, test pages"

# 2. Import pages: images and/or PDFs. --pages applies to PDFs and multi-page TIFFs.
lodovico import "Arcadelt" scans/f001v.tif scans/f002r.tif
lodovico import "Arcadelt" facsimile.pdf --pages "3-7, 12" --dpi 400

# 3. See the pages (each has an id such as p-0001)
lodovico pages "Arcadelt"

# 4. Draw regions: --box is x,y,width,height in pixels of the page image
lodovico regions add "Arcadelt" --page p-0001 --box 120,340,2200,900 --label Triplex --kind voice
lodovico regions add "Arcadelt" --page p-0002 --box 80,200,1500,700 --rotate 90 --label Tenor --kind voice
lodovico regions list "Arcadelt"
lodovico regions set "Arcadelt" r-0002 --rotate 270
lodovico regions remove "Arcadelt" r-0002

# 5. Pair facing pages as an opening
lodovico openings add "Arcadelt" --verso p-0001 --recto p-0002

# 6. Summary, and a thorough check (with --repair to fix what can be fixed)
lodovico info "Arcadelt"
lodovico validate "Arcadelt"
lodovico validate "Arcadelt" --repair

# 7. Import from a library's IIIF manifest (copy the manifest link from its viewer)
lodovico iiif-info "https://iiif.io/api/cookbook/recipe/0009-book-1/manifest.json"
lodovico import-iiif "Arcadelt" "https://.../manifest.json" --pages "1-4"
lodovico import-iiif "Arcadelt" "https://.../manifest.json" --max-width 4000   # smaller, faster download
lodovico library list
lodovico library import "Arcadelt" arcadelt-1539-cantus-bsb --pages 9-10   # at most 10 pages

# Other useful commands
lodovico check some-file.pdf                       # look at a file without importing it
lodovico pages remove "Arcadelt" p-0003      # the original file is kept
lodovico pack "Arcadelt"                     # one file to copy or back up: "Arcadelt.lodovico"
lodovico inspect "Arcadelt.lodovico"          # what a .lodovico file holds (nothing is unpacked)
lodovico unpack "Arcadelt.lodovico" "Arcadelt copy"   # open it as a NEW project folder (also: lodovico open)
lodovico export-mscz "Arcadelt" cantus.mscz --page p-0001   # MuseScore 3 file of the current reading
lodovico export-ly "Arcadelt" canto.ly --page p-0001        # LilyPond file of the current reading
lodovico export-ly "Arcadelt" canto.ly --template "My house style"
lodovico export-staves "Arcadelt" --out "Arcadelt-staves.zip"   # verified public-domain staves
lodovico ly-templates list                                 # saved LilyPond export presets
lodovico install-check                                # confirm this copy installed properly
lodovico serve                                     # local service (needs the [service] extra)

# Staves, suggestions, licences, training data
lodovico detect "Arcadelt" --pages 1-4 --overlay pictures/   # find staves; save pictures of what was found
lodovico symbols "Arcadelt" --pages 1-4                     # suggest symbols along the staves (rough model)
lodovico suggestions list "Arcadelt" --page p-0001
lodovico suggestions accept "Arcadelt" --page p-0001 --min-confidence 0.9
lodovico suggestions reject "Arcadelt" --kind custos      # remembered: not suggested again
lodovico suggestions rejected "Arcadelt"                   # what was rejected
lodovico suggestions forget-rejected "Arcadelt" --page p-0001
lodovico pages turn "Arcadelt" p-0002 --by 180              # only when you ask
lodovico regions add "Arcadelt" --page p-0001 --box 410,220,18,22 --kind symbol --cls note.semibrevis
lodovico rights set "Frottole" --licence PDM-1.0 --attribution "München, Bayerische Staatsbibliothek"
lodovico rights "Frottole"                         # licence of every source
lodovico vocabulary                                # region kinds, symbol classes, licences
lodovico dataset training-data "Frottole" "Arcadelt"
```

Add `--json` to most commands to get machine-readable output. Add `--help`
to any command for its options.

### Exit codes

| Code | Meaning |
|-----:|---------|
| 0 | Success |
| 1 | Something unexpected went wrong (details in the log) |
| 2 | The command was used the wrong way (for example a bad page range or box) |
| 3 | A file or value was refused (wrong type, damaged, too large, password-protected) |
| 4 | The project is missing or damaged beyond automatic repair |
| 5 | The project is busy (another Lodovico command is changing it) |
| 6 | Partly done: some files or pages worked, some didn't |
| 7 | Disk full, no permission, or read-only folder |
| 8 | A time or memory limit stopped the work |
| 130 | Interrupted (Ctrl+C) |

### Where the log is

Error messages are kept short. The technical details go to a log file:

* Windows: `%LOCALAPPDATA%\Lodovico\logs\lodovico.log`
* macOS: `~/Library/Logs/Lodovico/lodovico.log`
* Linux: `~/.local/state/lodovico/logs/lodovico.log`

(Set `LODOVICO_LOG_DIR` to put it somewhere else.)

## The project folder

```
Arcadelt/
  manifest.json   what's in the project; written last in every save
  project.mei     MEI 5.1: <facsimile> with <surface> per page and <zone> per region
  sources/        your original files, byte for byte
  derived/        working images (PDF pages, TIFF frames, converted images)
  analysis/       found staves of each page (a cache; made again when needed)
  backups/        the previous 20 versions of manifest.json and project.mei
  autosave/       unsaved work from an editing session (used by the future screens)
  recovered/      anything a repair set aside; never deleted automatically
```

Region coordinates are in pixels of the page's **working image**, the page
as it's meant to be seen (upright, after any camera rotation tag). Plain PNG and
JPEG files are used directly as their own working image. TIFF frames, PDF pages,
and images that are 16-bit, CMYK, transparent or camera-rotated get an 8-bit PNG
working image in `derived/`. The MEI links each surface to both the working image and
the original (`sources/...#page=N`).

### One file for a whole project: `.lodovico`

A project is a folder, which is awkward to copy, email or back up. **Save it as
one `.lodovico` file** and you can keep it, send it to a colleague, or open it
on another computer:

```
lodovico pack "Arcadelt"                    # makes "Arcadelt.lodovico" here
lodovico pack "Arcadelt" /backups/arcadelt.lodovico
lodovico inspect arcadelt.lodovico                     # title, pages, whether it has unsaved work
lodovico unpack arcadelt.lodovico "Arcadelt copy"          # a new project folder; without a name, one is chosen
```

What is inside: your original files byte for byte, the working images, the
MEI, all corrections, rejected detections, licences and provenance, and any
unsaved work (autosave). Not inside, because they can be rebuilt: the
zoom tiles, the found-staves cache and the older backups.

How it is kept safe:

* **It is recognised by what is inside, not by its name.** A `.lodovico` file is
  a zip whose first entry says "this is a Lodovico project, file format 1". A
  file renamed to `.jpg` still opens; a zip of something else is refused.
  Older `.zip` packs made before this format still open.
* **A file from a newer Lodovico is refused** with a clear message, and nothing
  is changed. Update Lodovico to open it.
* **Opening never overwrites anything.** The project is unpacked beside its
  final place and moved there only when everything checks out; if the folder
  name is taken, Lodovico refuses and suggests a free name ("Arcadelt copy 2").
* **Checksums are checked.** Every original and working image is compared with
  the checksum recorded in the project. If something does not match (the file
  was damaged, or changed after saving) nothing is opened and the files are
  listed; you can choose to open anyway (`--accept-damaged` on the command line,
  **Open anyway** in the screens).
* **Damaged, cut-off, hostile or wrong files** (a download that stopped half
  way, a zip with paths that try to escape the folder, links, passwords, or a
  "zip bomb" that unpacks to far more than it should) are refused with a plain
  explanation. Lodovico counts the bytes as it unpacks, not just what the file
  claims, and the half-made folder is removed.

The copy keeps the project's identity (its project id), so unsaved work saved
in the file still belongs to it.

## How Lodovico protects your work

* **Files are checked before they're opened**: type by content, size limits,
  and pixel limits read from the file header, so a "decompression bomb" (a small
  file built to swell to gigabytes) is refused before any decoding.
* **Risky decoding runs in a separate helper process** with a time limit for
  each page and a memory cap. If a damaged file makes a library crash or hang,
  only the helper stops. Lodovico reports that page as damaged and a fresh helper
  carries on with the rest.
* **Damaged files are handled gracefully**: truncated, half-downloaded,
  password-protected and corrupt files get a plain message. For a PDF with a bad
  page, the good pages are still imported.
* **Saves are crash-safe**: every file is written to a temporary file, flushed
  to disk, then swapped in. A power cut or a killed program leaves either the
  old save or the new one, never a mixture. The MEI and manifest carry a
  matching version number, so a save interrupted between the two is detected
  and repaired.
* **Backups and recovery**: the last 20 versions are kept. If `manifest.json`
  is damaged, Lodovico recovers from the newest good backup, adds back any newer
  regions from the MEI, or rebuilds the project from the MEI and the files.
  Damaged files are set aside in `recovered/`, never deleted.
* **Two programs can't overwrite each other's work**: changes take a lock on the
  project. The lock is released automatically even if a program crashes.
* **Outside data is distrusted**: XML is read without DTDs, entities or
  network access. Project archives are checked for paths that escape the folder,
  links and zip bombs. File names are made safe for Windows, macOS and Linux.
* **The MEI is checked against the official MEI 5.1 schema** by `lodovico
  validate` and by the test suite.

### Limits (can be changed with environment variables)

| Limit | Default | Variable |
|-------|---------|----------|
| File size | 2 GB | `LODOVICO_MAX_FILE_BYTES` |
| Pixels per page | 250 million (e.g. 18,000 x 14,000) | `LODOVICO_MAX_PIXELS` |
| Longest side | 60,000 px | `LODOVICO_MAX_SIDE` |
| Pages in one file | 5,000 | `LODOVICO_MAX_PAGES` |
| Pages per import | 2,000 | `LODOVICO_MAX_IMPORT_PAGES` |
| Time per page | 120 s | `LODOVICO_PAGE_TIMEOUT` |
| Helper memory (Linux) | 6 GB | `LODOVICO_WORKER_MEMORY` |
| `.lodovico` file opened in the screens | 4 GB | `LODOVICO_MAX_ARCHIVE_UPLOAD_BYTES` |
| Unpacked size of a `.lodovico` file | 20 GB | `LODOVICO_MAX_ARCHIVE_BYTES` |

PDF pages too large for the pixel limit at the chosen dpi are rendered at
a lower resolution automatically, with a note.

## The Lodovico screens

Lodovico's screens run in your usual web browser, but everything stays on
your computer: a small Lodovico service runs in a window, and only this
computer can talk to it.

### Starting on Windows

1. Open **PowerShell**, then turn on Lodovico's environment (see
   [Installing](#installing)):
   ```powershell
   cd $HOME\Documents
   .\lodovico-env\Scripts\Activate.ps1
   lodovico serve --open
   ```
2. Your browser opens Lodovico. (If it doesn't, copy the link that was printed,
   it looks like `http://127.0.0.1:8765/?token=…`, into Chrome, Edge or Firefox.)
3. Keep the PowerShell window open while you work. To stop Lodovico, click in
   that window and press **Ctrl+C**.

If port 8765 is in use, add `--port 8766`. On macOS and Linux it is the same:
activate the environment and run `lodovico serve --open`.

## Keeping Lodovico up to date while it is in development

Lodovico is still changing quickly. After one last manual install from
GitHub, the screens can offer a newer copy.

These are the folders the install steps create. If you put the environment
somewhere else, use your own folder.

On Windows, in PowerShell:

```powershell
& "$HOME\Documents\lodovico-env\Scripts\Activate.ps1"
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
lodovico serve --open
```

On a Mac, in Terminal:

```bash
source ~/Documents/lodovico-env/bin/activate
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
lodovico serve --open
```

On Linux, in Terminal:

```bash
source ~/lodovico-env/bin/activate
pip install --upgrade https://github.com/adammgriggs/lodovico/archive/refs/heads/main.zip
lodovico serve --open
```

If a newer version is on GitHub, a banner says **A new version of Lodovico
is available**, with **Update now** and **Later**. **Update now** downloads
the zip, installs it into the running environment, and restarts. The same
install is `lodovico update`. `lodovico update --check` only looks.

If an update fails, the banner shows a plain error and the project is left
alone. Run the three PowerShell lines above again. If GitHub cannot be
reached, Lodovico stays quiet and shows no banner.

The link contains a one-time access key for this run. The browser keeps it
as a secure cookie and removes it from the address bar, so bookmarks don't
carry it. If you restart Lodovico, use the new link.

### Using them

* **Panes**: Pages, Facsimile, Fair copy, Regions, Jobs, Project, Palette and
  Shortcuts. **View › Panes** lists them: a tick means the pane is open, and a
  click opens it where it was last or closes it. Facsimile and Fair copy stay
  open and have no close button. **Reset layout** is unchanged. F2 opens or
  closes Shortcuts, F4 Project, F8 Regions, F9 Palette. Pages and Jobs have no
  key. Drag a pane's tab to move it, drop it onto another pane to stack them as
  tabs, or onto an edge to split; drag the dividers to resize. Your layout is
  remembered separately for each screen setup (phone, tablet, laptop,
  desktop, several screens); **Project › Workspaces** lets you save named
  layouts or go back to the standard one.
* **Project pane**: type a folder to **Open** or **Create** a project (recent
  projects are listed), then add pages with **Choose files…**, file paths, or
  a IIIF link, with an optional page selection such as `1-5,8`.
* **Project file** (in the Project pane): **Save as .lodovico…** finishes your
  latest edits, then downloads the whole project (originals, corrections and
  any unsaved work) as one file; a progress bar shows while it is prepared and
  you can cancel. **Open .lodovico…** (or drop a file onto the Project pane)
  sends the file to Lodovico, shows what it holds (title, pages), and asks for
  the folder of the new project (a free name is suggested; an existing project
  is never overwritten). Progress is shown and the upload can be cancelled.
  A damaged, cut-off or wrong file gives a plain explanation, and if the
  originals do not match their checksums you are told which, and can choose
  **Open anyway**. By default new projects go in `~/Lodovico`
  (`LODOVICO_PROJECTS_DIR` changes it). Files larger than 4 GB: use
  `lodovico unpack` on the command line.
* **Facsimile**: scroll to zoom, drag to pan. Pages are cut into zoom tiles
  the first time you view them (shown in the Jobs pane), so even a
  200-megapixel scan opens instantly afterwards. Choose **Draw** (R) and drag
  to mark a region. With **Select** (V), drag a region to move it, drag its
  square handles to resize, and drag the round dot on its arrow to turn its
  reading direction (it snaps to quarter turns; hold Alt for any angle).
  The Regions pane edits label, kind, direction and exact position. A text,
  lyrics, furniture, initial or voice region also has a **Text** field. While
  a symbol box is moved, the score overlay stays on that symbol and follows
  it. Moving uses the same ink fit as putting a sign down, then the staff
  snap; Alt keeps the move free. Resizing never snaps.
* **Find staves**: the toolbar button (Shift+D) or the Regions pane finds the
  staves of the page (or **All pages**). Found staff lines are drawn in red
  (**Lines** or L shows or hides them; **O** shows or hides the score overlay),
  and suggested regions appear dashed with their confidence. Select one and press **A** to accept or **X** to reject (the
  next suggestion is then selected; **S** jumps to the next one), or accept
  everything above a confidence in one step. Accepting and rejecting can be undone.
  Rejected suggestions stay rejected when you find staves again; the Regions pane
  shows how many there are on the page, with a button to forget them.
  Notes from detection (for example "This page may be upside down") appear in a
  yellow bar above the page; for an upside-down page it has a **Turn this page
  by 180°** button.
* **Symbols**: choose kind *symbol* and a class before drawing, or change a
  region's class in the Regions pane.
* **Correcting the reading** (see `docs/CORRECTIONS.md`). The Palette tab,
  beside Pages and Project, has notes and rests by value, accidentals, dot,
  custos, clefs and ligatures.
  * **Add symbol** (E): brings the Palette to the front (reopening it if closed). Pick the type, then click the symbol on the page (a note,
    accidental or custos gets the staff position you clicked) or drag a box round it.
  * With a symbol selected, a palette button changes its type. ↑ / ↓ move a note,
    accidental or custos a step, **M** goes back to the measured position,
    Alt+↑ / Alt+↓ give the next longer or shorter value, **D** adds or removes a dot
    after a note, **F** marks an accidental heeded or unheeded, the Regions pane
    can say whether an accidental is part of the key signature, and Delete removes a
    false detection.
  * Rests are placed only at positions that fit them within the staff. Select a rest
    to choose its **Rest position** in the Regions pane. Perfect and imperfect longa
    rests are drawn alike but keep separate palette buttons.
  * The Regions pane shows what Lodovico reads for the symbol now (for example
    "Reads d3 · staff 9, position 0") and where it came from.
  * Every correction is saved in project.mei with its provenance, and can be undone.
    Finding symbols again never overwrites a correction, and a deleted detection is
    not suggested again. All the keys can be changed in the Shortcuts pane.
* **Licences**: Project › Sources and licences shows and records each source's
  licence; every page in the Pages pane carries a badge (NC = not for commercial use).
* **Undo / redo**: Ctrl+Z and Ctrl+Shift+Z (or Ctrl+Y), or the toolbar buttons.
  Every change is saved straight away.
* **Shortcuts pane**: click **Change** next to any action and press the new
  keys; a key taken from another action is moved, with a note. Pane keys can
  be changed here too. If the key is already used, Lodovico names that command
  and asks whether to move it here or cancel. A key the browser often takes
  (F1, F3, F5, F6, F7, F10, F11, F12) shows a warning and can still be used
  after you confirm. **Restore default** puts a pane key back.
* Long tasks (imports, preparing zoom tiles, checks) run in the background
  with progress in the Jobs pane and can be cancelled; the screen never waits
  for them. Problems are shown as short messages; details go to the log.

### For other programs

The same service has a token-protected API (header `X-Lodovico-Token`) with
the `/api/…` routes the screens use.
It only answers requests addressed to `127.0.0.1`/`localhost`, limits
request sizes, and checks the origin of live-update (WebSocket) connections.

## Training data

`lodovico dataset OUT PROJECT…` makes a folder with:

* `images/` – every page image used, named by its SHA-256;
* `annotations-train.json`, `annotations-eval.json` – COCO-style boxes, one
  category per region kind and per symbol class (`classes.json` gives each
  category's MEI mapping);
* `dataset.json` – for each image its checksum, size, project and page, IIIF
  manifest and canvas, **licence, attribution and whether commercial use is
  allowed**, and its split;
* `SPLIT.json` – the frozen split. Whole groups (one IIIF manifest, or one source
  file) go either to training or to evaluation, chosen by a stable hash. Exporting
  again into the same folder keeps every known group where it was, so evaluation
  pages never leak into training;
* `LICENCES.md` and `CHECKSUMS.sha256` (`sha256sum -c CHECKSUMS.sha256`).

Only regions you drew or accepted are exported (`--include-suggested` adds the
others). Your corrections carry their provenance in each annotation (`origin`,
`edited`, `was` = the class the model gave, `pos`, `heeded`; `approx_box` for a box
placed by a click). They are also listed in `corrections.json`. Suggestions you
rejected and detections you deleted are exported as "not this" boxes
(`lodovico_negatives`). The screens export the same way (Project › Training data). Images whose licence does not allow commercial use are left out unless
you add `--allow-non-commercial` (they are then marked), and images with no recorded
licence are left out unless you add `--include-unknown`.

**Data-source policy.** IMSLP is linked to, never downloaded from by Lodovico.
No IMSLP page is used for training
or testing. The Josquin Research Project and
SEILS (non-commercial) are not used for now; the Marenzio Online Digital Edition is
deferred.

### Symbol recognition (first, rough model)

`lodovico symbols PROJECT [--pages 1-3] [--threshold 0.3]`, or **Find symbols** in the
screens, suggests notation symbols along the staves found (find the staves first). The
suggestions are dashed regions of kind "symbol" with a class and a confidence: accept (A)
or reject (X) each one. Rejected ones are not suggested again, and finding staves again
does not remove symbol suggestions.

The symbol-box model (`symbols-1`, 1.2 MB, ONNX, CPU) was trained on synthetic
staves only. On the
frozen eval pages (74 symbols) it finds 76% of the symbols and gives 91% of those the
right class. Notes do well; dots, accidentals, bar lines, custodes and mensuration signs
are weak. Details, per-class figures and how it was trained: `docs/SYMBOL_MODEL.md`. The
plan: `docs/SYMBOL_RECOGNITION_PLAN.md`. The hand-tagged evaluation set (101 symbols on
four pages, split frozen by page) is in `tests/fixtures/symbols/`.

The default reader for new projects reads each staff as one line
(`staff-ctc`, version `staff-ctc-2-real05-chunk17`). This is the whole-staff
reader in the shipped `base-mensural` profile. Earlier whole-staff readers have
been removed; the symbol-box reader (`symbols-1`) remains available as the
second choice in the Reader menu. The whole-staff reader names the shape and the
staff position only; pitch and duration still come from the existing rules.

The new reader is more accurate on real prints than the previous candidate,
but less accurate on the default-style synthetic test: 75.5% for shape and
position together, down from 97.6% (77.3% for shape alone, down from 97.8%).
On four real printed staff strips kept aside for checking, it scores 88.7% for
shape and position together and 89.6% for shape alone (previous candidate:
81.1% and 86.8%). On three strips from other real prints, it scores 73.3% and
76.7% (previous candidate: 41.7% and 50.0%). The real-print sets are small, so
check the suggestions against the page.

A project can keep a private
adapted copy, which is off by default and never changes the installed model.
See `docs/STAFF_CTC.md`. To generate training strips in the default style with
LilyPond 2.26, train the whole-staff reader, or turn LilyPond transcriptions of
individual real staves into labels, see
[docs/REBUILD_TRAINING.md](docs/REBUILD_TRAINING.md).

### Pitch, the voice in MEI, and editions

`lodovico.pitch` reads pitches from the clefs, the staff positions of the note heads, key
signatures, and the source accidentals (heeded or unheeded, per accidental).
`lodovico.voice` joins durations and pitches into one voice and writes it as mensural MEI,
checked against the MEI 5.1 schema. `lodovico.editions` imports MuseScore editions (`.mscx`,
`.mscz`) back into mensural values and aligns them note by note with our reading of the
source (`docs/EDITIONS.md`). The tools are `tools/pitch_page.py`, `tools/voice_page.py` and
`tools/align_edition.py`; there is no command or screen for them yet.

### Durations (`late16` profile)

`lodovico.rhythm.read_voice(tokens, mensuration, profile="late16", settings={...})` turns a
voice's symbols into exact durations in minims. Use `lodovico.rhythm.from_symbols` to turn the
recognised symbols of a staff into tokens.

The rhythm engine has one built profile. Its id is `late16`, and it is written from
late-16th-century practice (the rules in Apel). Lodovico uses that profile for every
print, including the mid-century prints above: they use the same signs and note values.
Where practice differs (B S S B, minor colour, a bare 3, cut C), the choice is a setting
for each source, and Lodovico flags each spot where the setting changes the values.

Signs and practices the profile does not cover get no value and a flag for review.
Nothing is guessed. That includes perfect prolation, cut O, a reversed C, perfect modus
or maximodus, half-coloration, maxima rests, and the other cases listed in
`docs/RHYTHM_LATE16.md`. The names `mid16`, `late15` and `early15` are placeholders:
they read nothing yet.

The rules with their Apel page references are in `docs/RHYTHM_LATE16.md`. Run
`python tools/rhythm_page.py` to read the 1597 Gabrieli eval page. There is no command or
screen for durations yet.

### Staff-detection accuracy

`python tools/eval_staff.py --overlays OUT/` measures staff detection against the
hand-marked pages in `tests/fixtures/staffgt/` and draws the found lines (red) over
the marked ones (green). A found staff counts when its five lines are on average
within half a staff space of the marked ones and it covers at least half the
marked staff's length. On the five marked pages (24 staves, 5 680 measured line
points: one page of Giovanni Gabrieli's *Sacrae Symphoniae* of 1597 and four pages
of Petrucci's *Frottole libro primo*, 1504, one of them an index page with no staves
and two whose staves curve with the paper), the results are: precision 1.00,
recall 1.00, mean line error 0.25 px (0.015 staff spaces), every point within a
quarter space, largest error 2.8 px, mean horizontal-extent overlap 0.995. Staves
are followed along the page, so lines that bend near the edge or the gutter are
traced to their real ends. Where a woodcut initial is printed over the start of a
staff, the staff is carried through it only when the lines before and after the
woodcut agree (Frottole 13v and 28v); otherwise it starts where its lines show
clearly (Frottole 2r, 20 px short).

The Gabrieli page (`tests/fixtures/onb/gabrieli_ss1597_c32.jpg`) is a colour
photograph from the Austrian National Library of Giovanni Gabrieli's *Sacrae
Symphoniae* (1597). Credit the Austrian National Library; commercial use is
unconfirmed (treated as non-commercial in datasets).
`onb/gabrieli_ss1597_c32.SOURCE.json` records the source, the checksums and how
the page was made.

The Frottole pages in `tests/fixtures/bsb/` come from the Bayerische
Staatsbibliothek's IIIF manifest
(`https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00082307/manifest`),
Public Domain Mark 1.0, attribution "München, Bayerische Staatsbibliothek";
`SOURCE.json` lists each canvas, the original image link, how the copy was made
and its checksum.

## For developers

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest                      # unit, robustness and fuzz tests
pytest -m stress            # stress tests (about a minute)
pytest -m e2e               # browser tests (headless Chrome via Playwright)
python tools/stress_report.py   # full-size stress run with a JSON report in stress-reports/
pytest -m live              # a few tests that need the internet (one small page from the ÖNB)
python tools/eval_staff.py      # staff detection against the hand-marked pages
python tools/symbols/eval_symbols.py src/lodovico/symbols/models/symbols-1.onnx   # symbol model on the eval pages
pip install -e ".[train]" && python tools/symbols/train.py RUN_DIR   # re-train the symbol model (docs/SYMBOL_MODEL.md)
python tools/symbols/make_default_strips.py --out ../lodovico-data/default-v1 --n 1800 --seed 5001   # default style; LilyPond 2.26
python tools/cross_copy.py PDF MANIFEST --pairs 1:1   # is one scan derived from another?
```

Some checks use private files that are not in the repository. Set these only when you have those files:

* `LODOVICO_PRIVATE_FIXTURES`: folder of private editions, scans and rhythm cases. Tests that need them skip when it is unset or the file is missing.
* `LILYPOND`: path to LilyPond 2.26, if it is not on the command path.
* `LODOVICO_SCREENSHOTS`: folder for optional browser-test screenshots. If unset, they go to a temporary folder.

Code layout (`src/lodovico/`): `sniff` (file types by content), `limits`,
`worker` (helper processes), `imaging` (decoding, runs in the helper),
`importer`, `model` (strict data model), `mei`, `project` (saving, backups,
recovery), `ops` (regions, pages, openings, validate/repair), `archive`,
`cli`, `service` (web API, auth, WebSocket), `jobs` (background tasks),
`tiles` (zoom pyramids), `net`, `iiif`, `library` (the demo library), `layout`
(staff and layout detection), `detect`, `symbols` (staff strips, the symbol model and
its helper-process runner), `dataset` and `vocab`.

The screens' source is in `web/` (TypeScript, Preact, dockview,
OpenSeadragon), built with esbuild into `src/lodovico/web/static/`. The built
files are committed, so installing Lodovico never needs Node.js. To change the
screens: `cd web && npm install && npm run build` (or `npm run watch`).

**Clean-room rule:** Lodovico is written from scratch. No code from Audiveris or
Aruspix (or their forks) may be copied, adapted or consulted.

## Third-party components

| Component | Use | Licence |
|-----------|-----|---------|
| Pillow | image decoding | MIT-CMU (HPND) |
| NumPy | pixel arithmetic | BSD-3-Clause |
| pypdfium2 / PDFium | PDF rendering | pypdfium2: Apache-2.0 or BSD-3-Clause; PDFium: BSD-3-Clause and Apache-2.0 |
| lxml | XML and RELAX NG schema checking | BSD-3-Clause |
| Pydantic | strict data model | MIT |
| FastAPI, Uvicorn, websockets | local service | MIT, BSD-3-Clause, BSD-3-Clause |
| httpx | IIIF downloads | BSD-3-Clause |
| OpenCV (`opencv-python-headless`) | staff and layout detection | Apache-2.0 (the wheel also bundles FFmpeg, LGPL-2.1, which Lodovico does not use) |
| SciPy | peak finding | BSD-3-Clause |
| ONNX Runtime | runs the symbol model | MIT |
| Bravura font (in `tools/symbols/assets/`, training data only) | glyphs for synthetic staves | SIL OFL 1.1 |
| Cormorant Garamond font (same, training data only) | lyrics on synthetic staves | SIL OFL 1.1 |
| PyTorch, ONNX, fontTools (training only, `[train]` extra) | training and export | BSD-3-Clause, Apache-2.0, MIT |
| OpenSeadragon (bundled in the screens) | deep-zoom viewer | BSD-3-Clause |
| dockview-core (bundled in the screens) | pane layout | MIT |
| Preact (bundled in the screens) | screen components | MIT |
| esbuild, TypeScript (build only) | building the screens | MIT, Apache-2.0 |
| Playwright (tests only) | browser tests | Apache-2.0 |
| MEI 5.1 schema (bundled in `src/lodovico/schema/`) | MEI validation | Educational Community License 2.0 (see `MEI-LICENSE.txt`) |

All of these are permissive licences that allow use in a private or
commercial program, with attribution.

The printed books and scans Lodovico uses, in the repository and for training, are acknowledged in [docs/SOURCES.md](docs/SOURCES.md).

## Acknowledgements

Warm thanks to [IMSLP, the Petrucci Music Library](https://imslp.org).
Its freely shared scans are indispensable to this work: so many of the
prints Lodovico is built to read are within reach only because of IMSLP's
volunteers and contributors.

None of IMSLP's material is part of Lodovico. No IMSLP scan or file is included in this repository, none was used to train Lodovico's readers, and Lodovico never downloads from IMSLP; it only links to it.

Warm thanks also to [LilyPond](https://lilypond.org) and
[MuseScore Studio](https://musescore.org), indispensable tools for engraving
and editing music. Lodovico can export a MuseScore 3 file (`.mscz`) of a voice reading, and can import
both MuseScore and LilyPond editions, and can export LilyPond (`.ly`) from the
Project pane, with saved export templates. (Lodovico does not include or use any of their code.)

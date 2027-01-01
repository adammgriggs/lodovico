# Sources of the images and fonts Lodovico uses

Lodovico learns to read printed white mensural partbooks and choirbooks from
real printed pages, and it ships a few of those pages so that its tests and
its demo library can use them. The staff reader's real training and checking
strips come from prints of 1539 to 1616. Held-out test strips come from
Morales 1546, Marenzio 1584 and Mussi 1620. Handwritten manuscripts are out
of scope for now.

This page lists every printed book those pages come from, whether the pages are
kept in the repository or were used only for training and testing, and says how
each book is used. It also credits the fonts that draw synthetic training
material.

The licence of every book below was checked on the holding library's own
record (the IIIF manifest, or for e-rara the library's rights record).

## Public-domain sources

Each book is marked Public Domain Mark 1.0 by the library that holds it.
The books are listed by year.

How each book is used:

* **Test fixture**: pages kept in the repository under `tests/fixtures/`, used by the automatic tests.
* **Demo library**: offered in the app's demo library, which downloads pages from the library when you import them.
* **Real training strips**: single staves cut from the scans and used to train the staff reader (12 for training, 4 for checking progress during training).
* **Held-out test strips**: staves kept apart to test the reader on prints it has never trained on.
* **200-staff set**: staves prepared for the project author to transcribe, for later training.
* **Paper textures**: small patches of blank paper cut from the scans and laid under synthetic training strips, so they look like real aged paper.
* **Text-reader test lines**: lines of printed text (underlay, headings, part names) kept apart to test the text reader.

### Petrucci (printer), *Frottole libro primo* (Venice: Ottaviano Petrucci, 1504)

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark Rar. 878-1/9
* Digital copy: [digitale-sammlungen.de/view/bsb00082307](https://www.digitale-sammlungen.de/view/bsb00082307), IIIF manifest [bsb00082307](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00082307/manifest)
* Licence: Public Domain Mark 1.0
* Used as: test fixture (four pages in `tests/fixtures/bsb/`, three of them also used for the small hand-tagged symbol set), demo library, 200-staff set (10 staves)

### Jacques Arcadelt, *Il primo libro di madrigali d'Archadelt a quatro* (Venice: Antonio Gardano, 1539), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 95
* Digital copy: [digitale-sammlungen.de/view/bsb00071893](https://www.digitale-sammlungen.de/view/bsb00071893), IIIF manifest [bsb00071893](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071893/manifest)
* Licence: Public Domain Mark 1.0
* Used as: demo library, real training strips (1), 200-staff set (9), paper textures, text-reader test lines (12)

### Nicolas Gombert, *Motectorum quinque vocum liber secundus* (Venice: Girolamo Scotto, 1541), Altus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 56#Beibd.3
* Digital copy: [digitale-sammlungen.de/view/bsb00071873](https://www.digitale-sammlungen.de/view/bsb00071873), IIIF manifest [bsb00071873](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071873/manifest)
* Licence: Public Domain Mark 1.0
* Used as: real training strips (1), 200-staff set (9), paper textures

### Nicolas Gombert and others, *Le cincquiesme livre contenant trente & deux chansons a cincq et a six parties* (Antwerp: Tylman Susato, 1544), Superius part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 201#Beibd.4
* Digital copy: [digitale-sammlungen.de/view/bsb00078695](https://www.digitale-sammlungen.de/view/bsb00078695), IIIF manifest [bsb00078695](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00078695/manifest)
* Licence: Public Domain Mark 1.0
* Used as: demo library, real training strips (1), 200-staff set (8), paper textures, text-reader test lines (15)

### Cristóbal de Morales and others, *Moralis Hispani et multorum musica cum vocibus quatuor vulgo motecta cognominata* (Venice: Antonio Gardano, 1546), Superius part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 42#Beibd.3
* Digital copy: [digitale-sammlungen.de/view/bsb00073525](https://www.digitale-sammlungen.de/view/bsb00073525), IIIF manifest [bsb00073525](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00073525/manifest)
* Licence: Public Domain Mark 1.0
* Used as: held-out test strips (1), 200-staff set (1, the same already transcribed staff), paper textures

### Jacques Buus, *Recercari di M. Jacques Buus, libro primo a quatro voci* (Venice: Antonio Gardano, 1547), Superius part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 96#Beibd.16
* Digital copy: [digitale-sammlungen.de/view/bsb00071914](https://www.digitale-sammlungen.de/view/bsb00071914), IIIF manifest [bsb00071914](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071914/manifest)
* Licence: Public Domain Mark 1.0
* Used as: real training strips (1), 200-staff set (10), paper textures

### Francesco Bendusi, *Opera nova de balli a quatro* (Venice: Antonio Gardano, 1553), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 96#Beibd.17
* Digital copy: [digitale-sammlungen.de/view/bsb00071915](https://www.digitale-sammlungen.de/view/bsb00071915), IIIF manifest [bsb00071915](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071915/manifest)
* Licence: Public Domain Mark 1.0
* Used as: real training strips (1, used to check progress during training), 200-staff set (10), paper textures

### Adrian Willaert and others, *Fantasie recercari contrapunti a tre voci di M. Adriano et de altri autori* (Venice: Antonio Gardano, 1559), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 117
* Digital copy: [digitale-sammlungen.de/view/bsb00075013](https://www.digitale-sammlungen.de/view/bsb00075013), IIIF manifest [bsb00075013](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00075013/manifest)
* Licence: Public Domain Mark 1.0
* Used as: 200-staff set (8), paper textures

### Orlando di Lasso, *Il primo libro di madrigali a cinque voci* (Venice: heirs of Antonio Gardano, 1570), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 141
* Digital copy: [digitale-sammlungen.de/view/bsb00071989](https://www.digitale-sammlungen.de/view/bsb00071989), IIIF manifest [bsb00071989](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071989/manifest)
* Licence: Public Domain Mark 1.0
* Used as: real training strips (1, used to check progress during training), 200-staff set (8), paper textures

### Girolamo Scotto, *Corona, il terzo libro delle canzoni alla napolitana a tre voci* (Venice: Girolamo Scotto, 1571), Canto part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark Mus.pr. 10#Beibd.6
* Digital copy: [digitale-sammlungen.de/view/bsb00087018](https://www.digitale-sammlungen.de/view/bsb00087018), IIIF manifest [bsb00087018](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00087018/manifest)
* Licence: Public Domain Mark 1.0
* Used as: demo library, 200-staff set (9), paper textures, text-reader test lines (14)

### Leonhard Lechner, *Motectae sacrae quatuor, quinque et sex vocum* (Nuremberg: Katharina Gerlach & heirs of Johann von Berg, 1576), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 105#Beibd.4
* Digital copy: [digitale-sammlungen.de/view/bsb00094077](https://www.digitale-sammlungen.de/view/bsb00094077), IIIF manifest [bsb00094077](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00094077/manifest)
* Licence: Public Domain Mark 1.0
* Used as: demo library, real training strips (1), 200-staff set (8), paper textures, text-reader test lines (15)

### Various, collected by Pierre Phalèse, *Musica divina di XIX autori illustri* (Antwerp: Pierre Phalèse & Jean Bellère, 1583), Canto part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 185#Beibd.1
* Digital copy: [digitale-sammlungen.de/view/bsb00072031](https://www.digitale-sammlungen.de/view/bsb00072031), IIIF manifest [bsb00072031](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00072031/manifest)
* Licence: Public Domain Mark 1.0
* Used as: real training strips (2), 200-staff set (10), paper textures

### Various, collected by Pierre Phalèse, *Chorearum molliorum collectanea* (Antwerp: Pierre Phalèse & Jean Bellère, 1583), Superius part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 115#Beibd.7
* Digital copy: [digitale-sammlungen.de/view/bsb00071973](https://www.digitale-sammlungen.de/view/bsb00071973), IIIF manifest [bsb00071973](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00071973/manifest)
* Licence: Public Domain Mark 1.0
* Used as: real training strips (1), 200-staff set (10), paper textures

### Giovanni Pierluigi da Palestrina, *Il primo libro de madrigali a quattro voci* (Venice: Giacomo Vincenti & Ricciardo Amadino, 1583; 1587), Canto part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 60#Beibd.2
* Digital copy: [digitale-sammlungen.de/view/bsb00073106](https://www.digitale-sammlungen.de/view/bsb00073106), IIIF manifest [bsb00073106](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00073106/manifest)
* Licence: Public Domain Mark 1.0
* Used as: 200-staff set (8), paper textures

### Luca Marenzio, *Il primo libro de madrigali a sei voci* (Venice: Angelo Gardano, 1584), Canto part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 45#Beibd.5
* Digital copy: [digitale-sammlungen.de/view/bsb00072073](https://www.digitale-sammlungen.de/view/bsb00072073), IIIF manifest [bsb00072073](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00072073/manifest)
* Licence: Public Domain Mark 1.0
* Used as: held-out test strips (1), 200-staff set (1, the same already transcribed staff), paper textures

### Jakob Regnart, *Teutsche Lieder mit dreyen Stimmen* (Munich: Adam Berg, 1590), Discantus part-book

* Holding: Zentralbibliothek Zürich (e-rara), shelfmark 3.221
* Digital copy: [doi.org/10.3931/e-rara-102132](https://doi.org/10.3931/e-rara-102132), IIIF manifest [e-rara 28157867](https://www.e-rara.ch/i3f/v20/28157867/manifest)
* Licence: PDM 1.0, "Creative Commons Gemeinfrei 1.0 International Lizenz" (Public Domain Mark 1.0), as stated in the library's rights record
* Used as: real training strips (1), 200-staff set (10), paper textures

### Hans Leo Hassler, *Missae quaternis, V, VI et VIII vocibus* (Nuremberg: Paul Kauffmann, 1599), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 2724#Beibd.2
* Digital copy: [digitale-sammlungen.de/view/bsb00080453](https://www.digitale-sammlungen.de/view/bsb00080453), IIIF manifest [bsb00080453](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00080453/manifest)
* Licence: Public Domain Mark 1.0
* Used as: real training strips (1, used to check progress during training), 200-staff set (10), paper textures

### Valentin Haussmann, *Neue artige und liebliche Täntze* (Nuremberg: Paul Kauffmann, 1602), Cantus part-book

* Holding: Zentralbibliothek Zürich (e-rara), shelfmark 3.221,3
* Digital copy: [doi.org/10.3931/e-rara-106021](https://doi.org/10.3931/e-rara-106021), IIIF manifest [e-rara 28650021](https://www.e-rara.ch/i3f/v20/28650021/manifest)
* Licence: PDM 1.0, "Creative Commons Gemeinfrei 1.0 International Lizenz" (Public Domain Mark 1.0), as stated in the library's rights record
* Used as: real training strips (2: one for training, one to check progress during training), 200-staff set (10), paper textures

### Giovanni Gabrieli and others, collected by Alessandro Raverii, *Canzoni per sonare con ogni sorte di stromenti, libro primo* (Venice: Alessandro Raverii, 1608), Canto part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 527
* Digital copy: [digitale-sammlungen.de/view/bsb00074352](https://www.digitale-sammlungen.de/view/bsb00074352), IIIF manifest [bsb00074352](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00074352/manifest)
* Licence: Public Domain Mark 1.0
* Used as: demo library, real training strips (1), 200-staff set (10), paper textures, text-reader test lines (3)

### Lodovico Viadana, *Sinfonie musicali a otto voci, opera XVIII* (Venice: Giacomo Vincenti, 1610), Canto primo choro part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 1438
* Digital copy: [digitale-sammlungen.de/view/bsb00087760](https://www.digitale-sammlungen.de/view/bsb00087760), IIIF manifest [bsb00087760](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00087760/manifest)
* Licence: Public Domain Mark 1.0
* Used as: 200-staff set (10), paper textures

### Lodovico Viadana, *Centum sacri concentus ab una voce sola* (Frankfurt: Nikolaus Stein, 1615), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 830
* Digital copy: [digitale-sammlungen.de/view/bsb00065876](https://www.digitale-sammlungen.de/view/bsb00065876), IIIF manifest [bsb00065876](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00065876/manifest)
* Licence: Public Domain Mark 1.0
* Used as: demo library

### Bartholomaeus Praetorius, *Newe liebliche Paduanen und Galliarden mit fünff Stimmen* (Berlin: Martin Guth & Georg Runge, 1616), Discantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark Mus.pr. 9891
* Digital copy: [digitale-sammlungen.de/view/bsb00091042](https://www.digitale-sammlungen.de/view/bsb00091042), IIIF manifest [bsb00091042](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00091042/manifest)
* Licence: Public Domain Mark 1.0
* Used as: demo library, real training strips (1), 200-staff set (10), paper textures, text-reader test lines (1)

### Various, collected by Caspar Vincentius, *Promptuarii musici, pars quarta* (Strasbourg: Paul Ledertz, printed by Anton Bertram, 1617), Cantus, Altus, Bassus and Quinta vox (headed "II. Cho. Cantus") part-books

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 450-1/4
* Digital copy: [digitale-sammlungen.de/view/bsb00077795](https://www.digitale-sammlungen.de/view/bsb00077795), IIIF manifest [bsb00077795](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00077795/manifest)
* Licence: Public Domain Mark 1.0
* Used as: 200-staff set (10)

### Johann Staden, *Neue Pavanen, Galliarden, Curranten, Balletten, Intraden und Canzonen* (Nuremberg: David Kauffmann & Balthasar Scherff, 1618), Cantus part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark Mus.pr. 9808
* Digital copy: [digitale-sammlungen.de/view/bsb00092776](https://www.digitale-sammlungen.de/view/bsb00092776), IIIF manifest [bsb00092776](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00092776/manifest)
* Licence: Public Domain Mark 1.0
* Used as: 200-staff set (10), paper textures

### Giulio Mussi, *Il primo libro delle canzoni da sonare a due voci, opera quinta* (Venice: Alessandro Vincenti, 1620), Canto part-book

* Holding: Bayerische Staatsbibliothek, Munich, shelfmark 4 Mus.pr. 812
* Digital copy: [digitale-sammlungen.de/view/bsb00094152](https://www.digitale-sammlungen.de/view/bsb00094152), IIIF manifest [bsb00094152](https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00094152/manifest)
* Licence: Public Domain Mark 1.0
* Used as: held-out test strips (1), 200-staff set (1, the same already transcribed staff), paper textures

## Other sources used with permission or under open licences

### Giovanni Gabrieli, *Sacrae Symphoniae* (Venice: Angelo Gardano, 1597), Cantus part-book, colour photographs

* Holding: Austrian National Library (Österreichische Nationalbibliothek), Department of Music, shelfmark SA.79.C.8/1
* Digital copy: [viewer.onb.ac.at/13219345](https://viewer.onb.ac.at/13219345), IIIF manifest [13219345](https://api.onb.ac.at/iiif/presentation/v3/manifest/13219345)
* Terms: "reuse with credit (ÖNB); commercial use unconfirmed", as recorded in the demo library. Terms of use: [onb.ac.at/nutzung](https://www.onb.ac.at/nutzung)
* Used as: test fixture (one page, canvas 32, printed page 27, in `tests/fixtures/onb/`, also part of the hand-tagged symbol set, where it is kept for evaluation only), and demo library. The manifest itself, without images, is also kept as a test fixture for the IIIF importer.
* Credit: Austrian National Library.

### Fonts used to draw synthetic text lines

The text reader is trained on lines of text drawn by computer in these
period-style fonts. All of them are under the SIL Open Font License 1.1.

| Font | Designer or foundry | Licence | Source |
| --- | --- | --- | --- |
| Cormorant Garamond (roman, italic) | The Cormorant Project Authors | SIL OFL 1.1 | [Google Fonts](https://github.com/google/fonts/tree/main/ofl/cormorantgaramond) |
| EB Garamond (roman, italic) | The EB Garamond Project Authors | SIL OFL 1.1 | [Google Fonts](https://github.com/google/fonts/tree/main/ofl/ebgaramond) |
| IM Fell DW Pica (roman, italic) and IM Fell DW Pica SC | Igino Marini | SIL OFL 1.1 | [Google Fonts](https://github.com/google/fonts/tree/main/ofl/imfelldwpica) |
| IM Fell English (roman, italic) and IM Fell English SC | Igino Marini | SIL OFL 1.1 | [Google Fonts](https://github.com/google/fonts/tree/main/ofl/imfellenglish) |
| IM Fell French Canon (roman, italic) and IM Fell French Canon SC | Igino Marini | SIL OFL 1.1 | [Google Fonts](https://github.com/google/fonts/tree/main/ofl/imfellfrenchcanon) |
| Junicode (roman, italic) | Peter S. Baker | SIL OFL 1.1 | [Junicode releases](https://github.com/psb1558/Junicode-font/releases/tag/v2.226) |

Two more fonts under the same licence draw the synthetic music strips: Bravura
for the music symbols and Cormorant Garamond for the words under them. Both are
kept in `tools/symbols/assets/` and listed under
[Third-party components](../README.md#third-party-components).

### Proportion figures drawn from Josefin Sans

The figures 2 and 3 on the Palette, Fair copy and score overlay are numeral
outlines drawn from Josefin Sans (SIL OFL 1.1), upright, weight 600. They
are not the Josefin Sans font: that name is reserved. The licence text is
in `web/src/glyphs/JosefinSans-OFL.txt`. The outlines are rebuilt with
`tools/extract_proportion_figures.py`. The font file itself is not kept
in the repository.

### Period natural sign

The natural on the Palette, Fair copy and score overlay is a clean engraved
outline drawn from a period print: two thin stems, a compact box of two
flat horizontal bars, and a longer lower stem on the right.

### LilyPond's Emmentaler font (Parmesan glyphs)

The early-notation symbols drawn on the screens (the score overlay, the
Add-symbol shadow and the Palette tab) are outlines taken from the Parmesan
part of LilyPond's Emmentaler font, version 2.24.4. The outlines are unaltered
parts of the font, scaled to the staff. Emmentaler is dual-licensed under the
GNU General Public License with a font exception and the SIL Open Font License
1.1; "Emmentaler" and "Feta" are reserved font names. The licence texts and the
source record are in `web/src/glyphs/`. Source:
[LilyPond 2.24.4](https://gitlab.com/lilypond/lilypond/-/releases/v2.24.4).

## Notes

* The transcriptions of the real staves are the project author's own work.
* The scans themselves are not stored in the repository, except the test
  fixture pages listed above.
* Material kept for testing (the held-out test strips, the text-reader test
  lines and the evaluation pages of the symbol set) is never used for training.

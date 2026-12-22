"""Run underlay OCR on one project page and keep the syllables with the project.

Steps for one page:

1. Load the grey page image and the staves that were already found.
2. Cut a strip of paper just below each staff, where the printed syllables sit.
3. Ask the OCR wrapper to read that strip. If Tesseract is missing, stop with
   a plain message and leave the project unchanged.
4. Keep the printer's own syllable breaks. Join neighbours only to look the
   word up in the language dictionary named by the piece metadata.
5. Attach each syllable to the nearest minim-or-longer note on that staff.
6. Write the syllables into the project, and copy each one onto its note's
   lyric slot so exporters can see it later.

Editing a syllable or reconnecting it to another note goes through the same
store, so the screens and the command line share one reading.
"""
from __future__ import annotations

from .. import errors as E
from ..collation import holding_of_page, require_working_page
from ..detect import read_layout
from ..model import UnderlaySyllable, clean_text, edit_time
from ..reading import _gray
from .align import align_syllables, is_minim_or_longer
from .learn import alignment_bias, ocr_pairs, record_align_correction, record_ocr_correction
from .lexicon import apply_ocr_corrections, language_id, load_lexicon, match_words
from .ocr import MISSING_HINT, ocr_available, read_strip, split_printed_token


def _staff_notes(project, page_id: str, staff_index: int, layout: dict) -> list[dict]:
    """Notes on one staff, with the staff index the layout uses (0-based)."""
    staves = (layout or {}).get("staves") or []
    if staff_index < 0 or staff_index >= len(staves):
        return []
    st = staves[staff_index]
    notes = []
    for r in project.data.regions:
        if r.page_id != page_id or r.kind != "symbol":
            continue
        if not str(r.cls or "").startswith("note."):
            continue
        cy = r.y + r.h / 2.0
        # A note belongs to the staff whose middle is nearest, within a few spaces.
        space = float(st.get("spacing") or 10)
        lines = st.get("lines") or []
        if len(lines) < 5:
            continue
        try:
            top = float(lines[0][0][1])
            bot = float(lines[4][0][1])
        except (TypeError, ValueError, IndexError):
            continue
        mid = (top + bot) / 2.0
        if abs(cy - mid) > 6 * space:
            continue
        notes.append({
            "id": r.id, "staff": staff_index, "cls": r.cls,
            "x": r.x, "y": r.y, "w": r.w, "h": r.h,
        })
    return notes


def _lyric_slot(syl: UnderlaySyllable) -> dict:
    """The LyricSyllable-shaped dict stored on the note."""
    return {
        "id": syl.id,
        "text": syl.text,
        "word_end": bool(syl.word_end),
        "extends_word": bool(syl.extends_word),
        "hyphen_after": bool(syl.hyphen_after),
        "editorial": bool(syl.editorial),
    }


def _sync_note_lyrics(data, page_id: str) -> None:
    """Rewrite every note's lyric list from the underlay syllables of this page."""
    by_note: dict[str, list[dict]] = {}
    for syl in data.underlay:
        if syl.page_id != page_id or not syl.note_id:
            continue
        by_note.setdefault(syl.note_id, []).append(_lyric_slot(syl))
    for r in data.regions:
        if r.page_id != page_id or r.kind != "symbol":
            continue
        if str(r.cls or "").startswith("note."):
            r.lyrics = by_note.get(r.id, [])
        elif r.lyrics:
            r.lyrics = []


def _strip_box(staff: dict, page_w: int, page_h: int) -> tuple[int, int, int, int] | None:
    """Pixel box of the underlay strip under one staff."""
    lines = staff.get("lines") or []
    if len(lines) < 5:
        return None
    try:
        bot = max(float(p[1]) for p in lines[4])
        space = float(staff.get("spacing") or 10)
        x0 = int(max(0, float(staff.get("x0") or 0) - space))
        x1 = int(min(page_w, float(staff.get("x1") or page_w) + space))
    except (TypeError, ValueError, IndexError):
        return None
    y0 = int(max(0, bot + 0.25 * space))
    y1 = int(min(page_h, bot + 4.4 * space))
    if x1 - x0 < 8 or y1 - y0 < 4:
        return None
    return x0, y0, x1 - x0, y1 - y0


def read_page(project, page_id: str, *, ocr_fn=None, language: str | None = None) -> dict:
    """Read the underlay of one page and store the syllables.

    ``ocr_fn`` is passed through to the OCR wrapper so tests can supply word
    boxes without Tesseract. ``language`` overrides the piece metadata.
    """
    pg = require_working_page(project, page_id)
    rec = read_layout(project, page_id)
    if rec is None:
        raise E.UsageError(
            "Find the staves on this page first, so Lodovico knows where the underlay sits.",
            "Use Find staves, then read the underlay again.")
    layout = rec.get("layout") or {}
    staves = layout.get("staves") or []
    if not staves:
        raise E.UsageError("No staves were found on this page, so there is no underlay to read.")
    gray = _gray(project, pg)
    if gray is None:
        raise E.UsageError("The page image could not be read.")
    if ocr_fn is None and not ocr_available():
        return {"page": page_id, "syllables": [], "ok": False, "message": MISSING_HINT, "engine": ""}

    lang = language_id(language or getattr(project.data.piece, "language", None) or "Latin")
    lexicon = load_lexicon(lang)
    source_id = holding_of_page(project.data, page_id)
    holding = project.data.holding(source_id) if source_id else None
    category = holding.kind if holding is not None else ""
    pairs = ocr_pairs(project, source_id)
    offset, prefer_left = alignment_bias(project, source_id)
    tess_lang = "lat" if lang == "latin" else "eng"

    collected: list[dict] = []
    engine = ""
    message = ""
    h, w = gray.shape[:2]
    for si, staff in enumerate(staves):
        box = _strip_box(staff, w, h)
        if box is None:
            continue
        x0, y0, bw, bh = box
        strip = gray[y0:y0 + bh, x0:x0 + bw]
        reading = read_strip(strip, lang=tess_lang, ocr_fn=ocr_fn)
        engine = reading.get("engine") or engine
        if not reading.get("ok"):
            message = reading.get("message") or MISSING_HINT
            return {"page": page_id, "syllables": [], "ok": False, "message": message, "engine": engine}
        words = reading.get("words") or []
        printed_bits: list[str] = []
        pending: list[dict] = []
        for word in words:
            token = apply_ocr_corrections(str(word.get("text") or ""), pairs)
            pieces = split_printed_token(token)
            if not pieces:
                continue
            wx = x0 + int(word.get("x") or 0)
            wy = y0 + int(word.get("y") or 0)
            ww = max(1, int(word.get("w") or 8))
            wh = max(1, int(word.get("h") or 8))
            # Share the word box across the printed pieces inside it.
            span = max(1, len(pieces))
            for pi, (text, hyphen) in enumerate(pieces):
                pw = max(1, ww // span)
                pending.append({
                    "staff": si,
                    "text": text,
                    "printed": text,
                    "x": wx + pi * pw,
                    "y": wy,
                    "w": pw,
                    "h": wh,
                    "hyphen_after": hyphen,
                    "confidence": word.get("confidence"),
                })
                printed_bits.append(text)
        # Dictionary matching joins neighbours only for the lookup.
        groups = match_words(printed_bits, lexicon, language=lang)
        flags = [False] * len(pending)
        ends = [True] * len(pending)
        for g in groups:
            for j in range(g["start"], g["end"] - 1):
                flags[j] = True
                ends[j] = False
            if g["end"] - 1 < len(ends):
                ends[g["end"] - 1] = True
                flags[g["end"] - 1] = False
        for i, item in enumerate(pending):
            item["extends_word"] = bool(flags[i] or item.get("hyphen_after"))
            item["word_end"] = bool(ends[i] and not item.get("hyphen_after"))
            if item.get("hyphen_after"):
                item["word_end"] = False
                item["extends_word"] = True
        notes = _staff_notes(project, page_id, si, layout)
        aligned = align_syllables(pending, notes, offset=offset, prefer_left=prefer_left)
        collected.extend(aligned)

    stored = []
    with project.transaction() as d:
        # Replace earlier automatic suggestions on this page; keep syllables the person edited.
        keep = [s for s in d.underlay if not (s.page_id == page_id and s.origin == "underlay-ocr" and not s.edited)]
        d.underlay = keep
        for item in collected:
            sid = d.next_id("syllable")
            syl = UnderlaySyllable(
                id=sid, page_id=page_id, staff=int(item["staff"]),
                x=max(0, int(item["x"])), y=max(0, int(item["y"])),
                w=max(1, int(item["w"])), h=max(1, int(item["h"])),
                text=clean_text(item.get("text") or "", 80),
                printed=clean_text(item.get("printed") or item.get("text") or "", 80),
                note_id=str(item.get("note_id") or ""),
                extends_word=bool(item.get("extends_word")),
                hyphen_after=bool(item.get("hyphen_after")),
                word_end=bool(item.get("word_end")),
                status="suggested",
                confidence=item.get("confidence"),
                origin="underlay-ocr",
                language=lang,
            )
            # Keep the box on the page.
            page = d.page(page_id)
            if page is not None:
                if syl.x + syl.w > page.width:
                    syl.w = max(1, page.width - syl.x)
                if syl.y + syl.h > page.height:
                    syl.h = max(1, page.height - syl.y)
            d.underlay.append(syl)
            stored.append(syl)
        _sync_note_lyrics(d, page_id)

    return {
        "page": page_id,
        "ok": True,
        "engine": engine or ("hook" if ocr_fn else "tesseract"),
        "message": message,
        "language": lang,
        "syllables": [s.model_dump() for s in stored],
        "category": category,
    }


def _find_syllable(data, syllable_id: str) -> UnderlaySyllable:
    syl = next((s for s in data.underlay if s.id == syllable_id), None)
    if syl is None:
        raise E.UsageError(f"There is no underlay syllable '{str(syllable_id)[:40]}' in this project.")
    return syl


def edit_syllable(project, syllable_id: str, *, text: str | None = None,
                  hyphen_after: bool | None = None, extends_word: bool | None = None,
                  split_at: int | None = None) -> dict:
    """Change a syllable's text or its printed break.

    ``split_at`` cuts the syllable into two at that letter index, keeping both
    pieces. The source's breaks stay editable: nothing here applies modern
    hyphenation rules.
    """
    source_id = None
    with project.transaction() as d:
        syl = _find_syllable(d, syllable_id)
        source_id = holding_of_page(d, syl.page_id)
        holding = d.holding(source_id) if source_id else None
        category = holding.kind if holding is not None else ""
        printed_before = syl.printed or syl.text
        if text is not None:
            neu = clean_text(text, 80)
            if not neu:
                raise E.UsageError("A syllable needs some text.")
            syl.text = neu
            syl.editorial = neu != (syl.printed or "")
            syl.edited = edit_time()
            syl.status = "confirmed"
        if hyphen_after is not None:
            syl.hyphen_after = bool(hyphen_after)
            if syl.hyphen_after:
                syl.extends_word = True
                syl.word_end = False
            syl.edited = edit_time()
            syl.status = "confirmed"
        if extends_word is not None:
            syl.extends_word = bool(extends_word)
            if not syl.extends_word and not syl.hyphen_after:
                syl.word_end = True
            syl.edited = edit_time()
            syl.status = "confirmed"
        created = None
        if split_at is not None:
            body = syl.text
            if not isinstance(split_at, int) or split_at <= 0 or split_at >= len(body):
                raise E.UsageError("The split must fall between two letters of the syllable.")
            left, right = body[:split_at], body[split_at:]
            syl.text = left
            syl.hyphen_after = True
            syl.extends_word = True
            syl.word_end = False
            syl.edited = edit_time()
            syl.status = "confirmed"
            nid = d.next_id("syllable")
            created = UnderlaySyllable(
                id=nid, page_id=syl.page_id, staff=syl.staff,
                x=min(syl.x + max(1, syl.w // 2), syl.x + syl.w - 1),
                y=syl.y, w=max(1, syl.w // 2), h=syl.h,
                text=right, printed=right, note_id=syl.note_id,
                extends_word=syl.extends_word, hyphen_after=False,
                word_end=True, status="confirmed", origin="user",
                language=syl.language, edited=edit_time(), editorial=True,
            )
            d.underlay.append(created)
        _sync_note_lyrics(d, syl.page_id)
        snapshot = syl.model_dump()
        extra = created.model_dump() if created is not None else None
        learned_text = text is not None and clean_text(text, 80) != printed_before
        new_text = syl.text
    learned = {"saved": False}
    if learned_text:
        learned = record_ocr_correction(project, printed_before, new_text,
                                        source_id=source_id, category=category)
    return {"syllable": snapshot, "created": extra, "learned": learned}


def reconnect_syllable(project, syllable_id: str, note_id: str) -> dict:
    """Attach a syllable to a different note. The note must be minim or longer."""
    with project.transaction() as d:
        syl = _find_syllable(d, syllable_id)
        note = next((r for r in d.regions if r.id == note_id), None)
        if note is None or note.page_id != syl.page_id or note.kind != "symbol":
            raise E.UsageError("Choose a note on the same page.")
        if not is_minim_or_longer(note.cls):
            raise E.UsageError(
                "A syllable is attached to a note of minim length or longer.",
                "Choose a maxima, longa, breve, semibreve or minim, including a coloured one.")
        old = syl.note_id
        syl.note_id = note.id
        syl.status = "confirmed"
        syl.edited = edit_time()
        _sync_note_lyrics(d, syl.page_id)
        source_id = holding_of_page(d, syl.page_id)
        holding = d.holding(source_id) if source_id else None
        category = holding.kind if holding is not None else ""
        sx = syl.x + syl.w / 2.0
        nx = note.x + note.w / 2.0
        snapshot = syl.model_dump()
    learned = record_align_correction(project, syllable_x=sx, note_x=nx,
                                      source_id=source_id, category=category)
    return {"syllable": snapshot, "previous_note": old, "learned": learned}


def list_page_syllables(project, page_id: str) -> list[dict]:
    return [s.model_dump() for s in project.data.underlay if s.page_id == page_id]

"""LilyPond export templates: the house style of the file around the music.

A template is the LilyPond file with holes. Lodovico fills those holes with the
title, the voice name, the opening clef, and so on. The notes themselves are
never written inside ``\\score``. They are defined above it as a named variable
(``music = \\relative c'' { ... }``). Inside ``\\score`` the staff only calls
that variable (``\\music``), so a person can find and edit the music without
opening the score block.

The built-in default is the editable house style shown in the template window.
A saved preset is the same kind of text plus the placement choices (relative
or absolute pitches, where the opening clef sits, and so on). Both go through
this one renderer.

How a file is put together:

1. Check the template: size, one ``\\score`` block, known placeholders, and no
   reserved definitions such as ``music =``.
2. Fill each placeholder once. Text that looks like a placeholder inside a
   title is left alone.
3. Put helper definitions and the music variable immediately before the
   top-level ``\\score`` line.
4. Drop lines that held only a placeholder which expanded to nothing, such as
   an unused ``\\breaks`` call.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import errors as E

MAX_TEMPLATE = 64 * 1024
# Holes a person may write in a template. The music definition itself is not
# a hole: Lodovico always inserts it just before \score.
PLACEHOLDERS = (
    "music", "clef", "key", "time", "global",
    "title", "voice", "tempo", "time-visibility", "breaks",
)
COMMAND_PLACEHOLDERS = (
    "music", "clef", "key", "time", "global",
    "tempo", "time-visibility", "breaks",
)
METADATA_PLACEHOLDERS = ("title", "voice")
RESERVED = ("music", "global", "breaks")
_PLACEHOLDER = re.compile(r"\{\{([a-z0-9-]+)\}\}")
_SCORE_LINE = re.compile(r"(?m)^\\score\s*\{")
_RESERVED_DEF = re.compile(r"(?m)^(music|global|breaks)\s*=")
_SA_DEF = re.compile(r"(?m)^sa\s*=")
_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")

# Built-in house style shown in the template window. Generated music is
# inserted immediately before the one top-level \score line.
DEFAULT_TEMPLATE = r"""\version "2.26.0"

%{
  {{title}} — {{voice}}
%}

#(ly:set-option 'crop #t)

\score {
  \new MensuralStaff {
    \new MensuralVoice {
      <<
        {{tempo}}
        {{clef}}
        {{global}}
        {{time-visibility}}
        \cadenzaOn
        {{music}}
        {{breaks}}
      >>
    }
  }
  \layout {
    \context {
      \Score
      \override SpacingSpanner.spacing-increment = #1/5
      \override SpacingSpanner.shortest-duration-space = #2
    }
    \context {
      \MensuralStaff
      \override KeySignature.flat-positions = #'((-4 . 4))
      \override TimeSignature.style = #'mensural
    }
    \context {
      \MensuralVoice
      \override NoteHead.style = #'petrucci
      \override Stem.neutral-direction = #up
    }
  }
}
"""

DEFAULT_OPTIONS = {
    "pitches": "relative",
    "opening_clef": "parallel",
    "key_time": "inside",
    "breaks": True,
    "tempo": True,
}


@dataclass
class LyTemplate:
    """One export template and the placement choices that go with it.

    The template window can change relative or absolute pitches, where the
    opening clef sits, whether key and mensuration live in the music or in a
    global variable, whether original line breaks are written, and whether a
    hidden MIDI tempo is included.
    """
    text: str = DEFAULT_TEMPLATE
    pitches: str = "relative"          # "relative" | "absolute"
    opening_clef: str = "parallel"     # "parallel" | "inside"
    key_time: str = "inside"           # "inside" | "global"
    breaks: bool = True
    tempo: bool = True
    name: str = "Mensural diplomatic (default)"
    id: str = "default"
    notices: list[str] = field(default_factory=list)

    def options(self) -> dict:
        """The five placement choices, as stored with a saved preset."""
        return {
            "pitches": self.pitches,
            "opening_clef": self.opening_clef,
            "key_time": self.key_time,
            "breaks": bool(self.breaks),
            "tempo": bool(self.tempo),
        }

    def to_dict(self, *, read_only: bool = False) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "text": self.text,
            "options": self.options(),
            "read_only": bool(read_only or self.id == "default"),
        }


def default_template() -> LyTemplate:
    """The built-in mensural diplomatic template."""
    return LyTemplate()


def options_from(raw) -> dict:
    """Read placement choices, filling any missing key with the default."""
    src = raw if isinstance(raw, dict) else {}
    pitches = str(src.get("pitches") or DEFAULT_OPTIONS["pitches"])
    opening = str(src.get("opening_clef") or DEFAULT_OPTIONS["opening_clef"])
    key_time = str(src.get("key_time") or DEFAULT_OPTIONS["key_time"])
    if pitches not in ("relative", "absolute"):
        raise E.UsageError("Pitches must be relative or absolute.")
    if opening not in ("parallel", "inside"):
        raise E.UsageError("The opening clef must sit alongside the music or inside it.")
    if key_time not in ("inside", "global"):
        raise E.UsageError("Key and mensuration must sit inside the music or in a global variable.")
    breaks = src.get("breaks", DEFAULT_OPTIONS["breaks"])
    tempo = src.get("tempo", DEFAULT_OPTIONS["tempo"])
    if not isinstance(breaks, bool) or not isinstance(tempo, bool):
        raise E.UsageError("Line breaks and MIDI tempo must be true or false.")
    return {
        "pitches": pitches,
        "opening_clef": opening,
        "key_time": key_time,
        "breaks": breaks,
        "tempo": tempo,
    }


def template_from_payload(raw, *, fallback: LyTemplate | None = None) -> LyTemplate:
    """Turn a saved or unsaved template object into a LyTemplate."""
    base = fallback or default_template()
    if raw is None:
        return LyTemplate(
            text=base.text, pitches=base.pitches, opening_clef=base.opening_clef,
            key_time=base.key_time, breaks=base.breaks, tempo=base.tempo,
            name=base.name, id=base.id,
        )
    if isinstance(raw, LyTemplate):
        return raw
    if isinstance(raw, str):
        tmpl = default_template()
        tmpl.text = raw
        return tmpl
    if not isinstance(raw, dict):
        raise E.UsageError("The LilyPond template must be text or a saved template.")
    text = raw.get("text", base.text)
    if not isinstance(text, str):
        raise E.UsageError("The LilyPond template text must be text.")
    opts = options_from(raw.get("options") if "options" in raw else raw)
    name = str(raw.get("name") or base.name)[:80]
    ident = str(raw.get("id") or base.id)
    return LyTemplate(
        text=text, pitches=opts["pitches"], opening_clef=opts["opening_clef"],
        key_time=opts["key_time"], breaks=opts["breaks"], tempo=opts["tempo"],
        name=name, id=ident,
    )


def voice_variable_name(label: str, *, several: bool = False) -> str:
    """LilyPond variable name for one voice.

    A single-voice file uses ``music``, as in the house example. A file with
    several voices uses a clear name from the part, such as ``cantus``.
    """
    if not several:
        return "music"
    raw = re.sub(r"[^A-Za-z0-9]", "", (label or "").strip())
    if raw and raw[0].isdigit():
        raw = "v" + raw
    name = raw[:1].lower() + raw[1:] if raw else "voice"
    if not _IDENT.match(name) or name in RESERVED:
        return "voice"
    return name


def clean_comment(text: str) -> str:
    """Make a string safe inside a LilyPond %{ %} comment."""
    s = str(text or "").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return s.replace("%}", "% }").replace("%{", "{ %")


def clean_string(text: str) -> str:
    """Make a string safe inside LilyPond double quotes."""
    s = str(text or "").replace("\\", "\\\\").replace('"', '\\"')
    return s.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def template_defines_sa(text: str) -> bool:
    """True when the template defines a name sa."""
    return bool(_SA_DEF.search(text or ""))


def template_defines_col(text: str) -> bool:
    """True when the template already defines the coloration helper."""
    return bool(re.search(r"(?m)^col\s*=", text or ""))


def _sa_definition(text: str) -> str:
    """The text of the sa definition, from sa = to the next top-level assignment."""
    m = _SA_DEF.search(text or "")
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(r"(?m)^[A-Za-z][A-Za-z0-9]*\s*=", rest)
    return rest[: nxt.start()] if nxt else rest


def _placeholder_contexts(text: str) -> list[tuple[int, int, str, str]]:
    """Find every {{name}} and say whether it sits in a comment, a string, or neither.

    The walk skips LilyPond comments and quoted strings so a title can mention
    braces without being treated as a hole. Scheme is skipped only far enough
    not to mistake a quoted string inside it for a LilyPond string.
    """
    found: list[tuple[int, int, str, str]] = []
    i, n = 0, len(text)
    context = "bare"
    while i < n:
        if context == "bare":
            if text.startswith("%{", i):
                context = "comment"
                i += 2
                continue
            if text[i] == "%":
                context = "linecomment"
                i += 1
                continue
            if text[i] == '"':
                context = "string"
                i += 1
                continue
            if text.startswith("{{", i):
                m = _PLACEHOLDER.match(text, i)
                if m:
                    found.append((m.start(), m.end(), m.group(1), "bare"))
                    i = m.end()
                    continue
            i += 1
            continue
        if context in ("comment", "linecomment"):
            if context == "comment" and text.startswith("%}", i):
                context = "bare"
                i += 2
                continue
            if context == "linecomment" and text[i] == "\n":
                context = "bare"
                i += 1
                continue
            if text.startswith("{{", i):
                m = _PLACEHOLDER.match(text, i)
                if m:
                    found.append((m.start(), m.end(), m.group(1), "comment"))
                    i = m.end()
                    continue
            i += 1
            continue
        # string
        if text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if text[i] == '"':
            context = "bare"
            i += 1
            continue
        if text.startswith("{{", i):
            m = _PLACEHOLDER.match(text, i)
            if m:
                found.append((m.start(), m.end(), m.group(1), "string"))
                i = m.end()
                continue
        i += 1
    return found


def validate_template(text: str) -> None:
    """Refuse a template Lodovico cannot fill safely."""
    if not isinstance(text, str) or not text.strip():
        raise E.UsageError("The LilyPond template is empty.")
    if len(text.encode("utf-8")) > MAX_TEMPLATE:
        raise E.UsageError("The LilyPond template is larger than 64 KiB.")
    scores = _SCORE_LINE.findall(text)
    if len(scores) != 1:
        raise E.UsageError("The LilyPond template needs exactly one \\score block.")
    if _RESERVED_DEF.search(text):
        raise E.UsageError("The template must not define music, global or breaks; Lodovico writes those.")
    if template_defines_sa(text) and "define-music-function" not in _sa_definition(text):
        raise E.UsageError(
            "The template defines sa, so sa must be a prefix music function.",
            "For example: sa = #(define-music-function (m) (ly:music?) m)",
        )
    holes = _placeholder_contexts(text)
    names = [name for _a, _b, name, _c in holes]
    unknown = sorted({p for p in names if p not in PLACEHOLDERS})
    if unknown:
        raise E.UsageError(f"The LilyPond template has an unknown placeholder {{{{{unknown[0]}}}}}.")
    for name in COMMAND_PLACEHOLDERS:
        if names.count(name) > 1:
            raise E.UsageError(f"The placeholder {{{{{name}}}}} may appear only once.")
    if names.count("music") != 1:
        raise E.UsageError("The placeholder {{music}} must appear exactly once, inside \\score.")
    for _a, _b, name, ctx in holes:
        if name in METADATA_PLACEHOLDERS and ctx == "bare":
            raise E.UsageError(
                f"Put quotes around {{{{{name}}}}} unless it is inside a comment.",
            )


def _drop_empty_placeholder_lines(text: str, empty_names: set[str]) -> str:
    """Remove a line that held only placeholders which expanded to nothing."""
    if not empty_names:
        return text
    keep = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        names = _PLACEHOLDER.findall(stripped)
        if names and _PLACEHOLDER.sub("", stripped) == "" and all(n in empty_names for n in names):
            continue
        keep.append(line)
    return "".join(keep)


def _insert_before_score(text: str, block: str) -> str:
    """Put generated definitions immediately before the top-level \\score line."""
    if not block.strip():
        return text
    m = _SCORE_LINE.search(text)
    if not m:
        raise E.UsageError("The LilyPond template needs exactly one \\score block.")
    prefix = text[:m.start()]
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    if not prefix.endswith("\n\n"):
        prefix += "\n"
    return prefix + block.rstrip() + "\n\n" + text[m.start():]


def _fill_once(text: str, filled: dict[str, str], raw_meta: dict[str, str]) -> str:
    """Replace each hole once, cleaning metadata for the place it sits in."""
    holes = _placeholder_contexts(text)
    if not holes:
        return text
    out = []
    last = 0
    for start, end, name, ctx in holes:
        out.append(text[last:start])
        if name in METADATA_PLACEHOLDERS:
            raw = raw_meta.get(name, filled.get(name, ""))
            if ctx == "string":
                out.append(clean_string(raw))
            else:
                out.append(clean_comment(raw))
        else:
            out.append(filled.get(name, ""))
        last = end
    out.append(text[last:])
    return "".join(out)


def render_template(template: LyTemplate | str | None, values: dict[str, str]) -> str:
    """Fill a template and return the finished LilyPond text.

    ``values`` holds the replacement for each placeholder. Missing keys become
    empty. Title and voice are cleaned for the comment or quoted string they
    sit in. Helper definitions and the music variable are inserted before
    ``\\score``.
    """
    tmpl = template if isinstance(template, LyTemplate) else LyTemplate(text=str(template or DEFAULT_TEMPLATE))
    text = tmpl.text if tmpl.text else DEFAULT_TEMPLATE
    validate_template(text)
    filled = {name: str(values.get(name, "") or "") for name in PLACEHOLDERS}
    # Title and voice stay as the caller wrote them until we know the context.
    raw_meta = {
        "title": str(values.get("title", "") or ""),
        "voice": str(values.get("voice", "") or ""),
    }
    empty = {name for name, val in filled.items() if name not in METADATA_PLACEHOLDERS and not val.strip()}
    src = text
    text = _drop_empty_placeholder_lines(text, empty)

    # Conditional items the template forgot are placed next to the music call.
    notices = tmpl.notices
    missing_before = []
    for name in ("tempo", "clef", "global", "time-visibility"):
        if filled.get(name) and "{{" + name + "}}" not in src:
            missing_before.append(filled[name])
    if missing_before:
        insert = "\n        ".join(missing_before)
        text = text.replace("{{music}}", insert + "\n        {{music}}", 1)
        notices.append("Some opening signs were missing from the template and were placed before the music.")
    if filled.get("breaks") and "{{breaks}}" not in src:
        text = text.replace("{{music}}", "{{music}}\n        " + filled["breaks"], 1)
        notices.append("The line-break call was missing from the template and was placed after the music.")

    out = _fill_once(text, filled, raw_meta)

    definition = str(values.get("music-definition", "") or "")
    helpers = str(values.get("helpers", "") or "")
    breaks_def = str(values.get("breaks-definition", "") or "")
    block = "\n".join(part for part in (helpers, definition, breaks_def) if part.strip())
    out = _insert_before_score(out, block)

    out = out.replace("\r\n", "\n").replace("\r", "\n")
    if not out.endswith("\n"):
        out += "\n"
    return out

"""LilyPond export templates: the house style of the file around the music.

A template is the LilyPond file with holes. Lodovico fills those holes with the
title, the voice name, the opening clef, and so on. The notes themselves are
never written inside ``\\score``. They are defined above it as a named variable
(``music = \\relative c'' { ... }``, or ``cantus`` / ``altus`` when a file holds
several voices). Inside ``\\score`` the staff only calls that variable
(``\\music``), so a person can find and edit the music without opening the
score block.

Phase 1 uses the built-in default template and the default placement choices.
Phase 2 can pass a saved template and other choices through the same renderer,
without a second writer.

How a file is put together:

1. Check the template: size, one ``\\score`` block, known placeholders, and no
   reserved definitions such as ``music =``.
2. Fill each placeholder once. Text that looks like a placeholder inside a
   title is left alone.
3. Put helper definitions and the music variable (or variables) immediately
   before ``\\score``, unless the template already has a
   ``{{music-definition}}`` hole for them.
4. Drop lines that held only a placeholder which expanded to nothing, such as
   an unused ``\\breaks`` call.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import errors as E

MAX_TEMPLATE = 64 * 1024
PLACEHOLDERS = (
    "music-definition", "music", "clef", "key", "time", "global",
    "title", "voice", "tempo", "time-visibility", "breaks", "breaks-definition",
    "helpers",
)
COMMAND_PLACEHOLDERS = (
    "music-definition", "music", "clef", "key", "time", "global",
    "tempo", "time-visibility", "breaks", "breaks-definition", "helpers",
)
RESERVED = ("music", "global", "breaks")
_PLACEHOLDER = re.compile(r"\{\{([a-z0-9-]+)\}\}")
_SCORE_LINE = re.compile(r"(?m)^\\score\s*\{")
_RESERVED_DEF = re.compile(r"(?m)^(music|global|breaks)\s*=")
_IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")

# Built-in house style. The music variable is filled in at {{music-definition}},
# above \score. Inside the staff, {{music}} is only the call, for example \music.
DEFAULT_TEMPLATE = r"""\version "2.26.0"

%{
  {{title}} — {{voice}}
%}

#(ly:set-option 'crop #t)

{{helpers}}
{{music-definition}}
{{breaks-definition}}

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


@dataclass
class LyTemplate:
    """One export template and the placement choices that go with it.

    Phase 1 always uses the defaults below. Phase 2 can change them from the
    template window: relative or absolute pitches, where the opening clef sits,
    whether key and mensuration live in the music or in a global variable,
    whether original line breaks are written, and whether a hidden MIDI tempo
    is included.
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


def default_template() -> LyTemplate:
    """The built-in mensural diplomatic template."""
    return LyTemplate()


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
    """True when the template defines a prefix function named sa."""
    return bool(re.search(r"(?m)^sa\s*=", text or ""))


def template_defines_col(text: str) -> bool:
    """True when the template already defines the coloration helper."""
    return bool(re.search(r"(?m)^col\s*=", text or ""))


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
    found = _PLACEHOLDER.findall(text)
    unknown = sorted({p for p in found if p not in PLACEHOLDERS})
    if unknown:
        raise E.UsageError(f"The LilyPond template has an unknown placeholder {{{{{unknown[0]}}}}}.")
    for name in COMMAND_PLACEHOLDERS:
        if found.count(name) > 1:
            raise E.UsageError(f"The placeholder {{{{{name}}}}} may appear only once.")
    if found.count("music") != 1 and found.count("music-definition") != 1:
        raise E.UsageError("The LilyPond template must call the music, with {{music}} or {{music-definition}}.")
    if "{{music}}" not in text and "{{music-definition}}" in text:
        # The definition hole alone is not enough: the score must still call the variable.
        raise E.UsageError("The LilyPond template must call the music inside \\score with {{music}}.")
    if found.count("music") != 1:
        raise E.UsageError("The placeholder {{music}} must appear exactly once, inside \\score.")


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


def render_template(template: LyTemplate | str | None, values: dict[str, str]) -> str:
    """Fill a template and return the finished LilyPond text.

    ``values`` holds the replacement for each placeholder. Missing keys become
    empty. The music definition is inserted before ``\\score`` when the template
    has no ``{{music-definition}}`` hole of its own.
    """
    tmpl = template if isinstance(template, LyTemplate) else LyTemplate(text=str(template or DEFAULT_TEMPLATE))
    text = tmpl.text if tmpl.text else DEFAULT_TEMPLATE
    validate_template(text)
    filled = {name: str(values.get(name, "") or "") for name in PLACEHOLDERS}
    empty = {name for name, val in filled.items() if not val.strip()}
    text = _drop_empty_placeholder_lines(text, empty)

    # Substitute once, left to right, so a title that contains {{voice}} stays literal.
    def repl(m):
        return filled.get(m.group(1), "")

    had_definition = "{{music-definition}}" in (tmpl.text or DEFAULT_TEMPLATE)
    out = _PLACEHOLDER.sub(repl, text)

    definition = filled.get("music-definition", "")
    helpers = filled.get("helpers", "")
    breaks_def = filled.get("breaks-definition", "")
    if not had_definition:
        block = "\n".join(part for part in (helpers, definition, breaks_def) if part.strip())
        out = _insert_before_score(out, block)
    elif helpers and "{{helpers}}" not in (tmpl.text or ""):
        out = _insert_before_score(out, helpers)

    # Conditional items that the template forgot are placed next to the music call.
    notices = tmpl.notices
    missing_before = []
    src = tmpl.text or DEFAULT_TEMPLATE
    for name in ("tempo", "clef", "global", "time-visibility"):
        if filled.get(name) and "{{" + name + "}}" not in src:
            missing_before.append(filled[name])
    if missing_before:
        call = filled.get("music") or "\\music"
        out = out.replace(call, "\n        ".join(missing_before + [call]), 1)
        notices.append("Some opening signs were missing from the template and were placed before the music.")
    if filled.get("breaks") and "{{breaks}}" not in src:
        call = filled.get("music") or "\\music"
        out = out.replace(call, call + "\n        " + filled["breaks"], 1)
        notices.append("The line-break call was missing from the template and was placed after the music.")

    out = out.replace("\r\n", "\n").replace("\r", "\n")
    if not out.endswith("\n"):
        out += "\n"
    return out

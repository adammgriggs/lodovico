"""Lay out LilyPond music tokens on readable lines.

The writer first decides the tokens (notes, rests, commands). This module
then chooses line breaks. The preferences are soft: a line aims for about
40 characters and may run to about 55 rather than take a bad break.

A good break sits after a long note that follows shorter ones, or before a
clef or mensuration change. A break never falls inside a ligature, and a
fast run is kept together when it can be. A rest starts a line rather than
ending one. Tiny leftover lines are avoided.
"""
from __future__ import annotations

TARGET = 40
LIMIT = 55
INDENT = "  "


def _line_len(tokens: list[str]) -> int:
    if not tokens:
        return 0
    return len(INDENT) + len(" ".join(tokens))


def _is_rest(tok: str) -> bool:
    return tok.startswith("r") and (len(tok) == 1 or tok[1] in "\\0123456789")


def _is_override_line(tok: str) -> bool:
    return tok.startswith("\\override ") or tok.startswith("\\revert ") or tok.startswith("\\once ")


def break_score(prev: dict | None, nxt: dict) -> int:
    """Higher means a better place to start a new line before `nxt`."""
    if nxt.get("in_lig") and prev and prev.get("in_lig"):
        return -100
    score = 0
    kind = nxt.get("kind")
    if kind in ("clef", "mensur", "proport"):
        score += 8
    if kind == "rest":
        score += 6
    if prev and prev.get("kind") == "rest":
        score -= 6
    if prev and prev.get("long") and prev.get("after_short"):
        score += 7
    if prev and prev.get("fast") and nxt.get("fast"):
        score -= 5
    if nxt.get("kind") == "override":
        score += 4
    return score


def layout_tokens(bits: list[dict]) -> list[str]:
    """Turn prepared music bits into indented LilyPond lines."""
    lines: list[str] = []
    cur: list[str] = []
    cur_bits: list[dict] = []

    def flush():
        nonlocal cur, cur_bits
        if cur:
            lines.append(INDENT + " ".join(cur))
        cur = []
        cur_bits = []

    for i, bit in enumerate(bits):
        text = str(bit.get("text") or "").strip()
        if not text:
            continue
        # Overrides, reverts and once-commands each take a line of their own.
        if bit.get("kind") == "override" or _is_override_line(text):
            flush()
            lines.append(INDENT + text)
            continue
        if bit.get("own_line"):
            flush()
            lines.append(INDENT + text)
            continue

        trial = cur + [text]
        length = _line_len(trial)
        prev = cur_bits[-1] if cur_bits else None
        if cur and length > TARGET:
            # Prefer breaking here when this is a good break, or when the
            # line would pass the soft limit.
            score = break_score(prev, bit)
            leftover = bits[i:]
            orphan = len(leftover) <= 1 and length <= LIMIT
            if length > LIMIT or (score >= 5 and not orphan) or (score >= 0 and length > TARGET + 8):
                flush()
        if cur and _line_len(cur + [text]) > LIMIT and not (bit.get("in_lig") and cur_bits and cur_bits[-1].get("in_lig")):
            flush()
        cur.append(text)
        cur_bits.append(bit)
    flush()
    return lines


def group_rest_overrides(bits: list[dict]) -> list[dict]:
    """Write rest staff-position overrides the way a hand edition would.

    A rest that already sits where LilyPond would put it needs no override.
    A lone rest keeps \\once \\override. A run of two or more rests with the
    same non-default offset gets one plain \\override before the run, and
    \\revert when the next rest wants the default. A following run with a
    different offset gets a new \\override and no revert.
    """
    out: list[dict] = []
    i = 0
    n = len(bits)
    active: int | None = None  # persistent override now in force

    def rest_pos(bit: dict) -> int | None:
        if bit.get("kind") != "rest":
            return None
        pos = bit.get("rest_pos")
        if pos is None:
            return 0
        return int(pos)

    while i < n:
        bit = bits[i]
        if bit.get("kind") != "rest":
            out.append(bit)
            i += 1
            continue
        pos = rest_pos(bit)
        # Gather the run of consecutive rests that want the same offset.
        j = i + 1
        while j < n and bits[j].get("kind") == "rest" and rest_pos(bits[j]) == pos:
            j += 1
        run = bits[i:j]
        default = pos == 0
        if default:
            if active is not None:
                out.append({"kind": "override", "text": r"\revert Rest.staff-position", "own_line": True})
                active = None
            out.extend(run)
        elif len(run) == 1:
            if active is not None:
                out.append({"kind": "override", "text": r"\revert Rest.staff-position", "own_line": True})
                active = None
            lone = dict(run[0])
            lone["prefixes"] = [rf"\once \override Rest.staff-position = #{pos}"]
            out.append(lone)
        else:
            if active != pos:
                out.append({"kind": "override", "text": rf"\override Rest.staff-position = #{pos}", "own_line": True})
                active = pos
            out.extend(run)
        i = j

    if active is not None:
        out.append({"kind": "override", "text": r"\revert Rest.staff-position", "own_line": True})
    return out

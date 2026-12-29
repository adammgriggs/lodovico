"""Species of the notes of a ligature (Apel pp. 88-93; rules LG1-LG8 in docs/RHYTHM_LATE16.md).

Only the simple forms used in late-16th-century prints are read: tails, c.o.p., oblique ends.
Double-length notes (maxima), dashed second notes and the ascending oblique binaria are
outside the profile and come back as ``review`` reasons, never as a guess.
"""
from __future__ import annotations


def species(notes: list) -> tuple[list[str | None], list[str], list[int]]:
    """Returns (species per note, review reasons, indices of the second note of a c.o.p.)."""
    review: list[str] = []
    n = len(notes)
    if n < 2:
        review.append("a ligature needs at least two notes")
    out: list[str | None] = [None] * n
    steps = []
    for k, nt in enumerate(notes):
        if not isinstance(nt, dict):
            review.append(f"ligature note {k + 1} is not readable")
            return [None] * n, review, []
        s = nt.get("step", 0)
        if isinstance(s, bool) or not isinstance(s, (int, float)) or s != s or abs(s) > 100:
            review.append(f"ligature note {k + 1} has no readable pitch step")
            return [None] * n, review, []
        steps.append(float(s))
        if nt.get("double_length"):
            review.append("a double-length note (maxima) in a ligature: complex ligatures are outside the late16 profile")
        if nt.get("dash"):
            review.append("a dashed ligature note (early 15th-century form) is outside the late16 profile")
        if nt.get("colored") or nt.get("colored") == "half":
            review.append("a coloured ligature note is outside the late16 profile")
        if k > 0 and nt.get("tail_left"):
            review.append(f"ligature note {k + 1} has a left tail: only the first note can (LG8)")
        if nt.get("tail_right") not in (None, "down"):
            review.append(f"ligature note {k + 1} has an upward right tail: not a known form")
        if nt.get("tail_left") not in (None, "up", "down"):
            review.append(f"ligature note {k + 1} has an unknown tail")
    for k in range(1, n):
        if steps[k] == steps[k - 1]:
            review.append("two notes of the same pitch inside a ligature: probably a recognition error (LG10)")
    if review:
        return [None] * n, review, []
    # When the notes were marked as a group by hand, each one already has its
    # own written value and no tails were read. Keep those values. Do not guess
    # a longa or a c.o.p. pair from the pitch direction alone.
    own = []
    no_tails = all(nt.get("tail_left") in (None, "") and nt.get("tail_right") in (None, "") for nt in notes)
    if no_tails:
        for nt in notes:
            sp = nt.get("sp") or nt.get("dur")
            if sp in ("Mx", "L", "B", "S", "M", "Sm", "F", "Sf"):
                own.append(sp)
        if len(own) == n:
            return own, [], []
    if n == 2 and notes[0].get("oblique_to_next") and steps[1] > steps[0]:
        return [None] * n, ["an ascending oblique binaria: theorists disagree (B B or L B; Apel p. 90 n. 1)"], []
    cop2 = []
    for k, nt in enumerate(notes):
        if nt.get("tail_right") == "down":
            out[k] = "L"                                            # LG1
        elif k == 0 and nt.get("tail_left") == "up":
            out[k] = "S"                                            # LG2 (c.o.p.)
        elif k == 0 and nt.get("tail_left") == "down":
            out[k] = "B"                                            # LG3
        elif k == 0:
            out[k] = "L" if steps[1] < steps[0] else "B"            # LG5 / LG6
        elif k == 1 and notes[0].get("tail_left") == "up":
            out[k] = "S"                                            # LG2: the second note of a c.o.p.
            cop2.append(k)
        elif k == n - 1:
            if notes[k - 1].get("oblique_to_next"):
                out[k] = "B"                                        # LG7
            else:
                out[k] = "L" if steps[k] < steps[k - 1] else "B"    # LG5 / LG6
        else:
            out[k] = "B"                                            # LG4
    return out, [], cop2

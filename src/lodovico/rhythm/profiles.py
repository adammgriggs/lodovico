"""Period profiles and the per-source settings for contested points.

Only ``late16`` (c. 1570-1615: Gabrieli- and Gardano-era prints) is implemented. The other
profiles are stubs: reading with them gives no durations and one flag for review, so nothing
outside the active profile is ever guessed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields

PROFILES = {
    "late16": {"label": "Late 16th century (c. 1570-1615; Gabrieli, Gardano)", "implemented": True},
    "mid16": {"label": "Mid 16th century (c. 1520-1570)", "implemented": False},
    "late15": {"label": "Ockeghem-Josquin (c. 1460-1520): alteration, augmentation by prolatio perfecta",
               "implemented": False},
    "early15": {"label": "Early 15th century: perfect modus, complex ligatures, equal minim", "implemented": False},
}

# each contested point: the allowed readings, the late16 default first
CHOICES = {
    # B S S B under a perfect tempus: imperfection of both B (late practice) or alteration of the
    # second S (theorists, earlier practice). Apel pp. 113-115, 136 (AL-A1, IM2a, SR3).
    "bssb": ("imperfection", "alteration"),
    # black S + black M (or black B + black S) in duple time: dotted rhythm or triplet. Apel pp. 128-130 (CO7, SR4).
    "minor_color": ("dotted", "triplet"),
    # a bare figure 3: sesquialtera (3 in the time of 2) or tripla (3 in the time of 1). Apel pp. 157-159, 193-194 (PR9).
    "bare_3": ("sesquialtera", "tripla"),
    # cut C, for the sounding values only: dupla against integer valor, or a plain time signature. Apel pp. 147, 191-192.
    "cut_c": ("dupla", "signature"),
}


@dataclass(frozen=True)
class Settings:
    bssb: str = "imperfection"
    minor_color: str = "dotted"
    bare_3: str = "sesquialtera"
    cut_c: str = "dupla"

    @classmethod
    def make(cls, d: dict | None) -> "Settings":
        from .. import errors as E
        d = dict(d or {})
        unknown = set(d) - {f.name for f in fields(cls)}
        if unknown:
            raise E.UsageError(f"Unknown rhythm setting(s): {', '.join(sorted(map(str, unknown)))[:200]}.")
        for k, v in d.items():
            if v not in CHOICES[k]:
                raise E.UsageError(f"The rhythm setting '{k}' must be one of: {', '.join(CHOICES[k])}.")
        return cls(**d)

    def to_dict(self) -> dict:
        return asdict(self)

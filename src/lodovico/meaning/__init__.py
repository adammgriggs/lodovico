"""Shared musical meaning: what the recognised signs actually say.

Exporters (MuseScore now, LilyPond and MusicXML later) should not each invent
their own rules for dots, accidentals, clefs or ligatures. They ask this layer
for a structured reading, then write that reading in their own file format.
"""
from .score import (
    Figure,
    FiguredBassEntry,
    LyricSyllable,
    PieceMetadata,
    ScoreMeaning,
    VoiceMeaning,
    fold_dots,
    from_voice,
    lyric_from_dict,
    metadata_from_project,
    resolve_accidentals,
)

__all__ = [
    "Figure",
    "FiguredBassEntry",
    "LyricSyllable",
    "PieceMetadata",
    "ScoreMeaning",
    "VoiceMeaning",
    "fold_dots",
    "from_voice",
    "lyric_from_dict",
    "metadata_from_project",
    "resolve_accidentals",
]

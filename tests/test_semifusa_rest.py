"""A semifusa rest can be stored, named in the vocabulary, and read as a duration.

The symbol reader is not retrained here. The owner can still add the rest by
hand, and the later reading and export steps already know a semifusa length.
"""
from lodovico.rhythm import read_voice
from lodovico.rhythm.from_symbols import tokens_from_symbols
from lodovico.vocab import SYMBOL_CLASSES
from lodovico.model import stores_place


def test_semifusa_rest_is_a_stored_class():
    assert "rest.semifusa" in SYMBOL_CLASSES
    assert SYMBOL_CLASSES["rest.semifusa"]["mei"] == "rest[@dur='semifusa']"
    assert stores_place("rest.semifusa")


def test_semifusa_rest_becomes_a_semifusa_token():
    toks, src, _mens = tokens_from_symbols([
        {"cls": "rest.semifusa", "box": [10, 0, 6, 8]},
        {"cls": "note.semifusa", "box": [20, 0, 8, 10]},
    ])
    assert toks[0] == {"t": "rest", "dur": "Sf"}
    assert toks[1]["t"] == "Sf"
    reading = read_voice(toks, {"sign": "C"})
    assert reading.minims[0] is not None
    assert reading.minims[0] == reading.minims[1]

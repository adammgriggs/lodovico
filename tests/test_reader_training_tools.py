"""Small checks for the reader-training tools; none of them renders music or trains a reader."""
from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "symbols"))

import check_dataset
import check_melodies
import check_metre
import combine_strips
import convert_transcription as convert
import make_default_strips as generator
import train_ctc


def labels(music: str) -> list[str]:
    """Convert an invented transcription; @ stands for the start of a LilyPond command."""
    text = '@clef "mensural-c3"' + chr(10) + "music = { " + music + " }"
    return convert.tokens_for(convert.parse(text.replace("@", chr(92))))[0]


def test_transcription_ignores_layout_and_keeps_printed_accidentals():
    music = """c'1 @break s2 r1 fis'1 @break fis'!1 @sa fis'1 @bar "||" @custos g'2"""
    assert labels(music) == [
        "clef.C@4", "note.semibrevis@4", "rest.semibrevis@4",
        "accid.sharp@7", "note.semibrevis@7",
        "accid.sharp@7", "note.semibrevis@7",
        "accid.sharp@7", "note.semibrevis@7",
        "barLine.double",
    ]


def test_any_music_name_ligatures_and_accidental_offset():
    text = (
        '@clef "mensural-c3"\n'
        "piece = { c'1 \\[ d'1 e'1 \\] "
        "@once @override Voice.Accidental.Y-offset = #1 fis'!1 "
        "@set suggestAccidentals = ##t g'1 }\n"
        "@score { @piece }\n"
    ).replace("@", chr(92))
    tokens = convert.tokens_for(convert.parse(text))[0]
    assert tokens == [
        "clef.C@4",
        "note.semibrevis@4",
        "note.semibrevis@5",
        "note.semibrevis@6",
        "accid.sharp@9",
        "note.semibrevis@7",
        "note.semibrevis@8",
    ]


def test_suggested_accidentals_are_not_labels_unless_explicitly_printed():
    music = """@set suggestAccidentals = ##t fis'1 g'1 cis''!1"""
    assert labels(music) == [
        "clef.C@4", "note.semibrevis@7", "note.semibrevis@8",
        "accid.sharp@11", "note.semibrevis@11",
    ]


def test_converter_writes_a_separate_label(tmp_path, monkeypatch, capsys):
    strips = tmp_path / "strips"
    (strips / "train").mkdir(parents=True)
    original = strips / "train" / "example.json"
    record = {"id": "example", "split": "train", "file": "train/example.png", "tokens": []}
    original.write_text(json.dumps(record), encoding="utf-8")
    ly = tmp_path / "example.ly"
    ly.write_text(chr(92) + 'clef "mensural-c3"' + chr(10) + "music = { c'1 }", encoding="utf-8")
    out = tmp_path / "converted"
    monkeypatch.setattr(sys, "argv", ["convert", str(ly), "--strips-dir", str(strips),
                                      "--out", str(out), "--no-render"])
    convert.main()
    assert json.loads(original.read_text()) == record
    saved = json.loads((strips / "train" / "example.owner.json").read_text())
    assert saved["tokens"] == ["clef.C@4", "note.semibrevis@4"]
    assert (out / "example.ly").read_text() == ly.read_text()
    assert json.loads(capsys.readouterr().out)["strip"] == "example"


@pytest.mark.parametrize("triple", [False, True])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_metre_planner_keeps_its_constraints(seed, triple):
    kinds = ["note"] * 20
    kinds[8] = "rest"
    values, dots, kinds = generator.plan_metre(random.Random(seed), kinds, [8], True, True, triple, True)
    tokens = ["mensur.O" if triple else "mensur.C"]
    for value, dotted in zip(values, dots):
        tokens.append(value + "@4")
        if dotted:
            tokens.append("dot")
    tokens.append("barLine.double")
    assert check_metre.check_metre(tokens) == []
    assert kinds[-1] == "note" and values[-1] == "note.longa"


@pytest.mark.parametrize("seed", [1, 2])
def test_default_style_lines_are_repeatable_and_follow_the_rules(seed):
    first = generator.make_line(random.Random(seed), 20)
    second = generator.make_line(random.Random(seed), 20)
    assert first == second
    assert check_metre.check_metre(first) == []
    assert check_melodies.check(first["meta"])[0] == []


def test_checkers_report_bad_rhythm_and_overlapping_signs():
    assert check_metre.check_metre(["note.semibrevis@4", "dot", "note.brevis@4"])
    log = ("STRIPBEGIN 0" + chr(10) + "EXTENT NoteHead 0 1.5 0 1" + chr(10)
           + "EXTENT NoteHead 0.2 1.7 0 1")
    assert generator.find_collisions(generator.read_extents(log)[0])
    assert not generator.find_collisions([("NoteHead", 0, 1), ("NoteHead", 2, 3)])


def test_combine_sorts_batches_and_refuses_duplicates(tmp_path):
    batches = []
    for name in ("b", "a"):
        folder = tmp_path / name
        (folder / "train").mkdir(parents=True)
        (folder / "train" / f"{name}-0.png").write_bytes(name.encode())
        generator.write_index(folder, [{"id": f"{name}-0", "split": "train",
                                        "file": f"train/{name}-0.png", "tokens": ["note.minima@4"]}], "test")
        batches.append(folder)
    items = combine_strips.combine(tmp_path / "combined", batches)
    assert [item["id"] for item in items] == ["a-0", "b-0"]
    with pytest.raises(SystemExit):
        combine_strips.combine(tmp_path / "duplicate", [batches[0], batches[0]])


def test_automatic_real_labelling_is_disabled_and_changes_nothing(tmp_path, monkeypatch):
    import real_strips
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["real_strips", "--out", str(out)])
    with pytest.raises(SystemExit) as stopped:
        real_strips.main()
    assert stopped.value.code != 0
    assert not out.exists()


def test_lily_only_refuses_real_strips(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["train_ctc", "--lily-only", "--lily-dir", str(tmp_path),
                                      "--real-dir", str(tmp_path)])
    with pytest.raises(SystemExit) as stopped:
        train_ctc.main()
    assert stopped.value.code != 0


@pytest.mark.parametrize("name", ["make_default_strips", "degrade_strips", "check_metre",
                                  "check_melodies", "check_dataset", "combine_strips",
                                  "convert_transcription", "score_ctc"])
def test_commands_show_their_help(name):
    result = subprocess.run([sys.executable, str(ROOT / "tools" / "symbols" / f"{name}.py"), "--help"],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr

"""Maintainer publish and collect, with a fake GitHub and tiny crops."""
from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "exchange"))
sys.path.insert(0, str(ROOT / "src"))

import github_api  # noqa: E402
import publish  # noqa: E402
import sources as source_table  # noqa: E402


def _crop(path: Path, seed: int = 0) -> None:
    im = Image.new("L", (280, 100), 250)
    draw = ImageDraw.Draw(im)
    for i in range(5):
        y = 24 + i * 10
        draw.line([(10, y), (260, y)], fill=10, width=2)
    draw.rectangle((60 + seed, 40, 74 + seed, 52), fill=0)
    im.save(path)


def test_sources_table_finds_a_public_domain_book():
    table = source_table.load_sources(ROOT / "docs" / "SOURCES.md")
    hit = source_table.find_source(table, "Arcadelt")
    assert hit is not None
    assert hit["licence"] == "PDM-1.0"


def test_publish_refuses_unknown_and_writes_open_sources(tmp_path, monkeypatch):
    crops = tmp_path / "crops"
    crops.mkdir()
    _crop(crops / "arcadelt-s01.png", 1)
    _crop(crops / "unknown-s01.png", 2)
    notes = tmp_path / "NOTES.tsv"
    notes.write_text(
        "line_name\tprint\tsource\twhy_chosen\n"
        "arcadelt-s01\tArcadelt\tArcadelt\tclear staff\n"
        "unknown-s01\tUnknown\tNo such book\tshould refuse\n",
        encoding="utf-8",
    )
    commits = []

    def fake_commit(repo, files, message, dry_run=False):
        commits.append((message, dict(files)))

    monkeypatch.setattr(github_api, "commit_files", fake_commit)
    monkeypatch.setattr(publish.github_api, "commit_files", fake_commit)
    monkeypatch.setattr(publish.github_api, "list_dir", lambda repo, path: [])
    monkeypatch.setattr(publish.github_api, "get_raw", lambda repo, path: github_api.README.encode())
    monkeypatch.setattr(publish, "suggestions_for", lambda png: [
        {"cls": "note.semibrevis", "x": 60, "y": 40, "w": 14, "h": 12, "pos": 4}
    ])
    report = publish.publish(crops, notes, dry_run=False)
    assert len(report["published"]) == 1
    assert any("not found" in r["reason"] or "licence" in r["reason"] for r in report["refused"])
    assert commits
    written = commits[-1][1]
    assert any(k.endswith("item.png") for k in written)
    ident = report["published"][0]["id"]
    rec = json.loads(written[f"queue/{ident}/item.json"])
    assert rec["format"] == "lodovico-exchange-item"
    png = written[f"queue/{ident}/item.png"]
    assert hashlib.sha256(png).hexdigest()[:16] == ident


def test_publish_shuffles_before_limit(tmp_path, monkeypatch):
    crops = tmp_path / "crops"
    crops.mkdir()
    notes_lines = ["line_name\tprint\tsource\twhy_chosen"]
    for i, name in enumerate(["aaa", "bbb", "ccc", "ddd"]):
        _crop(crops / f"{name}.png", i)
        notes_lines.append(f"{name}\tArcadelt\tArcadelt\tmix")
    notes = tmp_path / "NOTES.tsv"
    notes.write_text("\n".join(notes_lines) + "\n", encoding="utf-8")
    order = []

    real_shuffle = publish.random.SystemRandom.shuffle

    def tracking_shuffle(self, seq):
        real_shuffle(self, seq)
        order.append([p.stem for p in seq])

    monkeypatch.setattr(publish.random.SystemRandom, "shuffle", tracking_shuffle)
    monkeypatch.setattr(publish, "suggestions_for", lambda png: [])
    report = publish.publish(crops, notes, limit=2, dry_run=True)
    assert order
    assert len(report["published"]) == 2


def test_detailed_source_descriptions_find_the_documented_book():
    table = source_table.load_sources(ROOT / "docs" / "SOURCES.md")
    examples = [
        ("Bayerische Staatsbibliothek, Munich (MDZ); 4 Mus.pr. 95; bsb00071893_scan00009.jpg; "
         "https://www.digitale-sammlungen.de/en/view/bsb00071893", "", "PDM-1.0", "bsb00071893"),
        ("Zentralbibliothek Zürich (e-rara); 3.221; scan.jpg; https://doi.org/10.3931/e-rara-102132",
         "", "PDM-1.0", "e-rara-102132"),
        ("Bayerische Staatsbibliothek, Munich; folio 2r; scan file page.jpg; no item link recorded",
         "Petrucci, Frottole libro primo, Petrucci, Venice, 1504", "PDM-1.0", "bsb00082307"),
        ("Austrian National Library (Österreichische Nationalbibliothek); page 1; https://viewer.onb.ac.at/13219345",
         "", "unknown", "13219345"),
    ]
    for description, printed, licence, identifier in examples:
        hit = source_table.find_source(table, description, printed)
        assert hit is not None
        assert hit["licence"] == licence
        assert identifier in hit["url"]

    # A licence claim in the supplied description must not clear an unknown source.
    unknown = "Unknown library; page 1; PDM-1.0; no item link recorded"
    assert source_table.find_source(table, unknown, "Unknown book, 1504") is None
    assert source_table.find_source(
        table, "Bayerische Staatsbibliothek, Munich; page 1; https://example.org/unknown; PDM-1.0",
        "Petrucci, Frottole libro primo, Petrucci, Venice, 1504") is None
    assert source_table.find_source(
        table, "https://www.digitale-sammlungen.de/view/bsb99999999",
        "Petrucci, Frottole libro primo, Petrucci, Venice, 1504") is None


def test_publish_saves_large_runs_in_smaller_commits(tmp_path, monkeypatch):
    crops = tmp_path / "crops"
    crops.mkdir()
    lines = ["line_name	print	source	why_chosen"]
    for i in range(5):
        _crop(crops / f"staff-{i}.png", i)
        lines.append(f"staff-{i}	Arcadelt	Arcadelt	clear staff")
    notes = tmp_path / "NOTES.tsv"
    notes.write_text("\n".join(lines) + "\n", encoding="utf-8")
    batches = []

    def fake_commit(repo, files, message, dry_run=False):
        batches.append(dict(files))

    monkeypatch.setattr(publish, "BATCH_SIZE", 2)
    monkeypatch.setattr(github_api, "commit_files", fake_commit)
    monkeypatch.setattr(github_api, "list_dir", lambda repo, path: [])
    monkeypatch.setattr(github_api, "get_raw", lambda repo, path: github_api.README.encode())
    monkeypatch.setattr(publish, "suggestions_for", lambda png: [])
    report = publish.publish(crops, notes, dry_run=False)
    assert [len(batch) for batch in batches] == [4, 4, 2]
    expected = {f"queue/{row['id']}/{name}" for row in report["published"]
                for name in ("item.png", "item.json")}
    assert {path for batch in batches for path in batch} == expected

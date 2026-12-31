"""The demo library, and the ÖNB 1597 Gabrieli manifest in particular (recorded; no network)."""
import json
import socket

import pytest

from lodovico import errors as E, library, mei
from lodovico.cli import main
from lodovico.dataset import export
from lodovico.iiif import parse_manifest
from lodovico.importer import import_iiif
from lodovico.project import MEI_FILE, Project

from iiif_mock import FIX, Library, onb_gabrieli

ONB = "https://api.onb.ac.at/iiif/presentation/v3/manifest/13219345"


def test_entries_are_sound():
    ids = [e.id for e in library.entries()]
    assert len(ids) == len(set(ids)) and "gabrieli-1597-cantus-onb" in ids
    from lodovico.model import Rights
    for e in library.entries():
        Rights.model_validate(e.rights)                 # each licence record is valid as recorded
        assert e.manifest.startswith("https://") and 1 <= e.max_pages <= 10
        from lodovico.pagesel import parse_pages
        assert 1 <= len(parse_pages(e.default_pages, 10_000)) <= e.max_pages
    e = library.get("gabrieli-1597-cantus-onb")
    assert e.rights["note"] == "reuse with credit (ÖNB); commercial use unconfirmed"
    assert e.rights["commercial"] is None and e.rights["licence"] == "custom"
    assert library.find_by_manifest("HTTPS://api.onb.ac.at/iiif/presentation/v3/manifest/13219345/") is e
    v = library.get("viadana-1615-cantus-bsb")
    assert v is not None
    assert v.pages == 247 and v.default_pages == "8-9" and v.max_pages == 10
    assert v.rights["licence"] == "PDM-1.0" and v.rights["commercial"] is True
    assert v.manifest == "https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00065876/manifest"
    assert library.find_by_manifest(v.manifest) is v


def test_onb_manifest_parses():
    m = parse_manifest(json.loads((FIX / "onb_gabrieli_1597_v3.json").read_text()), ONB)
    assert m.version == 3 and len(m.canvases) == 74 and m.label == "Sacrae symphoniae"
    assert m.attribution == "Austrian National Library" and m.licence_url is None
    assert m.canvases[31].label == "32" and m.canvases[31].service_id.startswith("https://api.onb.ac.at/iiif/image/v3/")


def test_onb_import_takes_few_pages_with_its_licence(project):
    lib = Library()
    url = onb_gabrieli(lib)
    rep = import_iiif(project, url, fetcher=lib.fetcher())          # no pages given: the entry's two
    assert rep.exit_code == 0 and rep.pages_added == 2, rep.to_dict()
    assert sum("/iiif/image/v3/" in c for c in lib.calls) == 2      # only those two images fetched
    p = Project.open(project.path)
    assert [pg.iiif.canvas_label for pg in p.data.pages] == ["32", "36"]
    r = p.data.sources[0].rights
    assert r.licence == "custom" and r.note == "reuse with credit (ÖNB); commercial use unconfirmed"
    assert r.attribution == "Austrian National Library" and not r.allows_commercial()
    raw = (p.path / MEI_FILE).read_bytes()
    assert mei.schema_errors(raw) == [] and "commercial use unconfirmed".encode() in raw
    # the licence survives a rebuild from MEI
    import shutil
    for b in (p.path / "backups").iterdir():
        shutil.rmtree(b)
    (p.path / "manifest.json").write_text("not json")
    q = Project.open(p.path)
    assert q.report.recovered_from
    assert q.data.sources[0].rights == r


def test_onb_bulk_download_refused(project):
    lib = Library()
    url = onb_gabrieli(lib)
    with pytest.raises(E.BadPageSelection, match="bulk"):
        import_iiif(project, url, pages="1-74", fetcher=lib.fetcher())
    with pytest.raises(E.BadPageSelection, match="at most 10"):
        import_iiif(project, url, pages="20-30", fetcher=lib.fetcher())
    assert not any("/iiif/image/" in c for c in lib.calls)          # refused before any image is fetched
    assert Project.open(project.path).data.pages == []


def test_onb_pages_left_out_of_commercial_datasets(project, tmp_path):
    from lodovico import ops
    lib = Library()
    import_iiif(project, onb_gabrieli(lib), pages="32", fetcher=lib.fetcher())
    p = Project.open(project.path)
    pg = p.data.pages[0]
    ops.add_region(p, pg.id, (1, 1, 20, 20), kind="music")
    with pytest.raises(E.UsageError, match="usable licence") as ei:
        export([Project.open(project.path)], tmp_path / "ds")
    assert "1 page(s) skipped: non-commercial licence" in (ei.value.hint or "")
    rep2 = export([Project.open(project.path)], tmp_path / "ds2", allow_non_commercial=True)
    assert rep2["images"] == 1 and rep2["commercial_safe"] is False


def test_cli_library_list(capsys):
    assert main(["library", "list", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert any(e["manifest"] == ONB and e["max_pages"] == 10 for e in out)
    assert main(["library", "import", "x", "no-such-entry"]) != 0


def _online() -> bool:
    try:
        socket.create_connection(("api.onb.ac.at", 443), timeout=3).close()
        return True
    except OSError:
        return False


@pytest.mark.live
def test_live_onb_one_page(project):
    """Fetches one page, small, from the ÖNB (politely: the ÖNB asks for no bulk downloads)."""
    if not _online():
        pytest.skip("offline")
    rep = import_iiif(project, ONB, pages="32", max_width=1000)
    assert rep.pages_added == 1, rep.to_dict()
    p = Project.open(project.path)
    # the ÖNB image server returns one pixel more than asked for (1001 for 1000)
    assert all(abs(pg.width - 1000) <= 2 for pg in p.data.pages), [(pg.width, pg.height) for pg in p.data.pages]
    assert [pg.iiif.canvas_label for pg in p.data.pages] == ["32"]
    assert p.data.sources[0].rights.note == "reuse with credit (ÖNB); commercial use unconfirmed"

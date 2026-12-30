"""Recognition metrics: counts, emendations kept apart, snapshots."""
from __future__ import annotations

from lodovico import ops
from lodovico.symbols import learn, metrics, profiles
from test_staff_learn import _page_with_staff


def test_counts_keep_emendations_apart(project):
    pg = _page_with_staff(project, project.path)
    accepted = ops.add_region(project, pg.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                              origin="symbols-1", status="suggested", confidence=0.8)
    ops.set_status(project, [accepted.id], "confirmed")
    wrong = ops.add_region(project, pg.id, (70, 90, 16, 12), kind="symbol", cls="note.minima",
                           origin="symbols-1", status="suggested", confidence=0.7)
    ops.update_region(project, wrong.id, cls="note.semibrevis")
    source = ops.add_region(project, pg.id, (100, 90, 16, 12), kind="symbol", cls="note.brevis",
                            origin="symbols-1", status="confirmed", confidence=0.6)
    ops.update_region(project, source.id, intent="emendation", cls="note.longa")
    ops.add_region(project, pg.id, (130, 90, 16, 12), kind="symbol", cls="rest.minima",
                   origin="user-click", status="confirmed")
    rejected = ops.add_region(project, pg.id, (160, 90, 16, 12), kind="symbol", cls="accid.sharp",
                              origin="symbols-1", status="suggested", confidence=0.4)
    ops.remove_regions(project, [rejected.id])

    tallied = metrics.tally_project(project)
    c = tallied["counts"]
    assert c["accepted"] == 1
    assert c["corrected"] == 1
    assert c["emendations"] == 1
    assert c["missed"] == 1
    assert c["rejected"] == 1
    pairs = {(p["from"], p["to"]) for p in tallied["confused"]}
    assert ("note.minima", "note.semibrevis") in pairs
    # The editorial change must not appear as a recognition confusion.
    assert ("note.brevis", "note.longa") not in pairs


def test_snapshot_after_check_and_cli(project, tmp_path):
    pg = _page_with_staff(project, project.path)
    ops.add_region(project, pg.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                   origin="symbols-1", status="confirmed", confidence=0.9)
    learn.set_staff_checked(project, pg.id, 1, True)
    rec = metrics.project_metrics(project)
    assert rec["checked_staves"] == 1
    assert rec["snapshots"] and rec["snapshots"][-1]["reason"] == "page-check"
    stored = metrics.profile_metrics(profiles.BASE_ID)
    assert stored["profile_id"] == profiles.BASE_ID
    from lodovico.cli import main
    assert main(["metrics", str(project.path), "--json"]) == 0
    profiles.create_profile(name="Metric copy")
    assert main(["metrics", "--profile", profiles.BASE_ID, "--json"]) == 0

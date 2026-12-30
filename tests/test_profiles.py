"""Named recognition profiles: base-mensural, branch, blank, rename, reset, delete."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from lodovico import errors as E
from lodovico.project import Project
from lodovico.service import create_app
from lodovico.symbols import learn, profiles
from test_staff_learn import _page_with_staff


def test_base_is_always_there_and_read_only():
    rec = profiles.ensure_base()
    assert rec["id"] == "base-mensural" and rec["read_only"] is True and rec["source_kind"] == "base"
    assert rec["strip_prep"]["space_px"] == 10
    assert rec["vocab"] == "white-mensural"
    listed = profiles.list_profiles()
    assert listed[0]["id"] == profiles.BASE_ID
    with pytest.raises(E.UsageError, match="cannot be renamed"):
        profiles.rename_profile(profiles.BASE_ID, "Something else")
    with pytest.raises(E.UsageError, match="cannot be deleted"):
        profiles.delete_profile(profiles.BASE_ID)
    with pytest.raises(E.UsageError, match="nothing to reset|already the shipped"):
        profiles.reset_profile(profiles.BASE_ID)


def test_branch_rename_keeps_id_and_project_link(project):
    created = profiles.create_profile(name="Italian prints", description="Gardano and friends")
    assert created["id"].startswith("pr-")
    assert created["source_kind"] == "branched" and created["parent_id"] == profiles.BASE_ID
    assert created["read_only"] is False
    profiles.select_profile(project, created["id"])
    assert project.data.profile_id == created["id"]
    renamed = profiles.rename_profile(created["id"], "16th-century Italian prints")
    assert renamed["id"] == created["id"]
    assert renamed["name"] == "16th-century Italian prints"
    # The project still points at the same id after the display name changed.
    assert project.data.profile_id == created["id"]
    assert profiles.resolve_profile_id(project) == created["id"]


def test_names_must_be_unique_and_non_empty():
    profiles.create_profile(name="Augsburg manuscripts")
    with pytest.raises(E.UsageError, match="already called"):
        profiles.create_profile(name="augsburg manuscripts")
    with pytest.raises(E.UsageError, match="Give the profile a name"):
        profiles.create_profile(name="   ")


def test_blank_profile_and_holding_selection(project):
    blank = profiles.create_profile(name="Blank hand", blank=True)
    assert blank["source_kind"] == "blank" and blank["parent_id"] is None
    from lodovico.collation import create_holding
    holding = create_holding(project, "Manuscript", kind="manuscript")
    profiles.select_profile(project, blank["id"], source_id=holding.id)
    opened = Project.open(project.path)
    assert opened.data.holding(holding.id).profile_id == blank["id"]
    assert profiles.resolve_profile_id(opened, holding.id) == blank["id"]
    # The project default stays base-mensural until it is changed.
    assert opened.data.profile_id == profiles.BASE_ID


def test_reset_and_delete_mutable_profile(project):
    created = profiles.create_profile(name="Temp reader")
    folder = profiles.profile_dir(created["id"])
    (folder / "staff-ctc-adapted.onnx").write_bytes(b"fake")
    reset = profiles.reset_profile(created["id"])
    assert reset["id"] == created["id"] and reset["name"] == "Temp reader"
    assert reset["training_log"] == []
    assert not (folder / "staff-ctc-adapted.onnx").exists()
    gone = profiles.delete_profile(created["id"])
    assert gone["deleted"] == created["id"]
    with pytest.raises(E.UsageError, match="no profile"):
        profiles.get_profile(created["id"])


def test_adapt_refuses_base_when_there_is_something_to_learn(project):
    pg = _page_with_staff(project, project.path)
    from lodovico import ops
    ops.add_region(project, pg.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                   origin="symbols-1", status="confirmed", confidence=0.8)
    learn.set_staff_checked(project, pg.id, 1, True)
    with pytest.raises(E.UsageError, match="read-only base-mensural profile"):
        learn.adapt(project, steps=1)


def test_auto_branch_lets_adaptation_leave_base(project):
    pg = _page_with_staff(project, project.path)
    from lodovico import ops
    ops.add_region(project, pg.id, (40, 90, 16, 12), kind="symbol", cls="note.minima",
                   origin="symbols-1", status="confirmed", confidence=0.8)
    learn.set_staff_checked(project, pg.id, 1, True)
    profile = profiles.require_mutable(project, auto_branch=True, branch_name="Auto copy")
    assert profile["id"] != profiles.BASE_ID and profile["read_only"] is False
    assert profiles.resolve_profile_id(project) == profile["id"]
    # Packaged staff-ctc-2 is still the shipped file.
    assert (learn.MODEL_DIR / "staff-ctc-2.onnx").is_file()


def test_cli_and_api_profiles(tmp_path):
    from lodovico.cli import main
    assert main(["profiles", "list", "--json"]) == 0
    assert main(["profiles", "create", "--name", "CLI print", "--json"]) == 0
    rows = profiles.list_profiles()
    created = next(r for r in rows if r["name"] == "CLI print")
    proj = tmp_path / "p"
    Project.create(proj, title="P")
    assert main(["profiles", "use", str(proj), created["id"]]) == 0
    opened = Project.open(proj)
    assert opened.data.profile_id == created["id"]
    assert main(["profiles", "rename", created["id"], "--name", "CLI print renamed"]) == 0
    assert Project.open(proj).data.profile_id == created["id"]

    client = TestClient(create_app("tok"), base_url="http://127.0.0.1", raise_server_exceptions=False)
    h = {"X-Lodovico-Token": "tok"}
    listed = client.get("/api/profiles", headers=h)
    assert listed.status_code == 200 and any(p["id"] == profiles.BASE_ID for p in listed.json()["profiles"])
    made = client.post("/api/profiles", json={"name": "API blank", "blank": True}, headers=h)
    assert made.status_code == 200 and made.json()["source_kind"] == "blank"
    bad = client.patch("/api/profiles/base-mensural", json={"name": "Nope"}, headers=h)
    assert bad.status_code == 400
    metrics = client.get("/api/metrics", headers=h)
    assert metrics.status_code == 200 and "profiles" in metrics.json()
    one = client.get(f"/api/profiles/{created['id']}/metrics", headers=h)
    assert one.status_code == 200 and one.json()["profile_id"] == created["id"]


def test_old_project_and_profile_folder_open_as_base_mensural(project):
    """Work saved before the rename still opens, keeping its copies and history."""
    from lodovico.collation import create_holding
    from lodovico.symbols import metrics

    holding = create_holding(project, "Old print")
    original = profiles.ensure_base()
    copy = profiles.create_profile(name="Older copy")
    store = profiles.profiles_root()

    # Recreate the names used before the shipped profile was renamed.
    old_folder = store / "base"
    (store / profiles.BASE_ID).rename(old_folder)
    old_record = {**original, "id": "base", "name": "Base (shipped readers)",
                  "description": "The shipped general readers, the full white-mensural vocabulary."}
    (old_folder / "profile.json").write_text(json.dumps(old_record), encoding="utf-8")
    (old_folder / "saved-history.txt").write_text("keep me", encoding="utf-8")
    (store / "index.json").write_text(json.dumps({"next": 2, "ids": ["base", copy["id"]]}), encoding="utf-8")
    copy_path = store / copy["id"] / "profile.json"
    copy_record = json.loads(copy_path.read_text(encoding="utf-8"))
    copy_record["parent_id"] = "base"
    copy_path.write_text(json.dumps(copy_record), encoding="utf-8")

    manifest = project.path / "manifest.json"
    saved = json.loads(manifest.read_text(encoding="utf-8"))
    saved["profile_id"] = "base"
    for item in saved["holdings"]:
        if item["id"] == holding.id:
            item["profile_id"] = "base"
    manifest.write_text(json.dumps(saved), encoding="utf-8")

    opened = Project.open(project.path)
    assert opened.data.profile_id == "base-mensural"
    assert opened.data.holding(holding.id).profile_id == "base-mensural"
    assert profiles.resolve_profile_id(opened) == "base-mensural"

    # Both the project and the profile store now use one renamed, protected profile.
    new_folder = profiles.profile_dir("base")
    assert new_folder == store / "base-mensural"
    assert not old_folder.exists()
    assert (new_folder / "saved-history.txt").read_text(encoding="utf-8") == "keep me"
    stored = json.loads((new_folder / "profile.json").read_text(encoding="utf-8"))
    assert stored["id"] == "base-mensural" and stored["read_only"] is True
    assert json.loads((store / "index.json").read_text(encoding="utf-8"))["ids"] == ["base-mensural", copy["id"]]
    assert profiles.get_profile(copy["id"])["parent_id"] == "base-mensural"
    assert json.loads(copy_path.read_text(encoding="utf-8"))["parent_id"] == "base-mensural"
    assert [rec["id"] for rec in profiles.list_profiles()] == ["base-mensural", copy["id"]]
    assert metrics.profile_metrics("base")["profile_id"] == "base-mensural"
    with pytest.raises(E.UsageError, match="cannot be renamed"):
        profiles.rename_profile("base", "Changed")

    client = TestClient(create_app("tok"), base_url="http://127.0.0.1", raise_server_exceptions=False)
    response = client.get("/api/profiles/base", headers={"X-Lodovico-Token": "tok"})
    assert response.status_code == 200 and response.json()["id"] == "base-mensural"

    # Saving an old project records the new name permanently.
    opened.save()
    assert json.loads(manifest.read_text(encoding="utf-8"))["profile_id"] == "base-mensural"

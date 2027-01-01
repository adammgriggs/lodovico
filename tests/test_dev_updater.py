"""TEMPORARY updater: stamp, quiet failure, and CLI check."""
from lodovico import dev_updater


def test_unknown_stamp_counts_as_update(tmp_path, monkeypatch):
    monkeypatch.setattr(dev_updater, "stamp_path", lambda: tmp_path / "missing.txt")
    info = dev_updater.update_available(latest="abc123")
    assert info["current"] == "unknown"
    assert info["available"] is True


def test_offline_check_is_quiet(monkeypatch):
    monkeypatch.setattr(dev_updater, "latest_commit", lambda timeout=8.0: None)
    info = dev_updater.update_available()
    assert info["quiet"] is True
    assert info["available"] is False


def test_matching_stamp_is_up_to_date(tmp_path, monkeypatch):
    stamp = tmp_path / "stamp.txt"
    stamp.write_text("abc123\n", encoding="utf-8")
    monkeypatch.setattr(dev_updater, "stamp_path", lambda: stamp)
    info = dev_updater.update_available(latest="abc123")
    assert info["available"] is False

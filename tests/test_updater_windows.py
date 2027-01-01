"""Windows updater: rename running launchers, restore on failure, clean leftovers."""
from __future__ import annotations

from lodovico import dev_updater


def test_rename_and_restore_windows_scripts(tmp_path, monkeypatch):
    monkeypatch.setattr(dev_updater.sys, "platform", "win32")
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    exe = scripts / "lodovico.exe"
    gui = scripts / "lodovico-gui.exe"
    other = scripts / "pip.exe"
    exe.write_bytes(b"exe")
    gui.write_bytes(b"gui")
    other.write_bytes(b"pip")
    moved = dev_updater.rename_running_scripts(scripts, stamp="123")
    assert not exe.exists()
    assert (scripts / "lodovico.exe.old-123").is_file()
    assert (scripts / "lodovico-gui.exe.old-123").is_file()
    assert other.is_file()
    dev_updater.restore_running_scripts(moved)
    assert exe.is_file()
    assert gui.is_file()
    assert not (scripts / "lodovico.exe.old-123").exists()


def test_cleanup_old_scripts(tmp_path):
    leftover = tmp_path / "lodovico.exe.old-99"
    leftover.write_bytes(b"old")
    keep = tmp_path / "lodovico.exe"
    keep.write_bytes(b"new")
    dev_updater.cleanup_old_scripts(tmp_path)
    assert not leftover.exists()
    assert keep.is_file()


def test_rename_is_a_no_op_off_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(dev_updater.sys, "platform", "linux")
    exe = tmp_path / "lodovico.exe"
    exe.write_bytes(b"exe")
    assert dev_updater.rename_running_scripts(tmp_path) == []
    assert exe.is_file()

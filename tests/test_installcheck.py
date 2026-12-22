"""The install check reports problems. It does not crash on them."""

from __future__ import annotations

import json

import pytest

from lodovico.installcheck import (
    Item,
    check_console_script,
    check_files,
    check_libraries,
    check_notes,
    check_python,
    format_report,
    main,
    one_line,
    run_checks,
)


def _write(root, relative: str, size: int) -> None:
    path = root.joinpath(*relative.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _complete(tmp_path):
    from lodovico.installcheck import PACKAGED_FILES
    for relative, minimum, _label in PACKAGED_FILES:
        _write(tmp_path, relative, minimum)
    return tmp_path


def test_python_version_gate():
    assert check_python((3, 11, 0)).status == "ok"
    assert check_python((3, 14, 1)).status == "ok"
    old = check_python((3, 10, 9))
    assert old.status == "fail"
    assert "3.11" in old.detail
    assert "\n" not in old.detail


def test_library_failure_is_a_line_not_a_crash():
    def importer(name):
        if name == "cv2":
            raise OSError("DLL load failed: " + ("no " * 500))
        return object()

    items = check_libraries(importer)
    failed = [item for item in items if item.status == "fail"]
    assert [item.name for item in failed] == ["OpenCV (page images)"]
    assert "\n" not in failed[0].detail
    assert len(failed[0].detail) <= 180
    assert all(item.status == "ok" for item in items if item.name != "OpenCV (page images)")


def test_missing_and_tiny_packaged_files(tmp_path):
    root = _complete(tmp_path)
    assert all(item.status == "ok" for item in check_files(root))

    model = root / "symbols" / "models" / "symbols-1.onnx"
    model.write_bytes(b"nope")
    tiny = [item for item in check_files(root) if item.name == "symbol model"]
    assert tiny[0].status == "fail"
    assert "too small" in tiny[0].detail

    model.unlink()
    missing = [item for item in check_files(root) if item.name == "symbol model"]
    assert missing[0].status == "fail"
    assert "Missing" in missing[0].detail


def test_unreadable_root_does_not_raise(tmp_path):
    missing = tmp_path / "no-such-folder"
    items = check_files(missing)
    assert len(items) == 1
    assert items[0].status == "fail"


def test_console_script_and_windows_notes(tmp_path):
    folder = tmp_path / "Scripts"
    folder.mkdir()
    python = folder / "python.exe"
    python.write_text("", encoding="utf-8")
    assert check_console_script(str(python)).status == "warn"
    (folder / "lodovico.exe").write_text("", encoding="utf-8")
    found = check_console_script(str(python))
    assert found.status == "ok"
    assert "lodovico.exe" in found.detail

    notes = check_notes(
        executable=r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\python.exe",
        prefix="C:\\Python",
        base_prefix="C:\\Python",
        platform_name="win32",
        root=Path_long(),
    )
    names = {item.name for item in notes}
    assert "Windows Python" in names
    assert "Virtual environment" in names
    assert all(item.status == "warn" for item in notes)


def Path_long():
    from pathlib import Path
    return Path("C:\\" + ("folder\\" * 40) + "lodovico")


def test_notes_silent_in_a_normal_venv():
    notes = check_notes(
        executable=r"C:\Lodovico\lodovico-env\Scripts\python.exe",
        prefix=r"C:\Lodovico\lodovico-env",
        base_prefix=r"C:\Python311",
        platform_name="win32",
        root=__import__("pathlib").Path(r"C:\Lodovico\lodovico-env\Lib\site-packages\lodovico"),
    )
    assert notes == []


def test_report_marks_failure_and_survives_messy_text():
    messy = Item("symbol model", "fail", "line one\nline two\t" + ("x" * 500))
    text = format_report([Item("Python", "ok", "fine"), messy])
    assert "FAIL" in text
    assert "Install check failed (1 problem)." in text
    assert "line one line two" in text
    assert "\nline two" not in text
    assert one_line(messy.detail) in text


def test_main_json_and_usage(capsys, monkeypatch, tmp_path):
    root = _complete(tmp_path)

    def checks():
        return [Item("Python", "ok", "fine"), *check_files(root)]

    monkeypatch.setattr("lodovico.installcheck.run_checks", checks)
    assert main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["items"][0]["name"] == "Python"

    assert main(["--nope"]) == 2
    err = capsys.readouterr().err
    assert "no arguments" in err


def test_main_returns_failure(capsys, monkeypatch):
    monkeypatch.setattr(
        "lodovico.installcheck.run_checks",
        lambda: [Item("symbol model", "fail", "Missing symbol model.")],
    )
    assert main([]) == 1
    assert "Install check failed" in capsys.readouterr().out


def test_run_checks_on_a_complete_tree_ignores_nothing(monkeypatch, tmp_path):
    root = _complete(tmp_path)
    monkeypatch.setattr("lodovico.installcheck.check_python", lambda version_info=None: Item(
        "Python", "ok", "fine"))
    monkeypatch.setattr("lodovico.installcheck.check_libraries", lambda import_module=None: [
        Item("Pillow (images)", "ok", "loaded")])
    monkeypatch.setattr("lodovico.installcheck.check_console_script", lambda executable=None: Item(
        "lodovico command", "ok", "present"))
    monkeypatch.setattr("lodovico.installcheck.check_notes", lambda **kwargs: [])
    items = run_checks(root=root)
    assert all(item.status == "ok" for item in items)


def test_cli_command(monkeypatch, capsys):
    """The `lodovico install-check` command uses the same check."""
    from lodovico import cli

    monkeypatch.setattr("lodovico.installcheck.run_checks", lambda: [Item("Python", "ok", "fine")])
    code = cli.main(["install-check", "--json"])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_detail_never_grows_without_bound():
    assert len(one_line("a\r\nb\t" + "c" * 1000)) <= 180


@pytest.mark.parametrize("status", ["ok", "warn", "fail"])
def test_format_knows_every_status(status):
    text = format_report([Item("piece", status, "detail")])
    assert "piece" in text
    assert "detail" in text


def test_onnxruntime_missing_is_a_note_not_a_failure():
    def importer(name):
        if name == "onnxruntime":
            raise ImportError("no wheel for this Python")
        return object()

    items = check_libraries(importer)
    assert all(item.status != "fail" for item in items)
    assert [i.status for i in items if "ONNX" in i.name] == ["warn"]

"""Check that this copy of Lodovico installed properly.

Used by `lodovico install-check` and by `python -m lodovico.installcheck`.
It must not hang or crash: a missing library or a missing file is a
plain failure, not a traceback.
"""

from __future__ import annotations

import importlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

# (path inside the lodovico package, smallest sensible size in bytes, plain name)
PACKAGED_FILES: tuple[tuple[str, int, str], ...] = (
    ("schema/mei-all-5.1.rng", 1_000, "MEI schema"),
    ("schema/MEI-LICENSE.txt", 100, "MEI licence note"),
    ("symbols/models/symbols-1.onnx", 100_000, "symbol model"),
    ("symbols/models/symbols-1.json", 100, "symbol model description"),
    ("symbols/models/staff-ctc-1.onnx", 50_000, "staff reader"),
    ("symbols/models/staff-ctc-1.json", 100, "staff reader description"),
    ("web/static/index.html", 50, "screens page"),
    ("web/static/app.js", 1_000, "screens program"),
    ("web/static/app.css", 100, "screens styling"),
)

# (import name, name a person would recognise)
LIBRARIES: tuple[tuple[str, str], ...] = (
    ("PIL", "Pillow (images)"),
    ("numpy", "NumPy"),
    ("pypdfium2", "PDFium (PDF pages)"),
    ("lxml", "lxml (MEI)"),
    ("pydantic", "pydantic"),
    ("cv2", "OpenCV (page images)"),
    ("scipy", "SciPy"),
    ("onnxruntime", "ONNX Runtime (the symbol model)"),
    ("fastapi", "FastAPI (the screens)"),
    ("uvicorn", "Uvicorn (the screens)"),
    ("httpx", "HTTPX"),
    ("websockets", "websockets"),
)

# Libraries Lodovico can do without: the symbol model then runs on its own NumPy runner.
OPTIONAL_LIBRARIES = {"onnxruntime"}

MIN_PYTHON = (3, 11)
_DETAIL_LIMIT = 180


@dataclass(frozen=True)
class Item:
    name: str
    status: str  # "ok", "warn", or "fail"
    detail: str

    def to_dict(self) -> dict:
        return {"name": self.name, "status": self.status, "detail": self.detail}


def package_root() -> Path:
    return Path(__file__).resolve().parent


def one_line(text: object, limit: int = _DETAIL_LIMIT) -> str:
    """A single short line. Newlines and huge messages cannot break the report."""
    cleaned = " ".join(str(text).split())
    if len(cleaned) > limit:
        return cleaned[: limit - 1] + "…"
    return cleaned


def check_python(version_info: tuple[int, ...] | None = None) -> Item:
    version = version_info if version_info is not None else sys.version_info
    shown = ".".join(str(n) for n in version[:3])
    if version[:2] >= MIN_PYTHON:
        return Item("Python", "ok", f"Python {shown} (3.11 or newer is required).")
    return Item(
        "Python",
        "fail",
        f"Python {shown} is too old. Lodovico needs Python 3.11 or newer. "
        "On Windows use the python.org installer and tick \"Add python.exe to PATH\". "
        "On a Mac, install Python 3.11 or newer from python.org or Homebrew, "
        "then check `python3 --version` before creating the virtual environment.",
    )


def check_libraries(import_module=importlib.import_module) -> list[Item]:
    items: list[Item] = []
    for module_name, label in LIBRARIES:
        try:
            import_module(module_name)
        except Exception as exc:  # noqa: BLE001 - a broken library must not crash the check
            if module_name in OPTIONAL_LIBRARIES:
                items.append(Item(label, "warn", one_line(
                    f"{label} is not available ({type(exc).__name__}). That is fine: Lodovico "
                    "uses its own built-in reader for the symbol model, which gives the same "
                    "results a little more slowly. This is normal on the very newest Python.")))
                continue
            items.append(Item(
                label,
                "fail",
                one_line(
                    f"Could not load {label}. Install Lodovico again from the folder "
                    f"that contains pyproject.toml (`pip install .`). "
                    f"({type(exc).__name__}: {exc})"
                ),
            ))
        else:
            items.append(Item(label, "ok", f"{label} loaded."))
    return items


def check_files(root: Path | None = None) -> list[Item]:
    base = root if root is not None else package_root()
    try:
        base = base.resolve()
        exists = base.is_dir()
    except OSError as exc:
        return [Item("Lodovico files", "fail", one_line(
            f"Lodovico's own folder could not be read ({type(exc).__name__}: {exc})."
        ))]
    if not exists:
        return [Item("Lodovico files", "fail",
                     "Lodovico's own folder is missing. Install it again from the "
                     "folder that contains pyproject.toml (`pip install .`).")]
    items: list[Item] = []
    for relative, minimum, label in PACKAGED_FILES:
        # Paths are our own relative names, never caller-controlled traversal.
        path = base.joinpath(*relative.split("/"))
        try:
            size = path.stat().st_size if path.is_file() else -1
        except OSError as exc:
            items.append(Item(label, "fail", one_line(
                f"Could not read {relative} ({type(exc).__name__}: {exc})."
            )))
            continue
        if size < 0:
            items.append(Item(label, "fail",
                              f"Missing {label} ({relative}). A normal install copies "
                              "this file in. Install again with `pip install .` from "
                              "the folder that contains pyproject.toml, not from a copy "
                              "that left this file out."))
        elif size < minimum:
            items.append(Item(label, "fail",
                              f"{label} ({relative}) is far too small ({size} bytes). "
                              "The install looks incomplete. Install again with `pip install .`."))
        else:
            items.append(Item(label, "ok", f"{label} is present ({size} bytes)."))
    return items


def check_symbol_model() -> Item:
    """Load the packaged symbol model and run it once on a blank strip."""
    label = "Symbol model runs"
    try:
        import numpy as np
        from .symbols import detector
        sess, _card = detector.load()
        hm, _wh, _off = sess.run(None, {"strip": detector.prepare(np.full((100, 64), 255, np.uint8))})
        if not np.all(np.isfinite(hm)):
            return Item(label, "fail", "The symbol model gave unusable output. Install Lodovico again.")
        from .symbols.runner import runtime_name
        kind = "built-in NumPy reader" if runtime_name(sess) == "numpy" else "ONNX Runtime"
        return Item(label, "ok", f"The symbol model ran a test strip ({kind}).")
    except Exception as exc:  # noqa: BLE001 - report, never crash
        return Item(label, "fail", one_line(
            f"The symbol model could not run ({type(exc).__name__}: {exc}). "
            "Install Lodovico again from the folder that contains pyproject.toml (`pip install .`)."))


def check_staff_reader() -> Item:
    """Load the whole-staff reader and run it once on a blank strip."""
    label = "Staff reader runs"
    try:
        import numpy as np
        from .symbols.ctc import load, prepare_strip
        sess, _card = load()
        logits = sess.run(None, {"strip": prepare_strip(np.full((100, 64), 255, np.uint8))})[0]
        if not np.all(np.isfinite(logits)):
            return Item(label, "fail", "The staff reader gave unusable output. Install Lodovico again.")
        from .symbols.runner import runtime_name
        kind = "built-in NumPy reader" if runtime_name(sess) == "numpy" else "ONNX Runtime"
        return Item(label, "ok", f"The staff reader ran a test strip ({kind}).")
    except Exception as exc:  # noqa: BLE001 - report, never crash
        return Item(label, "fail", one_line(
            f"The staff reader could not run ({type(exc).__name__}: {exc}). "
            "Install Lodovico again from the folder that contains pyproject.toml (`pip install .`)."))


def check_console_script(executable: str | None = None) -> Item:
    """The `lodovico` command should sit next to the Python that is running."""
    exe = Path(executable or sys.executable)
    folder = exe.parent
    names = ("lodovico.exe", "lodovico.cmd", "lodovico")
    try:
        for name in names:
            candidate = folder / name
            if candidate.is_file():
                return Item("lodovico command", "ok", f"The lodovico command is {candidate}.")
    except OSError as exc:
        return Item("lodovico command", "warn", one_line(
            f"Could not look for the lodovico command ({type(exc).__name__}: {exc}). "
            "You can still run `python -m lodovico`."
        ))
    return Item(
        "lodovico command",
        "warn",
        "The lodovico command is not next to this Python. If you just installed, "
        "activate the virtual environment (Windows: .\\lodovico-env\\Scripts\\Activate.ps1, "
        "Mac: source lodovico-env/bin/activate) and open a new terminal. "
        "You can also run `python -m lodovico`.",
    )


def check_notes(*, executable: str | None = None, prefix: str | None = None,
                base_prefix: str | None = None, platform_name: str | None = None,
                root: Path | None = None) -> list[Item]:
    """Warnings only. They do not fail the check."""
    notes: list[Item] = []
    exe = executable if executable is not None else sys.executable
    plat = platform_name if platform_name is not None else sys.platform
    if plat == "win32" and "WindowsApps" in exe.replace("\\", "/"):
        notes.append(Item(
            "Windows Python",
            "warn",
            "This Python looks like the Microsoft Store shortcut. Install Python "
            "from python.org, tick \"Add python.exe to PATH\", and make the new "
            "virtual environment with `py -3.11 -m venv lodovico-env`.",
        ))
    pre = prefix if prefix is not None else sys.prefix
    base = base_prefix if base_prefix is not None else sys.base_prefix
    if pre == base:
        notes.append(Item(
            "Virtual environment",
            "warn",
            "Lodovico is not running inside a virtual environment. It will work, "
            "but a private environment keeps it from mixing with other programs. "
            "The README explains how to make one.",
        ))
    folder = root if root is not None else package_root()
    try:
        length = len(str(folder))
    except OSError:
        length = 0
    if plat == "win32" and length > 180:
        notes.append(Item(
            "Windows path length",
            "warn",
            "Lodovico is installed in a very long folder path. If a library then "
            "fails to load, move the project to a shorter path such as "
            "C:\\Lodovico and install again.",
        ))
    return notes


def run_checks(*, root: Path | None = None, import_module=importlib.import_module) -> list[Item]:
    items = [check_python(), *check_libraries(import_module), *check_files(root)]
    if root is None:
        items.append(check_symbol_model())
        items.append(check_staff_reader())
    items += [check_console_script(), *check_notes(root=root)]
    return items


def ok(items: list[Item]) -> bool:
    return not any(item.status == "fail" for item in items)


def format_report(items: list[Item]) -> str:
    import platform
    lines = [
        "Lodovico install check",
        one_line(f"Python {platform.python_version()} on {platform.system()} ({platform.machine()})."),
        "",
    ]
    for item in items:
        label = {"ok": "OK  ", "warn": "NOTE", "fail": "FAIL"}.get(item.status, "????")
        lines.append(f"{label}  {one_line(item.name)}")
        lines.append(f"      {one_line(item.detail)}")
    lines.append("")
    if ok(items):
        lines.append("Install check passed.")
    else:
        failed = sum(1 for item in items if item.status == "fail")
        lines.append(f"Install check failed ({failed} problem{'s' if failed != 1 else ''}).")
    return "\n".join(lines)


def report_dict(items: list[Item]) -> dict:
    import platform
    return {
        "ok": ok(items),
        "python": platform.python_version(),
        "platform": one_line(platform.platform()),
        "items": [item.to_dict() for item in items],
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in args
    unknown = [arg for arg in args if arg != "--json"]
    if unknown:
        print("Error: install-check takes no arguments except --json.", file=sys.stderr)
        print("       Run `lodovico install-check` or `python -m lodovico.installcheck`.", file=sys.stderr)
        return 2
    try:
        items = run_checks()
    except Exception as exc:  # noqa: BLE001 - the check itself must not crash
        print(f"Error: the install check could not finish ({type(exc).__name__}).", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(report_dict(items), indent=2, ensure_ascii=False))
    else:
        print(format_report(items))
    return 0 if ok(items) else 1


if __name__ == "__main__":
    sys.exit(main())

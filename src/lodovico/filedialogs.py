"""Native file dialogs opened by the local Lodovico service.

A browser cannot give the screens a real folder path. The service therefore
opens the operating system's own dialogs with tkinter, which is part of
Python. The dialog is made topmost so it is not hidden behind the browser.

When tkinter is missing (some headless Linux installs), the route says so
plainly and the screens keep a typed-path fallback.
"""
from __future__ import annotations


class DialogUnavailable(Exception):
    """tkinter is not available on this computer."""


def _root():
    try:
        import tkinter as tk
    except ImportError as e:
        raise DialogUnavailable("This computer cannot open a file dialog.") from e
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    root.lift()
    root.focus_force()
    return root


def ask_open_file(title: str = "Open", filetypes: list[tuple[str, str]] | None = None) -> str | None:
    from tkinter import filedialog
    root = _root()
    try:
        path = filedialog.askopenfilename(parent=root, title=title, filetypes=filetypes or [("All files", "*.*")])
    finally:
        root.destroy()
    return path or None


def ask_open_files(title: str = "Choose files", filetypes: list[tuple[str, str]] | None = None) -> list[str]:
    from tkinter import filedialog
    root = _root()
    try:
        paths = filedialog.askopenfilenames(parent=root, title=title, filetypes=filetypes or [("All files", "*.*")])
    finally:
        root.destroy()
    return [p for p in paths if p]


def ask_folder(title: str = "Choose a folder") -> str | None:
    from tkinter import filedialog
    root = _root()
    try:
        path = filedialog.askdirectory(parent=root, title=title, mustexist=False)
    finally:
        root.destroy()
    return path or None


def ask_save_as(title: str = "Save as", defaultextension: str = "", filetypes: list[tuple[str, str]] | None = None) -> str | None:
    from tkinter import filedialog
    root = _root()
    try:
        path = filedialog.asksaveasfilename(
            parent=root, title=title, defaultextension=defaultextension,
            filetypes=filetypes or [("All files", "*.*")],
        )
    finally:
        root.destroy()
    return path or None

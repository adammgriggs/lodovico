"""Identify files by their content, never by the file name ending."""

from __future__ import annotations

import os
from pathlib import Path

from .errors import DamagedFile, InputRejected, TooLarge, UnsupportedFile
from .limits import Limits

PNG, JPEG, TIFF, PDF = "png", "jpeg", "tiff", "pdf"
SUPPORTED = (PNG, JPEG, TIFF, PDF)

_OTHER_SIGNATURES = [
    (b"GIF87a", "a GIF image"), (b"GIF89a", "a GIF image"), (b"BM", "a BMP image"),
    (b"PK\x03\x04", "a ZIP archive (or a Word/Office file)"), (b"\x1f\x8b", "a gzip archive"),
    (b"7z\xbc\xaf\x27\x1c", "a 7-Zip archive"), (b"Rar!", "a RAR archive"),
    (b"\x00\x00\x00\x0cjP  ", "a JPEG 2000 image"), (b"\xff\x4f\xff\x51", "a JPEG 2000 image"),
    (b"8BPS", "a Photoshop file"), (b"\x7fELF", "a program file"), (b"MZ", "a Windows program file"),
    (b"<?xml", "an XML or text file"), (b"\xef\xbb\xbf", "a text file"),
]


def detect_bytes(head: bytes) -> str | None:
    """Return the format of a file from its first bytes, or None if unknown."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if head.startswith(b"\xff\xd8\xff"):
        return JPEG
    if head[:4] in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        return TIFF
    # PDF readers accept the header anywhere in the first 1024 bytes.
    if b"%PDF-" in head[:1024]:
        return PDF
    return None


def describe_unknown(head: bytes) -> str:
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "a WebP image"
    if len(head) >= 12 and head[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypavif"):
        return "a HEIC/AVIF image"
    for sig, name in _OTHER_SIGNATURES:
        if head.startswith(sig):
            return name
    stripped = head.lstrip()
    if stripped[:1] in (b"<", b"{", b"["):
        return "a text file"
    return "a file Lodovico does not recognise"


def check_file(path: str | os.PathLike, limits: Limits) -> tuple[str, int]:
    """Check that ``path`` is a readable, supported, not-too-large file.

    Returns ``(format, size_in_bytes)``. Raises a plain-language error otherwise.
    """
    from .fsio import check_path_text
    check_path_text(path, "file")
    p = Path(path)
    name = p.name
    try:
        st = p.stat()
    except FileNotFoundError:
        raise InputRejected(f"The file '{name}' could not be found.",
                            "Check the name and the folder.") from None
    except PermissionError as e:
        raise InputRejected(f"Lodovico is not allowed to read '{name}'.",
                            "Check the file's permissions.", detail=repr(e)) from None
    except OSError as e:
        raise InputRejected(f"The file '{name}' could not be read.", detail=repr(e)) from None
    import stat as _stat
    if _stat.S_ISDIR(st.st_mode):
        raise InputRejected(f"'{name}' is a folder, not a file.",
                            "Choose the image or PDF files inside it.")
    if not _stat.S_ISREG(st.st_mode):
        raise InputRejected(f"'{name}' is not an ordinary file (it may be a device or a pipe).")
    size = st.st_size
    if size == 0:
        raise DamagedFile(f"The file '{name}' is empty (0 bytes).",
                          "It may not have finished downloading or copying.")
    if size > limits.max_file_bytes:
        raise TooLarge(f"The file '{name}' is too large ({size / 1024**3:.1f} GB). "
                       f"The limit is {limits.max_file_bytes / 1024**3:.1f} GB.",
                       "Split the file into smaller parts, or raise the limit in the settings.")
    try:
        with open(p, "rb") as f:
            head = f.read(1024)
    except PermissionError as e:
        raise InputRejected(f"Lodovico is not allowed to read '{name}'.",
                            "Check the file's permissions.", detail=repr(e)) from None
    except OSError as e:
        raise InputRejected(f"The file '{name}' could not be read.", detail=repr(e)) from None
    fmt = detect_bytes(head)
    if fmt is None:
        what = describe_unknown(head)
        raise UnsupportedFile(
            f"'{name}' is {what}, not an image or PDF Lodovico can open.",
            "Lodovico opens PNG, JPEG and TIFF images and PDF files. "
            "The file name ending does not matter; the contents do.")
    return fmt, size

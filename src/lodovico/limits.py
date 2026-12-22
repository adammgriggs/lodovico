"""Safety limits for everything that comes in.

The defaults are generous for real scans (a large choirbook opening at 600 dpi
is around 150 million pixels) while stopping decompression bombs.
Each limit can be changed with an environment variable, mainly for testing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        v = int(raw)
    except ValueError:
        return default
    return v if v > 0 else default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        v = float(raw)
    except ValueError:
        return default
    return v if v > 0 else default


@dataclass(frozen=True)
class Limits:
    max_file_bytes: int = 2 * 1024**3          # 2 GiB per input file
    max_pixels: int = 250_000_000              # per page (about 18,000 x 14,000)
    max_side: int = 60_000                     # longest side of any page, in pixels
    max_pages: int = 5_000                     # pages in one PDF or TIFF
    max_import_pages: int = 2_000              # pages imported in one go
    pdf_dpi_default: int = 300
    pdf_dpi_max: int = 1200
    worker_timeout_s: float = 600.0            # whole decode job
    worker_page_timeout_s: float = 120.0       # added per page to the job budget
    worker_memory_bytes: int = 6 * 1024**3     # address-space cap for helper processes
    max_project_json_bytes: int = 64 * 1024**2
    max_mei_bytes: int = 256 * 1024**2
    max_regions_per_page: int = 2_000
    max_label_chars: int = 200
    max_archive_bytes: int = 20 * 1024**3      # uncompressed size of a project archive
    max_archive_upload_bytes: int = 4 * 1024**3   # the largest .lodovico file the screens accept
    max_archive_members: int = 100_000
    max_archive_ratio: int = 200               # compression ratio that suggests a zip bomb

    @classmethod
    def from_env(cls) -> "Limits":
        d = cls()
        return replace(
            d,
            max_file_bytes=_env_int("LODOVICO_MAX_FILE_BYTES", d.max_file_bytes),
            max_archive_bytes=_env_int("LODOVICO_MAX_ARCHIVE_BYTES", d.max_archive_bytes),
            max_archive_upload_bytes=_env_int("LODOVICO_MAX_ARCHIVE_UPLOAD_BYTES", d.max_archive_upload_bytes),
            max_pixels=_env_int("LODOVICO_MAX_PIXELS", d.max_pixels),
            max_side=_env_int("LODOVICO_MAX_SIDE", d.max_side),
            max_pages=_env_int("LODOVICO_MAX_PAGES", d.max_pages),
            max_import_pages=_env_int("LODOVICO_MAX_IMPORT_PAGES", d.max_import_pages),
            worker_timeout_s=_env_float("LODOVICO_WORKER_TIMEOUT", d.worker_timeout_s),
            worker_page_timeout_s=_env_float("LODOVICO_PAGE_TIMEOUT", d.worker_page_timeout_s),
            worker_memory_bytes=_env_int("LODOVICO_WORKER_MEMORY", d.worker_memory_bytes),
        )

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict) -> "Limits":
        fields = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**fields)

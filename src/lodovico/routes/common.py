"""Shared names for the local web service routes.

These are the short id patterns and the HTTP status codes that match
Lodovico's own error kinds.
"""

from __future__ import annotations

import re

from .. import errors as E
from ..symbols.profiles import PROFILE_ID_RE

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
COOKIE = "lodovico_session"
MAX_JSON_BODY = 1024 * 1024
STATUS = {E.ExitCode.USAGE: 400, E.ExitCode.BAD_INPUT: 422, E.ExitCode.PROJECT_PROBLEM: 404,
          E.ExitCode.BUSY: 409, E.ExitCode.PARTIAL: 207, E.ExitCode.STORAGE: 507,
          E.ExitCode.LIMIT: 413, E.ExitCode.INTERRUPTED: 499}
HANDLE_RE = re.compile(r"^[0-9a-f]{12}$")
PAGE_RE = re.compile(r"^p-\d{4,9}$")
REGION_RE = re.compile(r"^r-\d{4,9}$")
BOOK_RE = re.compile(r"^bk-\d{4,9}$")
PIECE_RE = re.compile(r"^pc-\d{4,9}$")
HOLDING_RE = re.compile(r"^so-\d{4,9}$")
TILEKEY_RE = re.compile(r"^p-\d{4,9}-[0-9a-f]{16}$")
PROFILE_RE = PROFILE_ID_RE
SYLLABLE_RE = re.compile(r"^sy-\d{4,9}$")
UPLOAD_RE = re.compile(r"^[0-9a-f]{16}$")

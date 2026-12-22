"""A careful HTTP client for fetching from libraries (IIIF).

* Only http and https, also after redirects (followed by hand, at most 5).
* Strict timeouts, and retries with growing waits for temporary failures
  (connection problems, 429 "too many requests", 5xx server errors).
* Size limits enforced while downloading, not just from the headers.
* Content types checked: a web page where JSON or an image was expected is
  refused (usually a sign-in page).
* Can be cancelled between attempts and between chunks.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx

from . import __version__
from . import errors as E

log = logging.getLogger("lodovico.net")

RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}
REDIRECT_STATUS = {301, 302, 303, 307, 308}


class NetworkError(E.LodovicoError):
    exit_code = E.ExitCode.BAD_INPUT


class AuthRequired(NetworkError):
    pass


class NotFoundOnline(NetworkError):
    pass


@dataclass
class Fetched:
    url: str              # the URL asked for
    final_url: str        # after redirects
    content: bytes
    content_type: str     # lower-case media type without parameters
    status: int


def check_url(url: str) -> str:
    """Validate a URL typed or pasted by a person (or found in a manifest)."""
    if not isinstance(url, str):
        raise NetworkError("The link must be text.")
    u = url.strip()
    if not u:
        raise NetworkError("The link is empty.")
    if len(u) > 4096:
        raise NetworkError("The link is far too long.")
    if re.search(r"[\x00-\x20\x7f]", u):
        raise NetworkError("The link contains spaces or control characters.",
                           "Copy the link again from the library's viewer.")
    try:
        parts = urlsplit(u)
    except ValueError:
        raise NetworkError("That is not a valid web link.") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise NetworkError(f"Only web links (http or https) can be used, not '{parts.scheme or 'none'}:'.",
                           "Paste a link that starts with https://")
    if not parts.hostname:
        raise NetworkError("The link has no web address (host name).")
    if parts.username or parts.password:
        raise NetworkError("Links containing a user name or password are not accepted.",
                           "Remove the 'name:password@' part of the link.")
    return u


def _media_type(value: str | None) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def _retry_after(resp: httpx.Response, cap: float) -> float | None:
    v = resp.headers.get("retry-after")
    if not v:
        return None
    try:
        return min(cap, max(0.0, float(v)))
    except ValueError:
        try:
            dt = parsedate_to_datetime(v)
            return min(cap, max(0.0, dt.timestamp() - time.time()))
        except (TypeError, ValueError):
            return None


class Fetcher:
    def __init__(self, *, connect_timeout: float = 10.0, read_timeout: float = 30.0, total_timeout: float = 300.0,
                 retries: int = 3, backoff: float = 0.5, max_redirects: int = 5, retry_after_cap: float = 30.0,
                 transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep,
                 cancel: threading.Event | None = None):
        self.timeout = httpx.Timeout(connect=connect_timeout, read=read_timeout, write=read_timeout,
                                     pool=connect_timeout)
        self.total_timeout = total_timeout
        self.retries = retries
        self.backoff = backoff
        self.max_redirects = max_redirects
        self.retry_after_cap = retry_after_cap
        self.sleep = sleep
        self.cancel = cancel
        self.client = httpx.Client(timeout=self.timeout, follow_redirects=False, transport=transport,
                                   headers={"User-Agent": f"Lodovico/{__version__} (IIIF import)"},
                                   trust_env=True)

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "Fetcher":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _check_cancel(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            from .worker import Cancelled
            raise Cancelled("The download was cancelled.")

    def _wait(self, attempt: int, resp: httpx.Response | None) -> None:
        delay = self.backoff * (2 ** attempt) * (0.75 + random.random() * 0.5)
        if resp is not None:
            ra = _retry_after(resp, self.retry_after_cap)
            if ra is not None:
                delay = max(delay, ra)
        end = time.monotonic() + delay
        while True:
            self._check_cancel()
            left = end - time.monotonic()
            if left <= 0:
                return
            self.sleep(min(left, 0.25))

    def get(self, url: str, *, max_bytes: int, what: str, accept: str = "*/*",
            allowed_types: tuple[str, ...] | None = None) -> Fetched:
        """GET ``url`` with redirects, retries, size and type checks.

        ``what`` names the thing for messages, e.g. "the IIIF manifest".
        ``allowed_types``: media types accepted; others raise a plain error.
        """
        start = time.monotonic()
        original = check_url(url)
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            self._check_cancel()
            if time.monotonic() - start > self.total_timeout:
                break
            current = original
            resp = None
            try:
                for _hop in range(self.max_redirects + 1):
                    req = self.client.build_request("GET", current, headers={"Accept": accept})
                    resp = self.client.send(req, stream=True)
                    if resp.status_code in REDIRECT_STATUS:
                        loc = resp.headers.get("location")
                        resp.close()
                        if not loc:
                            raise NetworkError(f"The server redirected {what} without saying where to.")
                        nxt = urljoin(current, loc)
                        if urlsplit(nxt).scheme.lower() not in ("http", "https"):
                            raise NetworkError(f"The server tried to redirect {what} to a non-web address, "
                                               "which Lodovico refuses for safety.")
                        current = check_url(nxt)
                        continue
                    break
                else:
                    resp.close()
                    raise NetworkError(f"The server redirected {what} too many times.",
                                       "The link may be out of date. Try copying it again.")
                status = resp.status_code
                if status in RETRY_STATUS and attempt < self.retries:
                    resp.close()
                    log.info("retrying %s after HTTP %s", current, status)
                    self._wait(attempt, resp)
                    continue
                if status in (401, 403):
                    resp.close()
                    raise AuthRequired(
                        f"The library's server refused access to {what} (it needs you to sign in).",
                        "Lodovico can only use sources that are open to everyone for now. "
                        "Sign-in support (for example for DIAMM) will come later.")
                if status in (404, 410):
                    resp.close()
                    raise NotFoundOnline(f"The server says {what} does not exist (error {status}).",
                                         "Check the link; it may have moved.")
                if status >= 400:
                    resp.close()
                    raise NetworkError(f"The server could not provide {what} (error {status}).",
                                       "Try again later.")
                ctype = _media_type(resp.headers.get("content-type"))
                if allowed_types is not None and ctype and ctype not in allowed_types:
                    resp.close()
                    if ctype in ("text/html", "application/xhtml+xml"):
                        raise NetworkError(
                            f"The server sent a web page instead of {what}.",
                            "This usually means the link is to a viewer page, not the IIIF manifest, or that "
                            "the library needs you to sign in. Look for the IIIF logo or a 'manifest' link.")
                    raise NetworkError(f"The server sent the wrong kind of file for {what} ({ctype}).")
                declared = resp.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    resp.close()
                    raise E.TooLarge(f"{what[:1].upper() + what[1:]} is too large to download "
                                     f"({int(declared) / 1e6:.0f} MB; the limit is {max_bytes / 1e6:.0f} MB).")
                chunks = []
                got = 0
                try:
                    for chunk in resp.iter_bytes(65536):
                        self._check_cancel()
                        got += len(chunk)
                        if got > max_bytes:
                            raise E.TooLarge(f"{what[:1].upper() + what[1:]} is larger than the download limit "
                                             f"({max_bytes / 1e6:.0f} MB).")
                        if time.monotonic() - start > self.total_timeout:
                            raise E.LimitExceeded(f"Downloading {what} took longer than the time limit.")
                        chunks.append(chunk)
                finally:
                    resp.close()
                return Fetched(url=original, final_url=current, content=b"".join(chunks),
                               content_type=ctype, status=status)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as e:
                last_exc = e
                log.info("network problem fetching %s (attempt %s): %r", current, attempt + 1, e)
                if resp is not None:
                    resp.close()
                if attempt < self.retries:
                    self._wait(attempt, None)
                    continue
            except httpx.InvalidURL:
                raise NetworkError("That is not a valid web link, or the server redirected to an unsafe address.",
                                   "Lodovico only follows http and https links.") from None
            except httpx.HTTPError as e:
                last_exc = e
                break
        if isinstance(last_exc, httpx.TimeoutException):
            raise NetworkError(f"The server did not answer in time while sending {what}.",
                               "The library may be busy or your connection slow. Try again later.",
                               detail=repr(last_exc))
        raise NetworkError(f"Lodovico could not reach the server for {what}.",
                           "Check your internet connection and the link, then try again.",
                           detail=repr(last_exc) if last_exc else None)

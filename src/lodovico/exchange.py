"""Staff exchange: fetch one published staff, correct it, and send checked staves back.

The maintainer publishes licence-checked staff pictures, with reader
suggestions, in a private GitHub repository. Lodovico fetches one staff at
a time into a project named Staff exchange. The person corrects the staff
and ticks it. After ten ticked staves, Lodovico zips them and uploads the
bundle. GitHub is only the go-between.

The access key stays in the user settings folder. It is never written into
a project, a log, an error message, an export, or the browser.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import random
import re
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from . import errors as E
from .fsio import atomic_write_bytes, projects_dir, sha256_file, user_config_dir
from .model import now_iso
from .staves import OPEN_LICENCES, png_of, unique

DEFAULT_REPO = "adammgriggs/lodovico-exchange"
SETTINGS_NAME = "exchange.json"
PROJECT_NAME = "Staff exchange"
ITEM_FORMAT = "lodovico-exchange-item"
BUNDLE_FORMAT = "lodovico-exchange"
FORMAT_VERSION = 1
SEND_AT = 10
USER_AGENT = "Lodovico-staff-exchange"
TIMEOUT = 30.0
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ID_RE = re.compile(r"^[0-9a-f]{16}$")

# Tests replace this with a fake GitHub.
_urlopen = urllib.request.urlopen


def settings_path() -> Path:
    return user_config_dir() / SETTINGS_NAME


def _chmod_user_only(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_settings() -> dict:
    """Repository name and whether a key is stored. The key itself is not returned."""
    path = settings_path()
    repo = DEFAULT_REPO
    key_set = False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if isinstance(data, dict):
        raw = str(data.get("repo") or "").strip()
        if REPO_RE.fullmatch(raw):
            repo = raw
        key_set = bool(str(data.get("key") or "").strip())
    return {"repo": repo, "key_set": key_set}


def _read_key() -> str:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("key") or "").strip()


def save_settings(*, repo: str | None = None, key: str | None = None) -> dict:
    """Save the repository and, when given, the access key. An empty key leaves the stored one."""
    current = {}
    try:
        current = json.loads(settings_path().read_text(encoding="utf-8"))
        if not isinstance(current, dict):
            current = {}
    except (OSError, ValueError):
        current = {}
    if repo is not None:
        name = str(repo).strip() or DEFAULT_REPO
        if not REPO_RE.fullmatch(name):
            raise E.UsageError("The repository name must look like owner/name.")
        current["repo"] = name
    else:
        current.setdefault("repo", DEFAULT_REPO)
    if key is not None and str(key).strip():
        current["key"] = str(key).strip()
    settings_path().parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"repo": current.get("repo") or DEFAULT_REPO,
                          "key": current.get("key") or ""}, indent=1).encode("utf-8")
    atomic_write_bytes(settings_path(), payload, "save the staff-exchange settings")
    _chmod_user_only(settings_path())
    return load_settings()


def _plain_http_error(err: urllib.error.HTTPError, *, listing_queue: bool = False) -> E.LodovicoError:
    code = int(getattr(err, "code", 0) or 0)
    remaining = ""
    try:
        remaining = str(err.headers.get("X-RateLimit-Remaining") or "")
    except Exception:  # noqa: BLE001
        remaining = ""
    if code == 401:
        return E.UsageError("The access key was refused.",
                            "Make a new fine-grained key with Contents read and write on the exchange repository.")
    if code == 403 and remaining == "0":
        return E.UsageError("GitHub asked Lodovico to wait before trying again.",
                            "Wait a few minutes, then try again.")
    if code == 403:
        return E.UsageError("The access key was refused.",
                            "Make a new fine-grained key with Contents read and write on the exchange repository.")
    if code == 404:
        if listing_queue:
            return E.UsageError("The exchange queue is empty.")
        return E.UsageError("The exchange repository was not found.",
                            "Check the repository name in File › Staff exchange.")
    if code == 429:
        return E.UsageError("GitHub asked Lodovico to wait before trying again.",
                            "Wait a few minutes, then try again.")
    return E.UsageError("GitHub could not complete that request.", detail=f"HTTP {code}")


def github_request(method: str, url: str, *, token: str, accept: str = "application/vnd.github+json",
                   body: dict | None = None, timeout: float = TIMEOUT) -> tuple[int, bytes, dict]:
    """One GitHub REST call. Raises a plain error; never includes the key."""
    if not token:
        raise E.UsageError("No access key is saved.",
                           "Open File › Staff exchange and paste a GitHub key.")
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": accept,
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    })
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with _urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            headers = {k: v for k, v in getattr(resp, "headers", {}).items()} if getattr(resp, "headers", None) else {}
            return int(getattr(resp, "status", 200) or 200), raw, headers
    except urllib.error.HTTPError as e:
        raise _plain_http_error(e, listing_queue=url.rstrip("/").endswith("/contents/queue")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise E.UsageError("Lodovico could not reach GitHub.",
                           "Check the network connection and try again.",
                           detail=type(e).__name__) from None


def _api(repo: str) -> str:
    return f"https://api.github.com/repos/{repo}"


def test_connection() -> dict:
    """Ask GitHub whether the saved key can read the exchange repository."""
    settings = load_settings()
    token = _read_key()
    if not token:
        raise E.UsageError("No access key is saved.",
                           "Open File › Staff exchange and paste a GitHub key.")
    github_request("GET", _api(settings["repo"]), token=token)
    return {"ok": True, "repo": settings["repo"]}


def list_queue(repo: str | None = None, token: str | None = None) -> list[str]:
    """Item ids currently waiting in queue/."""
    settings = load_settings()
    repo = repo or settings["repo"]
    token = token if token is not None else _read_key()
    try:
        _status, raw, _headers = github_request("GET", f"{_api(repo)}/contents/queue", token=token)
    except E.UsageError as e:
        if "queue is empty" in e.message or "not found" in e.message.lower():
            return []
        raise
    try:
        rows = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise E.UsageError("GitHub returned a queue listing Lodovico could not read.") from None
    if not isinstance(rows, list):
        return []
    ids = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "")
        if ID_RE.fullmatch(name):
            ids.append(name)
    return ids


def fetch_item(item_id: str, repo: str | None = None, token: str | None = None) -> tuple[dict, bytes]:
    """Download one queue item: its JSON record and its PNG."""
    if not ID_RE.fullmatch(item_id):
        raise E.UsageError("That exchange item id is not valid.")
    settings = load_settings()
    repo = repo or settings["repo"]
    token = token if token is not None else _read_key()
    _s, raw_json, _h = github_request(
        "GET", f"{_api(repo)}/contents/queue/{item_id}/item.json",
        token=token, accept="application/vnd.github.raw")
    _s, png, _h = github_request(
        "GET", f"{_api(repo)}/contents/queue/{item_id}/item.png",
        token=token, accept="application/vnd.github.raw")
    try:
        rec = json.loads(raw_json.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise E.UsageError("The exchange item description could not be read.") from None
    if not isinstance(rec, dict) or rec.get("format") != ITEM_FORMAT:
        raise E.UsageError("That file is not a staff-exchange item.")
    sha = hashlib.sha256(png).hexdigest()
    if sha[:16] != item_id:
        raise E.UsageError("The exchange picture does not match its id.")
    return rec, png


def pick_next_id(available: list[str], already: set[str]) -> str | None:
    """A random queue item that is not already in the project."""
    pool = [i for i in available if i not in already]
    if not pool:
        return None
    return random.SystemRandom().choice(pool)


def exchange_project_path() -> Path:
    return projects_dir() / PROJECT_NAME


def open_or_create_project():
    from .project import Project
    path = exchange_project_path()
    if path.exists():
        return Project.open(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return Project.create(path, title=PROJECT_NAME)


def _ids_in_project(project) -> set[str]:
    return {p.exchange_id for p in project.data.pages if p.exchange_id}


def _holding_for(project, source: dict) -> str:
    from .collation import create_holding
    title = str(source.get("title") or "Exchange source").strip() or "Exchange source"
    shelf = str(source.get("shelfmark") or "")
    for h in project.data.holdings:
        if h.name == title:
            return h.id
    return create_holding(project, title, siglum=shelf).id


def add_item_to_project(project, rec: dict, png: bytes) -> str:
    """Turn one fetched item into a page, with suggestions and traced staves."""
    from .detect import detect_page
    from .importer import import_files
    from .ops import add_region, set_rights
    from .project import Project

    source = rec.get("source") if isinstance(rec.get("source"), dict) else {}
    item_id = str(rec.get("id") or "")
    holding = _holding_for(project, source)
    with tempfile.TemporaryDirectory(prefix="lodovico-exchange-") as tmp:
        png_path = Path(tmp) / f"{item_id}.png"
        png_path.write_bytes(png)
        report = import_files(project, [png_path], holding=holding)
    project = Project.open(project.path)
    added = []
    for fr in report.files:
        added.extend(fr.pages_added)
    if not added:
        raise E.UsageError("The exchange staff could not be added to the project.")
    page_id = added[-1]
    page = project.data.page(page_id)
    source_id = page.source_id if page else None
    licence = str(source.get("licence") or "unknown")
    rights = {
        "licence": licence if licence else "unknown",
        "licence_url": source.get("licence_url") or None,
        "source_url": source.get("url") or None,
        "attribution": str(source.get("holding_library") or source.get("title") or ""),
    }
    if source_id:
        try:
            set_rights(project, [source_id], rights)
        except E.LodovicoError:
            set_rights(project, [source_id], {"licence": "unknown"})
    with project.transaction() as d:
        piece = d.piece.model_dump()
        piece["source_title"] = str(source.get("title") or "")[:300]
        piece["library"] = str(source.get("holding_library") or "")[:300]
        piece["shelfmark"] = str(source.get("shelfmark") or "")[:200]
        url = str(source.get("url") or "")
        if url.startswith("http://") or url.startswith("https://"):
            piece["source_url"] = url[:4096]
        from .model import PieceInfo
        d.piece = PieceInfo.model_validate(piece)
        pg = d.page(page_id)
        if pg is not None:
            pg.exchange_id = item_id
            label = str(source.get("page") or item_id)
            pg.label = label[:300]
    try:
        detect_page(project, page_id, replace=False)
    except E.LodovicoError:
        pass
    page = project.data.page(page_id)
    width = page.width if page else 1
    height = page.height if page else 1
    for sug in rec.get("suggestions") or []:
        if not isinstance(sug, dict):
            continue
        try:
            x, y = int(round(float(sug["x"]))), int(round(float(sug["y"])))
            w, h = max(1, int(round(float(sug["w"])))), max(1, int(round(float(sug["h"]))))
        except (KeyError, TypeError, ValueError):
            continue
        x = max(0, min(x, width - 1))
        y = max(0, min(y, height - 1))
        w = min(w, width - x)
        h = min(h, height - y)
        pos = sug.get("pos")
        try:
            add_region(project, page_id, (x, y, w, h), kind="symbol",
                       cls=str(sug.get("cls") or "other"), status="suggested",
                       origin="exchange", pos=pos if isinstance(pos, int) else None,
                       clip=True)
        except E.LodovicoError:
            continue
    return page_id


def next_staff() -> dict:
    """Fetch one random unused queue item into the Staff exchange project."""
    project = open_or_create_project()
    already = _ids_in_project(project)
    queue = list_queue()
    item_id = pick_next_id(queue, already)
    if item_id is None:
        raise E.UsageError("The exchange queue is empty.",
                           "Ask the maintainer to publish more staves, or wait for the next batch.")
    rec, png = fetch_item(item_id)
    page_id = add_item_to_project(project, rec, png)
    from .project import Project
    project = Project.open(project.path)
    return {"path": str(project.path), "page": page_id, "id": item_id,
            "title": project.data.title}


def _page_gray(project, page):
    from PIL import Image
    import numpy as np
    from .fsio import sha256_file as sha_of
    try:
        f = project.file(page.image)
        if sha_of(f) != page.image_sha256:
            return None
        with Image.open(f) as im:
            return np.asarray(im.convert("L"))
    except (OSError, ValueError, E.LodovicoError, MemoryError):
        return None


def _source_block(project, page) -> dict:
    from .collation import holding_of_page
    from .vocab import LICENCES
    d = project.data
    src = d.source(page.source_id)
    rights = src.rights if src else None
    hid = holding_of_page(d, page.id)
    holding = d.holding(hid) if hid else None
    piece = d.piece
    title = (piece.source_title or piece.imprint
             or (holding.name if holding else "") or d.title or "")
    library = piece.library or ""
    shelfmark = piece.shelfmark or (holding.siglum if holding else "") or ""
    url = piece.source_url or ""
    if not url and rights and rights.source_url:
        url = rights.source_url
    licence = rights.licence if rights else "unknown"
    licence_url = (rights.licence_url if rights and rights.licence_url else "") or ""
    if not licence_url:
        licence_url = LICENCES.get(licence, {}).get("url", "") or ""
    return {
        "title": title,
        "holding_library": library,
        "shelfmark": shelfmark,
        "url": url,
        "licence": licence,
        "licence_url": licence_url,
        "page": page.label or page.id,
    }


def _staff_tokens(regions, staff, gray) -> list[str]:
    """Labels for a ticked staff, using the learner's printed-content rule."""
    from .symbols.learn import _label
    tokens = []
    order = sorted(regions, key=lambda r: r.x + r.w / 2)
    for r in order:
        if r.status == "suggested":
            continue
        if r.intent == "emendation" and not r.was and r.pos is not None:
            continue
        tok = _label(r, staff, gray)
        if tok:
            tokens.append(tok)
    return tokens


def ticked_unsent_pages(project) -> list:
    """Exchange pages that have a ticked staff and have not been sent."""
    sent = set(project.data.exchange_sent or [])
    checked = {c.page_id for c in project.data.staff_checks if c.checked}
    out = []
    for page in project.data.pages:
        if not page.exchange_id or page.exchange_id in sent:
            continue
        if page.id in checked:
            out.append(page)
    return out


def build_bundle(project, pages) -> bytes:
    """Zip of ticked exchange staves, written in a temporary folder."""
    from .detect import read_layout
    from .symbols.strips import extract

    records = []
    images = {}
    strips = {}
    for page in pages:
        source = _source_block(project, page)
        if source["licence"] not in OPEN_LICENCES:
            continue
        gray = _page_gray(project, page)
        if gray is None:
            continue
        rec_layout = read_layout(project, page.id)
        staves = ((rec_layout or {}).get("layout") or {}).get("staves") or []
        if not staves:
            continue
        staff = staves[0]
        symbols = [r for r in project.data.regions if r.page_id == page.id and r.kind == "symbol"]
        tokens = _staff_tokens(symbols, staff, gray)
        if not tokens:
            continue
        try:
            strip = extract(gray, staff)
        except Exception:  # noqa: BLE001
            continue
        ident = page.exchange_id
        image_png = png_of(gray)
        # Keep the original item image bytes when the page file is already that PNG.
        try:
            image_png = project.file(page.image).read_bytes()
        except OSError:
            pass
        strip_png = png_of(strip.image)
        regions = []
        for r in symbols:
            if r.status == "suggested":
                continue
            regions.append({
                "cls": r.was if r.intent == "emendation" and r.was else r.cls,
                "x": r.x, "y": r.y, "w": r.w, "h": r.h,
                "pos": r.pos, "intent": r.intent or "", "was": r.was or "",
            })
        records.append({
            "id": ident,
            "source": source,
            "tokens": tokens,
            "staff_index": 0,
            "regions": regions,
            "strip": f"strips/{ident}.png",
            "image": f"images/{ident}.png",
            "_png": strip_png,
            "width": int(strip.image.shape[1]),
            "height": int(strip.image.shape[0]),
        })
        images[ident] = image_png
        strips[ident] = strip_png
    kept, _dropped = unique(records)
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory(prefix="lodovico-exchange-zip-") as tmp:
        staging = Path(tmp)
        (staging / "strips").mkdir()
        (staging / "images").mkdir()
        items = []
        for rec in kept:
            ident = rec["id"]
            (staging / "strips" / f"{ident}.png").write_bytes(strips[ident])
            (staging / "images" / f"{ident}.png").write_bytes(images[ident])
            items.append({k: rec[k] for k in
                          ("id", "source", "tokens", "staff_index", "regions", "strip", "image")})
        index = {
            "format": BUNDLE_FORMAT,
            "format_version": FORMAT_VERSION,
            "lodovico_version": __version__,
            "sent": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "items": items,
        }
        (staging / "INDEX.json").write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
        lines = []
        for f in sorted(staging.rglob("*")):
            if f.is_file():
                lines.append(f"{sha256_file(f)}  {f.relative_to(staging).as_posix()}")
        (staging / "CHECKSUMS.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
        with zipfile.ZipFile(buf, "w", allowZip64=True) as z:
            for f in sorted(staging.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(staging).as_posix())
    return buf.getvalue()


def upload_bundle(zip_bytes: bytes, n: int, repo: str | None = None, token: str | None = None) -> str:
    """PUT one zip into incoming/. Returns the file name."""
    settings = load_settings()
    repo = repo or settings["repo"]
    token = token if token is not None else _read_key()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"{stamp}-{n}.zip"
    body = {
        "message": f"Lodovico: {n} staves",
        "content": base64.b64encode(zip_bytes).decode("ascii"),
        "branch": "main",
    }
    github_request("PUT", f"{_api(repo)}/contents/incoming/{name}", token=token, body=body)
    return name


def send_checked(project, *, partial: bool = False) -> dict:
    """Build and upload a bundle of ticked, unsent exchange staves."""
    pages = ticked_unsent_pages(project)
    if not pages:
        raise E.UsageError("There are no checked exchange staves waiting to be sent.")
    if not partial and len(pages) < SEND_AT:
        raise E.UsageError(f"Send waits until {SEND_AT} staves are checked.",
                           "Use File › Send checked exchange staves now to send a smaller batch.")
    zip_bytes = build_bundle(project, pages)
    if not zip_bytes:
        raise E.UsageError("The checked staves could not be packed.")
    # Count items actually written.
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        index = json.loads(z.read("INDEX.json"))
    n = len(index.get("items") or [])
    if n < 1:
        raise E.UsageError("None of the checked staves could be packed.",
                           "Only public-domain pages (PDM-1.0 or CC0-1.0) are sent.")
    upload_bundle(zip_bytes, n)
    ids = [it["id"] for it in index["items"]]
    with project.transaction() as d:
        have = list(d.exchange_sent or [])
        for i in ids:
            if i not in have:
                have.append(i)
        d.exchange_sent = have
    return {"sent": n, "ids": ids}


def maybe_auto_send(project) -> dict | None:
    """After a tick, send when ten or more ticked unsent exchange pages exist."""
    if not any(p.exchange_id for p in project.data.pages):
        return None
    pages = ticked_unsent_pages(project)
    if len(pages) < SEND_AT:
        return None
    return send_checked(project, partial=False)


def is_exchange_project(project) -> bool:
    if (project.data.title or "") == PROJECT_NAME:
        return True
    return any(p.exchange_id for p in project.data.pages)

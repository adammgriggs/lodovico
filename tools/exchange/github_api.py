"""GitHub calls for the maintainer tools.

The token comes from GITHUB_TOKEN, or from the gh CLI when that variable is
empty. Tests replace ``urlopen``.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

USER_AGENT = "Lodovico-exchange-maintainer"
TIMEOUT = 60.0
_urlopen = urllib.request.urlopen


def token() -> str:
    env = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if env:
        return env
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (out.stdout or "").strip() if out.returncode == 0 else ""


def request(method: str, url: str, *, body: dict | None = None, accept: str = "application/vnd.github+json",
            raw: bool = False) -> bytes:
    key = token()
    if not key:
        raise SystemExit("No GitHub token. Set GITHUB_TOKEN or sign in with the gh CLI.")
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": accept,
        "Authorization": f"Bearer {key}",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    })
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with _urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read()[:300] if hasattr(e, "read") else b""
        raise RuntimeError(f"GitHub returned {e.code} for {method} {url}: {detail!r}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"Could not reach GitHub ({type(e).__name__}).") from None


def json_request(method: str, url: str, *, body: dict | None = None):
    raw = request(method, url, body=body)
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def repo_api(repo: str) -> str:
    return f"https://api.github.com/repos/{repo}"


def list_dir(repo: str, path: str) -> list[dict]:
    try:
        rows = json_request("GET", f"{repo_api(repo)}/contents/{path}")
    except RuntimeError as e:
        if "404" in str(e):
            return []
        raise
    return rows if isinstance(rows, list) else []


def get_raw(repo: str, path: str) -> bytes:
    return request("GET", f"{repo_api(repo)}/contents/{path}", accept="application/vnd.github.raw")


def commit_files(repo: str, files: dict[str, bytes | None], message: str, *, dry_run: bool = False) -> None:
    """Write or delete many paths in one commit, using the git trees API.

    ``files`` maps a repository path to bytes, or to None to delete that path.
    """
    if dry_run:
        return
    ref = json_request("GET", f"{repo_api(repo)}/git/ref/heads/main")
    head = ref["object"]["sha"]
    commit = json_request("GET", f"{repo_api(repo)}/git/commits/{head}")
    base_tree = commit["tree"]["sha"]
    tree = []
    for path, content in files.items():
        if content is None:
            tree.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
            continue
        blob = json_request("POST", f"{repo_api(repo)}/git/blobs", body={
            "content": base64.b64encode(content).decode("ascii"),
            "encoding": "base64",
        })
        tree.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    # Creating a file list does not change the branch, so it is safe to retry
    # if GitHub has a temporary server error.
    for attempt in range(3):
        try:
            new_tree = json_request("POST", f"{repo_api(repo)}/git/trees", body={
                "base_tree": base_tree, "tree": tree,
            })
            break
        except RuntimeError as e:
            temporary = any(str(e).startswith(f"GitHub returned {code} ") for code in (502, 503, 504))
            if not temporary or attempt == 2:
                raise
            time.sleep(2 ** (attempt + 1))
    new_commit = json_request("POST", f"{repo_api(repo)}/git/commits", body={
        "message": message, "tree": new_tree["sha"], "parents": [head],
    })
    json_request("PATCH", f"{repo_api(repo)}/git/refs/heads/main", body={"sha": new_commit["sha"]})


README = """# Lodovico staff exchange

This private repository is the go-between for licence-checked staff pictures.

## Layout

- `queue/<item-id>/item.png` — the staff image, cropped from the page with its margins, at native resolution.
- `queue/<item-id>/item.json` — `{format:"lodovico-exchange-item", format_version:1, id, source, suggestions, reader, published}`. The id is the first 16 hex characters of the SHA-256 of `item.png`.
- `incoming/<UTC yyyymmddThhmmssZ>-<n>.zip` — bundles uploaded from Lodovico.
- `processed/` — zips the maintainer tool has already handled.

The maintainer publishes with `tools/exchange/publish.py` and collects with `tools/exchange/collect.py`.
"""

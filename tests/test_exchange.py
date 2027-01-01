"""Staff exchange: settings, random next staff, bundles, and a fake GitHub."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from lodovico import exchange
from lodovico.staves import png_of

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "exchange"))
sys.path.insert(0, str(ROOT / "tools" / "symbols"))


def _staff_png(seed: int = 0) -> bytes:
    im = Image.new("L", (320, 120), 255)
    draw = ImageDraw.Draw(im)
    for i in range(5):
        y = 30 + i * 12
        draw.line([(16, y), (300, y)], fill=0, width=2)
    draw.ellipse((80 + seed, 48, 96 + seed, 62), fill=0)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class FakeResp:
    def __init__(self, payload, status=200, headers=None):
        self._payload = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload).encode()
        self.status = status
        self.headers = headers or {}

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGitHub:
    def __init__(self):
        self.queue: dict[str, dict] = {}
        self.incoming: dict[str, bytes] = {}
        self.processed: dict[str, bytes] = {}
        self.files: dict[str, bytes] = {"README.md": b"# exchange\n"}

    def add_item(self, png: bytes, rec: dict | None = None) -> str:
        ident = hashlib.sha256(png).hexdigest()[:16]
        rec = rec or {
            "format": "lodovico-exchange-item", "format_version": 1, "id": ident,
            "source": {"title": "Demo", "holding_library": "Lib", "shelfmark": "A1",
                       "url": "https://example.test/demo", "licence": "PDM-1.0",
                       "licence_url": "", "page": "1"},
            "suggestions": [{"cls": "note.semibrevis", "x": 80, "y": 48, "w": 16, "h": 14, "pos": 4}],
            "reader": {"model": "staff-ctc-2", "profile": "base-mensural"},
            "published": "2027-01-01T00:00:00Z",
        }
        rec["id"] = ident
        self.queue[ident] = {"json": rec, "png": png}
        return ident

    def urlopen(self, req, timeout=30):
        url = req.full_url if hasattr(req, "full_url") else req.get_full_url()
        method = req.get_method()
        accept = req.headers.get("Accept") or req.headers.get("accept") or ""
        if method == "GET" and url.endswith("/repos/adammgriggs/lodovico-exchange"):
            return FakeResp({"full_name": "adammgriggs/lodovico-exchange"})
        if method == "GET" and url.endswith("/contents/queue"):
            if not self.queue:
                import urllib.error
                raise urllib.error.HTTPError(url, 404, "missing", {}, None)
            return FakeResp([{"name": i, "type": "dir"} for i in self.queue])
        if "/contents/queue/" in url and method == "GET":
            ident = url.split("/contents/queue/")[1].split("/")[0]
            item = self.queue[ident]
            if url.endswith("item.json"):
                raw = json.dumps(item["json"]).encode()
                return FakeResp(raw)
            if url.endswith("item.png"):
                return FakeResp(item["png"])
        if method == "PUT" and "/contents/incoming/" in url:
            name = url.rsplit("/", 1)[-1]
            body = json.loads(req.data.decode())
            import base64
            self.incoming[name] = base64.b64decode(body["content"])
            return FakeResp({"content": {"name": name}}, status=201)
        if method == "GET" and url.endswith("/contents/incoming"):
            return FakeResp([{"name": n, "type": "file"} for n in self.incoming])
        if method == "GET" and "/contents/incoming/" in url:
            name = url.rsplit("/", 1)[-1]
            return FakeResp(self.incoming[name])
        raise AssertionError(f"unexpected {method} {url} {accept}")


def test_settings_never_return_the_key(tmp_path, monkeypatch):
    monkeypatch.setenv("LODOVICO_CONFIG_DIR", str(tmp_path))
    saved = exchange.save_settings(repo="adammgriggs/lodovico-exchange", key="secret-token-value")
    assert saved["key_set"] is True
    assert "secret" not in json.dumps(saved)
    loaded = exchange.load_settings()
    assert loaded["key_set"] is True
    assert "key" not in loaded
    text = (tmp_path / "exchange.json").read_text(encoding="utf-8")
    assert "secret-token-value" in text


def test_next_staff_picks_random_unused_items(tmp_path, monkeypatch):
    monkeypatch.setenv("LODOVICO_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("LODOVICO_PROJECTS_DIR", str(tmp_path / "projects"))
    exchange.save_settings(key="test-key")
    fake = FakeGitHub()
    ids = [fake.add_item(_staff_png(i)) for i in range(5)]
    monkeypatch.setattr(exchange, "_urlopen", fake.urlopen)
    seen = []
    for _ in range(5):
        out = exchange.next_staff()
        seen.append(out["id"])
    assert sorted(seen) == sorted(ids)
    assert len(set(seen)) == 5
    try:
        exchange.next_staff()
    except Exception as e:
        assert "empty" in str(e).lower() or "queue" in str(e).lower()
    else:
        raise AssertionError("a sixth fetch should find nothing left")


def test_pick_next_id_skips_already_fetched():
    ids = ["aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb", "cccccccccccccccc"]
    already = {"aaaaaaaaaaaaaaaa"}
    picks = {exchange.pick_next_id(ids, already) for _ in range(20)}
    assert "aaaaaaaaaaaaaaaa" not in picks
    assert picks <= {"bbbbbbbbbbbbbbbb", "cccccccccccccccc"}
    assert exchange.pick_next_id(ids, set(ids)) is None


def test_bundle_and_upload(tmp_path, monkeypatch):
    monkeypatch.setenv("LODOVICO_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("LODOVICO_PROJECTS_DIR", str(tmp_path / "projects"))
    exchange.save_settings(key="test-key")
    fake = FakeGitHub()
    ident = fake.add_item(_staff_png(3))
    monkeypatch.setattr(exchange, "_urlopen", fake.urlopen)
    out = exchange.next_staff()
    from lodovico.project import Project
    from lodovico.symbols.learn import set_staff_checked
    from lodovico import ops
    proj = Project.open(out["path"])
    page = proj.data.page(out["page"])
    # Confirm the suggestion so the staff has printed content to label.
    for r in list(proj.data.regions):
        if r.page_id == page.id and r.kind == "symbol":
            ops.set_status(proj, [r.id], "confirmed")
    set_staff_checked(proj, page.id, 1, True)
    proj = Project.open(proj.path)
    sent = exchange.send_checked(proj, partial=True)
    assert sent["sent"] >= 1
    assert fake.incoming
    name = next(iter(fake.incoming))
    with zipfile.ZipFile(io.BytesIO(fake.incoming[name])) as z:
        index = json.loads(z.read("INDEX.json"))
        assert index["format"] == "lodovico-exchange"
        assert index["items"][0]["id"] == ident
        assert "CHECKSUMS.sha256" in z.namelist()

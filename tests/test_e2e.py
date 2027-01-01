"""Browser tests of the web screens (headless Chrome via Playwright).

Run with:  pytest -m e2e   (skipped when Playwright or Chrome is not available)
"""
import os
import shutil
import socket
import tempfile
import threading
import time

import pytest

pytestmark = pytest.mark.e2e
playwright = pytest.importorskip("playwright.sync_api")

import iiif_mock  # noqa: E402
from conftest import png_bytes  # noqa: E402

TOKEN = "e2e-token"
CHROME = os.environ.get("LODOVICO_E2E_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import uvicorn
    from lodovico.service import create_app
    base = tmp_path_factory.mktemp("e2e")
    os.environ["LODOVICO_CONFIG_DIR"] = str(base / "cfg")
    lib = iiif_mock.Library()
    lib.json("https://example.org/page.html", "<html><body>hi</body></html>", ctype="text/html")
    app = create_app(TOKEN, fetcher_factory=lambda cancel: lib.fetcher(cancel=cancel))
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(200):
        if srv.started:
            break
        time.sleep(0.05)
    yield {"url": f"http://127.0.0.1:{port}", "base": base, "app": app}
    srv.should_exit = True
    t.join(5)


@pytest.fixture(scope="module")
def browser():
    if not CHROME:
        pytest.skip("Chrome is not installed")
    with playwright.sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, headless=True)
        yield b
        b.close()


@pytest.fixture
def page(browser, server):
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"{server['url']}/?token={TOKEN}")
    pg.wait_for_selector(".dv-dockview, .dockview-theme-light", timeout=10000)
    yield pg
    ctx.close()
    assert not errors, errors


def api(server, method, path, **kw):
    import httpx
    return httpx.request(method, server["url"] + path, headers={"X-Lodovico-Token": TOKEN}, timeout=30, **kw)


def make_project(server, name, w=3000, h=2000):
    path = server["base"] / name
    r = api(server, "POST", "/api/session/create", json={"path": str(path), "title": name})
    hdl = r.json()["handle"]
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name=page.png", content=png_bytes(w, h, color=230)).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    return str(path), hdl


def open_in_ui(pg, path):
    pg.get_by_text("Project", exact=True).first.click()
    pg.fill("[data-testid=project-path]", path)
    pg.click("[data-testid=open-project]")
    pg.wait_for_selector("[data-testid=project-title]")
    # Tiles appear: OpenSeadragon draws into a canvas once the first tiles load.
    pg.wait_for_function("() => !document.querySelector('[data-testid=facsimile-status]')", timeout=30000)
    pg.wait_for_function("() => { const c = document.querySelector('.osd canvas'); return c && c.width > 0; }")
    pg.wait_for_timeout(800)


def overlay_box(pg):
    return pg.locator("[data-testid=overlay]").bounding_box()


def regions(server, hdl):
    return api(server, "GET", f"/api/p/{hdl}").json()["regions"]


def test_open_project_shows_tiles(page, server):
    path, hdl = make_project(server, "tiles")
    tiles = []
    page.on("response", lambda r: tiles.append(r.status) if "/tiles/" in r.url and r.url.endswith(".jpg") else None)
    open_in_ui(page, path)
    page.wait_for_timeout(1500)
    assert tiles and all(s == 200 for s in tiles)
    # the full-size image is never requested whole: only tiles
    assert len(tiles) >= 2
    assert "3000×2000" in page.inner_text("[data-testid=page-label]")


def test_draw_move_resize_rotate_and_undo(page, server):
    path, hdl = make_project(server, "draw")
    open_in_ui(page, path)
    b = overlay_box(page)
    page.keyboard.press("r")
    x0, y0 = b["x"] + b["width"] * 0.4, b["y"] + b["height"] * 0.3
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x0 + 120, y0 + 80, steps=8)
    page.mouse.up()
    page.wait_for_selector("[data-testid=region-editor]")
    rs = regions(server, hdl)
    assert len(rs) == 1
    r0 = rs[0]
    assert r0["w"] > 50 and r0["h"] > 30
    # move with the select tool
    page.keyboard.press("v")
    page.mouse.move(x0 + 60, y0 + 40)
    page.mouse.down()
    page.mouse.move(x0 + 160, y0 + 90, steps=8)
    page.mouse.up()
    page.wait_for_timeout(500)
    r1 = regions(server, hdl)[0]
    assert r1["x"] > r0["x"] and r1["y"] > r0["y"] and r1["w"] == r0["w"]
    # resize from the bottom-right handle
    hb = page.locator(".handle.h-se").bounding_box()
    page.mouse.move(hb["x"] + 5, hb["y"] + 5)
    page.mouse.down()
    page.mouse.move(hb["x"] + 65, hb["y"] + 45, steps=8)
    page.mouse.up()
    page.wait_for_timeout(500)
    r2 = regions(server, hdl)[0]
    assert r2["w"] > r1["w"] and r2["h"] > r1["h"] and r2["x"] == r1["x"]
    # turn the reading direction with the keyboard, then with the handle
    page.keyboard.press("]")
    page.wait_for_timeout(400)
    assert regions(server, hdl)[0]["rotate"] == 90
    hb = page.locator("[data-testid=rotate-handle]").bounding_box()
    cx, cy = hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx - 80, cy - 60, steps=10)   # towards the left: 180 degrees
    page.mouse.up()
    page.wait_for_timeout(400)
    assert regions(server, hdl)[0]["rotate"] == 180
    # label and kind from the inspector
    page.fill("[data-testid=region-label]", "Cantus")
    page.keyboard.press("Enter")
    page.select_option("[data-testid=region-kind]", "voice")
    page.wait_for_timeout(400)
    r3 = regions(server, hdl)[0]
    assert r3["label"] == "Cantus" and r3["kind"] == "voice"
    # undo everything step by step, then redo one
    page.locator("[data-testid=overlay]").click(position={"x": 5, "y": 5}, force=True)
    for _ in range(6):
        page.keyboard.press("Control+z")
        page.wait_for_timeout(250)
    r = regions(server, hdl)[0]
    assert (r["x"], r["y"], r["w"], r["h"], r["rotate"], r["label"]) == (r0["x"], r0["y"], r0["w"], r0["h"], 0, "")
    page.keyboard.press("Control+z")
    page.wait_for_timeout(300)
    assert regions(server, hdl) == []
    page.keyboard.press("Control+Shift+z")
    page.wait_for_timeout(300)
    assert [x["id"] for x in regions(server, hdl)] == [r0["id"]]
    # delete via keyboard, undo brings it back with the same id
    page.locator(f"[data-testid=region-list] li[data-region={r0['id']}]").click()
    page.keyboard.press("Delete")
    page.wait_for_timeout(300)
    assert regions(server, hdl) == []
    page.keyboard.press("Control+z")
    page.wait_for_timeout(300)
    assert [x["id"] for x in regions(server, hdl)] == [r0["id"]]


def test_remap_shortcut(page, server):
    path, _ = make_project(server, "keys", 800, 600)
    open_in_ui(page, path)
    page.get_by_text("Shortcuts", exact=True).first.click()
    page.click("[data-testid='remap-tool.draw']")
    page.keyboard.press("d")      # pressed at once: must not be lost
    page.wait_for_timeout(200)
    assert page.inner_text("tr[data-action='tool.draw'] kbd") == "D"
    page.locator("[data-testid=overlay]").click(position={"x": 5, "y": 5}, force=True)
    page.keyboard.press("d")
    page.wait_for_timeout(300)
    page.wait_for_selector("[data-testid=tool-draw].on", timeout=3000)
    page.keyboard.press("v")
    page.wait_for_selector("[data-testid=tool-select].on", timeout=3000)
    page.keyboard.press("r")       # R is no longer bound
    page.wait_for_timeout(300)
    assert "on" not in (page.get_attribute("[data-testid=tool-draw]", "class") or "")
    page.reload()
    page.wait_for_selector("[data-testid=tool-draw]")
    page.wait_for_timeout(500)
    page.keyboard.press("d")
    page.wait_for_selector("[data-testid=tool-draw].on", timeout=3000)
    page.get_by_text("Shortcuts", exact=True).first.click()
    page.get_by_text("Reset all shortcuts").click()


def test_workspace_layout_persists(page, server):
    page.wait_for_selector(".dv-sash")
    # drag the sash to the right of the left column to make it wider
    before = page.locator("[data-testid=pages], .projectpane, .pane").first.bounding_box()["width"]
    sash = None
    for s in page.locator(".dv-sash").all():
        bb = s.bounding_box()
        if bb and bb["height"] > 300 and abs(bb["x"] - before) < 30:
            sash = bb
            break
    assert sash, "no vertical divider found"
    page.mouse.move(sash["x"] + sash["width"] / 2, sash["y"] + 100)
    page.mouse.down()
    page.mouse.move(sash["x"] + 150, sash["y"] + 100, steps=10)
    page.mouse.up()
    page.wait_for_timeout(1200)   # saved after a short pause
    wider = page.locator(".pane").first.bounding_box()["width"]
    assert wider > before + 100
    page.reload()
    page.wait_for_selector(".dv-sash")
    page.wait_for_timeout(500)
    assert abs(page.locator(".pane").first.bounding_box()["width"] - wider) < 20
    page.get_by_text("Project", exact=True).first.click()
    page.click("[data-testid=ws-reset]")
    page.wait_for_timeout(300)
    assert abs(page.locator(".pane").first.bounding_box()["width"] - before) < 20


def test_bad_iiif_link_shows_plain_error(page, server):
    path, _ = make_project(server, "iiifbad", 400, 300)
    open_in_ui(page, path)
    page.get_by_text("Project", exact=True).first.click()
    page.fill("[data-testid=iiif-url]", "https://example.org/page.html")
    page.click("[data-testid=iiif-import]")
    toast = page.locator("[data-testid=toasts] .toast.error").first
    toast.wait_for(timeout=15000)
    text = toast.inner_text().lower()
    assert "web page" in text and "traceback" not in text


def test_demo_library_listed_with_licence(page, server):
    path, _ = make_project(server, "demolib", 400, 300)
    open_in_ui(page, path)
    page.get_by_text("Project", exact=True).first.click()
    page.click("[data-testid=demo-library] summary")
    txt = page.inner_text("[data-testid=demo-library]")
    assert "Sacrae Symphoniae" in txt and "SA.79.C.8/1" in txt
    assert "reuse with credit (ÖNB); commercial use unconfirmed" in txt and "At most 10 pages" in txt
    assert page.inner_text("[data-testid=library-gabrieli-1597-cantus-onb]") == "Import pages 32,36"
    page.fill("[data-testid=import-pages]", "32")
    assert page.inner_text("[data-testid=library-gabrieli-1597-cantus-onb]") == "Import pages 32"
    shots = os.environ.get("LODOVICO_SCREENSHOTS")
    if shots:
        page.locator("[data-testid=demo-library]").scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(shots, "lodovico-ui-demo-library.png"))


def test_upload_via_file_picker_and_stays_responsive(page, server, tmp_path):
    path, hdl = make_project(server, "upload", 300, 200)
    open_in_ui(page, path)
    page.get_by_text("Project", exact=True).first.click()
    big = tmp_path / "big.png"
    big.write_bytes(png_bytes(9000, 7000, color=180))
    page.set_input_files("[data-testid=file-input]", str(big))
    # While the import and the zoom tiles are being made, the screen keeps answering.
    worst = 0.0
    for _ in range(20):
        t0 = time.time()
        page.click("[data-testid=tool-draw]")
        page.click("[data-testid=tool-select]")
        worst = max(worst, time.time() - t0)
        page.wait_for_timeout(100)
    assert worst < 1.0, worst
    page.get_by_text("Pages", exact=True).first.click()
    page.wait_for_function("() => document.querySelectorAll('[data-testid=pages] .page').length === 2", timeout=60000)


def test_about_has_acknowledgements(page, server):
    page.get_by_text("Project", exact=True).first.click()
    page.get_by_text("About Lodovico").click()
    about = page.locator("[data-testid=about]")
    assert "IMSLP" in about.inner_text()
    assert about.locator("a[href='https://imslp.org']").count() == 1
    assert "LilyPond" in about.inner_text() and "MuseScore Studio" in about.inner_text()
    assert about.locator("a[href='https://lilypond.org']").count() == 1
    assert about.locator("a[href='https://musescore.org']").count() == 1


def test_session_link_without_token_is_refused(browser, server):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.goto(server["url"] + "/")
    assert "link that was printed" in pg.inner_text("body")
    ctx.close()


def make_fixture_project(server, name, fixture, content=None):
    from conftest import FIXTURES
    path = server["base"] / name
    hdl = api(server, "POST", "/api/session/create", json={"path": str(path), "title": name}).json()["handle"]
    f = FIXTURES / fixture
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name={f.name}",
             content=content if content is not None else f.read_bytes()).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    return str(path), hdl


def _click_region(pg, rid):
    box = pg.locator(f"[data-region='{rid}'] rect.body").bounding_box()
    pg.mouse.click(box["x"] + 3, box["y"] + box["height"] / 2)


def test_find_staves_accept_reject_undo(page, server):
    path, hdl = make_fixture_project(server, "detect", "onb/gabrieli_ss1597_c32.jpg")
    open_in_ui(page, path)
    page.click("[data-testid=detect]")
    page.wait_for_selector("[data-testid=stafflines] polyline", timeout=60000)
    assert page.locator("[data-testid=stafflines] polyline").count() == 45     # 9 staves x 5 lines
    page.wait_for_selector(".overlay .region.suggested")
    sug = [r for r in regions(server, hdl) if r["status"] == "suggested"]
    music = next(r for r in sug if r["kind"] == "music")
    page.get_by_text("Regions", exact=True).first.click()
    _click_region(page, music["id"])
    page.wait_for_selector("[data-testid=suggestion-actions]")
    page.keyboard.press("a")
    page.wait_for_function(f"() => !document.querySelector(\"[data-region='{music['id']}']\").classList.contains('suggested')")
    assert next(r for r in regions(server, hdl) if r["id"] == music["id"])["status"] == "confirmed"
    cust = next(r for r in sug if r["kind"] == "custos")
    page.locator(f"[data-testid=region-list] li[data-region='{cust['id']}']").click()
    page.keyboard.press("x")
    page.wait_for_function(f"() => !document.querySelector(\"[data-region='{cust['id']}']\")")
    assert all(r["id"] != cust["id"] for r in regions(server, hdl))
    page.keyboard.press("Control+z")                     # the rejected suggestion comes back as it was
    page.wait_for_selector(f".overlay .region.suggested[data-region='{cust['id']}']")
    back = next(r for r in regions(server, hdl) if r["id"] == cust["id"])
    assert back["status"] == "suggested" and back["confidence"] == cust["confidence"]
    page.keyboard.press("Control+z")                     # and the accepted one is a suggestion again
    page.wait_for_function(f"() => document.querySelector(\"[data-region='{music['id']}']\").classList.contains('suggested')")
    # bulk accept at >= 90 %
    page.select_option("[data-testid=min-conf]", "0.9")
    page.click("[data-testid=accept-all]")
    n90 = sum(1 for r in sug if r["confidence"] >= 0.9)
    page.wait_for_function(f"() => document.querySelectorAll('.overlay .region:not(.suggested)').length >= {n90}")
    assert sum(1 for r in regions(server, hdl) if r["status"] == "confirmed") == n90
    shots = os.environ.get("LODOVICO_SCREENSHOTS")
    if shots:
        page.screenshot(path=os.path.join(shots, "lodovico-ui-find-staves.png"))


def test_rejected_suggestion_stays_rejected_and_can_be_forgotten(page, server):
    path, hdl = make_fixture_project(server, "reject", "onb/gabrieli_ss1597_c32.jpg")
    open_in_ui(page, path)
    page.click("[data-testid=detect]")
    page.wait_for_selector(".overlay .region.suggested", timeout=60000)
    sug = [r for r in regions(server, hdl) if r["status"] == "suggested"]
    cust = next(r for r in sug if r["kind"] == "custos")
    page.get_by_text("Regions", exact=True).first.click()
    page.locator(f"[data-testid=region-list] li[data-region='{cust['id']}']").click()
    page.keyboard.press("x")
    page.wait_for_selector("[data-testid=forget-rejected]")
    assert "1 rejected" in page.inner_text("[data-testid=forget-rejected]")
    page.click("[data-testid=detect]")                    # detect again: the rejected one is not back
    for _ in range(600):
        jobs = api(server, "GET", "/api/jobs").json()
        if all(j["status"] in ("done", "failed", "cancelled") for j in jobs):
            break
        time.sleep(0.1)
    page.wait_for_timeout(500)
    again = [r for r in regions(server, hdl) if r["status"] == "suggested"]
    box = lambda r: (r["kind"], r["x"], r["y"], r["w"], r["h"])
    assert len(again) == len(sug) - 1 and box(cust) not in {box(r) for r in again}
    page.click("[data-testid=forget-rejected]")
    page.wait_for_selector("[data-testid=forget-rejected]", state="detached")
    page.click("[data-testid=detect]")
    page.wait_for_function(f"() => document.querySelectorAll('.overlay .region.suggested').length === {len(sug)}",
                           timeout=60000)


def test_upside_down_page_is_flagged_and_turned_on_request(page, server):
    import io

    from PIL import Image

    from conftest import FIXTURES
    with Image.open(FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg") as im:
        buf = io.BytesIO()
        im.convert("L").transpose(Image.Transpose.ROTATE_180).save(buf, format="PNG")
    path, hdl = make_fixture_project(server, "upside", "onb/gabrieli_ss1597_c32.jpg", content=buf.getvalue())
    open_in_ui(page, path)
    page.click("[data-testid=detect]")
    page.wait_for_selector("[data-testid=layout-warnings]", timeout=60000)
    assert "upside down" in page.inner_text("[data-testid=layout-warnings]")
    pg = api(server, "GET", f"/api/p/{hdl}").json()["pages"][0]
    assert pg.get("turned", 0) == 0                       # flagged, never turned by itself
    shots = os.environ.get("LODOVICO_SCREENSHOTS")
    if shots:
        page.screenshot(path=os.path.join(shots, "lodovico-ui-upside-down.png"))
    page.click("[data-testid=turn-page]")
    page.wait_for_selector("[data-testid=layout-warnings]", state="detached", timeout=60000)
    for _ in range(600):
        pg = api(server, "GET", f"/api/p/{hdl}").json()["pages"][0]
        if pg.get("turned") == 180:
            break
        time.sleep(0.1)
    assert pg["turned"] == 180
    page.click("[data-testid=detect]")
    page.wait_for_selector("[data-testid=stafflines] polyline", timeout=60000)
    page.wait_for_timeout(500)
    assert page.locator("[data-testid=layout-warnings]").count() == 0


def test_symbol_class_and_licence(page, server):
    path, hdl = make_project(server, "sym")
    open_in_ui(page, path)
    page.select_option("[data-testid=new-kind]", "symbol")
    page.select_option("[data-testid=new-cls]", "note.semibrevis")
    b = overlay_box(page)
    page.keyboard.press("r")
    x0, y0 = b["x"] + b["width"] * 0.4, b["y"] + b["height"] * 0.4
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x0 + 30, y0 + 30, steps=5)
    page.mouse.up()
    page.wait_for_selector("[data-testid=region-cls]")
    r = regions(server, hdl)[0]
    assert r["kind"] == "symbol" and r["cls"] == "note.semibrevis"
    page.select_option("[data-testid=region-cls]", "accid.flat")
    page.wait_for_function("() => document.querySelector('[data-testid=region-cls]').value === 'accid.flat'")
    for _ in range(50):
        if regions(server, hdl)[0]["cls"] == "accid.flat":
            break
        time.sleep(0.1)
    assert regions(server, hdl)[0]["cls"] == "accid.flat"
    # record a licence in the Project pane; the Pages pane shows the badge
    page.get_by_text("Project", exact=True).first.click()
    page.locator("[data-testid=rights] summary").click()
    page.select_option("[data-testid=rights-licence]", "CC-BY-NC-4.0")
    page.click("[data-testid=rights-save]")
    page.wait_for_function("() => document.body.innerText.includes('CC-BY-NC-4.0 · NC')")
    src = api(server, "GET", f"/api/p/{hdl}/sources").json()[0]
    assert src["rights"]["licence"] == "CC-BY-NC-4.0" and src["rights"]["commercial"] is False


def test_find_symbols_suggestions_accept_reject(page, server):
    path, hdl = make_fixture_project(server, "symbols", "bsb/frottole1-2r.jpg")
    # This test checks the symbol-box reader, which remains available.
    api(server, "PUT", f"/api/p/{hdl}/recogniser", json={"recogniser": "detector"}).raise_for_status()
    open_in_ui(page, path)
    page.click("[data-testid=detect]")
    page.wait_for_selector("[data-testid=stafflines] polyline", timeout=60000)
    page.wait_for_selector(".overlay .region.suggested")
    n_layout = sum(1 for r in regions(server, hdl) if r["status"] == "suggested")
    page.click("[data-testid=detect-symbols]")
    for _ in range(1200):
        if any(r["kind"] == "symbol" for r in regions(server, hdl)):
            break
        time.sleep(0.05)
    syms = [r for r in regions(server, hdl) if r["kind"] == "symbol"]
    assert len(syms) > 20 and all(r["status"] == "suggested" and r["origin"] == "symbols-1" and r["cls"] for r in syms)
    assert sum(1 for r in regions(server, hdl) if r["status"] == "suggested") == n_layout + len(syms)
    page.wait_for_selector(f".overlay .region.suggested[data-region='{syms[0]['id']}']")
    page.get_by_text("Regions", exact=True).first.click()
    page.locator(f"[data-testid=region-list] li[data-region='{syms[0]['id']}']").click()
    page.keyboard.press("a")
    page.wait_for_function(f"() => !document.querySelector(\"[data-region='{syms[0]['id']}']\").classList.contains('suggested')")
    page.locator(f"[data-testid=region-list] li[data-region='{syms[1]['id']}']").click()
    page.keyboard.press("x")
    page.wait_for_function(f"() => !document.querySelector(\"[data-region='{syms[1]['id']}']\")")
    now = {r["id"]: r for r in regions(server, hdl)}
    assert now[syms[0]["id"]]["status"] == "confirmed" and syms[1]["id"] not in now
    shots = os.environ.get("LODOVICO_SCREENSHOTS")
    if shots:
        page.screenshot(path=os.path.join(shots, "lodovico-ui-find-symbols.png"))
        for _ in range(3):
            page.click("button[title='Zoom in (+)']")
        page.wait_for_timeout(2500)     # let the zoom animation and the overlay settle
        page.screenshot(path=os.path.join(shots, "lodovico-ui-find-symbols-zoomed.png"))


# ------------------------------------------------- correcting the reading (GAB-10)
SW, SH, STOP, SSP = 1200, 400, 150, 20        # staff image: top line y=150, space 20


def _staff_png():
    import io

    import numpy as np
    from PIL import Image
    a = np.full((SH, SW), 250, np.uint8)
    for i in range(5):
        a[STOP + i * SSP - 1:STOP + i * SSP + 1, 50:1150] = 30
    b = io.BytesIO()
    Image.fromarray(a).save(b, "PNG")
    return b.getvalue()


def _ypos(pos):
    return STOP + 4 * SSP - pos * SSP / 2


def test_symbol_corrections_in_the_screens(page, server):
    import json as _json

    from lodovico.detect import analysis_file
    from lodovico.project import Project
    path = server["base"] / "corr"
    hdl = api(server, "POST", "/api/session/create", json={"path": str(path), "title": "corr"}).json()["handle"]
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name=staff.png", content=_staff_png()).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    p = Project.open(path)
    pg = p.data.pages[0]
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": SW, "height": SH, "skew_deg": 0, "staff_space": SSP, "warnings": [], "systems": [[0]],
        "staves": [{"lines": [[[50, STOP + i * SSP], [1150, STOP + i * SSP]] for i in range(5)],
                    "x0": 50, "x1": 1150, "spacing": SSP, "confidence": 1}]}}))
    mk = lambda **b: api(server, "POST", f"/api/p/{hdl}/regions", json={"page": pg.id, "kind": "symbol", **b}).json()
    clef = mk(box=[60, STOP + SSP, 22, 2 * SSP], cls="clef.C", origin="symbols-1", status="suggested", confidence=0.9)
    mk(box=[120, int(_ypos(0)) - 9, 24, 18], cls="note.brevis", origin="symbols-1", status="suggested", confidence=0.9)
    acc = mk(box=[300, int(_ypos(3)) - 20, 14, 40], cls="accid.flat", origin="symbols-1", status="suggested", confidence=0.8)
    sugg = mk(box=[330, int(_ypos(3)) - 9, 24, 18], cls="note.minima", origin="symbols-1", status="suggested", confidence=0.6)
    open_in_ui(page, str(path))
    # image -> screen, from the clef's box on the screen
    cb = page.locator(f"g[data-region={clef['id']}] rect.body").bounding_box()
    s = cb["width"] / 22
    to_screen = lambda x, y: (cb["x"] + (x - 60) * s, cb["y"] + (y - (STOP + SSP)) * s)

    def reg(rid):
        return next((r for r in regions(server, hdl) if r["id"] == rid), None)

    # 1. add the missed long by a click on its head (on the second line, position 2)
    page.keyboard.press("e")
    page.click("[data-testid='palette-note.longa']")
    page.mouse.click(*to_screen(700, _ypos(2)))
    page.wait_for_selector("[data-testid=symbol-correction]")
    added = [r for r in regions(server, hdl) if r["cls"] == "note.longa"]
    assert len(added) == 1 and added[0]["pos"] == 2 and added[0]["origin"] == "user-click" and added[0]["edited"]
    lid = added[0]["id"]
    page.wait_for_function("() => /Reads\\s+\\S+/.test(document.querySelector('[data-testid=symbol-reading]')?.textContent || '')")
    first = page.inner_text("[data-testid=symbol-reading]")
    # 2. pitch up a step, undo, redo
    page.keyboard.press("ArrowUp")
    page.wait_for_timeout(400)
    assert reg(lid)["pos"] == 3
    page.wait_for_function("t => document.querySelector('[data-testid=symbol-reading]').textContent !== t", arg=first)
    page.keyboard.press("Control+z")
    page.wait_for_timeout(400)
    assert reg(lid)["pos"] == 2
    page.keyboard.press("Control+Shift+z")
    page.wait_for_timeout(400)
    assert reg(lid)["pos"] == 3
    # 3. value: one shorter (Alt+Down), and a dot after it (D)
    page.keyboard.press("Alt+ArrowDown")
    page.wait_for_timeout(400)
    assert reg(lid)["cls"] == "note.brevis"
    page.keyboard.press("d")
    page.wait_for_timeout(500)
    dots = [r for r in regions(server, hdl) if r["cls"] == "dot"]
    assert len(dots) == 1 and dots[0]["x"] > reg(lid)["x"] + reg(lid)["w"] - 2
    page.locator(f"[data-testid=region-list] li[data-region={lid}]").click()
    page.keyboard.press("d")                    # D again: the dot goes
    page.wait_for_timeout(500)
    assert not [r for r in regions(server, hdl) if r["cls"] == "dot"]
    # 4. change the type of a found symbol from the palette: it becomes the person's
    page.keyboard.press("v")
    page.locator(f"[data-testid=region-list] li[data-region={sugg['id']}]").click()
    page.click("[data-testid='palette-note.semibrevis']")
    page.wait_for_timeout(400)
    r = reg(sugg["id"])
    assert (r["cls"], r["status"], r["was"], r["origin"]) == ("note.semibrevis", "confirmed", "note.minima", "symbols-1")
    assert "was note.minima" in page.inner_text("[data-testid=provenance]")
    # 5. F: the flat before it unheeded, and back
    page.locator(f"[data-testid=region-list] li[data-region={acc['id']}]").click()
    page.keyboard.press("f")
    page.wait_for_timeout(400)
    assert reg(acc["id"])["heeded"] is False
    page.wait_for_function("() => /unheeded/.test(document.querySelector('[data-testid=symbol-reading]')?.textContent || '')")
    page.keyboard.press("f")
    page.wait_for_timeout(400)
    assert reg(acc["id"])["heeded"] is True
    # 6. delete a false detection; it stays rejected; undo brings it back exactly
    page.locator(f"[data-testid=region-list] li[data-region={sugg['id']}]").click()
    before = reg(sugg["id"])
    page.keyboard.press("Delete")
    page.wait_for_timeout(400)
    assert reg(sugg["id"]) is None
    assert api(server, "GET", f"/api/p/{hdl}").json()["pages"][0]["rejected"] == 1
    page.keyboard.press("Control+z")
    page.wait_for_timeout(400)
    assert reg(sugg["id"]) == before
    assert api(server, "GET", f"/api/p/{hdl}").json()["pages"][0]["rejected"] == 0
    # 7. the correction survives in project.mei with its provenance
    raw = (path / "project.mei").read_text()
    assert "was:note.minima" in raw and "origin:user-click" in raw and "pos:3" in raw


def _wait_region(server, hdl, rid, **want):
    """Poll until a region matches every field in want, or raise."""
    deadline = time.time() + 8
    last = None
    while time.time() < deadline:
        last = next((r for r in regions(server, hdl) if r["id"] == rid), None)
        if last and all(last.get(k) == v for k, v in want.items()):
            return last
        time.sleep(0.05)
    raise AssertionError(f"region {rid} did not become {want}; last={last}")


def test_keyboard_note_input(page, server):
    """N enters note input. Durations, letters, octave, staff steps, rest, dot,
    re-pitch, insert, accidentals and undo all go through as reading corrections."""
    import json as _json

    from lodovico.detect import analysis_file
    from lodovico.project import Project
    path = server["base"] / "notes"
    hdl = api(server, "POST", "/api/session/create", json={"path": str(path), "title": "notes"}).json()["handle"]
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name=staff.png", content=_staff_png()).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    p = Project.open(path)
    pg = p.data.pages[0]
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": SW, "height": SH, "skew_deg": 0, "staff_space": SSP, "warnings": [], "systems": [[0]],
        "staves": [{"lines": [[[50, STOP + i * SSP], [1150, STOP + i * SSP]] for i in range(5)],
                    "x0": 50, "x1": 1150, "spacing": SSP, "confidence": 1}]}}))
    mk = lambda **b: api(server, "POST", f"/api/p/{hdl}/regions", json={"page": pg.id, "kind": "symbol", "origin": "user", **b}).json()
    mk(box=[60, int(_ypos(0)) - 30, 26, 60], cls="clef.C", pos=0)
    note_a = mk(box=[180, int(_ypos(0)) - 9, 24, 18], cls="note.semibrevis", pos=0)
    note_b = mk(box=[300, int(_ypos(0)) - 9, 24, 18], cls="note.semibrevis", pos=0)
    open_in_ui(page, str(path))
    page.locator("[data-testid=viewer]").click()
    page.wait_for_selector("[data-testid=stafflines]", timeout=15000)

    def reg(rid):
        return next((r for r in regions(server, hdl) if r["id"] == rid), None)

    # N shows note input; Escape leaves it; N again toggles it off.
    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input]")
    bar = page.inner_text("[data-testid=note-input]")
    assert "Note input" in bar and "semifusa" in bar and "maxima" in bar
    page.keyboard.press("Escape")
    page.wait_for_selector("[data-testid=note-input]", state="detached")
    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input]")
    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input]", state="detached")

    # Select the first note and enter note input on it.
    page.locator(f"[data-testid=region-list] li[data-region={note_a['id']}]").click()
    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input][data-mode=repitch]")

    # Number keys choose the mensural value. The grave key is the maxima.
    for key, cls in (("3", "note.semifusa"), ("4", "note.fusa"), ("5", "note.semiminima"),
                     ("6", "note.minima"), ("7", "note.semibrevis"), ("8", "note.brevis"),
                     ("9", "note.longa"), ("Backquote", "note.maxima")):
        page.keyboard.press(key)
        _wait_region(server, hdl, note_a["id"], cls=cls)
    page.keyboard.press("6")
    _wait_region(server, hdl, note_a["id"], cls="note.minima")

    # Up is one diatonic staff step. Ctrl+Up is one octave (seven steps). Undo puts the step back.
    page.keyboard.press("ArrowUp")
    _wait_region(server, hdl, note_a["id"], pos=1)
    page.keyboard.press("Control+ArrowUp")
    _wait_region(server, hdl, note_a["id"], pos=8)
    page.keyboard.press("Control+z")
    _wait_region(server, hdl, note_a["id"], pos=1)

    # G re-pitches the selected note to the nearest G and advances to the next note.
    page.keyboard.press("g")
    moved = _wait_region(server, hdl, note_a["id"], pos=4)
    assert moved["intent"] == "reading"
    page.wait_for_function(
        "(id) => document.querySelector(`g[data-region='${id}']`)?.classList.contains('selected')",
        arg=note_b["id"])

    # 0 replaces the selected note with a rest of the current value and leaves insert mode.
    page.keyboard.press("0")
    _wait_region(server, hdl, note_b["id"], cls="rest.minima")
    page.wait_for_selector("[data-testid=note-input][data-mode=insert]")
    page.wait_for_selector("[data-testid=note-cursor]")

    # F inserts a note after the cursor, snapped to the right of the rest.
    page.keyboard.press("f")
    deadline = time.time() + 8
    made = None
    while time.time() < deadline:
        made = next((r for r in regions(server, hdl) if r["cls"] == "note.minima" and r["id"] != note_a["id"]), None)
        if made and made.get("pos") == 3:
            break
        time.sleep(0.05)
    assert made and made["pos"] == 3 and made["x"] > reg(note_b["id"])["x"] + reg(note_b["id"])["w"] - 2
    assert made["intent"] == "reading" and made["origin"] == "user-click"

    # . toggles a dot on that note. Undo removes the dot, then the inserted note.
    page.keyboard.press(".")
    deadline = time.time() + 8
    while time.time() < deadline and not any(r["cls"] == "dot" for r in regions(server, hdl)):
        time.sleep(0.05)
    assert any(r["cls"] == "dot" for r in regions(server, hdl))
    page.keyboard.press("Control+z")
    deadline = time.time() + 8
    while time.time() < deadline and any(r["cls"] == "dot" for r in regions(server, hdl)):
        time.sleep(0.05)
    assert not any(r["cls"] == "dot" for r in regions(server, hdl))
    page.keyboard.press("Control+z")
    deadline = time.time() + 8
    while time.time() < deadline and any(r["id"] == made["id"] for r in regions(server, hdl)):
        time.sleep(0.05)
    assert reg(made["id"]) is None

    # = toggles a sharp on the selected note; pressing it again removes it. - sets a flat. Undo removes that.
    page.locator(f"[data-testid=region-list] li[data-region={note_a['id']}]").click()
    page.keyboard.press("=")
    deadline = time.time() + 8
    sharp = None
    while time.time() < deadline:
        sharp = next((r for r in regions(server, hdl) if r["cls"] == "accid.sharp"), None)
        if sharp:
            break
        time.sleep(0.05)
    assert sharp and sharp["intent"] == "reading" and sharp["x"] < reg(note_a["id"])["x"]
    page.keyboard.press("=")
    deadline = time.time() + 8
    while time.time() < deadline and any(r["cls"] == "accid.sharp" for r in regions(server, hdl)):
        time.sleep(0.05)
    assert not any(r["cls"] == "accid.sharp" for r in regions(server, hdl))
    page.keyboard.press("-")
    deadline = time.time() + 8
    flat = None
    while time.time() < deadline:
        flat = next((r for r in regions(server, hdl) if r["cls"] == "accid.flat"), None)
        if flat:
            break
        time.sleep(0.05)
    assert flat and flat["intent"] == "reading"
    page.keyboard.press("Control+z")
    deadline = time.time() + 8
    while time.time() < deadline and any(r["cls"] == "accid.flat" for r in regions(server, hdl)):
        time.sleep(0.05)
    assert not any(r["cls"] == "accid.flat" for r in regions(server, hdl))

    # The apostrophe toggles a natural, and Escape leaves note input.
    page.keyboard.press("'")
    deadline = time.time() + 8
    while time.time() < deadline and not any(r["cls"] == "accid.natural" for r in regions(server, hdl)):
        time.sleep(0.05)
    assert any(r["cls"] == "accid.natural" for r in regions(server, hdl))
    page.keyboard.press("Escape")
    page.wait_for_selector("[data-testid=note-input]", state="detached")
    # Outside note input, 6 is a region kind again, not a duration. The note is unchanged.
    held = reg(note_a["id"])["cls"]
    page.keyboard.press("6")
    time.sleep(0.3)
    assert reg(note_a["id"])["cls"] == held


# ---------------------------------------------------------------- .lodovico: Save as / Open
def _screens_dir():
    d = os.environ.get("LODOVICO_SCREENSHOTS") or os.path.join(tempfile.gettempdir(), "lodovico-screenshots")
    os.makedirs(d, exist_ok=True)
    return d


def _shot(pg, name, note):
    """Optional screenshot, written to LODOVICO_SCREENSHOTS or a temporary folder."""
    screens = _screens_dir()
    fn = f"{time.strftime('%Y%m%d-%H%M')}-{name}.png"
    pg.screenshot(path=os.path.join(screens, fn))
    log = os.path.join(screens, "log.sh")
    if os.path.isfile(log):
        os.system(f'{log} "{note}" {fn}')


def _open_project_pane(pg):
    pg.get_by_text("Project", exact=True).first.click()
    pg.wait_for_selector("[data-testid=lodovico-file]")


def test_save_as_and_open_lodovico(page, server, tmp_path):
    path, hdl = make_project(server, "book-save", 600, 400)
    api(server, "POST", f"/api/p/{hdl}/regions", json={"page": "p-0001", "box": [20, 20, 200, 100], "label": "Cantus"}).raise_for_status()
    open_in_ui(page, path)
    _open_project_pane(page)
    with page.expect_download(timeout=30000) as dl:
        page.click("[data-testid=save-lodovico]")
    d = dl.value
    assert d.suggested_filename == "book-save.lodovico"
    saved = tmp_path / d.suggested_filename
    d.save_as(saved)
    page.wait_for_selector("text=Saved 'book-save.lodovico'")
    _shot(page, "lodovico-saveas", "Save as .lodovico: the file is made and downloaded (toast)")
    import zipfile
    with zipfile.ZipFile(saved) as z:
        assert z.infolist()[0].filename == "mimetype"
    # Open it as a new project
    page.set_input_files("[data-testid=open-lodovico-input]", str(saved))
    page.wait_for_selector("[data-testid=lodovico-confirm]", timeout=30000)
    dest = str(server["base"] / "book-opened")
    page.fill("[data-testid=lodovico-dest]", dest)
    assert "1 page(s)" in page.inner_text("[data-testid=lodovico-confirm]")
    _shot(page, "lodovico-open", "Open .lodovico: the file is checked and a new folder name is asked for")
    page.click("[data-testid=lodovico-open-confirm]")
    page.wait_for_function("(p) => document.querySelector('[data-testid=project-title]')?.innerText.includes(p)", arg="book-opened", timeout=30000)
    hdl2 = api(server, "POST", "/api/session/open", json={"path": dest}).json()["handle"]
    state = api(server, "GET", f"/api/p/{hdl2}").json()
    assert len(state["regions"]) == 1 and state["regions"][0]["label"] == "Cantus"
    _shot(page, "lodovico-opened", "Open .lodovico: the copy is open as a new project (corrections kept)")
    # Opening the same file into the same folder is refused, never overwritten
    page.set_input_files("[data-testid=open-lodovico-input]", str(saved))
    page.wait_for_selector("[data-testid=lodovico-confirm]", timeout=30000)
    page.fill("[data-testid=lodovico-dest]", dest)
    page.click("[data-testid=lodovico-open-confirm]")
    page.wait_for_selector("[data-testid=lodovico-confirm] p.err", timeout=15000)
    assert page.input_value("[data-testid=lodovico-dest]").endswith("book-opened 2")
    _shot(page, "lodovico-open-exists", "Open .lodovico: an existing project is never overwritten; a new name is suggested")
    page.click("[data-testid=lodovico-cancel]")


def test_open_bad_lodovico_files_show_plain_errors(page, server, tmp_path):
    path, hdl = make_project(server, "book-bad", 300, 200)
    open_in_ui(page, path)
    _open_project_pane(page)
    junk = tmp_path / "junk.lodovico"
    junk.write_bytes(b"this is not a project at all")
    page.set_input_files("[data-testid=open-lodovico-input]", str(junk))
    page.wait_for_selector("[data-testid=lodovico-error]", timeout=15000)
    assert "not a Lodovico project file" in page.inner_text("[data-testid=lodovico-error]")
    _shot(page, "lodovico-open-bad", "Open .lodovico: a wrong file gets a plain-language error")
    page.click("[data-testid=lodovico-error] button")
    empty = tmp_path / "empty.lodovico"
    empty.write_bytes(b"")
    page.set_input_files("[data-testid=open-lodovico-input]", str(empty))
    page.wait_for_selector("text=is empty", timeout=15000)
    # the screens are still fine
    assert api(server, "GET", "/health").json()["ok"]
    page.click("[data-testid=lodovico-error] button")


def test_drop_lodovico_on_project_pane(page, server, tmp_path):
    path, hdl = make_project(server, "book-drop", 300, 200)
    open_in_ui(page, path)
    _open_project_pane(page)
    r = api(server, "POST", f"/api/p/{hdl}/export/lodovico", json={})
    jid = r.json()["id"]
    for _ in range(200):
        j = api(server, "GET", f"/api/jobs/{jid}").json()
        if j["status"] == "done":
            break
        time.sleep(0.05)
    content = api(server, "GET", f"/api/exports/{j['result']['download']}").content
    import base64
    b64 = base64.b64encode(content).decode()
    page.evaluate("""async (b64) => {
        const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
        const dt = new DataTransfer();
        dt.items.add(new File([bin], 'dropped.lodovico'));
        const el = document.querySelector('[data-testid=projectpane]');
        el.dispatchEvent(new DragEvent('dragover', {dataTransfer: dt, bubbles: true, cancelable: true}));
        el.dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true}));
    }""", b64)
    page.wait_for_selector("[data-testid=lodovico-confirm]", timeout=30000)
    assert "1 page(s)" in page.inner_text("[data-testid=lodovico-confirm]")
    page.click("[data-testid=lodovico-cancel]")
    page.wait_for_selector("[data-testid=lodovico-confirm]", state="detached")


def test_staff_reader_choice_and_source_error(page, server):
    """The whole-staff reader is a choice next to the box detector, and a symbol
    can be marked as a misreading or as a source error."""
    path, hdl = make_project(server, "reader-choice", 800, 400)
    state = api(server, "GET", f"/api/p/{hdl}").json()
    assert state["reader"]["recogniser"] == "staff-ctc" and state["reader"]["learn"] is False
    pg = state["pages"][0]["id"]
    made = api(server, "POST", f"/api/p/{hdl}/regions", json={
        "page": pg, "box": [40, 40, 20, 16], "kind": "symbol", "cls": "note.minima",
        "origin": "symbols-1", "status": "suggested", "confidence": 0.8}).json()
    open_in_ui(page, path)
    page.wait_for_selector("[data-testid=recogniser]")
    page.select_option("[data-testid=recogniser]", "staff-ctc")
    page.wait_for_timeout(500)
    assert api(server, "GET", f"/api/p/{hdl}").json()["reader"]["recogniser"] == "staff-ctc"
    page.click("[data-testid=learn-recogniser]")
    page.wait_for_timeout(500)
    assert api(server, "GET", f"/api/p/{hdl}").json()["reader"]["learn"] is True
    page.click("[data-testid=learn-recogniser]")
    page.wait_for_timeout(500)
    assert api(server, "GET", f"/api/p/{hdl}").json()["reader"]["learn"] is False
    page.wait_for_selector(f"[data-testid=region-list] li[data-region={made['id']}]", timeout=10000)
    page.locator(f"[data-testid=region-list] li[data-region={made['id']}]").click()
    page.wait_for_selector("[data-testid=intent-emendation]")
    page.click("[data-testid=intent-emendation]")
    page.wait_for_timeout(500)
    body = api(server, "GET", f"/api/p/{hdl}").json()
    reg = next(r for r in body["regions"] if r["id"] == made["id"])
    assert reg["intent"] == "emendation"
    assert "source is wrong" in page.inner_text("[data-testid=provenance]")
    page.click("[data-testid=intent-reading]")
    page.wait_for_timeout(500)
    reg = next(r for r in api(server, "GET", f"/api/p/{hdl}").json()["regions"] if r["id"] == made["id"])
    assert reg["intent"] == "reading"


def _overlay_scale(page):
    return float(page.locator("[data-testid=overlay]").get_attribute("data-image-scale"))


def _wheel(page, x, y, dx, dy):
    session = page.context.new_cdp_session(page)
    try:
        session.send("Input.dispatchMouseEvent", {
            "type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy,
        })
    finally:
        session.detach()


def _ctrl_wheel(page, x, y, dy):
    """Ctrl+wheel as the page receives it. Chrome turns a trackpad pinch into the same event.

    Headless Chrome keeps a trusted Ctrl+wheel for itself and does not zoom the
    page either, so the event is sent to the element under the pointer.
    """
    page.mouse.move(x, y)
    return page.evaluate("""([x, y, dy]) => {
        const wrap = document.querySelector('[data-testid=viewer]');
        const hit = document.elementFromPoint(x, y);
        const target = hit && wrap.contains(hit) ? hit : wrap;
        let prevented = false;
        const note = (e) => { prevented = e.defaultPrevented; };
        wrap.addEventListener('wheel', note, true);
        target.dispatchEvent(new WheelEvent('wheel', {
            bubbles: true, cancelable: true, ctrlKey: true, deltaY: dy, clientX: x, clientY: y
        }));
        wrap.removeEventListener('wheel', note, true);
        return prevented;
    }""", [x, y, dy])


def test_ctrl_wheel_zooms_the_image_not_the_page(page, server):
    """Ctrl+wheel (and the same gesture in draw mode) zooms the page image about the pointer.
    The browser's own page zoom stays put. A plain wheel pans instead of zooming."""
    path, hdl = make_project(server, "wheelzoom", 1600, 1000)
    api(server, "POST", f"/api/p/{hdl}/regions", json={
        "page": "p-0001", "box": [70, 60, 80, 54], "kind": "music"}).raise_for_status()
    open_in_ui(page, path)
    page.wait_for_function("() => parseFloat(document.querySelector('[data-testid=overlay]')?.dataset.imageScale) > 0")
    box = page.locator("[data-testid=viewer]").bounding_box()
    body = page.locator("g.region rect.body").bounding_box()
    cx, cy = body["x"] + body["width"] / 2, body["y"] + body["height"] / 2
    s0 = _overlay_scale(page)
    page_zoom = page.evaluate("() => window.visualViewport.scale")
    assert _ctrl_wheel(page, cx, cy, -400) is True
    page.wait_for_function(
        "(s) => parseFloat(document.querySelector('[data-testid=overlay]').dataset.imageScale) > s * 1.2",
        arg=s0)
    assert abs(page.evaluate("() => window.visualViewport.scale") - page_zoom) < 0.02
    body = page.locator("g.region rect.body").bounding_box()
    assert abs((body["x"] + body["width"] / 2) - cx) < 16
    assert abs((body["y"] + body["height"] / 2) - cy) < 16

    px, py = box["x"] + box["width"] * 0.62, box["y"] + box["height"] * 0.42
    y0 = float(page.locator("[data-testid=overlay]").get_attribute("data-image-oy"))
    held = _overlay_scale(page)
    _wheel(page, px, py, 0, 220)
    page.wait_for_timeout(200)
    assert abs(_overlay_scale(page) - held) / held < 0.03
    assert abs(float(page.locator("[data-testid=overlay]").get_attribute("data-image-oy")) - y0) > 4

    # Draw mode covers the image with the capture rect. Ctrl+wheel must still zoom only the image.
    page.keyboard.press("r")
    page.wait_for_selector("[data-testid=draw-surface]")
    s1 = _overlay_scale(page)
    assert _ctrl_wheel(page, box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.55, -200) is True
    page.wait_for_function(
        "(s) => parseFloat(document.querySelector('[data-testid=overlay]').dataset.imageScale) > s * 1.08",
        arg=s1)
    assert abs(page.evaluate("() => window.visualViewport.scale") - page_zoom) < 0.02


def test_shadow_note_snaps_ledgers_and_places(page, server):
    """In note entry a light-blue shadow follows the pointer, snaps to the staff,
    grows ledger lines, and a click stores that staff position."""
    import json as _json

    from lodovico.detect import analysis_file
    from lodovico.project import Project

    path = server["base"] / "shadow"
    hdl = api(server, "POST", "/api/session/create", json={"path": str(path), "title": "shadow"}).json()["handle"]
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name=staff.png", content=_staff_png()).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    p = Project.open(path)
    pg = p.data.pages[0]
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": SW, "height": SH, "skew_deg": 0, "staff_space": SSP, "warnings": [], "systems": [[0]],
        "staves": [{"lines": [[[50, STOP + i * SSP], [1150, STOP + i * SSP]] for i in range(5)],
                    "x0": 50, "x1": 1150, "spacing": SSP, "confidence": 1}]}}))
    api(server, "POST", f"/api/p/{hdl}/regions", json={
        "page": pg.id, "box": [60, STOP + SSP, 22, 2 * SSP], "kind": "symbol", "cls": "clef.C",
        "origin": "symbols-1", "status": "confirmed", "confidence": 0.9}).raise_for_status()
    open_in_ui(page, str(path))
    page.wait_for_function("() => document.querySelectorAll('[data-testid=stafflines] polyline').length >= 5")
    for _ in range(2):
        page.click("button[title='Zoom in (+)']")
        page.wait_for_timeout(700)

    def line_xy(i):
        raw = page.locator("[data-testid=stafflines] polyline").nth(i).get_attribute("points")
        x, y = raw.split()[0].split(",")
        return float(x), float(y)

    x_at_50, top = line_xy(0)
    scale = (line_xy(1)[1] - top) / SSP
    origin = page.locator("[data-testid=overlay]").bounding_box()

    def screen(ix, iy):
        return origin["x"] + x_at_50 + (ix - 50) * scale, origin["y"] + top + (iy - STOP) * scale

    page.mouse.move(*screen(700, _ypos(4)))
    page.wait_for_timeout(80)
    assert page.locator("[data-testid=shadow-note]").count() == 0

    page.keyboard.press("e")
    page.click("[data-testid='palette-note.minima']")
    pointer = screen(700, _ypos(4) + 4)
    page.mouse.move(*pointer)
    page.wait_for_selector("[data-testid=shadow-note]")
    assert page.locator("[data-testid=shadow-note]").get_attribute("data-pos") == "4"
    head = page.locator("[data-testid=shadow-head]").bounding_box()
    hy = head["y"] + head["height"] / 2
    line_y = screen(700, _ypos(4))[1]
    assert abs(hy - line_y) < abs(pointer[1] - line_y)
    assert abs(hy - line_y) <= 4

    page.mouse.move(*screen(720, _ypos(12)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '12'")
    assert page.locator("[data-testid=shadow-ledger]").count() == 2

    page.mouse.click(*screen(720, _ypos(12)))
    page.wait_for_timeout(500)
    added = [r for r in regions(server, hdl) if r["cls"] == "note.minima" and r["origin"] == "user-click"]
    assert len(added) == 1 and added[0]["pos"] == 12 and added[0]["edited"]
    page.wait_for_function(
        "() => /Reads\\s+[A-G]/.test(document.querySelector('[data-testid=symbol-reading]')?.textContent || '')")
    reading = page.inner_text("[data-testid=symbol-reading]")
    assert "position 12" in reading and "set by you" in reading

    page.mouse.move(*screen(700, 15))
    page.wait_for_timeout(80)
    assert page.locator("[data-testid=shadow-note]").count() == 0
    page.mouse.move(*screen(700, _ypos(6)))
    page.wait_for_selector("[data-testid=shadow-note]")
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    assert page.locator("[data-testid=shadow-note]").count() == 0
    page.mouse.move(*screen(740, _ypos(2)))
    page.wait_for_timeout(80)
    assert page.locator("[data-testid=shadow-note]").count() == 0

    page.keyboard.press("e")
    page.click("[data-testid='palette-rest.minima']")
    page.mouse.move(*screen(820, _ypos(8)))
    page.wait_for_selector("[data-testid=shadow-note]")
    assert page.locator("[data-testid=shadow-note]").get_attribute("data-pos") == "8"

    page.click("[data-testid='palette-clef.C']")
    page.mouse.move(*screen(760, _ypos(4)))
    page.wait_for_selector("[data-testid=shadow-note]")
    assert page.locator("[data-testid=shadow-note]").get_attribute("data-pos") == "4"
    page.keyboard.press("Escape")


def test_symbols_snap_on_the_staff_and_alt_is_free(page, server):
    """Rests, clefs, custodes and accidentals snap to a line or space, including
    ledger lines. Sideways they snap to a half-space grid and to a neighbour.
    Alt places the sign exactly where the pointer is."""
    import json as _json

    from lodovico.detect import analysis_file
    from lodovico.project import Project

    path = server["base"] / "snapall"
    hdl = api(server, "POST", "/api/session/create", json={"path": str(path), "title": "snap"}).json()["handle"]
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name=staff.png", content=_staff_png()).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    p = Project.open(path)
    pg = p.data.pages[0]
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": SW, "height": SH, "skew_deg": 0, "staff_space": SSP, "warnings": [], "systems": [[0]],
        "staves": [{"lines": [[[50, STOP + i * SSP], [1150, STOP + i * SSP]] for i in range(5)],
                    "x0": 50, "x1": 1150, "spacing": SSP, "confidence": 1}]}}))
    open_in_ui(page, str(path))
    page.wait_for_function("() => document.querySelectorAll('[data-testid=stafflines] polyline').length >= 5")
    for _ in range(2):
        page.click("button[title='Zoom in (+)']")
        page.wait_for_timeout(700)

    def line_xy(i):
        raw = page.locator("[data-testid=stafflines] polyline").nth(i).get_attribute("points")
        x, y = raw.split()[0].split(",")
        return float(x), float(y)

    x_at_50, top = line_xy(0)
    scale = (line_xy(1)[1] - top) / SSP
    origin = page.locator("[data-testid=overlay]").bounding_box()

    def screen(ix, iy):
        return origin["x"] + x_at_50 + (ix - 50) * scale, origin["y"] + top + (iy - STOP) * scale

    def shadow():
        return page.locator("[data-testid=shadow-note]")

    page.keyboard.press("e")

    # a rest above or below the staff moves to the nearest allowed line inside it
    page.click("[data-testid='palette-rest.minima']")
    page.mouse.move(*screen(480, _ypos(12)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '6'")
    assert page.locator("[data-testid=shadow-ledger]").count() == 0
    head = page.locator("[data-testid=shadow-head]").bounding_box()
    assert abs((head["y"] + head["height"] / 2) - screen(480, _ypos(6))[1]) <= 4
    page.mouse.click(*screen(480, _ypos(12)))
    page.wait_for_timeout(400)
    high = [r for r in regions(server, hdl) if r["cls"] == "rest.minima"]
    assert len(high) == 1 and high[0]["pos"] == 6 and high[0]["intent"] == "reading"
    assert abs((high[0]["y"] + high[0]["h"] / 2) - _ypos(6)) <= 2

    page.mouse.move(*screen(540, _ypos(-4)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '0'")
    assert page.locator("[data-testid=shadow-ledger]").count() == 0
    page.mouse.click(*screen(360, _ypos(-4)))
    page.wait_for_timeout(400)
    lows = [r for r in regions(server, hdl) if r["cls"] == "rest.minima" and r["pos"] == 0]
    assert len(lows) == 1
    assert abs((lows[0]["y"] + lows[0]["h"] / 2) - _ypos(0)) <= 2
    reading = api(server, "GET", f"/api/p/{hdl}/pages/{pg.id}/reading").json()
    for rid in (high[0]["id"], lows[0]["id"]):
        assert not reading["symbols"][rid].get("pitch")

    # clef snaps from a space onto a line; custos and a sharp keep a space
    page.click("[data-testid='palette-clef.C']")
    page.wait_for_timeout(400)
    # The view can still be settling after the zoom; read the staff again.
    x_at_50, top = line_xy(0)
    scale = (line_xy(1)[1] - top) / SSP
    origin = page.locator("[data-testid=overlay]").bounding_box()
    page.mouse.move(*screen(600, _ypos(5)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '6'")
    assert abs(float(shadow().get_attribute("data-iy")) - _ypos(6)) <= 1
    page.mouse.click(*screen(600, _ypos(5)))
    page.wait_for_timeout(400)
    clef = [r for r in regions(server, hdl) if r["cls"] == "clef.C"]
    assert len(clef) == 1 and clef[0]["pos"] == 6

    page.click("[data-testid='palette-custos']")
    page.mouse.move(*screen(660, _ypos(3)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '3'")
    page.mouse.click(*screen(660, _ypos(3)))
    page.wait_for_timeout(300)
    custos = [r for r in regions(server, hdl) if r["cls"] == "custos"]
    assert len(custos) == 1 and custos[0]["pos"] == 3

    page.click("[data-testid='palette-accid.sharp']")
    page.mouse.move(*screen(720, _ypos(1)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '1'")
    page.mouse.click(*screen(720, _ypos(1)))
    page.wait_for_timeout(300)
    sharp = [r for r in regions(server, hdl) if r["cls"] == "accid.sharp"]
    assert len(sharp) == 1 and sharp[0]["pos"] == 1

    page.click("[data-testid='palette-dot']")
    page.mouse.move(*screen(760, _ypos(7)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '7'")

    page.click("[data-testid='palette-fermata']")
    page.mouse.move(*screen(800, _ypos(8)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.pos === '8'")

    # horizontal grid: 703 is not on the half-space grid (50, 60, 70, …), so it goes to 700
    page.click("[data-testid='palette-note.minima']")
    page.mouse.move(*screen(703, _ypos(4)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.ix === '700'")
    page.mouse.click(*screen(703, _ypos(4)))
    page.wait_for_timeout(300)
    note = [r for r in regions(server, hdl) if r["cls"] == "note.minima"]
    assert len(note) == 1
    assert abs((note[0]["x"] + note[0]["w"] / 2) - 700) <= 1

    # magnetic: a rest placed 6px from that note's centre locks to the note, not the grid (710)
    page.click("[data-testid='palette-rest.semibrevis']")
    page.mouse.move(*screen(706, _ypos(2)))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.ix === '700'")
    page.mouse.click(*screen(706, _ypos(2)))
    page.wait_for_timeout(300)
    stacked = [r for r in regions(server, hdl) if r["cls"] == "rest.semibrevis"]
    assert len(stacked) == 1
    assert abs((stacked[0]["x"] + stacked[0]["w"] / 2) - 700) <= 1

    # Alt: no vertical snap and no horizontal snap
    page.click("[data-testid='palette-rest.minima']")
    page.keyboard.down("Alt")
    page.mouse.move(*screen(743, _ypos(4) + 6))
    page.wait_for_function("() => document.querySelector('[data-testid=shadow-note]')?.dataset.free === '1'")
    assert shadow().get_attribute("data-pos") == ""
    assert abs(float(shadow().get_attribute("data-ix")) - 743) <= 1
    assert abs(float(shadow().get_attribute("data-iy")) - (_ypos(4) + 6)) <= 1
    page.mouse.click(*screen(743, _ypos(4) + 6))
    page.keyboard.up("Alt")
    page.wait_for_timeout(400)
    free = [r for r in regions(server, hdl) if r["cls"] == "rest.minima" and r["pos"] is None]
    assert len(free) == 1
    assert abs((free[0]["x"] + free[0]["w"] / 2) - 743) <= 2
    assert abs((free[0]["y"] + free[0]["h"] / 2) - (_ypos(4) + 6)) <= 2

    # a ligature still has no shadow
    page.click("[data-testid='palette-ligature.recta']")
    page.mouse.move(*screen(820, _ypos(4)))
    page.wait_for_timeout(80)
    assert shadow().count() == 0


def _inked_staff():
    """Staff lines plus a stem-up minim and a stem-down minim, so the head is not the box middle."""
    import io

    import numpy as np
    from PIL import Image
    a = np.full((SH, SW), 250, np.uint8)
    for i in range(5):
        a[STOP + i * SSP - 1:STOP + i * SSP + 1, 50:1150] = 30

    def diamond(cx, cy, r=8):
        for dy in range(-r, r + 1):
            w = r - abs(dy)
            a[cy + dy, cx - w:cx + w + 1] = 25

    def stem(x, y0, y1):
        lo, hi = min(y0, y1), max(y0, y1)
        a[lo:hi, x:x + 2] = 25

    diamond(180, int(_ypos(2)))
    stem(186, int(_ypos(2)) - 55, int(_ypos(2)))
    diamond(320, int(_ypos(6)))
    stem(314, int(_ypos(6)), int(_ypos(6)) + 55)
    b = io.BytesIO()
    Image.fromarray(a).save(b, "PNG")
    return b.getvalue()


def test_time_sign_palette_note_input_and_accidental_on_the_head(page, server):
    """Cut C is on the palette and on the T key. = and - put the sign on the note head."""
    import json as _json
    import zipfile

    from lodovico.detect import analysis_file
    from lodovico.project import Project

    path = server["base"] / "mensur"
    hdl = api(server, "POST", "/api/session/create", json={"path": str(path), "title": "mensur"}).json()["handle"]
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name=staff.png", content=_inked_staff()).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    p = Project.open(path)
    pg = p.data.pages[0]
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": SW, "height": SH, "skew_deg": 0, "staff_space": SSP, "warnings": [], "systems": [[0]],
        "staves": [{"lines": [[[50, STOP + i * SSP], [1150, STOP + i * SSP]] for i in range(5)],
                    "x0": 50, "x1": 1150, "spacing": SSP, "confidence": 1}]}}))
    mk = lambda **b: api(server, "POST", f"/api/p/{hdl}/regions", json={"page": pg.id, "kind": "symbol", "origin": "user", **b}).json()
    mk(box=[60, int(_ypos(0)) - 30, 26, 60], cls="clef.C", pos=0)
    up_y = int(_ypos(2))
    down_y = int(_ypos(6))
    stem_up = mk(box=[168, up_y - 55, 24, 68], cls="note.minima")
    stem_down = mk(box=[302, down_y - 8, 24, 68], cls="note.minima")
    open_in_ui(page, str(path))
    page.wait_for_function("() => document.querySelectorAll('[data-testid=stafflines] polyline').length >= 5")
    page.click("[data-testid='palette-mensur.C.slash']")
    assert page.locator("[data-testid='palette-mensur.C.slash']").count() == 1
    assert page.locator("[data-testid='palette-mensur.O']").count() == 1
    assert page.locator("[data-testid='palette-proport.3_2']").count() == 1

    def line_xy(i):
        raw = page.locator("[data-testid=stafflines] polyline").nth(i).get_attribute("points")
        x, y = raw.split()[0].split(",")
        return float(x), float(y)

    x_at_50, top = line_xy(0)
    scale = (line_xy(1)[1] - top) / SSP
    origin = page.locator("[data-testid=overlay]").bounding_box()

    def screen(ix, iy):
        return origin["x"] + x_at_50 + (ix - 50) * scale, origin["y"] + top + (iy - STOP) * scale

    page.mouse.move(*screen(400, _ypos(7)))
    page.wait_for_function(
        "() => document.querySelector('[data-testid=shadow-note]')?.dataset.cls === 'mensur.C.slash'")
    assert page.locator("[data-testid=shadow-note]").get_attribute("data-pos") == "4"

    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input]")
    page.keyboard.press("t")
    deadline = time.time() + 8
    sign = None
    while time.time() < deadline:
        sign = next((r for r in regions(server, hdl) if r["cls"] == "mensur.C.slash"), None)
        if sign and sign.get("pos") == 4:
            break
        time.sleep(0.05)
    assert sign and sign["pos"] == 4 and sign["origin"] == "user-click"

    def place_sign(note, key, cls, head_pos, head_y):
        page.locator(f"[data-testid=region-list] li[data-region={note['id']}]").click()
        page.wait_for_function(
            "() => (document.querySelector('[data-testid=symbol-reading]')?.textContent || '').includes('position')",
            timeout=8000)
        page.keyboard.press(key)
        deadline = time.time() + 8
        found = None
        while time.time() < deadline:
            found = next((r for r in regions(server, hdl) if r["cls"] == cls and r["x"] < note["x"]), None)
            if found:
                break
            time.sleep(0.05)
        assert found, cls
        assert found["pos"] == head_pos
        centre = found["y"] + found["h"] / 2
        assert abs(centre - head_y) < SSP * 0.6
        # not the middle of the note's tall box
        note_mid = note["y"] + note["h"] / 2
        assert abs(centre - head_y) + 4 < abs(note_mid - head_y)

    # The reading has to be in before '=' so the sign uses the head, not the box middle.
    page.keyboard.press("Escape")
    page.locator(f"[data-testid=region-list] li[data-region={stem_up['id']}]").click()
    page.wait_for_function(
        "() => (document.querySelector('[data-testid=symbol-reading]')?.textContent || '').includes('position')",
        timeout=8000)
    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input]")
    place_sign(stem_up, "=", "accid.sharp", 2, up_y)
    place_sign(stem_down, "-", "accid.flat", 6, down_y)
    reading = api(server, "GET", f"/api/p/{hdl}/pages/{pg.id}/reading").json()
    assert reading["symbols"][stem_up["id"]].get("accid_ges") == "s"
    assert reading["symbols"][stem_down["id"]].get("accid_ges") == "f"

    with page.expect_download(timeout=20000) as dl:
        page.click("[data-testid=export-mscz-btn]")
    raw = zipfile.ZipFile(dl.value.path()).read("score.mscx")
    assert b"<subtype>2</subtype>" in raw
    assert b"<sigN>2</sigN>" in raw


def test_review_keys_overlay_labels_and_one_undo_for_a_dotted_note(page, server):
    """A and X walk the symbols, H hides the boxes, note input does not jump the page,
    and a dotted note entered in one go is one undo."""
    import json as _json
    import os

    from lodovico.detect import analysis_file
    from lodovico.project import Project
    path = server["base"] / "review"
    hdl = api(server, "POST", "/api/session/create", json={"path": str(path), "title": "Review"}).json()["handle"]
    up = api(server, "PUT", f"/api/p/{hdl}/upload?name=staff.png", content=_staff_png()).json()
    jid = api(server, "POST", f"/api/p/{hdl}/import/uploads", json={"uploads": [up["upload"]]}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{jid}").json()["status"] == "done":
            break
        time.sleep(0.05)
    p = Project.open(path)
    pg = p.data.pages[0]
    f = analysis_file(p, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(_json.dumps({"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": SW, "height": SH, "skew_deg": 0, "staff_space": SSP, "warnings": [], "systems": [[0]],
        "staves": [{"lines": [[[50, STOP + i * SSP], [1150, STOP + i * SSP]] for i in range(5)],
                    "x0": 50, "x1": 1150, "spacing": SSP, "confidence": 1}]}}))
    def mk(**b):
        return api(server, "POST", f"/api/p/{hdl}/regions", json={"page": pg.id, "kind": "symbol", "origin": "symbols-1", "confidence": 0.8, **b}).json()
    clef = mk(box=[60, int(_ypos(0)) - 30, 26, 60], cls="clef.C", pos=0, status="confirmed")
    first = mk(box=[200, int(_ypos(2)) - 9, 24, 18], cls="note.semibrevis", pos=2, status="suggested")
    second = mk(box=[360, int(_ypos(4)) - 9, 24, 18], cls="note.minima", pos=4, status="confirmed")
    open_in_ui(page, str(path))
    page.locator("[data-testid=viewer]").click()
    page.wait_for_selector(".overlay .region", timeout=15000)

    # Turning note input on must not shove the page down.
    box0 = page.locator("[data-testid=viewer]").bounding_box()
    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input]")
    box1 = page.locator("[data-testid=viewer]").bounding_box()
    assert abs(box1["y"] - box0["y"]) < 2 and abs(box1["height"] - box0["height"]) < 2
    page.keyboard.press("Escape")
    page.wait_for_selector("[data-testid=note-input]", state="detached")

    # H hides every box, and shows them again.
    page.keyboard.press("h")
    page.wait_for_function("() => document.querySelectorAll('[data-testid=overlay] .region').length === 0")
    page.keyboard.press("h")
    page.wait_for_selector(f"[data-testid=overlay] [data-region='{first['id']}']")

    # Start from the symbol clicked in the list. A accepts it and moves on. X rejects the next.
    page.locator(f"[data-testid=region-list] li[data-region={first['id']}]").click()
    page.wait_for_selector(f"[data-testid=overlay] [data-region='{first['id']}'].selected")
    page.keyboard.press("a")
    page.wait_for_function(
        "(id) => document.querySelector(`[data-testid=overlay] [data-region='${id}']`)?.classList.contains('selected')",
        arg=second["id"])
    assert next(r for r in regions(server, hdl) if r["id"] == first["id"])["status"] == "confirmed"
    page.screenshot(path=os.path.join(_screens_dir(), "review-active-label.png"))
    page.keyboard.press("x")
    deadline = time.time() + 8
    while time.time() < deadline and any(r["id"] == second["id"] for r in regions(server, hdl)):
        time.sleep(0.05)
    assert not any(r["id"] == second["id"] for r in regions(server, hdl))
    state = api(server, "GET", f"/api/p/{hdl}").json()
    assert state["pages"][0]["rejected"] >= 1

    # The filter can show only the suggestions that are still open.
    page.locator("[data-testid=review-filter]").select_option("unreviewed")
    page.wait_for_function(
        "(id) => !document.querySelector(`[data-testid=region-list] li[data-region='${id}']`)",
        arg=first["id"])
    page.locator("[data-testid=review-filter]").select_option("all")

    # A dotted note entered with the dot already on is one undo.
    page.locator(f"[data-testid=region-list] li[data-region={clef['id']}]").click()
    page.keyboard.press("n")
    page.wait_for_selector("[data-testid=note-input]")
    page.keyboard.press("Escape")
    page.keyboard.press("n")
    page.keyboard.press(".")
    page.wait_for_function("() => (document.querySelector('[data-testid=note-input-dur]')?.textContent || '').includes('dotted')")
    before = {r["id"] for r in regions(server, hdl)}
    page.keyboard.press("d")
    deadline = time.time() + 8
    made = None
    while time.time() < deadline:
        now = regions(server, hdl)
        notes = [r for r in now if r["id"] not in before and str(r.get("cls", "")).startswith("note.")]
        dots = [r for r in now if r["cls"] == "dot"]
        if notes and dots:
            made = notes[0]
            break
        time.sleep(0.05)
    assert made is not None and any(r["cls"] == "dot" for r in regions(server, hdl))
    page.wait_for_function(
        "() => (document.querySelector('[data-testid=undo]')?.getAttribute('title') || '').toLowerCase().includes('add note')")
    page.keyboard.press("Control+z")
    deadline = time.time() + 8
    while time.time() < deadline:
        now = regions(server, hdl)
        if not any(r["id"] == made["id"] for r in now) and not any(r["cls"] == "dot" for r in now):
            break
        time.sleep(0.05)
    now = regions(server, hdl)
    assert not any(r["id"] == made["id"] for r in now)
    assert not any(r["cls"] == "dot" for r in now)

    # Piece details save with the project.
    page.get_by_text("Project", exact=True).first.click()
    page.fill("[data-testid=piece-composer]", "Ludovico Lodovico")
    page.fill("[data-testid=piece-part]", "Canto")
    page.click("[data-testid=piece-save]")
    page.wait_for_timeout(400)
    summary = api(server, "GET", f"/api/p/{hdl}").json()["summary"]
    assert summary["piece"]["composer"] == "Ludovico Lodovico"
    assert summary["piece"]["part"] == "Canto"


def test_page_browser_groups_sources_and_picks_a_working_set(page, server):
    """A printed partbook and a manuscript leaf, then one piece as the working set."""
    path = server["base"] / "sinfonie"
    created = api(server, "POST", "/api/session/create", json={"path": str(path), "title": "Sinfonie"})
    assert created.status_code == 200, created.text
    hdl = created.json()["handle"]
    printed = created.json()["holdings"][0]["id"]
    hand = api(server, "POST", f"/api/p/{hdl}/holdings",
               json={"name": "Hand copy", "kind": "manuscript", "siglum": "Mus.ms.1"}).json()
    uploads = []
    for name, color in (("Canto.png", 210), ("Basso.png", 70)):
        up = api(server, "PUT", f"/api/p/{hdl}/upload?name={name}", content=png_bytes(120, 160, color=color)).json()
        uploads.append(up["upload"])
    job = api(server, "POST", f"/api/p/{hdl}/import/uploads",
              json={"uploads": uploads, "holding": printed}).json()["id"]
    for _ in range(600):
        if api(server, "GET", f"/api/jobs/{job}").json()["status"] == "done":
            break
        time.sleep(0.05)
    st = api(server, "GET", f"/api/p/{hdl}").json()
    assert [b["name"] for b in st["books"]] == ["Canto", "Basso"]
    basso = next(b for b in st["books"] if b["name"] == "Basso")
    canto = next(b for b in st["books"] if b["name"] == "Canto")
    api(server, "POST", f"/api/p/{hdl}/books/{basso['id']}/source", json={"holding": hand["id"]})
    by_book = {p["book_id"]: p for p in st["pages"]}
    api(server, "PATCH", f"/api/p/{hdl}/pages/{by_book[canto['id']]['id']}", json={"label": "13", "kind": "music"})
    api(server, "PATCH", f"/api/p/{hdl}/pages/{by_book[basso['id']]['id']}", json={"label": "13v", "kind": "music"})
    piece = api(server, "POST", f"/api/p/{hdl}/pieces",
                json={"name": "La Padovana", "pages": [p["id"] for p in st["pages"]]}).json()
    api(server, "POST", f"/api/p/{hdl}/working", json={"piece": piece["id"]})
    open_in_ui(page, str(path))
    page.get_by_text("Pages", exact=True).first.click()
    page.wait_for_selector("[data-testid=page-browser]")
    page.locator("[aria-label='Source name']").nth(1).scroll_into_view_if_needed()
    assert page.locator("[aria-label='Source name']").nth(1).input_value() == "Hand copy"
    page.wait_for_selector("[data-testid=page-browser] >> text=Canto")
    page.wait_for_selector("[data-testid=page-browser] >> text=Basso")
    page.wait_for_selector("[data-testid=page-label]")
    assert "La Padovana" in page.locator("[data-testid=page-label]").inner_text()
    assert "working set" in page.locator("[data-testid=page-label]").inner_text()
    cards = page.locator("[data-testid=page-browser] [data-page]")
    assert cards.count() == 2
    cards.nth(0).click()
    cards.nth(1).click(modifiers=["Shift"])
    assert page.locator("[data-testid=page-browser] .thumbcard.on").count() == 2
    page.screenshot(path=os.path.join(_screens_dir(), "page-browser.png"))

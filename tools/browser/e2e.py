"""Real-browser end-to-end test (headless Chrome + Playwright) against a temporary CoreBase server.

CDN libraries are replaced by local stand-ins because this machine has no internet:
htm/Preact -> React 19 compat bundle, AG Grid -> HTML-table stub, Leaflet/proj4 -> stubs.
Everything else is real: DOM, events, fetch, the Flask API, the job runner, downloads.

Usage: python tools/browser/e2e.py [--pg postgresql://...]   (needs playwright + Chrome)
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("E2E_PORT", "8091"))
BASE = f"http://127.0.0.1:{PORT}"
EMAIL, PASSWORD = "e2e@corebase.local", "E2eTest123!"
SHOTS = Path(os.environ.get("E2E_SHOTS", "/tmp/cb-e2e"))
SHOTS.mkdir(parents=True, exist_ok=True)


def build_bundle() -> Path:
    out = HERE / "compat.bundle.js"
    if not out.exists():
        esb = os.environ.get("ESBUILD", "/opt/npm-tools/node_modules/.bin/esbuild")
        subprocess.run([esb, str(HERE / "compat-src.mjs"), "--bundle", "--format=esm", "--define:process.env.NODE_ENV=\"development\"",
                        f"--outfile={out}", "--log-level=warning"], check=True,
                       env={**os.environ, "NODE_PATH": os.environ.get("NODE_PATH", "/opt/npm-tools/node_modules")})
    return out


def start_server(db_url: str):
    env = {**os.environ, "DATABASE_URL": db_url, "ADMIN_EMAIL": EMAIL, "ADMIN_PASSWORD": PASSWORD, "ADMIN_NAME": "Eve Tester",
           "SECRET_KEY": "e2e-secret-key-0123456789abcdef0123", "DEMO_DATA": "true"}
    proc = subprocess.Popen([sys.executable, "-c", f"import logging; logging.disable(logging.INFO)\nfrom wsgi import app; app.run(port={PORT}, threaded=True)"],
                            cwd=ROOT / "server", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    import urllib.request
    for _ in range(60):
        try:
            urllib.request.urlopen(BASE + "/healthz", timeout=1)
            return proc
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    proc.kill()
    raise SystemExit("server did not start: " + proc.stdout.read().decode()[-2000:])


class Run:
    def __init__(self, page):
        self.page, self.steps, self.errors, self.warnings, self.n = page, [], [], set(), 0

    def step(self, name, fn):
        self.n += 1
        before = len(self.errors)
        try:
            fn()
            ok = len(self.errors) == before
            self.steps.append(("PASS" if ok else "FAIL", name, "; ".join(self.errors[before:])[:400]))
        except Exception as e:  # noqa: BLE001
            self.page.screenshot(path=str(SHOTS / f"fail-{self.n:02d}.png"), full_page=True)
            self.steps.append(("FAIL", name, f"{type(e).__name__}: {(str(e).splitlines() or [repr(e)])[0][:300]}"))
        print(f"{self.steps[-1][0]} {name} {self.steps[-1][2]}", flush=True)


def main():
    pg = sys.argv[sys.argv.index("--pg") + 1] if "--pg" in sys.argv else None
    tmp = tempfile.mkdtemp()
    server = start_server(pg or f"sqlite:///{tmp}/e2e.db")
    bundle = build_bundle().read_text()
    grid_stub = (HERE / "aggrid-stub.js").read_text()
    map_stub = (HERE / "leaflet-stub.js").read_text()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), headless=True, args=["--no-sandbox"])
            ctx = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 900})

            def cdn(route):
                u = route.request.url
                if "htm@" in u:
                    return route.fulfill(body=bundle, content_type="text/javascript")
                if "ag-grid" in u and u.endswith(".js"):
                    return route.fulfill(body=grid_stub, content_type="text/javascript")
                if ("leaflet" in u or "proj4" in u) and u.endswith(".js"):
                    return route.fulfill(body=map_stub, content_type="text/javascript")
                if u.endswith(".css"):
                    return route.fulfill(body="", content_type="text/css")
                return route.fulfill(status=404, body="")
            ctx.route("https://cdn.jsdelivr.net/**", cdn)
            ctx.route("https://tile.openstreetmap.org/**", lambda r: r.fulfill(status=204, body=""))
            page = ctx.new_page()
            run = Run(page)
            page.on("pageerror", lambda e: run.errors.append(f"pageerror: {e}"))

            def on_console(m):
                if m.type == "error":
                    t = m.text
                    if re.search(r"Failed to load resource: the server responded with a status of (4\d\d|503)", t):
                        return  # expected API refusals are asserted in the UI instead
                    if t.startswith("Warning:") or "React" in t or "%s" in t or "<option>" in t or "defaultValue" in t:
                        try:   # include the component names React passes as %s arguments
                            t = " | ".join(str(a.json_value()).strip()[:220] for a in m.args[1:]) or t
                        except Exception:  # noqa: BLE001
                            pass
                        run.warnings.add(t[:500])
                    else:
                        run.errors.append(f"console: {t[:300]}")
            page.on("console", on_console)
            T = 6000

            def toast(text):
                expect(page.locator(".toast", has_text=text).first).to_be_visible(timeout=T)

            def login():
                page.goto(BASE + "/")
                page.get_by_label("Email").fill(EMAIL)
                page.get_by_label("Password").fill(PASSWORD)
                page.get_by_role("button", name="Sign In").click()
                expect(page.get_by_text("Recent Projects")).to_be_visible(timeout=T)
                expect(page.get_by_text("Eve Tester").first).to_be_visible()
            run.step("Sign in with email and password", login)

            def bad_login():
                ctx2 = browser.new_context()
                ctx2.route("https://cdn.jsdelivr.net/**", cdn)
                p2 = ctx2.new_page()
                p2.goto(BASE + "/#/login")
                p2.get_by_label("Email").fill(EMAIL)
                p2.get_by_label("Password").fill("wrong-password")
                p2.get_by_role("button", name="Sign In").click()
                expect(p2.locator(".errbox")).to_be_visible(timeout=T)
                ctx2.close()
                page.reload()
                expect(page.get_by_text("Recent Projects")).to_be_visible(timeout=T)
            run.step("Wrong password shows an error", bad_login)

            def open_project():
                page.get_by_role("link", name="Projects").first.click()
                expect(page.locator(".title", has_text="Projects")).to_be_visible(timeout=T)
                page.locator(".tile", has_text="Demo Project").first.click()
                expect(page.get_by_text("There Are No Drill Holes in This Project")).to_be_visible(timeout=T)
            run.step("Open Demo Project (empty Drill Holes)", open_project)

            def new_hole():
                page.get_by_role("button", name="New", exact=True).click()
                expect(page.get_by_role("dialog", name="Create Drill Hole")).to_be_visible()
                page.get_by_role("dialog").get_by_role("button", name="Create").click()
                expect(page.locator(".title", has_text="MX-000")).to_be_visible(timeout=T)
                expect(page.get_by_text("Prospect_Name").first).to_be_visible()
                expect(page.locator(".field .err").first).to_be_visible()   # required fields flagged
            run.step("Create drill hole MX-000 (auto-numbered)", new_hole)

            def header():
                fill = lambda label, v: (page.get_by_label(label, exact=True).fill(v), page.get_by_label(label, exact=True).blur())  # noqa: E731
                fill("Prospect_Name", "Kibo North")
                expect(page.get_by_text("All changes saved")).to_be_attached(timeout=T)
                fill("Bore Hole Dip", "95")
                expect(page.get_by_text("Bore Hole Dip must be less than 90.0")).to_be_visible(timeout=T)
                fill("Bore Hole Dip", "-60")
                expect(page.get_by_text("Bore Hole Dip must be less than 90.0")).to_have_count(0, timeout=T)
                fill("Bore Hole Azimuth", "45")
                page.get_by_role("button", name="Hole type", exact=True).click()
                page.get_by_role("listbox", name="Hole type").get_by_role("option").filter(has_text="DD").first.click()
                page.get_by_label("Start Date", exact=True).fill("01/05/2026")
                page.get_by_label("Start Date", exact=True).blur()
                page.get_by_role("button", name="Litho Logged By", exact=True).click()
                page.get_by_role("listbox", name="Litho Logged By").get_by_role("option").first.click()
                page.wait_for_timeout(800)
                page.reload()
                expect(page.get_by_label("Prospect_Name", exact=True)).to_have_value("Kibo North", timeout=T)
                expect(page.get_by_label("Bore Hole Dip", exact=True)).to_have_value("-60")
            run.step("Header autosave on blur, bounds error, values persist after reload", header)

            def status():
                page.locator("button", has_text="New").filter(has=page.locator(".status")).click()
                page.locator(".menu button", has_text="In Progress").click()
                toast("Status changed to In Progress")
                expect(page.locator("button .status.in_progress")).to_be_visible()
            run.step("Status New → In Progress (header complete)", status)

            def grid():
                page.locator(".title button", has_text="MX-000").click()
                page.locator(".menu button", has_text="Lithostructural Log").click()
                expect(page.get_by_text("TABLE PROPERTIES")).to_be_visible(timeout=T)
                page.get_by_label("From * row 1").fill("0")
                page.get_by_label("From * row 1").blur()
                page.get_by_label("To * row 1").fill("10")
                page.get_by_label("To * row 1").blur()
                expect(page.get_by_label("From * row 2")).to_have_value("10", timeout=T)  # blank row prefilled from previous To
                page.get_by_label("To * row 2").fill("5")
                page.get_by_label("To * row 2").blur()
                expect(page.locator("td[title*='To must be greater than From.']").first).to_be_visible(timeout=T)
                expect(page.locator(".toolbar .req", has_text="error")).to_be_visible()
                page.get_by_label("To * row 2").fill("15")
                page.get_by_label("To * row 2").blur()
                expect(page.locator("td[title*='To must be greater than From.']")).to_have_count(0, timeout=T)
                page.get_by_role("button", name="Create Rows").click()
                dlg = page.get_by_role("dialog", name="Create Rows")
                dlg.get_by_label("Start Depth").fill("20"); dlg.get_by_label("End Depth").fill("23"); dlg.get_by_label("Interval").fill("1")
                dlg.get_by_role("button", name="Create Rows").click()
                toast("Rows created")
                expect(page.locator(".panel dd", has_text=re.compile(r"^5$"))).to_be_visible(timeout=T)
                expect(page.locator("td[title*='Gap 15 - 20 is not allowed.']").first).to_be_visible()
            run.step("Grid: add intervals, From prefill, To>From error, Create Rows, gap error", grid)

            def context_menu():
                page.locator("tr[data-row-id]").nth(2).click(button="right")
                page.locator(".menu button", has_text="Split Row").click()
                dlg = page.get_by_role("dialog", name="Split Interval")
                dlg.get_by_label("Enter Split Depth").fill("20.5")
                dlg.get_by_role("button", name="Split Interval").click()
                toast("Interval split")
                expect(page.locator(".panel dd", has_text=re.compile(r"^6$"))).to_be_visible(timeout=T)
            run.step("Grid right-click → Split Row", context_menu)

            def coords():
                page.locator(".title button", has_text="MX-000").click()
                page.locator(".menu button", has_text="Coordinates").click()
                gsel = page.locator(".field", has_text="Grid").locator("select").first
                expect(gsel.locator("option", has_text="WGS 84 (").first).to_be_attached(timeout=T)
                texts = gsel.locator("option").all_inner_texts()
                idx = [i for i, t in enumerate(texts) if t.startswith("WGS 84 (")]
                assert idx, f"grid options: {texts}"
                gsel.select_option(index=idx[0])
                page.get_by_label("Longitude").fill("36.8"); page.get_by_label("Longitude").blur()
                page.get_by_label("Latitude").fill("-3.5"); page.get_by_label("Latitude").blur()
                expect(page.get_by_text("All changes saved")).to_be_attached(timeout=T)
                page.get_by_label("Longitude").fill("200"); page.get_by_label("Longitude").blur()
                expect(page.get_by_text("Longitude must be between -180 and 180")).to_be_visible(timeout=T)
                page.get_by_label("Longitude").fill("36.8"); page.get_by_label("Longitude").blur()
            run.step("Coordinates sheet with range check", coords)

            def striplog():
                page.get_by_role("button", name="Open Striplog").click()
                expect(page.get_by_text("You haven't built your striplog yet.")).to_be_visible(timeout=T)
                page.get_by_role("button", name="Edit Striplog").first.click()
                dlg = page.get_by_role("dialog", name="Customize striplog columns")
                dlg.get_by_role("button", name="Choose column(s)").first.click()
                page.locator(".menu button", has_text="Lithology").first.click()
                dlg.get_by_role("button", name="Save", exact=True).click()
                toast("Striplog saved")
                expect(page.locator("svg text", has_text="Lithology").first).to_be_visible()
                page.go_back()
            run.step("Striplog: build layout and render", striplog)

            def export():
                page.locator(".crumbs a", has_text="Drill Holes").first.click()
                expect(page.locator("td a", has_text="MX-000")).to_be_visible(timeout=T)
                page.get_by_label("Select MX-000").check()
                expect(page.get_by_text("1/1 Drill Holes Selected")).to_be_visible()
                page.locator(".bulkbar button", has_text="Export").click()
                page.locator(".menu button", has_text="Export Options").click()
                dlg = page.get_by_role("dialog", name="Export Options")
                expect(dlg.get_by_text("File Encoding")).to_be_visible()
                dlg.get_by_role("button", name="Export").click()
                toast("Your job has been successfully submitted. Please visit the Jobs page.")
                page.wait_for_timeout(4000)   # no auto-download (OBS-070): fetch it from Jobs
                page.goto(BASE + "/#/events?tab=jobs")
                row = page.locator("tr", has_text="Drill hole export").first
                expect(row.get_by_text("Succeeded")).to_be_visible(timeout=30000)
                row.get_by_role("button", name="More actions").click()
                with page.expect_download(timeout=30000) as dl:
                    page.locator(".menu button", has_text="Download").first.click()
                path = dl.value.path()
                import zipfile
                names = zipfile.ZipFile(path).namelist()
                assert any("Lithostructural Log" in n for n in names), names
                assert any("Coordinates" in n for n in names), names
                page.goto(BASE + "/#/projects")
                page.locator(".tile", has_text="Demo Project").first.click()
                expect(page.locator("td a", has_text="MX-000")).to_be_visible(timeout=T)
            run.step("Bulk Export ▾ → Export Options → job → download from Jobs", export)

            def import_csv():
                page.get_by_role("button", name="Import", exact=True).click()
                dlg = page.get_by_role("dialog", name="Import")
                dlg.locator("input[type=file]").set_input_files(str(ROOT / "samples" / "import_valid_lithology.csv"))
                expect(dlg.get_by_text("import_valid_lithology.csv")).to_be_visible()
                dlg.get_by_role("button", name="Import", exact=True).click()
                page.wait_for_timeout(1500)
                if dlg.is_visible():   # mapping step only when something is unmatched
                    dlg.get_by_role("button", name="Import", exact=True).click()
                toast("Your job has been successfully submitted")
                expect(page.locator("td a", has_text="DH-002")).to_be_visible(timeout=30000)
            run.step("Import CSV with mapping step → new hole appears", import_csv)

            def failed_import():
                page.get_by_role("button", name="Import", exact=True).click()
                dlg = page.get_by_role("dialog", name="Import")
                dlg.locator("input[type=file]").set_input_files(str(ROOT / "samples" / "import_invalid_lithology.csv"))
                dlg.get_by_role("button", name="Import", exact=True).click()
                page.wait_for_timeout(1500)
                if dlg.is_visible():
                    dlg.get_by_role("button", name="Import", exact=True).click()
                expect(page.locator(".toast.error").first).to_be_visible(timeout=30000)
                page.goto(BASE + "/#/events?tab=jobs")
                expect(page.get_by_text("Failed").first).to_be_visible(timeout=T)
            run.step("Invalid import fails with a log in Jobs", failed_import)

            def lock_and_delete():
                page.goto(BASE + "/#/projects")
                page.locator(".tile", has_text="Demo Project").first.click()
                row = page.locator("tr", has=page.locator("td a", has_text="DH-002"))
                row.get_by_role("button", name="More actions").click()
                page.locator(".menu button", has_text="Change State").click()
                dlg = page.get_by_role("dialog", name="Change State")
                expect(dlg.get_by_text("is set to ACTIVE")).to_be_visible()
                dlg.get_by_label("New State").select_option("locked")
                dlg.get_by_role("button", name="Change").click()
                expect(row.locator(".badge", has_text="LOCKED")).to_be_visible(timeout=T)
                row.get_by_role("button", name="More actions").click()
                expect(page.locator(".menu button", has_text="Delete")).to_be_disabled()
                page.keyboard.press("Escape")
                page.mouse.click(700, 700)
            run.step("Change State → Locked; Delete disabled for locked hole", lock_and_delete)

            def typed_delete():
                page.get_by_role("button", name="New", exact=True).click()
                page.get_by_role("dialog").get_by_role("button", name="Create").click()
                expect(page.locator(".title", has_text="MX-001")).to_be_visible(timeout=T)
                page.locator(".title").get_by_role("button", name="More actions").click()
                page.locator(".menu button", has_text="Delete").click()
                dlg = page.get_by_role("dialog", name="Delete Drill Hole")
                expect(dlg.get_by_role("button", name="Delete")).to_be_disabled()
                dlg.locator("input").fill("MX-001")
                dlg.get_by_role("button", name="Delete").click()
                toast("Deleted MX-001")
            run.step("Delete requires typing the hole number", typed_delete)

            def posts():
                page.goto(BASE + "/#/home")
                new_btn = page.locator(".card", has_text="Recent Posts").get_by_role("button", name="New", exact=True)
                expect(page.get_by_label("Post a Comment").or_(new_btn)).to_be_visible(timeout=T)
                if new_btn.is_visible(): new_btn.click()
                page.get_by_label("Post a Comment").fill("Core box 4 is at the shed @Eve Tester")
                page.get_by_role("button", name="Post", exact=True).click()
                expect(page.locator(".tl-card", has_text="Core box 4 is at the shed").first).to_be_visible(timeout=T)
            run.step("Post a comment on Home", posts)

            def settings_list():
                page.goto(BASE + "/#/configuration")
                page.locator(".card", has_text="Logging").get_by_role("link", name="Lists").click()
                page.get_by_role("button", name="New", exact=True).click()
                page.locator(".field", has_text="Name").locator("input").first.fill("E2E Alteration")
                page.get_by_role("button", name="Save", exact=True).click()
                toast("List saved")
                page.get_by_role("button", name="Add New Value").click()
                page.get_by_label("Value").last.fill("SIL")
                page.get_by_role("button", name="Save", exact=True).click()
                toast("List saved")
                page.reload()
                expect(page.get_by_label("Value").first).to_have_value("SIL", timeout=T)
            run.step("Site Settings: create list and add a value", settings_list)

            def validation_rule():
                page.goto(BASE + "/#/configuration/validations/new")
                page.locator(".field", has_text="Name").locator("input").first.fill("E2E thin intervals")
                page.get_by_label("Applies to").select_option("table")
                page.locator(".field", has_text="Formula").locator("textarea").fill("{Depth} <= 1000")
                expect(page.get_by_text("✓ Formula is valid")).to_be_visible(timeout=T)
                page.get_by_role("button", name="Save", exact=True).click()
                toast("Validation saved")
            run.step("Create a validation rule with live formula check", validation_rule)

            def reporting():
                page.goto(BASE + "/#/reporting")
                page.locator(".tile", has_text="Z-Score").click()
                expect(page.get_by_text("point(s)")).to_be_visible(timeout=T)
                page.goto(BASE + "/#/reporting?tab=custom")
                page.get_by_role("button", name="New", exact=True).click()
                expect(page.get_by_label("Activity")).to_have_value(re.compile(".+"), timeout=T)
                page.locator(".field", has_text="Name").locator("input").first.fill("E2E collars")
                page.get_by_role("button", name="Save", exact=True).click()
                toast("Report saved")
                expect(page.get_by_text("Preview")).to_be_visible(timeout=T)
                expect(page.locator("td", has_text="MX-000").first).to_be_visible(timeout=T)
            run.step("Reporting: QAQC chart and a custom report preview", reporting)

            def ai_assistant():
                sys.path.insert(0, str(ROOT / "tools" / "ai"))
                import fake_llm
                srv = fake_llm.serve(0)
                url = f"http://127.0.0.1:{srv.server_address[1]}"
                page.goto(BASE + "/#/configuration")
                page.get_by_role("link", name="AI Assistant").click()
                page.get_by_label("Enable the Ask AI assistant").check()
                page.locator(".field", has_text="Model URL").locator("input").fill(url)
                page.locator(".field", has_text="Model name").locator("input").fill("fake-qwen")
                page.get_by_role("button", name="Save", exact=True).click()
                toast("AI settings saved")
                page.get_by_role("button", name="Test connection").click()
                expect(page.get_by_text("✓ Online")).to_be_visible(timeout=T)
                page.get_by_role("button", name="Ask AI").click()
                drawer = page.get_by_role("dialog", name="Ask AI")
                expect(drawer.get_by_text("fake-qwen")).to_be_visible(timeout=T)
                drawer.get_by_label("Question").fill("Tell me about hole MX-000")
                drawer.get_by_label("Question").press("Enter")
                expect(drawer.locator(".ai-msg.bot", has_text="is in_progress")).to_be_visible(timeout=T)
                drawer.get_by_text("How I got this").click()
                expect(drawer.locator(".ai-steps code", has_text="get_hole")).to_be_visible()
                drawer.locator(".ai-md a", has_text="MX-000").click()
                expect(page.locator(".title", has_text="MX-000")).to_be_visible(timeout=T)
                srv.shutdown(); srv.server_close()
                drawer.get_by_label("Question").fill("Which projects do we have?")
                drawer.get_by_role("button", name="Ask", exact=True).click()
                expect(drawer.locator(".ai-msg.err")).to_be_visible(timeout=T)
                drawer.get_by_role("button", name="Close").click()
            run.step("AI assistant: settings, test connection, ask, hole link, offline error", ai_assistant)

            def logout():
                page.locator(".userblock").click()
                page.locator(".menu button", has_text="Logout").click()
                expect(page.get_by_role("button", name="Sign In")).to_be_visible(timeout=T)
            run.step("Logout", logout)

            browser.close()
    finally:
        server.terminate()
    passed = sum(1 for s in run.steps if s[0] == "PASS")
    print(f"\n{passed}/{len(run.steps)} steps passed")
    if run.warnings:
        print(f"{len(run.warnings)} distinct React/console warnings (first 12):")
        for w in sorted(run.warnings)[:12]:
            print("  ·", w)
    sys.exit(0 if passed == len(run.steps) else 1)


if __name__ == "__main__":
    main()

"""Headless end-to-end check. A temporary server has no access to the demo directory."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect, sync_playwright

from desk.demo import FIXTURES


def test_chromium(tmp_path, record):
    """Login, batch upload, job progress, navigation, citation, export, switching and persistence."""
    if not FIXTURES.is_dir():
        pytest.skip("Unpack the optional UBI demo fixtures under inputs/ for this browser test.")
    exe = os.getenv("CHROMIUM_BIN") or shutil.which("chromium") or shutil.which("google-chrome")
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    origin = "http://127.0.0.1:" + str(port)
    env = dict(os.environ, DESK_DATA=str(tmp_path), HOST="127.0.0.1", PORT=str(port), COOKIE_SECURE="0")
    subprocess.run([sys.executable, "-m", "desk.demo"], env=env, check=True)
    m = json.loads((tmp_path / "demo-credentials.json").read_text())
    login = m["accounts"]["owner"]

    def launch():
        server = subprocess.Popen([sys.executable, "run.py"], env=env)
        for _ in range(100):
            try:
                with urlopen(origin + "/login", timeout=1) as r:
                    if r.status == 200:
                        return server
            except OSError:
                time.sleep(0.15)
        server.terminate()
        pytest.fail("Test server failed to start")

    server = launch()
    try:
        with sync_playwright() as pw:
            if not exe and not Path(pw.chromium.executable_path).exists():
                pytest.skip("Install Chromium or set CHROMIUM_BIN")
            browser = pw.chromium.launch(executable_path=exe)
            page = browser.new_page(viewport=dict(width=1280, height=780))
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(origin)
            page.fill("[name=email]", login["email"])
            page.fill("[name=password]", login["password"])
            page.click("#submit")
            expect(page.locator("#client")).to_have_value(m["clients"][0])

            def upload(patterns):
                page.locator("header .upload").click()
                page.set_input_files("#picker", [str(next(FIXTURES.glob(k))) for k in patterns])
                expect(page.locator(".queue p")).to_have_count(len(patterns))
                expect(page.locator(".queue")).not_to_contain_text("uploading", timeout=15000)
                page.click("#close")

            upload(["01*/01*", "04*/corrupt*", "01*/01*"])
            expect(page.locator(".Ready")).to_have_count(1, timeout=30000)
            expect(page.locator(".Failed")).to_have_count(1, timeout=30000)
            expect(page.locator(".file")).to_have_count(2)
            page.fill("textarea", "Who supplied steel?")
            page.click(".send")
            expect(page.locator(".answer")).to_contain_text("Northforge Steelworks")
            expect(page.locator(".answer")).to_contain_text("Cache MISS")
            page.locator(".citation").first.click()
            expect(page.locator("#pagenum")).to_have_value("1")
            expect(page.locator("#highlight rect")).to_be_visible()
            page.click("#next")
            expect(page.locator("#pagenum")).to_have_value("2")
            page.click('[data-tab="tables"]')
            expect(page.locator("td:first-child")).to_have_count(30)
            with page.expect_download() as event:
                page.get_by_text("Download JSON").click()
            data = json.loads(event.value.path().read_text())
            assert data["fields"]["vendor"]["value"] == "Northforge Steelworks"
            page.get_by_role("link", name="Ask documents").click()
            upload(["01*/02*", "01*/03*"])
            expect(page.locator(".Ready")).to_have_count(3, timeout=90000)
            question = (
                "What is the total invoice amount including GST for each of the three suppliers? "
                "Calculate the combined grand total of all three invoices. "
                "Show the individual amounts, calculation and supporting page references."
            )
            for state in ("MISS", "HIT"):
                page.fill("textarea", question)
                page.click(".send")
                answer = page.locator(".answer").last
                expect(answer).to_contain_text("INR 818,859.30")
                expect(answer).to_contain_text("75.00 higher")
                expect(answer).to_contain_text("Cache " + state)
            combined = answer.locator(".claim").first
            combined.locator(".sources > summary").click()
            expect(combined.locator(".citation")).to_have_count(3)
            combined.locator(".citation").filter(has_text="timber").click()
            expect(page.locator("#pagenum")).to_have_value("2")
            expect(page.locator("#highlight rect")).to_be_visible()
            expect(page.locator("#filename")).to_contain_text("timber")
            page.select_option("#client", m["clients"][1])
            expect(page.locator(".crumb")).to_contain_text("Meridian")
            expect(page.locator(".msg")).to_have_count(0)
            upload(["02*/01*"])
            expect(page.locator(".Ready")).to_have_count(1, timeout=30000)
            page.fill("textarea", "Who supplied steel?")
            page.click(".send")
            expect(page.locator(".answer")).to_contain_text("Rivetlane Metals Distribution")
            expect(page.locator("body")).not_to_contain_text("Northforge")
            # Restart the entire pair. The existing authenticated browser should still see the evidence.
            supervisors = subprocess.check_output(
                ["ps", "--ppid", str(server.pid), "-o", "pid="], text=True
            ).split()
            assert supervisors
            server.terminate()
            server.wait(timeout=12)
            assert all(not Path("/proc", pid).exists() for pid in supervisors)
            server = launch()
            page.reload()
            expect(page.locator(".answer")).to_contain_text("Rivetlane")
            page.select_option("#scope", index=1)
            expect(page.locator(".msg")).to_have_count(0)
            page.fill("textarea", "Who supplied steel?")
            page.click(".send")
            expect(page.locator(".answer")).to_contain_text("Rivetlane")
            expect(page.locator(".answer")).to_contain_text("Cache MISS")
            page.set_viewport_size(dict(width=390, height=820))
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.click("#menu")
            page.click("#logout")
            expect(page.locator("#login")).to_be_visible()
            page.click("#signup")
            page.fill("[name=firm]", "Private practice")
            page.fill("[name=email]", "new@example.test")
            page.fill("[name=password]", os.urandom(18).hex())
            page.click("#submit")
            page.click("#firstClient")
            page.fill("#dialog input", "Fresh books")
            page.click("#dialog .primary")
            expect(page.locator(".crumb")).to_contain_text("Fresh books")
            page.click("#menu")
            page.locator('nav a[href="/people"]').click()
            page.click("#addPerson")
            page.fill("#dialog input[type=email]", "team@example.test")
            page.locator("#dialog input[type=checkbox]").check()
            page.click("#dialog .primary")
            expect(page.locator("#dialog code")).to_be_visible()
            page.click("#close")
            expect(page.locator("#roster")).to_contain_text("team@example.test")
            record(
                "Chromium UI, two clients, batch, citation, export, server restart, mobile signup and assignment",
                "Correct suppliers, 30 rows, no browser errors",
                [data["fields"]["vendor"]["value"], len(data["items"]), errors],
            )
            assert not errors
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=12)

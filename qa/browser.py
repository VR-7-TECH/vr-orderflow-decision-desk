"""Offline browser acceptance checks. Run from the root with Playwright and Chromium."""

import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = Path(__file__).resolve().parents[1]
HTML = BASE / "evidence/Decision-Desk.html"
rows = json.loads((BASE / "evidence/traces.json").read_text(encoding="utf-8"))
problems = []


def check(p, case):
    if not p.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1"):
        problems.append(("overflows", case, p.viewport_size))


def clicktab(p, n):
    p.locator(f'.tabs [data-tab="{n}"]').click()


def order(p, po):
    p.locator(f'.order[data-open="{po}"]').click()


def main():
    with sync_playwright() as pw:
        options = {}
        if os.getenv("DESK_CHROMIUM"):
            options = {
                "executable_path": os.environ["DESK_CHROMIUM"],
                "args": [
                    "--disable-gpu",
                    "--no-zygote",
                    "--single-process",
                    "--disable-dev-shm-usage",
                ],
            }
        b = pw.chromium.launch(**options)
        p = b.new_page(accept_downloads=True)
        p.set_default_timeout(3500)
        p.on("pageerror", lambda err: problems.append(str(err)))
        p.on(
            "request",
            lambda r: problems.append("External request") if r.url.startswith("http") else None,
        )
        p.goto(HTML.as_uri())
        assert p.locator("#mode").inner_text() == "Recorded Meko Local"
        for w in [320, 360, 390, 768, 820, 1024, 1440]:
            p.set_viewport_size({"width": w, "height": 820})
            check(p, "cover")
            p.focus("#reveal")
            p.keyboard.press("Enter")
            assert p.url.endswith("#PO-1042")
            for n in range(5):
                clicktab(p, n)
                if n == 3:
                    p.click("#teach")
                    p.click("#after")
                    assert "$6,800" in p.inner_text("#second")
                check(p, n)
            p.click("#home")
        print("Seven widths checked from 320 to 1440 px, including all five views.")
        p.click("#reveal")
        p.click("#contrast")
        assert p.locator("body.high").count() == 1
        for d in rows:
            order(p, d["id"])
            assert d["title"] in p.inner_text("#panel")
            check(p, d["id"])
            clicktab(p, 1)
            p.click("#verifyHash")
            expect(p.locator("#hashstate")).to_contain_text("matches")
            assert d["trace"]["conversation_ids"]["decision"] in p.inner_text("#panel")
            clicktab(p, 2)
            p.fill("#amount", "1")
            if d["rule"] != "P7.3":
                assert d["status"] in p.inner_text("#result")
        print("All 14 decisions, SHA-256 report checks and non-spend controls passed.")
        order(p, "PO-1042")
        clicktab(p, 2)
        for a, v in [
            ("2000", "Approved"),
            ("2699.99", "Approved"),
            ("2700", "Review"),
            ("2700.01", "Review"),
            ("0", "Enter"),
            ("000.000", "Enter"),
            ("-1", "Enter"),
            ("1e2", "Enter"),
            ("", "Enter"),
            ("10,000", "Enter"),
            ("10000000.01", "Enter"),
            ("10000000", "Review"),
        ]:
            p.fill("#amount", a)
            assert v in p.inner_text("#result"), a
            check(p, a)
        p.fill("#amount", "2000")
        assert "$6,800" in p.inner_text("#result")
        for v in ["different", "expired", "missing"]:
            p.select_option("#scope", v)
            assert ("Evidence gap" if v == "missing" else "$2,000") in p.inner_text("#result")
        clicktab(p, 0)
        assert "$9,400" in p.inner_text("#panel") and "$4,600" in p.inner_text("#top")
        p.click('#panel [data-open="PO-1041"]')
        p.go_back()
        expect(p.locator("#top")).to_contain_text("PO-1042")
        p.select_option("#state", "Rejected")
        assert p.locator(".order").count() == 2
        p.fill("#search", "INV-401")
        assert p.locator(".order").count() == 1
        p.fill("#search", "NO-MATCH")
        assert p.is_visible("#empty")
        p.fill("#search", "")
        p.select_option("#state", "")
        p.fill("#search", "CR-17")
        assert p.locator(".order").count() == 1
        p.fill("#search", "")
        order(p, "PO-1042")
        print("12 amount cases, missing memory, scope, expiry, search and back navigation passed.")
        for button, source in [("getjson", "traces.json"), ("getreport", "audit.txt")]:
            with p.expect_download() as captured:
                p.click("#" + button)
            doc = captured.value.path().read_text(encoding="utf-8")
            expected = (BASE / "evidence" / source).read_text(encoding="utf-8")
            if "json" in source:
                assert json.loads(doc) == json.loads(expected)
            else:
                assert doc == expected
                assert p.is_visible("#preview")
                p.keyboard.press("Escape")
        clicktab(p, 2)
        p.fill("#amount", "2000")
        p.emulate_media(media="print")
        assert not p.is_visible("main") and "$9,400" in p.inner_text("#paper")
        assert "$6,800" not in p.inner_text("#paper")
        pdf = p.pdf(format="A4")
        assert pdf.startswith(b"%PDF") and len(pdf) > 5000
        p.emulate_media(media="screen", forced_colors="active")
        check(p, "contrast")
        p.evaluate("d.trace.turns.decision[0].output+=' changed'")
        clicktab(p, 1)
        p.click("#verifyHash")
        expect(p.locator("#hashstate")).to_contain_text("Mismatch")
        print(
            "Exports matched source. Print excluded the scenario. Modified report failed the hash check."
        )
        if os.getenv("DESK_EXERCISE"):
            p.goto(Path(os.environ["DESK_EXERCISE"]).resolve().as_uri())
            p.click("#reveal")
            clicktab(p, 1)
            assert "No Meko calls" in p.inner_text("#panel")
            print("Offline exercise labelled and separate from recorded evidence.")
        b.close()
    if problems:
        raise AssertionError(problems)
    print("No external browser requests, uncaught page errors or page-width overflow.")


if __name__ == "__main__":
    main()

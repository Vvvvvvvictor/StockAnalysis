"""Check every generated, populated archive through a Pages-style subpath."""

import csv
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from vrt.store import ROOT, configure


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def verify(site, output):
    errors = []
    with (
        ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(Handler, directory=site.parent)
        ) as server,
        sync_playwright() as pw,
        output.open("w", encoding="utf-8-sig") as out,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        root = f"http://127.0.0.1:{server.server_port}/{site.name}/stocks/"
        writer = csv.writer(out)
        writer.writerow(["公司", "财报", "公告", "字段", "浏览器核验"])
        for i, folder in enumerate(sorted((site / "stocks").iterdir())):
            page.set_viewport_size(dict(width=390 if i % 2 else 1440, height=860))
            base = root + folder.name + "/"
            assert page.goto(base).ok
            for link in ["filings", "announcements"]:
                assert page.locator(f'a[href="{link}.html"]').count() >= 3
            page.click("#theme")
            page.select_option("#model", value="fcff")
            assert (
                page.locator("#definitions details").first.get_attribute("data-term")
                == "FCFF"
            )
            assert page.locator("#history-model").input_value() == "fcff"
            page.click('nav a[href="#history"]')
            page.select_option("#history-model", value="forward_pe")
            assert page.locator("#model").input_value() == "forward_pe"
            assert (
                page.locator("#definitions details").first.get_attribute("data-term")
                == "Forward PE"
            )
            if i % 2:
                page.click("#terms > summary")
                assert page.locator("#definitions").is_visible()
                page.click("#terms > summary")
            counts = []
            for kind in ["filings", "announcements"]:
                assert page.goto(base + kind + ".html").ok
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
                records = page.locator("#documents section")
                n = records.count()
                counts.append(n)
                assert n > 0
                assert records.evaluate_all("""rows=>rows.every((r,i)=>
                  r.querySelector('a').href.startsWith('https://') &&
                  (!i||r.dataset.date<=rows[i-1].dataset.date))""")
                shown = page.locator("#documents section:visible")
                assert shown.count() == min(n, 40)
                if n > 40:
                    page.click("#next")
                    assert shown.count() == min(n - 40, 40)
                    page.click("#prev")
                first = records.first
                for key in ("year", "category"):
                    page.select_option(
                        "#" + key, value=first.get_attribute("data-" + key)
                    )
                day = first.get_attribute("data-date")
                page.fill("#from", day)
                page.fill("#to", day)
                text = first.locator("a").first.inner_text()[:-2]
                page.fill("#query", text)
                assert shown.count() and shown.first.get_attribute("data-date") == day
                page.fill("#query", "~no result~")
                assert not shown.count()
            assert page.goto(base + "fields.html").ok
            n = page.locator("tbody tr").count()
            assert n > 100
            assert page.evaluate("document.body.scrollWidth<=innerWidth")
            writer.writerow([folder.name, *counts, n, "通过"])
            out.flush()
        cfg = configure(ROOT / "config")
        assert i + 1 == len(cfg["providers"]["types"]) and not errors, errors
        browser.close()
        server.shutdown()


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))

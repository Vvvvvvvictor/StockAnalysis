"""Verify release data and the rendered site over HTTP or on the deployed Pages URL."""

import sys
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright

from vrt.store import ROOT, configure
from vrt.web import fmt


def verify(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_default_timeout(25000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def read(path):
            response = page.request.get(urljoin(base, path), timeout=35000)
            assert response.ok, path
            return response.json()

        page.goto(urljoin(base, "calibration.html"))
        table = page.locator('table[data-pick="行业参数"]')
        table.locator("th button").nth(4).click()
        assert table.locator("th").nth(4).get_attribute("aria-sort") == "ascending"
        panel = page.locator("aside details").first
        panel.locator("summary").click()
        box = panel.locator("input").first
        box.uncheck()
        assert table.locator("th").nth(1).is_hidden()
        box.check()
        assert table.locator("th").nth(1).is_visible()
        calibration = read("calibration.json")
        assert table.locator("tbody tr").count() == len(calibration["sectors"])
        table.locator("tbody button").first.click()
        page.wait_for_selector("#fit-detail .fit-grid svg")
        summary = read("operating.json")
        parts = {}
        scores = {r["symbol"]: r["total"] for r in summary}
        cfg = configure(ROOT / "config")
        assert set(scores) == cfg["stocks"].keys() | cfg["candidates"].keys()
        assert len(scores) == len(summary) and None not in scores.values()
        assert scores == {r["symbol"]: r["score"] for r in read("screen.json")}
        page.goto(base)
        ranges = page.locator("#ranges .range-row")
        assert ranges.count() == len(scores)
        for metric, window in [("normal", "20"), ("pb", "1"), ("ttm", "10")]:
            page.select_option("#basis", metric)
            page.select_option("#horizon", window)
            assert ranges.count() == len(scores)
        page.select_option("#benchmark", "defensive")
        page.select_option("#bubble", "market")
        page.fill("#find-stock", "海尔智家")
        assert ranges.count() == page.locator("#scatter circle").count() == 1
        assert page.locator(".overview tbody tr:visible").count() == 1
        page.fill("#find-stock", "")
        page.goto(base + "#screen", wait_until="domcontentloaded")
        page.wait_for_selector("#pool tr")
        assert page.locator("#parameters tbody tr").count() == len(
            cfg["industry_valuation"]["parameters"]
        )
        assert page.eval_on_selector_all(
            "#pool tr", "rows=>rows.map(r=>Number(r.dataset.score))"
        ) == sorted(scores.values(), reverse=True)
        table = page.locator("#pool").locator("..")
        table.locator("th button").nth(3).click()
        page.fill("#pool-search", "巨人网络")
        assert page.locator("#pool tr:visible").count() == 1
        page.reload()
        assert table.locator("th").nth(3).get_attribute("aria-sort") == "ascending"
        assert page.eval_on_selector_all(
            "#pool tr", "rows=>rows.map(r=>Number(r.dataset.score))"
        ) == sorted(scores.values())
        for symbol, total in scores.items():
            slug = symbol.replace(":", "-")
            root = "stocks/" + slug + "/"
            x = read(root + "research.json")
            d = x["sotp"]
            f = x["fundamental"]
            if f["point"] and f["base"] and f["sectorFactor"]:
                assert abs(f["base"] * f["sectorFactor"] * f["companyFactor"] - f["point"]["pe"]) < 1e-8
            marker = page.locator(f'#ranges a[href="stocks/{slug}/"]')
            assert x["company"]["name"] in marker.text_content()
            parts[symbol] = d
            if d["path"].startswith("SOTP"):
                assert abs(sum(i["profit"] for i in d["parts"]) / d["core"] - 1) < 1e-8
                assert (
                    abs(
                        (sum(i["value"] for i in d["parts"]) + d["bridge"])
                        / d["shares"]
                        - d["values"][1]
                    )
                    < 1e-6
                )
            op = read("operating/" + slug + ".json")
            assert total == x["op2"]["total"] == op["total"]
            assert op["industry"] == x["industry_research"]["sector"]
            assert page.locator(
                f'.overview tr[data-symbol="{symbol}"] td[data-field="total"]'
            ).text_content() == fmt(total)
            assert page.locator(f'#pool tr[data-symbol="{symbol}"] td').nth(
                3
            ).text_content() == fmt(total)
        for symbol, total in scores.items():
            root = "stocks/" + symbol.replace(":", "-") + "/"
            page.goto(urljoin(base, root), wait_until="domcontentloaded", timeout=45000)
            assert page.locator("#ranges .range-row").count() == 1
            assert page.locator("#entry").text_content()
            d = parts[symbol]
            assert page.locator("#sotp tbody tr").count() == len(d["parts"])
            assert page.locator("#sotp b").filter(has_text="基准 ").text_content() == "基准 " + fmt(
                d["values"][1]
            )
            assert page.locator("#study-total").text_content() == fmt(total)
            assert (
                page.eval_on_selector("#op-data", "e=>JSON.parse(e.textContent).total")
                == total
            )
            assert page.locator("#op-formal b").first.text_content() == fmt(total)
            assert page.locator("#research-methods tbody tr").count() >= 2
            if symbol == "SZSE:002558":
                for name in ("filings", "announcements"):
                    page.goto(urljoin(base, root + name + ".html"))
                    page.click('[data-field="date"]')
                    dates = page.eval_on_selector_all(
                        "#documents section", "rows=>rows.map(r=>r.dataset.date)"
                    )
                    assert dates and sorted(dates) == dates
                    page.click('[data-field="date"]')
                    assert (
                        page.eval_on_selector_all(
                            "#documents section", "rows=>rows.map(r=>r.dataset.date)"
                        )
                        == dates[::-1]
                    )
                    page.fill("#query", "不存在的标题")
                    assert not page.locator("#documents section:visible").count()
            print(symbol, fmt(total), flush=True)
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    verify(sys.argv[1].rstrip("/") + "/")

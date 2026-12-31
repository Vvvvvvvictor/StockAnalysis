"""Desktop and touch checks against the local or deployed research site."""

import csv
import sys

from playwright.sync_api import sync_playwright


def verify(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for touch in (False, True):
            width = 390 if touch else 1440
            page = browser.new_page(viewport=dict(width=width, height=860), has_touch=touch)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(15000)
            page.goto(base)
            columns = page.locator("#columns > summary")
            headers = page.locator(".overview th:visible")
            rows = page.locator(".overview tbody tr")
            columns.click()
            page.click("#clear-columns")
            assert headers.all_text_contents() == ["公司", "股票代码"]
            page.click("#select-all")
            count = headers.count()
            assert count == page.locator("#groups input").count()
            page.select_option("#preset", label="成长能力")
            page.locator("#columns summary").last.click()
            items = page.locator("#order div")
            before = headers.all_text_contents()
            if touch:
                items.first.locator("button").last.click()
            else:
                items.first.drag_to(items.nth(1))
            order = headers.all_text_contents()
            assert order[2:4] == before[2:4][::-1]
            page.fill("#view-name", "测试组合")
            page.click("#save-view")
            page.reload()
            assert headers.all_text_contents() == order
            columns.click()
            page.select_option("#preset", label="估值分析")
            page.fill("#view-name", "第二组")
            page.click("#save-view")
            page.select_option("#preset", label="测试组合")
            assert headers.all_text_contents() == order
            for selector, size in [("#csv-view", len(order)), ("#csv-all", count)]:
                with page.expect_download() as download:
                    page.click(selector)
                with download.value.path().open(encoding="utf-8-sig") as f:
                    records = list(csv.reader(f))
                assert len(records) == rows.count() + 1
                assert all(len(row) == size for row in records)
            page.click("#reset-columns")
            h = page.locator('.overview th[data-field="total"]')
            for direction in ("ascending", "descending"):
                h.locator("button").evaluate("b=>b.click()")
                assert h.get_attribute("aria-sort") == direction
                values = page.eval_on_selector_all(
                    '.overview td[data-field="total"]',
                    "cs=>cs.filter(c=>c.dataset.raw).map(c=>Number(c.dataset.raw))",
                )
                assert values == sorted(values, reverse=direction == "descending")
            page.goto(base + "stocks/SSE-600690/#operating")
            page.select_option("#op-series", "core_da")
            for tab, selector in [
                ("operating", "#op-chart rect"),
                ("operating", "#op-formal progress"),
                ("finance", "#finance .chart rect"),
                ("analysis", "#analysis circle"),
                ("multiples", "#multiples circle"),
                ("value", "#value circle"),
            ]:
                page.click(f'nav a[href="#{tab}"]')
                target = page.locator(selector).last
                target.scroll_into_view_if_needed()
                target.tap() if touch else target.hover()
                tip = page.locator("#chart-tip")
                tip.wait_for(state="visible")
                rect = tip.bounding_box()
                assert 0 <= rect["x"] <= width - rect["width"]
                assert 0 <= rect["y"] <= 860 - rect["height"]
                if selector == "#op-chart rect":
                    label = tip.text_content()
                    assert all(term in label for term in ("Core EBITDA", "半年 TTM", "亿元", "同比"))
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
            assert not errors, errors
            print(width, count, "OK", flush=True)
            page.close()
        browser.close()


if __name__ == "__main__":
    verify(sys.argv[1].rstrip("/") + "/")

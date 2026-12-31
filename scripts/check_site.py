"""Run against a generated directory mounted under a repository subpath."""

import json
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from vrt.terms import NAMES
from vrt.web import fmt


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def check_sorting(page):
    page.evaluate("""() => {
      for(const t of document.querySelectorAll('table')){
        if(!t.rows.length || !t.rows[0].querySelector('th'))continue
        for(const h of t.rows[0].cells){
          const b=h.querySelector('.column-sort')
          if(!b)throw Error('unsortable '+h.textContent)
          b.click()
          const direction=h.ariaSort
          b.click()
          if(!direction || direction===h.ariaSort)throw Error('direction '+h.textContent)
        }
      }
      const t=document.createElement('table')
      t.id='sort-probe'
      t.innerHTML='<tr><th>排序</th></tr>'+['',0,-1,1.005,1.001].map(v=>'<tr><td data-raw="'+v+'">相同显示</td></tr>').join('')
      document.body.append(t)
    }""")
    page.wait_for_selector("#sort-probe button", state="attached")
    for expected in (
        ["-1", "0", "1.001", "1.005", ""],
        ["1.005", "1.001", "0", "-1", ""],
    ):
        page.eval_on_selector("#sort-probe button", "b=>b.click()")
        assert (
            page.eval_on_selector_all(
                "#sort-probe td", "cells=>cells.map(c=>c.dataset.raw)"
            )
            == expected
        )
    page.eval_on_selector("#sort-probe", "t=>t.remove()")
    page.reload()
    assert (
        page.locator("#pool tr").count() == page.locator(".overview tbody tr").count()
    )
    page.eval_on_selector(
        "#pool-search",
        "e=>{e.value='不存在的证券';e.dispatchEvent(new Event('input',{bubbles:true}))}",
    )
    assert page.locator("#pool tr:not([hidden])").count() == 0
    page.eval_on_selector(
        "#pool-search",
        "e=>{e.value='';e.dispatchEvent(new Event('input',{bubbles:true}))}",
    )


def smoke(site):
    errors = []
    with (
        ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(Handler, directory=site.parent)
        ) as server,
        sync_playwright() as pw,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/{site.name}/"
        browser = pw.chromium.launch()
        page = browser.new_page(
            viewport={"width": 1440, "height": 970},
            permissions=["clipboard-read", "clipboard-write"],
        )
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "console", lambda m: errors.append(m.text) if m.type == "error" else None
        )
        page.on("requestfailed", lambda r: errors.append(r.url))
        page.on("response", lambda r: errors.append(r.url) if r.status >= 400 else None)
        page.goto(url)
        for selector in ("#pool", "#op-table table"):
            assert page.eval_on_selector(
                selector,
                "e=>{const t=e.closest('table');return t.querySelector('[aria-sort]')?.getAttribute('aria-sort')==='descending'}",
            )
        check_sorting(page)
        stocks = sorted((site / "stocks").iterdir())
        assert page.locator(".stock").count() == len(stocks) > 0
        assert page.locator(".overview tbody tr:visible").count() == len(stocks)
        page.click('nav a[href="#operating"]')
        assert page.locator("#op-table tr").count() == len(stocks) + 1
        page.select_option("#op-filter", "coverage")
        page.fill("#op-min", "2")
        assert page.locator("#op-table tr").count() == 1
        page.fill("#op-min", "")
        page.locator("#op-table button").first.click()
        page.click('nav a[href="#value"]')
        ranked = 0
        for folder in stocks:
            x = json.loads((folder / "research.json").read_text())
            ranked += x["rank_eligible"]
            symbol = x["company"]["symbol"]
            assert page.locator(
                f'#pool tr[data-score][data-symbol="{symbol}"]'
            ).get_attribute("data-score") == str(x["op2"]["total"])
            row = page.locator(f'.overview tr[data-symbol="{x["company"]["symbol"]}"]')
            cells = row.locator("td").all_inner_texts()
            available = [m for m, v in x["valuation_models"].items() if v["cases"]]
            if x["preferred_model"] in available:
                assert x["primary"] == x["preferred_model"]
            assert bool(x["primary"]) == bool(available)
            if available:
                cases = x["valuation_models"][x["primary"]]["cases"]
                base = cases["BASE_CASE"]
                assert cells[2:4] == [fmt(base["value"]), fmt(base["mos"], True)]
                assert cells[13:15] == [
                    fmt(cases[k]["value"]) for k in ("BEAR_CASE", "BULL_CASE")
                ]
                assert cells[4].startswith(f"{NAMES[x['primary']]} · {x['grade']}")
                if x["grade"] == "C":
                    assert "未验证" in cells[4] and not x["rank_eligible"]
                if x["fallback_model"]:
                    assert "替代" in cells[4] or "回退" in cells[4]
            if "forward_pe" in available:
                eps = x["valuation_models"]["forward_pe"]["cases"]["BASE_CASE"][
                    "forward_eps"
                ]
                assert cells[16] == fmt(x["market_price"]["price"] / eps)
        page.check("#strict")
        assert page.locator(".overview tbody tr:visible").count() == ranked
        page.uncheck("#strict")
        watch = page.locator('.stock[data-watch="1"]').count()
        page.select_option("#scope", "watch")
        assert page.locator(".overview tbody tr:visible").count() == watch
        page.select_option("#scope", "")
        page.fill("#search", stocks[-1].name.replace("-", ":"))
        assert page.locator(".overview tbody tr:visible").count() == 1
        page.fill("#search", "")
        assert page.locator(".stock:visible").count() == len(stocks)
        if page.locator('nav a[href="#screen"]').count():
            page.click('nav a[href="#screen"]')
            page.locator("#pool").wait_for()
            total_cands = page.locator("#pool tr").count()
            assert total_cands > 0
            page.check("#passed")
            assert page.locator("#pool tr:visible").count() <= total_cands
            page.uncheck("#passed")
            page.check("#special")
            assert (
                page.locator('#pool tr[data-status="SPECIAL_CATEGORY"]:visible').count()
                == 0
            )
            page.uncheck("#special")
            page.click('nav a[href="#industries"]')
            assert page.locator("#industries tbody tr").count() > 0
            page.click('nav a[href="#value"]')
        offline = browser.new_page(java_script_enabled=False)
        for i, folder in enumerate(stocks):
            page.locator('.stock[href*="' + folder.name + '"]').click()
            assert folder.name in page.url
            if (
                "--live" in sys.argv
                and page.locator(".stock.active").get_attribute("data-watch") == "1"
            ):
                assert page.locator("#value svg").count()
            snapshot = json.loads((folder / "research.json").read_text())
            assert page.locator("#study-total").inner_text() == fmt(
                snapshot["op2"]["total"]
            )
            if page.locator("#anchor").count():
                before = page.locator("#anchor").input_value()
                assert before == snapshot["industry_research"]["sector"]
                page.select_option("#method", label="行业调整 PE")
                assert page.locator("#research-methods tbody tr:visible").count() == 1
                page.select_option("#anchor", index=1)
                page.select_option("#anchor", label=before)
                page.select_option("#method", value="")
            original = page.locator("#model").input_value()
            assert original == (
                snapshot["primary"] or snapshot["preferred_model"] or ""
            )
            assert page.locator("[data-method]").count() == len(
                snapshot["valuation_models"]
            )
            assert page.locator("#history-model").input_value() == original
            assert page.locator("#terms [data-term]").count() >= 35
            for key in snapshot["available_models"]:
                page.select_option("#model", value=key)
                assert page.locator("#history-model").input_value() == key
                assert page.locator(".model:visible").get_attribute("data-id") == key
                base = snapshot["valuation_models"][key]["cases"]["BASE_CASE"]
                assert page.locator("#selected-values strong").nth(
                    1
                ).inner_text() == fmt(base["value"])
                assert page.locator(".model:visible .equation").count() == 3
                assert (
                    page.locator(".model:visible .equation")
                    .nth(1)
                    .inner_text()
                    .endswith(f"{base['value']:,.2f} 元/股")
                )
            page.select_option("#model", value=original)
            if snapshot.get("annual_filings"):
                page.click('nav a[href="#finance"]')
                page.locator(".filing").first.wait_for()
                assert "母公司" in page.locator(".filing").first.inner_text()
                assert page.locator('.filing a[href*="#page="]').count()
                if (
                    snapshot["company"]["type"] == "bank"
                    and snapshot["financial_metrics"]
                ):
                    assert "流动比率" not in page.inner_text("#finance")
                    page.select_option("#bank-series", "npl_pct")
                    ratios = [
                        r["bank"]["npl_pct"]
                        for r in snapshot["financial_metrics"]
                        if r["bank"]["npl_pct"] is not None
                    ]
                    assert page.locator("#bank-trend rect").count() == len(ratios)
                    if ratios:
                        assert (
                            page.locator("#bank-trend rect title")
                            .last.text_content()
                            .endswith(f"% {ratios[0]:.2f}")
                        )
                if "--live" in sys.argv:
                    for freq in ["quarter", "ttm"]:
                        page.select_option("#frequency", value=freq)
                        page.select_option("#series", value="TOTALOPERATEREVE")
                        data = [
                            r
                            for r in snapshot["financial_metrics"]
                            if r.get("TOTALOPERATEREVE_" + freq) is not None
                        ]
                        bars = page.locator("#finance .chart rect")
                        assert bars.count() == len(data) > 0
                        assert (
                            data[0]["period"]
                            in bars.last.locator("title").text_content()
                        )
                page.click('nav a[href="#value"]')
            if "fcff" in snapshot["reverse_valuation"]:
                page.select_option("#model", value="fcff")
                grid = page.locator('.model[data-id="fcff"] .grid')
                expected = snapshot["sensitivity_analysis"]["fcff"]["values"]
                cells = grid.locator("td").all_inner_texts()
                for i, row in enumerate(expected):
                    for j, price in enumerate(row):
                        assert cells[i * 5 + j] == (
                            f"{price:.2f}" if price is not None else "无效"
                        )
                page.select_option("#model", value=original)
            if page.locator("#model option").count() > 1:
                page.select_option("#model", index=1)
                assert (
                    page.locator("#history-model").input_value()
                    == page.locator("#model").input_value()
                )
                page.select_option("#model", value=original)
            if page.locator(".grid input:visible").count():
                grid = page.locator(".grid:visible").first
                before = grid.inner_text()
                grid.locator("input").first.fill("0.123")
                assert before != grid.inner_text()
            if "--shot" in sys.argv and not i:
                page.screenshot(path=str(site.parent / "screen.png"))
            if snapshot.get("historical_valuation", {}).get("windows"):
                assert page.locator('nav a[href="#multiples"]').count() == 1
                page.click('nav a[href="#multiples"]')
                assert page.locator("#multiples tbody tr").count() > 0
            else:
                assert page.locator('nav a[href="#multiples"]').count() == 0
            if snapshot.get("latest_quarter"):
                page.click('nav a[href="#value"]')
                assert page.locator("#latest").count() == 1
            page.click('nav a[href="#operating"]')
            if page.locator("#op-period option").count():
                page.select_option("#op-period", index=0)
                assert page.locator("#op-bridge tr").count() > 1
                if snapshot["company"]["type"] in {"bank", "broker", "insurance", "financial"}:
                    assert "金融专用指标" in page.inner_text("#op-bridge")
                    assert "Core EBITDA" not in page.inner_text("#op-bridge")
                else:
                    assert "Core EBITDA" in page.inner_text("#op-bridge")
                    current_row = snapshot["operating"]
                    op = json.loads((site / "operating" / (folder.name + ".json")).read_text())
                    assert op["latest"] == snapshot["operating"]
                    assert page.eval_on_selector("#op-data", "e=>JSON.parse(e.textContent).latest") == op["latest"]
                    assert not page.locator("#op-mode").count()
                    page.eval_on_selector("#op-core", """(table,b)=>{
                      const fmt=v=>v==null?'—':v.toLocaleString('zh-CN',{maximumFractionDigits:Math.abs(v)>1e4?2:5})
                      for(const [label,key] of [['Core EBIT','core'],['Core EBITDA','core_da'],['Core NOPAT','nopat'],
                        ['Core EBIT / EV','ebit_yield'],['Core EBITDA / EV','ebitda_yield'],['Core NOPAT / EV','nopat_yield']]){
                        const row=Array.from(table.rows).find(r=>r.cells[0].textContent===label)
                        if(!row||row.cells[1].textContent!==fmt(b[key])||(b[key]!=null&&!['公式计算','估算'].includes(row.cells[2].textContent)))
                          throw Error(label+' mismatch: '+b[key])
                      }
                    }""", current_row)
                    page.select_option("#op-series", "core_da")
                    if current_row.get("core_da") is not None:
                        assert current_row["core_da_period"] in page.locator("#op-chart button").last.get_attribute("title")
                    assert "Operating EV" in page.inner_text("#op-ev")
                    page.evaluate("""r=>{
                       for(const tr of document.querySelectorAll('#op-bridge tr[data-key]')){
                         const v=r[tr.dataset.key]
                         if(v!=null && tr.cells[1].textContent!==v.toLocaleString('zh-CN',{maximumFractionDigits:Math.abs(v)>1e4?2:5}))throw Error(tr.dataset.key)
                       }
                    }""",current_row)
                    for label, key in [("Core EBIT", "core"), ("Core EBITDA", "core_da")]:
                        if current_row.get(key) is None:
                            continue
                        line = page.locator("#op-core tr").filter(has=page.get_by_text(label, exact=True))
                        assert current_row[key + "_period"] in line.inner_text()
                        assert line.locator("td").nth(1).inner_text() != "—"
                    if current_row["adjustments"]:
                        detail = page.locator("#op-bridge details").first
                        detail.locator("summary").click()
                        assert current_row["adjustments"][0]["label"] in detail.inner_text()
            for tab in ["finance", "quality", "dividend", "history", "health", "ai"]:
                page.click('nav a[href="#' + tab + '"]')
                page.locator("#" + tab).wait_for()
            if page.locator("#disabled").count():
                assert "未启用" in page.inner_text("#disabled")
            page.wait_for_function(
                "document.querySelector('#preview').value.length>100"
            )
            if "--api-failure" in sys.argv and page.locator("#request").count():
                page.route(
                    "**/research",
                    lambda route: route.fulfill(status=200, body="malformed"),
                )
                page.fill("#token", "fixture")
                page.click("#request")
                page.wait_for_function(
                    "document.querySelector('#answer').textContent.includes('请求失败')"
                )
            page.click("#merge")
            page.wait_for_function(
                "document.querySelector('#feedback').textContent.includes('复制成功')"
            )
            assert "snapshot_id" in page.evaluate("navigator.clipboard.readText()")
            with page.expect_download() as d:
                page.click('a[download][href="research.json"]')
            assert d.value.suggested_filename == "research.json"
            offline.goto(url + "stocks/" + folder.name + "/research.html")
            details = offline.locator('details[data-key="financial_statements"]')
            details.locator("summary").first.click()
            assert "financial_statements" in offline.inner_text("body")
            details.locator("summary").first.click()
            assert offline.locator("pre:visible").count() == 0
            if snapshot.get("quality_screen"):
                assert "质量筛选" in offline.inner_text("body")
            page.set_viewport_size({"width": 390, "height": 850})
            page.click('nav a[href="#value"]')
            assert page.evaluate("document.body.scrollWidth<=innerWidth")
            page.set_viewport_size({"width": 1440, "height": 970})
        browser.close()
        server.shutdown()
    assert not errors, errors
    print("Playwright OK", len(stocks))


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve())
